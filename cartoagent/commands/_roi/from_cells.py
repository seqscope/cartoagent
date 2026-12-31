"""`cartoagent roi from-cells`: one CartoScope ROI per segmented cell (or square) of a Sample, inside a parent region,
optionally leaving out cells that already have an ROI.

Boundaries: the Catalog's boundaries PMTiles read in Python (molecules.load_boundaries), or a table given
with --boundaries (an `extract --cells` <out>.boundaries.tsv, or a raw `pmpoint export-polygon --write-vertices`
TSV). Rings are closed, rings with fewer than 3 distinct vertices skipped, and the largest fragment kept per id
(cartoagent.roi_build).

--boundaries also reads the platform's own outline file, a table with one row per corner (Xenium nucleus_boundaries or
cell_boundaries, .parquet / .csv / .csv.gz; cartoagent.outlines). Such a table names cells and not clusters: the
clusters (K, label) come from the Dataset's cells of --cell-model, joined on the cell id. A cell with two nuclei gives
two outlines, `<cell_id>` and `<cell_id>_2`; `cell_id` in the properties is the platform's id, `label_id` the outline's.

--margin keeps the outlines that touch the region, whole, also those whose centroid lies just outside (for distances:
the nearest one may lie there); --one-file writes them into <out>.rois.geojson alone, with their corners unchanged.

Outputs: <out>.<prefix><cell_id>.geojson (one CartoScope ROI per cell), <out>.rois.geojson (all of them, properties
cell_id, K, label, area, centroid_x, centroid_y; an empty FeatureCollection when no cell is kept), <out>.cells.tsv
(cell_id roi K label x y area[ label_id]) and <out>.rois.provenance.json.
"""

import time

import pandas as pd

from cartoagent import molecules as M, outlines as OL, params as parmod, roi as roimod, roi_build as RB, tools
from cartoagent.cli import add_dataset_args, add_output_args, echo
from cartoagent.dataset import open_from_args
from cartoagent.errors import UserFixableError
from cartoagent.tsv import write_tsv

MAX_ROIS = 500   # CONVENTION: one file per cell; above this a run is almost always a region mistake


def register(sub):
    p = sub.add_parser(
        "from-cells", help="one CartoScope ROI per segmented cell inside a parent region",
        description="Write one CartoScope ROI per cell (or square) of a cell model whose centroid lies inside a "
                    "parent region (-r, holes excluded) or a --bbox, optionally leaving out cells within "
                    "--exclude-distance µm of the centroid of an ROI already drawn (--exclude). Boundaries come "
                    "from the Catalog's boundaries PMTiles (read in Python), or from --boundaries. Outputs: "
                    "<out>.<prefix><cell_id>.geojson per cell, <out>.rois.geojson (all cells; an empty "
                    "FeatureCollection when none is kept), <out>.cells.tsv.")
    add_dataset_args(p, roi=True, positional=True)
    add_output_args(p)
    p.add_argument("--bbox", help="xmin,ymin,xmax,ymax in µm: the parent region as a box (instead of -r)")
    p.add_argument("--boundaries", metavar="TSV",
                   help="read cell boundaries from this table instead of the Catalog: an `extract --cells` "
                        "<out>.boundaries.tsv or a raw `pmpoint export-polygon --write-vertices` TSV, or the platform's "
                        "own outline file (Xenium nucleus_boundaries or cell_boundaries, .parquet or .csv.gz; name "
                        "--cell-model to give each outline the cluster of its cell). With -r or --bbox the cells are "
                        "still filtered by centroid (or by --margin)")
    p.add_argument("--margin", type=float, default=None, metavar="UM",
                   help="keep every outline that touches the region grown by UM µm (0: the region itself), and not only "
                        "those whose centroid lies inside. Use it for outlines that distances are measured to (`profile "
                        "edge --structure-file`): the nearest one may lie just outside")
    p.add_argument("--one-file", action="store_true",
                   help="write only <out>.rois.geojson and <out>.cells.tsv, not one file per outline, with the corners "
                        "as they are; --max-rois then does not apply. This file is for `profile edge "
                        "--structure-file` and `plot panel --overlay`, not for punkst or pmpoint")
    p.add_argument("--exclude", metavar="ROIS.geojson",
                   help="ROIs already drawn: cells whose centroid is closer than --exclude-distance µm to the "
                        "centroid of one of them are left out")
    p.add_argument("--exclude-distance", type=float, default=None, metavar="UM",
                   help="centroid distance in µm for --exclude (tuned on one dataset in the earlier analysis: 15 µm on a "
                        "Xenium P1 mouse pup, where 92.9%% of the cells matched 817 hand-drawn ROIs; no default; or "
                        "xr_boundaries.exclude_distance in --params)")
    parmod.add_params_arg(p)
    p.add_argument("--factors", "-k", help="keep only cells of these clusters (comma list of K)")
    p.add_argument("--prefix", default="XR_", help="ROI title prefix: <prefix><cell_id> (default %(default)s)")
    p.add_argument("--color", default="#BBBBBB", help="ROI outline colour (default %(default)s)")
    p.add_argument("--catalog-id", default=None,
                   help="CartoScope catalogId written into the files (default: the Catalog id)")
    p.add_argument("--max-rois", type=int, default=MAX_ROIS,
                   help="refuse to write more ROI files than this (default %(default)s; one file per cell)")
    p.set_defaults(func=run)


def _parent(rois, bbox):
    """The parent region as one Roi (union of the -r ROIs, holes kept), the --bbox box, or None."""
    if rois and bbox is not None:
        raise UserFixableError("give the parent region as -r ROI or as --bbox, not both")
    if rois:
        return rois[0] if len(rois) == 1 else roimod.union(rois, name="parent")
    if bbox is not None:
        return roimod.Roi("bbox", roimod.rect(*bbox))
    return None


def run(args):
    t0 = time.time()
    ds = open_from_args(args)
    out = tools.ensure_parent(args.out)
    P = parmod.from_args(args)
    distance = None
    if args.exclude:   # read the gate before any extraction: a missing value exits 4 now, not after the export
        distance = float(P.get("xr_boundaries", "exclude_distance", flag="--exclude-distance"))
        existing = roimod.load_rois(args.exclude)
    elif args.exclude_distance is not None:
        raise UserFixableError("--exclude-distance needs --exclude ROIS.geojson")
    factors = RB.parse_ks(args.factors)
    bbox = roimod.parse_bbox(args.bbox)
    rois = [r for p in args.roi for r in roimod.load_rois(p)]
    parent = _parent(rois, bbox)
    if parent is None and not args.boundaries:
        raise UserFixableError("give the parent region (-r ROI.geojson or --bbox) or a --boundaries table")
    margin = args.margin
    if margin is not None and (parent is None or margin < 0):
        raise UserFixableError("--margin needs the region (-r ROI.geojson or --bbox) and a distance of 0 µm or more")
    corners = bool(args.boundaries) and OL.is_vertex_table(args.boundaries)
    n_missing = None
    if corners:
        if factors is not None and not args.cell_model:
            raise UserFixableError("--factors needs the clusters of the cells: name the cell model with --cell-model")
        cells, stats = OL.read_vertex_table(args.boundaries, None if parent is None else
                                            roimod.bounds(parent, margin or 0.0))
        source = str(args.boundaries)
        cell_model = ds.cell_entry(args.cell_model)["id"] if args.cell_model else None
    elif args.boundaries:
        cells, stats = RB.read_boundaries(args.boundaries)
        source = str(args.boundaries)
        cell_model = args.cell_model
        if cell_model is None:
            try:
                cell_model = ds.cell_entry(None)["id"]
            except Exception:   # noqa: BLE001 - several cell models: the table already fixes the cells
                cell_model = None
    else:
        if margin:          # the outlines around the region too
            around = [roimod.Roi(parent.name, roimod.exterior_only(roimod.buffer(parent, margin).geom))]
            bnd = M.load_boundaries(ds, rois=around, cell_model=args.cell_model)
        else:
            bnd = M.load_boundaries(ds, rois=rois or None, cell_model=args.cell_model, bbox=bbox)
        if tools.is_dry_run():
            echo("dry-run: would export cell boundaries and write one ROI per cell")
            return {"dry_run": True, "commands": tools.commands_run()}
        cells, stats = RB.frame_cells(bnd, where=f"{bnd.attrs.get('cell_model', 'cells')} boundaries")
        source = bnd.attrs.get("source")
        cell_model = bnd.attrs.get("cell_model")
    n_read = len(cells)
    if margin is not None:
        cells = OL.touching(cells, parent, margin)
    elif parent is not None:
        cells = RB.filter_within(cells, parent)
    n_within = len(cells)
    planned = corners and cell_model is not None and tools.is_dry_run()     # the clusters are not read in a dry run
    if corners and cell_model is not None and not planned:
        cells, n_missing = OL.clusters_of(ds, cells, cell_model)
    if factors is not None and not planned:
        cells = cells[cells["K"].isin(factors)].reset_index(drop=True)
    n_factor = len(cells)
    n_excluded = 0
    if args.exclude:
        cells, n_excluded = RB.filter_exclude(cells, existing, distance)
    if len(cells) > args.max_rois and not args.one_file:
        raise UserFixableError(f"{len(cells)} cells kept, more than --max-rois {args.max_rois} (one file each); "
                               "use a smaller region, --factors, or raise --max-rois, or write them into one file "
                               "(--one-file)")
    cat_id, zoom = RB.catalog_meta(ds, args.catalog_id)
    counts = {"boundary_rows": stats["rows"], "skipped_short": stats["skipped_short"],
              "duplicate_fragments": stats["duplicates"], "cells_read": n_read, "inside_parent": n_within,
              "after_factors": n_factor, "excluded": n_excluded, "kept": len(cells)}
    if corners:
        counts.update(file_outlines=stats["file_outlines"], no_cell=n_missing)
    if tools.is_dry_run():
        echo(f"dry-run: would write {len(cells)} ROI(s) into {out}.rois.geojson" if args.one_file else
             f"dry-run: would write {len(cells)} ROI file(s) at {out}.*")
        return {"dry_run": True, "counts": counts}
    rois_out = RB.cell_rois(cells, args.prefix, args.color)
    if corners:                        # the name is unique; the properties say which cell and which outline of it
        for r, c, lid in zip(rois_out, cells["cell"], cells["label_id"]):
            r.props.update(cell_id=c, label_id=lid)
    # Every geometry is made tool-safe (nudged once, not once per file) before any file is written, so a
    # refusal writes nothing.
    for r in rois_out if not args.one_file else ():
        try:
            r.geom = roimod.tool_safe(r.geom, r.name)
        except UserFixableError as e:
            raise UserFixableError(f"{e} (cell {r.props['cell_id']}); nothing written") from e
    outputs = []
    own = ("cell_id", "K", "label", "area", "centroid_x", "centroid_y") + (("label_id",) if corners else ())
    for r in rois_out if not args.one_file else ():
        keep = {k: r.props[k] for k in own}
        outputs.append(roimod.write_roi(f"{out}.{M.safe_name(r.name)}.geojson", r.geom, r.name, args.color,
                                        cat_id, zoom, **keep))
    outputs.append(OL.write_outlines(f"{out}.rois.geojson", rois_out) if args.one_file else
                   roimod.write_roi_collection(f"{out}.rois.geojson", rois_out))
    table = pd.DataFrame({"cell_id": cells["cell"] if corners else cells["cell_id"],
                          "roi": [r.name for r in rois_out], "K": cells["K"],
                          "label": cells["name"], "x": cells["x"], "y": cells["y"], "area": cells["area"],
                          **({"label_id": cells["label_id"]} if corners else {})},
                         columns=["cell_id", "roi", "K", "label", "x", "y", "area"] + (["label_id"] if corners else []))
    outputs.append(write_tsv(table, f"{out}.cells.tsv"))
    outputs = [str(o) for o in outputs]
    gates = P.report()
    params = {"prefix": args.prefix, "color": args.color, "catalog_id": cat_id, "zoom": zoom, "factors": factors,
              "exclude_distance_um": distance, "max_rois": args.max_rois, "gates": gates,
              "centroid": "the table's X/Y (x/y) when it has them, else the polygon centroid; the "
                          "exclusion set uses each ROI's area centroid", "elapsed_s": round(time.time() - t0, 2)}
    params.update({k: v for k, v in (("margin_um", margin), ("one_file", args.one_file or None),
                                     ("outline_file", "one row per corner; one outline per cell_id and label_id"
                                      if corners else None)) if v is not None})       # only when used
    inputs = {"dataset": ds.name, "dataset_id": ds.id, "sample": ds.sample, "cell_model": cell_model,
              "boundaries": source, "parent": [str(p) for p in args.roi] or None, "bbox": bbox,
              "exclude": str(args.exclude) if args.exclude else None}
    prov = tools.write_provenance(out, kind="rois", inputs=inputs, outputs=outputs, params=params, notes=counts)
    echo(f"{n_read} cells read ({stats['skipped_short']} short ring(s) skipped, {stats['duplicates']} duplicate "
         f"fragment(s) merged); {n_within} "
         + ("inside the parent" if margin is None else f"touch the region grown by {margin:g} µm")
         + (f"; {n_missing} without a cell of {cell_model}" if n_missing else "")
         + (f", {n_factor} of clusters {','.join(map(str, factors))}" if factors is not None else "")
         + (f", {n_excluded} excluded near {len(existing)} existing ROI(s) (< {distance:g} µm)" if args.exclude
            else "") + f"; {len(cells)} ROI(s) written")
    echo(f"{out}.rois.geojson  {out}.cells.tsv" + ("" if args.one_file else
                                                   f"  ({len(rois_out)} per-cell file(s) {out}.{args.prefix}*.geojson)"))
    if prov:
        echo(str(prov))
    return {"dataset": ds.name, "sample": ds.sample, "cell_model": cell_model, "counts": counts, "gates": gates,
            "rois": table.to_dict("records"), "outputs": outputs, "rois_geojson": f"{out}.rois.geojson",
            "cells_tsv": f"{out}.cells.tsv", "provenance": str(prov) if prov else None}
