"""`cartoagent raster show|crop|register`: the raster PMTiles of a Sample (basemaps such as dapi, sge, hne; model
rasters).

    cartoagent raster show -d DATASET                       # every raster: kind, tile type, zooms, bounds, file
    cartoagent raster show -d DATASET --raster dapi         # one raster (comma list allowed)
    cartoagent raster crop -d DATASET --raster dapi -r roi.geojson -o out/glom
    cartoagent raster register DATASET --raster dapi -r roi.geojson -o out/glom     # is DAPI on the transcripts?

show, per raster: kind (continuous: lanczos in `cartoagent draw raster`; label: nearest), tile type, zoom range,
tile size in px, µm/px at each zoom (2*R/2^z/tile_px, µm = EPSG:3857 metres), bounds in µm (from the lon/lat
header bounds) and the file. Header via go-pmtiles `show` (raster.header: --header-json when the build has it, else
the plain text); tile size from one tile at min zoom.

crop: native-resolution PNG crops of the ROI (or --bbox) bounding box, plus --pad, at --zoom (default: max zoom),
row 0 = ymin like punkst draw-* images. Missing tiles are transparent (white for H&E, or --background). Remote
archives are never downloaded whole: go-pmtiles reads only the tiles it needs (public https). `extract --raster`
writes the same crops next to a molecule table.

register: transcript density (all molecules or in-cell; molecules.load_molecules) and the raster resampled onto one
--um-per-px grid (raster_resample, box), then raster.register_offsets per window: where the image sits relative
to the transcripts (image = transcripts + (dx, dy)) and dx, dy fitted as linear in (x, y). Outputs
<out>.register.tsv, <out>.register.json (fit, affine transcript µm -> image µm), <out>.register.<raster>.png (the
grid image), <out>.register.overlay.png (magenta transcripts, green raster) and the provenance. Ported from
carto-ops-custom roi_story.py `register`.
"""

import json
import logging
import math

import numpy as np

from cartoagent import molecules as M, raster as rastmod, tools
from cartoagent.summaries import add_source_arg, dataset_record
from cartoagent.cli import add_dataset_args, add_group, add_output_args, echo
from cartoagent.dataset import open_from_args
from cartoagent.errors import UserFixableError
from cartoagent.roi import parse_bbox

log = logging.getLogger("cartoagent")

MAX_CROP_PX = 250e6   # a crop larger than this (e.g. a whole Sample at max zoom) needs an explicit --zoom


def register(subparsers):
    sub = add_group(subparsers, "raster", help="raster PMTiles of a Sample: list them (zooms, µm/px, bounds), crop them",
                    description="Raster PMTiles of a Sample: basemaps (dapi, sge, hne, ...) and model pixel rasters "
                                "(one per factor model). Tiles are read with go-pmtiles.")
    p = sub.add_parser("show", help="list rasters with tile type, zoom range, µm/px per zoom, bounds (µm), file",
                       description="List the raster PMTiles of a Sample (its Catalog's basemaps and model rasters) with "
                                   "kind, tile type, zoom range, tile size, µm/px at each zoom, bounds in µm and file. "
                                   "`draw raster` reads label rasters (nearest) at max zoom and continuous ones at the "
                                   "coarsest zoom whose µm/px is <= --scale; `raster crop` and `extract --raster` use "
                                   "max zoom unless --zoom.")
    add_dataset_args(p, model=False, roi=False)
    p.add_argument("--raster", help="comma list of raster names (default: all; see `cartoagent info`)")
    p.set_defaults(func=run_show)

    c = sub.add_parser("crop", help="native-resolution PNG crops of raster PMTiles over ROI(s) or a bbox",
                       description="Crop raster PMTiles (dapi, hne, topact_1um, a model raster such as t12-f48 ...) over "
                                   "the bounding box of each ROI (or --bbox) at native resolution (--zoom: default max "
                                   "zoom). Output <out>.<raster>.png for one region, <out>.<roi>.<raster>.png for "
                                   "several; row 0 = ymin (like punkst draw-* images). Missing tiles stay transparent "
                                   "(white for H&E) unless --background.")
    add_dataset_args(c, model=False)
    add_output_args(c)
    add_crop_args(c, required=True)
    c.add_argument("--bbox", help="xmin,ymin,xmax,ymax in µm (clips the ROIs, or replaces them)")
    c.set_defaults(func=run_crop)

    r = sub.add_parser("register", help="check that a raster (DAPI, H&E) sits on the transcripts: per-window "
                                        "offsets and a linear fit",
                       description="Registration check of a raster basemap against the transcripts. The region "
                                   "(ROI bounding box, --bbox, else the whole Sample) is tiled with --window "
                                   "windows; in each, the transcript density (all molecules, or only those in "
                                   "cells) is cross-correlated with the raster (H&E inverted, so nuclei are "
                                   "bright) within +-SEARCH um. The offset at the correlation peak says where the "
                                   "image sits relative to the transcripts (image = transcripts + (dx, dy)); dx "
                                   "and dy are then fitted as linear in (x, y) over the windows whose peak "
                                   "correlation is >= --min-corr. Writes <out>.register.tsv (one row per "
                                   "window), <out>.register.json (fit and affine) and "
                                   "<out>.register.provenance.json. Warns when the median |offset| exceeds "
                                   f"{rastmod.REGISTER_WARN_UM:g} um. Image matching only, not a statistical test.")
    add_dataset_args(r, model=False, positional=True)
    add_output_args(r)
    r.add_argument("--raster", required=True, metavar="NAME",
                   help="raster to check: dapi, hne (inverted), or another basemap (see `cartoagent raster show`)")
    r.add_argument("--bbox", help="xmin,ymin,xmax,ymax in µm (default: the ROI bounding box, else the whole Sample)")
    r.add_argument("--window", type=float, default=300.0, metavar="UM",
                   help="window side in µm (default 300; smaller windows give more offsets but noisier peaks)")
    r.add_argument("--step", type=float, metavar="UM", help="distance between window corners (default: --window)")
    r.add_argument("--search", type=float, default=100.0, metavar="UM",
                   help="largest offset searched, in µm on each axis (default 100). A peak on the edge of this "
                        "range is not used: widen it when many windows report one")
    r.add_argument("--min-corr", type=float, default=0.2, metavar="R",
                   help="windows whose peak correlation (Pearson r) is below R are reported but not fitted "
                        "(default 0.2: a quality-control convention against spurious peaks in low-texture "
                        "regions, not a value tuned on a Dataset)")
    r.add_argument("--molecules", choices=("auto", "all", "in-cell"), default="auto",
                   help="transcripts whose density is matched: all, or only those assigned to a cell (sharper "
                        "against nuclei); auto = in-cell when the molecules carry cell ids, else all")
    r.add_argument("--um-per-px", type=float, default=1.0, metavar="UM",
                   help="grid pixel in µm for both images (default 1; coarser for whole Samples)")
    r.add_argument("--smooth", type=float, default=3.0, metavar="UM",
                   help="gaussian smoothing (sigma, µm) of both images before matching (default 3)")
    r.add_argument("--zoom", type=int, help="raster zoom to read (default: the coarsest zoom finer than "
                                            "--um-per-px)")
    r.add_argument("--refresh", action="store_true", help="re-extract the cached molecules")
    add_source_arg(r)
    r.set_defaults(func=run_register)


def add_crop_args(p, required=False):
    """--raster/--pad/--zoom/--background (shared with `extract`)."""
    p.add_argument("--raster", action="append", default=[], required=required, metavar="NAME",
                   help="raster to crop over each ROI's bounding box (dapi, hne, topact_1um, a model id such as "
                        "t12-f48 ...; see `cartoagent raster show`). Repeatable or a comma list")
    p.add_argument("--pad", type=float, default=0.0, help="padding in µm around each ROI's bounding box for the "
                                                          "raster crops (default 0)")
    p.add_argument("--zoom", type=int, help="raster zoom (default: max zoom = native resolution; see "
                                           "`cartoagent raster show`)")
    p.add_argument("--background", metavar="COLOR",
                   help="fill missing / transparent raster tiles with COLOR (name, #rrggbb or r,g,b; default white "
                        "for H&E, transparent otherwise)")
    return p


def raster_list(values):
    """--raster values (repeatable, comma lists) -> names in order, deduplicated."""
    return list(dict.fromkeys(n.strip() for v in values or [] for n in str(v).split(",") if n.strip()))


def raster_ref(ds, name):
    ref = ds.raster_pmtiles(name)
    if ref is None:
        raise UserFixableError(f"no raster '{name}' in {ds.name}/{ds.sample}; rasters: "
                               f"{', '.join(ds.raster_names()) or '(none)'}")
    return ref


def raster_rows(ds, names=None):
    """[{name, kind, file, tile_type, minzoom, maxzoom, tile_px, zooms, bounds_um, header_source}]."""
    rows = []
    for name in names or ds.raster_names():
        ref = raster_ref(ds, name)
        h = rastmod.describe(ref)
        rows.append({"name": name, "kind": rastmod.raster_kind(ds, name), "file": str(ref),
                     **{k: h.get(k) for k in ("tile_type", "minzoom", "maxzoom", "tile_px", "zooms",
                                              "bounds_um", "header_source")}})
    return rows


def _check_size(ref, bounds, zoom):
    """Refuse a crop above MAX_CROP_PX (a whole Sample at max zoom), naming a zoom that fits."""
    if tools.is_dry_run():
        return
    zooms = rastmod.describe(ref).get("zooms") or []
    by_z = {z["zoom"]: z["um_per_px"] for z in zooms}
    z = max(by_z) if zoom is None else int(zoom)
    if z not in by_z:
        return
    area = (bounds[2] - bounds[0]) * (bounds[3] - bounds[1])
    px = area / by_z[z] ** 2
    if px > MAX_CROP_PX:
        fit = [k for k in sorted(by_z, reverse=True) if area / by_z[k] ** 2 <= MAX_CROP_PX]
        raise UserFixableError(f"a crop of {bounds[2] - bounds[0]:.0f} x {bounds[3] - bounds[1]:.0f} µm at z{z} "
                               f"({by_z[z]:.3g} µm/px) would be {px / 1e6:.0f} Mpx; pass an ROI or --bbox, or "
                               + (f"--zoom {fit[0]} ({by_z[fit[0]]:.3g} µm/px)" if fit else "a coarser --zoom"))


def crop_regions(ds, names, regs, out, pad=0.0, zoom=None, background=None):
    """Crop each raster over each region's bounding box (+ pad; the whole Sample bbox for a whole-Sample region).
    Returns (crop infos [{path, zoom, um_per_px, size, bounds, ..., roi, raster}], output paths)."""
    crops, outputs = [], []
    for name in names:
        ref = raster_ref(ds, name)
        dflt = rastmod.default_background(name, rastmod.raster_kind(ds, name))   # keep transparency unless white
        bg = rastmod.parse_color(background) if background else (dflt if dflt != (0, 0, 0) else None)
        for reg in regs:
            b = reg.bounds(pad) if reg.roi is not None else tuple(ds.bbox())
            path = (f"{out}.{M.safe_name(name)}.png" if len(regs) == 1
                    else f"{out}.{M.safe_name(reg.name)}.{M.safe_name(name)}.png")
            _check_size(ref, b, zoom)
            info = rastmod.raster_crop(ref, b, path, zoom=zoom, background=bg)
            if info:
                crops.append(dict(info, roi=reg.name, raster=name))
                outputs.append(path)
    return crops, outputs


def _fmt(rows):
    out = []
    for r in rows:
        b = r["bounds_um"]
        bounds = f"x {b[0]:.1f}-{b[2]:.1f}  y {b[1]:.1f}-{b[3]:.1f} µm" if b else "-"
        out += [f"{r['name']}  ({r['kind']})",
                f"  file      {r['file']}",
                f"  tiles     {r['tile_type']}, {r['tile_px']} px, zoom {r['minzoom']}-{r['maxzoom']}",
                f"  bounds    {bounds}",
                "  µm/px     " + "  ".join(f"z{z['zoom']} {z['um_per_px']:.4g}" for z in r["zooms"] or [])]
    return "\n".join(out)


def run_show(args):
    ds = open_from_args(args)
    names = raster_list([args.raster]) if args.raster else None
    rows = raster_rows(ds, names)
    echo(f"dataset   {ds.name}   sample {ds.sample}   ({len(rows)} rasters)\n" + _fmt(rows))
    return {"dataset": ds.name, "sample": ds.sample, "rasters": rows}


def run_crop(args):
    ds = open_from_args(args)
    out = tools.ensure_parent(args.out)
    regs = M.regions(args.roi, parse_bbox(args.bbox))
    names = raster_list(args.raster)
    crops, outputs = crop_regions(ds, names, regs, out, pad=args.pad, zoom=args.zoom, background=args.background)
    if tools.is_dry_run():
        return {"dry_run": True, "commands": tools.commands_run()}
    for c in crops:
        echo(f"{c['roi']:<16} {c['raster']:<12} z{c['zoom']} {c['um_per_px']:.3g} µm/px  {c['size'][0]} x {c['size'][1]} px"
             + (f"  ({c['missing_tiles']}/{c['tiles']} tiles missing)" if c["missing_tiles"] else ""))
    inputs = {"dataset": ds.name, "dataset_id": ds.id, "sample": ds.sample,
              "rois": [{"name": r.name, "hash": r.key, "file": str(r.roi.source) if r.roi and r.roi.source else None}
                       for r in regs]}
    prov = tools.write_provenance(out, kind="raster", inputs=inputs, outputs=outputs,
                                  params={"rasters": names, "pad": args.pad, "zoom": args.zoom, "bbox": args.bbox,
                                          "background": args.background},
                                  notes={"rasters": crops})
    for o in outputs + ([str(prov)] if prov else []):
        echo(str(o))
    return {"dataset": ds.name, "sample": ds.sample, "crops": crops, "outputs": outputs,
            "provenance": str(prov) if prov else None}


# ---------------------------------------------------------------- register

MAX_REGISTER_PX = 50e6   # grid pixels (region + search margin) above which a coarser --um-per-px is asked for


def register_grid(region, search_um, um_per_px):
    """(origin (xmin, ymin), (H, W)) of the --um-per-px grid that covers `region` plus the search margin."""
    p = float(um_per_px)
    x0 = math.floor((region[0] - search_um) / p + 1e-9) * p
    y0 = math.floor((region[1] - search_um) / p + 1e-9) * p
    W = int(math.ceil((region[2] + search_um - x0) / p - 1e-9))
    H = int(math.ceil((region[3] + search_um - y0) / p - 1e-9))
    return (float(x0), float(y0)), (H, W)


def molecule_density(df, origin, shape, um_per_px, which="auto"):
    """(counts per grid pixel (H, W), molecules used: 'all' | 'in-cell'). auto: in-cell when the table carries
    cell ids (molecules.NO_CELL marks molecules outside cells), else all."""
    H, W = shape
    x, y = df["x"].to_numpy(float), df["y"].to_numpy(float)
    w = df["count"].to_numpy(float) if "count" in df.columns else np.ones(len(df))
    used = "all"
    if which != "all" and "cell_id" in df.columns:
        cid = df["cell_id"].astype(str)
        in_cell = (~cid.isin(M.NO_CELL) & df["cell_id"].notna()).to_numpy()
        if in_cell.any():
            x, y, w, used = x[in_cell], y[in_cell], w[in_cell], "in-cell"
    if which == "in-cell" and used != "in-cell":
        raise UserFixableError("--molecules in-cell: these molecules carry no cell ids; use --molecules all")
    c = np.floor((x - origin[0]) / um_per_px).astype(np.int64)
    r = np.floor((y - origin[1]) / um_per_px).astype(np.int64)
    ok = (c >= 0) & (c < W) & (r >= 0) & (r < H)
    return np.bincount(r[ok] * W + c[ok], weights=w[ok], minlength=H * W).reshape(H, W), used


def _overlay_png(dens, img, path):
    """Magenta = transcript density, green = raster (both scaled to their 99.5th percentile); row 0 = ymin."""
    from PIL import Image

    def norm(a):
        nz = a[a > 0]
        v = float(np.quantile(nz, 0.995)) if len(nz) else 1.0
        return np.clip(a / max(v, 1e-9), 0, 1)
    d, g = norm(dens), norm(img)
    rgb = np.stack([d, g, d], axis=-1)
    Image.fromarray(np.rint(rgb * 255).astype(np.uint8), "RGB").save(path, compress_level=rastmod.PNG_COMPRESS)
    return path


def run_register(args):
    from PIL import Image
    from cartoagent import orient as orientmod
    from cartoagent.tsv import write_tsv
    ds = open_from_args(args)
    out = tools.ensure_parent(args.out)
    name = args.raster.strip()
    ref = raster_ref(ds, name)
    bbox = parse_bbox(args.bbox)
    regs = M.regions(args.roi, bbox)
    whole = len(regs) == 1 and regs[0].roi is None
    if whole:
        region = tuple(ds.bbox())
    else:
        bs = [r.bounds(0.0) for r in regs]
        region = (min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs))
    p, S = float(args.um_per_px), float(args.search)
    if p <= 0 or S <= 0 or args.window <= 0:
        raise UserFixableError("--um-per-px, --search and --window must be > 0")
    origin, (H, W) = register_grid(region, S, p)
    if H * W > MAX_REGISTER_PX:
        fit = math.sqrt(H * W / MAX_REGISTER_PX) * p
        raise UserFixableError(f"the grid would be {W} x {H} px at {p:g} um/px; pass an ROI or --bbox, or "
                               f"--um-per-px {math.ceil(fit):g} or coarser")
    grid_bounds = (origin[0], origin[1], origin[0] + W * p, origin[1] + H * p)
    route = M.choose_source(ds, None, args.source)
    df = M.load_molecules(ds, bbox=None if whole else region, layers=[], refresh=args.refresh, source=route)
    img_png = f"{out}.register.{M.safe_name(name)}.png"
    kind = rastmod.raster_kind(ds, name)
    info = rastmod.raster_resample(ref, grid_bounds, (W, H), img_png, zoom=args.zoom, resample="box",
                                   background=rastmod.default_background(name, kind))
    if tools.is_dry_run():
        return {"dry_run": True, "commands": tools.commands_run()}
    dens, used = molecule_density(df, origin, (H, W), p, args.molecules)
    img = np.asarray(Image.open(img_png).convert("L"), dtype=float)
    invert = rastmod._key(name) in rastmod.BRIGHTFIELD
    rows, fit = rastmod.register_offsets(dens, img, origin, p, window_um=args.window, search_um=S,
                                         step_um=args.step, min_corr=args.min_corr, smooth_um=args.smooth,
                                         invert=invert, region=region)
    tsv = write_tsv(rows, f"{out}.register.tsv")
    overlay = _overlay_png(dens, 255.0 - img if invert else img, f"{out}.register.overlay.png")
    place = orientmod.Orient().place(origin[0], origin[1], p, W, H)
    sidecars = [orientmod.write_sidecar(png, place, {"kind": "register"}) for png in (img_png, overlay)]
    doc = {"dataset": ds.name, "sample": ds.sample, "raster": name, "raster_file": str(ref), "inverted": invert,
           "molecules": used, "n_molecules": float(dens.sum()), "region": [round(v, 3) for v in region],
           "grid": {"bounds": [round(v, 3) for v in grid_bounds], "um_per_px": p, "size": [W, H]},
           "window_um": args.window, "step_um": args.step or args.window, "search_um": S,
           "min_corr": args.min_corr, "smooth_um": args.smooth, "raster_zoom": info.get("zoom") if info else None,
           "offset_convention": "image = transcripts + (dx, dy), µm; dy > 0 = the image lies at larger y",
           "fit": fit}
    jpath = f"{out}.register.json"
    with open(jpath, "w") as fh:
        json.dump(doc, fh, indent=1)
        fh.write("\n")
    outputs = [str(tsv), jpath, img_png, overlay] + sidecars
    prov = tools.write_provenance(out, kind="register", inputs={
        "dataset": dataset_record(ds, route), "route": route, "sample": ds.sample, "raster": str(ref),
        "rois": [{"name": r.name, "hash": r.key, "file": str(r.roi.source) if r.roi and r.roi.source else None}
                 for r in regs if r.roi is not None]},
        outputs=outputs, params={k: v for k, v in vars(args).items() if k != "func" and not k.startswith("_")},
        notes={"fit": fit, "raster": info})
    if fit.get("warning"):
        log.warning("%s", fit["warning"])
    lines = [f"{name}: {fit['n_used']}/{fit['n_windows']} windows used ({used} molecules, window {args.window:g} um, "
             f"search +-{S:g} um, min corr {args.min_corr:g})"]
    if fit["model"] != "none":
        lines.append(f"  median offset dx {fit['median_dx_um']:+.2f} um, dy {fit['median_dy_um']:+.2f} um; "
                     f"median |offset| {fit['median_abs_offset_um']:.2f} um ({fit['model']} fit)")
    if fit.get("warning"):
        lines.append(f"  WARNING: {fit['warning']}")
    lines += [f"windows     {tsv}", f"fit         {jpath}", f"overlay     {overlay}"]
    if prov:
        lines.append(f"provenance  {prov}")
    echo("\n".join(lines))
    return {"dataset": ds.name, "sample": ds.sample, "raster": name, "molecules": used, "fit": fit,
            "warning": fit.get("warning"), "outputs": outputs, "provenance": str(prov) if prov else None}
