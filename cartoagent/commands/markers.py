"""`cartoagent markers`: marker genes per factor (label) of a layer, from the Catalog or from punkst `de-chisq`.

Modes (the first that applies):
  --published [model|sample]  the Catalog's published DE table of the model (`de`, or `shared_de` in a
                        Multi-sample dataset; `sample` = the Sample's own pixel-level table). Nothing is
                        recomputed. This is also the default when no ROI, pseudobulk or comparison is given.
  --compare [A B] / --rest    pairwise de-chisq per label: two pseudobulk files A B, two --roi (A then B),
                        or one --roi vs the rest of the Sample (whole Sample minus ROI, same source).
  --pseudobulk FILE / --roi   1-vs-rest de-chisq on a gene x label pseudobulk: the file, or the pseudobulk of
                        the ROI's molecules. Enrichment only (FoldChange = odds ratio >= --min-fc).
--rank-by fc ranks by |log2 fold_change| within each label (compare mode: within label x direction).

Pseudobulks are computed from the molecule table extracted from the Catalog's genes PMTiles
(cartoagent.molecules, cached per ROI) as sum(count * P) per (gene, K) over the top-k slots, K >= 0 (missing is
never a column; '<cell>-cell' layers use count). ROI and whole-Sample pseudobulks therefore come from one
source; the published pixel pseudobulk (`post`) is inflated relative to molecule counts and is never mixed in.
--source auto|pmtiles|fic picks the Route (docs/adr/0010): on a local Run directory 'auto' reads a decode Layer
from its FICTURE2 output (molecules.load_decode: the fic molecule table, every molecule of the region, unlabelled
ones included, as load_molecules gives); 'pmtiles' reproduces the public numbers. Each pseudobulk is cached per ROI as
pseudobulk.<layer>.<route>.tsv (+ .json: coverage, molecules, method), keyed on the concrete Route, never 'auto', and
reused only when it was made by the method this run would use (`punkst tiles2rois` or the molecule table; a cache
of an ROI with no method recorded, made before 2026-12-03, is made again). The method is in the Record
(params.method); both ROIs of a comparison (and --rest's whole Sample) use one Route. Ported from the earlier analysis
commands/markers.py pseudobulk.
A --pseudobulk/--compare file is `gene` (or `Feature`) then one column per K; `.gz` and spatula's `-1`
(missing) column are handled.

Outputs (next to --out):
  <out>.pseudobulk.tsv | <out>.<A>.pseudobulk.tsv <out>.<B>.pseudobulk.tsv   (computed inputs)
  <out>.dechisq.tsv [+ <out>.dechisq.1vsNeighbors.tsv]    raw punkst output (its pval column is empty)
  <out>.markers.tsv [+ <out>.neighbors.markers.tsv]        tidy:
      layer K name rank gene fold_change log10p chi2 count gene_total frac_in_K
      compare mode adds: label_a label_b count_a count_b factor_total_a factor_total_b direction low_n
      (fold_change > 1 means higher in A, the FIRST input; direction names the higher side)
  <out>.markers.provenance.json
"""

import json
import logging
import tempfile
import time
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import layers as laymod, lite as _lite, molecules as M, roi as roimod, summaries as S, tools
from cartoagent import figure_commands as FC
from cartoagent.cli import add_dataset_args, add_output_args, echo
from cartoagent.dataset import is_remote, open_from_args
from cartoagent.errors import UserFixableError
from cartoagent.tsv import read_tsv, write_tsv

log = logging.getLogger("cartoagent")

_rde = _lite.load("region_de", needs=("tidy_compare", "rank", "read_dechisq", "base_tidy", "MARKER_COLS"))
_pr = _lite.load("punkst_run", needs=("de_chisq_args", "de_chisq_pair_args"))

MARKER_COLS = _rde.MARKER_COLS
COMPARE_COLS = _rde.COMPARE_COLS
MIN_COUNT_DEFAULT = 10


def register(subparsers):
    p = subparsers.add_parser(
        "markers", help="marker genes per factor: the Catalog's published DE, or punkst de-chisq on ROI pseudobulks",
        description="Marker genes per factor (label) of a layer of one Sample. Without --roi, --pseudobulk or "
                    "--compare: the Catalog's published DE table of the model (nothing recomputed). With one "
                    "--roi (or --pseudobulk FILE): punkst de-chisq 1-vs-rest on the gene x label pseudobulk of "
                    "the ROI's molecules. With --compare (two --roi, or two pseudobulk files) or --rest (one "
                    "--roi vs the rest of the Sample): pairwise de-chisq within each label, fold_change > 1 "
                    "meaning higher in the first. Writes <out>.markers.tsv (layer K name rank gene fold_change "
                    "log10p chi2 count gene_total frac_in_K) plus the raw punkst table and provenance. For "
                    "conditional DE with unit-level variance (ROI vs ROI, Sample vs Sample) use `cartoagent de`.",
        **FC.help_example("markers"))
    add_dataset_args(p, positional=True)   # the Dataset is optional when only pseudobulk files are given
    add_output_args(p)
    p.add_argument("--layer", "--layers", "-l", dest="layer",
                   help="layer whose labels are tested (default: the --model): '<model>' is the per-molecule "
                        "decode, '<cell model>-cell' each molecule's cell cluster; see `cartoagent info`")
    p.add_argument("--published", nargs="?", const="model", choices=("model", "sample"), default=None,
                   help="use the Catalog's published DE table: 'model' (default; the fit-level table, shared by "
                        "every Sample of a Multi-sample dataset) or 'sample' (the Sample's own pixel-level table, "
                        "Multi-sample datasets only)")
    p.add_argument("--pseudobulk", metavar="FILE",
                   help="1-vs-rest de-chisq on this gene x label pseudobulk TSV instead of an ROI")
    p.add_argument("--compare", nargs="*", metavar="PB", default=None,
                   help="pairwise per label: two pseudobulk files A B, or no file with two --roi (A then B)")
    p.add_argument("--labels", help="names for A,B in compare mode (default: file stems or ROI names)")
    p.add_argument("--rest", action="store_true",
                   help="pairwise: the one --roi vs the rest of the Sample (needs the whole-Sample extract)")
    p.add_argument("--allow-remote-whole", action="store_true",
                   help="allow --rest on a remote Catalog: extracts the whole Sample's molecules from its genes "
                        "PMTiles (streams the full archive, often 1-2 GB; cached afterwards)")
    p.add_argument("--neighbors", type=int, default=0, metavar="K",
                   help="1-vs-rest with --roi or --pseudobulk: also test each label against its K most similar "
                        "labels (de-chisq --neighbor-k; writes <out>.neighbors.markers.tsv); an error with the "
                        "published DE table [0 = off]")
    p.add_argument("--min-fc", type=float, default=1.5,
                   help="fold change cutoff: odds ratio >= this in 1-vs-rest; >= this or <= 1/this in compare "
                        "mode [1.5]")
    p.add_argument("--max-pval", type=float, default=1e-3, help="p-value cutoff (log10p >= -log10 of it) [1e-3]")
    p.add_argument("--min-count", type=float, default=MIN_COUNT_DEFAULT,
                   help=f"min count of the gene in the label (de-chisq only) [{MIN_COUNT_DEFAULT}]")
    p.add_argument("--min-gene-total", type=float, default=None,
                   help="min total count per gene (de-chisq --min-count-per-feature) "
                        "[100 for a whole Sample, 20 with --roi or --compare]")
    p.add_argument("--min-factor-total", type=float, default=100,
                   help="compare mode: flag low_n when a label's total mass in A or B is below this [100]")
    p.add_argument("--rank-by", choices=("log10p", "fc"), default="log10p",
                   help="rank within each label by log10p (= chi2 order) or by effect size |log2 fold change| "
                        "(compare mode: per label and direction) [log10p]")
    p.add_argument("--top", type=int, default=20, help="keep the top N genes per label (0 = all) [20]")
    p.add_argument("--factors", "-k", help="comma list of labels K to report (default: all)")
    p.add_argument("--refresh", action="store_true", help="re-extract the molecules even when cached")
    S.add_source_arg(p)
    p.set_defaults(func=run)


# ---------------------------------------------------------------- pseudobulk I/O

def read_pseudobulk(path):
    """gene x label DataFrame (index gene, int columns K) from a pseudobulk TSV (.gz ok).
    Drops a `-1` (missing) column and non-integer columns other than the first."""
    df = read_tsv(path)
    df = df.set_index(df.columns[0])
    df.index = df.index.astype(str)
    df.index.name = "gene"
    keep = {}
    for c in df.columns:
        s = str(c).strip()
        if s.lstrip("-").isdigit():
            if int(s) >= 0:
                keep[c] = int(s)
        else:
            log.warning("%s: ignoring non-label column '%s'", path, c)
    if not keep:
        raise UserFixableError(f"{path}: no integer label columns (expected `gene 0 1 ..`)")
    dropped = [c for c in df.columns if str(c).strip() == "-1"]
    if dropped:
        log.info("%s: dropped the -1 (missing) column, mass %.1f", path, float(df[dropped].to_numpy().sum()))
    out = df[list(keep)].rename(columns=keep).astype(float)
    return out.reindex(columns=range(max(out.columns) + 1), fill_value=0.0)


def write_pseudobulk(pb, path):
    """Design format: `gene` then one column per K (punkst de-chisq reads it as is)."""
    out = pb.copy()
    out.columns = [str(c) for c in out.columns]
    return write_tsv(out.reset_index(), path, float_format="%.4f")


PB_SOURCE = {"pmtiles": "genes PMTiles molecules (sum count*P)",
             "fic": "Run directory FICTURE2 output (sum count*P)"}
MOLECULES = "molecule table"      # params.method when the pseudobulk is summed from the molecule table


def _empty_pb(n, route, method=None):
    pb = pd.DataFrame(columns=range(n), dtype=float)
    pb.index.name = "gene"
    pb.attrs.update(source=route, route=route, coverage=float("nan"), n_molecules=0, method=method)
    return pb


def pb_method(ds, ly, reg, route):
    """How the pseudobulk of a Layer over a Region is summed on this Route: S.TILES2ROIS when punkst can sum the ROI
    itself (summaries.roi_sums_unavailable), else MOLECULES (the molecule table)."""
    return S.TILES2ROIS if S.roi_sums_unavailable(ds, [ly], [reg], route) is None else MOLECULES


def cached_method(meta, ly, reg, route):
    """The method a cached pseudobulk was made by: the one its .json records. A cache made before 2026-12-03 records
    none; it is taken as MOLECULES where punkst could never sum it (the whole Sample, a Route other than pmtiles, a
    Layer that is not a decode Layer), and as unknown (None, so it is made again) for an ROI that punkst may have
    summed."""
    if meta.get("method"):
        return meta["method"]
    if reg.roi is None or route != "pmtiles" or getattr(ly, "kind", None) != "decode":
        return MOLECULES
    return None


def warn_hole(roi, method):
    """One warning when an ROI with a hole is summed from the molecule table, which reads its outer outline only and
    so also counts the molecules inside the hole. Returns the text (None when there is nothing to say)."""
    if roi is None or method != MOLECULES or not roimod.has_holes(roi.geom):
        return None
    text = (f"ROI {roi.name} has a hole, and this pseudobulk comes from the molecule table, which reads the outer "
            "outline only: the molecules inside the hole are counted too. punkst v0.1.6 with a decode Layer on the "
            "pmtiles Route leaves the hole out, which is correct.")
    log.warning("%s", text)
    return text


def pseudobulk(ds, ly, roi=None, refresh=False, source="auto"):
    """gene x K pseudobulk (index gene, int columns 0..n-1) of a layer over one ROI (Roi) or the whole Sample
    (roi=None), summed by summaries.pseudobulk. source: auto | pmtiles | fic (molecules.choose_source). A decode
    Layer is read with molecules.load_decode (the molecule table restricted to the Layer, on either Route), a
    '-cell' Layer with load_molecules. Cached as pseudobulk.<layer>.<route>.tsv (+ .json) in the region's cache
    folder; refresh recomputes it. attrs: source and route (the concrete Route), coverage (labelled mass / count of
    the molecules read), n_molecules, rows ('molecules'), method (S.TILES2ROIS or MOLECULES), cache. A cache is
    reused only when its method is the one this run would use (cached_method: a cache without a method, made
    before 2026-12-03, is made again only where punkst could have summed it).
    Empty (no rows) in dry-run or when the ROI holds no molecules. Ported from the earlier analysis code
    pseudobulk (cache name, route key)."""
    route = M.choose_source(ds, [ly], source)
    n = int(ly.n_labels)
    reg = M.regions([roi] if roi is not None else None)[0]
    path = None if tools.is_dry_run() else reg.dir(ds) / f"pseudobulk.{M.safe_name(ly.id)}.{route}.tsv"
    meta_path = None if path is None else path.with_suffix(".json")
    stamp = M.run_stamp(_run_sources(ds, ly)) if route == "fic" else None
    method = None if tools.is_dry_run() else pb_method(ds, ly, reg, route)
    meta = json.loads(meta_path.read_text()) if path is not None and path.exists() and meta_path.exists() else None
    # a cache written from a .bin dump (rows 'decoded', before 2026-11-09) left unlabelled molecules out: rebuild;
    # a cache made by another method, or with no method recorded where punkst could have summed it, counted other
    # molecules: rebuild
    made_by = None if meta is None else cached_method(meta, ly, reg, route)
    if meta is not None and not refresh and made_by != method:
        log.info("pseudobulk %s %s (%s): the cache %s was made by %s, this run sums by %s: made again", ly.id,
                 reg.name, route, path, made_by or "a method not recorded", method)
    if (meta is not None and not refresh and meta.get("run_stamp") == stamp and made_by == method
            and meta.get("rows", "molecules") == "molecules"):
        pb = read_pseudobulk(path)
        pb = pb.reindex(columns=range(max(n, len(pb.columns))), fill_value=0.0)
        meta.pop("run_stamp", None)
        meta["method"] = made_by
        _record_reads(ds, ly, route, meta)
        pb.attrs.update(meta, source=route, route=route, cache=str(path))
        log.info("pseudobulk %s %s (%s, %s): cached %s", ly.id, reg.name, route, method, path)
        pb.attrs["hole_warning"] = warn_hole(roi, method)
        return pb
    rois = [roi] if roi is not None else None
    if method == S.TILES2ROIS:
        # one `punkst tiles2rois` call sums the ROI (no molecule table); punkst decides which molecules are inside
        tabs, sums = S.pseudobulk_tiles2rois(ds, ly, [reg], hard=ly.hard, refresh=refresh)
        if not tabs:
            log.warning("%s: no molecules in %s", ds.name, roi.name)
            return _empty_pb(n, route, method)
        (t,) = tabs.values()
        pb = t.set_index("gene")
        pb.columns = [int(c) for c in pb.columns]
        pb = pb.reindex(columns=range(max(n, len(pb.columns))), fill_value=0.0).astype(float)
        f = sums.factors[sums.factors["K"] >= 0]
        total = sums.total(reg.name)
        meta = {"coverage": float(f["soft_mass"].sum() / total), "n_molecules": int(round(total)),
                "rows": "molecules", "method": S.TILES2ROIS}
        log.info("pseudobulk %s %s (%s, %s): %d molecules, mass %.1f, coverage %.3f", ly.id, reg.name, route,
                 S.TILES2ROIS, meta["n_molecules"], float(pb.to_numpy().sum()), meta["coverage"])
        write_pseudobulk(pb, path)
        meta_path.write_text(json.dumps({**meta, "run_stamp": stamp}) + "\n")
        pb = read_pseudobulk(path)
        pb = pb.reindex(columns=range(max(n, len(pb.columns))), fill_value=0.0)
        pb.attrs.update(meta, source=route, route=route, cache=str(path))
        return pb
    if ly.kind == "decode":
        df = M.load_decode(ds, ly, rois=rois, refresh=refresh, source=route)
    else:
        df = M.load_molecules(ds, rois=rois, layers=[ly], refresh=refresh, source=route)
    if tools.is_dry_run() or len(df) == 0:
        if not tools.is_dry_run():
            log.warning("%s: no molecules in %s", ds.name, roi.name if roi is not None else "the Sample")
        return _empty_pb(n, route, method)
    (t,) = S.pseudobulk(ds, df, ly, hard=ly.hard).values()
    pb = t.set_index("gene")
    pb.columns = [int(c) for c in pb.columns]
    pb = pb.reindex(columns=range(max(n, len(pb.columns))), fill_value=0.0).astype(float)
    cov = M.coverage(df, [ly])
    c = float(cov["coverage"].iloc[0]) if len(cov) else float("nan")
    rows = df.attrs.get("rows", "molecules")
    log.info("pseudobulk %s %s (%s, %s rows): %d molecules, mass %.1f, coverage %.3f", ly.id,
             reg.name, route, rows, len(df), float(pb.to_numpy().sum()), c)
    meta = {"coverage": c, "n_molecules": int(len(df)), "rows": rows, "method": method}
    write_pseudobulk(pb, path)
    meta_path.write_text(json.dumps({**meta, "run_stamp": stamp}) + "\n")
    # the values as the cache file holds them (4 decimals), so the first run gives the same numbers as a later
    # run that reads the cache
    pb = read_pseudobulk(path)
    pb = pb.reindex(columns=range(max(n, len(pb.columns))), fill_value=0.0)
    pb.attrs.update(meta, source=route, route=route, cache=str(path))
    pb.attrs["hole_warning"] = warn_hole(roi, method)
    return pb


def _methods(pbs, labels):
    """params.method of the pseudobulks the command summed: one method, or {label: method} when they differ."""
    got = {lab: pb.attrs.get("method") for lab, pb in zip(labels, pbs)}
    one = set(got.values())
    return one.pop() if len(one) == 1 else got


def _hole_notes(notes, pbs, labels):
    """notes['hole'] = {label: the warning of warn_hole} for the pseudobulks of an ROI with a hole summed from the
    molecule table (nothing when there is none)."""
    holes = {lab: pb.attrs.get("hole_warning") for lab, pb in zip(labels, pbs) if pb.attrs.get("hole_warning")}
    if holes:
        notes["hole"] = holes


def _run_sources(ds, ly):
    """The Run directory files a fic-Route pseudobulk of a Layer may rest on (their stamp invalidates the cache when
    one is re-written in place); nothing is recorded for provenance here."""
    if ly.kind == "decode":
        return [ds.pixel_decode(ly.model, record=False), ds.tiled_prefix(record=False)]
    return [ds.tiled_prefix(record=False), ds.cell_clusters(ly.model, record=False)]


def _record_reads(ds, ly, route, meta):
    """A cached pseudobulk of the fic Route still names the Run directory files it was built from in the provenance
    (the Dataset hooks record them)."""
    if route != "fic":
        return
    if ly.kind == "decode":
        ds.pixel_decode(ly.model)
        ds.tiled_prefix()
    else:
        ds.tiled_prefix()
        ds.cell_clusters(ly.model)


def rest_pseudobulk(whole, roi_pb):
    """whole - ROI (clamped at 0), aligned on genes and labels."""
    genes = whole.index.union(roi_pb.index)
    a = whole.reindex(index=genes, fill_value=0.0)
    b = roi_pb.reindex(index=genes, columns=a.columns, fill_value=0.0)
    d = a - b
    neg = float((d < -1e-6).to_numpy().sum())
    if neg:
        log.warning("rest pseudobulk: %d negative cells clamped to 0", int(neg))
    return d.clip(lower=0.0)


# ---------------------------------------------------------------- de-chisq

def run_dechisq(inputs, out_tsv, min_fc=1.5, max_pval=1e-3, min_count=10, min_gene_total=100, neighbors=0):
    """punkst de-chisq on 1 (1-vs-rest) or 2 (pairwise) plain-TSV pseudobulks. Returns {kind: path}."""
    thr = dict(min_fc=min_fc, max_pval=max_pval, min_count=min_count, min_gene_total=min_gene_total)
    if len(inputs) == 1:    # the argument lists are cartoagent-lite's (punkst_run)
        tools.run(["punkst", *_pr.de_chisq_args(inputs[0], out_tsv, neighbors=neighbors, **thr)])
    else:
        tools.run(["punkst", *_pr.de_chisq_pair_args(inputs[0], inputs[1], out_tsv, **thr)])
    out = {"main": Path(out_tsv)}
    if len(inputs) == 1 and neighbors:
        out["neighbors"] = Path(str(out_tsv).removesuffix(".tsv") + ".1vsNeighbors.tsv")
    return out


def _punkst_input(pb, tmpdir, name):
    p = Path(tmpdir) / f"{name}.tsv"
    write_pseudobulk(pb, p)
    return p


# Ranking, reading de-chisq's table and the tidy table of a pairwise comparison are cartoagent-lite's
# (cartoagent_lite/region_de.py; docs/adr/0022-cartoagent-lite-is-the-base.md).

def _rank(df, keys, rank_by, top):
    """Rank rows within `keys` by log10p (then chi2), or by effect size |log2 fold_change| (then log10p)."""
    return _rde.rank(df, keys, rank_by, top, note=log.info)


def _read_dechisq(raw):
    """punkst de-chisq output; an empty file (no row passed the cutoffs) gives an empty table."""
    try:
        return _rde.read_dechisq(raw)
    except _rde.RegionDeError as e:
        raise UserFixableError(str(e)) from None


def _base_tidy(raw, layer_id, names):
    try:
        return _rde.base_tidy(raw, layer_id, names)
    except _rde.RegionDeError as e:
        raise UserFixableError(str(e)) from None


def tidy_markers(raw, pb, layer_id, names, rank_by="log10p", top=20, factors=None):
    """Tidy 1-vs-rest de-chisq output (count = gene count in K from the pseudobulk, or NA)."""
    t, _ = _base_tidy(raw, layer_id, names)
    if factors is not None:
        t = t[t["K"].isin(factors)]
    if pb is not None:
        t["count"] = [float(pb.at[g, k]) if g in pb.index and k in pb.columns else np.nan
                      for g, k in zip(t["gene"], t["K"])]
    else:
        t["count"] = np.nan
    t["frac_in_K"] = t["count"] / t["gene_total"]
    t = _rank(t, ["K"], rank_by, top)
    return t[MARKER_COLS + ["frac_in_K"]]


def tidy_compare(raw, pb_a, pb_b, label_a, label_b, layer_id, names, rank_by="log10p", top=20,
                 factors=None, min_factor_total=100):
    """Tidy pairwise de-chisq output. fold_change > 1: higher in A (the first input). cartoagent-lite's
    region_de.tidy_compare."""
    try:
        return _rde.tidy_compare(raw, pb_a, pb_b, label_a, label_b, layer_id, names, rank_by, top, factors,
                                 min_factor_total, note=log.info)
    except _rde.RegionDeError as e:
        raise UserFixableError(str(e)) from None


def tidy_published(de, layer_id, names, rank_by="log10p", top=20, factors=None, min_fc=1.5, max_pval=1e-3):
    """Tidy a published `gene factor Chi2 pval FoldChange gene_total log10pval` table (count NA). cartoagent-lite's
    programs.tidy_published."""
    pg = _lite.load("programs", needs=("tidy_published", "ProgramsError"))
    try:
        return pg.tidy_published(de, layer_id, names, rank_by, top, factors, min_fc, max_pval, note=log.info)
    except pg.ProgramsError as e:
        raise UserFixableError(str(e)) from None


# ---------------------------------------------------------------- argument helpers

def _factors(s):
    if not s:
        return None
    try:
        return [int(x) for x in s.split(",") if x.strip()]
    except ValueError:
        raise UserFixableError(f"--factors must be a comma list of integers, got '{s}'") from None


def _labels(args, default):
    if not args.labels:
        return default
    lab = [x.strip() for x in args.labels.split(",") if x.strip()]
    if len(lab) != 2:
        raise UserFixableError("--labels needs two names A,B")
    return [M.safe_name(x) for x in lab]


def _stem(path):
    n = Path(path).name
    for suf in (".gz", ".tsv", ".pseudobulk"):
        n = n.removesuffix(suf)
    return M.safe_name(n)


def _stems(files):
    """Labels from file stems, minus a shared dotted prefix ('g.A.pseudobulk.tsv' -> 'A')."""
    parts = [_stem(f).split(".") for f in files]
    while all(len(q) > 1 for q in parts) and len({q[0] for q in parts}) == 1:
        parts = [q[1:] for q in parts]
    labs = [".".join(q) for q in parts]
    return labs if len(set(labs)) == len(labs) else [_stem(f) for f in files]


def _mode(args):
    if args.published:
        return "published"
    if args.compare is not None or args.rest:
        return "compare"
    if args.pseudobulk or args.roi:
        return "1-vs-rest"
    return "published"


# ---------------------------------------------------------------- command

def run(args):
    t0 = time.time()
    out = tools.ensure_parent(args.out)
    factors = _factors(args.factors)
    mode = _mode(args)
    published = args.published or ("model" if mode == "published" else None)
    files_only = bool(args.pseudobulk and mode == "1-vs-rest") or bool(args.compare and len(args.compare) == 2)
    ds = None
    if args.dataset or args.dataset_pos:
        ds = open_from_args(args)
    elif not files_only:
        raise UserFixableError("a Dataset is required unless --pseudobulk FILE or --compare A B files are given")
    ly = None
    if ds is not None:
        layer = args.layer or ds.model
        if layer is None:
            ds.entry(None)   # several models: AmbiguousError with the model ids as choices
        ly = laymod.resolve(ds, layer)
    layer_id = ly.id if ly is not None else (args.layer or "layer")
    names = ly.names if ly is not None else {}
    if ly is not None:   # stored Catalog names in the table while the Runbook has draft names: say so once
        from cartoagent.commands.composition import warn_stored_names
        warn_stored_names(ds, [layer_id])
    outputs, inputs, notes = [], {}, {}
    if ds is not None:
        inputs.update(dataset=None, sample=ds.sample, model=ds.model, layer=layer_id)
    rois = list(args.roi or [])
    min_gt = args.min_gene_total
    if min_gt is None:
        min_gt = 20 if (rois or mode == "compare") else 100
    thr = dict(min_fc=args.min_fc, max_pval=args.max_pval, min_count=args.min_count, min_gene_total=min_gt)
    params = dict(thr, mode=mode, rank_by=args.rank_by, top=args.top, factors=factors)
    res = None

    if mode == "published":
        if rois or args.pseudobulk:
            raise UserFixableError("--published reads the Catalog's table; drop --roi/--pseudobulk (or drop "
                                   "--published to test the ROI)")
        if args.neighbors:
            raise UserFixableError(
                "--neighbors runs punkst de-chisq 1-vs-rest with --neighbor-k, but without --roi or --pseudobulk "
                "markers reads the Catalog's published DE table, which has no neighbour test: pass --roi (or "
                "--pseudobulk FILE, e.g. a whole-Sample table from `cartoagent pseudobulk`) to run de-chisq")
        ignored = [o for o, given in (("--min-gene-total", args.min_gene_total is not None),
                                      ("--min-count", args.min_count != MIN_COUNT_DEFAULT)) if given]
        if ignored:
            log.warning("%s ignored: de-chisq cutoffs do not apply to the published DE table; pass --roi or "
                        "--pseudobulk to run de-chisq with them", " and ".join(ignored))
            notes["ignored_options"] = ignored
        de = ds.de(ly.model, level=published)
        if de is None:
            hint = (" (per-Sample tables exist only in a Multi-sample dataset; use --published model)"
                    if published == "sample" else " (pass --roi to compute markers in a region)")
            raise UserFixableError(f"no published {published}-level DE table for {ly.model} in "
                                   f"{ds.name}/{ds.sample}{hint}")
        if mode == "published" and not args.published:
            log.info("no --roi/--pseudobulk/--compare: the Catalog's published DE table (%s level) of %s",
                     published, ly.model)
        inputs["published_de"] = str(ds.table_path(ly.model, "de", published))
        t = tidy_published(de, layer_id, names, args.rank_by, args.top, factors, args.min_fc, args.max_pval)
        params.update(published_level=published)
        params.pop("min_gene_total"), params.pop("min_count")
        if tools.is_dry_run():   # no tool runs here; a dry run writes nothing
            return _dry(ds)
    else:
        with tempfile.TemporaryDirectory(prefix="cartoagent-markers-") as tmp:
            if mode == "compare":
                pbs, labs = _compare_inputs(args, ds, ly, rois, outputs, inputs, notes)
                if notes.get("methods") is not None:
                    params["method"] = notes.pop("methods")
                if pbs is None:   # dry-run: show de-chisq on the pseudobulks a real run would write
                    run_dechisq([f"{out}.{lab}.pseudobulk.tsv" for lab in labs], f"{out}.dechisq.tsv", **thr)
                    return _dry(ds)
                label_a, label_b = _labels(args, labs)
                files = [_punkst_input(pb, tmp, f"in{i}") for i, pb in enumerate(pbs)]
                res = run_dechisq(files, f"{out}.dechisq.tsv", **thr)
                if tools.is_dry_run():
                    return _dry(ds)
                t = tidy_compare(res["main"], pbs[0], pbs[1], label_a, label_b, layer_id, names,
                                 args.rank_by, args.top, factors, args.min_factor_total)
                params.update(label_a=label_a, label_b=label_b, min_factor_total=args.min_factor_total,
                              direction="fold_change > 1 means higher in label_a (the first input)")
            else:
                if args.pseudobulk:
                    pb = read_pseudobulk(args.pseudobulk)
                    inputs["pseudobulk"] = str(args.pseudobulk)
                else:
                    if len(rois) > 1:
                        raise UserFixableError("1-vs-rest markers take one --roi; use --compare for two")
                    r = roimod.load_roi(rois[0])
                    pb = pseudobulk(ds, ly, r, args.refresh, source=args.source)
                    if tools.is_dry_run():   # show de-chisq on the pseudobulk a real run would write
                        run_dechisq([f"{out}.pseudobulk.tsv"], f"{out}.dechisq.tsv", neighbors=args.neighbors,
                                    **thr)
                        return _dry(ds)
                    _check_nonempty(pb, r.name)
                    write_pseudobulk(pb, f"{out}.pseudobulk.tsv")
                    outputs.append(f"{out}.pseudobulk.tsv")
                    inputs.update(roi={"name": r.name, "file": str(rois[0]), "hash": roimod.roi_hash(r)},
                                  pseudobulk_source=PB_SOURCE[pb.attrs["route"]], route=pb.attrs["route"])
                    notes.update(coverage=pb.attrs.get("coverage"), n_molecules=pb.attrs.get("n_molecules"),
                                 rows=pb.attrs.get("rows"))
                    params["method"] = pb.attrs.get("method")
                    if pb.attrs.get("hole_warning"):
                        notes["hole"] = pb.attrs["hole_warning"]
                res = run_dechisq([_punkst_input(pb, tmp, "in")], f"{out}.dechisq.tsv",
                                  neighbors=args.neighbors, **thr)
                if tools.is_dry_run():
                    return _dry(ds)
                t = tidy_markers(res["main"], pb, layer_id, names, args.rank_by, args.top, factors)
                if "neighbors" in res:
                    tn = tidy_markers(res["neighbors"], pb, layer_id, names, args.rank_by, args.top, factors)
                    write_tsv(tn, f"{out}.neighbors.markers.tsv")
                    outputs += [str(res["neighbors"]), f"{out}.neighbors.markers.tsv"]
                    params["neighbor_k"] = args.neighbors
        outputs.insert(0, str(res["main"]))
    write_tsv(t, f"{out}.markers.tsv")
    outputs.append(f"{out}.markers.tsv")
    params["elapsed_s"] = round(time.time() - t0, 2)
    notes["n_rows"] = len(t)
    if ds is not None:   # after the reads, so the Run directory files read are listed
        inputs["dataset"] = S.dataset_record(ds, inputs.get("route"))
    prov = tools.write_provenance(out, kind="markers", inputs=inputs, outputs=outputs, params=params, notes=notes)
    summary = summarize(t, mode)
    _echo(ds, layer_id, mode, published, params, summary, outputs, prov)
    return {"dataset": ds.name if ds else None, "sample": ds.sample if ds else None, "layer": layer_id,
            "mode": mode, "route": inputs.get("route"), "published_level": published if mode == "published" else None,
            "label_a": params.get("label_a"), "label_b": params.get("label_b"),
            "n_rows": int(len(t)), "outputs": [str(o) for o in outputs],
            "provenance": str(prov) if prov else None, "coverage": notes.get("coverage"),
            "ignored_options": notes.get("ignored_options", []), "factors": summary}


def _dry(ds):
    return {"dry_run": True, "dataset": ds.name if ds else None, "sample": ds.sample if ds else None,
            "commands": tools.commands_run()}


def _check_nonempty(pb, name):
    if len(pb.index) == 0 or float(pb.to_numpy().sum()) <= 0:
        raise UserFixableError(f"ROI {name} holds no labeled molecules of this Sample (check its coordinates "
                               "against the Sample's bbox with `cartoagent info`)")


def _compare_inputs(args, ds, ly, rois, outputs, inputs, notes):
    """([pb_a, pb_b], [label_a, label_b]) for --compare files, --compare with two ROIs, or --rest.
    (None, labels) in dry-run (the labels name the pseudobulk files a real run writes)."""
    files = args.compare or []
    if files:
        if len(files) != 2:
            raise UserFixableError("--compare takes exactly two pseudobulk files (or none with two --roi)")
        if rois or args.rest:
            raise UserFixableError("--compare A B files cannot be combined with --roi or --rest")
        inputs["pseudobulks"] = [str(f) for f in files]
        pbs = [read_pseudobulk(f) for f in files]
        pbs[0], pbs[1] = pbs[0].align(pbs[1], join="outer", fill_value=0.0)
        return pbs, _stems(files)
    if ds is None:
        raise UserFixableError("--compare without files needs a Dataset and two --roi (or one with --rest)")
    rs = [roimod.load_roi(r) for r in rois]
    route = M.choose_source(ds, [ly], getattr(args, "source", "auto"))   # one Route for both sides
    if args.rest:
        if len(rs) != 1:
            raise UserFixableError("--rest needs exactly one --roi")
        whole_ref = ds.genes_pmtiles() if route == "pmtiles" else None
        if whole_ref is not None and is_remote(whole_ref) and not args.allow_remote_whole and not tools.is_dry_run():
            raise UserFixableError("--rest extracts the whole Sample from the remote genes PMTiles (often 1-2 GB); "
                                   "pass --allow-remote-whole, or compare two ROIs (--compare with two --roi)")
        a = pseudobulk(ds, ly, rs[0], args.refresh, source=route)
        whole = pseudobulk(ds, ly, None, args.refresh, source=route)
        if tools.is_dry_run():
            return None, [M.safe_name(rs[0].name), "rest"]
        _check_nonempty(a, rs[0].name)
        pbs, labs = [a, rest_pseudobulk(whole, a)], [M.safe_name(rs[0].name), "rest"]
        notes["methods"] = _methods([a, whole], [labs[0], "whole"])
        _hole_notes(notes, [a], labs[:1])
        notes["rest"] = "whole-Sample pseudobulk minus ROI pseudobulk (same molecule source), clamped at 0"
        notes["coverage"] = {labs[0]: a.attrs.get("coverage"), "whole": whole.attrs.get("coverage")}
        notes["rows"] = {labs[0]: a.attrs.get("rows"), "whole": whole.attrs.get("rows")}
    else:
        if len(rs) != 2:
            raise UserFixableError("--compare without files needs exactly two --roi (A then B)")
        pbs = [pseudobulk(ds, ly, r, args.refresh, source=route) for r in rs]
        labs = [M.safe_name(r.name) for r in rs]
        if labs[0] == labs[1]:
            labs = [labs[0] + "_a", labs[1] + "_b"]
        if tools.is_dry_run():
            return None, labs
        for pb, r in zip(pbs, rs):
            _check_nonempty(pb, r.name)
        notes["methods"] = _methods(pbs, labs)
        _hole_notes(notes, pbs, labs)
        notes["coverage"] = {lab: pb.attrs.get("coverage") for lab, pb in zip(labs, pbs)}
        notes["rows"] = {lab: pb.attrs.get("rows") for lab, pb in zip(labs, pbs)}
    pbs[0], pbs[1] = pbs[0].align(pbs[1], join="outer", fill_value=0.0)
    for pb, lab in zip(pbs, labs):
        write_pseudobulk(pb, f"{args.out}.{lab}.pseudobulk.tsv")
        outputs.append(f"{args.out}.{lab}.pseudobulk.tsv")
    inputs.update(rois=[{"name": r.name, "file": str(f), "hash": roimod.roi_hash(r)} for r, f in zip(rs, rois)],
                  pseudobulk_source=PB_SOURCE[route], route=route)
    return pbs, labs


# ---------------------------------------------------------------- reporting

def summarize(t, mode, n=10):
    """[{K, name, [direction], genes: [...], fold_change: [...]}] per label (and direction in compare mode),
    in the table's rank order."""
    keys = ["K", "direction"] if mode == "compare" else ["K"]
    out = []
    for key, g in t.groupby(keys, sort=True):
        key = key if isinstance(key, tuple) else (key,)
        g = g.sort_values("rank").head(n)
        d = {"K": int(key[0]), "name": str(g["name"].iloc[0])}
        if mode == "compare":
            d["direction"] = str(key[1])
            d["low_n"] = bool(g["low_n"].any())
        d["genes"] = g["gene"].astype(str).tolist()
        d["fold_change"] = [round(float(x), 3) for x in g["fold_change"]]
        out.append(d)
    return out


def _echo(ds, layer_id, mode, published, params, summary, outputs, prov):
    head = f"markers   {ds.name + '  sample ' + str(ds.sample) if ds else '(pseudobulk files)'}  layer {layer_id}  "
    if mode == "published":
        head += f"(Catalog's published DE, {published} level)"
    elif mode == "compare":
        head += (f"(de-chisq pairwise: {params['label_a']} vs {params['label_b']}; fold_change > 1 = higher in "
                 f"{params['label_a']})")
    else:
        head += "(de-chisq 1-vs-rest)"
    echo(head)
    if not summary:
        echo("  no gene passed the cutoffs (--min-fc, --max-pval, --min-count, --min-gene-total)")
    for s in summary:
        lab = f"{s['K']:>3}  {s['name'][:30]:<30}"
        if mode == "compare":
            lab += f" {s['direction'][:16]:<16}" + (" low_n" if s["low_n"] else "      ")
        echo(f"  {lab} " + ", ".join(f"{g} ({fc:.2g})" for g, fc in zip(s["genes"][:8], s["fold_change"][:8])))
    for o in outputs + ([prov] if prov else []):
        echo(str(o))
