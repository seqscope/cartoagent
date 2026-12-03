"""`cartoagent crosstab`: joint distribution of two layers per ROI, with log2(obs/exp) and punkst p-values.

Output: <out>.crosstab.tsv with columns
  roi layer_a K_a name_a layer_b K_b name_b joint expected log2oe frac_of_a frac_of_b log10p log2fc
  (+ total both_coverage sample dataset color_a color_b)
joint = sum over molecules labeled in both layers of count * P_a(K_a) * P_b(K_b) over the top-3 slots of
each (--hard: count for K1_a x K1_b). rowsum/colsum/total are sums of the joint table;
expected = rowsum*colsum/total; log2oe = log2((joint+0.5)/(expected+0.5)); frac_of_a = joint/rowsum;
frac_of_b = joint/colsum. Rows are the dense block of labels with mass in each layer.
log10p = -log10 p of punkst `tile-op --prob-dot` (1-df chi-square on the 2x2 table), run on an indexed TSV
of the same molecules (each written once, layer A probabilities x count; every layer kind). The test is
two-sided: the direction comes from log2oe. NA where punkst has no entry (joint 0) or with --no-pvalue.
punkst's Joint is checked against the Python joint (provenance `probdot_check`). log2fc = punkst's log2 fold change
of the pair: log2 of observed over expected, with punkst's own small pseudocount (a table written before
2026-12-03 calls it log2or; `plot crosstab` and summaries.pool_crosstab read it as log2fc through
summaries.old_crosstab_columns).
Two decode Layers inside ROIs on the pmtiles Route (no --hard, --groups, --pool, --genes, --no-pvalue; punkst
v0.1.6): punkst joins the Layers itself, one `tile-op --prob-dot --prob-dot-paired --geojson ROI` call per ROI on the
genes PMTiles (summaries.crosstab_punkst; no molecule table; params.method says so). joint is then punkst's sum (the
same definition), log10p and log2fc its test, and punkst decides which molecules are inside an ROI (a 0.01 um grid,
the outline included, holes left out). This count is correct. The molecule table route reads the outer outline of
an ROI only, so for an ROI with a hole it also counts the molecules inside the hole; for an ROI without a hole a
joint can differ by a few molecules on the outline. both_coverage = fraction
of the ROI's count labeled in both layers. color_a / color_b: the label colours.

--pool NAME: the ROIs are merged into one ROI NAME before the table is made (sankey.pool_rois, the meaning --pool
has in `cartoagent sankey`): a molecule in several ROIs counts once, so with ROIs that do not overlap every joint is
the sum of the per-ROI joints, and expected, log2oe, the shares, total, both_coverage and log10p are those of the
merged molecules.

Agreement numbers: the JSON result and the log give, per ROI, `nmi` and `ari` (stats.table_agreement on the ROI's
joint table: normalized mutual information and adjusted Rand index over the molecules labelled in both layers;
descriptive, no p-value; with --hard they are the usual NMI and ARI of the top labels).

--groups FILE (cartoagent/groups.py): both layers are mapped to their label groups in the molecule table
first (slots of one molecule in the same group merged), so joint, expected, log2oe and the punkst p-values
are computed on groups; K_a/K_b = group numbers, name_a/name_b = groups, plus a `groups` column, the group
colours, members_a/members_b (each layer's own K in the group, 'K,K'; `plot crosstab --label-mode members:name`
reads them) and background_a/background_b.

--samples a,b|all --pool-samples NAME (a Multi-sample dataset): one crosstab of several Samples pooled. The
joints are summed over the Samples, and expected, log2oe (pseudocount 0.5), frac_of_a and frac_of_b are
recomputed on the pooled joint (summaries.pool_crosstab; the same as a crosstab of the concatenated
molecules, which is checked: provenance `pool_check`); log10p comes from punkst prob-dot rerun on the
concatenated molecules; total and both_coverage are those of the pooled molecules; sample = NAME; roi =
'all' for whole Samples. Pooling adds label K of one Sample to label K of another, so both layers must mean
the same in every Sample: a jointly fitted Model of the Multi-sample dataset (listed in multi-catalog.yaml,
or marked multi-sample / with shared_* tables in each Sample's catalog), or the same external model (the
same projection, same id and number of labels) in every Sample. A layer fitted on each Sample alone exits 3
with the Samples as choices (run crosstab per Sample). Regions: -r SAMPLE=roi.geojson per Sample, or none
(whole Samples); --bbox and --sample are refused (each Sample has its own frame). The pooled Samples share one
Route: with --source auto, fic only when every Sample has it, else pmtiles for all.

--source auto|pmtiles|fic picks the molecule Route (docs/adr/0010; summaries.add_molecule_args): on a local Run
directory 'auto' reads its FICTURE2 output when the files are there, 'pmtiles' reproduces the public numbers. The
provenance records the Route taken (inputs.dataset, inputs.route).
"""

import logging
import time
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import groups as G, layers as laymod, summaries as S, tools
from cartoagent import figure_commands as FC
from cartoagent.cli import add_dataset_args, add_output_args, echo
from cartoagent.commands.composition import num, warn_stored_names
from cartoagent.commands.sankey import pool_rois
from cartoagent.errors import AmbiguousError, UserFixableError
from cartoagent.stats import table_agreement
from cartoagent.summaries import missing_rois, require_molecules
from cartoagent.tsv import write_tsv

log = logging.getLogger("cartoagent")


def register(subparsers):
    p = subparsers.add_parser(
        "crosstab", help="layer A x layer B joint mass, log2(obs/exp) and punkst prob-dot p-values",
        description="Cross-tabulate two annotation layers within ROI(s) of one Sample (repeat --roi; the whole "
                    "Sample when omitted). Only molecules labeled in both layers count (both_coverage says how "
                    "many). Writes <out>.crosstab.tsv (roi layer_a K_a name_a layer_b K_b name_b joint expected "
                    "log2oe frac_of_a frac_of_b log10p log2fc total both_coverage sample dataset color_a color_b) and "
                    "its provenance. log10p is punkst's two-sided 1-df chi-square (tile-op --prob-dot); log2oe gives "
                    "the direction; log2fc is punkst's log2 fold change: log2 of observed over expected.",
        **FC.help_example("crosstab"))
    add_dataset_args(p, positional=True)
    add_output_args(p)
    p.add_argument("--a", "-a", required=True, metavar="LAYER", type=str.strip,
                   help="row layer, e.g. xeniumranger-cell (each molecule's cell cluster)")
    p.add_argument("--b", "-b", required=True, metavar="LAYER", type=str.strip,
                   help="column layer, e.g. t12-f48 (the model's per-molecule decode)")
    S.add_molecule_args(p)
    p.add_argument("--no-pvalue", action="store_true", help="skip punkst prob-dot (log10p = NA)")
    p.add_argument("--groups", metavar="GROUPS.tsv",
                   help="cross-tabulate label groups instead of labels (a groups file; see `cartoagent groups draft`)")
    p.add_argument("--top", type=int, default=3, help="cells per ROI shown in the summary, by joint mass (default 3)")
    p.add_argument("--pool", metavar="NAME",
                   help="pool all ROIs into one table whose `roi` is NAME (as `cartoagent sankey --pool`): the "
                        "molecules of every ROI are put together, so the joint of a pair of labels is the sum over "
                        "the ROIs, and expected, log2oe, the shares and the p-values are those of the pooled "
                        "molecules; a molecule in several (overlapping or nested) ROIs is counted once")
    p.add_argument("--samples", metavar="A,B|all", type=str.strip,
                   help="Samples of a Multi-sample dataset to pool (needs --pool-samples); 'all' = every Sample. "
                        "Give ROIs as -r SAMPLE=roi.geojson, or none for whole Samples")
    p.add_argument("--pool-samples", metavar="NAME", type=str.strip,
                   help="pool the --samples into one crosstab whose `sample` column is NAME: joints summed, "
                        "expected / log2oe recomputed, punkst prob-dot rerun on the concatenated molecules. Both "
                        "layers must be jointly fitted (or the same external model) in every Sample; otherwise "
                        "exit 3")
    p.set_defaults(func=run)


def add_colors(ct, la, lb):
    """color_a / color_b columns from the layers' colour tables (grey when a label has none)."""
    def cmap(lay):
        try:
            return dict(zip(lay.colors["K"].astype(int), lay.colors["hex"]))
        except Exception:   # noqa: BLE001  colours are cosmetic
            return {}
    return S._xt.add_colors(ct, cmap(la), cmap(lb))   # cartoagent-lite's crosstab.add_colors


def summarize(ct, top=3):
    """[{roi, total, both_coverage, nmi, ari, top: [{K_a, name_a, K_b, name_b, joint, log2oe, log10p}]}] per ROI.
    nmi, ari: agreement of the two layers over the molecules labelled in both, from the ROI's joint table
    (stats.table_agreement: descriptive, no p-value; None when a layer has one label there)."""
    out = []
    for roi, g in ct.groupby("roi", sort=False):
        t = g.nlargest(top, "joint")
        agree = table_agreement(g.pivot_table(index="K_a", columns="K_b", values="joint", aggfunc="sum",
                                              fill_value=0.0).to_numpy())
        out.append({"roi": str(roi), "total": num(g["total"].iloc[0]), "both_coverage": num(g["both_coverage"].iloc[0]),
                    "nmi": num(agree["nmi"], 4), "ari": num(agree["ari"], 4),
                    "top": [{"K_a": int(r.K_a), "name_a": str(r.name_a), "K_b": int(r.K_b), "name_b": str(r.name_b),
                             "joint": num(r.joint), "log2oe": num(r.log2oe, 3), "log10p": num(r.log10p, 3)}
                            for r in t.itertuples()]})
    return out


FIT_LEVEL_KEYS = ("shared_post", "shared_info", "shared_de")   # catalog keys of a Multi-sample fit's own tables


def layer_scope(ds, lay):
    """'joint' when the layer's Model was fitted jointly over the Samples of a Multi-sample dataset (listed in
    multi-catalog.yaml, or its Sample catalog entry is marked multi-sample or has shared_* tables),
    'external' for an external model (its labels mean the same in every Sample only when the same projection
    was run on each), else None (fitted on this Sample alone)."""
    from cartoagent.dataset import _factor_list, canonical_model_id   # lazy: data layer
    e = ds.entry(lay.model)
    cat = e["cat"] or {}
    root = {canonical_model_id(f.get("id") or f.get("model_id")) for f in _factor_list(ds._root)} \
        if getattr(ds, "_multi_root", False) else set()
    if e["id"] in root or cat.get("analysis_type") == "multi-sample" or any(cat.get(k) for k in FIT_LEVEL_KEYS):
        return "joint"
    if e["kind"] == "external":
        return "external"
    return None


def joint_layers(ds):
    """Layer ids of a Sample whose Model is jointly fitted over the Samples."""
    out = []
    for lid in ds.layer_ids():
        try:
            if layer_scope(ds, laymod.resolve(ds, lid)) == "joint":
                out.append(lid)
        except UserFixableError:
            continue
    return out


def _sample_keys(args):
    """Sample keys of --samples ('all' = every Sample of the Dataset)."""
    from cartoagent.dataset import open_from_args   # lazy: data layer
    want = [x.strip() for x in args.samples.split(",") if x.strip()]
    if want == ["all"]:
        try:
            ds = open_from_args(args, sample=None)
            want = list(ds.samples)
        except AmbiguousError as e:
            if not getattr(e, "needs_sample", False) or e.choices is None:
                raise
            want = list(e.choices)
    if len(want) < 2 or len(set(want)) != len(want):
        raise UserFixableError(f"--samples needs at least two distinct Samples, got '{args.samples}'")
    return want


def _sample_rois(specs, keys, ds):
    """{sample key: [ROI path]} from -r SAMPLE=path (the key or the Sample's own Dataset id) or a bare path
    (every Sample; logged, since each Sample has its own coordinate frame)."""
    names = {}
    for k in keys:
        names[k] = k
        names[f"{ds.id}-{k}"] = k
        try:
            names[ds._folder_id(k)] = k
        except (KeyError, TypeError):
            pass
    out = {}
    for spec in specs or []:
        s, sep, path = spec.partition("=")
        if sep and not Path(spec).exists():
            if s not in names or names[s] not in keys:
                raise UserFixableError(f"--roi {spec}: Sample '{s}' is not one of {', '.join(keys)}")
            out.setdefault(names[s], []).append(path)
        else:
            log.warning("--roi %s applies to every Sample; ROI coordinates are in each Sample's own frame", spec)
            for k in keys:
                out.setdefault(k, []).append(spec)
    if out:
        miss = [k for k in keys if k not in out]
        if miss:
            raise UserFixableError(f"no --roi for Sample(s) {', '.join(miss)}: give -r SAMPLE=roi.geojson for "
                                   "every Sample, or none for whole Samples")
    return out


def pooled_route(dss, lays, source):
    """One molecule Route for every pooled Sample (molecules.choose_source): 'auto' gives fic only when every Sample
    has it, else pmtiles for all (a pooled table never mixes Routes); an explicit Route must hold for each."""
    from cartoagent import molecules as M   # lazy: data layer
    routes = [M.choose_source(d, ly, source) for d, ly in zip(dss, lays)]
    if len(set(routes)) > 1:
        log.warning("Samples %s have no FICTURE2 output for this layer, so every Sample is read from its Catalog's "
                    "PMTiles (Samples are never mixed between the two)",
                    ", ".join(d.sample for d, r in zip(dss, routes) if r != "fic"))
        for d, ly in zip(dss, lays):
            M.choose_source(d, ly, "pmtiles")   # exit 4 for a Layer only the fic Route has
        return "pmtiles"
    return routes[0]


def run_pooled(args, out, t0):
    """crosstab of several Samples pooled (--samples + --pool-samples); see the module doc."""
    from cartoagent.dataset import open_from_args   # lazy: data layer
    if args.sample:
        raise UserFixableError("--samples pools several Samples; --sample picks one (drop one of them)")
    if args.bbox:
        raise UserFixableError("--bbox is not used with --samples: each Sample has its own frame; give "
                               "-r SAMPLE=roi.geojson per Sample")
    keys = _sample_keys(args)
    dss = [open_from_args(args, sample=k) for k in keys]
    if not dss[0].is_multi_sample or len({d.catalog_url for d in dss}) != 1:
        raise UserFixableError("--samples pools Samples of one Multi-sample dataset; independent Datasets have "
                               "unrelated labels")
    keys = [d.sample for d in dss]
    if len(set(keys)) != len(keys):
        raise UserFixableError(f"--samples names one Sample twice ({args.samples} -> {', '.join(keys)})")
    lays = [laymod.resolve_many(d, [args.a, args.b]) for d in dss]
    if len(lays[0]) != 2:
        raise UserFixableError("--a and --b must be different layers")
    scopes = {}
    for side in (0, 1):
        lid = lays[0][side].id
        sc = {layer_scope(d, ly[side]) for d, ly in zip(dss, lays)}
        ks = {int(ly[side].n_labels) for ly in lays}
        if sc != {"joint"} and sc != {"external"}:
            joint = joint_layers(dss[0])
            raise AmbiguousError(
                f"layer {lid} is fitted on each Sample alone: its label K means different things in different "
                f"Samples, so pooling would add unrelated labels. Run crosstab on one Sample (--sample, one of "
                f"{', '.join(keys)}), or pool jointly fitted layers ({', '.join(joint) or 'none in this Dataset'})",
                choices=keys)
        if len(ks) != 1:
            raise UserFixableError(f"the Samples disagree on the number of labels of {lid}: {sorted(ks)}")
        scopes[lid] = sc.pop()
        if scopes[lid] == "external":
            log.warning("%s is an external model: pooling assumes the same projection (same reference and "
                        "labels) was run on every Sample", lid)
    rois = _sample_rois(args.roi, keys, dss[0])
    route = pooled_route(dss, lays, args.source)
    frames, inputs = [], {"samples": keys, "sample_ids": [d.sample_id() for d in dss], "route": route,
                          "per_sample": {}}
    for d, k in zip(dss, keys):
        _, df_k, inp = S.load_for(args, [args.a, args.b], ds=d, rois=rois.get(k, []), source=route)
        inputs["per_sample"][k] = inp
        if df_k is not None:
            require_molecules(d, df_k, inp)
            frames.append(df_k.assign(_sample=k))
    if tools.is_dry_run():
        return {"dry_run": True, "dataset": dss[0].name, "samples": keys}
    a, b = frames[0].attrs["layers"]
    roi_name = "all" if not rois else "+".join(dict.fromkeys(str(r) for f in frames for r in f["roi"].unique()))
    cat = pd.concat(frames, ignore_index=True)
    cat["roi"] = roi_name
    cat.attrs.update(frames[0].attrs)
    ds = dss[0]
    maps, groups = None, None
    la, lb = lays[0]
    if args.groups:
        groups = G.load_groups(args.groups)
        cat, (la, lb), maps = G.remap_table(cat, [la, lb], groups)
    # per-Sample tables (roi = the Sample key) and their pool: the check that pooling = concatenating
    per = S.crosstab(ds, cat.assign(roi=cat["_sample"]), la, lb, hard=args.hard)
    pooled = S.pool_crosstab([per.assign(roi=roi_name)], sample=args.pool_samples)
    ct = S.crosstab(ds, cat.drop(columns="_sample"), la, lb, hard=args.hard)
    m = ct.merge(pooled[["K_a", "K_b", "joint", "log2oe"]], on=["K_a", "K_b"], how="outer", suffixes=("", "_pool"))
    pool_check = {"max_abs_joint_diff": num(np.nanmax(np.abs(m["joint"].fillna(0) - m["joint_pool"].fillna(0)))
                                            if len(m) else 0.0),
                  "max_abs_log2oe_diff": num(np.nanmax(np.abs(m["log2oe"] - m["log2oe_pool"])) if len(m) else 0.0),
                  "cells": int(len(m))}
    if (pool_check["max_abs_joint_diff"] or 0) > 1e-6 * max(float(ct["joint"].max()) if len(ct) else 0, 1):
        log.warning("pooled joints differ from the crosstab of the concatenated molecules: %s", pool_check)
    ct["sample"] = args.pool_samples
    check = None
    if not args.no_pvalue:
        check = S.add_log10p(ct, cat.drop(columns="_sample"), ds, la, lb, hard=args.hard, workdir=out.parent)
    ct = add_colors(ct, la, lb)
    if groups is not None:   # groups, group colours, members_a/_b ('K,K'), background_a/_b
        ct = G.annotate_crosstab(ct, groups, maps)
    path = write_tsv(ct, f"{out}.crosstab.tsv")
    summary = summarize(ct, args.top)
    per_sample = [{"sample": str(k), "total": num(g["total"].iloc[0]), "both_coverage": num(g["both_coverage"].iloc[0])}
                  for k, g in per.groupby("roi", sort=False)]
    echo(f"crosstab  {ds.name}  pooled Samples {', '.join(keys)} as {args.pool_samples}  {a} x {b}  ("
         f"{'hard K1' if args.hard else 'posterior-weighted K1..K3'}" + (f", groups {args.groups}" if args.groups else "")
         + ")")
    for s in per_sample:
        cov = "NA" if s["both_coverage"] is None else f"{s['both_coverage']:.3f}"
        echo(f"  Sample {s['sample']:<12} total {s['total'] or 0:.1f}, labeled in both {cov}")
    _echo_summary(summary)
    params = {"a": a, "b": b, "hard": args.hard, "groups": args.groups, "samples": keys,
              "source": args.source, "route": route,
              "pool_samples": args.pool_samples, "layer_scope": scopes, "pseudocount_log2oe": S.PSEUDO,
              "genes": next(iter(inputs["per_sample"].values())).get("genes"),
              "log10p": "none" if args.no_pvalue else "punkst tile-op --prob-dot on the concatenated molecules",
              "elapsed_s": round(time.time() - t0, 2)}
    inputs = {"dataset": S.dataset_record(ds, route), **inputs}   # the Multi-sample dataset; per_sample: each Sample
    prov = tools.write_provenance(out, kind="crosstab", inputs=inputs, outputs=[path], params=params,
                                  notes={"joins": {k: f.attrs.get("joins") for k, f in zip(keys, frames)},
                                         "probdot_check": check, "pool_check": pool_check, "per_sample": per_sample,
                                         "group_map": maps})
    echo(str(path))
    return {"dataset": ds.name, "samples": keys, "route": route, "pool_samples": args.pool_samples, "a": a, "b": b,
            "hard": args.hard, "groups": args.groups, "outputs": [str(path)],
            "provenance": str(prov) if prov else None, "probdot_check": check, "pool_check": pool_check,
            "per_sample": per_sample, "summary": summary}


def _echo_summary(summary):
    for s in summary:
        cov = "NA" if s["both_coverage"] is None else f"{s['both_coverage']:.3f}"
        agree = "" if s.get("nmi") is None else (
            f", agreement NMI {s['nmi']:.3f}" + ("" if s.get("ari") is None else f" ARI {s['ari']:.3f}"))
        echo(f"  {s['roi']:<12} total {s['total'] or 0:.1f}, labeled in both {cov}{agree}; top: "
             + ", ".join(f"({t['K_a']}:{t['name_a']}, {t['K_b']}:{t['name_b']}) {t['joint']:.1f} log2oe "
                         f"{t['log2oe']:.2f}" + (f" log10p {t['log10p']:.1f}" if t["log10p"] is not None else "")
                         for t in s["top"]))


def _punkst_crosstab(args, out, t0):
    """The result of `crosstab` for two decode Layers over ROIs on the pmtiles Route, made by punkst itself
    (summaries.crosstab_punkst: one `tile-op --prob-dot --prob-dot-paired` call per ROI, no molecule table), or
    None when the molecule table is summed instead: --hard, --groups, --pool, --genes, --no-pvalue, a dry run, the
    whole Sample, a '-cell' Layer, the fic Route or a punkst older than v0.1.6. The test is the one the molecule
    table route runs (`tile-op --prob-dot`), on the same joint mass."""
    if any((args.hard, args.groups, args.pool, getattr(args, "genes", None), args.no_pvalue, tools.is_dry_run())):
        return None
    from cartoagent import molecules as M   # lazy: data layer
    from cartoagent.dataset import open_from_args
    ds = open_from_args(args)
    lays = laymod.resolve_many(ds, [args.a, args.b])
    if len(lays) != 2 or lays[0].id == lays[1].id:
        return None   # the molecule table route says what is wrong
    la, lb = lays
    route = M.choose_source(ds, lays, args.source)
    regs = M.regions(args.roi, S.parse_bbox(args.bbox))
    why = S.crosstab_punkst_unavailable(ds, la, lb, regs, route)
    if why:
        log.info("crosstab from the molecule table: %s", why)
        return None
    ct = S.crosstab_punkst(ds, la, lb, regs, refresh=args.refresh)
    inputs = S.dataset_inputs(ds, route, regs)
    if not len(ct):
        require_molecules(ds, ct, inputs)
    miss = missing_rois(inputs, ct["roi"].unique())
    ct = add_colors(ct, la, lb)
    path = write_tsv(ct, f"{out}.crosstab.tsv")
    summary = summarize(ct, args.top)
    names_warning = warn_stored_names(ds, [la.id, lb.id])
    echo(f"crosstab  {ds.name}  sample {ds.sample}  {la.id} x {lb.id}  (posterior-weighted K1..K3; joined and "
         "tested by punkst)")
    _echo_summary(summary)
    params = {"a": la.id, "b": lb.id, "hard": False, "bbox": args.bbox, "groups": None, "source": args.source,
              "route": route, "genes": None, "pool": None, "pooled_rois": None, "pool_duplicates_dropped": 0,
              "pseudocount_log2oe": S.PSEUDO, "method": S.PROBDOT_PAIRED, "log10p": S.PROBDOT_PAIRED,
              "elapsed_s": round(time.time() - t0, 2)}
    prov = tools.write_provenance(out, kind="crosstab", inputs=inputs, outputs=[path], params=params,
                                  notes={"joins": None, "probdot_check": None, "group_map": None,
                                         "empty_rois": miss})
    echo(str(path))
    return {"dataset": ds.name, "sample": ds.sample, "route": route, "a": la.id, "b": lb.id, "hard": False,
            "groups": None, "pool": None, "pooled_rois": None, "outputs": [str(path)],
            "provenance": str(prov) if prov else None, "probdot_check": None, "empty_rois": miss,
            "summary": summary, "names_warning": names_warning}


def run(args):
    t0 = time.time()
    out = tools.ensure_parent(args.out)
    if bool(args.samples) != bool(args.pool_samples):
        raise UserFixableError("--samples and --pool-samples go together: --samples a,b --pool-samples NAME pools "
                               "Samples; for one Sample use --sample")
    if args.samples:
        if args.pool:
            raise UserFixableError("--pool merges the ROIs of one Sample; with --samples the ROIs of the pooled "
                                   "Samples are already merged into one table: drop --pool")
        return run_pooled(args, out, t0)
    fast = _punkst_crosstab(args, out, t0)
    if fast is not None:
        return fast
    ds, df, inputs = S.load_for(args, [args.a, args.b])
    if df is None:   # --dry-run
        return {"dry_run": True, "dataset": ds.name, "sample": ds.sample}
    if len(df.attrs["layers"]) != 2:
        raise UserFixableError("--a and --b must be different layers")
    require_molecules(ds, df, inputs)
    a, b = df.attrs["layers"]
    miss = missing_rois(inputs, df["roi"].unique())
    pooled, pool_dups = None, 0
    if args.pool:
        pooled = [str(r) for r in dict.fromkeys(df["roi"].astype(str))]
        df, pool_dups = pool_rois(df, args.pool)
        if pool_dups:
            log.warning("--pool: %d molecules lie in more than one ROI; each is counted once", pool_dups)
    maps, groups = None, None
    if args.groups:
        groups = G.load_groups(args.groups)
        df, (la, lb), maps = G.remap_table(df, laymod.resolve_many(ds, [a, b]), groups)
    else:
        la, lb = laymod.resolve_many(ds, [a, b])
    ct = S.crosstab(ds, df, la, lb, hard=args.hard)
    check = None
    if not args.no_pvalue:
        check = S.add_log10p(ct, df, ds, la, lb, hard=args.hard, workdir=out.parent)
    ct = add_colors(ct, la, lb)
    if groups is not None:   # groups, group colours, members_a/_b ('K,K'), background_a/_b
        ct = G.annotate_crosstab(ct, groups, maps)
    path = write_tsv(ct, f"{out}.crosstab.tsv")
    summary = summarize(ct, args.top)
    names_warning = None if groups is not None else warn_stored_names(ds, [a, b])
    if pooled:
        echo(f"pooled {len(pooled)} ROIs ({', '.join(pooled)}) into '{args.pool}'")
    echo(f"crosstab  {ds.name}  sample {ds.sample}  {a} x {b}  ("
         f"{'hard K1' if args.hard else 'posterior-weighted K1..K3'}" + (f", groups {args.groups}" if args.groups else "")
         + ")")
    _echo_summary(summary)
    params = {"a": a, "b": b, "hard": args.hard, "bbox": args.bbox, "groups": args.groups,
              "source": args.source, "route": inputs.get("route"),
              "genes": inputs.get("genes"), "pool": args.pool, "pooled_rois": pooled,
              "pool_duplicates_dropped": pool_dups,
              "pseudocount_log2oe": S.PSEUDO,
              "log10p": "none" if args.no_pvalue else "punkst tile-op --prob-dot on merged indexed TSV",
              "elapsed_s": round(time.time() - t0, 2)}
    prov = tools.write_provenance(out, kind="crosstab", inputs=inputs, outputs=[path], params=params,
                                  notes={"joins": df.attrs.get("joins"), "probdot_check": check,
                                         "group_map": maps, "empty_rois": miss})
    echo(str(path))
    return {"dataset": ds.name, "sample": ds.sample, "route": inputs.get("route"), "a": a, "b": b, "hard": args.hard,
            "groups": args.groups, "pool": args.pool, "pooled_rois": pooled,
            "outputs": [str(path)], "provenance": str(prov) if prov else None, "probdot_check": check,
            "empty_rois": miss, "summary": summary, "names_warning": names_warning}
