"""`cartoagent roi review build | merge`: per-cell calls -> CartoScope ROIs for a human to look at -> verdicts
back onto the analysis table (cartoagent.review; skills/define-regions/reference/cartoagent/per-cell-review.md).

build: per_roi/NN_<title>.geojson (one ROI per selected cell: its largest fragment; the files the CartoScope
upload takes, in list order), rois_native.json (all of them), verification_sheet.tsv (title cell reason
list_order n_fragments <--sheet-cols> verdict note), stage_rois.js with --stage-js; provenance
<DIR>/review.provenance.json.
merge: the analysis table with roi_title, verdict and note added; provenance <out stem>.verdicts.provenance.json.
Both Records store a sha256 beside each input file (build: the selection and the cell polygons; merge: the filled
sheet and the analysis table), so the merged table can be found older than what it was made from.
"""

from pathlib import Path

from cartoagent import review as R, roi as roimod, tools
from cartoagent.cli import add_dataset_args, add_group, echo
from cartoagent.errors import UserFixableError

_VERDICT_LINES = "\n".join(f"  {v:<16} {R.VERDICT_HELP[v]}" for v in R.VERDICTS)


def register(sub):
    rv = add_group(sub, "review", help="per-cell review: ROIs for selected cells, a verification sheet, verdicts "
                                       "merged back",
                   description="Per-cell review loop: `build` turns a short selection of segmented cells into "
                               "CartoScope ROI files and a verification sheet; the user looks at each ROI in "
                               "CartoScope and fills the sheet; `merge` joins the verdicts onto the analysis "
                               "table by cell id.")
    import argparse
    b = rv.add_parser(
        "build", help="CartoScope ROI files + verification sheet for selected cells",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Write one CartoScope ROI per selected cell (its largest fragment, catalogId of the Dataset) "
                    "into DIR/per_roi/, all of them into DIR/rois_native.json, and DIR/verification_sheet.tsv "
                    "with empty verdict and note columns.\n\nselection.tsv columns: cell (or cell_id), title, "
                    "reason [, color]. Keep it short (a dozen cells: the strongest cases plus two or three clean "
                    "references per class). Titles encode the call; the part before the first '_' is the class "
                    "(colour, ordering group).\n\nVerdicts the sheet accepts:\n" + _VERDICT_LINES)
    add_dataset_args(b, model=False, roi=False, positional=True)
    src = b.add_mutually_exclusive_group(required=True)
    src.add_argument("--boundaries", metavar="TSV",
                     help="cell polygons from `cartoagent extract --cells` (<out>.boundaries.tsv: roi cell_id K "
                          "name x y area vertices); every column but vertices can go on the sheet")
    src.add_argument("--geojson", metavar="FILE",
                     help="FeatureCollection (.gz allowed), one feature per cell: properties.cell (or cell_id) is "
                          "the id, the other properties are the calls and metrics; geometry the cell's fragments "
                          "(Polygon or MultiPolygon) in the Catalog's µm frame")
    b.add_argument("--select", required=True, metavar="TSV", help="selected cells: cell, title, reason [, color]")
    b.add_argument("--id-col", default=None,
                   help="cell id column of --boundaries (default cell_id) or property of --geojson (default cell, "
                        "then cell_id)")
    b.add_argument("--group", help="short token prefixed to every title as '<group>/' (CartoScope's layer search "
                                   "box filters on it; keep it short, the layer rows are narrow)")
    b.add_argument("--order", choices=R.ORDERS, default="abut",
                   help="ROI list order: abut (default) chains each class by nearest neighbour from its first "
                        "selected cell, so abutting cells sit next to each other in CartoScope's ROI list; given "
                        "keeps the selection order")
    b.add_argument("--sheet-cols", metavar="A,B,C",
                   help="cell properties copied onto the verification sheet between the structural columns and "
                        "the verdict ('' for none). Required: which metrics the reviewer sees is a choice of the "
                        "analysis")
    b.add_argument("--colors", metavar="PREFIX=HEX,..",
                   help=f"ROI colour per title class (the title's part before the first '_'), e.g. "
                        f"A=#3399FF,B=#FF9900; a selection `color` wins; default {R.FALLBACK_COLOR}")
    b.add_argument("--stage-js", action="store_true",
                   help="also write stage_rois.js (window._roiUploadData = [...]) for a browser upload loop")
    b.add_argument("--catalog-id", default=None,
                   help="catalogId written into the ROI files (default: the Catalog id of the Sample; CartoScope "
                        "refuses an upload whose catalogId differs from the loaded Dataset)")
    b.add_argument("--zoom", type=int, default=None,
                   help=f"zoomLevel written into the ROI files (default: the zoom level the Catalog states, else "
                        f"{roimod.DEFAULT_ZOOM})")
    b.add_argument("--out", "-o", required=True, metavar="DIR", help="output folder (created)")
    b.set_defaults(func=run_build)

    m = rv.add_parser(
        "merge", help="join the filled verification sheet onto the analysis table by cell id",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Add roi_title, verdict and note from a filled verification sheet to every row of the "
                    "analysis table whose id matches a sheet cell (other rows get empty values). A verdict "
                    "outside the vocabulary exits 4; free text goes in `note`.\n\nVerdicts:\n" + _VERDICT_LINES)
    m.add_argument("--sheet", required=True, metavar="TSV", help="the filled DIR/verification_sheet.tsv")
    m.add_argument("--cells", required=True, metavar="TSV", help="the analysis table (one row per cell; .gz ok)")
    m.add_argument("--id-col", default="cell_id", help="cell id column of --cells (default %(default)s)")
    m.add_argument("--out", "-o", required=True, metavar="TSV", help="output table (e.g. cells_verified.tsv)")
    m.set_defaults(func=run_merge)


def with_hashes(inputs, names):
    """`inputs` with `<name>_sha256` added for each named input file that is on disk, in the form `annotate
    apply` uses, so that a file made by this command can be found older than what it was made from
    (cartoagent.notebook.status.judgements_older). A file that is not on disk gets no hash."""
    out = dict(inputs)
    for name in names:
        sha = tools.sha256_file(inputs[name])
        if sha:
            out[f"{name}_sha256"] = sha
    return out


def run_build(args):
    from cartoagent.commands.roi import catalog_id
    from cartoagent.dataset import open_from_args
    sheet_cols = R.parse_sheet_cols(args.sheet_cols)
    R.sheet_columns(sheet_cols)           # refuse before the Dataset is opened
    colors = R.parse_colors(args.colors)
    ds = open_from_args(args)
    cat_id = args.catalog_id if args.catalog_id is not None else catalog_id(ds)
    if not cat_id:
        echo("warning: no catalogId for this Sample: CartoScope will refuse the upload; pass --catalog-id")
    zoom = roimod.roi_zoom(ds, args.zoom)
    if args.boundaries:
        cells = R.cells_from_boundaries(args.boundaries, args.id_col or "cell_id")
        source = {"boundaries": str(args.boundaries)}
    else:
        cells = R.cells_from_geojson(args.geojson, args.id_col)
        source = {"geojson": str(args.geojson)}
    sel = R.read_selection(args.select)
    out = Path(args.out)
    if tools.is_dry_run():
        echo(f"dry-run: would write {len(sel)} ROI(s) into {out}")
        return {"dry_run": True, "n_rois": len(sel), "out": str(out)}
    rois, sheet, outputs = R.build(cells, sel, out, catalog_id=cat_id, zoom=zoom, colors=colors,
                                   group=args.group, order=args.order, sheet_cols=sheet_cols,
                                   stage_js=args.stage_js)
    params = {"group": args.group, "order": args.order, "sheet_cols": sheet_cols, "colors": colors,
              "catalog_id": cat_id, "zoom": zoom, "stage_js": bool(args.stage_js), "id_col": args.id_col}
    prov = tools.write_provenance(out / "review", inputs=with_hashes({
        "dataset": ds.name, "dataset_id": ds.id, "sample": ds.sample, "select": str(args.select), **source},
        ("select", *source)), outputs=outputs, params=params, notes={"verdicts": list(R.VERDICTS)})
    for row, r in zip(sheet, rois):
        echo(f"{row['list_order']:>3}  {row['title']:<28} cell {row['cell']:<14} {r['color']}  {row['reason']}")
    echo(f"{len(rois)} ROI(s) for {ds.name}/{ds.sample} -> {out}/per_roi/ ({len(rois)} files for one upload), "
         f"rois_native.json, verification_sheet.tsv" + (", stage_rois.js" if args.stage_js else ""))
    echo("next: upload per_roi/ in CartoScope (cartoscope-roi-geojson skill), fill verdict and note in the sheet, "
         "then `cartoagent roi review merge`")
    return {"dataset": ds.name, "dataset_id": ds.id, "sample": ds.sample, "catalog_id": cat_id, "zoom": zoom,
            "n_rois": len(rois), "titles": [r["title"] for r in rois], "sheet_columns": R.sheet_columns(sheet_cols),
            "per_roi": [str(o) for o in outputs if Path(o).parent.name == "per_roi"],
            "sheet": str(out / "verification_sheet.tsv"), "outputs": [str(o) for o in outputs],
            "provenance": str(prov) if prov else None}


def run_merge(args):
    out = Path(args.out)
    if out.resolve() == Path(args.cells).resolve():
        raise UserFixableError("--out must differ from --cells (the analysis table is never overwritten)")
    if tools.is_dry_run():
        R.read_sheet(args.sheet)
        echo(f"dry-run: would write {out}")
        return {"dry_run": True, "out": str(out)}
    res = R.merge(args.sheet, args.cells, out, id_col=args.id_col)
    stem = out.with_suffix("") if out.suffix in (".tsv", ".txt") else out
    if stem.suffix == ".tsv":
        stem = stem.with_suffix("")
    prov = tools.write_provenance(stem, kind="verdicts",
                                  inputs=with_hashes({"sheet": str(args.sheet), "cells": str(args.cells)},
                                                     ("sheet", "cells")),
                                  outputs=[out], params={"id_col": args.id_col}, notes=res)
    counts = ", ".join(f"{k} {v}" for k, v in sorted(res["verdicts"].items())) or "none"
    echo(f"{res['n_merged']} of {res['n_rows']} rows got a sheet row ({counts}); "
         f"{res['n_unfilled']} sheet row(s) without a verdict -> {out}")
    if res["absent_from_table"]:
        echo(f"warning: {len(res['absent_from_table'])} sheet cell(s) not in the table: "
             + ", ".join(res["absent_from_table"][:10]))
    return dict(res, outputs=[str(out)], provenance=str(prov) if prov else None)
