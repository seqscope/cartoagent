"""Vetting evidence (agent mode, `annotate evidence --vet`): per-factor checks of whether each label of a Layer is a
stable, real program before anyone names it. One extension of cartoagent.annotate.evidence (key "vetting"), so the
values land fenced like the other cartoagent additions, plus one table <out>.vetting.tsv.

Columns, per factor (ported from the earlier analysis code, not distributed):
  mass_frac             the factor's share of the model's total mass (column sums of the profile matrix the evidence
                        read: the model matrix of a t{w}-f{n} model, the cluster pseudobulk of a cell model).
  xk_<model>            for each other factor model of the Dataset (--stability-models; auto = the other t{w}-f{n}
                        models fitted on the same hexagon width): the best cosine of sqrt P(gene|factor) over the shared
                        genes (compare.compare, transform sqrt, metric cosine), taken over every factor of that model
                        (no one-to-one matching, as the earlier analysis's recovery metric), with the matching factor (_match) and
                        the runner-up cosine (_second).
  xk_min                the lowest of those best cosines: a cross-model stability proxy, not refit recovery. With no
                        other factor model it reads "not measured", never low. xk_band names it against two descriptive
                        bands (--xk-bands STABLE,LOW: stable >= STABLE, low < LOW, marginal between). The bands are
                        shown, never used as a gate; the values the earlier analysis used (0.60 / 0.30) were calibrated on one
                        mouse pup model, so they have no default here (docs/adr/0006-parameter-files.md).
  eff_genes             exp(entropy of P(gene|factor)); empty_slot when it is at least --empty-slot-frac x the number
                        of genes in the matrix: a near-uniform factor, which also matches across models (read xk with
                        it).
  model_territory_top20 the 20 genes with the highest P(gene|factor), per 10,000 (the model's view, not measured
                        counts), looked up by factor id and re-checked against the matrix after formatting.
  conc_top1             the share of the factor's hexagon posterior mass in its top 1% hexagons (high = compact).
  focus_enrich          with --focus NAME=ROIS.geojson: the factor's mean posterior in hexagons whose centre lies in the
                        focus ROIs over its mean in the other hexagons; focus_neighbours the hotspot neighbours within
                        the focus (top --focus-hotspot-frac of the focus hexagons).
  neighbours, cited_by  hotspot neighbours on the hexagon posteriors and the attractor baseline (how many factors list
                        this one), reused from cartoagent.annotate.context (hotspot_neighbours, attractor_counts), with
                        the command's --hotspot-frac and --neighbours.
  class_shares          with --partition FILE: the share of the factor's total hexagon mass in each class, plus an
                        explicit UNASSIGNED (hexagons in no class); the shares and UNASSIGNED sum to 1. FILE is a
                        `cartoagent domains partition` GeoJSON (its domain features grouped by class, else its class
                        features) or any ROI GeoJSON (each named ROI one class). A hexagon inside several features
                        goes to the smallest one (the partition's GeoJSON keeps exterior rings only, so an enclosing
                        domain also covers what sat in its holes).

Hexagon columns read the hexagon Layer of the model only (molecules.load_hexes on the Catalog's hexagon PMTiles, the
whole Sample), never a per-molecule pixel decode. A Layer without hexagons (a cell model) reads "not measured" there.
lift_top20 is not ported: the published DE in cartloader's evidence covers it.
"""

import logging
import re
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

from cartoagent import params as parmod
from cartoagent.annotate import context as C, evidence as E
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

KEY = "vetting"                 # extension key and Parameter file module
MODULE = "vetting"
NOT_MEASURED = "not measured"
CONC_FRAC = 0.01                # CONVENTION: conc_top1 is the top 1% of hexagons (the earlier analysis's column definition)
TOP_GENES = 20                  # CONVENTION: model_territory_top20 lists 20 genes (the earlier analysis's schema)
PER = 1e4                       # CONVENTION: territory values per 10,000
STABILITY_CHOICES = ("auto", "none")

PROV_FOCUS = ("INHERITED: the earlier evidence step's focus hotspot, the top 5% of the focus hexagons; a display size, "
              "not a gate")
PROV_FLOOR = "DRAFT: the earlier evidence step's class_share_floor; classes at or below it are not listed"
PROV_TOP = "DRAFT: the earlier evidence step's class_share_top (pup profile: class_shares lists the top 5 classes)"
BAND_HELP = ("calibrated on one mouse pup model (the earlier xk-vs-recovery validation: 0.60 / 0.30); descriptive "
             "band, not a gate")

NOTE = (
    "- cartoagent.vetting: checks of whether the factor is a stable, real program, from {sources}. mass = the "
    "factor's share of the model's total mass. xk = for each other factor model of the Dataset ({models}), the best "
    "cosine of sqrt P(gene|factor) over their shared genes, with the matching factor id and the runner-up cosine; "
    "xk_min = the lowest of these, a cross-model stability proxy (not refit recovery){bands}. A near-uniform factor "
    "also matches across models, so read xk with eff_genes: eff_genes = exp(entropy of P(gene|factor)) out of the "
    "{n_genes} genes, 'empty slot' when it is at least {empty} of them. territory = the {top} genes with the highest "
    "P(gene|factor), per 10,000: the model's view, not measured counts. conc_top1 = the share of the factor's "
    "hexagon mass in its top 1% of hexagons (high = compact).{focus} neighbours = factors whose mean posterior in the "
    "factor's top {hot} of hexagons is highest over their mean in all hexagons (folds above 1), each with the number "
    "of factors that list it (cited by); cited_by = that number for the factor itself. A factor many cite is common "
    "company, not evidence of coherence.{classes} Mass and class profile alone do not tell a real program from "
    "noise; xk with eff_genes and the identity of the neighbours do. 'not measured' means the input is missing, never "
    "a low value. These checks describe the factor; marker genes decide its label.")
NOTE_FOCUS = (" focus = the factor's mean posterior in the {name} hexagons over its mean elsewhere; focus_neighbours "
              "= the neighbours within {name} (top {frac} of its hexagons).")
NOTE_CLASSES = (" class_shares = the share of the factor's total hexagon mass in each class of {what}: the top {top} "
                "above {floor}, then UNASSIGNED (hexagons in no class); divide a share by (1 - UNASSIGNED) to read it "
                "as a share of the classified mass.")


# =====================================================================================================
# profile matrix columns (mass, eff_genes, territory)
# =====================================================================================================

def _numeric(mat):
    """genes x factors float frame with str factor ids (the scheme's matrix layout)."""
    m = mat.apply(pd.to_numeric, errors="coerce").fillna(0.0).astype(float)
    m.columns = [str(c) for c in m.columns]
    m.index = m.index.astype(str)
    return m


def distributions(mat):
    """P(gene|factor): each column divided by its sum (all-zero columns stay zero)."""
    m = _numeric(mat)
    tot = m.sum(axis=0)
    return m.div(tot.where(tot > 0, 1.0), axis=1)


def mass_fraction(mat):
    """{factor: share of the matrix's total mass}."""
    m = _numeric(mat)
    tot = float(m.to_numpy().sum())
    s = m.sum(axis=0)
    return {f: (float(v) / tot if tot > 0 else float("nan")) for f, v in s.items()}


def eff_genes(mat):
    """{factor: exp(entropy of P(gene|factor))} (NaN for a factor with no mass)."""
    m = _numeric(mat)
    P = distributions(m).to_numpy()
    with np.errstate(divide="ignore", invalid="ignore"):
        ent = -(P * np.log(np.maximum(P, 1e-300))).sum(axis=0)
    tot = m.sum(axis=0).to_numpy()
    return {f: (float(np.exp(e)) if t > 0 else float("nan")) for f, e, t in zip(m.columns, ent, tot)}


def empty_slots(effg, n_genes, frac):
    """{factor: True when eff_genes >= frac x n_genes, or when the factor has no mass}."""
    return {f: (not np.isfinite(v)) or v >= frac * n_genes for f, v in effg.items()}


def territory(mat, factors=None, n=TOP_GENES):
    """{factor: [(gene, P(gene|factor) x 10,000)]} for the top n genes, looked up by factor id (column name), never
    by column position."""
    P = distributions(mat)
    out = {}
    for f in (factors if factors is not None else P.columns):
        f = str(f)
        if f not in P.columns:
            continue
        col = P[f]
        if not (col > 0).any():
            out[f] = []
            continue
        top = col.sort_values(ascending=False, kind="stable").head(n)
        out[f] = [(str(g), float(v) * PER) for g, v in top.items() if v > 0]
    return out


def territory_text(items):
    return ",".join(f"{g}:{v:.0f}" for g, v in items) if items else "no mass"


def check_territory(mat, texts):
    """The self-check the earlier analysis ran on its written bundle: each factor's first territory gene must be the argmax of
    that factor's column (by id). Raises RuntimeError naming the first factor that disagrees."""
    P = distributions(mat)
    for f, text in texts.items():
        if text == "no mass":
            continue
        top = text.split(",")[0].split(":")[0]
        col = P[str(f)]
        want = str(col.index[int(np.argmax(col.to_numpy()))])
        if top != want and not np.isclose(col[top], col[want]):
            raise RuntimeError(f"vetting self-check: factor {f}: territory starts with {top!r}, the matrix's top gene "
                               f"for that factor is {want!r} (factor ids and columns out of step)")


# =====================================================================================================
# cross-model stability (xk)
# =====================================================================================================

def model_ref(ds, mid):
    """compare.ModelRef of a model of ds (integer factor columns, numeric, duplicated genes summed), as
    compare.load_model cleans it, without reopening the Dataset."""
    from cartoagent.compare import ModelRef
    mat = ds.model_matrix(mid)
    keep = [c for c in mat.columns if isinstance(c, (int, np.integer))]
    if not keep:
        raise UserFixableError(f"{ds.name}/{ds.sample} {mid}: model matrix has no factor columns")
    mat = mat[keep].apply(pd.to_numeric, errors="coerce").fillna(0.0)
    mat.index = mat.index.astype(str)
    mat = mat.groupby(level=0).sum()
    return ModelRef(ds, mid, mat)


def _width(mid):
    """'t12' of 't12-f48' (the hexagon width a model was fitted on), or None."""
    m = re.fullmatch(r"(t\d+)-f\d+", str(mid))
    return m.group(1) if m else None


def stability_models(ds, ly, family, spec="auto"):
    """(model ids to compare with, note). auto: the Dataset's other t{w}-f{n} models fitted on the same hexagon width
    (the earlier analysis compared only within one fit family: a model of another width or Catalog would present a cross-fit
    similarity as stability); none: no comparison; a comma list: those models (any width). A Layer that is not a
    factor model (family other than lda) is not compared."""
    from cartoagent.dataset import canonical_model_id, normalize_kind
    spec = "auto" if spec is None else str(spec).strip()
    if spec.lower() == "none":
        return [], "--stability-models none"
    if family != "lda" or not ly.model:
        return [], f"{ly.id} is not a factor model ({family} family): xk compares factor models only"
    if spec.lower() == "auto":
        w = _width(ly.model)
        ids = [m["id"] for m in ds.models() if normalize_kind(m["kind"]) == "lda" and m["id"] != ly.model
               and _width(m["id"]) == w]
        note = (f"the Dataset's other {w}-f* models" if ids else
                f"the Dataset has no other factor model fitted on the same hexagon width as {ly.model}")
        return ids, note
    out = []
    for item in spec.split(","):
        item = item.strip()
        if not item:
            continue
        mid = ds.entry(canonical_model_id(item))["id"]
        if mid == ly.model:
            raise UserFixableError(f"--stability-models: {mid} is the annotated model itself")
        if mid not in out:
            out.append(mid)
    if not out:
        raise UserFixableError("--stability-models: give auto, none or a comma list of model ids")
    return out, "--stability-models " + ",".join(out)


def best_matches(a, b):
    """DataFrame factor best match second second_match (one row per factor of a): the best and runner-up cosine of
    sqrt P(gene|factor) of each factor of a against every factor of b, over their shared genes (compare.compare,
    transform sqrt, metric cosine; unconstrained, no Hungarian matching). Also returns compare's info."""
    from cartoagent.compare import compare
    pairs, _m, info = compare(a, b, genes="shared", metric="cosine", how="sqrt")
    rows = []
    for ka, g in pairs.groupby("K_a", sort=True):
        g = g.assign(_s=g["similarity"].fillna(-np.inf)).sort_values(["_s", "K_b"], ascending=[False, True])
        r1 = g.iloc[0]
        r2 = g.iloc[1] if len(g) > 1 else None
        best = float(r1["similarity"]) if np.isfinite(r1["_s"]) else float("nan")
        rows.append({"factor": str(int(ka)), "best": best, "match": int(r1["K_b"]) if np.isfinite(best) else None,
                     "second": float(r2["similarity"]) if r2 is not None and np.isfinite(r2["_s"]) else float("nan"),
                     "second_match": int(r2["K_b"]) if r2 is not None and np.isfinite(r2["_s"]) else None})
    return pd.DataFrame(rows, columns=["factor", "best", "match", "second", "second_match"]), info


def cross_model(ds, ly, models, explicit=False):
    """({model: best_matches frame}, {model: reason skipped}, n genes per model). A model that cannot be compared
    (no matrix, too few shared genes) is skipped with a warning under auto, and refused when the user named it."""
    if not models:
        return {}, {}, {}
    a = model_ref(ds, ly.model)
    res, skipped, ngenes = {}, {}, {}
    for mid in models:
        try:
            df, info = best_matches(a, model_ref(ds, mid))
        except UserFixableError as e:
            if explicit:
                raise
            log.warning("vetting: %s not compared with %s (%s)", ly.model, mid, e)
            skipped[mid] = str(e)
            continue
        res[mid] = df.set_index("factor")
        ngenes[mid] = int(info["genes"]["used"])
    return res, skipped, ngenes


def xk_min(res, factors):
    """{factor: lowest best cosine over the compared models} (NaN when a model gives none); {} when nothing was
    compared (not measured)."""
    if not res:
        return {}
    out = {}
    for f in factors:
        vals = [float(t.loc[f, "best"]) if f in t.index else float("nan") for t in res.values()]
        out[f] = float(np.min(vals)) if vals and all(np.isfinite(vals)) else float("nan")
    return out


def band(x, stable, low):
    """'stable' (>= stable), 'low' (< low), 'marginal' between; NOT_MEASURED for a missing value. Descriptive."""
    if x is None or not np.isfinite(x):
        return NOT_MEASURED
    if x >= stable:
        return "stable"
    if x < low:
        return "low"
    return "marginal"


# =====================================================================================================
# hexagon columns (conc_top1, focus, class shares, neighbours)
# =====================================================================================================

def load_hex_posteriors(ds, ly, refresh=False, source="auto"):
    """(xy (N,2), P (N,F), factor ids (F,), source, route) of the model's hexagon Layer for the whole Sample, or
    (None, reason). Hexagons only: a pixel decode is never read here. refresh: re-extract instead of the cache.
    source: the command's --source (auto | pmtiles | fic): the Run directory's results.tsv.gz on the fic Route,
    the hexagon PMTiles on the pmtiles Route (molecules.load_hexes)."""
    from cartoagent import domains as D, molecules as M
    if not ly.model:
        return None, f"{ly.id} has no model"
    try:
        route, _ = M._hex_route(ds, ly.model, source)
        ref = ds.hex_pmtiles(ly.model) if route == "pmtiles" else None
    except UserFixableError as e:
        return None, str(e)
    if route == "pmtiles" and ref is None:
        return None, ds.hex_stop(ly.model) or f"no hexagon PMTiles for {ly.model}"
    df = M.load_hexes(ds, model=ly.model, refresh=refresh, source=route)
    if not len(df):
        return None, f"no hexagons read for {ly.model}"
    xy, P, ids, _lab = D.hex_arrays(df)
    return (xy, P.astype(np.float64), ids, str(df.attrs.get("source", ref)), route), None


def concentration(P, frac=CONC_FRAC):
    """[F]: each factor's share of its posterior mass in its top max(1, round(frac x N)) hexagons."""
    N, F = P.shape
    n_hot = min(N, max(1, int(round(frac * N))))
    out = np.full(F, np.nan)
    for k in range(F):
        col = P[:, k]
        tot = col.sum()
        if tot <= 0:
            continue
        hot = np.partition(col, N - n_hot)[N - n_hot:] if n_hot < N else col
        out[k] = float(hot.sum() / tot)
    return out


def inside(xy, rois):
    """Boolean mask of hexagon centres inside the union of the ROIs."""
    from shapely.ops import unary_union
    from cartoagent import roi as roimod
    if not len(xy):
        return np.zeros(0, dtype=bool)
    geom = unary_union([r.geom for r in rois])
    return roimod.contains_xy(geom, xy[:, 0], xy[:, 1])


def focus_enrichment(P, mask):
    """[F]: mean posterior inside the mask over the mean outside (NaN when either side is empty)."""
    if not mask.any() or mask.all():
        return np.full(P.shape[1], np.nan)
    a, b = P[mask].mean(axis=0), P[~mask].mean(axis=0)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(b > 0, a / np.where(b > 0, b, 1.0), np.nan)


def read_partition(path):
    """(units [(class name, geometry)], what) of a partition or ROI file. A `domains partition` GeoJSON gives its
    domain features grouped by class (the class name is the title before '/'), else its class features; any other
    ROI file gives one class per named ROI (features sharing a name are one class)."""
    from shapely.geometry import shape
    from cartoagent import roi as roimod
    p = Path(path)
    feats = list(roimod.iter_features(p))
    if not feats:
        raise UserFixableError(f"--partition {p}: no features")

    def geom(g):
        s = shape(g)
        return s if s.is_valid else s.buffer(0)

    doms = [(n, g, pr) for n, g, pr in feats if (pr or {}).get("level") == "domain"]
    cls = [(n, g, pr) for n, g, pr in feats if (pr or {}).get("level") == "class"]
    if doms:
        units = [(str(n).split("/")[0] if n else f"DOM.{pr.get('class_token')}", geom(g)) for n, g, pr in doms]
        return units, f"the partition {p.name} ({len({u[0] for u in units})} classes, {len(units)} domains)"
    if cls:
        units = [(str(n) if n else f"DOM.{pr.get('class_token')}", geom(g)) for n, g, pr in cls]
        return units, f"the partition {p.name} ({len(units)} classes)"
    rois = roimod.load_rois(p)
    units = [(r.name, r.geom) for r in rois]
    return units, f"the ROIs of {p.name} ({len(units)} ROIs, each one class)"


def assign_classes(xy, units):
    """(labels [N] int, -1 = no class; class names; n hexagons inside more than one unit). A hexagon inside several
    units goes to the smallest one."""
    from cartoagent import roi as roimod
    names = list(dict.fromkeys(n for n, _ in units))
    idx = {n: i for i, n in enumerate(names)}
    lab = np.full(len(xy), -1, dtype=np.int64)
    hits = np.zeros(len(xy), dtype=np.int64)
    for name, g in sorted(units, key=lambda u: -u[1].area):     # largest first: a smaller unit overwrites
        m = roimod.contains_xy(g, xy[:, 0], xy[:, 1]) if len(xy) else np.zeros(0, dtype=bool)
        lab[m] = idx[name]
        hits += m
    return lab, names, int((hits > 1).sum())


def class_shares(P, labels, n_classes):
    """(shares [n_classes, F], unassigned [F]): the share of each factor's total posterior mass in each class and in
    no class. For every factor with mass the shares plus unassigned sum to 1."""
    tot = P.sum(axis=0)
    safe = np.where(tot > 0, tot, 1.0)
    shares = np.zeros((n_classes, P.shape[1]))
    for c in range(n_classes):
        m = labels == c
        if m.any():
            shares[c] = P[m].sum(axis=0) / safe
    un = P[labels < 0].sum(axis=0) / safe if (labels < 0).any() else np.zeros(P.shape[1])
    shares[:, tot <= 0] = np.nan
    un = np.where(tot > 0, un, np.nan)
    return shares, un


def class_text(shares, un, names, j, floor, top):
    """'NAME:12.3%,...,UNASSIGNED:40%' for factor column j: the top `top` classes above `floor`, then UNASSIGNED."""
    if not np.isfinite(un[j]):
        return "no mass"
    items = sorted(((float(shares[c, j]), names[c]) for c in range(len(names)) if shares[c, j] > floor),
                   reverse=True)[:top]
    parts = [f"{n}:{100 * s:.1f}%" for s, n in items] + [f"UNASSIGNED:{100 * un[j]:.0f}%"]
    return ",".join(parts)


def hex_neighbours(P, ids, frac, n_nb):
    """({factor id: [(neighbour id, fold)]}, cited [F] by column, number of lists) on hexagon posteriors, with
    context.hotspot_neighbours and context.attractor_counts."""
    active = [k for k in range(P.shape[1]) if P[:, k].sum() > 0]
    lists = C.hotspot_neighbours(P, frac, n_nb, active=active)
    cited = C.attractor_counts(lists, P.shape[1])
    named = {int(ids[k]): [(int(ids[j]), e) for j, e in nb] for k, nb in lists.items()}
    return named, cited, len(lists)


def nb_text(items, cited_by_id):
    return ", ".join(f"{j} x{e:.1f} (cited by {int(cited_by_id.get(j, 0))})" for j, e in items) or "none above x1"


# =====================================================================================================
# plan, compute, extension
# =====================================================================================================

def _opt(options, key, default=None):
    v = (options or {}).get(key)
    return default if v is None else v


def parse_bands(text):
    """'0.60,0.30' -> (0.6, 0.3); None -> (None, None)."""
    if text is None:
        return None, None
    parts = [s.strip() for s in str(text).split(",") if s.strip()]
    try:
        vals = [float(s) for s in parts]
    except ValueError:
        vals = []
    if len(vals) != 2:
        raise UserFixableError(f"--xk-bands: expected STABLE,LOW (e.g. 0.60,0.30), got {text!r}")
    return vals[0], vals[1]


def plan(ds, ly, family, options):
    """Every value and file of the vetting columns, resolved before any input is read (exit 3 / 4 as a real run):
    {stability (model ids), stability_note, explicit, bands (stable, low) or None, empty_frac, focus (name, [Roi]) or
    None, focus_frac, partition path, class_floor, class_top, hotspot_frac, neighbours, params}."""
    P = parmod.load(_opt(options, "params", []), args=SimpleNamespace(**(options or {})))
    spec = _opt(options, "stability_models", "auto")
    models, note = stability_models(ds, ly, family, spec)
    explicit = str(spec).strip().lower() not in STABILITY_CHOICES
    bands = None
    if models:
        s_flag, l_flag = parse_bands(_opt(options, "xk_bands"))
        stable = float(P.get(MODULE, "xk_stable_min", flag=("--xk-bands", s_flag)))
        low = float(P.get(MODULE, "xk_low_max", flag=("--xk-bands", l_flag)))
        if not (0 <= low <= stable <= 1):
            raise UserFixableError(f"--xk-bands: need 0 <= LOW <= STABLE <= 1, got stable {stable}, low {low}")
        bands = (stable, low)
    # No code default (ADR 0006): the earlier analysis's draft value 0.9 was set on one mouse pup profile.
    empty = float(P.get(MODULE, "empty_slot_frac", flag=("--empty-slot-frac", _opt(options, "empty_slot_frac"))))
    if not 0 < empty <= 1:
        raise UserFixableError(f"--empty-slot-frac must be in (0, 1], got {empty}")
    focus = None
    if _opt(options, "focus"):
        groups = C.parse_roi_groups([options["focus"]])
        focus = next(iter(groups.items()))
    ffrac = float(P.get(MODULE, "focus_hotspot_frac", flag=("--focus-hotspot-frac",
                                                              _opt(options, "focus_hotspot_frac")),
                        default=0.05, provenance=PROV_FOCUS))
    if not 0 < ffrac <= 1:
        raise UserFixableError(f"--focus-hotspot-frac must be in (0, 1], got {ffrac}")
    part = _opt(options, "partition")
    if part and not Path(part).is_file():
        raise UserFixableError(f"--partition: file not found: {part}")
    floor = float(P.get(MODULE, "class_share_floor", default=0.005, provenance=PROV_FLOOR))
    top = int(P.get(MODULE, "class_share_top", default=5, provenance=PROV_TOP))
    frac = float(_opt(options, "hotspot_frac", C.DEFAULTS["hotspot_frac"]))
    nn = int(_opt(options, "neighbours", C.DEFAULTS["neighbours"]))
    if not 0 < frac <= 1 or nn < 1:
        raise UserFixableError("--hotspot-frac must be in (0, 1] and --neighbours >= 1")
    return {"stability": models, "stability_note": note, "explicit": explicit, "bands": bands, "empty_frac": empty,
            "focus": focus, "focus_frac": ffrac, "partition": part, "class_floor": floor, "class_top": top,
            "hotspot_frac": frac, "neighbours": nn, "params": P, "refresh": bool(_opt(options, "refresh", False)),
            "source": _opt(options, "source", "auto")}


def describe_plan(p):
    """JSON-able summary of a plan (with the gate values and their provenance)."""
    return {"stability_models": p["stability"], "stability_note": p["stability_note"],
            "xk_bands": ({"stable": p["bands"][0], "low": p["bands"][1], "use": "descriptive, not a gate"}
                         if p["bands"] else None),
            "empty_slot_frac": p["empty_frac"],
            "focus": ({"name": p["focus"][0], "n_rois": len(p["focus"][1]), "hotspot_frac": p["focus_frac"]}
                      if p["focus"] else None),
            "partition": str(p["partition"]) if p["partition"] else None,
            "hotspot_frac": p["hotspot_frac"], "neighbours": p["neighbours"], "gates": p["params"].report()}


def _f(v, d=4):
    return None if v is None or not np.isfinite(v) else round(float(v), d)


def compute(ds, ly, family, factors, matrix, p):
    """(rows: [{column: value}] one per factor, info, prompt values {factor: {..}}, note text)."""
    factors = [str(f) for f in factors]
    info = describe_plan(p)
    vals = {f: {} for f in factors}
    rows = {f: {"factor": f} for f in factors}
    # ---- profile matrix
    if matrix is not None and len(matrix.columns):
        m = _numeric(matrix)
        n_genes = int(m.shape[0])
        mass, effg = mass_fraction(m), eff_genes(m)
        empty = empty_slots(effg, n_genes, p["empty_frac"])
        terr = {f: territory_text(t) for f, t in territory(m, factors).items()}
        check_territory(m, terr)
        for f in factors:
            mf, eg = mass.get(f, float("nan")), effg.get(f, float("nan"))
            rows[f].update({"mass_frac": _f(mf, 6), "eff_genes": _f(eg, 1),
                            "empty_slot": bool(empty.get(f, True)), "model_territory_top20": terr.get(f, "no mass")})
            vals[f]["mass"] = f"{100 * mf:.2f}%" if np.isfinite(mf) else NOT_MEASURED
            vals[f]["eff_genes"] = (f"{eg:.0f} of {n_genes} genes" + ("; empty slot" if empty.get(f) else "")
                                    if np.isfinite(eg) else "no mass; empty slot")
            vals[f]["territory"] = terr.get(f, "no mass")
    else:
        n_genes = 0
        for f in factors:
            rows[f].update({"mass_frac": NOT_MEASURED, "eff_genes": NOT_MEASURED, "empty_slot": NOT_MEASURED,
                            "model_territory_top20": NOT_MEASURED})
            vals[f]["mass"] = NOT_MEASURED
        info["matrix"] = "no profile matrix: mass, eff_genes and territory not measured"
    # ---- cross-model stability
    res, skipped, ngenes = cross_model(ds, ly, p["stability"], explicit=p["explicit"])
    info.update(stability_compared=list(res), stability_skipped=skipped, stability_genes=ngenes)
    xmin = xk_min(res, factors)

    def _id(v):
        return int(v) if v is not None and pd.notna(v) else ""

    def _xk_text(t, f):
        if f not in t.index or not np.isfinite(t.loc[f, "best"]):
            return NOT_MEASURED
        r = t.loc[f]
        second = f"; runner-up {r['second']:.2f} (factor {_id(r['second_match'])})" if np.isfinite(r["second"]) else ""
        return f"{r['best']:.2f} (factor {_id(r['match'])}{second})"

    for f in factors:
        for mid, t in res.items():
            if f in t.index:
                r = t.loc[f]
                rows[f][f"xk_{mid}"] = _f(r["best"])
                rows[f][f"xk_{mid}_match"] = _id(r["match"])
                rows[f][f"xk_{mid}_second"] = _f(r["second"])
        if res:
            x = xmin.get(f, float("nan"))
            rows[f]["xk_min"] = _f(x)
            rows[f]["xk_band"] = band(x, *p["bands"]) if p["bands"] else NOT_MEASURED
            vals[f]["xk"] = {mid: _xk_text(t, f) for mid, t in res.items()}
            vals[f]["xk_min"] = f"{x:.2f} ({rows[f]['xk_band']})" if np.isfinite(x) else NOT_MEASURED
        else:
            why = p["stability_note"] if not skipped else "no other model could be compared"
            rows[f]["xk_min"] = rows[f]["xk_band"] = NOT_MEASURED
            vals[f]["xk"] = f"{NOT_MEASURED} ({why})"
    # ---- hexagons
    hx, why = load_hex_posteriors(ds, ly, refresh=bool(p.get("refresh")), source=p.get("source") or "auto")
    hex_cols = ("conc_top1", "neighbours", "cited_by") + (("focus_enrich", "focus_neighbours", "focus_cited_by")
                                                          if p["focus"] else ()) + \
        (("class_shares", "unassigned") if p["partition"] else ())
    if hx is None:
        info["hexagons"] = {"n": 0, "note": f"{why}: hexagon columns not measured"}
        for f in factors:
            for c in hex_cols:
                rows[f][c] = NOT_MEASURED
            vals[f]["hexagons"] = f"{NOT_MEASURED} ({why})"
        return list(rows.values()), info, vals, n_genes
    xy, P, ids, source, route = hx
    col = {str(int(i)): j for j, i in enumerate(ids)}
    info["hexagons"] = {"n": int(len(xy)), "source": source, "layer": ly.model, "route": route}
    conc = concentration(P)
    nbs, cited, n_lists = hex_neighbours(P, ids, p["hotspot_frac"], p["neighbours"])
    cited_id = {int(ids[j]): int(cited[j]) for j in range(len(ids))}
    fe = fnbs = fcited_id = None
    if p["focus"]:
        name, rois = p["focus"]
        mask = inside(xy, rois)
        fe = focus_enrichment(P, mask)
        info["focus"].update(n_hex=int(mask.sum()), hex_share=_f(mask.mean()))
        if mask.sum() > 0:
            fnbs, fcited, _ = hex_neighbours(P[mask], ids, p["focus_frac"], p["neighbours"])
            fcited_id = {int(ids[j]): int(fcited[j]) for j in range(len(ids))}
        else:
            log.warning("vetting: no hexagon centre lies in the focus %s", name)
    shares = un = names = None
    if p["partition"]:
        units, what = read_partition(p["partition"])
        lab, names, n_over = assign_classes(xy, units)
        shares, un = class_shares(P, lab, len(names))
        info["partition_read"] = {"what": what, "n_classes": len(names), "assigned_share": _f((lab >= 0).mean()),
                                  "n_hex_in_several": n_over}
    for f in factors:
        j = col.get(f)
        if j is None:
            for c in hex_cols:
                rows[f][c] = NOT_MEASURED
            vals[f]["hexagons"] = f"{NOT_MEASURED} (factor {f} is not in the hexagon table)"
            continue
        k = int(ids[j])
        rows[f]["conc_top1"] = _f(conc[j], 4)
        rows[f]["neighbours"] = nb_text(nbs.get(k, []), cited_id)
        rows[f]["cited_by"] = cited_id.get(k, 0)
        vals[f]["conc_top1"] = f"{conc[j]:.3f}" if np.isfinite(conc[j]) else "no hexagon mass"
        vals[f]["neighbours"] = rows[f]["neighbours"] if k in nbs else "no hexagon mass"
        vals[f]["cited_by"] = f"{cited_id.get(k, 0)} of {max(n_lists - 1, 0)}"
        if p["focus"]:
            rows[f]["focus_enrich"] = _f(fe[j], 3)
            vals[f]["focus"] = f"x{fe[j]:.2f}" if np.isfinite(fe[j]) else NOT_MEASURED
            if fnbs is not None:
                rows[f]["focus_neighbours"] = nb_text(fnbs.get(k, []), fcited_id)
                rows[f]["focus_cited_by"] = fcited_id.get(k, 0)
                vals[f]["focus_neighbours"] = rows[f]["focus_neighbours"] if k in fnbs else "no mass in the focus"
            else:
                rows[f]["focus_neighbours"] = rows[f]["focus_cited_by"] = NOT_MEASURED
        if p["partition"]:
            rows[f]["class_shares"] = class_text(shares, un, names, j, p["class_floor"], p["class_top"])
            rows[f]["unassigned"] = _f(un[j], 4)
            vals[f]["class_shares"] = rows[f]["class_shares"]
    return list(rows.values()), info, vals, n_genes


def note_text(ds, ly, info, p, n_genes):
    """The block under scheme.EXT_HEADING."""
    hexes = info.get("hexagons") or {}
    src = [f"the profile matrix of {ly.model or ly.id}"]
    src.append(f"the {hexes['n']} hexagons of {ly.model} in Sample {ds.sample}" if hexes.get("n")
               else f"no hexagons ({hexes.get('note', NOT_MEASURED)})")
    models = ", ".join(info["stability_compared"]) or f"none: xk {NOT_MEASURED}, {p['stability_note']}"
    bands = (f". Descriptive bands, not gates: stable >= {p['bands'][0]:g}, low < {p['bands'][1]:g}, marginal "
             f"between (this run's values; bands calibrated on one Dataset need not transfer to another)"
             if p["bands"] else "")
    focus = NOTE_FOCUS.format(name=p["focus"][0], frac=f"{100 * p['focus_frac']:g}%") if p["focus"] else ""
    classes = ""
    if p["partition"] and info.get("partition_read"):
        classes = NOTE_CLASSES.format(what=info["partition_read"]["what"], top=p["class_top"],
                                      floor=f"{100 * p['class_floor']:g}%")
    return NOTE.format(sources=" and ".join(src), models=models, bands=bands, n_genes=n_genes or "?",
                       empty=f"{p['empty_frac']:g}", top=TOP_GENES, focus=focus,
                       hot=f"{100 * p['hotspot_frac']:g}%", classes=classes)


def write_vetting(rows, out):
    """<out>.vetting.tsv, one row per factor."""
    from cartoagent.tsv import write_tsv
    df = pd.DataFrame(rows)
    path = Path(f"{out}.vetting.tsv")
    write_tsv(df, path)
    return path


def ext_vetting(ctx):
    """evidence extension: None unless --vet."""
    if not (ctx.options or {}).get("vet"):
        return None
    p = plan(ctx.ds, ctx.layer, ctx.family, ctx.options)
    matrix = getattr(ctx.bundle, "matrix", None)
    rows, info, vals, n_genes = compute(ctx.ds, ctx.layer, ctx.family, ctx.factors, matrix, p)
    path = write_vetting(rows, ctx.out)
    info["outputs"] = [str(path)]
    ctx.evi["vetting"] = info
    return KEY, note_text(ctx.ds, ctx.layer, info, p, n_genes), vals


def register():
    """Add the vetting extension to evidence.EXTENSIONS (once)."""
    E.register_extension(ext_vetting)


register()
