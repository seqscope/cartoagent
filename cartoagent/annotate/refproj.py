"""Project the labels of a Layer onto a single-cell reference: which reference cell type does each label look like?

Ported from the earlier analysis code (written for multi-sample factor vetting, first used on a brain
Xenium dataset). The reference is a local gene x cell type table: the user's own, or one built from the CELLxGENE
Census by `annotate reference build` (cartoagent.annotate.census, from the earlier code), which writes the TSV
and the sidecar JSON read here (docs/adr/0008). Over the genes the label profiles and the reference share:

- similarity: Pearson r between the label's and each type's log1p(CP10k) profile after centring every gene on its
  mean over the reference types, so genes that are high everywhere do not dominate. The best and second type, and
  the margin between them;
- mixture: non-negative least squares of the label's CP10k profile on the type profiles (weights normalised to sum
  1), the top three components. A label that is one cell type loads one type; a program or a spatial mixture spreads
  over several;
- with a split reference (every column '<type> | normal' or '<type> | disease'): types are merged (the mean of their
  halves) for r and the mixture, and disease_minus_normal is r(type | disease) - r(type | normal) for the best type,
  a hint (not a test) that the label resembles the disease-state cells.

A label's projection is evidence for its name, not a verdict: programs shared across cell types, spatial niches and
technical factors have no single-type match, and a reference's own labels are coarse. The reference is a cohort, not
this tissue's donors.

Changes from the source:
- any gene x type TSV is read (first column genes, one numeric column per type; type x gene is transposed when the
  genes are in the header); duplicated genes are summed, as the earlier code summed Census features;
- each type is rescaled to CP10k over the shared genes, like the label side (the source took the reference as CP10k
  over the panel, which is the same for a reference built on the panel);
- the call thresholds (min_r, min_margin, min_weight) were set on one dataset, so they have no default here
  (docs/adr/0006-parameter-files.md): flags or `reference.*` in a Parameter file, else exit 4; --no-call leaves the
  call out. --min-nuclei applies only when a sidecar JSON gives nuclei per type (the earlier code's
  <name>.json); without it no type is left out;
- a label with no counts on the shared genes gets 'no mass' instead of a spurious best type.
"""

import hashlib
import json
import logging
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

from cartoagent import params as parmod
from cartoagent.annotate import schema as SC
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

MODULE = "reference"                # Parameter file module
KEY = SC.REFERENCE_KEY              # evidence extension key
SPLIT = " | "
NORMAL, DISEASE = "normal", "disease"
MIX_SHOW = 0.05                     # CONVENTION: mixture lists components with weight >= 0.05 (the earlier code)
MIX_TOP = 3                         # CONVENTION: the top three mixture components (the earlier code)
MIN_GENES = 50
PROV_MIN_GENES = ("INHERITED: the earlier analysis code refused fewer than 50 shared genes; a sanity floor "
                  "for a correlation over genes, not tuned on data")
NO_MATCH = "no single-type match"
NO_MASS = "no mass"

# the earlier analysis's values, named in the help and the exit-4 message (never used as defaults)
SOURCE_VALUES = ("the earlier analysis used min_r 0.3, min_margin 0.05, min_weight 0.6 and min_nuclei 1000, set on one "
                 "single-nucleus brain reference (PsychAD DLPFC)")
CAVEAT = ("The reference is a cohort, not this tissue's donors: a match says the label resembles that reference "
          "cell type, not that its cells come from the reference's donors. Programs shared across cell types, spatial "
          "niches and technical factors have no single-type match, and the reference's labels are coarse: the "
          "projection is evidence for a name, not a verdict.")


# ---------------------------------------------------------------- reading

def read_reference(path):
    """gene x type DataFrame (float) of a reference TSV (.tsv or .tsv.gz; first column genes, then one numeric
    column per type). Duplicated genes are summed. Negative values exit 4."""
    from cartoagent.tsv import read_tsv
    p = Path(str(path)).expanduser()
    if not p.is_file():
        raise UserFixableError(f"reference not found: {p}")
    try:
        df = read_tsv(p)
    except (OSError, ValueError, pd.errors.ParserError) as e:
        raise UserFixableError(f"cannot read the reference {p}: {e}") from e
    if df.shape[1] < 3:
        raise UserFixableError(f"{p}: a reference needs a gene column and at least two cell type columns")
    first = df.columns[0]
    df[first] = df[first].astype(str)
    df = df.set_index(first)
    bad = [c for c in df.columns if not pd.api.types.is_numeric_dtype(df[c])]
    if bad:
        raise UserFixableError(f"{p}: non-numeric column(s) {', '.join(map(str, bad[:5]))}: a reference is a gene x "
                               "cell type table of counts or normalised expression (not log)")
    df = df.astype(float).fillna(0.0)
    if (df.to_numpy() < 0).any():
        raise UserFixableError(f"{p}: negative values: give counts or normalised expression, not log or centred "
                               "values")
    df.columns = [str(c) for c in df.columns]
    df.index.name = "gene"
    return df.groupby(level=0).sum()


def sidecar_path(path):
    """<ref>.json next to <ref>.tsv[.gz] (the earlier code's provenance file)."""
    name = Path(str(path)).name
    for ext in (".tsv.gz", ".tsv", ".txt.gz", ".txt"):
        if name.endswith(ext):
            return Path(str(path)).with_name(name[:-len(ext)] + ".json")
    return Path(str(path)).with_name(name + ".json")


def read_sidecar(path):
    """The sidecar JSON of a reference ({} when absent): {types: {type: {nuclei, donors}}, ...}."""
    sp = sidecar_path(path)
    if not sp.is_file():
        return {}
    try:
        meta = json.loads(sp.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise UserFixableError(f"cannot read the reference's sidecar {sp}: {e}") from e
    if not isinstance(meta, dict):
        raise UserFixableError(f"{sp}: expected a JSON object")
    meta["_path"] = str(sp)
    return meta


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def orient(ref, genes):
    """The reference as gene x type: transposed when the profile genes are in its header rather than its index."""
    genes = set(map(str, genes))
    in_index = len(genes & set(ref.index))
    in_cols = len(genes & set(ref.columns))
    if in_cols > in_index:
        log.info("reference: genes are in the header; reading it as type x gene")
        out = ref.T
        out.index.name = "gene"
        return out.groupby(level=0).sum()
    return ref


def base_type(t):
    return t.split(SPLIT)[0]


def filter_types(ref, meta, min_nuclei=None):
    """(ref, dropped base types): with min_nuclei, leave out types with fewer nuclei (merged over a split), as the
    source did. Needs the sidecar's nuclei per type."""
    if min_nuclei is None:
        return ref, []
    types = (meta or {}).get("types") or {}
    if not types:
        raise UserFixableError("--min-nuclei needs the nuclei per type: a sidecar JSON next to the reference "
                               "({\"types\": {type: {\"nuclei\": n}}}); without one, leave --min-nuclei out")
    missing = [t for t in ref.columns if t not in types or "nuclei" not in (types[t] or {})]
    if missing:
        raise UserFixableError(f"reference sidecar: no nuclei count for type(s) {', '.join(missing[:5])}")
    tot = {}
    for t in ref.columns:
        tot[base_type(t)] = tot.get(base_type(t), 0) + int(types[t]["nuclei"])
    keep = [t for t in ref.columns if tot[base_type(t)] >= min_nuclei]
    dropped = sorted({base_type(t) for t in ref.columns if t not in keep})
    return ref[keep], dropped


# ---------------------------------------------------------------- projection

def _corr(x, Y):
    """Pearson r of vector x with each column of Y."""
    x = x - x.mean()
    Y = Y - Y.mean(0)
    return (x @ Y) / np.maximum(np.linalg.norm(x) * np.linalg.norm(Y, axis=0), 1e-12)


def project(profiles, ref, thresholds=None, min_genes=MIN_GENES):
    """Project every label of `profiles` (gene x label counts) onto `ref` (gene x type).

    thresholds: {min_r, min_margin, min_weight} for the call, or None (no call / basis columns).
    Returns (DataFrame with the REFERENCE_COLUMNS that apply, info {n_genes, types, split, ...})."""
    from scipy.optimize import nnls
    prof = profiles.copy()
    prof.index = prof.index.map(str)
    prof.columns = [str(c) for c in prof.columns]
    ref = orient(ref, prof.index)
    genes = sorted(set(ref.index) & set(prof.index))
    if len(genes) < min_genes:
        raise UserFixableError(f"only {len(genes)} genes are shared by the label profiles and the reference (at least "
                               f"{min_genes} needed): check that both use the same gene symbols")
    types = [str(t) for t in ref.columns]
    split = all(SPLIT in t for t in types)
    base = [base_type(t) for t in types] if split else types
    merged = list(dict.fromkeys(base))
    if len(merged) < 2:
        raise UserFixableError("the reference needs at least two cell types")
    R = ref.loc[genes, types].to_numpy(dtype=float)
    R = R / np.maximum(R.sum(0, keepdims=True), 1e-12) * 1e4          # gene x type, CP10k over the shared genes
    F = prof.loc[genes].to_numpy(dtype=float)
    F = np.nan_to_num(F)
    Fc = F / np.maximum(F.sum(0, keepdims=True), 1e-12) * 1e4         # gene x label, CP10k
    Lr, Lf = np.log1p(R), np.log1p(Fc)
    mu = Lr.mean(1, keepdims=True)
    Zr, Zf = Lr - mu, Lf - mu
    if split:                                                         # merged type = mean of its halves
        Rm = np.array([R[:, [i for i, b in enumerate(base) if b == m]].mean(1) for m in merged]).T
    else:
        Rm = R
    Zm = np.log1p(Rm) - np.log1p(Rm).mean(1, keepdims=True)
    states = {t.split(SPLIT, 1)[1] for t in types} if split else set()
    hint = split and {NORMAL, DISEASE} <= states
    if split and not hint:
        log.warning("reference split into %s: disease_minus_normal needs '| normal' and '| disease' columns",
                    ", ".join(sorted(states)))
    cols = [c for c, _ in SC.REFERENCE_COLUMNS
            if (c not in ("call", "basis") or thresholds) and (c != "disease_minus_normal" or hint)]
    rows = []
    for j, f in enumerate(prof.columns):
        if F[:, j].sum() <= 0:
            row = {"factor": f, "best_type": NO_MASS, "r": np.nan, "second_type": "", "r2": np.nan,
                   "margin": np.nan, "mixture": "", "mixture_top_weight": np.nan}
            if thresholds:
                row.update(call=NO_MASS, basis="")
            if hint:
                row["disease_minus_normal"] = np.nan
            rows.append(row)
            continue
        r = _corr(Zf[:, j], Zm)
        o = np.argsort(-r)
        w, _ = nnls(Rm, Fc[:, j])
        w = w / w.sum() if w.sum() > 0 else w
        top = np.argsort(-w)[:MIX_TOP]
        row = {"factor": f, "best_type": merged[o[0]], "r": round(float(r[o[0]]), 3),
               "second_type": merged[o[1]], "r2": round(float(r[o[1]]), 3),
               "margin": round(float(r[o[0]] - r[o[1]]), 3),
               "mixture": "; ".join(f"{merged[t]}:{w[t]:.2f}" for t in top if w[t] >= MIX_SHOW),
               "mixture_top_weight": round(float(w[top[0]]), 2)}
        if thresholds:
            # the call: a type only when the evidence is clear. Small or mixed labels correlate weakly with every
            # type (near-ties), so fall back to a dominant NNLS component
            if r[o[0]] >= thresholds["min_r"] and r[o[0]] - r[o[1]] >= thresholds["min_margin"]:
                row["call"], row["basis"] = merged[o[0]], "correlation"
            elif w[top[0]] >= thresholds["min_weight"]:
                row["call"], row["basis"] = merged[top[0]], "mixture"
            else:
                row["call"], row["basis"] = NO_MATCH, ""
        if hint:
            rs = _corr(Zf[:, j], Zr)
            b = merged[o[0]]
            d = [i for i, t in enumerate(types) if t == f"{b}{SPLIT}{DISEASE}"]
            n = [i for i, t in enumerate(types) if t == f"{b}{SPLIT}{NORMAL}"]
            row["disease_minus_normal"] = round(float(rs[d[0]] - rs[n[0]]), 3) if d and n else np.nan
        rows.append(row)
    df = pd.DataFrame(rows).reindex(columns=cols)
    info = {"n_genes": len(genes), "n_types": len(merged), "types": merged, "split": bool(split),
            "split_states": sorted(states), "disease_minus_normal": bool(hint), "call": bool(thresholds)}
    return df, info


# ---------------------------------------------------------------- options, plan and the evidence extension

HELP_R = ("--reference call: r of the best type at least this (no default: set on one dataset; " + SOURCE_VALUES +
          "; or reference.min_r in --params)")
HELP_MARGIN = "--reference call: r - r2 at least this (no default; or reference.min_margin in --params)"
HELP_WEIGHT = ("--reference call when r is unclear: the top mixture weight at least this (no default; or "
               "reference.min_weight in --params)")
HELP_NUCLEI = ("leave out reference types with fewer nuclei (merged over a split; a sparse type's profile is mostly "
               "ambient RNA and can win spuriously). Needs a sidecar <ref>.json with nuclei per type (or "
               "reference.min_nuclei in --params); default: keep every type")


def add_options(g, prefix=""):
    """The projection options on an argparse group (prefix '' for `annotate reference`)."""
    g.add_argument("--reference-name", "--ref-name", dest="reference_name", default=None, metavar="NAME",
                   help="short name of the reference in the outputs and the prompt (default: the file name)")
    g.add_argument("--min-r", type=float, default=None, help=HELP_R)
    g.add_argument("--min-margin", type=float, default=None, help=HELP_MARGIN)
    g.add_argument("--min-weight", type=float, default=None, help=HELP_WEIGHT)
    g.add_argument("--no-call", action="store_true",
                   help="leave out the call and basis columns (then no threshold is needed)")
    g.add_argument("--min-nuclei", type=int, default=None, help=HELP_NUCLEI)
    g.add_argument("--min-genes", type=int, default=None,
                   help=f"fewest shared genes for a projection [{MIN_GENES}: the earlier analysis's sanity floor]")
    return g


def plan(options):
    """Read the reference and resolve every value before any Catalog input is read (exit 4 early). Returns a
    SimpleNamespace(path, name, ref, meta, sha256, thresholds, min_nuclei, min_genes, gates, dropped) or None when
    no --reference is given."""
    o = dict(options or {})
    path = o.get("reference")
    if not path:
        return None
    P = parmod.load(o.get("params") or [], args=SimpleNamespace(**o))
    thresholds = None
    if not o.get("no_call"):
        thresholds = {k: float(P.get(MODULE, k, flag=f"--{k.replace('_', '-')}"))
                      for k in ("min_r", "min_margin", "min_weight")}
    min_nuclei = P.get(MODULE, "min_nuclei", flag="--min-nuclei", default=parmod.UNMEASURED)
    min_nuclei = None if parmod.is_unmeasured(min_nuclei) or min_nuclei is None else int(min_nuclei)
    min_genes = int(P.get(MODULE, "min_genes", flag="--min-genes", default=MIN_GENES, provenance=PROV_MIN_GENES))
    p = Path(str(path)).expanduser()
    ref = read_reference(p)
    meta = read_sidecar(p)
    ref, dropped = filter_types(ref, meta, min_nuclei)
    name = o.get("reference_name") or Path(p.name.split(".")[0]).name
    return SimpleNamespace(path=str(p), name=name, ref=ref, meta=meta, sha256=sha256(p), thresholds=thresholds,
                           min_nuclei=min_nuclei, min_genes=min_genes, gates=P.report(), dropped=dropped)


def describe(pl, info=None):
    """The provenance record of a projection (ADR 0008: the reference named with its source)."""
    rec = {"name": pl.name, "path": pl.path, "sha256": pl.sha256, "n_types_read": int(pl.ref.shape[1]),
           "n_genes_read": int(pl.ref.shape[0]), "dropped_types": pl.dropped, "min_nuclei": pl.min_nuclei,
           "thresholds": pl.thresholds, "min_genes": pl.min_genes, "caveat": CAVEAT}
    if pl.meta:
        rec["sidecar"] = pl.meta.get("_path")
        rec["source"] = {k: v for k, v in pl.meta.items() if k not in ("types", "_path", "datasets")}
    if info:
        rec.update({k: info[k] for k in ("n_genes", "n_types", "split", "disease_minus_normal") if k in info})
    return rec


NOTE = (
    "- cartoagent.reference: how the label's profile matches the cell types of the single-cell reference {name} "
    "({n_types} types{split}, {n_genes} shared genes). r = Pearson correlation of log1p(CP10k) profiles after "
    "centring every gene on its mean over the reference types (genes high everywhere do not dominate); best_type and "
    "second_type with r and r2, margin = r - r2. mixture = non-negative least squares of the label's CP10k profile "
    "on the type profiles, weights summing to 1 (top {top} types with weight >= {show}); mixture_top_weight near 1 = "
    "one type, spread = a mixture or a program shared across types.{call}{dmn} {caveat}")


def note_text(pl, info):
    call = ""
    if pl.thresholds:
        t = pl.thresholds
        call = (f" call = best_type when r >= {t['min_r']:g} and margin >= {t['min_margin']:g} (basis correlation), "
                f"else the top mixture type when its weight >= {t['min_weight']:g} (basis mixture), else "
                f"'{NO_MATCH}' (this run's thresholds).")
    dmn = (" disease_minus_normal = r(best type | disease) - r(best type | normal), a hint, not a test."
           if info.get("disease_minus_normal") else "")
    split = ", split normal / disease and merged for r and the mixture" if info.get("split") else ""
    return NOTE.format(name=pl.name, n_types=info["n_types"], split=split, n_genes=info["n_genes"], top=MIX_TOP,
                       show=f"{MIX_SHOW:g}", call=call, dmn=dmn, caveat=CAVEAT)


def write_projection(df, out):
    from cartoagent.tsv import write_tsv
    path = Path(f"{out}.reference.tsv")
    write_tsv(df, path, float_format="%.4g")
    return path


def factor_values(df):
    """{label: {column: value}} for the prompt (NaN and empty values left out)."""
    out = {}
    for r in df.to_dict("records"):
        f = str(r.pop("factor"))
        out[f] = {k: (v.item() if hasattr(v, "item") else v) for k, v in r.items()
                  if not (v is None or (isinstance(v, float) and not np.isfinite(v)) or v == "")}
    return out


def ext_reference(ctx):
    """evidence extension (key "reference"): None unless --reference. Projects the profile matrix the evidence read
    (the model matrix, the cluster pseudobulk or the Layer's PMTiles pseudobulk) and writes <out>.reference.tsv."""
    o = ctx.options or {}
    if not o.get("reference"):
        return None
    pl = o.get("_reference_plan") or plan(o)
    matrix = getattr(ctx.bundle, "matrix", None)
    if matrix is None or not len(matrix.columns):
        log.warning("--reference: no profile matrix for %s; no projection", ctx.layer.id)
        ctx.evi["reference"] = dict(describe(pl), note="no profile matrix: not projected", outputs=[])
        return None
    df, info = project(matrix, pl.ref, pl.thresholds, pl.min_genes)
    path = write_projection(df, ctx.out)
    ctx.evi["reference"] = dict(describe(pl, info), outputs=[str(path)], gates=pl.gates)
    vals = factor_values(df)
    return KEY, note_text(pl, info), {f: v for f, v in vals.items() if f in set(map(str, ctx.factors))}


def register():
    """Add the multi-sample addition and the reference projection to evidence.EXTENSIONS (once, in that order)."""
    from cartoagent.annotate import evidence as E
    E.register_extension(SC.ext_samples)
    E.register_extension(ext_reference)


register()
