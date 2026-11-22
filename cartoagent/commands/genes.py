"""`cartoagent genes count|score|enrich`: gene-level statistics of Datasets, without labels (cartoagent.genestats).

    genes count DATASET.. | --collection C  -g G,G [--platform P] [--tissue T] [--organism O] [-o OUT]
        <out>.genes_count.tsv: dataset sample platform n_genes n_count gene gene_in_dataset present count count_rank
        (genes_bin_counts.json of each Dataset; gene names match case-insensitively)
    genes score DATASET.. -g G,G [--bin 50] [--zoom 13] -o OUT
        <out>.genes_score.tsv: ... gene count count_rank localization bins_half n_read n_tissue_bins zoom
    genes enrich DATASET -r ROI [--background B] [--reference REF] [--genes ..] [--zoom 14] -o OUT
    genes enrich DATASET --mask-gene G --quantile Q [--reference REF] [--bbox ..] [--zoom 14] -o OUT
        <out>.genes_enrich.tsv (ROI mode: gene n_roi n_background density_roi density_background enrichment
        enrichment_norm share_in_roi total_count [count_in_panel]; mask mode: gene gene_in_reference enrichment
        frac_in_mask n_reference count_in_panel)
Each writes provenance next to its TSV. score and enrich read molecule points from the genes PMTiles at a tile zoom
(--zoom; coarse by default, so they read a subsample: the PMTiles thin their lower zooms, densest areas first).
"""

import logging

import pandas as pd

from cartoagent import cartostore, genestats as G, params, roi as roimod, tools
from cartoagent.cli import add_dataset_args, add_group, echo, stripped
from cartoagent.dataset import open_dataset, open_from_args
from cartoagent.errors import AmbiguousError, UserFixableError
from cartoagent.summaries import parse_genes
from cartoagent.tsv import write_tsv

log = logging.getLogger("cartoagent")

SCORE_ZOOM = 13    # carto-ops-custom gene_locate.py score default ("fast, subsampled")
ENRICH_ZOOM = 14   # a coarse default: whole-Sample reads at the max zoom took over 30 min on large boxes
ZOOM_HELP = ("tile zoom to read molecules at, or 'max' for every molecule. Lower zooms are thinned when the PMTiles "
             "are built (densest areas first), so the default reads a SUBSAMPLE: fast, and fine for ratios over "
             "20-50 µm bins; use 'max' (or 16+) for small ROIs or rare genes. An archive without tiles at that zoom "
             "fails (exit 5)")


def register(subparsers):
    sub = add_group(subparsers, "genes", help="gene-level statistics without labels: Catalog counts, localization, "
                                              "surrogate markers and ROI enrichment",
                    description="Gene-level statistics of Datasets, read from their genes tables and genes PMTiles, "
                                "with no labels: how many molecules each gene has in each Dataset (count), how "
                                "spatially localized it is (score), and which genes are enriched in a structure, "
                                "defined by an ROI or by a canonical marker's densest bins (enrich).")

    c = sub.add_parser("count", help="each gene's total count per Dataset (genes_bin_counts.json)",
                       description="Each gene's total count, and its rank among the Dataset's genes, in each Dataset: "
                                   "listed, or every Dataset of a CartoStore Collection (optionally filtered by "
                                   "platform, tissue, organism). Reads only genes_bin_counts.json. Gene names match "
                                   "case-insensitively. A Multi-sample dataset without --sample gives every Sample.")
    c.add_argument("datasets", nargs="*", metavar="DATASET", type=stripped,
                   help="Datasets: Aliases, CartoStore ids, Catalog paths or URLs")
    c.add_argument("--collection", type=stripped, help="every Dataset of this CartoStore Collection (id or name)")
    for f in ("platform", "tissue", "organism"):
        c.add_argument(f"--{f}", type=stripped, help=f"with --collection: keep Datasets whose {f} contains this")
    _common(c, genes_required=True)
    c.add_argument("--out", "-o", help="output prefix: writes <out>.genes_count.tsv and provenance (default: print "
                                       "only)")
    c.set_defaults(func=run_count)

    s = sub.add_parser("score", help="how localized each gene is: share in its densest 5%% of tissue bins / 0.05",
                       description="Abundance and spatial localization of genes in each Dataset. localization = the "
                                   "share of a gene's molecules in its densest 5% of the tissue's occupied bins "
                                   "(tissue = bins holding any molecule of the scored genes) divided by 0.05: 1 is "
                                   "uniform over the tissue, 20 is all in 5% of it. bins_half = the number of bins "
                                   "holding half of the gene (compactness). Molecules are read at --zoom (a "
                                   "subsample by default).")
    s.add_argument("datasets", nargs="+", metavar="DATASET", type=stripped,
                   help="Datasets: Aliases, CartoStore ids, Catalog paths or URLs")
    _common(s, genes_required=True)
    s.add_argument("--bin", type=float, default=None,
                   help="bin side in µm (default 50, as carto-ops gene_locate scored genes; or genes.score_bin_um "
                        "in --params)")
    s.add_argument("--zoom", default=str(SCORE_ZOOM), help=f"{ZOOM_HELP} (default {SCORE_ZOOM})")
    s.add_argument("--refresh", action="store_true", help="re-extract even when cached")
    s.add_argument("--out", "-o", required=True, help="output prefix: writes <out>.genes_score.tsv and provenance")
    params.add_params_arg(s)
    s.set_defaults(func=run_score)

    e = sub.add_parser("enrich", help="genes enriched in an ROI, or surrogate markers of a structure from a "
                                      "reference",
                       description="Which genes mark a structure. ROI mode (--roi): every gene's density in the ROI "
                                   "against a background (--background, default the ROI's bounding box; the "
                                   "background never includes the ROI), per 10,000 µm², with enrichment normalised "
                                   "by all molecules. Mask mode (--mask-gene): in a whole-transcriptome reference "
                                   "(--reference, default the Dataset itself), the marker's densest bins make a "
                                   "structure mask, and every gene of the Dataset's panel found in the reference is "
                                   "ranked by its share inside the mask over the mask's share of the tissue: "
                                   "surrogate markers for a targeted panel without the canonical one. A mask over "
                                   "25% of the tissue is warned about. Check top genes on a map: a high enrichment "
                                   "from a few hundred molecules can be noise.")
    add_dataset_args(e, model=False, roi=True, positional=True)
    e.add_argument("--background", action="append", default=[], metavar="GEOJSON",
                   help="ROI mode: background region(s) (GeoJSON, repeatable; their union). Default: the ROI's "
                        "bounding box. The ROI is always removed from it")
    e.add_argument("--mask-gene", type=stripped, help="mask mode: the canonical marker of the structure, in the "
                                                     "reference")
    e.add_argument("--reference", type=stripped,
                   help="the Dataset the molecules are read from (a whole-transcriptome reference of the same "
                        "organism and tissue); DATASET then supplies the panel genes and their counts. Default: "
                        "DATASET itself")
    e.add_argument("--reference-sample", type=stripped, help="Sample of a Multi-sample --reference")
    e.add_argument("--bbox", help="mask mode: xmin,ymin,xmax,ymax in reference µm (default: the whole Sample)")
    e.add_argument("--quantile", type=float, default=None,
                   help="mask mode: mask bins are those at or above this quantile of the marker's bin counts over "
                        "tissue bins. No default: carto-ops-custom gene_enrich.py used 0.97, tuned for the kidney "
                        "glomerulus marker NPHS2 on one Dataset, a starting point to check against the mask share "
                        "it reports. Or genes.mask_quantile in --params; with neither, mask mode exits 4")
    e.add_argument("--bin", type=float, default=None,
                   help="mask mode: bin side in µm (default 20, inherited from carto-ops gene_enrich; or "
                        "genes.mask_bin_um in --params)")
    e.add_argument("--min-reference", type=float, default=None,
                   help="mask mode: rank only genes with at least this many molecules read in the reference "
                        "(default 30, inherited from carto-ops gene_enrich; or genes.mask_min_reference in --params)")
    e.add_argument("--genes", "-g", metavar="G1,G2|@FILE",
                   help="only these genes (default every gene: of the reference in ROI mode, of the panel found in "
                        "the reference in mask mode)")
    e.add_argument("--top", type=int, default=25, help="genes shown in the summary (default 25); the TSV holds all")
    e.add_argument("--min-roi", type=float, default=10,
                   help="ROI mode: the summary shows genes with at least this many ROI molecules (default 10: "
                        "INHERITED, carto-ops-custom gene_enrich.py --min-roi; display only, the TSV holds every "
                        "gene)")
    e.add_argument("--zoom", default=str(ENRICH_ZOOM), help=f"{ZOOM_HELP} (default {ENRICH_ZOOM})")
    e.add_argument("--refresh", action="store_true", help="re-extract even when cached")
    e.add_argument("--out", "-o", required=True, help="output prefix: writes <out>.genes_enrich.tsv and provenance")
    params.add_params_arg(e)
    e.set_defaults(func=run_enrich)


def _common(p, genes_required):
    p.add_argument("--genes", "-g", required=genes_required, metavar="G1,G2|@FILE",
                   help="genes (a comma list, or @FILE with one gene per line)")
    p.add_argument("--sample", "-s", type=stripped,
                   help="Sample of a Multi-sample dataset, or 'all' (default: every Sample)")
    p.add_argument("--runbook", type=stripped, default=None,
                   help="Runbook whose Aliases name Datasets (default: $CARTOAGENT_RUNBOOK, else the "
                        "Runbook the current folder lies in)")


# ---------------------------------------------------------------- opening several Datasets

def _open_samples(ref, sample, runbook, out=None):
    """[Dataset] for one reference: one Sample, or every Sample of a Multi-sample dataset (sample None or 'all')."""
    want = None if (sample or "").lower() in ("", "all") else sample
    try:
        ds = open_dataset(ref, sample=want, runbook=runbook, out=out)
    except AmbiguousError as e:
        if not getattr(e, "needs_sample", False) or not e.choices:
            raise
        return [open_dataset(ref, sample=k, runbook=runbook, out=out) for k in e.choices]
    return [ds]


def _collection_ids(args):
    if not (args.collection or args.platform or args.tissue or args.organism):
        return []
    df = cartostore.search(collection=args.collection, platform=args.platform, tissue=args.tissue,
                           organism=args.organism)
    if not len(df):
        raise UserFixableError("no CartoStore Dataset matches " + ", ".join(
            f"--{k} {v}" for k, v in (("collection", args.collection), ("platform", args.platform),
                                      ("tissue", args.tissue), ("organism", args.organism)) if v))
    df = df.sort_values(["platform", "id"], key=lambda s: s.astype(str))
    return list(df["id"].astype(str))


def _base_row(ds, table):
    return {"dataset": ds.name, "sample": ds.sample, "platform": ds.platform() or "",
            "n_genes": int(len(table)), "n_count": float(table["count"].sum())}


# ---------------------------------------------------------------- count

def run_count(args):
    genes = parse_genes(args.genes)
    refs = list(args.datasets) + _collection_ids(args)
    if not refs:
        raise UserFixableError("give Datasets, or --collection (and/or --platform/--tissue/--organism)")
    refs = list(dict.fromkeys(refs))
    rows, errors = [], {}
    for ref in refs:
        try:
            for ds in _open_samples(ref, args.sample, args.runbook, args.out):
                table = G.gene_table(ds)
                base = _base_row(ds, table)
                rows += [{**base, **r, "error": ""} for r in G.count_rows(table, genes)]
        except (UserFixableError, AmbiguousError) as e:   # report it and go on with the other Datasets
            log.warning("%s: %s", ref, e)
            errors[ref] = str(e)
            rows += [{"dataset": ref, "sample": "", "platform": "", "n_genes": None, "n_count": None, "gene": g,
                      "gene_in_dataset": "", "present": None, "count": None, "count_rank": None, "error": str(e)}
                     for g in genes]
    cols = ["dataset", "sample", "platform", "n_genes", "n_count", "gene", "gene_in_dataset", "present", "count",
            "count_rank", "error"]
    t = pd.DataFrame(rows, columns=cols)
    echo("\t".join(["dataset", "sample", "platform"] + genes))
    for (d, s, pl), g in t.groupby(["dataset", "sample", "platform"], sort=False):
        by = dict(zip(g["gene"], g["count"]))
        echo("\t".join([str(d), str(s), str(pl)] + ["err" if by.get(x) is None or pd.isna(by.get(x))
                                                    else f"{by[x]:.0f}" for x in genes]))
    outputs, prov = [], None
    if args.out and not tools.is_dry_run():   # count runs no tool; a dry run only skips writing
        out = tools.ensure_parent(args.out)
        outputs.append(write_tsv(t, f"{out}.genes_count.tsv"))
        prov = tools.write_provenance(out, kind="genes_count", inputs={"datasets": refs,
                                                                         "collection": args.collection},
                                      outputs=outputs, params={"genes": genes, "platform": args.platform,
                                                               "tissue": args.tissue, "organism": args.organism},
                                      notes={"errors": errors})
        for o in outputs:
            echo(str(o))
    return {**({"dry_run": True} if tools.is_dry_run() else {}),
            "genes": genes, "datasets": refs, "rows": [{k: G.finite(v) if k in ("count", "n_count") else v
                                                         for k, v in r.items()} for r in rows],
            "errors": errors, "outputs": [str(o) for o in outputs], "provenance": str(prov) if prov else None}


# ---------------------------------------------------------------- score

def run_score(args):
    genes = parse_genes(args.genes)
    zoom = G.parse_zoom(args.zoom)
    P = params.from_args(args)
    bin_um = float(P.get("genes", "score_bin_um", flag="--bin", default=50.0,
                         provenance="CONVENTION: carto-ops-custom gene_locate.py score bins (50 µm)"))
    rows, inputs, missing = [], {"datasets": list(args.datasets), "sources": {}}, {}
    dry = tools.is_dry_run()
    for ref in args.datasets:
        for ds in _open_samples(ref, args.sample, args.runbook, args.out):
            table = G.gene_table(ds)
            base = _base_row(ds, table)
            counts = {r["gene"]: r for r in G.count_rows(table, genes)}
            names = [counts[g]["gene_in_dataset"] for g in genes if counts[g]["present"]]
            miss = [g for g in genes if not counts[g]["present"]]
            if miss:
                missing[f"{ds.name}/{ds.sample}"] = miss
                log.warning("%s/%s: not in the gene list: %s", ds.name, ds.sample, ", ".join(miss))
            loc = pd.DataFrame(columns=["gene", "n_read", "localization", "bins_half", "n_tissue_bins"])
            if names:
                pts = G.load_points(ds, genes=names, zoom=zoom, refresh=args.refresh)
                inputs["sources"][f"{ds.name}/{ds.sample}"] = pts.attrs.get("sources")
                if dry:   # the export commands are listed; nothing was read
                    continue
                loc = G.localization(pts, names, bin_um)
            by = {r["gene"]: r for r in loc.to_dict("records")}
            for g in genes:
                c = counts[g]
                lr = by.get(c["gene_in_dataset"], {})
                rows.append({**base, **c, "localization": lr.get("localization"), "bins_half": lr.get("bins_half"),
                             "n_read": lr.get("n_read", 0.0), "n_tissue_bins": lr.get("n_tissue_bins"),
                             "zoom": G.zoom_tag(zoom)})
    cols = ["dataset", "sample", "platform", "n_genes", "n_count", "gene", "gene_in_dataset", "present", "count",
            "count_rank", "localization", "bins_half", "n_read", "n_tissue_bins", "zoom"]
    if dry:   # list the commands; write no TSV or provenance (a real result may sit at --out)
        return {"dry_run": True, "genes": genes, "datasets": list(args.datasets), "zoom": G.zoom_tag(zoom),
                "bin_um": bin_um, "missing_genes": missing, "sources": inputs["sources"],
                "commands": tools.commands_run()}
    out = tools.ensure_parent(args.out)
    t = pd.DataFrame(rows, columns=cols)
    outputs = [write_tsv(t, f"{out}.genes_score.tsv")]
    echo(t[["dataset", "sample", "gene", "count", "count_rank", "localization", "bins_half", "n_read"]]
         .to_string(index=False))
    par = {"genes": genes, "bin_um": bin_um, "zoom": G.zoom_tag(zoom), "dense_share": G.DENSE_SHARE,
           "gates": P.report()}
    prov = tools.write_provenance(out, kind="genes_score", inputs=inputs, outputs=outputs, params=par,
                                  notes={"missing_genes": missing,
                                         "subsample": None if zoom is None else
                                         f"molecules read at tile zoom {zoom}: a subsample"})
    for o in outputs:
        echo(str(o))
    return {"genes": genes, "zoom": G.zoom_tag(zoom), "bin_um": bin_um, "gates": P.report(),
            "rows": [{k: (G.finite(v) if isinstance(v, float) else v) for k, v in r.items()} for r in rows],
            "missing_genes": missing, "outputs": [str(o) for o in outputs], "provenance": str(prov) if prov else None}


# ---------------------------------------------------------------- enrich

def _union_rois(paths, what):
    rois = []
    for p in paths:
        rois += roimod.load_rois(p)
    if not rois:
        raise UserFixableError(f"no {what} given")
    return roimod.union(rois, name=what).geom, [r.name for r in rois]


def run_enrich(args):
    roi_mode, mask_mode = bool(args.roi), bool(args.mask_gene)
    if roi_mode == mask_mode:
        raise UserFixableError("give either --roi (ROI mode) or --mask-gene (mask mode)")
    if roi_mode and (args.bbox or args.quantile is not None or args.bin is not None):
        raise UserFixableError("--bbox, --quantile and --bin belong to mask mode (--mask-gene)")
    if mask_mode and args.background:
        raise UserFixableError("--background belongs to ROI mode (--roi)")
    if args.top < 1:
        raise UserFixableError(f"--top must be >= 1, got {args.top}")
    zoom = G.parse_zoom(args.zoom)
    P = params.from_args(args)
    panel = open_from_args(args)
    ref = open_dataset(args.reference, sample=args.reference_sample, runbook=args.runbook,
                       out=args.out) if args.reference else panel
    same = ref is panel
    ref_table = G.gene_table(ref)
    panel_table = ref_table if same else G.gene_table(panel)
    panel_counts = dict(zip(panel_table["gene"].astype(str), panel_table["count"]))
    totals = dict(zip(ref_table["gene"].astype(str), ref_table["count"]))
    wanted = parse_genes(args.genes)
    inputs = {"dataset": panel.name, "sample": panel.sample,
              "reference": None if same else {"dataset": ref.name, "sample": ref.sample}}
    if roi_mode:
        res = _enrich_roi(args, ref, zoom, wanted, totals, panel_counts, same, inputs)
    else:
        res = _enrich_mask(args, P, ref, zoom, wanted, ref_table, panel_table, same, inputs)
    if res is None:   # dry run: list the commands; write no TSV or provenance (a real result may sit at --out)
        return {"dry_run": True, "mode": "roi" if roi_mode else "mask", "dataset": panel.name,
                "sample": panel.sample, "reference": inputs["reference"], "zoom": G.zoom_tag(zoom),
                "sources": inputs.get("sources"), "gates": P.report(), "commands": tools.commands_run()}
    t, info, shown, header = res
    out = tools.ensure_parent(args.out)
    outputs = [write_tsv(t, f"{out}.genes_enrich.tsv")]
    for line in header:
        echo(line)
    echo(shown.head(args.top).to_string(index=False) if len(shown) else "(no gene passes the summary filter)")
    par = {"mode": "roi" if roi_mode else "mask", "zoom": G.zoom_tag(zoom), "genes": wanted, "gates": P.report(),
           **{k: G.finite(v) if isinstance(v, float) else v for k, v in info.items()}}
    prov = tools.write_provenance(out, kind="genes_enrich", inputs=inputs, outputs=outputs, params=par,
                                  notes={"subsample": None if zoom is None else
                                         f"molecules read at tile zoom {zoom}: a subsample"})
    for o in outputs:
        echo(str(o))
    top = [{k: (G.finite(v) if isinstance(v, float) else v) for k, v in r.items()}
           for r in shown.head(args.top).to_dict("records")]
    return {"mode": par["mode"], "dataset": panel.name, "sample": panel.sample,
            "reference": inputs["reference"], "zoom": G.zoom_tag(zoom), "info": par, "gates": P.report(),
            "top": top, "outputs": [str(o) for o in outputs], "provenance": str(prov) if prov else None}


def _enrich_roi(args, ds, zoom, wanted, totals, panel_counts, same, inputs):
    roi_geom, roi_names = _union_rois(args.roi, "roi")
    bg_given = None
    bg_names = []
    if args.background:
        bg_given, bg_names = _union_rois(args.background, "background")
    bg = G.background_geom(roi_geom, bg_given)
    if bg.is_empty:
        raise UserFixableError("the background is empty once the ROI is removed; give a larger --background")
    b = roimod.bounds([roi_geom] + ([bg_given] if bg_given is not None else []))
    if wanted:
        found, miss = G.match_genes(wanted, totals)
        if miss:
            log.warning("%s/%s: not in the gene list (skipped): %s", ds.name, ds.sample, ", ".join(miss))
        genes = list(found.values())
        if not genes:
            raise UserFixableError(f"none of {', '.join(wanted)} is a gene of {ds.name}/{ds.sample}")
    else:
        genes = sorted(totals)
    pts = G.load_points(ds, genes=genes if wanted else None, bounds=b, zoom=zoom, refresh=args.refresh)
    if tools.is_dry_run():
        inputs["sources"] = pts.attrs.get("sources")
        return None
    t, info = G.roi_enrichment(pts, roi_geom, bg, genes)
    t["total_count"] = [totals.get(g) for g in t["gene"]]
    if not same:
        found, _ = G.match_genes(list(t["gene"]), panel_counts)
        t["count_in_panel"] = [panel_counts.get(found[g], 0) if g in found else 0 for g in t["gene"]]
    inputs.update({"rois": [str(p) for p in args.roi], "roi_names": roi_names,
                   "background": [str(p) for p in args.background] or "bounding box of the ROI",
                   "background_names": bg_names, "sources": pts.attrs.get("sources")})
    info["bounds"] = list(b)
    header = [f"# {ds.name}/{ds.sample}: ROI {info['roi_area']:.0f} µm², background {info['background_area']:.0f} µm² "
              f"(ROI removed); molecules read ROI {info['n_roi_total']:.0f}, background "
              f"{info['n_background_total']:.0f}; all-molecule density ratio {info['density_ratio_all']:.2f} "
              f"(zoom {G.zoom_tag(zoom)})"]
    shown = t[t["n_roi"] >= args.min_roi]
    return t, info, shown, header


def _enrich_mask(args, P, ds, zoom, wanted, ref_table, panel_table, same, inputs):
    # TUNED on one kidney Dataset (NPHS2, carto-ops-custom gene_enrich.py 0.97): no code default (ADR 0006)
    quantile = float(P.get("genes", "mask_quantile", flag="--quantile"))
    bin_um = float(P.get("genes", "mask_bin_um", flag="--bin", default=20.0,
                         provenance="INHERITED: carto-ops-custom gene_enrich.py default bin (20 µm)"))
    min_ref = float(P.get("genes", "mask_min_reference", flag="--min-reference", default=30,
                          provenance="INHERITED: carto-ops-custom gene_enrich.py (genes with < 30 reference "
                                     "molecules skipped)"))
    ref_genes = list(ref_table["gene"].astype(str))
    found_m, _ = G.match_genes([args.mask_gene], ref_genes)
    if args.mask_gene not in found_m:
        raise UserFixableError(f"marker {args.mask_gene} is not a gene of the reference {ds.name}/{ds.sample}")
    marker = found_m[args.mask_gene]
    panel_genes = list(panel_table["gene"].astype(str))
    if wanted:
        fp, miss = G.match_genes(wanted, panel_genes)
        if miss:
            log.warning("not genes of the panel Dataset (skipped): %s", ", ".join(miss))
        panel_genes = list(fp.values())
    to_ref, not_in_ref = G.match_genes(panel_genes, ref_genes)
    if not to_ref:
        raise UserFixableError("no gene of the panel is in the reference")
    log.info("%d panel genes, %d also in the reference", len(panel_genes), len(to_ref))
    bbox = roimod.parse_bbox(args.bbox)
    names = list(dict.fromkeys(list(to_ref.values()) + [marker]))
    pts = G.load_points(ds, genes=names, bounds=bbox, zoom=zoom, refresh=args.refresh)
    if tools.is_dry_run():
        inputs["sources"] = pts.attrs.get("sources")
        return None
    t, info = G.mask_enrichment(pts, marker, list(to_ref.values()), bin_um, quantile, bbox=bbox,
                                min_reference=min_ref)
    back = {v: k for k, v in to_ref.items()}
    panel_counts = dict(zip(panel_table["gene"].astype(str), panel_table["count"]))
    t.insert(0, "gene_in_reference", t["gene"])
    t["gene"] = [back.get(g, g) for g in t["gene_in_reference"]]
    t["count_in_panel"] = [panel_counts.get(g, 0) for g in t["gene"]]
    if info["mask_share"] > G.MASK_WARN_SHARE:
        log.warning("the mask covers %.0f%% of the tissue: enrichment is capped at %.1fx and ranks poorly; raise "
                    "--quantile or give a smaller --bbox", 100 * info["mask_share"], 1 / info["mask_share"])
    info.update({"marker": marker, "quantile": quantile, "bin_um": bin_um, "min_reference": min_ref,
                 "n_panel_genes": len(panel_genes), "n_in_reference": len(to_ref),
                 "not_in_reference": not_in_ref[:50], "same_dataset": same})
    inputs.update({"sources": pts.attrs.get("sources"), "bbox": list(bbox) if bbox else "whole Sample"})
    header = [f"# marker {marker} in {ds.name}/{ds.sample}; mask share of tissue {info['mask_share']:.3f} "
              f"({info['n_mask_bins']} of {info['n_tissue_bins']} bins of {bin_um:g} µm, threshold "
              f"{info['threshold']:g}); {len(to_ref)} of {len(panel_genes)} panel genes in the reference "
              f"(zoom {G.zoom_tag(zoom)})"]
    t = t[["gene", "gene_in_reference", "enrichment", "frac_in_mask", "n_reference", "count_in_panel"]]
    return t, info, t, header
