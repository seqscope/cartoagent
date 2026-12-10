"""The pixel grid, the overlays and the punkst argument lists of `cartoagent draw factors | genes` (and the frame
every other `draw` shares), kept once in cartoagent-lite.

`cartoagent_lite.maps` (the `lite/` folder of the checkout; docs/adr/0022-cartoagent-lite-is-the-base.md) holds the
Frame, the scale rules, fit_image, the outline and scale-bar drawing, the legend rows and the arguments of
`punkst draw-pixel-factors` and `draw-pixel-features`; its script draws a factor or gene map of an ROI or a box with
no install. This module gives them to cartoagent as they were in `commands/draw.py`: lite's errors come out as
UserFixableError (exit 4), lite's notes go to the logger with the text they had, an outline is taken from shapely
geometry, and a box that is too small names `--bbox`.

What stays in cartoagent (`commands/draw.py`): Records, orientation and its sidecar (`orient.write_sidecar`),
--rigid, --mask-roi, --fill-empty, --grow, the majority label per pixel, colour and Names tables, the fic Route, and
the cells, hex, raster and molecules maps. punkst still runs through `tools.run`, so --dry-run and the Record's
`external_commands` are unchanged; cartoagent never downloads punkst (`cartoagent/lite.py`).
"""
import functools
import logging

import numpy as np

from cartoagent import lite as _lite
from cartoagent.errors import UserFixableError

_lm = _lite.load("maps", needs=("Frame", "density_scale", "auto_scale", "make_frame", "box_frame", "fit_image",
                                "add_outline", "add_scalebar", "scalebar_label_px", "scalebar_label_pt",
                                "scalebar_units", "expansion_note", "legend_rows", "draw_factors_args",
                                "draw_genes_args", "write_sidecar", "MapsError"))
log = logging.getLogger("cartoagent")

DEFAULT_SCALE = _lm.DEFAULT_SCALE
MIN_MOL_PER_PX = _lm.MIN_MOL_PER_PX
MAX_DENSITY_SCALE = _lm.MAX_DENSITY_SCALE
AUTO_SCALES = _lm.AUTO_SCALES
MAX_PIXELS = _lm.MAX_PIXELS
PT_MM = _lm.PT_MM
SCALEBAR_LABEL_DIV = _lm.SCALEBAR_LABEL_DIV
MapsError = _lm.MapsError


def _fixable(fn):
    """`fn` with lite's MapsError raised as UserFixableError (exit 4), the message unchanged."""
    @functools.wraps(fn)
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except _lm.MapsError as e:
            raise UserFixableError(str(e)) from None
    return wrapped


class Frame(_lm.Frame):
    """lite's Frame: pixel grid shared by all images of a run. whole=True: the whole Sample (cache key 'all')."""

    BOX_OPTION = "--bbox"

    @_fixable
    def __init__(self, xmin, ymin, xmax, ymax, scale, whole=False):
        super().__init__(xmin, ymin, xmax, ymax, scale, whole=whole)


density_scale = _lm.density_scale
expansion_note = _lm.expansion_note
scalebar_units = _lm.scalebar_units
scalebar_label_px = _fixable(_lm.scalebar_label_px)
scalebar_label_pt = _lm.scalebar_label_pt
legend_rows = _lm.legend_rows
draw_factors_args = _lm.draw_factors_args
draw_genes_args = _lm.draw_genes_args
font = _lm._font


@_fixable
def auto_scale(bounds, scale=None, max_pixels=MAX_PIXELS, base=DEFAULT_SCALE):
    return _lm.auto_scale(bounds, scale, max_pixels, base, note=log.info)


@_fixable
def make_frame(bounds, scale=None, pad=0.0, whole=False, max_pixels=MAX_PIXELS, base=DEFAULT_SCALE, frame=Frame):
    return _lm.make_frame(bounds, scale, pad, whole, max_pixels, base, frame=frame, note=log.info)


@_fixable
def box_frame(bbox, scale=None, pad=0.0, base=DEFAULT_SCALE, frame=Frame):
    return _lm.box_frame(bbox, scale, pad, base=base, frame=frame, note=log.info)


def fit_image(png, frame):
    return _lm.fit_image(png, frame, note=log.debug)


def outlines(rois, color, rgb):
    """[(rgb, [ring, ...])] for lite's add_outline from ROIs with shapely geometry: the exterior of every polygon,
    in `color` ('roi' = each ROI's own colour); `rgb` turns a colour into (r, g, b)."""
    return [(rgb(r.color if color == "roi" else color),
             [np.asarray(poly.exterior.coords) for poly in getattr(r.geom, "geoms", [r.geom])]) for r in rois]


def add_outline(png, rois, frame, color, width, rgb):
    _lm.add_outline(png, outlines(rois, color, rgb), frame, width)


def add_scalebar(png, frame, um, color, label, expansion, label_px, rgb):
    return _lm.add_scalebar(png, frame, um, color=rgb(color), label=label, expansion=expansion, label_px=label_px,
                            note=log.warning)
