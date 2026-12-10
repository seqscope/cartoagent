"""`cartoagent draw overlay`: several layers of a Dataset stacked in one picture of an ROI or a box.

The drawing is cartoagent-lite's (`cartoagent_lite.overlay`, through `cartoagent/overlay.py`), so the same Dataset,
box, scale and layers give the same picture as `lite/cartoagent_lite/overlay.py`. This command adds what cartoagent
has: the Dataset may be an Alias, an id or an address (-d, -s), punkst is found by cartoagent's rule and never
downloaded, the molecules are kept in the extract cache, errors carry cartoagent's exit codes, and a Record
(`<out>.overlay.provenance.json`) names the layers and every value that was chosen.

--from draws the view of a Bookmark file or a Bookmark settings file, as lite's `--from` does: its Dataset (unless
-d is given, which must then be the same Dataset), its layers, colours, ROIs and view, y up. The ROI files of a
settings file are read relative to the settings file, as `cartoagent bookmark write` reads them. The Record names
the file and its sha256.
"""
import logging
import time
from pathlib import Path

from cartoagent import dataset as D, figure_commands as FC, overlay as OV, roi as roimod, tools
from cartoagent.cli import add_dataset_args, add_output_args, echo
from cartoagent.commands.draw import _bbox_arg, _jsonable
from cartoagent.dataset import open_from_args
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

LAYER_HELP = ("one layer, bottom first; give --layer once per layer. A layer is a word, then settings after commas "
              "(no spaces; quote a layer that holds # or &): an image name of the Catalog (dapi, hne, another "
              "stain; settings opacity=, brightness=, contrast=, hue=), factors:MODEL (only=K+K: these keep their "
              "colours and all others get one muted colour; colors=, mute=, opacity=, pixel=UM, source=ready for "
              "the Catalog's ready-made factor picture), genes:GENE1+GENE2 (any number; colors=, size=UM, "
              "opacity=), hexagons:MODEL (each hexagon in the colour of its top factor; only=, colors=, mute=, opacity=, "
              "hide=K+K, edge=on), cells or cells:ENTRY (cell boundaries; color=, width=PX, opacity=; fill=cluster "
              "fills each cell with the colour of its cluster: only=, colors=, mute=, outline=on), roi or "
              "roi:FILE.geojson (ROI outlines; color=, width=, opacity=). A stain such as DAPI is see-through and "
              "may sit anywhere; H&E is solid and only first. Colours are names or hex codes joined by +")


def register(sub):
    q = sub.add_parser(
        "overlay", **FC.help_example("draw overlay"),
        help="several layers in one picture: images (DAPI, H&E), factors, hexagons, genes, cells, ROI outline, "
             "or the view of a Bookmark",
        description="Stack layers of one Sample on one pixel grid, bottom to top as given: images in the colours "
                    "of their tiles, factors and genes drawn by punkst (a pixel with molecules of two factors shows "
                    "a mix of their colours), cell boundaries and ROI outlines. Auto mode (the default) chooses "
                    "what was not set: opacity, line and dot styles, the brightness of a dim stain, gene colours, "
                    "and another colour for a factor too close to a stain (never the stain's). Everything named is "
                    "drawn, however crowded; the caption file says what could mislead. Writes "
                    "<out>[.<roi>].overlay.png (the stack, no marks) with its <png>.json, "
                    "<out>[.<roi>].overlay.figure.png (the picture, its legend and a scale bar; no caption text), "
                    "<out>[.<roi>].overlay.legend.tsv, <out>[.<roi>].overlay.caption.md and the Record "
                    "<out>.overlay.provenance.json. Factor names are the Catalog's. --from draws the view of a "
                    "Bookmark, y up as CartoScope shows it.")
    add_dataset_args(q, model=False, names=False, required=False)
    add_output_args(q)
    q.add_argument("--layer", action="append", default=[], metavar="LAYER", help=LAYER_HELP)
    q.add_argument("--from", dest="bookmark", metavar="BOOKMARK",
                   help="draw the view of a Bookmark: a Bookmark file (JSON, downloaded from CartoScope or written by "
                        "`cartoagent bookmark write`) or a Bookmark settings file (YAML). Its Dataset (without -d), "
                        "layers, colours, ROIs and view are drawn, y up as in CartoScope; --layer adds layers on top "
                        "and --bbox gives another area")
    q.add_argument("--width", type=int, metavar="PX", default=None,
                   help="with --from: the width of the CartoScope window in screen pixels (default 1600; a Bookmark "
                        "does not hold the window size). With the zoom, width and height give the area")
    q.add_argument("--height", type=int, metavar="PX", default=None,
                   help="with --from: the height of the CartoScope window in screen pixels (default 1000)")
    q.add_argument("--auto", choices=("on", "off"), default="on",
                   help="on (default): opacity, line and dot styles, brightness and clashing colours are chosen; "
                        "off: fixed values, the colours are yours and a clash is only written in the caption file. "
                        "A setting given in a layer always wins")
    q.add_argument("--bbox", nargs="+", metavar="V",
                   help="XMIN YMIN XMAX YMAX in µm (or 'xmin,ymin,xmax,ymax'), the Catalog's coordinates: one "
                        "picture; any -r is only outlined. Without --bbox, one picture per ROI of -r")
    q.add_argument("--pad", type=float, default=None, metavar="UM",
                   help="µm added around each ROI or the box (default 40 for -r, 0 for --bbox)")
    q.add_argument("--scale", type=float, default=None, metavar="UM_PER_PX",
                   help="µm per pixel of the stack (default: the finest of 0.25, 0.5, 1, 2 ... that keeps the longer "
                        "side at most 1600 pixels; factors alone no finer than the Sample's own scale)")
    q.add_argument("--scalebar", "--scale-bar", dest="scalebar", type=float, default=None, metavar="UM",
                   help="length of the scale bar on the figure in µm (default: a round length of about a quarter of "
                        "the width). The stack itself carries no marks")
    q.add_argument("--no-scalebar", action="store_true", help="leave the scale bar off the figure")
    q.set_defaults(func=run)


def _bookmark_dataset(args):
    """The Dataset of --from: the one the file names, or -d (which must be the same Dataset)."""
    named = OV.bookmark_dataset(args.bookmark)
    near = args.out or args.bookmark
    if not args.dataset:
        if not named:
            raise UserFixableError(f"The Bookmark {args.bookmark} names no Dataset; give it with -d.")
        return D.open_dataset(named, sample=args.sample, runbook=args.runbook, out=near)
    ds = open_from_args(args)
    if named:
        theirs = D.open_dataset(named, sample=args.sample, runbook=args.runbook, out=near)
        if D.to_s3(theirs.sample_catalog_url()) != D.to_s3(ds.sample_catalog_url()):
            raise UserFixableError(f"The Bookmark is of the Dataset {named}, not of {args.dataset}; leave out -d or "
                                   "give the Dataset of the Bookmark.")
    return ds


def run(args):
    t0 = time.time()
    if not args.layer and not args.bookmark:
        raise UserFixableError("give at least one --layer: an image name, factors:MODEL, genes:A+B, cells or roi")
    if (args.width is not None or args.height is not None) and not args.bookmark:
        raise UserFixableError("--width and --height go with --from")
    if args.scale is not None and args.scale <= 0:
        raise UserFixableError("--scale must be > 0")
    if args.scalebar is not None and args.scalebar <= 0:
        raise UserFixableError("--scalebar must be > 0 (or give --no-scalebar)")
    specs = [OV.parse_layer(t) for t in args.layer]
    bbox = _bbox_arg(args.bbox)
    rois = [r for f in args.roi or [] for r in roimod.load_rois(f)]
    regions = OV.regions_of(rois)
    box = tuple(bbox) if bbox is not None else None
    view = None
    if args.bookmark:
        window = OV.window_of(args.width, args.height)
        ds = _bookmark_dataset(args)
        src = OV.source(ds)
        _, view = OV.read_bookmark(args.bookmark, window=window, catalog=src.catalog)
        specs, regions, box = OV.apply_view(view, specs, regions, box)
    else:
        if bbox is None and not rois:
            raise UserFixableError("give the region to draw: -r ROI.geojson or --bbox XMIN YMIN XMAX YMAX (µm)")
        if not args.dataset:
            raise UserFixableError("give the Dataset with -d, or a Bookmark with --from")
        if regions and not any(s["kind"] == "roi" for s in specs):
            specs.append(OV.parse_layer("roi"))          # the outline of -r goes on top unless it was placed
        ds = open_from_args(args)
        src = OV.source(ds)
    pad = (0.0 if box is not None else 40.0) if args.pad is None else args.pad
    out = tools.ensure_parent(args.out)
    finest = 0.25
    if all(s["kind"] == "factors" for s in specs):       # factors alone need no finer grid than punkst draws
        finest = src.density_scale()
    scale = OV.view_scale(view, args.scale) if view else args.scale
    frames = OV.plan(regions, box, pad, scale, finest, note=log.info)
    for tag, frame, _ in frames:
        log.info("frame%s: %s", f" {tag}" if tag else "", frame)
        if frame.width * frame.height > OV.MAX_PIXELS:
            raise UserFixableError(f"the picture would be {frame.width} x {frame.height} px; give a coarser --scale "
                                   "or a smaller region")
    stack = [s["text"] for s in specs]
    if tools.is_dry_run():
        lines = [f"# frame{' ' + tag if tag else ''}: {frame}; layers bottom to top: {', '.join(stack)}"
                 for tag, frame, _ in frames]
        echo("\n".join(lines))
        return {"dry_run": True, "layers": stack,
                "frames": [dict(frame.describe(), roi=tag) for tag, frame, _ in frames]}
    auto = args.auto == "on"
    stacks, outputs = [], []
    for tag, frame, outlined in frames:
        result = OV.draw(src, frame, specs, auto=auto, regions=outlined, ground=view["ground"] if view else None)
        bar = None if args.no_scalebar else (args.scalebar or OV.nice_scalebar(frame))
        stem = f"{out.name}.{tag}" if tag else out.name
        title = f"{ds.name}: " + " + ".join(s.split(",")[0] for s in stack) + (f", {tag}" if tag else "")
        if view:
            title = OV.as_view(result, view)             # y up, as CartoScope shows it
        png, side, fig, leg, cap = OV.write(result, frame, out.parent, stem, title=title, scalebar=bar)
        outputs += [png, side, fig, leg, cap]
        stacks.append(_jsonable({"roi": tag, "frame": frame.describe(), "auto": auto, "canvas": result["canvas"],
                                 "stack": stack, "layers": result["layers"], "words": result["words"],
                                 "notes": result["notes"],
                                 "scalebar_um": bar, "figure": fig, "png": png, "sidecar": side, "legend": leg,
                                 "caption": cap}))
    inputs = {"dataset": ds.provenance_record(route="pmtiles" if src.molecules_read else None),
              "layers": stack, "punkst": src._binary,
              "rois": [{"name": r.name, "hash": roimod.roi_hash(r), "file": str(r.source) if r.source else None}
                       for r in rois]}
    if view:
        inputs["bookmark"] = {"file": str(Path(args.bookmark).resolve()), "sha256": tools.sha256_file(args.bookmark),
                              "form": view["form"], "title": view["title"],
                              "rois": [title for title, _, _ in view["regions"]]}
    params = {k: v for k, v in vars(args).items() if k != "func" and not k.startswith("_")}
    params["elapsed_s"] = round(time.time() - t0, 2)
    prov = tools.write_provenance(out, kind="overlay", inputs=inputs, outputs=outputs, params=params,
                                  notes={"stacks": stacks, "bookmark": _view_note(view)})
    lines = []
    for s in stacks:
        f = s["frame"]
        lines.append(f"{s['figure']}  {f['size'][0]}x{f['size'][1]} px at {f['scale']:g} um/px")
        lines += [f"  layer {i}: {w}" for i, w in enumerate(s["words"], 1)]
        lines += [f"  note: {n}" for n in s["notes"]]
        lines.append(f"caption     {s['caption']}")
    if view:
        lines += [f"  not drawn as the Bookmark has it: {n}" for n in view["notes"]]
    if prov:
        lines.append(f"provenance  {prov}")
    echo("\n".join(lines))
    return {"draw": "overlay", "dataset": ds.name, "bookmark": _view_note(view), "sample": ds.sample, "stacks": stacks,
            "outputs": [str(o) for o in outputs], "provenance": str(prov) if prov else None}


def _view_note(view):
    """What the Record and the result keep of a Bookmark's view (None without --from)."""
    if not view:
        return None
    return {k: view[k] for k in ("file", "form", "title", "centre_um", "zoom", "window_px", "um_per_screen_px",
                                 "area_um", "area_from", "notes")}
