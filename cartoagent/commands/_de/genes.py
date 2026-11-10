"""`cartoagent de genes`: label-free gene DE between two regions of one Sample (no factors, no cell types).

  de genes DATASET -r A -r B -o PREFIX                         ROI A vs ROI B; contrast A_vs_B
  de genes DATASET -r A --background sampled -o PREFIX         an area-weighted random sample of the rest of the
                                                               tissue vs ROI A; contrast background_vs_A

Direction convention (as in punkst and the other `de` commands): contrast A_vs_B, log2fc > 0 means HIGHER IN B;
`direction` names the higher side. With --background the background is A and the ROI is B, as the whole-Sample
reference of `de region` is, so log2fc > 0 means higher in the ROI.

Why Python and not punkst (checked on punkst 0294f8d, 2026-11-03):
  - conditional-de-region-pixel tests within each factor. It also adds every molecule into a union slice and a
    PairwiseBinomRobust statistic over grid units (statUnion), which is the label-free test this command needs, but
    it never writes that statistic out (runConditionalPixelTests takes it and does not use it).
  - A one-factor annotation is not available: the Catalog's genes PMTiles carry the decodes' own K/P columns, and
    with --K 1 punkst skips every molecule whose label is not factor 0 (k >= K), so the test would not be label-free.
    Writing an indexed single-molecule annotation with one factor would need a punkst file writer cartoagent lacks.
  - de-chisq on two one-column pseudobulks (the region totals) runs, but it is the pooled chi-square test, which
    treats every molecule as independent: the inflated test, not the block test.
  So the block test is stats.quasi_poisson_block (primary) and the pooled count test stats.pooled_binomial is
  reported beside it, both from cartoagent/stats.py (docs/adr/0002). Proposed to the punkst developers: write the
  union slice of conditional-de-region-pixel (one row per gene, all factors pooled); this command then wraps it.

Method (carto-ops-custom scripts/roi_story.py de, scripts/roi_bins.py, scripts/roi_de.py):
  - molecules: molecules.load_molecules without labels, on the Route of --source (docs/adr/0010): the Sample's
    genes_all PMTiles, or a local Run directory's tiled molecules (auto: those when present); a molecule counts in an
    ROI when it lies inside the polygon (edge points count, as punkst counts them). Control probes (Blank,
    NegControl, ..., the roi_de.py pattern) are dropped from the genes and the library sizes unless
    --keep-control-probes.
  - blocks: --block-um squares of the Sample's global grid (floor(x / block), floor(y / block)); each region's
    molecules are summed per block (an ROI's edge blocks hold only the molecules inside the ROI). Blocks are kept
    in a canonical order (by x, then y), so the tables and the seeded draws below do not depend on the order in
    which exports arrive or on the hash seed.
  - background (--background sampled): an area-weighted random sample of the tissue. The Sample's bbox is cut into
    --bg-box-um squares on the block grid (the side rounded to a whole number of blocks, so every block of a box
    is whole); the squares are visited in a seeded random order and the first --bg-boxes that hold molecules
    outside ROI A are kept (rejection sampling of glass, as roi_bins.py draws zoom-18 tiles). Molecules inside ROI
    A are left out of the background, so no molecule is in both groups (roi_de.py kept them; for a large ROI that
    biases the test towards no difference).
  - two ROIs that overlap: molecules in both are left out of both when there are at most max(10, 1e-4 x the
    smaller region's molecules) of them (a shared edge); more is an error (roi_story.py).
  - tests, per gene with count_a + count_b >= --min-total: block = quasi-Poisson rate ratio over the blocks of both
    regions (exposure = the block's total count; Pearson dispersion pooled over both regions, floored at 1), so
    neighbouring molecules do not count as independent evidence; pooled = two-sided binomial test of count_a given
    count_a + count_b at the library ratio (every molecule independent: anti-conservative for genes that cluster in
    space). log10p and fdr come from --test (default block); both tests are always in the table.
    fdr = Benjamini-Hochberg over the tested genes (from log10p; an underflowed p counts as the smallest).

Outputs (next to --out):
  <out>.<A>_vs_<B>.tidy.tsv   gene count_a count_b cpm_a cpm_b log2fc dispersion z log10p fdr direction
                              test log10p_block fdr_block log10p_pooled fdr_pooled
                              (cpm = count per million molecules of the region; dispersion and z are the block
                              model's; log2fc = log2((b + 0.5) / total_b) - log2((a + 0.5) / total_a))
  <out>.<A>_vs_<B>.blocks.tsv group bx by x0 y0 total   (the blocks tested, in their canonical order)
  <out>.background.boxes.tsv  rank xmin ymin xmax ymax molecules   (--background sampled: the boxes kept)
  <out>.de.provenance.json
"""

import logging
import math
import re
import time

import numpy as np
import pandas as pd
from scipy import sparse

from cartoagent import molecules as M, roi as roimod, stats as ST, tools
from cartoagent.cli import add_dataset_args, add_output_args, echo
from cartoagent.dataset import open_from_args
from cartoagent.errors import UserFixableError
from cartoagent.tsv import write_tsv

log = logging.getLogger("cartoagent")

TIDY_COLS = ["gene", "count_a", "count_b", "cpm_a", "cpm_b", "log2fc", "dispersion", "z", "log10p", "fdr",
             "direction"]
EXTRA_COLS = ["test", "log10p_block", "fdr_block", "log10p_pooled", "fdr_pooled"]
TESTS = ("block", "pooled")
#: Control probes (carto-ops-custom scripts/roi_de.py CONTROL): not genes, dropped from genes and library sizes.
CONTROL = re.compile(r"^(blank|negcontrol|negprb|neg_|sys|unassigned|deprecated|antisense|intergenic|"
                     r"falsecode|negative)", re.I)
BG_LABEL = "background"
SIG_FDR, SIG_LOG2FC = 0.05, 1.0   # the summary's count of strong genes (roi_story.py de_summary: q < 0.05, |log2fc| >= 1)


def register(sub):
    g = sub.add_parser(
        "genes", help="label-free gene DE between two regions of one Sample (spatial block test)",
        description="Gene DE between two regions of one Sample without any factor or cell labels: ROI A vs ROI B "
                    "(-r A -r B), or an area-weighted random sample of the rest of the tissue vs one ROI (-r A "
                    "--background sampled). Molecules are summed in --block-um squares; the block test "
                    "(quasi-Poisson over blocks, cartoagent stats) is the primary one and the pooled count test "
                    "(every molecule independent, inflated) is reported beside it. punkst has no label-free "
                    "region test yet (see the module docstring). Contrast A_vs_B: log2fc > 0 means higher in B; "
                    "with --background, A is the background and B the ROI.")
    add_dataset_args(g, model=False, positional=True)
    for a in g._actions:
        if "--roi" in a.option_strings:
            a.help = ("ROI GeoJSON (one ROI per file). Give two (A then B), or one with --background sampled")
    add_output_args(g)
    g.add_argument("--background", choices=("sampled",), default=None,
                   help="compare the one -r ROI with an area-weighted random sample of the rest of the tissue")
    g.add_argument("--block-um", type=float, default=50.0,
                   help="block side in µm: the unit over which the dispersion is measured [50; INHERITED: the "
                        "carto-ops-custom roi_story.py default, an author setting, not calibrated on a dataset]")
    g.add_argument("--test", choices=TESTS, default="block",
                   help="which test gives log10p, fdr and the summary [block]; the other is reported beside it")
    g.add_argument("--min-total", type=float, default=10.0,
                   help="test a gene when count_a + count_b reaches this [10; INHERITED: the carto-ops-custom "
                        "roi_story.py default, an author setting, not calibrated on a dataset]")
    g.add_argument("--bg-boxes", type=int, default=120,
                   help="--background sampled: number of tissue boxes drawn [120; INHERITED: the carto-ops-custom "
                        "roi_bins.py --bg-tiles default, a sampling size, not calibrated on a dataset]")
    g.add_argument("--bg-box-um", type=float, default=150.0,
                   help="--background sampled: box side in µm, rounded to a whole number of blocks [150; "
                        "CONVENTION: about one zoom-18 PMTiles tile (152.9 µm), the unit roi_bins.py drew]")
    g.add_argument("--seed", type=int, default=0, help="--background sampled: seed of the box order [0]")
    g.add_argument("--bg-label", default=BG_LABEL, help=f"name of the background group [{BG_LABEL}]")
    g.add_argument("--keep-control-probes", action="store_true",
                   help="keep control probes (Blank, NegControl, ...) as genes and in the library sizes")
    g.add_argument("--source", choices=M.SOURCES, default="auto",
                   help="where to read the molecules from: auto (a local Run directory's FICTURE2 output when it "
                        "has the molecule file <s>.tiled.tsv, else the Catalog's genes PMTiles), pmtiles (the "
                        "Catalog's PMTiles; reproduces the public numbers), fic (only the FICTURE2 output; exit 4 "
                        "when it is missing)")
    g.set_defaults(func=run)
    return g


# ---------------------------------------------------------------- binning (pure)

def block_keys(x, y, block_um):
    """(bx, by) int64: the block of each point on the global grid of side block_um."""
    return (np.floor(np.asarray(x, float) / block_um).astype(np.int64),
            np.floor(np.asarray(y, float) / block_um).astype(np.int64))


def bin_blocks(x, y, gene_idx, count, n_genes, block_um):
    """Sum molecules into blocks. Returns (keys, X): keys an (n_blocks, 2) int64 array of (bx, by) sorted by bx then
    by (the canonical order: the same whatever the order of the molecules), X a CSR blocks x n_genes count matrix.
    Blocks without molecules do not appear."""
    bx, by = block_keys(x, y, block_um)
    if len(bx) == 0:
        return np.zeros((0, 2), np.int64), sparse.csr_matrix((0, n_genes), dtype=np.float64)
    keys, inv = np.unique(np.column_stack([bx, by]), axis=0, return_inverse=True)
    X = sparse.csr_matrix((np.asarray(count, float), (inv.ravel(), np.asarray(gene_idx, np.int64))),
                          shape=(len(keys), n_genes), dtype=np.float64)
    X.sum_duplicates()
    return keys, X


def box_side(bg_box_um, block_um):
    """Box side: bg_box_um rounded to the nearest whole number of blocks (at least one)."""
    return block_um * max(1, int(round(bg_box_um / block_um)))


def candidate_boxes(bbox, side, seed):
    """Every side x side square of the grid (origins at multiples of side) that meets bbox, in a seeded random
    order: an (n, 4) array of (xmin, ymin, xmax, ymax). The order depends only on bbox, side and seed."""
    x0, y0, x1, y1 = map(float, bbox)
    ix = np.arange(math.floor(x0 / side), math.ceil(x1 / side))
    iy = np.arange(math.floor(y0 / side), math.ceil(y1 / side))
    gx, gy = np.meshgrid(ix, iy, indexing="ij")
    org = np.column_stack([gx.ravel(), gy.ravel()]).astype(float) * side
    boxes = np.column_stack([org, org + side])
    return boxes[np.random.default_rng(seed).permutation(len(boxes))]


def in_box(x, y, box):
    """Half-open box membership [xmin, xmax) x [ymin, ymax): a molecule on a shared edge belongs to one box."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    return (x >= box[0]) & (x < box[2]) & (y >= box[1]) & (y < box[3])


def sample_background(load_box, boxes, n_boxes, exclude=None, dry_run=False):
    """Area-weighted random background: visit `boxes` in order, keep the first n_boxes whose molecules (inside the
    box, outside `exclude`, an Roi) are not empty. load_box(box) -> DataFrame with x, y, gene, count.
    Returns (molecules DataFrame with a `box` rank column, kept boxes as rows (xmin, ymin, xmax, ymax, molecules),
    boxes tried). In dry-run only the first n_boxes boxes are visited (to show their exports)."""
    frames, kept, tried = [], [], 0
    for box in (boxes[:n_boxes] if dry_run else boxes):
        if len(kept) >= n_boxes:
            break
        tried += 1
        df = load_box(tuple(float(v) for v in box))
        if df is None or not len(df):
            continue
        keep = in_box(df["x"], df["y"], box)
        if exclude is not None and keep.any():
            keep &= ~roimod.contains_xy(exclude, df["x"].to_numpy(float), df["y"].to_numpy(float))
        df = df[keep]
        n = float(pd.to_numeric(df["count"], errors="coerce").fillna(0).sum()) if len(df) else 0.0
        if n <= 0:
            continue
        frames.append(df.assign(box=len(kept)))
        kept.append((*map(float, box), n))
    mol = (pd.concat(frames, ignore_index=True) if frames
           else pd.DataFrame({"x": [], "y": [], "gene": [], "count": [], "box": []}))
    return mol, kept, tried


# ---------------------------------------------------------------- tests (pure)

def gene_codes(genes_a, genes_b, keep_controls=False):
    """(sorted gene list, codes_a, codes_b): codes index the list, -1 for a dropped control probe."""
    ga, gb = np.asarray(genes_a, dtype=str), np.asarray(genes_b, dtype=str)
    names = sorted(set(ga) | set(gb))
    if not keep_controls:
        names = [g for g in names if not CONTROL.match(g)]
    pos = {g: i for i, g in enumerate(names)}
    return (names, np.array([pos.get(g, -1) for g in ga], np.int64), np.array([pos.get(g, -1) for g in gb], np.int64))


def gene_tests(blocks_a, blocks_b, genes, label_a, label_b, min_total=10.0, test="block"):
    """Label-free DE table of two regions from their blocks x genes counts (see the module docstring).
    Returns the tidy DataFrame (TIDY_COLS + EXTRA_COLS), sorted by log10p (descending) then gene; attrs total_a,
    total_b, n_blocks_a, n_blocks_b, genes_tested."""
    if test not in TESTS:
        raise UserFixableError(f"--test {test}: one of {', '.join(TESTS)}")
    MA, MB = sparse.csr_matrix(blocks_a, dtype=np.float64), sparse.csr_matrix(blocks_b, dtype=np.float64)
    if MA.shape[0] == 0 or MB.shape[0] == 0:
        raise UserFixableError(f"no molecules in {label_a if MA.shape[0] == 0 else label_b}: nothing to compare")
    try:
        q = ST.quasi_poisson_block(MA, MB)
    except ValueError as err:   # a region whose blocks hold no counted molecule
        raise UserFixableError(f"{label_a} vs {label_b}: {err}") from None
    NA, NB = q.attrs["total_a"], q.attrs["total_b"]
    p = ST.pooled_binomial(q["count_a"], NA, q["count_b"], NB)
    keep = (q["count_a"] + q["count_b"]).to_numpy() >= min_total
    t = pd.DataFrame({"gene": np.asarray(genes, dtype=str)[keep]})
    t["count_a"] = q["count_a"].to_numpy()[keep]
    t["count_b"] = q["count_b"].to_numpy()[keep]
    t["cpm_a"] = t["count_a"] / NA * 1e6
    t["cpm_b"] = t["count_b"] / NB * 1e6
    t["log2fc"] = q["log2fc"].to_numpy()[keep]
    t["dispersion"] = q["dispersion"].to_numpy()[keep]
    t["z"] = q["z"].to_numpy()[keep]
    t["log10p_block"] = q["log10p"].to_numpy()[keep]
    t["log10p_pooled"] = p["log10p"].to_numpy()[keep]
    t["fdr_block"] = ST.bh_from_log10p(t["log10p_block"])
    t["fdr_pooled"] = ST.bh_from_log10p(t["log10p_pooled"])
    t["log10p"] = t[f"log10p_{test}"]
    t["fdr"] = t[f"fdr_{test}"]
    t["direction"] = np.where(t["log2fc"] > 0, label_b, np.where(t["log2fc"] < 0, label_a, "none"))
    t["test"] = test
    t = t.sort_values(["log10p", "gene"], ascending=[False, True], kind="mergesort").reset_index(drop=True)
    t = t[TIDY_COLS + EXTRA_COLS]
    t.attrs.update(total_a=float(NA), total_b=float(NB), n_blocks_a=int(MA.shape[0]), n_blocks_b=int(MB.shape[0]),
                   genes_tested=int(keep.sum()))
    return t


def drop_overlap(in_b_of_a, in_a_of_b, n_a, n_b, label_a, label_b):
    """roi_story.py rule for two ROIs: molecules in both are left out of both when they are few (a shared edge),
    else an error. in_b_of_a: mask over A's molecules inside B (and in_a_of_b the reverse). Returns the counts."""
    overlap = int(max(in_b_of_a.sum(), in_a_of_b.sum()))
    if overlap > max(10, 1e-4 * min(n_a, n_b)):
        raise UserFixableError(f"ROIs {label_a} and {label_b} share {overlap} molecules: they overlap; give two "
                               "disjoint ROIs (or use --background sampled for one ROI vs the rest)")
    if overlap:
        log.warning("%s and %s: %d molecule(s) on the shared edge left out of both", label_a, label_b, overlap)
    return overlap


# ---------------------------------------------------------------- CLI

def _molecules(df):
    """x, y (float), gene (str), count (float) of a load_molecules frame."""
    if df is None or not len(df):
        return np.zeros(0), np.zeros(0), np.zeros(0, dtype=str), np.zeros(0)
    return (df["x"].to_numpy(float), df["y"].to_numpy(float), df["gene"].astype(str).to_numpy(),
            pd.to_numeric(df["count"], errors="coerce").fillna(0).to_numpy(float))


def _roi_molecules(ds, roi, route="pmtiles"):
    """Molecules of one ROI (the export of the ROI on `route`), inside the polygon."""
    df = M.load_molecules(ds, rois=[roi], layers=[], source=route)
    if len(df):
        df = df[roimod.contains_xy(roi, df["x"].to_numpy(float), df["y"].to_numpy(float))]
    return df


def _blocks_table(groups, block_um):
    rows = []
    for lab, (keys, X) in groups.items():
        tot = np.asarray(X.sum(1)).ravel()
        for (bx, by), n in zip(keys, tot):
            rows.append((lab, int(bx), int(by), bx * block_um, by * block_um, n))
    return pd.DataFrame(rows, columns=["group", "bx", "by", "x0", "y0", "total"])


def _summary(t, label_a, label_b, test, top=12):
    """Totals, the number of strong genes (fdr < SIG_FDR, |log2fc| >= SIG_LOG2FC) by each test, and the top genes
    of each side by the block z (roi_story.py de_summary)."""
    def strong(col, sign):
        return t[(t[f"fdr_{col}"] < SIG_FDR) & (sign * t["log2fc"] >= SIG_LOG2FC)]

    out = {"label_a": label_a, "label_b": label_b, "test": test, "genes_tested": int(len(t)),
           "total_a": t.attrs.get("total_a"), "total_b": t.attrs.get("total_b"),
           "n_blocks_a": t.attrs.get("n_blocks_a"), "n_blocks_b": t.attrs.get("n_blocks_b")}
    for name in TESTS:
        out[f"up_in_b_{name}"] = int(len(strong(name, +1)))
        out[f"up_in_a_{name}"] = int(len(strong(name, -1)))
    main = test
    up_b = strong(main, +1).sort_values("z", ascending=False, kind="mergesort")
    up_a = strong(main, -1).sort_values("z", ascending=True, kind="mergesort")
    out["top_b"] = [str(g) for g in up_b["gene"].head(top)]
    out["top_a"] = [str(g) for g in up_a["gene"].head(top)]
    return out


def run(args):
    t0 = time.time()
    ds = open_from_args(args)
    out = tools.ensure_parent(args.out)
    if args.block_um <= 0 or not math.isfinite(args.block_um):
        raise UserFixableError(f"--block-um {args.block_um}: give a block side > 0 µm")
    if args.background is None and len(args.roi) != 2:
        raise UserFixableError("de genes needs two --roi (A then B), or one --roi with --background sampled")
    if args.background is not None and len(args.roi) != 1:
        raise UserFixableError("--background sampled compares one --roi with the rest of the tissue; give one --roi")
    if args.bg_boxes < 1:
        raise UserFixableError("--bg-boxes must be >= 1")
    rois = [roimod.load_roi(r) for r in args.roi]
    dry = tools.is_dry_run()
    route = M.choose_source(ds, [], getattr(args, "source", "auto"))
    inputs = {"dataset": None, "route": route,
              "genes_pmtiles": (str(ds.genes_pmtiles()) if route == "pmtiles" and ds.genes_pmtiles() is not None
                                else None),
              "rois": {r.name: str(r.source) for r in rois}}
    boxes_kept, tried, side = None, None, None
    if args.background is None:
        a_roi, b_roi = rois
        label_a, label_b = M.safe_name(a_roi.name), M.safe_name(b_roi.name)
        if label_a == label_b:
            label_a, label_b = f"{label_a}_a", f"{label_b}_b"
        da, db = _roi_molecules(ds, a_roi, route), _roi_molecules(ds, b_roi, route)
        if not dry:
            xa, ya, *_ = _molecules(da)
            xb, yb, *_ = _molecules(db)
            in_b = roimod.contains_xy(b_roi, xa, ya) if len(xa) else np.zeros(0, bool)
            in_a = roimod.contains_xy(a_roi, xb, yb) if len(xb) else np.zeros(0, bool)
            if drop_overlap(in_b, in_a, len(xa), len(xb), label_a, label_b):
                da, db = da[~in_b], db[~in_a]
    else:
        b_roi = rois[0]
        label_b = M.safe_name(b_roi.name)
        label_a = M.safe_name(args.bg_label)
        if label_a == label_b:
            raise UserFixableError(f"the ROI is named like the background ({label_a}); pass another --bg-label")
        db = _roi_molecules(ds, b_roi, route)
        side = box_side(args.bg_box_um, args.block_um)
        cands = candidate_boxes(ds.bbox(), side, args.seed)
        da, boxes_kept, tried = sample_background(
            lambda box: M.load_molecules(ds, bbox=box, layers=[], source=route), cands, args.bg_boxes, exclude=b_roi,
            dry_run=dry)
        inputs["background"] = {"boxes_candidate": int(len(cands)), "boxes_tried": int(tried),
                                "boxes_kept": len(boxes_kept), "box_um": side, "seed": args.seed}
    contrast = f"{label_a}_vs_{label_b}"
    inputs["dataset"] = ds.provenance_record(route=route)
    params = {"test": args.test, "source": getattr(args, "source", "auto"), "route": route,
              "block_um": args.block_um, "min_total": args.min_total,
              "background": args.background, "bg_boxes": args.bg_boxes if args.background else None,
              "bg_box_um": side, "seed": args.seed if args.background else None,
              "keep_control_probes": bool(args.keep_control_probes),
              "direction": f"log2fc > 0 means higher in {label_b}"}
    if dry:
        return {"dry_run": True, "commands": tools.commands_run(), "dataset": ds.name, "sample": ds.sample,
                "contrast": contrast, "route": route}
    if args.background is not None and not boxes_kept:
        raise UserFixableError(f"no background box of {side:g} µm held molecules outside {label_b} after {tried} "
                               "tries; check the Sample's bbox and --bg-box-um")
    if args.background is not None and len(boxes_kept) < args.bg_boxes:
        log.warning("background: only %d of %d boxes hold molecules outside %s (all %d candidate boxes tried)",
                    len(boxes_kept), args.bg_boxes, label_b, tried)
    xa, ya, ga, ca = _molecules(da)
    xb, yb, gb, cb = _molecules(db)
    genes, ia, ib = gene_codes(ga, gb, args.keep_control_probes)
    n_ctrl = int((ia < 0).sum() + (ib < 0).sum())
    if n_ctrl:
        log.info("left out %d control-probe molecule rows (--keep-control-probes keeps them)", n_ctrl)
    ka, XA = bin_blocks(xa[ia >= 0], ya[ia >= 0], ia[ia >= 0], ca[ia >= 0], len(genes), args.block_um)
    kb, XB = bin_blocks(xb[ib >= 0], yb[ib >= 0], ib[ib >= 0], cb[ib >= 0], len(genes), args.block_um)
    t = gene_tests(XA, XB, genes, label_a, label_b, args.min_total, args.test)
    tidy_path = f"{out}.{contrast}.tidy.tsv"
    write_tsv(t, tidy_path)
    blocks_path = f"{out}.{contrast}.blocks.tsv"
    write_tsv(_blocks_table({label_a: (ka, XA), label_b: (kb, XB)}, args.block_um), blocks_path)
    outputs = [tidy_path, blocks_path]
    if boxes_kept is not None:
        bpath = f"{out}.background.boxes.tsv"
        write_tsv(pd.DataFrame([(i, *b) for i, b in enumerate(boxes_kept)],
                               columns=["rank", "xmin", "ymin", "xmax", "ymax", "molecules"]), bpath)
        outputs.append(bpath)
    summary = _summary(t, label_a, label_b, args.test)
    params["elapsed_s"] = round(time.time() - t0, 2)
    prov = tools.write_provenance(out, kind="de", inputs=inputs, outputs=outputs, params=params,
                                  notes={"summary": summary, "control_probe_rows_dropped": n_ctrl})
    echo(f"de genes  {ds.name}  sample {ds.sample}  ({contrast}; log2fc > 0 = higher in {label_b}; route {route})")
    echo(f"  {label_a}: {summary['total_a']:,.0f} molecules in {summary['n_blocks_a']} blocks; {label_b}: "
         f"{summary['total_b']:,.0f} in {summary['n_blocks_b']} blocks of {args.block_um:g} µm; "
         f"{summary['genes_tested']} genes tested")
    echo(f"  fdr < {SIG_FDR} and |log2fc| >= {SIG_LOG2FC:g}: block test {summary['up_in_b_block']} up in {label_b}, "
         f"{summary['up_in_a_block']} up in {label_a}; pooled test {summary['up_in_b_pooled']} / "
         f"{summary['up_in_a_pooled']} (pooled treats molecules as independent: inflated)")
    echo(f"  up in {label_b} ({args.test}): {', '.join(summary['top_b']) or '-'}")
    echo(f"  up in {label_a} ({args.test}): {', '.join(summary['top_a']) or '-'}")
    for o in outputs + ([prov] if prov else []):
        echo(str(o))
    return {"outputs": [str(o) for o in outputs], "provenance": str(prov) if prov else None,
            "dataset": ds.name, "sample": ds.sample, "contrast": contrast, "summary": summary, "route": route}
