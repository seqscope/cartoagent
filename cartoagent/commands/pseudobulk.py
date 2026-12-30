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

--mask LAYER:K,K, --mask-not LAYER:K,K and --by COLUMN[:CUT,CUT] (summaries.load_parts) count only the molecules with
(without) these top labels K1 of a layer, and split every region into parts: one wide table per region and part
(<out>.<roi>.pseudobulk.tsv, roi = '<region> <part>'), and the columns region, by and part at the end of the long
table. They read the molecule table without the molecules inside a hole of an ROI; the parts add up to the region.
(Without them a '-cell' layer, --pool, --long or --genes still counts the molecules inside a hole, but --pool-samples
never does; with --bbox the holes of a region are not kept, on any route.)

--samples a,b|all (a Multi-sample dataset): one wide table per Sample, <out>.<sample>.pseudobulk.tsv, and with several
ROIs or parts <out>.<sample>.<roi>.pseudobulk.tsv; --long gives one long table of all Samples with the columns sample
and dataset (and those of --sample-fields). Tables of a layer the Samples share have a column for every label any
Sample has. --min-count applies within each Sample and region. --pool-samples NAME adds the Samples up into one table
(the ROIs of all Samples are one region) and --min-count applies to the sum.
--pool and --pool-samples count a molecule in several ROIs of one Sample once, with --count-overlaps once per ROI. When
ROIs overlap a warning says how many molecules lie in more than one and how they were counted; the Record keeps it
(notes `overlap`). In the tables of --samples a column of whole counts is written as integers, so that a count of a
million or more keeps every digit.
--source auto|pmtiles|fic picks the molecule Route (docs/adr/0010): on a local Run directory 'auto' reads its
FICTURE2 output when the files are there; 'pmtiles' reproduces the public numbers. On the fic Route --verify reads
the merged fic table (`tile-op --annotate-pts`) the molecule table came from. The Route is in the provenance.
"""

import logging
import time
from types import SimpleNamespace

import numpy as np
import pandas as pd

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
                   help="sum all ROIs into one table (a molecule in several overlapping ROIs counts once; "
                        "--count-overlaps: once per ROI)")
    S.add_part_args(p)
    S.add_samples_args(
        p, samples_help="several Samples of a Multi-sample dataset in one call: a comma list, or all. Writes one table "
                        "per Sample, <out>.<sample>.pseudobulk.tsv (<out>.<sample>.<roi>.pseudobulk.tsv when a Sample "
                        "has several ROIs); --long puts the Samples into one long table (columns sample and dataset). "
                        "Give ROIs as -r SAMPLE=roi.geojson, or none for whole Samples")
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
    """Sum pseudobulks (genes and labels outer-joined; a gene or label one table lacks counts 0 there) into {'pooled':
    table}, the labels in the order of their numbers. Of ROIs it counts a molecule once per ROI that contains it, so
    `run --pool` re-sums the molecule table instead (summaries.merge_rois); --pool-samples adds the tables of several
    Samples with it."""
    cat = list(pbs.values())
    pooled = cat[0].set_index("gene")
    for t in cat[1:]:
        pooled = pooled.add(t.set_index("gene"), fill_value=0)
    pooled = pooled.fillna(0).sort_index()
    return {"pooled": pooled[sorted(pooled.columns, key=int)].reset_index()}


def whole_counts(t):
    """The table with every count column whose values are all whole numbers as integers: write_tsv prints 6 digits,
    which would round a count of a million or more."""
    out = {}
    for c in t.columns:
        v = t[c]
        ok = c != "gene" and c != "K" and v.dtype.kind == "f" and np.isfinite(v).all() and (v == v.round()).all()
        out[c] = v.astype("int64") if ok else v
    return pd.DataFrame(out)


def _stems(names):
    """{name: its file-name-safe form}, kept apart when two names give the same one."""
    out, used = {}, {}
    for n in names:
        s = M.safe_name(n)
        used[s] = used.get(s, 0) + 1
        out[n] = s if used[s] == 1 else f"{s}_{used[s]}"
    return out


MOLECULES = "molecule table"


def _tiles2rois(args, ds=None):
    """(ds, {roi: pseudobulk}, inputs, method) through summaries.pseudobulk_tiles2rois (one `punkst tiles2rois` call
    per ROI on the pmtiles Route, no molecule table; method holds the layer id), or (ds or None, None, None,
    method) when the molecule table is summed instead: --genes, --pool, --long, --verify, --mask, --mask-not, --by, a
    dry run, the whole Sample, a '-cell' Layer, the fic Route or a punkst older than v0.1.6
    (method['punkst_skipped'] says why)."""
    off = [o for o, on in (("--genes", args.genes), ("--pool", args.pool), ("--long", args.long),
                           ("--verify", args.verify), ("--dry-run", tools.is_dry_run())) if on]
    off += S.selection_options(args)
    if off:
        return ds, None, None, {"method": MOLECULES, "punkst_skipped": f"{', '.join(off)} given"}
    from cartoagent.dataset import open_from_args
    ds = ds if ds is not None else open_from_args(args)
    (ly,) = laymod.resolve_many(ds, args.layer)
    route = M.choose_source(ds, [ly], args.source)
    regs = M.regions(args.roi, S.parse_bbox(args.bbox))
    why = S.roi_sums_unavailable(ds, [ly], regs, route)
    if why:
        log.info("pseudobulk from the molecule table: %s", why)
        return ds, None, None, {"method": MOLECULES, "punkst_skipped": why}
    pbs, _sums = S.pseudobulk_tiles2rois(ds, ly, regs, hard=args.hard, refresh=args.refresh)
    return ds, pbs, S.dataset_inputs(ds, route, regs), {"method": S.TILES2ROIS, "layer": ly.id}


def _tables(args, ds=None, workdir=None, pool_name=None):
    """The pseudobulks of one Sample as a namespace: ds, pbs {roi: table} (None in dry-run), table (the molecule table
    they were summed from, None when punkst summed them), df (the molecule table as read), inputs, method, layer (id),
    miss (ROIs without molecules), check (--verify), pool_dups, notes (summaries.selection_notes)
    and parts (--by). With --pool, or pool_name (the name of the one region), the ROIs are merged (summaries.
    merge_rois): a molecule in several of them counts once. With pool_name the molecules inside a hole are left out on
    every way of reading, as `composition --pool-samples` does."""
    ds, pbs, inputs, method = _tiles2rois(args, ds)
    chosen = S.selecting(args) or bool(pbs is None and pool_name and S.with_holes(args.roi))
    if pbs is not None:   # punkst's own sums per ROI (no molecule table)
        df, lid = None, method.pop("layer")
        if not pbs:
            require_molecules(ds, [], inputs)
    else:
        if chosen:
            ds, df, inputs = S.load_parts(args, args.layer, ds=ds, pool=pool_name or ("pooled" if args.pool else None))
        else:
            ds, df, inputs = S.load_for(args, args.layer, ds=ds)
        if df is None:   # --dry-run
            return SimpleNamespace(ds=ds, pbs=None, inputs=inputs)
        require_molecules(ds, df, inputs)
        lid = df.attrs["layers"][0]
        pbs = S.pseudobulk(ds, df, lid, hard=args.hard)
    miss = df.attrs["empty_rois"] if chosen else missing_rois(inputs, pbs)
    check = S.verify_pseudobulk(ds, df, lid, pbs, hard=args.hard, workdir=workdir) if args.verify else None
    for roi, c in (check or {}).items():
        if c["max_rel_diff"] > VERIFY_TOL:
            log.warning("%s: spatula pseudobulk-from-decode differs from the Python pseudobulk (max rel diff %.2e)",
                        roi, c["max_rel_diff"])
    pool_dups, table = df.attrs["pool_duplicates_dropped"] if chosen else 0, df
    if args.pool and len(pbs) > 1 and not chosen:
        # re-sum from the molecules: one in several (overlapping) ROIs counts once, or once per ROI
        table, pool_dups = S.merge_rois(df, "pooled", args)
        pbs = S.pseudobulk(ds, table, lid, hard=args.hard)
    return SimpleNamespace(ds=ds, pbs=pbs, table=table, df=df, inputs=inputs, method=method, layer=lid, miss=miss,
                           check=check, pool_dups=pool_dups, notes=S.selection_notes(table),
                           parts=df.attrs.get("parts") or {} if chosen else {})


def _long(args, t):
    """The long table of one Sample (summaries.pseudobulk_long), with the columns region, by and part of --by."""
    asked = [r["name"] for r in t.inputs["rois"]] if t.table is t.df and not S.selecting(args) else None
    return S.add_parts(S.pseudobulk_long(t.ds, t.table, t.layer, hard=args.hard, factors=args.factors,
                                         min_count=args.min_count, pbs=t.pbs, rois=asked), t.parts)


def _padded(pbs, n):
    """{roi: table} with a column for every label 0..n-1; the labels a table lacks count 0."""
    out = {}
    for roi, t in pbs.items():
        miss = [str(k) for k in range(t.shape[1] - 1, n)]
        out[roi] = t.assign(**{c: 0.0 for c in miss}) if miss else t
    return out


def _write_wide(args, pbs, stem_of, whole=False):
    """Write the wide table of every region: (files, {roi: genes dropped by --min-count}, [the summary of each])."""
    outputs, dropped, summary = [], {}, []
    for roi, pb in pbs.items():
        pb, nd = S.filter_min_count(pb, args.min_count)
        dropped[roi] = nd
        if nd:
            log.info("%s: dropped %d genes with total < %g (kept %d)", roi, nd, args.min_count, len(pb))
        stem = stem_of(roi)
        files = [write_tsv(whole_counts(pb) if whole else pb, f"{stem}.pseudobulk.tsv")]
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
    return outputs, dropped, summary


def _write_long(long_tab, out):
    path = write_tsv(long_tab, f"{out}.pseudobulk.long.tsv")
    for r in long_tab[long_tab["gene"] == ""].itertuples():
        log.info("%s: label %d has no molecules (explicit empty row in the long table)", r.roi, r.K)
    return path


def _long_count(args):
    if not args.long:
        return None
    return ("count of molecules whose K1 is the label (CartoScope roi1Count rule)" if args.hard
            else "sum of count * P over K1..K3")


def run_samples(args, t0, out):
    """pseudobulk of several Samples (--samples): one wide table per Sample and region, <out>.<sample>[.<region>].
    pseudobulk.tsv, or with --pool-samples one table of all of them added up."""
    from cartoagent.commands.crosstab import each_sample, open_samples, read_rois, samples_inputs   # lazy
    many = open_samples(args, args.layer, bool(args.pool_samples), "pseudobulk")
    dss, keys, ds = many.dss, many.keys, many.dss[0]
    lid = many.lays[0][0].id
    fields = S.sample_fields(ds, keys, args.sample_fields, args.sample_sheet) if args.sample_fields else None
    name = None
    if args.pool_samples:
        many.rois, name = read_rois(many.rois, keys, "left_out")

    def one(a, d):
        if name:
            a.pool = len(a.roi or []) > 1
        return _tables(a, ds=d, pool_name=name)

    got = each_sample(args, many, one)
    if tools.is_dry_run():
        return {"dry_run": True, "dataset": ds.name, "samples": keys}
    if many.scopes[lid]:           # the same labels in every Sample: a column for each of them in every table
        n = max(pb.shape[1] - 1 for t in got.values() for pb in t.pbs.values())
        for t in got.values():
            t.pbs = _padded(t.pbs, n)
    hard_layer = laymod.resolve(ds, lid).hard
    echo(f"pseudobulk  {ds.name}  Samples {', '.join(keys)}" + (f" pooled as {args.pool_samples}" if name else "")
         + f"  layer {lid}  ("
         + ("one label per molecule" if hard_layer else "hard K1" if args.hard else "posterior-weighted K1..K3") + ")")
    outputs, dropped, summary, longs = [], {}, [], []
    if name:
        parts = S.merge_parts(args, [t.parts for t in got.values()])
        if not parts:              # one region per Sample: the same name for all
            for t in got.values():
                t.pbs = {name: next(iter(t.pbs.values()))}
        rois = list(parts) or [name]
        pbs = {r: pool({k: t.pbs[r] for k, t in got.items() if r in t.pbs})["pooled"] for r in rois}
        stems = _stems(rois)
        outputs, dropped, summary = _write_wide(
            args, pbs, lambda r: f"{out}.{stems[r]}" if parts else f"{out}", whole=True)
        if args.long:
            p1s = {}
            if args.hard:
                own = {k: S.pseudobulk(t.ds, t.table, lid, hard=True, p1=True) for k, t in got.items()}
                own = own if parts else {k: {name: next(iter(p.values()))} for k, p in own.items()}
                p1s = {r: pool({k: p[r] for k, p in own.items() if r in p})["pooled"] for r in rois}
            tab = S.pseudobulk_long(ds, None, lid, hard=args.hard, factors=args.factors, min_count=args.min_count,
                                    pbs=pbs, p1s=p1s)
            longs.append(S.add_parts(tab, parts).assign(sample=args.pool_samples, dataset=ds.name))
    else:
        stems = _stems(got)
        several = any(len(t.pbs) > 1 or t.parts or (len(t.inputs["rois"]) > 1 and not args.pool) for t in got.values())
        for k, t in got.items():
            echo(f"  Sample {k}")
            own = _stems(t.pbs)
            files, nd, rows = _write_wide(
                args, t.pbs, lambda r, k=k, own=own: f"{out}.{stems[k]}" + (f".{own[r]}" if several else ""), whole=True)
            outputs += files
            dropped[k] = nd
            summary += [{"sample": k, **r} for r in rows]
            if args.long:
                longs.append(_long(args, t).assign(sample=k, dataset=t.ds.name))
    long_tab = None
    if args.long:
        long_tab = S.add_sample_fields(pd.concat(longs, ignore_index=True), fields)
        outputs.append(_write_long(whole_counts(long_tab), out))
    inputs = {k: t.inputs for k, t in got.items()}
    new = {**S.selection_params(args), **S.sample_params(args)}
    params = {"layer": lid, "hard": args.hard, "min_count": args.min_count, "genes_dropped": dropped,
              "source": args.source, "route": many.route, "long": args.long, "factors": S.parse_factors(args.factors),
              "long_count": _long_count(args), "pool": args.pool, "samples": keys,
              **({"pool_samples": args.pool_samples} if name else {}), "layer_scope": many.scopes, **new,
              "elapsed_s": round(time.time() - t0, 2)}
    notes = {k: {**t.method, "empty_rois": t.miss, "pool_duplicates_dropped": t.pool_dups,
                 "joins": t.df.attrs.get("joins") if t.df is not None else None, **t.notes}
             for k, t in got.items()}
    prov = tools.write_provenance(out, kind="pseudobulk", inputs=samples_inputs(ds, dss, keys, many.route, inputs),
                                  outputs=outputs, params=params, notes={"per_sample": notes})
    for o in outputs:
        echo(str(o))
    return {"dataset": ds.name, "samples": keys, "layer": lid, "route": many.route, "hard": args.hard,
            "pool": args.pool, "pool_samples": args.pool_samples, "layer_scope": many.scopes,
            "outputs": [str(o) for o in outputs], "provenance": str(prov) if prov else None,
            "samples_without_rows": [k for k in keys if k not in got],
            "empty_rois": {k: t.miss for k, t in got.items() if t.miss}, "summary": summary,
            "long_rows": None if long_tab is None else int(len(long_tab)), **new}


def run(args):
    t0 = time.time()
    out = tools.ensure_parent(args.out)
    if args.layer and "," in args.layer:
        raise UserFixableError(f"--layer takes one layer, got '{args.layer}'; run pseudobulk once per layer")
    if args.factors and not args.long:
        raise UserFixableError("--factors applies to the long table: add --long")
    S.parse_factors(args.factors)   # syntax first; the range is checked against the layer below
    S.check_sample_args(args, args.pool)
    S.check_part_args(args)
    if args.sample_fields and not args.long:
        raise UserFixableError("--sample-fields adds columns to the long table: add --long")
    if args.verify and (S.selecting(args) or args.samples):
        given = ", ".join(S.selection_options(args) + S.sample_options(args))
        raise UserFixableError(f"--verify cannot be combined with {given}: it compares with every molecule of the "
                               "extract")
    if args.samples:
        return run_samples(args, t0, out)
    t = _tables(args, workdir=out.parent)
    ds, pbs, df, inputs = t.ds, t.pbs, getattr(t, "df", None), t.inputs
    if pbs is None:   # --dry-run
        return {"dry_run": True, "dataset": ds.name, "sample": ds.sample}
    lid, method, miss, check, pool_dups = t.layer, t.method, t.miss, t.check, t.pool_dups
    hard_layer = laymod.resolve(ds, lid).hard
    long_tab = _long(args, t) if args.long else None
    echo(f"pseudobulk  {ds.name}  sample {ds.sample}  layer {lid}  "
         f"({'one label per molecule' if hard_layer else 'hard K1' if args.hard else 'posterior-weighted K1..K3'})")
    stems = _stems(pbs)
    outputs, dropped, summary = _write_wide(
        args, pbs, lambda r: f"{out}" if len(pbs) == 1 and not t.parts else f"{out}.{stems[r]}")
    if long_tab is not None:
        outputs.append(_write_long(long_tab, out))
    more = t.notes
    params = {"layer": lid, "hard": args.hard, "min_count": args.min_count, "genes_dropped": dropped,
              "source": args.source, "route": inputs.get("route"),
              "long": args.long, "factors": S.parse_factors(args.factors), "long_count": _long_count(args),
              "pool": args.pool, "pool_duplicates_dropped": pool_dups, "bbox": args.bbox, **method,
              "elapsed_s": round(time.time() - t0, 2), **S.selection_params(args)}
    prov = tools.write_provenance(out, kind="pseudobulk", inputs=inputs, outputs=outputs, params=params,
                                  notes={"joins": df.attrs.get("joins") if df is not None else None,
                                         "spatula_check": check, "empty_rois": miss, **more})
    for o in outputs:
        echo(str(o))
    return {"dataset": ds.name, "sample": ds.sample, "layer": lid, "route": inputs.get("route"), "hard": args.hard,
            "pool": args.pool,
            "outputs": [str(o) for o in outputs], "provenance": str(prov) if prov else None,
            "spatula_check": check, "empty_rois": miss, "summary": summary,
            "long_rows": None if long_tab is None else int(len(long_tab)),
            "empty_factors": None if long_tab is None else
            [{"roi": r.roi, "K": int(r.K)} for r in long_tab[long_tab["gene"] == ""].itertuples()],
            **S.selection_params(args), **more}
