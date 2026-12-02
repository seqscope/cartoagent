"""Prepare a bounded molecule ROI for repeated Punkst analyses."""

import math
from pathlib import Path
from tempfile import TemporaryDirectory

from cartoagent import layers, molecules as M, roi_cache, tools
from cartoagent.cli import add_dataset_args, echo
from cartoagent.dataset import open_from_args
from cartoagent.errors import UserFixableError


def register(subparsers):
    p = subparsers.add_parser("cache-roi", help="Save a bounded PMTiles molecule ROI as weighted binary")
    add_dataset_args(p, cell_model=False, names=False)
    p.add_argument("--bbox", help="xmin,ymin,xmax,ymax in tissue units")
    p.add_argument("--layers", "-l", help="Comma-separated stored decode models, in output order")
    p.add_argument("--refresh", action="store_true", help="Re-export the ROI")

    p.set_defaults(func=run)


def run(args):
    from cartoagent.summaries import parse_bbox

    ds = open_from_args(args)
    bbox = parse_bbox(args.bbox)
    if bbox and not all(map(math.isfinite, bbox)):
        raise UserFixableError("Box bounds must be finite")
    regions = M.regions(args.roi, bbox)
    if not regions or any(reg.roi is None for reg in regions):
        raise UserFixableError("Give a bounded ROI or rectangle to cache")
    selected = layers.resolve_many(ds, args.layers or ds.model)
    if not selected or any(layer.kind != "decode" or not layer.decode_id or not layer.n_labels for layer in selected):
        raise UserFixableError("The binary cache requires stored decode models with known factor counts")
    if len({layer.decode_id for layer in selected}) != len(selected):
        raise UserFixableError("Give each stored decode model once")
    M.choose_source(ds, selected, "pmtiles")
    archive = ds.genes_pmtiles()
    if not archive:
        raise UserFixableError("The Catalog has no all-molecule PMTiles archive")
    if not tools.punkst_supports("export-pmtiles", "--binary", "--K", "--pmtiles-factor-prefix",
                                 "--extract-region-geojson"):
        raise UserFixableError("This Punkst build cannot export weighted ROI caches")
    archive = M.punkst_src(archive)
    M.require_online(archive)
    try:
        with TemporaryDirectory(prefix="cache-roi.") as tmp:
            geo = (regions[0].geojson(ds) if len(regions) == 1 else
                   roi_cache.write_union(regions, Path(tmp) / "regions.geojson"))
            spec = roi_cache.roi_spec(archive, geo, selected)
            prefix, hit = roi_cache.create(M.cache_root() / "weighted", spec, geo,
                                           lambda cmd: tools.run(["punkst", *cmd]),
                                           refresh=args.refresh, dry_run=tools.is_dry_run())
    except (OSError, ValueError) as e:
        raise UserFixableError(str(e)) from None
    result = {"prefix": str(prefix), "route": "weighted-binary", "cache_hit": hit,
              "build": spec["build"], "archive": archive, "models": spec["models"]}
    if not tools.is_dry_run():
        result["bytes"] = sum(prefix.with_suffix(s).stat().st_size for s in (".bin", ".index"))
        echo(str(prefix))
    return result
