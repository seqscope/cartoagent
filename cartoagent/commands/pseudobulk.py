"""`cartoagent pseudobulk`: gene x label counts of one layer within ROI(s).

One decode Layer inside ROIs on the pmtiles Route (no --genes, --pool, --long, --verify; punkst v0.1.6) is summed
by punkst itself, one `punkst tiles2rois` call per ROI (summaries.pseudobulk_tiles2rois; no molecule table;
params.method 'punkst tiles2rois'): punkst decides which molecules are inside an ROI (a 0.01 um grid, the outline
included, holes left out). Everything else is summed from the molecule table.

Output: <out>.pseudobulk.tsv (one ROI, or --pool) or <out>.<roi>.pseudobulk.tsv per ROI:
  gene 0 1 .. n-1   (floats; soft = sum count*P over K1..K3, --hard = count by K1)
Rows: genes observed in the ROI (sorted), minus those with total < --min-count (logged).
--write-punkst also writes <...>.pseudobulk.punkst.tsv (header `Feature 0 ..`, uncompressed) for
`punkst de-chisq --input`.
--verify cross-checks each ROI against `spatula pseudobulk-from-decode`, which needs local files: for a
decode layer it reads the cached punkst extract of the genes PMTiles (the same file the molecule table came
from, so the check also covers the extraction); for a '-cell' layer it reads the layer columns of the
molecule table. The differences go to the log, the result and the provenance (`spatula_check`).

--long also writes <out>.pseudobulk.long.tsv: roi K gene count (+ p1_sum with --hard), one row per
(ROI, label, gene) with count > 0, sorted by roi, K, count descending, gene: the order of CartoScope's
Compare > Conditional grid. Each ROI counts its own molecules (overlapping ROIs both count a shared one).
`pseudobulk --hard --long` reproduces the grid's roi1Count (count of molecules whose top label K1 is the
factor); p1_sum (sum of count * P1 over the same molecules) is the posterior-weighted variant, which does
not. --factors K,.. keeps only those labels, and a requested label without molecules in an ROI stays as one
explicit row (gene '', count 0). See skills/compare-conditions/reference/cartoagent/cartoscope-conditional.md.
--genes keeps only the listed genes (summaries.add_molecule_args).
--source auto|pmtiles|fic picks the molecule Route (docs/adr/0010): on a local Run directory 'auto' reads its
FICTURE2 output when the files are there; 'pmtiles' reproduces the public numbers. On the fic Route --verify reads
the merged fic table (`tile-op --annotate-pts`) the molecule table came from. The Route is in the provenance.
"""

import logging
import time

from cartoagent import layers as laymod, molecules as M, summaries as S, tools
from cartoagent import figure_commands as FC
from cartoagent.cli import add_dataset_args, add_output_args, echo
from cartoagent.commands.composition import num
from cartoagent.errors import UserFixableError
from cartoagent.summaries import missing_rois, require_molecules
from cartoagent.tsv import write_tsv

log = logging.getLogger("cartoagent")

VERIFY_TOL = 1e-3   # relative difference above which --verify warns


def register(subparsers):
    p = subparsers.add_parser(
        "pseudobulk", help="gene x label counts of one layer within ROI(s)",
        description="Gene x label pseudobulk of one annotation layer within ROI(s) of one Sample (repeat --roi; "
                    "the whole Sample when omitted), summed from the molecule table extracted from the Dataset's "
                    "Catalog. One table per ROI unless --pool: <out>.pseudobulk.tsv (gene 0 .. n-1) or "
                    "<out>.<roi>.pseudobulk.tsv, plus provenance. --write-punkst adds the `Feature 0 ..` copy "
                    "that `punkst de-chisq` reads; --verify cross-checks with `spatula pseudobulk-from-decode`; "
                    "--long adds <out>.pseudobulk.long.tsv (roi K gene count, CartoScope Compare > Conditional "
                    "order).",
        **FC.help_example("pseudobulk"))
    add_dataset_args(p)
    add_output_args(p)
    p.add_argument("--layer", "--layers", "-l", dest="layer",
                   help="one layer id (default: the --model), e.g. t12-f48 or xeniumranger-cell")
    S.add_molecule_args(p)
    p.add_argument("--min-count", type=float, default=0,
                   help="drop genes whose total (all labels) is below this (default 0: keep all)")
    p.add_argument("--pool", action="store_true",
                   help="sum all ROIs into one table (a molecule in several overlapping ROIs counts once)")
    p.add_argument("--write-punkst", action="store_true",
                   help="also write a 'Feature'-headed copy for punkst de-chisq")
    p.add_argument("--long", action="store_true",
                   help="also write <out>.pseudobulk.long.tsv: roi K gene count (+ p1_sum with --hard), sorted by "
                        "roi, K, count descending. With --hard, count reproduces CartoScope's Compare > "
                        "Conditional roi1Count")
    p.add_argument("--factors", metavar="K,K",
                   help="with --long: keep only these labels; one without molecules in an ROI stays as an "
                        "explicit row (gene '', count 0)")
    p.add_argument("--verify", action="store_true",
                   help="cross-check with spatula pseudobulk-from-decode on the cached extract (logged, in the "
                        "result and the provenance)")
    p.set_defaults(func=run)


def pool(pbs):
    """Sum per-ROI pseudobulks (genes outer-joined) into {'pooled': table}. Counts a molecule once per ROI
    that contains it; `run --pool` re-sums the molecule table instead (commands.sankey.pool_rois)."""
    cat = list(pbs.values())
    pooled = cat[0].set_index("gene")
    for t in cat[1:]:
        pooled = pooled.add(t.set_index("gene"), fill_value=0)
    return {"pooled": pooled.sort_index().reset_index()}


MOLECULES = "molecule table"


def _tiles2rois(args):
    """(ds, {roi: pseudobulk}, inputs, method) through summaries.pseudobulk_tiles2rois (one `punkst tiles2rois` call
    per ROI on the pmtiles Route, no molecule table; method holds the layer id), or (ds or None, None, None,
    method) when the molecule table is summed instead: --genes, --pool, --long, --verify, a dry run, the whole
    Sample, a '-cell' Layer, the fic Route or a punkst older than v0.1.6 (method['punkst_skipped'] says why)."""
    off = [o for o, on in (("--genes", args.genes), ("--pool", args.pool), ("--long", args.long),
                           ("--verify", args.verify), ("--dry-run", tools.is_dry_run())) if on]
    if off:
        return None, None, None, {"method": MOLECULES, "punkst_skipped": f"{', '.join(off)} given"}
    from cartoagent.dataset import open_from_args
    ds = open_from_args(args)
    (ly,) = laymod.resolve_many(ds, args.layer)
    route = M.choose_source(ds, [ly], args.source)
    regs = M.regions(args.roi, S.parse_bbox(args.bbox))
    why = S.roi_sums_unavailable(ds, [ly], regs, route)
    if why:
        log.info("pseudobulk from the molecule table: %s", why)
        return ds, None, None, {"method": MOLECULES, "punkst_skipped": why}
    pbs, _sums = S.pseudobulk_tiles2rois(ds, ly, regs, hard=args.hard, refresh=args.refresh)
    return ds, pbs, S.dataset_inputs(ds, route, regs), {"method": S.TILES2ROIS, "layer": ly.id}


def run(args):
    t0 = time.time()
    out = tools.ensure_parent(args.out)
    if args.layer and "," in args.layer:
        raise UserFixableError(f"--layer takes one layer, got '{args.layer}'; run pseudobulk once per layer")
    if args.factors and not args.long:
        raise UserFixableError("--factors applies to the long table: add --long")
    S.parse_factors(args.factors)   # syntax first; the range is checked against the layer below
    ds, pbs, inputs, method = _tiles2rois(args)
    if pbs is not None:   # punkst's own sums per ROI (no molecule table)
        df, lid = None, method.pop("layer")
        if not pbs:
            require_molecules(ds, [], inputs)
    else:
        ds, df, inputs = S.load_for(args, args.layer, ds=ds)
        if df is None:   # --dry-run
            return {"dry_run": True, "dataset": ds.name, "sample": ds.sample}
        require_molecules(ds, df, inputs)
        lid = df.attrs["layers"][0]
        pbs = S.pseudobulk(ds, df, lid, hard=args.hard)
    hard_layer = laymod.resolve(ds, lid).hard
    miss = missing_rois(inputs, pbs)
    check = S.verify_pseudobulk(ds, df, lid, pbs, hard=args.hard, workdir=out.parent) if args.verify else None
    for roi, c in (check or {}).items():
        if c["max_rel_diff"] > VERIFY_TOL:
            log.warning("%s: spatula pseudobulk-from-decode differs from the Python pseudobulk (max rel diff %.2e)",
                        roi, c["max_rel_diff"])
    pool_dups, table = 0, df
    if args.pool and len(pbs) > 1:
        # re-sum from the molecules so that one in several (overlapping) ROIs counts once
        from cartoagent.commands.sankey import pool_rois
        table, pool_dups = pool_rois(df, "pooled")
        if pool_dups:
            log.warning("--pool: %d molecules lie in more than one ROI; each is counted once", pool_dups)
        pbs = S.pseudobulk(ds, table, lid, hard=args.hard)
    long_tab = None
    if args.long:
        long_tab = S.pseudobulk_long(ds, table, lid, hard=args.hard, factors=args.factors,
                                     min_count=args.min_count, pbs=pbs,
                                     rois=None if table is not df else [r["name"] for r in inputs["rois"]])
    outputs, dropped, summary = [], {}, []
    echo(f"pseudobulk  {ds.name}  sample {ds.sample}  layer {lid}  "
         f"({'one label per molecule' if hard_layer else 'hard K1' if args.hard else 'posterior-weighted K1..K3'})")
    for roi, pb in pbs.items():
        pb, nd = S.filter_min_count(pb, args.min_count)
        dropped[roi] = nd
        if nd:
            log.info("%s: dropped %d genes with total < %g (kept %d)", roi, nd, args.min_count, len(pb))
        stem = f"{out}" if len(pbs) == 1 else f"{out}.{M.safe_name(roi)}"
        files = [write_tsv(pb, f"{stem}.pseudobulk.tsv")]
        if args.write_punkst:
            files.append(S.write_punkst_pseudobulk(pb, f"{stem}.pseudobulk.punkst.tsv"))
        outputs += files
        col = pb.iloc[:, 1:].sum()
        top = col.nlargest(3)
        summary.append({"roi": str(roi), "n_genes": int(len(pb)), "n_labels": int(pb.shape[1] - 1),
                        "mass": num(col.sum()), "genes_dropped": nd, "files": [str(f) for f in files],
                        "top_labels": [{"K": int(k), "mass": num(v)} for k, v in top.items()]})
        echo(f"  {roi:<12} {len(pb)} genes x {pb.shape[1] - 1} labels, mass {col.sum():.1f}; top labels "
             + ", ".join(f"{k}:{v:.0f}" for k, v in top.items()))
    if long_tab is not None:
        outputs.append(write_tsv(long_tab, f"{out}.pseudobulk.long.tsv"))
        empty = long_tab[long_tab["gene"] == ""]
        for r in empty.itertuples():
            log.info("%s: label %d has no molecules (explicit empty row in the long table)", r.roi, r.K)
    params = {"layer": lid, "hard": args.hard, "min_count": args.min_count, "genes_dropped": dropped,
              "source": args.source, "route": inputs.get("route"),
              "long": args.long, "factors": S.parse_factors(args.factors),
              "long_count": ("count of molecules whose K1 is the label (CartoScope roi1Count rule)" if args.hard
                             else "sum of count * P over K1..K3") if args.long else None,
              "pool": args.pool, "pool_duplicates_dropped": pool_dups, "bbox": args.bbox, **method,
              "elapsed_s": round(time.time() - t0, 2)}
    prov = tools.write_provenance(out, kind="pseudobulk", inputs=inputs, outputs=outputs, params=params,
                                  notes={"joins": df.attrs.get("joins") if df is not None else None,
                                         "spatula_check": check, "empty_rois": miss})
    for o in outputs:
        echo(str(o))
    return {"dataset": ds.name, "sample": ds.sample, "layer": lid, "route": inputs.get("route"), "hard": args.hard,
            "pool": args.pool,
            "outputs": [str(o) for o in outputs], "provenance": str(prov) if prov else None,
            "spatula_check": check, "empty_rois": miss, "summary": summary,
            "long_rows": None if long_tab is None else int(len(long_tab)),
            "empty_factors": None if long_tab is None else
            [{"roi": r.roi, "K": int(r.K)} for r in long_tab[long_tab["gene"] == ""].itertuples()]}
