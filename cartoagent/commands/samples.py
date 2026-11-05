"""`cartoagent samples profile`: whole-Sample ("bulk") profiles of a Multi-sample dataset, to infer organ,
histology, donor or sex when no Sample sheet exists yet, and to group unlabelled Samples.

    cartoagent samples profile MULTIDATASET [-m MODEL] [--markers G,..] [--top 20] -o OUT

A Sample's bulk is its gene totals: its published pixel pseudobulk summed over Factors (default; --source post),
or its raw panel counts (genes_bin_counts.json; --source raw). Writes
  <out>.markers.tsv     gene, one column per Sample: counts per 10k of the marker genes (--markers, default a
                        pan-tissue lineage panel; matched case-insensitively); the first row, gene 'total_M', is
                        each Sample's total count in millions
  <out>.enriched.tsv    sample rank gene per10k others_mean_per10k fold: the genes most enriched in each Sample
                        over the mean of the others (at least --min-per10k per 10k in that Sample)
  <out>.similarity.tsv  Sample x Sample Pearson r of log1p(per-10k) profiles (the shared gene baseline removed
                        with three or more Samples), to group replicates, donors or conditions
  <out>.sex.tsv         sample total_M XIST_cpm Y_cpm F_genes_in_panel Y_genes_in_panel sex_call source: XIST and
                        Y genes per million from the RAW panel (genes_bin_counts.json), because a fitted model can
                        drop them; gene names matched case-insensitively (mouse Xist, Ddx3y, Eif2s3y). When every
                        Sample publishes the same pooled table, or none, the per-Sample model pseudobulk is used and
                        only a relative call is possible
plus <out>.samples.provenance.json. Values in these tables are evidence for a Sample sheet, never Catalog facts:
write what you conclude into the Sample sheet with its basis. Ported from carto-ops-custom ms_bulk_markers.py.
"""

import logging
import time

import pandas as pd

from cartoagent import dataset as dsmod, params, samplestats as SS, tools
from cartoagent.cli import add_group, add_output_args, echo, stripped
from cartoagent.commands.da import multi_dataset_args, per_sample_profile, sample_keys
from cartoagent.errors import AmbiguousError, UserFixableError
from cartoagent.tsv import write_tsv

log = logging.getLogger("cartoagent")


def register(subparsers):
    sub = add_group(subparsers, "samples", help="whole-Sample profiles of a Multi-sample dataset",
                    description="Sample-level views of a Multi-sample dataset: one row or column per Sample.")
    p = sub.add_parser(
        "profile", help="bulk marker levels, enriched genes, Sample similarity and a sex check per Sample",
        description="Whole-Sample ('bulk') profiles of every Sample of a Multi-sample dataset: marker genes per "
                    "10k, the genes each Sample is enriched for over the others, Sample x Sample similarity, and "
                    "XIST / Y-gene counts per million from the raw panel. Use them to infer organ, histology, donor "
                    "or sex for a Sample sheet (write the conclusion and its basis there). Writes <out>.markers.tsv, "
                    "<out>.enriched.tsv, <out>.similarity.tsv, <out>.sex.tsv and <out>.samples.provenance.json.")
    multi_dataset_args(p)
    add_output_args(p)
    p.add_argument("--layer", "-l", type=stripped,
                   help="the Model whose per-Sample pixel pseudobulk is the bulk (default: --model, else the "
                        "Dataset's only LDA model); not needed with --source raw")
    p.add_argument("--source", choices=("post", "raw"), default="post",
                   help="bulk from the per-Sample pixel pseudobulk summed over Factors (post, default; the genes "
                        "the model kept) or from the raw panel counts (raw, genes_bin_counts.json; every probed "
                        "gene)")
    p.add_argument("--markers", type=stripped,
                   help="comma list of marker genes (default: a pan-tissue lineage panel of "
                        f"{len(SS.DEFAULT_MARKERS)} genes); matched case-insensitively")
    p.add_argument("--top", type=int, default=20, help="enriched genes listed per Sample (default 20)")
    g = p.add_argument_group("gates (each is also a key of module 'samples' in a Parameter file)")
    g.add_argument("--min-per10k", type=float, default=None,
                   help="a gene is enriched only with at least this many counts per 10k in the Sample (default 2, "
                        "the ms_bulk_markers.py author's choice)")
    g.add_argument("--male-y-cpm", type=float, default=None,
                   help="raw panel: Y-gene counts per million at or above which a Sample is called male (default "
                        "5, the ms_bulk_markers.py author's choice)")
    g.add_argument("--female-y-cpm", type=float, default=None,
                   help="raw panel: Y cpm below which a Sample is called female (default 0.5, the "
                        "ms_bulk_markers.py author's choice); between the two the call is 'ambiguous (low Y)'")
    g.add_argument("--y-relative", type=float, default=None,
                   help="relative call for platforms with a probe background: a 'male' below R x the median Y cpm "
                        "of the upper half of Samples is female; with a pooled or missing raw panel the only call "
                        "is this relative one. No default (tuned per platform: carto-ops used 0.1 on a Xenium V1 "
                        "colorectal panel, ~10 cpm RPS4Y1 background in women, and 0.3 for a pooled CosMx panel); "
                        "without it the rule is not applied")
    params.add_params_arg(p)
    p.set_defaults(func=run_profile)


def _gates(P):
    return {"min_per10k": float(P.get("samples", "min_per10k", flag="--min-per10k", default=2.0,
                                      provenance="DRAFT: carto-ops-custom ms_bulk_markers.py author choice")),
            "male_y_cpm": float(P.get("samples", "male_y_cpm", flag="--male-y-cpm", default=5.0,
                                      provenance="DRAFT: carto-ops-custom ms_bulk_markers.py author choice")),
            "female_y_cpm": float(P.get("samples", "female_y_cpm", flag="--female-y-cpm", default=0.5,
                                        provenance="DRAFT: carto-ops-custom ms_bulk_markers.py author choice")),
            "y_relative": P.get("samples", "y_relative", flag="--y-relative", default=params.UNMEASURED)}


def _raw_counts(ds):
    """{gene: count} of a Sample's raw panel (genes_bin_counts.json), or None when the Catalog has none."""
    try:
        df = ds.genes()
    except UserFixableError as e:
        log.warning("%s", e)
        return None
    return {str(g): float(c) for g, c in zip(df["gene"], df["count"])}


def run_profile(args):
    t0 = time.time()
    if args.top < 1:
        raise UserFixableError("--top must be at least 1")
    out = tools.ensure_parent(args.out)
    P = params.from_args(args)
    gt = _gates(P)
    y_rel = None if params.is_unmeasured(gt["y_relative"]) else float(gt["y_relative"])
    keys = sample_keys(args)
    from cartoagent.commands.da import resolve_layer
    opened = {}

    def ds_of(k):
        if k not in opened:
            opened[k] = dsmod.open_from_args(args, sample=k)
        return opened[k]

    ds0 = ds_of(keys[0])
    raw = {}
    for k in keys:
        r = _raw_counts(ds_of(k))
        if r is None:
            raw = None
            break
        raw[k] = r
    pooled = raw is not None and SS.pooled_raw(raw)
    inputs = {"dataset": ds0.name, "catalog": ds0.catalog_url, "samples": keys, "source": args.source}
    post_C, ly = None, None
    if args.source == "post" or raw is None or pooled:
        try:
            ly = resolve_layer(ds0, args)
        except (UserFixableError, AmbiguousError):
            if args.source == "post":
                raise
            log.warning("no jointly fitted model to fall back on for the sex check")
        if ly is not None:
            from cartoagent.annotate.scheme import read_gene_by_factor
            fam = ds0.family(ly.model)
            prof, src = {}, {}
            for k in keys:
                path = per_sample_profile(ds_of(k), ly.model, fam)
                prof[k] = read_gene_by_factor(path).sum(axis=1)
                src[k] = str(path)
            post_C = SS.bulk_matrix(prof)
            inputs.update(layer=ly.id, post=src)
    if args.source == "raw":
        if raw is None:
            raise UserFixableError(f"{ds0.name}: a Sample's Catalog publishes no genes_bin_counts.json; use "
                                   "--source post")
        if pooled:
            log.warning("genes_bin_counts.json is identical in every Sample (one pooled table): the raw profiles "
                        "cannot separate Samples")
        C = SS.bulk_matrix(raw)
    else:
        C = post_C
    C = C.reindex(keys)
    wanted = [g.strip() for g in args.markers.split(",") if g.strip()] if args.markers else list(SS.DEFAULT_MARKERS)
    markers, missing = SS.match_genes(C.columns, wanted)
    if missing:
        log.info("not in the %s profile: %s", "raw panel" if args.source == "raw" else "model", ",".join(missing))
    mk = SS.markers_table(C, markers)
    enr = SS.enriched_table(C, top=args.top, min_per10k=gt["min_per10k"])
    sim, centred = SS.similarity(C)
    if raw is not None and not pooled:
        sex = SS.sex_table_raw(raw, male_cpm=gt["male_y_cpm"], female_cpm=gt["female_y_cpm"], y_relative=y_rel)
        sex_source = "raw"
    elif post_C is not None:
        log.warning("raw panel %s: sex check from the per-Sample model pseudobulk (relative call only)",
                    "pooled (identical in every Sample)" if pooled else "missing")
        sex = SS.sex_table_pseudobulk(post_C.reindex(keys), y_relative=y_rel)
        sex_source = "model pseudobulk"
    else:
        sex, sex_source = None, None
    outputs = [write_tsv(mk, f"{out}.markers.tsv", float_format="%.4g"),
               write_tsv(enr, f"{out}.enriched.tsv", float_format="%.4g")]
    simf = sim.copy()
    simf.insert(0, "sample", simf.index)
    outputs.append(write_tsv(simf, f"{out}.similarity.tsv", float_format="%.4f"))
    if sex is not None:
        outputs.append(write_tsv(sex, f"{out}.sex.tsv", float_format="%.4g"))
    notes = {"similarity_centred": centred, "raw_pooled": pooled, "sex_source": sex_source,
             "markers_missing": missing,
             "sex_relative_rule": "applied" if y_rel is not None else "not applied (no --y-relative)"}
    pr = {"markers": markers, "top": args.top, "gates": P.report(), "elapsed_s": round(time.time() - t0, 2)}
    prov = tools.write_provenance(out, kind="samples", inputs=inputs, outputs=outputs, params=pr, notes=notes)
    _echo(ds0, keys, C, enr, sex, args, pooled)
    for o in outputs:
        echo(str(o))
    return {"dataset": ds0.name, "samples": keys, "source": args.source, "layer": ly.id if ly else None,
            "markers": markers, "markers_missing": missing,
            "totals_M": {k: float(C.loc[k].sum() / 1e6) for k in keys},
            "sex": None if sex is None else [{k: (None if isinstance(v, float) and v != v else v)
                                              for k, v in r.items()} for r in sex.to_dict("records")],
            "similarity_centred": centred, "raw_pooled": pooled, "gates": P.report(),
            "outputs": [str(o) for o in outputs], "provenance": str(prov) if prov else None}


def _echo(ds, keys, C, enr, sex, args, pooled):
    echo(f"samples profile  {ds.name}  {len(keys)} Samples  bulk from "
         + ("the raw panel" if args.source == "raw" else "the per-Sample pixel pseudobulk")
         + ("  (raw panel pooled: identical in every Sample)" if pooled else ""))
    sx = {} if sex is None else {r["sample"]: r for r in sex.to_dict("records")}
    for k in keys:
        top = ", ".join(f"{r.gene}:{r.fold:.0f}" for r in enr[enr["sample"] == k].head(5).itertuples())
        line = f"  {k:<20} total {C.loc[k].sum() / 1e6:8.2f} M  enriched: {top or '-'}"
        if k in sx:
            s = sx[k]
            line += (f"  | sex: {s['sex_call']} (Y {s['Y_cpm']:.1f} cpm of {s['total_M']:.2f} M"
                     + ("" if pd.isna(s["XIST_cpm"]) else f", XIST {s['XIST_cpm']:.1f} cpm") + ")")
        echo(line)
