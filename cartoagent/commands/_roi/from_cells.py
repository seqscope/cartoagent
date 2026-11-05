"""`cartoagent roi from-cells`: one CartoScope ROI per segmented cell (or square) of a Sample, inside a parent region,
optionally leaving out cells that already have an ROI.

Boundaries: pmpoint export-polygon of the Catalog's boundaries PMTiles (molecules.load_boundaries), or a table given
with --boundaries (an `extract --cells` <out>.boundaries.tsv, or a raw `pmpoint export-polygon --write-vertices`
TSV). Rings are closed, rings with fewer than 3 distinct vertices skipped, and the largest fragment kept per id
(cartoagent.roi_build).

Outputs: <out>.<prefix><cell_id>.geojson (one CartoScope ROI per cell), <out>.rois.geojson (all of them, properties
cell_id, K, label, area, centroid_x, centroid_y; an empty FeatureCollection when no cell is kept), <out>.cells.tsv
(cell_id roi K label x y area) and <out>.rois.provenance.json.
"""

import time

import pandas as pd

from cartoagent import molecules as M, params as parmod, roi as roimod, roi_build as RB, tools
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
                    "from the Catalog's boundaries PMTiles (pmpoint export-polygon), or from --boundaries. Outputs: "
                    "<out>.<prefix><cell_id>.geojson per cell, <out>.rois.geojson (all cells; an empty "
                    "FeatureCollection when none is kept), <out>.cells.tsv.")
    add_dataset_args(p, roi=True, positional=True)
    add_output_args(p)
    p.add_argument("--bbox", help="xmin,ymin,xmax,ymax in µm: the parent region as a box (instead of -r)")
    p.add_argument("--boundaries", metavar="TSV",
                   help="read cell boundaries from this table instead of the Catalog: an `extract --cells` "
                        "<out>.boundaries.tsv or a raw `pmpoint export-polygon --write-vertices` TSV. With -r or "
                        "--bbox the cells are still filtered by centroid")
    p.add_argument("--exclude", metavar="ROIS.geojson",
                   help="ROIs already drawn: cells whose centroid is closer than --exclude-distance µm to the "
                        "centroid of one of them are left out")
    p.add_argument("--exclude-distance", type=float, default=None, metavar="UM",
                   help="centroid distance in µm for --exclude (tuned on one dataset in carto-ops: 15 µm on a "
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
    if args.boundaries:
        cells, stats = RB.read_boundaries(args.boundaries)
        source = str(args.boundaries)
        cell_model = args.cell_model
        if cell_model is None:
            try:
                cell_model = ds.cell_entry(None)["id"]
            except Exception:   # noqa: BLE001 - several cell models: the table already fixes the cells
                cell_model = None
    else:
        bnd = M.load_boundaries(ds, rois=rois or None, cell_model=args.cell_model, bbox=bbox)
        if tools.is_dry_run():
            echo("dry-run: would export cell boundaries and write one ROI per cell")
            return {"dry_run": True, "commands": tools.commands_run()}
        cells, stats = RB.frame_cells(bnd, where=f"{bnd.attrs.get('cell_model', 'cells')} boundaries")
        source = bnd.attrs.get("source")
        cell_model = bnd.attrs.get("cell_model")
    n_read = len(cells)
    if parent is not None:
        cells = RB.filter_within(cells, parent)
    n_within = len(cells)
    if factors is not None:
        cells = cells[cells["K"].isin(factors)].reset_index(drop=True)
    n_factor = len(cells)
    n_excluded = 0
    if args.exclude:
        cells, n_excluded = RB.filter_exclude(cells, existing, distance)
    if len(cells) > args.max_rois:
        raise UserFixableError(f"{len(cells)} cells kept, more than --max-rois {args.max_rois} (one file each); "
                               "use a smaller region, --factors, or raise --max-rois")
    cat_id, zoom = RB.catalog_meta(ds, args.catalog_id)
    counts = {"boundary_rows": stats["rows"], "skipped_short": stats["skipped_short"],
              "duplicate_fragments": stats["duplicates"], "cells_read": n_read, "inside_parent": n_within,
              "after_factors": n_factor, "excluded": n_excluded, "kept": len(cells)}
    if tools.is_dry_run():
        echo(f"dry-run: would write {len(cells)} ROI file(s) at {out}.*")
        return {"dry_run": True, "counts": counts}
    rois_out = RB.cell_rois(cells, args.prefix, args.color)
    # Every geometry is made tool-safe (nudged once, not once per file) before any file is written, so a
    # refusal writes nothing.
    for r in rois_out:
        try:
            r.geom = roimod.tool_safe(r.geom, r.name)
        except UserFixableError as e:
            raise UserFixableError(f"{e} (cell {r.props['cell_id']}); nothing written") from e
    outputs = []
    for r in rois_out:
        keep = {k: r.props[k] for k in ("cell_id", "K", "label", "area", "centroid_x", "centroid_y")}
        outputs.append(roimod.write_roi(f"{out}.{M.safe_name(r.name)}.geojson", r.geom, r.name, args.color,
                                        cat_id, zoom, **keep))
    outputs.append(roimod.write_roi_collection(f"{out}.rois.geojson", rois_out))
    table = pd.DataFrame({"cell_id": cells["cell_id"], "roi": [r.name for r in rois_out], "K": cells["K"],
                          "label": cells["name"], "x": cells["x"], "y": cells["y"], "area": cells["area"]},
                         columns=["cell_id", "roi", "K", "label", "x", "y", "area"])
    outputs.append(write_tsv(table, f"{out}.cells.tsv"))
    outputs = [str(o) for o in outputs]
    gates = P.report()
    params = {"prefix": args.prefix, "color": args.color, "catalog_id": cat_id, "zoom": zoom, "factors": factors,
              "exclude_distance_um": distance, "max_rois": args.max_rois, "gates": gates,
              "centroid": "the table's X/Y (x/y) when it has them, else the polygon centroid; the "
                          "exclusion set uses each ROI's area centroid", "elapsed_s": round(time.time() - t0, 2)}
    inputs = {"dataset": ds.name, "dataset_id": ds.id, "sample": ds.sample, "cell_model": cell_model,
              "boundaries": source, "parent": [str(p) for p in args.roi] or None, "bbox": bbox,
              "exclude": str(args.exclude) if args.exclude else None}
    prov = tools.write_provenance(out, kind="rois", inputs=inputs, outputs=outputs, params=params, notes=counts)
    echo(f"{n_read} cells read ({stats['skipped_short']} short ring(s) skipped, {stats['duplicates']} duplicate "
         f"fragment(s) merged); {n_within} inside the parent"
         + (f", {n_factor} of clusters {','.join(map(str, factors))}" if factors is not None else "")
         + (f", {n_excluded} excluded near {len(existing)} existing ROI(s) (< {distance:g} µm)" if args.exclude
            else "") + f"; {len(cells)} ROI(s) written")
    echo(f"{out}.rois.geojson  {out}.cells.tsv  ({len(rois_out)} per-cell file(s) {out}.{args.prefix}*.geojson)")
    if prov:
        echo(str(prov))
    return {"dataset": ds.name, "sample": ds.sample, "cell_model": cell_model, "counts": counts, "gates": gates,
            "rois": table.to_dict("records"), "outputs": outputs, "rois_geojson": f"{out}.rois.geojson",
            "cells_tsv": f"{out}.cells.tsv", "provenance": str(prov) if prov else None}
