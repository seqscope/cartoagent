"""`cartoagent compare-models`: correspondence between two factor models (descriptive; no p-values).

    cartoagent compare-models --a DATASET_A:t12-f48 --b MULTI:igan:t12-f48 -o cmp/a_vs_igan
    cartoagent compare-models -d DATASET --models t12-f24,t12-f48 --spatial -r glom.geojson -o cmp/f24_vs_f48

Method: cartoagent/compare.py (genes, per-factor gene distributions, transform, metric, ranks,
Hungarian matching; optional spatial co-occurrence on molecules decoded by both models, read on one molecule
Route for both sides (--source: the Catalogs' genes PMTiles, or a local Run directory's decode .bin; exit 4
when no common Route exists); --pvalue adds punkst prob-dot tests to the spatial crosstab).

Outputs:
  <out>.compare-models.tsv          every factor pair: K_a name_a K_b name_b similarity rank_in_a
                                    rank_in_b mutual_best (+ color_a color_b model_a model_b dataset_a
                                    sample_a layer_a dataset_b sample_b layer_b metric transform n_genes;
                                    --spatial adds spatial_joint spatial_frac_of_a spatial_frac_of_b
                                    spatial_log2oe spatial_mass_a spatial_mass_b)
  <out>.compare-models.matched.tsv  Hungarian pairs, then unmatched factors with their best partner:
                                    status K_a name_a K_b name_b similarity mutual_best rank_in_a
                                    rank_in_b second_b second_sim margin top_genes_a top_genes_b
                                    shared_top_genes model_a model_b (+ spatial columns)
  <out>.spatial.crosstab.tsv        --spatial: the `cartoagent crosstab` table of model A x model B
  <out>.similarity.{pdf,png}        heatmap (as `cartoagent plot similarity`; --no-plot skips it)
  <out>.compare-models.provenance.json
"""

import contextlib
import io
import logging
import time
from types import SimpleNamespace

from cartoagent import compare as C, molecules as M, roi as roimod, summaries as S, tools
from cartoagent import figure_commands as FC
from cartoagent.cli import add_output_args, echo, stripped
from cartoagent.errors import UserFixableError
from cartoagent.tsv import write_tsv

log = logging.getLogger("cartoagent")

SPEC = "DATASET[:SAMPLE]:MODEL"


def register(subparsers):
    p = subparsers.add_parser(
        "compare-models", help="factor-to-factor correspondence of two models (similarity, matching)",
        description="Compare two factor models (of the same or different Datasets, Samples of a Multi-sample "
                    "dataset, or platforms) by the similarity of their per-factor gene distributions, read from "
                    "the Catalogs' model matrices; rank, mutual-best and Hungarian matching; optional spatial "
                    "co-occurrence when both models decode the same molecules. Similarities are descriptive: "
                    "no p-values.",
        **FC.help_example("compare-models", note=f"A side is {SPEC}: DATASET is an Alias of the active "
               "Runbook, a CartoStore Dataset or "
               "Multi-sample dataset id, a local Catalog path or an s3:// / https:// Catalog URL; SAMPLE picks a "
               "Sample of a Multi-sample dataset. A jointly fitted model of a Multi-sample dataset has one matrix "
               "for all its Samples, so SAMPLE may be left out (the first Sample's Catalog is read); a model "
               "fitted per Sample, and --spatial, need it (exit 3 lists the Samples)."))
    add_output_args(p)
    p.add_argument("--a", metavar=SPEC, help="model A (rows), e.g. DATASET:t12-f48; a bare MODEL uses -d/-s")
    p.add_argument("--b", metavar=SPEC, help="model B (columns), e.g. MULTI:igan:t12-f48")
    p.add_argument("--dataset", "-d", type=stripped,
                   help="Dataset for bare model ids in --a/--b and for --models (same forms as DATASET)")
    p.add_argument("--sample", "-s", type=stripped, help="Sample of the Multi-sample dataset given with -d")
    p.add_argument("--runbook", type=stripped, default=None,
                   help="Runbook whose Aliases name Datasets (default: $CARTOAGENT_RUNBOOK, or the Runbook an "
                        "--out path lies in, else the Runbook the current folder lies in)")
    p.add_argument("--models", help="A,B: two models of -d (shorthand for --a/--b)")
    p.add_argument("--genes", default="shared", metavar="shared|panel|FILE",
                   help="genes compared: shared (in both model matrices; default), panel (shared and on both "
                        "spatial gene panels; restricts scRNA-seq reference matrices to measured genes), or a "
                        "file with one gene per line")
    p.add_argument("--metric", choices=C.METRICS, default=C.DEFAULT_METRIC,
                   help=f"similarity of per-factor gene distributions (default {C.DEFAULT_METRIC})")
    p.add_argument("--transform", choices=C.TRANSFORMS, default=C.DEFAULT_TRANSFORM,
                   help="applied to the distributions first: none, sqrt, log, clr, enrich (log vs the "
                        f"model's mean factor) (default {C.DEFAULT_TRANSFORM})")
    p.add_argument("--min-similarity", type=float, default=C.DEFAULT_MIN_SIMILARITY,
                   help="Hungarian pairs below this similarity get status 'weak' (default %(default)s)")
    p.add_argument("--top-genes", type=int, default=8, help="top genes per factor in the matched table (default 8)")
    g = p.add_argument_group("spatial co-occurrence (both models decode the same molecules)")
    g.add_argument("--spatial", action="store_true",
                   help="extract both decodes, join them on (x, y, gene) and add joint-mass columns + "
                        "<out>.spatial.crosstab.tsv; use an ROI or --bbox (a whole Sample is a large extract)")
    g.add_argument("--roi", "-r", action="append", default=[],
                   help="restrict --spatial to ROI(s) (GeoJSON; repeatable)")
    g.add_argument("--bbox", help="restrict --spatial to xmin,ymin,xmax,ymax (µm)")
    g.add_argument("--min-join", type=float, default=0.9,
                   help="minimum fraction of each decode's molecules found in the other (default 0.9); below "
                        "it the models do not decode the same molecules (exit 4)")
    g.add_argument("--pvalue", action="store_true",
                   help="fill log10p of the spatial crosstab with punkst prob-dot (as `cartoagent crosstab`)")
    g.add_argument("--source", choices=M.SOURCES, default="auto",
                   help="molecule Route of BOTH decodes (raw FICTURE2 and PMTiles coordinates do not join): auto "
                        "(default: the local FICTURE2 output when both sides have it, else both from the "
                        "Catalogs' PMTiles), pmtiles, fic (a local Run directory only; exit 4 when a side lacks it)")
    q = p.add_argument_group("heatmap")
    q.add_argument("--no-plot", action="store_true", help="skip <out>.similarity.{pdf,png}")
    q.add_argument("--label-mode", choices=("K", "name", "K:name"), default="K:name",
                   help="factor labels (default K:name)")
    q.add_argument("--font-size", type=float, default=6.5, help="base font size in pt (default 6.5)")
    q.add_argument("--cell-mm", type=float, default=2.4, help="heatmap cell size in mm (default 2.4)")
    q.add_argument("--dpi", type=int, default=300, help="PNG resolution (default 300)")
    p.set_defaults(func=run)


def _sides(args):
    if args.models:
        if args.a or args.b:
            raise UserFixableError("give --models A,B or --a/--b, not both")
        ms = [m.strip() for m in args.models.split(",") if m.strip()]
        if len(ms) != 2:
            raise UserFixableError(f"--models needs exactly two models, got '{args.models}'")
        if not args.dataset:
            raise UserFixableError("--models needs -d DATASET")
        return [(args.dataset, args.sample, m) for m in ms]
    if not (args.a and args.b):
        raise UserFixableError(f"give --a and --b ({SPEC}), or -d DATASET --models A,B")
    return [C.parse_model_spec(x, args.dataset, args.sample) for x in (args.a, args.b)]


def heatmap(pairs, prefix, args, inputs):
    """<prefix>.similarity.{pdf,png} via `cartoagent plot similarity` (commands/plot.py). Returns the paths."""
    from cartoagent.commands import plot as PL
    pargs = SimpleNamespace(value="similarity", order="matched", rows=None, cols=None, min_col_value=0.1,
                            vmin=None, vmax=None, no_box=False, annot="auto", cell_mm=args.cell_mm,
                            label_mode=args.label_mode, title=None, font_size=args.font_size, dpi=args.dpi)
    with contextlib.redirect_stdout(io.StringIO()):   # plot echoes the paths; run() lists every output itself
        return [str(p) for p in PL.similarity_figure(pairs, prefix, pargs, inputs) or []]


def run(args):
    t0 = time.time()
    (da, sa, ma_), (db, sb, mb_) = _sides(args)
    a = C.load_model(da, sa, ma_, need_sample=args.spatial, runbook=args.runbook, out=args.out)
    b = C.load_model(db, sb, mb_, need_sample=args.spatial, runbook=args.runbook, out=args.out)
    if a.label == b.label:
        log.warning("comparing %s with itself", a.label)
    log.info("A = %s (K=%d, %d genes); B = %s (K=%d, %d genes)", a.label, len(a.ks), len(a.matrix),
             b.label, len(b.ks), len(b.matrix))
    pairs, matched, info = C.compare(a, b, args.genes, args.metric, args.transform, args.top_genes,
                                      args.min_similarity)
    notes = {"genes": info["genes"], "n_matched": info["n_matched"], "n_weak": info["n_weak"],
             "n_mutual_best": info["n_mutual_best"], "descriptive": "similarities are descriptive; no p-values"}
    result = {"a": a.label, "b": b.label, "n_a": len(a.ks), "n_b": len(b.ks), "genes_used": info["genes"]["used"],
              "metric": args.metric, "transform": args.transform}
    outputs = []
    out = None if tools.is_dry_run() else tools.ensure_parent(args.out)
    route = None                     # the molecule Route of --spatial (both sides); None: model matrices only
    if args.spatial:
        rois = [r for path in args.roi for r in roimod.load_rois(path)] or None
        bbox = S.parse_bbox(args.bbox)
        if rois is None and bbox is None:
            log.warning("--spatial without --roi/--bbox extracts both decodes of the whole Sample")
        df, st = C.joined_decodes(a, b, rois=rois, bbox=bbox, source=args.source)
        route = st["route"]
        if tools.is_dry_run():
            return dict(result, dry_run=True, route=route, commands=tools.commands_run())
        log.info("spatial join (%s Route): %d of %d (A) / %d (B) molecules matched on (x, y, gene) (%.4f / %.4f)",
                 route, st["n_joined"], st["n_a"], st["n_b"], st["match_a"], st["match_b"])
        notes["spatial_join"] = st
        if min(st["match_a"], st["match_b"]) < args.min_join:
            raise UserFixableError(
                f"only {st['match_a']:.3f} / {st['match_b']:.3f} of the molecules of {a.label} / {b.label} are "
                f"in both decodes (< --min-join {args.min_join}): the models do not decode the same molecules "
                "(different tissue or coordinates); drop --spatial")
        ct = C.spatial_crosstab(a, b, df, pvalue=args.pvalue, workdir=out.parent,
                                coverage=min(st["match_a"], st["match_b"]))
        outputs.append(str(write_tsv(ct, f"{out}.spatial.crosstab.tsv")))
        pairs, matched = C.add_spatial(pairs, matched, ct)
        m = matched[matched.status.isin(["matched", "weak"])]
        agr = C.spatial_agreement(matched)
        notes["spatial_agreement"] = {
            "matched_pairs_where_spatial_best_agrees": int(m.spatial_agrees.sum()), "matched_pairs": len(m),
            "status_matched": agr}
        empty = matched[matched["empty_factor"]]
        if len(empty):
            notes["empty_factors"] = {
                "a": sorted(int(k) for k in empty.loc[empty.spatial_mass_a <= 0, "K_a"] if k >= 0),
                "b": sorted(int(k) for k in empty.loc[empty.spatial_mass_b <= 0, "K_b"] if k >= 0)}
            log.info("empty factors (no decoded mass here; their pairs are not correspondences): A %s, B %s",
                     notes["empty_factors"]["a"] or "-", notes["empty_factors"]["b"] or "-")
        result["spatial_join"] = st
        result["route"] = route
        result["spatial_agreement"] = agr
        if agr["n_matched"]:
            echo(f"spatial agreement: {agr['n_agree']} of {agr['n_matched']} matched pairs are also the spatial "
                 f"best partner ({100 * (agr['mass_share_agree'] or 0):.0f}% of A's mass)")
    if tools.is_dry_run():
        return dict(result, dry_run=True)
    outputs.insert(0, str(write_tsv(pairs, f"{out}.compare-models.tsv")))
    outputs.insert(1, str(write_tsv(matched, f"{out}.compare-models.matched.tsv")))
    m = matched[matched.status == "matched"]
    med = float(m.similarity.median()) if len(m) else None   # None, not NaN: --json must stay strict JSON
    echo(f"{a.label} vs {b.label}: {info['genes']['used']} genes ({args.genes}), {args.metric}/{args.transform}; "
         f"{len(m)} matched pairs (+{info['n_weak']} weak < {args.min_similarity:g}), {info['n_mutual_best']} "
         f"mutual best; median matched similarity {'-' if med is None else f'{med:.3f}'}")
    for r in m.head(8).itertuples():
        echo(f"  {r.K_a}:{r.name_a} <-> {r.K_b}:{r.name_b}  {r.similarity:.3f}"
             + (" (mutual best)" if r.mutual_best else ""))
    if len(m) > 8:
        echo(f"  ... {len(m) - 8} more in {outputs[1]}")
    if not args.no_plot:
        outputs += heatmap(pairs, f"{out}.similarity", args, {"tables": outputs[:1]})
    params = {"a": a.label, "b": b.label, "genes": args.genes, "metric": args.metric, "transform": args.transform,
              "min_similarity": args.min_similarity, "spatial": args.spatial, "rois": args.roi, "bbox": args.bbox,
              "min_join": args.min_join, "pvalue": args.pvalue, "elapsed_s": round(time.time() - t0, 2)}
    inputs = {side: {"dataset": ref.ds.provenance_record(route=route), "model": ref.model,
                     "fit_level": ref.fit_level} for side, ref in (("a", a), ("b", b))}
    notes["order_a"], notes["order_b"] = info["order_a"], info["order_b"]
    notes["genes_used"] = info["genes_used"]
    prov = tools.write_provenance(f"{out}.compare-models", inputs=inputs, outputs=outputs, params=params, notes=notes)
    for o in outputs + ([str(prov)] if prov else []):
        echo(o)
    result.update({"n_matched": info["n_matched"], "n_weak": info["n_weak"],
                   "n_mutual_best": info["n_mutual_best"], "median_matched_similarity": med,
                   "matched": [{"K_a": int(r.K_a), "name_a": r.name_a, "K_b": int(r.K_b), "name_b": r.name_b,
                                "similarity": float(r.similarity), "mutual_best": bool(r.mutual_best)}
                               for r in m.itertuples()],
                   "outputs": outputs, "provenance": str(prov) if prov else None})
    return result
