"""`cartoagent extract`: molecule table for ROI(s) and layers, plus optional hexagons, cells, raster crops.

On the pmtiles Route every table comes from the Catalog's PMTiles (cartoagent.molecules): the molecule table from
punkst export-pmtiles of genes_all (or the genes_bin<N> files for a few genes on the whole Sample), '-cell' layers
joined from the cells PMTiles, hexagons from the hexagon PMTiles (read in Python, one row per hexagon), cell
boundaries from the boundaries PMTiles (read in Python), rasters from go-pmtiles.
On the fic Route (a local Run directory, docs/adr/0010; --source auto picks it when the files are there) the
molecule table comes from its FICTURE2 output (punkst tile-op on <s>.tiled and the decode .bin files; raw
coordinates, coord_mode 'raw'), hexagons from <s>.<model>.results.tsv.gz, cell centroids from the leiden.xy table;
cell boundaries and rasters stay on the Catalog. --source pmtiles reproduces the public tables. The Route of each
table is in the provenance (params.routes) and the result.
Extracts are cached per Sample and ROI (molecules.cache_root()); --refresh re-runs the tools.

Outputs (next to --out):
  <out>.molecules.tsv[.gz]   x y gene count cell_id roi <layer>_K1 <layer>_P1 ..  (K -1 / P 0 = missing)
                             [+ the --extra-columns, as read from the platform's molecule table]
  <out>.coverage.tsv         roi layer n_molecules count labeled_count labeled_mass coverage
  <out>.hex.tsv              --hex: roi x y topK topP 0..K-1 (hexagon centre inside the ROI)
  <out>.cells.tsv            --cells: roi cell_id x y K name (centroid inside the ROI)
  <out>.boundaries.tsv       --cells: roi cell_id K name x y area vertices (cells intersecting the ROI)
  <out>[.<roi>].<raster>.png --raster NAME: crop of the ROI bbox at --zoom (default max zoom), row 0 = ymin;
                             missing tiles transparent (white for H&E, or --background)
  <out>.extract.provenance.json
"""

import logging
import time

import numpy as np

from cartoagent import molecules as M, summaries as S, tools
from cartoagent.cli import add_dataset_args, add_output_args, echo
from cartoagent.commands.raster import add_crop_args, crop_regions, raster_list
from cartoagent.dataset import open_from_args
from cartoagent.roi import parse_bbox
from cartoagent.tsv import write_tsv

log = logging.getLogger("cartoagent")


def register(subparsers):
    p = subparsers.add_parser(
        "extract", help="molecule table (+ hexagons, cells, raster crops) for ROI(s) and layers",
        description="Extract the per-molecule table of a Sample for ROI(s) (or a --bbox, or the whole Sample) with "
                    "the requested annotation layers (one row per molecule and ROI; a missing label is K -1, P 0) "
                    "and its label coverage per layer; optionally also hexagon results, cell centroids and "
                    "boundaries, and raster crops of the same ROIs. Reads the Catalog's PMTiles (anonymous, only the "
                    "tiles needed), or on a local Run directory its FICTURE2 output (--source); extracts are "
                    "cached, so later commands on the same ROI are fast.")
    add_dataset_args(p)
    add_output_args(p)
    p.add_argument("--layers", "-l", help="comma list of layers (default: the model), e.g. "
                                          "t12-f48,xeniumranger,xeniumranger-cell; see `cartoagent info`")
    p.add_argument("--genes", "-g", help="comma list of genes to keep")
    p.add_argument("--extra-columns", metavar="A,B",
                   help="comma list of further columns of the platform's molecule table to keep, written after the "
                        "layer columns, e.g. overlaps_nucleus,nucleus_distance of a Xenium Run directory's "
                        "<sample>.tiled.tsv; a column the table lacks exits 4 naming the ones it has (the Catalog's "
                        "genes PMTiles, read on the pmtiles route, carry fewer columns than a Run directory)")
    p.add_argument("--bbox", help="xmin,ymin,xmax,ymax in µm (clips the ROIs, or replaces them)")
    p.add_argument("--gz", action="store_true", help="gzip the molecule table")
    p.add_argument("--no-molecules", action="store_true", help="skip the molecule table (e.g. only --cells or --raster)")
    p.add_argument("--hex", nargs="?", const="", default=None, metavar="MODEL",
                   help="also write hexagon results with centre inside the ROI (default model: --model)")
    p.add_argument("--cells", nargs="?", const="", default=None, metavar="CELL_MODEL",
                   help="also write cell centroids (inside the ROI) and boundaries (intersecting it) "
                        "(default: --cell-model, or the Sample's only cell model)")
    add_crop_args(p)
    p.add_argument("--refresh", action="store_true", help="re-extract even when cached")
    S.add_source_arg(p, "Route of the molecule table, hexagons and cell centroids: auto (a Run directory's "
                        "FICTURE2 output when it has the files, else the Catalog's PMTiles), pmtiles (the Catalog "
                        "route; reproduces the public tables) or fic (exit 4 when unavailable) [auto]")
    p.set_defaults(func=run)


def write_molecules(df, path, extra=()):
    """Plain-header TSV; x/y with 2 decimals, P with 4 significant digits; float `extra` columns (the platform's
    own, e.g. nucleus_distance) with 6 significant digits."""
    out = df.copy()
    for c in ("x", "y"):
        out[c] = np.char.mod("%.2f", out[c].to_numpy(dtype=float))
    for c in extra:
        if c in out.columns and out[c].dtype.kind == "f":
            v = out[c].to_numpy(dtype=float)
            out[c] = np.where(np.isnan(v), "", np.char.mod("%.6g", v))
    return write_tsv(out, path, float_format="%.4g")


def _counts(df):
    return {str(k): int(v) for k, v in df.groupby("roi", observed=True).size().items()} if len(df) else {}


def run(args):
    t0 = time.time()
    ds = open_from_args(args)
    out = tools.ensure_parent(args.out)
    bbox = parse_bbox(args.bbox)
    genes = [g.strip() for g in args.genes.split(",") if g.strip()] if args.genes else None
    regs = M.regions(args.roi, bbox)
    roi_args = [r.roi for r in regs if r.roi is not None] or None
    outputs, params, notes, result, routes = [], {}, {}, {}, {}

    if not args.no_molecules:
        extra = M.parse_extra_columns(getattr(args, "extra_columns", None))
        df = M.load_molecules(ds, rois=roi_args, layers=args.layers, genes=genes, refresh=args.refresh,
                              source=args.source, extra_columns=extra)
        routes["molecules"] = df.attrs.get("route")
        if not tools.is_dry_run():
            path = f"{out}.molecules.tsv" + (".gz" if args.gz else "")
            write_molecules(df, path, extra or ())
            cov = M.coverage(df, df.attrs["layers"])
            write_tsv(cov, f"{out}.coverage.tsv")
            outputs += [path, f"{out}.coverage.tsv"]
            params.update(layers=df.attrs["layers"], source=df.attrs["source"], coord_mode=df.attrs["coord_mode"])
            if extra:   # recorded only when given: Records of runs without it stay as they were
                params["extra_columns"] = extra
                result["extra_columns"] = extra
            notes["joins"] = df.attrs["joins"]
            result.update(layers=df.attrs["layers"], n_molecules=int(len(df)), molecules=_counts(df),
                          coverage=cov.to_dict("records"))
            for r in cov.itertuples(index=False):
                echo(f"{r.roi:<16} {r.layer:<20} {r.n_molecules:>9,} molecules  coverage {r.coverage:.3f}")

    if args.hex is not None:
        hx = M.load_hexes(ds, rois=roi_args, model=args.hex or None, refresh=args.refresh, source=args.source)
        routes["hexagons"] = hx.attrs.get("route")
        if not tools.is_dry_run():
            write_tsv(hx, f"{out}.hex.tsv")
            outputs.append(f"{out}.hex.tsv")
            params["hex_model"] = hx.attrs.get("model")
            result["hexagons"] = _counts(hx)
            echo(f"hexagons ({hx.attrs.get('model')}, centre in ROI): {result['hexagons']}")

    if args.cells is not None:
        cm = args.cells or None
        cells = M.load_cells(ds, rois=roi_args, cell_model=cm, refresh=args.refresh, source=args.source)
        bnd = M.load_boundaries(ds, rois=roi_args, cell_model=cm, refresh=args.refresh)
        routes.update(cells=cells.attrs.get("route"), boundaries="pmtiles")
        if not tools.is_dry_run():
            write_tsv(cells, f"{out}.cells.tsv")
            write_tsv(bnd, f"{out}.boundaries.tsv")
            outputs += [f"{out}.cells.tsv", f"{out}.boundaries.tsv"]
            params["cell_model"] = cells.attrs.get("cell_model")
            result.update(cells=_counts(cells), boundaries=_counts(bnd), cell_model=cells.attrs.get("cell_model"))
            echo(f"cells ({params['cell_model']}; centroid in ROI): {result['cells']}; boundaries (intersecting): "
                 f"{result['boundaries']}")

    names = raster_list(args.raster)
    if names:
        crops, paths = crop_regions(ds, names, regs, out, pad=args.pad, zoom=args.zoom, background=args.background)
        outputs += paths
        if crops:
            notes["rasters"] = crops
            result["rasters"] = crops

    if tools.is_dry_run():
        return {"dry_run": True, "commands": tools.commands_run()}
    route = next((r for r in routes.values() if r in M.ROUTES), None)   # the molecules', else the first table's
    inputs = S.dataset_inputs(ds, route, regs)
    params.update(genes=genes, bbox=bbox, rasters=names, source=args.source, routes=routes,
                  elapsed_s=round(time.time() - t0, 2))
    prov = tools.write_provenance(out, kind="extract", inputs=inputs, outputs=outputs, params=params, notes=notes)
    for o in outputs + ([str(prov)] if prov else []):
        echo(str(o))
    return dict(result, dataset=ds.name, sample=ds.sample, regions=[r.name for r in regs], routes=routes,
                outputs=outputs, provenance=str(prov) if prov else None)
