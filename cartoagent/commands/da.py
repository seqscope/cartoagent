"""`cartoagent da samples`: differential abundance of every Factor between groups of Samples (one Sample is one
observation), with replicate-aware checks.

    cartoagent da samples MULTIDATASET -l MODEL --group-by FIELD [--order a,b,c] [--pair-by donor]
        [--blocks UM] [--replicates-by donor --covariate K,K] [--sample-sheet TSV] [--descriptive] -o OUT

Shares: a Sample's share of Factor K is its mass in K over its total mass, from the Sample's published pixel
pseudobulk (`post`; a Cell model's per-Sample cluster pseudobulk), or from `cartoagent composition` tables
(--composition). Groups come from the Sample sheet (runbook.yaml `samples:` of the Dataset's Alias, or
--sample-sheet), never from the Catalog. The Model must be fitted jointly over the Samples, so K means the same in
every Sample.

Outputs (all tidy TSV, plus <out>.da.provenance.json):
  <out>.da.tsv          one row per Factor x contrast A_vs_B: n_a n_b, mean and median share (%), log2fc of the
                        medians (> 0 = higher in B), p (rank-sum permutation), q (BH over the Factors of the
                        contrast), min_p_design (the smallest p the design can give), test, pattern along --order;
                        with --blocks block counts, block medians and block_log2fc; with --pair-by n_pairs and
                        pair_log2fc_median; with --replicates-by replicate_pattern; with --descriptive max_pct and
                        flagged instead of a test
  <out>.da.shares.tsv   one row per Sample x Factor: sample group group_rank K name share_pct total (+ unit, pair,
                        coverage): the observations, drawn by `cartoagent plot da`
  <out>.da.pairs.tsv    (--pair-by) per pair and Factor: the within-pair log2 fold
  <out>.da.replicates.tsv (--replicates-by) per Factor: ICC by unit, its p, the covariate r, the top Sample's folds
                        and the class unit-consistent / section-specific / composition-driven / flat / mixed

A pair of groups with one Sample each always gives p = 1, so such a design is refused unless --blocks tests over
spatial blocks of the sections ('within-section': consistent across the tissue, not replicated) or --descriptive
reports fold changes only. Ported from carto-ops-custom ms_condition_shift.py and ms_replicates.py, and miniagent
compare-conditions/scripts/composition_shift.py (--descriptive); see cartoagent/samplestats.py.
"""

import logging
import time
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import dataset as dsmod, figure_commands as FC, layers as laymod, params, samplestats as SS, tools
from cartoagent.cli import add_dataset_args, add_group, add_output_args, echo, stripped
from cartoagent.errors import AmbiguousError, UserFixableError
from cartoagent.tsv import read_tsv, write_tsv

log = logging.getLogger("cartoagent")

N_PERM = 20000
ICC_PERM = 5000


def register(subparsers):
    sub = add_group(subparsers, "da",
                    help="differential abundance of Factors between groups of Samples (one Sample = one "
                         "observation)",
                    description="Differential abundance: how much of each Factor the Samples of a Multi-sample "
                                "dataset hold, compared between groups of Samples from the Sample sheet. Statistics "
                                "on Factor shares, not on genes (for genes within a Factor use `de samples`).")
    p = sub.add_parser(
        "samples", help="abundance shift of every Factor between groups of Samples, with replicate checks",
        description="Compare each Factor's share of a Sample between groups of Samples (--group-by, a field of "
                    "the Sample sheet). One Sample is one observation. Per contrast A_vs_B: n per group, mean and "
                    "median share, log2 fold of the medians (> 0 = higher in B), a two-sided rank-sum permutation "
                    "p (20,000 shuffles, seed 0) and a BH q over the Factors; a pattern along --order (up / down "
                    "/ -graded / -ends / middle-shift / flat). Optional: paired Samples (--pair-by), spatial "
                    "blocks (--blocks: a within-section test, needed for 1 vs 1 designs), the donor ICC "
                    "(--replicates-by, --covariate) and a descriptive mode (--descriptive: fold changes and "
                    "flags, no test). Writes <out>.da.tsv, <out>.da.shares.tsv (+ pairs, replicates) and "
                    "<out>.da.provenance.json; draw with `cartoagent plot da`.",
        **FC.help_example("da samples"))
    multi_dataset_args(p)
    add_output_args(p)
    p.add_argument("--layer", "-l", type=stripped,
                   help="the Model (or its '<cell model>-cell' Layer) whose Factor shares are compared; it must be "
                        "fitted jointly over the Samples (default: --model, else the Dataset's only LDA model)")
    p.add_argument("--group-by", type=stripped, metavar="FIELD",
                   help="Sample sheet field that defines the groups (e.g. condition). Required unless only "
                        "--replicates-by is asked for")
    p.add_argument("--order", type=stripped,
                   help="comma list of groups in order (e.g. control,mild,severe): contrasts are A_vs_B with A "
                        "earlier, and the pattern reads along it. Samples of groups left out are dropped (default: "
                        "groups in Sample order)")
    p.add_argument("--sample-sheet", metavar="TSV",
                   help="Sample sheet TSV (sample, fields..., basis) instead of runbook.yaml `samples:`")
    p.add_argument("--composition", nargs="+", metavar="COMPOSITION.tsv",
                   help="take shares from `cartoagent composition` tables (one per Sample, or concatenated; "
                        "fraction of labelled mass, coverage carried along) instead of the published pixel "
                        "pseudobulk")
    p.add_argument("--composition-roi", metavar="NAME",
                   help="the ROI of the composition tables to use when a Sample has several (default: the only "
                        "one, e.g. 'all')")
    p.add_argument("--pair-by", type=stripped, metavar="FIELD",
                   help="Sample sheet field naming paired Samples (e.g. donor): a value shared by exactly two "
                        "Samples of two different groups is a pair, and its within-pair log2 fold is reported")
    p.add_argument("--blocks", type=float, metavar="UM",
                   help="test over square blocks of UM µm of each Sample's hexagons instead of over Samples "
                        "(block share = mean hexagon posterior). Blocks are regions of the same sections, not "
                        "replicates: q then says the difference is consistent across the tissue ('within-section'), "
                        "not that it generalises. Reads the hexagons of every Sample on the --source Route (the "
                        "hexagon PMTiles: slow when remote)")
    from cartoagent.summaries import add_source_arg
    add_source_arg(p, "hexagon Route of --blocks: auto (a Run directory's <s>.<m>.results.tsv.gz when it has one, "
                      "else the hexagon PMTiles), pmtiles (the Catalog route; reproduces the public numbers), fic "
                      "(the run's results only; exit 4 when unavailable). The Route taken is in the provenance "
                      "[auto]")
    p.add_argument("--block-min-hex", type=int, default=None,
                   help="drop blocks with fewer hexagons than this (default 20, the carto-ops-custom author's "
                        "choice; or da.block_min_hex in --params)")
    p.add_argument("--replicates-by", type=stripped, metavar="FIELD",
                   help="Sample sheet field naming the unit Samples are replicates of (e.g. donor): adds the "
                        "one-way ICC of each Factor's log10 share by unit and a class per Factor")
    p.add_argument("--covariate", type=stripped, metavar="K,K",
                   help="Factors whose summed share is a composition covariate (e.g. the white-matter Factors): "
                        "the ICC is computed on the residuals of the log share on its logit")
    p.add_argument("--descriptive", action="store_true",
                   help="fold changes of the group medians and flags only, no test (any design, also 1 vs 1)")
    g = p.add_argument_group("gates (each is also a key of module 'da' in a Parameter file)")
    g.add_argument("--q-max", type=float, default=None,
                   help="q below which a contrast counts for the pattern (default 0.05, convention)")
    g.add_argument("--min-log2fc", type=float, default=None,
                   help="|log2 fold| a contrast needs for the pattern (default 1, a two-fold change, convention)")
    g.add_argument("--min-share", type=float, default=None,
                   help="--descriptive: flag a Factor only when its larger group median share is at least this "
                        "fraction (default 0.02, the miniagent composition_shift.py author's choice)")
    g.add_argument("--min-fold", type=float, default=None,
                   help="--descriptive: flag fold changes of at least this (or at most 1 / this; default 2, "
                        "convention)")
    g.add_argument("--icc-min", type=float, default=None,
                   help="ICC a unit-consistent Factor needs (default 0.5, the conventional 'moderate reliability' "
                        "bound)")
    g.add_argument("--icc-p", type=float, default=None,
                   help="ICC permutation p a unit-consistent Factor needs (default 0.05, convention)")
    g.add_argument("--section-fold", type=float, default=None,
                   help="fold over every replicate of its unit and over the median of all other Samples that makes "
                        "the top Sample 'section-specific' (default 5, the carto-ops-custom ms_replicates.py "
                        "author's choice, first used on 4 donors x 2-3 brain sections)")
    g.add_argument("--covariate-r", type=float, default=None,
                   help="|r| with the covariate that makes a Factor 'composition-driven' (default 0.8, the "
                        "ms_replicates.py author's choice)")
    g.add_argument("--replicate-min-pct", type=float, default=None,
                   help="Factors whose mean share is below this many percent get no ICC ('too rare'; default 0.1, the "
                        "ms_replicates.py author's choice)")
    params.add_params_arg(p)
    p.add_argument("--n-perm", type=int, default=N_PERM,
                   help=f"label shuffles of the rank-sum permutation p (default {N_PERM}; the smallest p is "
                        "1 / (n + 1))")
    p.add_argument("--icc-perm", type=int, default=ICC_PERM, help=f"ICC permutations (default {ICC_PERM})")
    p.add_argument("--seed", type=int, default=0,
                   help="random seed; every test draws its own permutations from it (default 0)")
    p.set_defaults(func=run_samples)


# ---------------------------------------------------------------- inputs

def multi_dataset_args(p):
    """cli.add_dataset_args for a command over every Sample of a Multi-sample dataset: --sample and --cell-model are
    hidden (every Sample is used; the Layer is named with -l)."""
    import argparse
    g = add_dataset_args(p, roi=False, positional=True)
    for a in g._group_actions:
        if a.dest in ("sample", "cell_model"):
            a.help = argparse.SUPPRESS
        elif a.dest == "dataset_pos":
            a.help = ("the Multi-sample dataset: an Alias of the active Runbook, a CartoStore Multi-sample dataset "
                      "id, a local multi-catalog.yaml (or its directory), or an s3:// / https:// Catalog URL")
    return g


def _csv(s):
    return [x.strip() for x in str(s).split(",") if x.strip()] if s else []


def sample_keys(args):
    """Every Sample key of the Multi-sample dataset (exit 4 for a single-sample Dataset)."""
    try:
        ds = dsmod.open_from_args(args, sample=None)
        keys = list(ds.samples)
        multi = ds._multi_root
    except AmbiguousError as e:
        if not getattr(e, "needs_sample", False) or e.choices is None:
            raise
        keys, multi = list(e.choices), True
    if not multi or len(keys) < 2:
        raise UserFixableError("da samples compares the Samples of one Multi-sample dataset (a jointly fitted "
                               "Model, so Factor K means the same in every Sample); this Dataset has one Sample. "
                               "For regions of one Sample use `composition` and `de region`")
    if getattr(args, "sample", None):
        log.warning("--sample %s ignored: da samples uses every Sample", args.sample)
    return keys


def resolve_layer(ds, args):
    """The Layer to compare: --layer, else --model, else the Dataset's only LDA model; it must be joint."""
    from cartoagent.commands.crosstab import joint_layers, layer_scope
    lid = getattr(args, "layer", None) or getattr(args, "model", None) or ds.model
    if not lid:
        raise AmbiguousError(f"{ds.name}: name the Model whose Factor shares to compare (-l)",
                             choices=joint_layers(ds))
    ly = laymod.resolve(ds, lid)
    scope = layer_scope(ds, ly)
    if scope is None:
        raise UserFixableError(f"{ly.id} was fitted on Sample {ds.sample} alone: its Factors do not carry over to "
                               f"the other Samples. Jointly fitted layers: {', '.join(joint_layers(ds)) or 'none'}")
    if scope == "external":
        log.warning("%s is an external model: its labels mean the same in every Sample only when the same "
                    "projection was run on each", ly.id)
    return ly


def per_sample_profile(ds_s, model, family):
    """Path of a Sample's own pseudobulk (`post`). For a cell or square model a `post` that is the shared fit-level
    table is not per-Sample."""
    p = ds_s.pixel_pseudobulk(model)
    if p is None:
        raise UserFixableError(f"{ds_s.name}/{ds_s.sample}: no per-Sample pseudobulk (`post`) for {model} in the "
                               "Catalog; run `cartoagent composition` on each Sample and pass --composition")
    if family in ("cell", "square"):
        shared = ds_s.table_path(model, "model")
        if shared is not None and Path(shared).resolve() == Path(p).resolve():
            raise UserFixableError(f"{ds_s.name}/{ds_s.sample}: the `post` of {model} is the shared fit-level "
                                   "table, not this Sample's; use --composition")
    return p


def read_composition(paths):
    frames = []
    for p in paths:
        try:
            frames.append(read_tsv(p))
        except FileNotFoundError:
            raise UserFixableError(f"composition table not found: {p}") from None
    return pd.concat(frames, ignore_index=True)


def groups_and_order(ds, keys, args):
    """({Sample: group}, order, dropped Samples) from the Sample sheet and --order."""
    gmap = {k: str(v) for k, v in dsmod.sample_groups(ds, args.group_by, sheet=args.sample_sheet).items()}
    seen = list(dict.fromkeys(gmap[k] for k in keys))
    order = _csv(args.order) or seen
    if len(set(order)) != len(order):
        raise UserFixableError(f"--order names a group twice: {args.order}")
    bad = [g for g in order if g not in seen]
    if bad:
        raise UserFixableError(f"--order: {', '.join(bad)} not a value of '{args.group_by}' (values: "
                               f"{', '.join(seen)})")
    dropped = [k for k in keys if gmap[k] not in order]
    if dropped:
        log.warning("Samples of groups not in --order dropped: %s", ", ".join(f"{k} ({gmap[k]})" for k in dropped))
    if len(order) < 2:
        raise UserFixableError(f"'{args.group_by}' gives one group ({', '.join(order)}): nothing to compare. Use "
                               "--replicates-by alone for the replicate ICC")
    return gmap, order, dropped


def gates(args, P):
    g = {"q_max": float(P.get("da", "q_max", flag="--q-max", default=0.05,
                              provenance="CONVENTION: 5% false discovery rate")),
         "min_log2fc": float(P.get("da", "min_log2fc", flag="--min-log2fc", default=1.0,
                                   provenance="CONVENTION: a two-fold change (ms_condition_shift.py)"))}
    if args.descriptive:
        g["min_share"] = float(P.get("da", "min_share", flag="--min-share", default=0.02,
                                     provenance="DRAFT: miniagent compare-conditions composition_shift.py default"))
        g["min_fold"] = float(P.get("da", "min_fold", flag="--min-fold", default=2.0,
                                    provenance="CONVENTION: a two-fold change"))
    if args.blocks:
        g["block_min_hex"] = int(P.get("da", "block_min_hex", flag="--block-min-hex", default=20,
                                       provenance="DRAFT: carto-ops-custom ms_condition_shift.py author default"))
    if args.replicates_by:
        g["icc_min"] = float(P.get("da", "icc_min", flag="--icc-min", default=0.5,
                                   provenance="CONVENTION: ICC 0.5 = moderate reliability (ms_replicates.py)"))
        g["icc_p"] = float(P.get("da", "icc_p", flag="--icc-p", default=0.05, provenance="CONVENTION: p < 0.05"))
        g["section_fold"] = float(P.get("da", "section_fold", flag="--section-fold", default=5.0,
                                        provenance="DRAFT: carto-ops-custom ms_replicates.py author choice"))
        g["covariate_r"] = float(P.get("da", "covariate_r", flag="--covariate-r", default=0.8,
                                       provenance="DRAFT: carto-ops-custom ms_replicates.py author choice"))
        g["replicate_min_pct"] = float(P.get("da", "replicate_min_pct", flag="--replicate-min-pct", default=0.1,
                                             provenance="DRAFT: carto-ops-custom ms_replicates.py --min-share"))
    return g


# ---------------------------------------------------------------- run

def run_samples(args):
    t0 = time.time()
    if not args.group_by and not args.replicates_by:
        raise UserFixableError("give --group-by FIELD (groups to compare) and/or --replicates-by FIELD (the "
                               "replicate ICC)")
    if args.descriptive and args.blocks:
        raise UserFixableError("--descriptive reports fold changes without a test; --blocks is a test: drop one")
    if args.blocks is not None and args.blocks <= 0:
        raise UserFixableError("--blocks must be a positive size in µm")
    if args.covariate and not args.replicates_by:
        raise UserFixableError("--covariate adjusts the replicate ICC: add --replicates-by FIELD")
    if args.n_perm < 1 or args.icc_perm < 1:
        raise UserFixableError("--n-perm and --icc-perm must be at least 1")
    out = tools.ensure_parent(args.out)
    P = params.from_args(args)
    gt = gates(args, P)
    keys = sample_keys(args)
    ds0 = dsmod.open_from_args(args, sample=keys[0])
    ly = resolve_layer(ds0, args)
    family = ds0.family(ly.model)
    n_fac = int(ly.n_labels)
    names = {int(k): v for k, v in ly.names.items()}

    gmap, order, dropped = (groups_and_order(ds0, keys, args) if args.group_by else ({k: "all" for k in keys},
                                                                                      ["all"], []))
    used = [k for k in keys if k not in dropped]
    # ---- shares
    coverage = None
    opened = {keys[0]: ds0}

    def ds_of(k):
        if k not in opened:
            opened[k] = dsmod.open_from_args(args, sample=k, model=ly.model)
        return opened[k]

    inputs = {"dataset": ds0.name, "catalog": ds0.catalog_url, "layer": ly.id, "model": ly.model,
              "family": family, "samples": used}
    if args.composition:
        _, lut = dsmod.sheet_samples(ds0)
        try:
            W, cov, _ = SS.shares_from_composition(read_composition(args.composition), ly.id, lut,
                                                   roi=args.composition_roi)
        except ValueError as e:
            raise UserFixableError(f"--composition: {e}") from None
        missing = [k for k in used if k not in W.index]
        if missing:
            raise UserFixableError(f"--composition: no rows for Sample(s) {', '.join(missing)} (layer {ly.id})")
        W = W.reindex(index=used, columns=range(n_fac), fill_value=0.0)
        coverage = cov.reindex(used)
        totals = pd.Series(np.nan, index=used)
        inputs.update(share_source="composition tables", composition=[str(p) for p in args.composition],
                      composition_roi=args.composition_roi)
    else:
        from cartoagent.annotate.scheme import read_gene_by_factor
        profiles, src = {}, {}
        for k in used:
            path = per_sample_profile(ds_of(k), ly.model, family)
            profiles[k] = read_gene_by_factor(path)
            src[k] = str(path)
        W, totals = SS.share_matrix(profiles, n_fac)
        W = W.reindex(used)
        inputs.update(share_source="per-Sample pseudobulk (post)", post=src)
    groups = [gmap[k] for k in used]
    n = Counter(groups)

    # ---- design checks
    contrast_rows = args.group_by is not None
    blocks = None
    test_label = None
    if contrast_rows:
        un = SS.unreplicated(order, n)
        if un and not args.blocks and not args.descriptive:
            raise UserFixableError(
                "unreplicated design: " + ", ".join(f"{a} vs {b}" for a, b in un) + " have one Sample per group, "
                "so a between-Sample test always gives p = 1. Add --blocks UM for a within-section test over "
                "spatial blocks (consistent across the tissue, not replicated), or --descriptive for fold changes "
                "only")
        if args.blocks:
            BWs, BGs, per = [], [], {}
            hex_routes = {}
            for k in used:
                hx = _load_hexes(ds_of(k), ly.model, getattr(args, "source", "auto"))
                if hx is None:          # --dry-run: the export commands were printed
                    return {"dry_run": True, "dataset": ds0.name, "layer": ly.id, "samples": used}
                B = SS.block_shares(hx, n_fac, args.blocks, gt["block_min_hex"])
                per[k] = int(len(B))
                hex_routes[k] = hx.attrs.get("route")
                BWs.append(B)
                BGs += [gmap[k]] * len(B)
            empty = [k for k, v in per.items() if v == 0]
            if empty:
                raise UserFixableError(f"no block of {args.blocks:g} µm with >= {gt['block_min_hex']} hexagons in "
                                       f"Sample(s) {', '.join(empty)}: use smaller blocks or --block-min-hex")
            blocks = (np.vstack(BWs), np.asarray(BGs))
            inputs["blocks_per_sample"] = per
            rset = set(hex_routes.values())
            inputs["route"] = rset.pop() if len(rset) == 1 else hex_routes
            test_label = f"within-section blocks {args.blocks:g}um"
        tab = SS.abundance_shift(W, groups, order, names, n_perm=args.n_perm, seed=args.seed, blocks=blocks,
                                 descriptive=args.descriptive, q_max=gt["q_max"], min_log2fc=gt["min_log2fc"],
                                 min_share=gt.get("min_share", 0.02), min_fold=gt.get("min_fold", 2.0),
                                 coverage=None if coverage is None else coverage.to_numpy(),
                                 test_label=test_label)
    else:
        tab = None

    meta = None
    if args.pair_by or args.replicates_by:
        meta = dsmod.sample_metadata(ds0, sheet=args.sample_sheet,
                                     require=[args.replicates_by] if args.replicates_by else None)
    outputs = []
    pair_tab, rep_tab, pairs = None, None, {}
    if args.pair_by and contrast_rows:
        vals = [meta.get(k, {}).get(args.pair_by) for k in used]
        if all(v is None for v in vals):
            raise UserFixableError(f"--pair-by {args.pair_by}: no Sample has this field in the Sample sheet")
        pairs = SS.find_pairs(used, groups, vals, order)
        if not pairs:
            log.warning("--pair-by %s: no value is shared by exactly two Samples of two different groups",
                        args.pair_by)
        pair_tab = SS.paired_folds(W, gmap, pairs, names)
        tab = SS.add_pair_summary(tab, pair_tab)
    elif args.pair_by:
        log.warning("--pair-by needs --group-by (pairs span two groups); ignored")
    if args.replicates_by:
        units = [str(meta[k][args.replicates_by]) for k in used]
        if len(set(units)) == len(units):
            raise UserFixableError(f"every {args.replicates_by} has one Sample: no replicates to compare")
        cov = None
        if args.covariate:
            try:
                cf = [int(x) for x in _csv(args.covariate)]
            except ValueError:
                raise UserFixableError(f"--covariate takes Factor ids K,K, got '{args.covariate}'") from None
            bad = [f for f in cf if f not in W.columns]
            if bad:
                raise UserFixableError(f"--covariate: {bad} not Factors of {ly.id} (0..{n_fac - 1})")
            cov = SS.covariate_logit(W, cf)
        rep_tab = SS.replicate_table(W, units, names, covariate=cov, min_share_pct=gt["replicate_min_pct"],
                                     n_perm=args.icc_perm, seed=args.seed, icc_min=gt["icc_min"], p_max=gt["icc_p"],
                                     section_fold=gt["section_fold"], cov_r=gt["covariate_r"])
        if tab is not None:
            tab["replicate_pattern"] = tab["K"].map(dict(zip(rep_tab["K"], rep_tab["replicate_pattern"])))

    # ---- write
    shares = shares_long(W, used, gmap, order, names, totals, coverage, meta, args)
    if tab is not None:
        outputs.append(write_tsv(tab, f"{out}.da.tsv"))
    outputs.append(write_tsv(shares, f"{out}.da.shares.tsv"))
    if pair_tab is not None:
        outputs.append(write_tsv(pair_tab, f"{out}.da.pairs.tsv"))
    if rep_tab is not None:
        outputs.append(write_tsv(rep_tab, f"{out}.da.replicates.tsv"))
    summary = summarize(tab, rep_tab, order, n, gt)
    names_note = _names_note(ds0, ly.id)
    pr = {"group_by": args.group_by, "order": order, "pair_by": args.pair_by, "blocks_um": args.blocks,
          "replicates_by": args.replicates_by, "covariate": args.covariate, "descriptive": args.descriptive,
          "n_perm": args.n_perm, "icc_perm": args.icc_perm, "seed": args.seed, "sample_sheet": args.sample_sheet,
          "pseudocount_share": SS.PSEUDO, "gates": P.report(), "elapsed_s": round(time.time() - t0, 2)}
    notes = {"direction": "contrast A_vs_B: log2fc > 0 = higher in B", "dropped_samples": dropped,
             "pairs": {v: list(p) for v, p in pairs.items()}, "names_note": names_note,
             "test": ("descriptive: no test" if args.descriptive else
                      test_label or "rank-sum permutation over Samples (one Sample = one observation)")}
    from cartoagent.summaries import dataset_record
    route = inputs.get("route") if isinstance(inputs.get("route"), str) else None
    inputs["datasets"] = {k: dataset_record(d, route) for k, d in opened.items()}   # after the reads
    prov = tools.write_provenance(out, kind="da", inputs=inputs, outputs=outputs, params=pr, notes=notes)
    _echo(ds0, ly, order, n, summary, tab, rep_tab, args, names_note, gt)
    for o in outputs:
        echo(str(o))
    return {"dataset": ds0.name, "layer": ly.id, "group_by": args.group_by, "order": order,
            "n_per_group": {g: int(n[g]) for g in order}, "samples": used, "dropped": dropped,
            "test": notes["test"], "summary": summary, "gates": P.report(), "names_note": names_note,
            "outputs": [str(o) for o in outputs], "provenance": str(prov) if prov else None}


def _load_hexes(ds, model, source="auto"):
    from cartoagent import molecules as M
    hx = M.load_hexes(ds, model=model, source=source)
    if tools.is_dry_run():
        return None
    return hx


def shares_long(W, used, gmap, order, names, totals, coverage, meta, args):
    rows = []
    for k in used:
        for f in W.columns:
            r = {"sample": k, "group": gmap[k], "group_rank": order.index(gmap[k]) if gmap[k] in order else -1,
                 "K": int(f), "name": names.get(int(f), str(f)), "share_pct": 100 * float(W.loc[k, f]),
                 "total": float(totals.get(k, np.nan))}
            if coverage is not None:
                r["coverage"] = float(coverage.get(k, np.nan))
            if args.replicates_by:
                r["unit"] = str(meta.get(k, {}).get(args.replicates_by, ""))
            if args.pair_by:
                v = meta.get(k, {}).get(args.pair_by)
                r["pair"] = "" if v is None else str(v)
            rows.append(r)
    return pd.DataFrame(rows)


def summarize(tab, rep_tab, order, n, gt):
    s = {"n_per_group": {g: int(n[g]) for g in order}}
    if tab is not None:
        per = {}
        for c, g in tab.groupby("contrast", sort=False):
            r = {"group_a": g["group_a"].iloc[0], "group_b": g["group_b"].iloc[0], "n_a": int(g["n_a"].iloc[0]),
                 "n_b": int(g["n_b"].iloc[0])}
            if "flagged" in g:
                r["flagged"] = int(g["flagged"].sum())
            else:
                hit = (g["q"] < gt["q_max"]) & (g["log2fc"].abs() >= gt["min_log2fc"])
                r.update(n_q_below=int((g["q"] < gt["q_max"]).sum()), up=int((hit & (g["log2fc"] > 0)).sum()),
                         down=int((hit & (g["log2fc"] < 0)).sum()), min_p_design=float(g["min_p_design"].max()))
            per[c] = r
        s["contrasts"] = per
        s["patterns"] = dict(Counter(tab.drop_duplicates("K")["pattern"]))
    if rep_tab is not None:
        s["replicate_patterns"] = dict(Counter(rep_tab["replicate_pattern"]))
    return s


def _names_note(ds, layer):
    try:
        info = ds.names_summary().get(layer) or {}
    except Exception:  # noqa: BLE001 - names are a label, never a reason to fail
        return None
    return "draft names" if info.get("draft_used") else None


def _echo(ds, ly, order, n, summary, tab, rep_tab, args, names_note, gt):
    echo(f"da samples  {ds.name}  layer {ly.id}  groups " + ", ".join(f"{g} (n={n[g]})" for g in order)
         + (f"  [{names_note}]" if names_note else ""))
    for c, r in (summary.get("contrasts") or {}).items():
        if "flagged" in r:
            echo(f"  {c:<32} n {r['n_a']} vs {r['n_b']}  flagged {r['flagged']} (descriptive, no test)")
        else:
            warn = "  (this design cannot reach p < 0.05)" if r["min_p_design"] > 0.05 and not args.blocks else ""
            echo(f"  {c:<32} n {r['n_a']} vs {r['n_b']}  q<{gt['q_max']:g}: {r['n_q_below']}  "
                 f"up {r['up']}  down {r['down']}{warn}")
    if tab is not None:
        echo("  patterns: " + ", ".join(f"{k} {v}" for k, v in Counter(tab.drop_duplicates("K")["pattern"])
                                       .most_common()))
    if rep_tab is not None:
        echo(f"  replicates by {args.replicates_by}: " + ", ".join(
            f"{k} {v}" for k, v in Counter(rep_tab["replicate_pattern"]).most_common()))
