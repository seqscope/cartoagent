"""cartoagent's spatial additions to the evidence of an Annotation (agent mode only): ROI shares, cell context,
spatial neighbours with an attractor baseline, and decoded markers.

Each addition is one extension of cartoagent.annotate.evidence (registered in EXTENSIONS when this module is imported),
so it lands fenced exactly like the other additions: a "- cartoagent.<key>: ..." note under scheme.EXT_HEADING, a
value under the trailing "cartoagent" key of each factor line, and nothing in cartloader's own lines. --no-extensions
never calls them. The agent rules 14-16 are added to evidence.AGENT_RULES.

All additions read one molecule table of the annotated Sample (molecules.load_molecules: the Catalog's genes
PMTiles, or on a local Run directory its FICTURE2 output; the command's --source picks the Route, recorded as
context.route), the context region:
  sample   the whole Sample;
  rois     the union of the ROI groups given with -r (one extract per ROI, molecules in two ROIs counted once);
  none     no molecule-based addition;
  auto     (the command's default) sample when the Sample holds at most --molecule-limit molecules; otherwise exit 3
           with the choices sample / rois / none (an unknown count also asks).

Additions (keys under "cartoagent"):
  roi              per ROI group: the share of the factor's mass in the context region that lies inside the group, and
                   that share over the group's share of all molecules (1 = no enrichment).
  cell_context     per context layer (default: '<cm>-cell' of the --cell-model choice or of the Sample's only cell
                   model; several cell models and no --cell-model exit 3): coverage (share of the factor's mass the layer labels) and its top 3 labels by joint mass
                   (summaries.crosstab), each shown as its top 3 marker genes (its published DE, else compute_de of its
                   published profiles, else of its pseudobulk in the context region), never as its names.
  neighbours       self: the factor's own share of its co-occurrence in --neighbor-um squares, each molecule's pairing
                   with itself removed; squares: the most enriched other factors in the same squares (share, fold over
                   their overall share); hotspots (the earlier analysis code): the factors whose mean share in the
                   factor's top --hotspot-frac squares is highest over their mean share in all squares (folds above
                   1; squares with less than half the median labelled mass are left out); cited_by: the
                   attractor baseline, how many other factors list this one among their hotspot neighbours. A factor
                   cited by many is common company, not evidence of coherence. Also written to <out>.attractors.tsv.
  decoded_markers  t{w}-f{n} decode layers with --decoded-markers: punkst de-chisq (commands.markers.run_dechisq) on
                   the PMTiles pseudobulk of the context region, ranked like marker_genes; genes already in
                   marker_genes are left out. Writes <out>.decoded.pseudobulk.tsv and <out>.decoded.dechisq.tsv.

Ported from the earlier analysis code ("the earlier additions: spatial context" and _additions / NOTE_* / AGENT_RULES) and
the earlier analysis code (hotspot neighbours and attractor counts). hotspot_neighbours and
attractor_counts take any unit x factor posterior matrix, so hexagon posteriors can use them too.
"""

import logging
import re
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import layers as laymod, molecules as M, roi as roimod, summaries as SM
from cartoagent.annotate import evidence as E, scheme as S
from cartoagent.errors import AmbiguousError, UserFixableError

log = logging.getLogger("cartoagent")

REGIONS = ("auto", "sample", "rois", "none")
# Command defaults (commands/_annotate/evidence.py). They shape what is shown, not a gate.
DEFAULTS = {"context_region": "auto", "neighbor_um": 20.0, "hotspot_frac": 0.01, "neighbours": 5,
            "molecule_limit": 50_000_000, "decoded_markers": False, "min_fc": 1.5, "max_pval": 1e-3,
            "min_count": 10.0, "min_gene_total": 100.0}
CONTEXT_TOP = 3            # context labels shown per factor and layer (the earlier analysis)
TAG_GENES = 3              # marker genes that stand for a context label
MIN_NEIGHBOUR_SHARE = 0.02  # a co-occurring factor below this share of the neighbourhood is not listed (the earlier analysis)
MIN_UNIT_MASS = 0.5        # hotspot squares: at least this fraction of the median labelled mass of a square

AGENT_RULES = [
    "14. Use only genes shown for that factor (marker_genes, markers_by_sample, cartoagent.decoded_markers) as "
    "key_genes and as alternative genes. Never cite a gene that is not in the evidence, and never claim that a "
    "canonical marker is expressed when it is absent from the gene panel.",
    "15. Targeted panels miss many canonical markers. When the defining marker of a type is not on the panel (check "
    "the gene panel list), say so in the rationale and lower the confidence rather than inventing it.",
    "16. The cartoagent evidence (roi, cell_context, neighbours) can support or contradict a reading, but marker genes "
    "decide the label; say in the rationale when it drove a choice between alternatives. The genes in "
    "cartoagent.cell_context belong to other layers' labels, not to the factor. A neighbour that many factors cite "
    "(cited_by) is common company, not evidence that the two factors form one structure.",
]

NOTE_ROI = ("- cartoagent.roi: for named groups of regions in {where} ({roi_desc}), the share of the factor's decoded "
            "mass{within} inside the group and its enrichment (that share divided by the group's share of all "
            "molecules; 1 = no enrichment). Region names are hints from the analyst, not labels: a factor can sit in "
            "a structure without being its defining cell type.")
NOTE_CTX = ("- cartoagent.cell_context: which labels of other annotation layers carry the factor's decoded molecules "
            "in {where}: coverage (share of the factor's mass that the layer labels at all) and the top labels by id, "
            "each shown as [its top {n} marker genes], with their share of the factor's mass and "
            "log2(observed/expected). Layers: {ctx_desc}. These layers have their own errors and catch-all classes.")
NOTE_NB = ("- cartoagent.neighbours: spatial neighbours in {where}, from {um} um squares. self = share of the factor's "
           "neighbourhood mass that is the factor itself (other molecules in the same square; each molecule's pairing "
           "with itself excluded; high = compact structures or large cells, low = scattered or mixed). squares = the "
           "most enriched other factors (by id) in the same squares, with their share of the neighbourhood and the "
           "fold over their overall share. hotspots = the factors whose mean share in the factor's top {frac} of "
           "squares is highest, as the fold over their mean share in all squares (folds above 1 only), each with the "
           "number of factors that list it among their hotspot neighbours. cited_by = that number for the factor "
           "itself: a factor cited by many (often abundant or diffuse) is common company, not evidence of coherence. "
           "Spatial "
           "neighbours help separate e.g. a structure's cell types or a lining from its interior.")
NOTE_DECODED = ("- cartoagent.decoded_markers: further enriched genes of the factor in its per-molecule decode of "
                "{where} (pseudobulk of its molecules, punkst de-chisq, ranked like marker_genes), listed only where they are "
                "not already in marker_genes.")


# =====================================================================================================
# options and plan
# =====================================================================================================

def option(options, key):
    """An option of the evidence command (DEFAULTS when absent; context_region 'none' when the caller passed no
    options at all, so a library call never extracts molecules unasked)."""
    options = options or {}
    if key == "context_region" and "context_region" not in options:
        return "none"
    v = options.get(key)
    return DEFAULTS.get(key) if v is None else v


def parse_roi_groups(specs):
    """'NAME=FILE' or 'FILE' (name = file stem without .rois/.geojson) -> {name: [Roi]}."""
    out = {}
    for s in specs or []:
        name, _, path = s.partition("=") if "=" in s else ("", "", s)
        name, path = name.strip(), path.strip()
        if not Path(path).exists():
            raise UserFixableError(f"ROI file not found: {path}")
        if not name:
            name = Path(path).name.removesuffix(".geojson").removesuffix(".json").removesuffix(".rois")
        name = re.sub(r"[^A-Za-z0-9_.-]+", "_", name)
        if name in out:
            raise UserFixableError(f"ROI group '{name}' given twice; use NAME=FILE")
        out[name] = roimod.load_rois(path)
    return out


def default_context_layers(ds, ly):
    """Context layers when --context-layers is not given: the selected cell model's '<cm>-cell' (ds.cell_model: set
    by --cell-model, or the Sample's only cell model); several cell models and none selected: exit 3 with the
    choices. For a layer of a cell model, the Dataset's default factor model instead (a cell layer is not compared
    with another segmentation unless asked)."""
    ids = ds.layer_ids()
    cms = list(getattr(ds, "cell_models", []) or [])
    if ly.model and ly.model in cms:
        m = getattr(ds, "model", None)
        return [m] if m and m != ly.model and m in ids else []
    sel = getattr(ds, "cell_model", None)
    if sel and f"{sel}-cell" in ids:
        return [f"{sel}-cell"] if f"{sel}-cell" != ly.id else []
    cand = [f"{cm}-cell" for cm in cms if f"{cm}-cell" in ids and f"{cm}-cell" != ly.id]
    if len(cand) > 1:
        raise AmbiguousError(f"{ds.name}/{ds.sample}: several cell models ({', '.join(cms)}) for the cell context; "
                             "pass --cell-model CM or --context-layers L[,L] (or none)", choices=cand + ["none"])
    return cand


def context_layers(ds, ly, spec):
    """Resolved context layers: --context-layers (comma list, 'none' for no cell context), else the default."""
    if spec is None or (isinstance(spec, str) and not spec.strip()):
        ids = default_context_layers(ds, ly)
    elif isinstance(spec, str):
        ids = [] if spec.strip().lower() == "none" else [s.strip() for s in spec.split(",") if s.strip()]
    else:
        ids = list(spec)
    out = []
    for i in ids:
        cl = laymod.resolve(ds, i)
        if cl.id != ly.id and cl.id not in [c.id for c in out]:
            out.append(cl)
    return out


def _region_estimate(ds, groups):
    """Expected molecules in the union of the ROI groups (Sample molecules x area share of the bbox), or None."""
    try:
        n, b = ds.n_molecules(), ds.bbox()
    except (UserFixableError, AttributeError):
        return None
    if not n or not groups:
        return None
    from shapely.ops import unary_union
    area = unary_union([r.geom for rs in groups.values() for r in rs]).area
    full = (b[2] - b[0]) * (b[3] - b[1])
    return int(n * min(1.0, area / full)) if full > 0 else None


def resolve_region(ds, region, groups, limit):
    """(region, n_estimate): 'auto' becomes 'sample' when the Sample holds at most `limit` molecules, otherwise exit 3
    with the choices sample / rois / none. 'rois' needs -r. An explicit region is the user's choice."""
    if region not in REGIONS:
        raise UserFixableError(f"--context-region must be one of {', '.join(REGIONS[1:])}")
    if region == "rois" and not groups:
        raise UserFixableError("--context-region rois needs at least one -r NAME=ROIS.geojson")
    if region == "none":
        return "none", 0
    if region == "rois":
        return "rois", _region_estimate(ds, groups)
    try:
        n = ds.n_molecules()
    except (UserFixableError, AttributeError):
        n = None
    if region == "sample":
        if n is not None and limit and n > limit:
            log.warning("%s/%s: extracting %d molecules for the spatial context (above --molecule-limit %d)",
                        ds.name, ds.sample, n, limit)
        return "sample", n
    if n is not None and (not limit or n <= limit):
        return "sample", n
    choices = ["sample"] + (["rois"] if groups else []) + ["none"]
    what = (f"{n} molecules, more than --molecule-limit {limit}" if n is not None
            else "an unknown number of molecules (the Catalog gives no count)")
    est = _region_estimate(ds, groups)
    rois = (f"; the -r regions hold about {est} molecules" if est is not None else "")
    raise AmbiguousError(f"{ds.name}/{ds.sample}: the spatial context of the whole Sample would extract {what} from "
                         f"the genes PMTiles{rois}. Choose --context-region sample (extract anyway; cached), "
                         f"{'rois (only the -r regions), ' if groups else ''}or none (no ROI shares, cell context, "
                         "neighbours or decoded markers)", choices=choices)


def plan(ds, ly, family, options):
    """What the spatial additions will do, checked before anything is read: {region, n_molecules, groups (ROI
    groups), layers (context Layers), neighbor_um, hotspot_frac, neighbours, decoded}. Raises exit 3 (region too large,
    several cell models) and exit 4 (bad files or values)."""
    groups = parse_roi_groups(option(options, "roi_groups"))
    um = float(option(options, "neighbor_um"))
    frac = float(option(options, "hotspot_frac"))
    nn = int(option(options, "neighbours"))
    if um < 0 or not 0 < frac <= 1 or nn < 1:
        raise UserFixableError("--neighbor-um must be >= 0 (0 = off), --hotspot-frac in (0, 1], --neighbours >= 1")
    region, n = resolve_region(ds, option(options, "context_region"), groups, int(option(options, "molecule_limit")))
    decoded = bool(option(options, "decoded_markers"))
    if region == "none":
        if decoded:
            raise AmbiguousError("--decoded-markers needs molecules: pass --context-region sample or rois",
                                 choices=["sample"] + (["rois"] if groups else []))
        if groups:
            log.warning("-r given with --context-region none: no ROI shares")
        return {"region": "none", "n_molecules": 0, "groups": groups, "layers": [], "neighbor_um": um,
                "hotspot_frac": frac, "neighbours": nn, "decoded": False}
    layers = context_layers(ds, ly, option(options, "context_layers"))
    if decoded and (family != "lda" or ly.kind != "decode"):
        log.warning("--decoded-markers applies to t{w}-f{n} programs decoded per molecule; skipped for %s", ly.id)
        decoded = False
    return {"region": region, "n_molecules": n, "groups": groups, "layers": layers, "neighbor_um": um,
            "hotspot_frac": frac, "neighbours": nn, "decoded": decoded}


def describe_plan(p):
    """JSON-able summary of a plan."""
    return {"region": p["region"], "n_molecules": p["n_molecules"],
            "roi_groups": {g: [r.name for r in rs] for g, rs in p["groups"].items()},
            "context_layers": [c.id for c in p["layers"]], "neighbor_um": p["neighbor_um"],
            "hotspot_frac": p["hotspot_frac"], "neighbours": p["neighbours"], "decoded_markers": p["decoded"]}


# =====================================================================================================
# molecules of the context region
# =====================================================================================================

def load_context(ds, ly, p, refresh=False, source="auto"):
    """Molecule table of the context region with the annotated Layer and the context layers; one `roi` value
    ('context') so per-ROI summaries treat it as one region. refresh: re-extract instead of reusing the cache.
    source: the Route (molecules.choose_source); df.attrs['route'] is the one taken."""
    lays = [ly] + [c for c in p["layers"] if c.id != ly.id]
    if p["region"] == "sample":
        df = M.load_molecules(ds, layers=lays, refresh=refresh, source=source)
    else:
        rois = []
        for g, rs in p["groups"].items():
            for r in rs:   # unique names across groups (molecules.regions refuses duplicates)
                rois.append(roimod.Roi(f"{g}.{r.name}", r.geom, dict(r.props), r.source, r.tool_ok))
        df = M.load_molecules(ds, rois=rois, layers=lays, refresh=refresh, source=source)
        if len(rois) > 1 and len(df):
            n0 = len(df)
            df = df.drop_duplicates(subset=["x", "y", "gene", "count"]).reset_index(drop=True)
            if len(df) < n0:
                log.info("context region: %d molecules in more than one ROI counted once", n0 - len(df))
    route = df.attrs.get("route")
    df = df.copy()
    df.attrs["route"] = route
    df["roi"] = pd.Categorical.from_codes(np.zeros(len(df), dtype=np.int8), ["context"])
    log.info("%s/%s context region (%s): %d molecules", ds.name, ds.sample, p["region"], len(df))
    return df


# =====================================================================================================
# the additions (aggregation of molecule tables; no statistical test)
# =====================================================================================================

def layer_mass(df, lid, n):
    """(slots, mass [n]) of a layer in a molecule table (summaries.slots; soft weights count * P)."""
    sl = SM.slots(df, lid)
    mass = np.zeros(n)
    for k, w in sl:
        ok = (k >= 0) & (k < n)
        mass += np.bincount(k[ok], weights=w[ok], minlength=n)
    return sl, mass


def roi_context(df, lid, n, groups):
    """{group: {share [n], enrich [n], mol_share, n_rois, area_um2}}: the share of each label's mass whose molecules lie
    inside the union of the group's ROIs, and that share over the group's share of all molecules."""
    from shapely.ops import unary_union
    x = df["x"].to_numpy(dtype=float)
    y = df["y"].to_numpy(dtype=float)
    cnt = df["count"].to_numpy(dtype=float)
    sl, mass = layer_mass(df, lid, n)
    out = {}
    for name, rois in groups.items():
        geom = unary_union([r.geom for r in rois])
        inside = roimod.contains_xy(geom, x, y) if len(df) else np.zeros(0, dtype=bool)
        m_in = np.zeros(n)
        for k, w in sl:
            ok = inside & (k >= 0) & (k < n)
            m_in += np.bincount(k[ok], weights=w[ok], minlength=n)
        mol_share = float(cnt[inside].sum() / cnt.sum()) if cnt.sum() else float("nan")
        with np.errstate(divide="ignore", invalid="ignore"):
            share = np.where(mass > 0, m_in / np.where(mass > 0, mass, 1.0), np.nan)
            enrich = share / mol_share if mol_share > 0 else np.full(n, np.nan)
        out[name] = {"share": share, "enrich": enrich, "mol_share": mol_share, "n_rois": len(rois),
                     "area_um2": float(geom.area)}
        log.info("ROI group %s: %d ROI(s), %.2f%% of molecules", name, len(rois), 100 * mol_share)
    return out


def label_markers(ds, cl, df=None, n=TAG_GENES):
    """{K: top-n marker genes} of a context layer: its published DE, else compute_de of its published profiles, else
    compute_de of its pseudobulk in `df` (the context region). Ranked like marker_genes (Chi2 then FoldChange)."""
    mpath, dpath = E.profile_sources(ds, cl)
    de = None
    try:
        if dpath is not None:
            de = S.read_de(dpath)
        elif mpath is not None:
            de = S.compute_de(S.read_gene_by_factor(mpath))
    except ValueError as e:
        log.warning("%s: cannot read its profiles (%s); marker genes from the context region", cl.id, e)
        de = None
    if de is None and df is not None and len(df):
        (t,) = SM.pseudobulk(ds, df, cl, hard=cl.hard).values()
        pb = t.set_index("gene")
        pb.columns = [str(c) for c in pb.columns]
        de = S.compute_de(pb)
    if de is None or not len(de):
        return {}
    mk = S.marker_genes(de, top_n=10)
    return {int(f): g[:n] for f, g in mk.items() if str(f).lstrip("-").isdigit()}


def tag(genes):
    """A context label as its marker genes, e.g. '[NPHS1 PODXL WT1]'."""
    return "[" + " ".join(genes) + "]" if genes else "[no marker genes]"


def cell_context(ds, df, ly, ctx_layers, n, top=CONTEXT_TOP):
    """{ctx layer: {K: {coverage, top: [(K_ctx, tag, frac_of_K, log2oe)]}}} from the crosstab joint mass of the context
    layer and the annotated Layer (summaries.crosstab). tag = the context label's top marker genes, never its name."""
    out = {}
    _, mass = layer_mass(df, ly.id, n)
    for cl in ctx_layers:
        mk = label_markers(ds, cl, df)
        ct = SM.crosstab(ds, df, cl, ly)
        res = {}
        for kb, g in ct.groupby("K_b", sort=True):
            kb = int(kb)
            if kb >= n:
                continue
            g = g[g["joint"] > 0].sort_values("frac_of_b", ascending=False)
            tot = float(g["joint"].sum())
            res[kb] = {"coverage": tot / mass[kb] if mass[kb] > 0 else float("nan"),
                       "top": [(int(r.K_a), tag(mk.get(int(r.K_a), [])), float(r.frac_of_b), float(r.log2oe))
                               for r in g.head(top).itertuples()]}
        out[cl.id] = res
    return out


def square_mass(df, lid, n, bin_um):
    """(M [squares x n] label mass per bin_um square, slots, mass [n], square index of each molecule)."""
    x = df["x"].to_numpy(dtype=float)
    y = df["y"].to_numpy(dtype=float)
    sl, mass = layer_mass(df, lid, n)
    if not len(x):
        return np.zeros((0, n)), sl, mass, np.zeros(0, dtype=np.int64)
    bx = np.floor((x - x.min()) / bin_um).astype(np.int64)
    by = np.floor((y - y.min()) / bin_um).astype(np.int64)
    _, b = np.unique(bx * (int(by.max()) + 1) + by, return_inverse=True)
    b = b.reshape(-1)
    nb = int(b.max()) + 1
    Mx = np.zeros(nb * n)
    for k, w in sl:
        ok = (k >= 0) & (k < n)
        Mx += np.bincount(b[ok] * n + k[ok], weights=w[ok], minlength=nb * n)
    return Mx.reshape(nb, n), sl, mass, b


def neighbourhood(df, lid, n, bin_um=20.0):
    """Co-occurrence of labels in bin_um squares: C = M^T M over squares (M = square x label mass) minus each
    molecule's pairing with itself (sum over molecules of w_a w_b / count). Returns (self_share [n], obs [n x n]
    neighbour share of j around k (j != k), oe [n x n] obs / global share of j among labels other than k,
    M [squares x n])."""
    Mx, sl, mass, _ = square_mass(df, lid, n, bin_um)
    cnt = df["count"].to_numpy(dtype=float)
    self_pairs = np.zeros(n * n)
    inv = np.where(cnt > 0, 1.0 / np.where(cnt > 0, cnt, 1.0), 0.0)
    for ka, wa in sl:
        for kb, wb in sl:
            ok = (ka >= 0) & (ka < n) & (kb >= 0) & (kb < n)
            self_pairs += np.bincount(ka[ok] * n + kb[ok], weights=wa[ok] * wb[ok] * inv[ok], minlength=n * n)
    C = np.clip(Mx.T @ Mx - self_pairs.reshape(n, n), 0.0, None)
    diag = np.diag(C).copy()
    rows = C.sum(axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        self_share = np.where(rows > 0, diag / rows, np.nan)
        off = C - np.diag(diag)
        obs = off / off.sum(axis=1, keepdims=True)
        glob = np.tile(mass, (n, 1))
        np.fill_diagonal(glob, 0.0)
        glob = glob / glob.sum(axis=1, keepdims=True)
        oe = obs / glob
    return self_share, np.nan_to_num(obs), np.nan_to_num(oe), Mx


def top_neighbours(obs, oe, k, top=3, min_share=MIN_NEIGHBOUR_SHARE):
    """[(j, share, oe)] for label k: the most enriched neighbours among those with share >= min_share."""
    cand = [j for j in range(obs.shape[1]) if j != k and obs[k, j] >= min_share]
    cand.sort(key=lambda j: (-oe[k, j], -obs[k, j]))
    return [(int(j), float(obs[k, j]), float(oe[k, j])) for j in cand[:top]]


def unit_posteriors(Mx, min_mass=MIN_UNIT_MASS):
    """(P [units x n], kept unit index): each square's label mass as shares, for squares holding at least min_mass x
    the median labelled mass of a square (sparse squares at the tissue edge would otherwise rank first)."""
    tot = Mx.sum(axis=1)
    pos = tot[tot > 0]
    if not len(pos):
        return np.zeros((0, Mx.shape[1])), np.zeros(0, dtype=np.int64)
    keep = np.nonzero(tot >= min_mass * float(np.median(pos)))[0]
    return Mx[keep] / tot[keep, None], keep


def hotspot_neighbours(P, frac=0.01, n_nb=5, active=None, min_fold=1.0):
    """the earlier analysis code's neighbours on a unit x factor posterior matrix P (squares, or hexagons): for each
    factor k, its hotspots are the top max(1, round(frac x units)) units by P[:, k]; the enrichment of factor j is its
    mean posterior in those units over its mean in all units; k's neighbours are the n_nb most enriched j != k with
    enrichment above min_fold (the earlier analysis listed the top n_nb whatever their fold: min_fold=None). active: factors
    that get a list (default: those with any posterior). Returns {k: [(j, enrichment)]}."""
    N, K = P.shape
    out = {}
    if N == 0:
        return out
    n_hot = max(1, int(round(frac * N)))
    n_hot = min(n_hot, N)
    col_mean = P.mean(axis=0)
    active = range(K) if active is None else active
    for k in active:
        if not (P[:, k] > 0).any():
            continue
        hot = np.argpartition(-P[:, k], n_hot - 1)[:n_hot] if n_hot < N else np.arange(N)
        enr = P[hot].mean(axis=0) / np.maximum(col_mean, 1e-12)
        enr[k] = -1.0
        idx = [int(j) for j in np.argsort(-enr, kind="stable")
               if j != k and col_mean[j] > 0 and (min_fold is None or enr[j] > min_fold)][:n_nb]
        out[k] = [(j, float(enr[j])) for j in idx]
    return out


def attractor_counts(lists, K):
    """How often each factor appears in the other factors' neighbour lists ({k: [(j, ..)]}): an int array [K]."""
    cit = np.zeros(K, dtype=int)
    for k, nb in lists.items():
        for item in nb:
            j = int(item[0])
            if j != k and 0 <= j < K:
                cit[j] += 1
    return cit


def neighbour_context(df, lid, n, bin_um, frac, n_nb):
    """Square co-occurrence plus hotspot neighbours and the attractor baseline of one Layer in a molecule table:
    {self_share, squares {k: [(j, share, oe)]}, hotspots {k: [(j, enrichment)]}, cited_squares [n], cited_hotspots [n],
    mass [n], n_squares, n_units}."""
    self_share, obs, oe, Mx = neighbourhood(df, lid, n, bin_um)
    _, mass = layer_mass(df, lid, n)
    squares = {k: top_neighbours(obs, oe, k, n_nb) for k in range(n) if mass[k] > 0}
    P, keep = unit_posteriors(Mx)
    hot = hotspot_neighbours(P, frac, n_nb, active=[k for k in range(n) if mass[k] > 0])
    return {"self_share": self_share, "squares": squares, "hotspots": hot,
            "cited_squares": attractor_counts(squares, n), "cited_hotspots": attractor_counts(hot, n),
            "mass": mass, "n_squares": int(Mx.shape[0]), "n_units": int(len(keep))}


def decoded_markers(ds, ly, df, out, top_n=10, primary="Chi2", secondary="FoldChange", min_fc=1.5, max_pval=1e-3,
                    min_count=10, min_gene_total=100):
    """{factor: [genes]} from punkst de-chisq (commands.markers.run_dechisq) on the PMTiles pseudobulk of the
    decode layer in the context region, ranked like marker_genes (primary / secondary: the command's --primary-rank
    and --secondary-rank). Writes <out>.decoded.pseudobulk.tsv and
    <out>.decoded.dechisq.tsv. Returns (markers, [paths])."""
    from cartoagent.commands import markers as mk
    from cartoagent.tsv import read_tsv
    if not len(df):
        log.warning("%s: no molecules in the context region; no decoded markers", ly.id)
        return {}, []
    (t,) = SM.pseudobulk(ds, df, ly, hard=ly.hard).values()
    pb = t.set_index("gene")
    pb.columns = [int(c) for c in pb.columns]
    pb = pb.reindex(columns=range(max(int(ly.n_labels), len(pb.columns))), fill_value=0.0).astype(float)
    pb_path = Path(f"{out}.decoded.pseudobulk.tsv")
    mk.write_pseudobulk(pb, pb_path)
    res = mk.run_dechisq([pb_path], f"{out}.decoded.dechisq.tsv", min_fc=min_fc, max_pval=max_pval,
                         min_count=min_count, min_gene_total=min_gene_total)
    raw = Path(res["main"])
    paths = [str(pb_path), str(raw)]
    if not raw.exists():
        raise UserFixableError(f"punkst de-chisq wrote no {raw}")
    if raw.stat().st_size == 0:
        return {}, paths
    de = read_tsv(raw)
    if not len(de):
        return {}, paths
    de["gene"] = de["gene"].astype(str)
    de["factor"] = de["factor"].astype(str)
    de = de[de["FoldChange"].astype(float) >= min_fc]
    try:
        return S.marker_genes(de, primary, secondary, top_n), paths
    except ValueError as e:   # --primary-rank / --secondary-rank not a de-chisq column
        raise UserFixableError(f"--decoded-markers: {e} (punkst de-chisq output {raw})") from e


# =====================================================================================================
# formatting
# =====================================================================================================

def _f(v, d=4):
    v = float(v)
    return None if not np.isfinite(v) else round(v, d)


def _pct(v, d=0):
    return "NA" if v is None or not np.isfinite(v) else f"{100 * v:.{d}f}%"


def ctx_text(v):
    """One context layer's value for one factor."""
    if not v or not v.get("top"):
        return "no labelled molecules"
    tops = [f"{k} {t} {_pct(f)} (log2oe {oe:+.1f})" for k, t, f, oe in v["top"]]
    return f"coverage {_pct(v.get('coverage'))}; " + ", ".join(tops)


def _where(ds, p):
    if p["region"] == "sample":
        return f"Sample {ds.sample}"
    return f"the ROI groups {', '.join(p['groups'])} of Sample {ds.sample} (the context region)"


def _frac_text(frac):
    return f"{100 * frac:g}%"


# =====================================================================================================
# extensions
# =====================================================================================================

def _state(ctx):
    """The plan and the molecule table, computed once per evidence run and shared by the extensions (kept on ctx)."""
    st = getattr(ctx, "_spatial", None)
    if st is not None:
        return st
    p = plan(ctx.ds, ctx.layer, ctx.family, ctx.options)
    st = {"plan": p, "df": None, "n": int(ctx.layer.n_labels), "outputs": []}
    if p["region"] != "none" and (p["groups"] or p["layers"] or p["neighbor_um"] > 0 or p["decoded"]):
        st["df"] = load_context(ctx.ds, ctx.layer, p, refresh=bool(ctx.options.get("refresh")),
                                source=ctx.options.get("source") or "auto")
    ctx._spatial = st
    info = describe_plan(p)
    info["n_molecules_read"] = int(len(st["df"])) if st["df"] is not None else 0
    info["route"] = st["df"].attrs.get("route") if st["df"] is not None else None
    info["outputs"] = st["outputs"]
    ctx.evi["context"] = info
    return st


def _ids(ctx, n):
    """{k: factor id} for labels that have a factor line."""
    have = set(map(str, ctx.factors))
    return {k: str(k) for k in range(n) if str(k) in have}


def ext_roi(ctx):
    st = _state(ctx)
    p, df, n = st["plan"], st["df"], st["n"]
    if df is None or not p["groups"]:
        return None
    rctx = roi_context(df, ctx.layer.id, n, p["groups"])
    ctx.evi.setdefault("context", {})["roi_groups_measured"] = {
        g: {"n_rois": v["n_rois"], "molecule_share": _f(v["mol_share"]), "area_um2": round(v["area_um2"], 1)}
        for g, v in rctx.items()}
    desc = "; ".join(f"{g}: {v['n_rois']} region(s), {_pct(v['mol_share'], 2)} of molecules" for g, v in rctx.items())
    within = " in the context region" if p["region"] == "rois" else ""
    note = NOTE_ROI.format(where=_where(ctx.ds, p), roi_desc=desc, within=within)
    vals = {}
    for k, f in _ids(ctx, n).items():
        vals[f] = {g: (f"{_pct(v['share'][k], 1)} of mass, x{v['enrich'][k]:.1f}"
                       if np.isfinite(v["share"][k]) and np.isfinite(v["enrich"][k]) else "NA")
                   for g, v in rctx.items()}
    return "roi", note, vals


def ext_cell_context(ctx):
    st = _state(ctx)
    p, df, n = st["plan"], st["df"], st["n"]
    if df is None or not p["layers"]:
        return None
    cctx = cell_context(ctx.ds, df, ctx.layer, p["layers"], n)
    desc = "; ".join(f"{c.id} ({int(c.n_labels)} labels)" for c in p["layers"])
    note = NOTE_CTX.format(where=_where(ctx.ds, p), n=TAG_GENES, ctx_desc=desc)
    vals = {f: {c: ctx_text(v.get(k)) for c, v in cctx.items()} for k, f in _ids(ctx, n).items()}
    return "cell_context", note, vals


def write_attractors(nb, out):
    """<out>.attractors.tsv: factor mass_share self_share n_cited_hotspots n_cited_squares n_lists."""
    from cartoagent.tsv import write_tsv
    mass = nb["mass"]
    tot = mass.sum()
    n = len(mass)
    df = pd.DataFrame({"factor": np.arange(n), "mass_share": mass / tot if tot > 0 else np.nan,
                       "self_share": nb["self_share"], "n_cited_hotspots": nb["cited_hotspots"],
                       "n_cited_squares": nb["cited_squares"], "n_lists": len(nb["hotspots"])})
    path = Path(f"{out}.attractors.tsv")
    write_tsv(df, path)
    return path


def ext_neighbours(ctx):
    st = _state(ctx)
    p, df, n = st["plan"], st["df"], st["n"]
    if df is None or p["neighbor_um"] <= 0 or not len(df):
        return None
    nb = neighbour_context(df, ctx.layer.id, n, p["neighbor_um"], p["hotspot_frac"], p["neighbours"])
    st["outputs"].append(str(write_attractors(nb, ctx.out)))
    cit = nb["cited_hotspots"]
    n_lists = len(nb["hotspots"])
    note = NOTE_NB.format(where=_where(ctx.ds, p), um=f"{p['neighbor_um']:g}", frac=_frac_text(p["hotspot_frac"]))
    vals = {}
    for k, f in _ids(ctx, n).items():
        if nb["mass"][k] <= 0:
            vals[f] = {"self": "no decoded mass in the context region"}
            continue
        sq = ", ".join(f"{j} {_pct(s)} (x{e:.1f})" for j, s, e in nb["squares"].get(k, []))
        hs = ", ".join(f"{j} x{e:.1f} (cited by {int(cit[j])})" for j, e in nb["hotspots"].get(k, []))
        vals[f] = {"self": _pct(_f(nb["self_share"][k])), "squares": sq or "none above 2% of the neighbourhood",
                   "hotspots": hs or "none", "cited_by": f"{int(cit[k])} of {max(n_lists - 1, 0)}"}
    ctx.evi.setdefault("context", {})["neighbour_units"] = {"squares": nb["n_squares"], "hotspot_units": nb["n_units"]}
    return "neighbours", note, vals


def ext_decoded_markers(ctx):
    st = _state(ctx)
    p, df = st["plan"], st["df"]
    if df is None or not p["decoded"]:
        return None
    o = ctx.options
    dm, paths = decoded_markers(ctx.ds, ctx.layer, df, ctx.out, top_n=int(option(o, "top_n") or 10),
                                primary=option(o, "primary_rank") or "Chi2",
                                secondary=option(o, "secondary_rank") or "FoldChange",
                                min_fc=float(option(o, "min_fc")), max_pval=float(option(o, "max_pval")),
                                min_count=float(option(o, "min_count")),
                                min_gene_total=float(option(o, "min_gene_total")))
    st["outputs"] += paths
    shown = {pr["factor"]: set(pr["marker_genes"]) for pr in ctx.bundle.profiles}
    vals = {}
    for f, genes in dm.items():
        extra = [g for g in genes if g not in shown.get(f, set())]
        if extra:
            vals[f] = extra
    if not vals:
        return None
    return "decoded_markers", NOTE_DECODED.format(where=_where(ctx.ds, p)), vals


EXTENSIONS = (ext_roi, ext_cell_context, ext_neighbours, ext_decoded_markers)


def register():
    """Add the spatial additions to evidence.EXTENSIONS and rules 14-16 to evidence.AGENT_RULES (once)."""
    for fn in EXTENSIONS:
        E.register_extension(fn)
    for r in AGENT_RULES:
        if r not in E.AGENT_RULES:
            E.AGENT_RULES.append(r)


register()
