"""`--trim`: a figure saved with no blank border, so that `cartoagent figures compose` sets every gap.

One place for the option, the measuring and the cutting, used by every command that saves a figure through
`plotting.save_figure` or `figures.save_exact` (every `cartoagent plot ...`, `cartoagent sankey`) and by
`cartoagent figures compose --trim` for finished images.

What is cut: the box of what is drawn, i.e. of the pixels that differ from the white page when the figure is
drawn at the PNG's resolution (a blank title, an invisible frame or the padding of a legend is not drawn, so it
takes no room), together with every image and colour mesh of the figure, which is kept whole whatever its colour
(a map with a white background, a heatmap whose outer cells are white). The PNG, the PDF and the SVG are saved
through matplotlib with a box as their page (`bbox_inches`), so the PDF and the SVG stay vector and their text
stays text; nothing is scaled, so every text size is as given. The PNG's page is the box of its own pixels: it
has no blank pixel at any edge. The page of the PDF and the SVG is that box grown where their text reaches
further (letters have other widths there than on a pixel grid), so that no letter is cut: a pixel or two larger
at most. `--trim-margin-mm MM` keeps MM mm of white on each side (to the nearest pixel). With `--page dark`
(cartoagent.page) the figure is measured as it is saved, on its black page, and what is drawn is what differs
from black.

An exact width (`--print-width-mm`, `sankey --total-width-mm`): cutting alone would make the figure narrower
than promised, and scaling it would change its text sizes. `fit_width` lays the figure out again, wider, until
what is drawn fills the width; the page is then cut exactly that wide.

Wiring a command (see `cartoagent/commands/plot.py` for `_common`, `_start` and `_finish`):
- the options: `trim.add_options(parser)` (plot commands get them from `plot._common`);
- the save: `plotting.save_figure(..., trim=t)` or `figures.save_exact(..., trim=t)` with
  `t = trim.from_args(args)`; `plot._finish` does this for every plot command, also for one with its own saver;
- an exact width: `out = trim.relayout(args, lambda a: draw(..., a))` when the figure is drawn from args and its
  width option (`--print-width-mm`); or `out, x = trim.fit_width(build, width_mm, t, dpi=args.dpi)` with
  `build(x)` drawing the figure for the page width `x` (or another size, with `start` and `gain`);
- the Record and the result: `t.report` after the save ({trimmed, margin_mm, size_mm, size_px, vector_size_mm,
  cut_mm}).
"""

import io
import logging
from contextlib import contextmanager
from dataclasses import dataclass, field

log = logging.getLogger("cartoagent")

MM = 25.4
WIDTH_TOLERANCE_MM = 0.1     # an exact width is met within this
IMAGE_TOLERANCE = 12         # figures compose --trim: a pixel is background within this many levels (of 255)


@dataclass
class Trim:
    """How one figure is trimmed. margin_mm: white kept on each side. width_mm: the exact page width promised
    (None: as wide as what is drawn). report: filled by the save ({trimmed, margin_mm, size_mm and size_px of the
    PNG, vector_size_mm of the PDF and SVG, cut_mm}). png_bbox, vector_bbox: the pages, set by `box`."""
    margin_mm: float = 0.0
    width_mm: float | None = None
    report: dict = field(default_factory=dict)
    png_bbox: object = None
    vector_bbox: object = None


def add_options(p):
    """Add --trim and --trim-margin-mm to a parser (or an argument group), and --page (cartoagent.page): every
    command whose figures can be trimmed can also be saved on a dark page."""
    from cartoagent import page
    page.add_options(p)
    p.add_argument("--trim", action="store_true",
                   help="save the figure with no blank border: the PNG, PDF and SVG are cut to the box of what is "
                        "drawn, so that `cartoagent figures compose` sets every gap. An image in the figure (a map, "
                        "a heatmap) is kept whole, also where it is white. Text sizes stay as given and "
                        "the PDF stays vector. With an exact width (--print-width-mm, --total-width-mm) the figure "
                        "is laid out again until what is drawn fills that width. The result and the Record give "
                        "the final size in mm (default: the figure keeps the blank border it is laid out with)")
    p.add_argument("--trim-margin-mm", type=float, default=0.0, metavar="MM",
                   help="with --trim: keep MM mm of page (white, or black with --page dark) on every side "
                        "(default 0)")


def from_args(args, width_mm=None):
    """The Trim of a command line, or None without --trim. width_mm: the exact page width the command promises
    (default: its --print-width-mm or --total-width-mm, when it has one and it was given)."""
    from cartoagent.errors import UserFixableError
    margin = getattr(args, "trim_margin_mm", 0.0) or 0.0
    if margin < 0:
        raise UserFixableError(f"--trim-margin-mm is a width in mm, 0 or more, got {margin:g}")
    if not getattr(args, "trim", False):
        if margin:
            log.warning("--trim-margin-mm is the margin of --trim; without --trim it is not used")
        return None
    if width_mm is None:
        width_mm = getattr(args, "print_width_mm", None) or getattr(args, "total_width_mm", None)
    if width_mm is not None and width_mm <= 2 * margin:
        raise UserFixableError(f"--trim-margin-mm {margin:g} leaves no room in a figure {width_mm:g} mm wide")
    return Trim(margin_mm=float(margin), width_mm=float(width_mm) if width_mm else None)


# ---------------------------------------------------------------- a saver that does not take a `trim` argument

_ACTIVE = [None]


@contextmanager
def trimming(trim):
    """While open, `plotting.save_figure` and `figures.save_exact` trim with `trim` (None: as usual). For a save
    made by a function that does not pass `trim` on (the savers of `plot._finish`)."""
    before, _ACTIVE[0] = _ACTIVE[0], trim
    try:
        yield trim
    finally:
        _ACTIVE[0] = before


def active():
    return _ACTIVE[0]


# ---------------------------------------------------------------- measuring a matplotlib figure

def _px(mm, dpi):
    return int(round(mm / MM * dpi))


def ink_box_px(fig, dpi):
    """(x0, y0, x1, y1) in pixels at `dpi`, from the figure's lower-left corner (y up; may lie outside the
    figure), of what the figure draws on its white page in the PNG, or None when it draws nothing. Text and marks
    outside the figure are measured too (the figure is drawn over the union of its own box and its tight box)."""
    return ink_boxes_px(fig, dpi)[0]


def ink_boxes_px(fig, dpi):
    """(box of the PNG, box of every file), each as ink_box_px gives it, or (None, None) when nothing is drawn.

    The second box also holds the figure as the PDF and the SVG draw it. In a PNG every letter is fitted to the
    pixel grid; in a PDF or SVG it has its true width, a little wider or narrower, so a line of text ends
    elsewhere and what is placed beside it moves (by 0.1 mm at 300 dpi, by more at a coarser resolution). A PDF
    cut by the PNG's box could lose the edge of a letter; it is cut by the second box."""
    import math
    import numpy as np
    from PIL import Image
    from cartoagent import figspec
    figspec.apply(fig)          # a figure spec's rewordings: the figure is measured with the texts it is saved with
    fig.canvas.draw()
    whole = _whole_boxes(fig, dpi)
    W, H = fig.get_size_inches()
    x0, y0, x1, y1 = 0.0, 0.0, W, H
    try:
        tb = fig.get_tightbbox(fig.canvas.get_renderer())
        if tb is not None and all(math.isfinite(v) for v in tb.extents):
            x0, y0, x1, y1 = min(x0, tb.x0), min(y0, tb.y0), max(x1, tb.x1), max(y1, tb.y1)
    except Exception:   # noqa: BLE001 - an artist without a box: the figure's own box is measured
        pass
    rx0, ry0 = math.floor(x0 * dpi) - 1, math.floor(y0 * dpi) - 1
    rx1, ry1 = math.ceil(x1 * dpi) + 1, math.ceil(y1 * dpi) + 1
    import matplotlib
    from cartoagent import page as PG
    Image.MAX_IMAGE_PIXELS = None
    inks = []
    dark = PG.active() == "dark"            # --page dark: ink is what differs from the black page
    # drawn twice: as the PNG is, and with letters at their true widths, as the PDF and the SVG have them
    for hinting in (None, "none"):
        buf = io.BytesIO()
        with matplotlib.rc_context({} if hinting is None else {"text.hinting": hinting}):
            if hinting is not None and hasattr(fig.canvas, "_lastKey"):
                fig.canvas._lastKey = None      # a new renderer: the text sizes kept by the last one do not apply
            if dark:
                with PG.paged(fig) as bg:
                    fig.savefig(buf, format="png", dpi=dpi, facecolor=bg,
                                bbox_inches=_bbox((rx0, ry0, rx1, ry1), dpi), pad_inches=0)
            else:
                fig.savefig(buf, format="png", dpi=dpi, facecolor="white",
                            bbox_inches=_bbox((rx0, ry0, rx1, ry1), dpi), pad_inches=0)
        buf.seek(0)
        a = np.asarray(Image.open(buf).convert("RGB"))
        inks.append((a != (0 if dark else 255)).any(axis=2))
    if hasattr(fig.canvas, "_lastKey"):
        fig.canvas._lastKey = None

    def of(ink):
        cols, rows = np.flatnonzero(ink.any(axis=0)), np.flatnonzero(ink.any(axis=1))
        boxes = list(whole)
        if len(cols):
            top = ry0 + ink.shape[0]           # the picture's top row, in figure pixels
            boxes.append((rx0 + int(cols[0]), top - int(rows[-1]) - 1, rx0 + int(cols[-1]) + 1, top - int(rows[0])))
        if not boxes:
            return None
        return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes),
                max(b[3] for b in boxes))
    png = of(inks[0])
    both = of(inks[0] | inks[1]) if inks[0].shape == inks[1].shape else png
    return png, both


def _whole_boxes(fig, dpi):
    """Boxes (pixels at `dpi`, as ink_box_px) of what belongs to the figure whole, whatever its colour: every
    image (a map, the cells of a heatmap) and every colour mesh, as far as its axes show it. Without this a map
    with a white background, or a heatmap whose outer cells are white, would be cut into. Call after a draw."""
    import math
    from matplotlib.collections import QuadMesh
    s = dpi / fig.dpi
    out = []

    def add(bb, clip=None):
        x0, y0, x1, y1 = bb.extents
        if clip is not None:
            x0, y0, x1, y1 = max(x0, clip.x0), max(y0, clip.y0), min(x1, clip.x1), min(y1, clip.y1)
        if not all(math.isfinite(v) for v in (x0, y0, x1, y1)) or x1 <= x0 or y1 <= y0:
            return
        # to the nearest pixel: that is where an image's edge is drawn in the PNG
        out.append((round(x0 * s), round(y0 * s), round(x1 * s), round(y1 * s)))
    for ax in fig.axes:
        if not ax.get_visible():
            continue
        for art in list(ax.images) + [c for c in ax.collections if isinstance(c, QuadMesh)]:
            if not art.get_visible():
                continue
            try:
                add(art.get_window_extent(), ax.bbox if art.get_clip_on() else None)
            except Exception:   # noqa: BLE001 - an artist without a box: the pixels drawn are measured
                pass
    for im in fig.images:
        if im.get_visible():
            try:
                add(im.get_window_extent())
            except Exception:   # noqa: BLE001
                pass
    return out


def _bbox(box_px, dpi):
    """A matplotlib Bbox in inches for a box of whole pixels (a hair wider, so that no pixel is lost to rounding)."""
    from matplotlib.transforms import Bbox
    x0, y0, x1, y1 = box_px
    e = 1e-6
    return Bbox([[x0 / dpi, y0 / dpi], [(x1 + e) / dpi, (y1 + e) / dpi]])


def ink_width_mm(fig, dpi=300):
    """Width in mm of what the figure draws in any of its files (0 when it draws nothing), to the pixel at
    `dpi`."""
    b = ink_boxes_px(fig, dpi)[1]
    return 0.0 if b is None else (b[2] - b[0]) / dpi * MM


VECTOR = ("pdf", "svg", "eps", "ps")


def box(fig, dpi, trim):
    """(Bbox in inches of the PNG, report) of the page `trim` gives the figure: what is drawn, the margin around
    it, and with `trim.width_mm` exactly that wide (what the layout left over, or took too much, is split left
    and right; more than WIDTH_TOLERANCE_MM is warned about). The box is whole pixels at `dpi`, so the PNG has no
    partial pixel at its edges.

    The PDF and the SVG get a box of their own, kept in `trim` (`page(trim, fmt)`): the PNG's, grown where their
    text reaches further (ink_boxes_px), so that no letter is cut. It is larger by a pixel or two at most
    (report: vector_size_mm). With `trim.width_mm` every file is exactly that wide: left and right are then set
    from what all the files draw, and the PNG may keep a blank pixel at a side."""
    W, H = (float(v) * dpi for v in fig.get_size_inches())
    ink, both = ink_boxes_px(fig, dpi)
    if ink is None:
        log.warning("--trim: the figure draws nothing; it is saved at its own size")
        ink = both = (0, 0, int(round(W)), int(round(H)))
    m = _px(trim.margin_mm, dpi)
    x0, y0, x1, y1 = ink[0] - m, ink[1] - m, ink[2] + m, ink[3] + m
    vx0, vy0, vx1, vy1 = both[0] - m, both[1] - m, both[2] + m, both[3] + m
    report = {"trimmed": True, "margin_mm": trim.margin_mm}
    if trim.width_mm:
        want = max(1, _px(trim.width_mm, dpi))
        extra = want - (vx1 - vx0)
        if abs(extra) / dpi * MM > WIDTH_TOLERANCE_MM + 0.5 * MM / dpi:
            log.warning("--trim: what is drawn is %.2f mm wide with its margin, the page %g mm: %s",
                        (vx1 - vx0) / dpi * MM, trim.width_mm, "the rest is white, left and right" if extra > 0
                        else "it is cut at the left and right")
        x0 = vx0 = vx0 - extra // 2
        x1 = vx1 = x0 + want
        report["width_mm"] = trim.width_mm
    mm = lambda v: round(v / dpi * MM, 2)      # noqa: E731
    report["size_mm"] = [mm(x1 - x0), mm(y1 - y0)]
    report["size_px"] = [x1 - x0, y1 - y0]
    report["vector_size_mm"] = [mm(vx1 - vx0), mm(vy1 - vy0)]
    # the blank border cut from the figure as it was laid out (negative: the page grew on that side)
    report["cut_mm"] = {"left": mm(x0), "top": mm(H - y1), "right": mm(W - x1), "bottom": mm(y0)}
    trim.report.clear()
    trim.report.update(report)
    trim.vector_bbox = _bbox((vx0, vy0, vx1, vy1), dpi)
    trim.png_bbox = _bbox((x0, y0, x1, y1), dpi)
    return trim.png_bbox, report


def page(trim, fmt):
    """The Bbox in inches of one file of a figure measured by `box`: the PNG's box, or for a PDF or SVG theirs."""
    return trim.vector_bbox if str(fmt).lower() in VECTOR else trim.png_bbox


def fit_width(build, width_mm, trim=None, dpi=300, start=None, gain=1.0, rounds=8):
    """Lay a figure out again until what it draws is exactly `width_mm` wide (less the margins of `trim`).

    build(x) draws the figure for a size x and returns it (or a tuple whose first item is the figure). x is the
    page width in mm by default; a command whose layout takes another size (a column width) gives `start`, the
    first x to try, and `gain`, about how many mm the drawing widens per unit of x. Text sizes are whatever
    build uses: nothing is scaled. Each round draws once and corrects x by what is missing (a secant step from
    the second round on); it stops when the drawing fills the width to the pixel at `dpi`, after `rounds` at
    most. Returns (what build returned for the best x, that x). The page is cut exactly width_mm wide by the
    save (`box`); a difference above WIDTH_TOLERANCE_MM is warned about there."""
    import matplotlib.pyplot as plt
    margin = trim.margin_mm if trim else 0.0
    want = _px(width_mm, dpi) - 2 * _px(margin, dpi)
    x = float(width_mm if start is None else start)
    tried = []                                   # (|missing px|, x, missing px)
    out = None
    for _ in range(max(1, rounds)):
        out = build(x)
        b = ink_boxes_px(out[0] if isinstance(out, tuple) else out, dpi)[1]
        miss = want - (0 if b is None else b[2] - b[0])
        tried.append((abs(miss), x, miss))
        if miss == 0:
            return out, x
        plt.close(out[0] if isinstance(out, tuple) else out)
        out = None
        step = miss / dpi * MM / gain
        if len(tried) > 1:
            (_, xa, ma), (_, xb, mb) = tried[-2], tried[-1]
            if ma != mb and xa != xb:
                step = mb * (xb - xa) / (ma - mb)
        nx = x + step
        if nx <= 0 or any(abs(nx - t[1]) < 1e-9 for t in tried):
            break
        x = nx
    best = min(tried)[1]
    return build(best), best


def relayout(args, draw, option="print_width_mm"):
    """The few lines a command with an exact-width option needs: draw(args) -> the figure (or a tuple whose
    first item is the figure), laid out for the width in `args.<option>`. Without --trim, or without the width,
    this is draw(args). With both, the figure is drawn again with a larger width in a copy of args until what is
    drawn fills the width asked for (fit_width); the save then cuts the page exactly that wide."""
    import argparse
    width = getattr(args, option, None)
    trim = from_args(args, width_mm=width)
    if not (trim and width):
        return draw(args)
    out, _ = fit_width(lambda w: draw(argparse.Namespace(**{**vars(args), option: w})), width, trim,
                       dpi=getattr(args, "dpi", 300))
    return out


# ---------------------------------------------------------------- a finished image (figures compose --trim)

def image_box(im, tolerance=IMAGE_TOLERANCE, lossy=None):
    """(left, top, right, bottom) pixels of what a PIL image shows, and how its background was told:
    'transparent' (an image with transparent pixels: the box of the pixels that are not fully transparent) or the
    colour of its corners (the box of the pixels that differ from it). An image that is all background keeps its
    full size.

    The corner colour is the one most of the four corners have (corners within `tolerance` levels count as one
    colour); when two colours have two corners each, the lighter one, since a page is rarely darker than what is
    on it. How far a pixel may differ and still be background: nothing in a clean image, so that the faint outer
    pixels of a letter or a soft edge are kept; as much as the outermost pixels of the image themselves vary,
    `tolerance` at most, in an image with a noisy background (a scan); `tolerance` in a JPEG (lossy: default from
    the image's format), whose compression leaves noise around what it shows."""
    import numpy as np
    full = (0, 0, im.width, im.height)
    if lossy is None:
        lossy = (getattr(im, "format", None) or "").upper() in ("JPEG", "MPO")
    if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
        a = np.asarray(im.convert("RGBA"))
        if (a[..., 3] < 255).any():
            return _mask_box(a[..., 3] > 0, full), "transparent"
    a = np.asarray(im.convert("RGB")).astype(np.int16)
    corners = [tuple(int(v) for v in a[y, x]) for y in (0, -1) for x in (0, -1)]
    near = lambda p, q: max(abs(i - j) for i, j in zip(p, q)) <= tolerance      # noqa: E731
    # (corners of about this colour, its lightness): most corners first, then the lighter colour
    bg = max(corners, key=lambda c: (sum(near(c, o) for o in corners), sum(c)))
    diff = np.abs(a - np.array(bg, dtype=np.int16)).max(axis=2)
    if not lossy:               # as much as the background varies along the image's edges, `tolerance` at most
        edge = np.concatenate([diff[0], diff[-1], diff[:, 0], diff[:, -1]])
        edge = edge[edge <= tolerance]
        tolerance = int(edge.max()) if len(edge) else 0
    return _mask_box(diff > tolerance, full), "#%02x%02x%02x" % bg


def _mask_box(ink, full):
    import numpy as np
    cols, rows = np.flatnonzero(ink.any(axis=0)), np.flatnonzero(ink.any(axis=1))
    if not len(cols):
        return full
    return int(cols[0]), int(rows[0]), int(cols[-1]) + 1, int(rows[-1]) + 1
