"""The keys of a figure (a dot-size legend, a colour bar, a line of text) in its empty lower-left corner, and the
options `--legend-pos` and `--legend-rotate` that say where the keys go.

A label x label plot with long row names on the left and column names below (upright or slanted) leaves a corner
free: under the row names and left of the column names. `place` measures what the figure has drawn (after drawing:
the real extents of every name, chip, axes, bar and title; a slanted name as its own turned rectangle, so that the
empty triangle beside it counts as free), tries arrangements of the keys in that corner, and keeps the first in
which no piece of a key (a legend, a title, a colour bar) comes within GAP_MM of anything drawn. When none fits it
draws nothing and returns None; the command then lays the figure out with the keys at the right, and warns
(`NO_ROOM`).

How a plot command uses it:
- options: `add_options(parser_or_group)` adds --legend-pos and --legend-rotate; `position(args)` reads them (the
  older flag --legend-below, when the command has it, is --legend-pos below) and checks them.
- keys: `SizeKey(title, values, labels, to_s)`, where to_s is the function that gives the plot's own dots their
  scatter size (points^2), so that the key dots are in the same scale; `ColorKey(title, cmap, vmin, vmax, ticks,
  ticklabels)`; `NoteKey(text)` for a line such as 'Labelled in both: 90%'.
- placement: lay the figure out without a key column, draw everything else, then
  `placed = place(fig, keys, corner_of=AXES, rotate=args.legend_rotate)`. AXES is the plot's main axes: the keys
  stay left of its left edge and below its bottom edge. `placed` is None (nothing was added) or a dict {rotate,
  arrangement, box_mm, corner_mm, artists}; `placed_info(placed)` is the part for a Record.
- `obstacles_mm(fig, skip, shapes)` gives the boxes (or corners) of everything drawn, in mm from the figure's
  lower-left corner, and `overlaps(box, shapes, gap)` tests a box against them (tests use both).

The two orientations: rotate 0 = level text, the size dots in a row under their title and the colour bar lying
under its title; rotate 90 = the size dots in a column with their labels beside them, the colour bar standing,
each with its title turned 90 degrees at its left (a long title is wrapped to the length of its key). The keys
are stacked (one under the other) or side by side, whichever fits; level text is tried first.
"""

import logging
from dataclasses import dataclass, field

import numpy as np

from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

POSITIONS = ("right", "below", "lower-left")
ROTATIONS = (0, 90)
GAP_MM = 1.0          # free space kept between a key and anything else drawn
KEY_GAP_MM = 2.5      # between two keys
STEP_MM = 0.25        # the step of the search for a free place
CBAR_LEVEL_MM = (20.0, 1.6)      # a lying colour bar: length, thickness
CBAR_STANDING_MM = (14.0, 1.6)   # a standing colour bar
NO_ROOM = ("--legend-pos lower-left: the keys do not fit the empty corner under the row names (%s); they are drawn "
           "at the right instead")


# ---------------------------------------------------------------- options

def add_options(p, below=True):
    """Add --legend-pos and --legend-rotate to a parser or an argument group. below: the command also has the
    layout with the keys under the right bars (`--legend-pos below`)."""
    choices = POSITIONS if below else tuple(x for x in POSITIONS if x != "below")
    p.add_argument("--legend-pos", choices=choices, default=None,
                   help="where the keys (dot sizes, colour bar) go: right (default: a column of their own at the "
                        "right)" + (", below (under the right share bars, beside the column names; the same as "
                                    "--legend-below)" if below else "")
                        + " or lower-left (in the empty corner under the row names and left of the column names, "
                          "so that the figure is only as wide as the names and the grid). The corner is measured "
                          "after drawing; when the keys do not fit it, a warning says so and they go to the right. "
                          "E.g. --legend-pos lower-left --col-rotation 45")
    p.add_argument("--legend-rotate", type=int, choices=ROTATIONS, default=None,
                   help="--legend-pos lower-left: 0 = level text (size dots in a row, colour bar lying), 90 = size "
                        "dots in a column with their labels beside them and a standing colour bar, each title "
                        "turned 90 degrees (default: the first that fits, level first). E.g. --legend-rotate 90")


def position(args, default="right", warn=True):
    """The --legend-pos of `args` ('right', 'below' or 'lower-left'), with --legend-below read as 'below'. Exit 4
    when the two disagree; a warning (warn=True) when --legend-rotate is given without lower-left."""
    pos = getattr(args, "legend_pos", None)
    below = bool(getattr(args, "legend_below", False))
    if below and pos not in (None, "below"):
        raise UserFixableError(f"--legend-below and --legend-pos {pos} say two places for the keys: give one "
                               "(--legend-below is --legend-pos below)")
    pos = pos or ("below" if below else default)
    if pos not in POSITIONS:
        raise UserFixableError(f"--legend-pos takes {', '.join(POSITIONS)}, got {pos!r}")
    rot = getattr(args, "legend_rotate", None)
    if rot is not None and rot not in ROTATIONS:
        raise UserFixableError(f"--legend-rotate takes 0 or 90, got {rot!r}")
    if warn and rot is not None and pos != "lower-left":
        log.warning("--legend-rotate turns the keys in the lower-left corner; not used with --legend-pos %s", pos)
    return pos


# ---------------------------------------------------------------- keys

@dataclass
class SizeKey:
    """Dot sizes: `values` in the unit of `to_s` (the function that sizes the plot's dots, value -> scatter s in
    points^2), `labels` the text beside each dot."""
    title: str
    values: list
    labels: list
    to_s: object
    face: str = "#9e9e9e"
    edge: str = "#555555"
    lw: float = 0.25


@dataclass
class ColorKey:
    """A colour bar from vmin to vmax in `cmap` (a Colormap), with ticks and their labels."""
    title: str
    cmap: object
    vmin: float
    vmax: float
    ticks: list = field(default_factory=list)
    ticklabels: list = field(default_factory=list)


@dataclass
class NoteKey:
    """A line of text under the keys, e.g. 'Labelled in both: 90%'."""
    text: str


# ---------------------------------------------------------------- measuring

def _size_mm(fig):
    w, h = fig.get_size_inches()
    return w * 25.4, h * 25.4


def _renderer(fig):
    if not hasattr(fig.canvas, "get_renderer"):     # a figure closed by pyplot: measure it on an Agg canvas
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        FigureCanvasAgg(fig)
    return fig.canvas.get_renderer()


def _mm(bb, fig):
    s = 25.4 / fig.dpi
    return (bb.x0 * s, bb.y0 * s, bb.x1 * s, bb.y1 * s)


def _usable(b):
    return all(np.isfinite(b)) and (b[2] - b[0] > 1e-6 or b[3] - b[1] > 1e-6)


def _union(boxes):
    boxes = [b for b in boxes if b is not None]
    if not boxes:
        return None
    a = np.array(boxes, dtype=float)
    return (float(a[:, 0].min()), float(a[:, 1].min()), float(a[:, 2].max()), float(a[:, 3].max()))


def _turned(fig, t, b):
    """The corners in mm of the slanted text `t` whose upright box is `b`: its own rectangle (measured level),
    turned by its angle about the middle of `b` (the box of a turned rectangle has the same middle)."""
    r = _renderer(fig)
    rot = t.get_rotation()
    t.set_rotation(0)
    try:
        w, h = (v * 25.4 / fig.dpi for v in t.get_window_extent(r).size)
    finally:
        t.set_rotation(rot)
    th = np.radians(rot)
    c, s = np.cos(th), np.sin(th)
    pts = np.array([[-w / 2, -h / 2], [w / 2, -h / 2], [w / 2, h / 2], [-w / 2, h / 2]])
    return pts @ np.array([[c, s], [-s, c]]) + [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]


def obstacles_mm(fig, skip=(), shapes=False):
    """Boxes (x0, y0, x1, y1) in mm from the figure's lower-left corner of everything the figure draws, piece by
    piece: each axes that shows its frame or chips (whole), each tick label, tick mark, axis label and title, each
    text, legend, patch or line drawn outside its axes, and the figure's own texts and legends. skip: artists (axes,
    legends, texts) left out, e.g. the keys themselves. shapes=True: each as its corners instead, a (4, 2) array
    in mm; a slanted text is then its own turned rectangle, so that the empty triangle beside a slanted name counts
    as free (a box is its four corners)."""
    from matplotlib.axis import Axis
    from matplotlib.spines import Spine
    from matplotlib.text import Annotation, Text
    r = _renderer(fig)
    fig.canvas.draw()
    skip = {id(a) for a in skip}
    out = []

    def add(a, bb=None):
        if a is None or id(a) in skip or not a.get_visible():
            return
        if isinstance(a, Text) and not isinstance(a, Annotation) and not a.get_text().strip():
            return
        try:
            bb = bb if bb is not None else a.get_window_extent(r)
        except Exception:          # an artist that cannot say where it is: nothing to avoid
            return
        b = _mm(bb, fig)
        if not _usable(b):
            return
        if not shapes:
            out.append(b)
            return
        turned = isinstance(a, Text) and not isinstance(a, Annotation) and a.get_rotation() % 90 != 0
        out.append(_turned(fig, a, b) if turned else
                   np.array([[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]]], dtype=float))
    for ax in fig.axes:
        if id(ax) in skip or not ax.get_visible():
            continue
        if ax.axison:              # the frame, the chips, the bars, the dots: the whole axes
            add(ax, ax.get_window_extent(r))
        for ch in ax.get_children():
            if ch is ax.patch or isinstance(ch, Spine):
                continue
            if isinstance(ch, Axis):
                if not ax.axison:
                    continue
                for t in ch.get_majorticklabels() + ch.get_minorticklabels():
                    add(t)
                for tick in ch.get_major_ticks()[:len(ch.get_majorticklocs())]:
                    add(tick.tick1line)
                    add(tick.tick2line)
                add(ch.label)
                add(ch.offsetText)
                continue
            if ax.axison and ch.get_clip_on() and not isinstance(ch, Text) and ch.get_clip_box() is not None:
                continue           # drawn inside the axes, whose box is already there
            add(ch)
    for a in (*fig.texts, *fig.legends, *fig.patches, *fig.lines, *fig.images):
        add(a)
    return out


def _box(fig, artists):
    """The box in mm of what `artists` (key pieces: axes, legends, texts) draw."""
    from matplotlib.axes import Axes
    from matplotlib.legend import Legend
    r = _renderer(fig)
    boxes = []
    for a in artists:
        if isinstance(a, Axes):
            boxes.append(_mm(a.get_tightbbox(r), fig))
        elif isinstance(a, Legend):
            boxes.append(_mm(a.get_window_extent(r), fig))
        else:
            boxes.append(_mm(a.get_window_extent(r), fig))
    return _union([b for b in boxes if _usable(b)])


def _move(fig, artists, dx, dy):
    """Shift key pieces by (dx, dy) mm."""
    from matplotlib.axes import Axes
    from matplotlib.legend import Legend
    W, H = _size_mm(fig)
    for a in artists:
        if isinstance(a, Axes):
            p = a.get_position()
            a.set_position([p.x0 + dx / W, p.y0 + dy / H, p.width, p.height])
        elif isinstance(a, Legend):
            bb = a.get_bbox_to_anchor()
            fx, fy = bb.x0 / fig.bbox.width, bb.y0 / fig.bbox.height
            a.set_bbox_to_anchor((fx + dx / W, fy + dy / H), transform=fig.transFigure)
        else:
            x, y = a.get_position()
            a.set_position((x + dx / W, y + dy / H))


def _to(fig, artists, x=None, top=None, y=None, cy=None):
    """Move key pieces so that their box starts at x (left), and its top is at `top`, its bottom at `y` or its
    middle at `cy`. Returns the new box."""
    b = _box(fig, artists)
    dx = 0.0 if x is None else x - b[0]
    if top is not None:
        dy = top - b[3]
    elif y is not None:
        dy = y - b[1]
    elif cy is not None:
        dy = cy - (b[1] + b[3]) / 2
    else:
        dy = 0.0
    _move(fig, artists, dx, dy)
    return (b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy)


def _remove(artists):
    for a in artists:
        try:
            a.remove()
        except (ValueError, NotImplementedError, AttributeError):
            pass


def _text_mm(fig, text, size):
    """Width in mm of the widest line of `text` at `size` pt."""
    from matplotlib.font_manager import FontProperties
    r = _renderer(fig)
    prop = FontProperties(size=size)
    w = 0.0
    for ln in str(text).split("\n"):
        math = ln.count("$") >= 2
        w = max(w, r.get_text_width_height_descent(ln, prop, ismath=math)[0])
    return w * 25.4 / fig.dpi


def _wrap(fig, text, size, length_mm):
    """A title turned 90 degrees, broken at spaces into lines no longer than its key (`length_mm`; a word longer
    than that stays whole). A title that already has line breaks, or a formula, is kept as written."""
    s = str(text)
    if "\n" in s or "$" in s or _text_mm(fig, s, size) <= length_mm:
        return s
    lines, cur = [], ""
    for word in s.split():
        trial = f"{cur} {word}" if cur else word
        if cur and _text_mm(fig, trial, size) > length_mm:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    return "\n".join(lines + ([cur] if cur else []))


# ---------------------------------------------------------------- drawing the keys

def _draw_size(fig, key, rotate):
    """A size key at the figure's lower-left corner (moved later). Returns its pieces."""
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    fs, tfs = plt.rcParams["legend.fontsize"], plt.rcParams["legend.title_fontsize"]
    sizes = [float(np.sqrt(float(key.to_s(v)))) for v in key.values]
    big = max(sizes + [0.0])
    handles = [Line2D([], [], ls="", marker="o", markersize=m, markerfacecolor=key.face, markeredgecolor=key.edge,
                      markeredgewidth=key.lw, label=str(t)) for m, t in zip(sizes, key.labels)]
    # handles as tall and wide as the largest dot, so that the legend's box holds every dot it draws and the dots
    # of a column do not run into each other. (A legend row is fontsize x (0.65 handleheight + 0.245) tall:
    # matplotlib takes a descent of 0.35 x (handleheight - 0.7) off the handle's height.)
    kw = dict(handleheight=max(plt.rcParams["legend.handleheight"], ((big + key.lw) / fs - 0.245) / 0.65),
              handlelength=max(plt.rcParams["legend.handlelength"], (big + key.lw) / fs))
    if rotate == 0:
        leg = fig.legend(handles=handles, title=key.title, ncol=len(handles), loc="upper left",
                         bbox_to_anchor=(0.0, 0.5), bbox_transform=fig.transFigure, alignment="left", **kw)
        return [leg]
    leg = fig.legend(handles=handles, ncol=1, loc="upper left", bbox_to_anchor=(0.0, 0.5),
                     bbox_transform=fig.transFigure, alignment="left", **kw)
    lb = _box(fig, [leg])
    title = _wrap(fig, key.title, tfs, max(lb[3] - lb[1], 0.0))
    t = fig.text(0.0, 0.5, title, rotation=90, ha="left", va="center", fontsize=tfs, multialignment="center")
    _row(fig, [[t], [leg]], 0.0, 0.0, 0.8)
    return [t, leg]


def _draw_color(fig, key, rotate):
    """A colour bar key at the figure's lower-left corner (moved later). Returns its pieces."""
    import matplotlib as mpl
    import matplotlib.pyplot as plt
    W, H = _size_mm(fig)
    fs = plt.rcParams["xtick.labelsize"]
    sm = mpl.cm.ScalarMappable(norm=mpl.colors.Normalize(key.vmin, key.vmax), cmap=key.cmap)
    if rotate == 0:
        length, thick = CBAR_LEVEL_MM
        cax = fig.add_axes([0.0, 0.3, length / W, thick / H])
        cb = fig.colorbar(sm, cax=cax, orientation="horizontal")
    else:
        length, thick = CBAR_STANDING_MM
        cax = fig.add_axes([0.0, 0.3, thick / W, length / H])
        cb = fig.colorbar(sm, cax=cax, orientation="vertical")
    if key.ticks:
        cb.set_ticks(list(key.ticks))
    if key.ticklabels:
        cb.set_ticklabels(list(key.ticklabels))
    cb.outline.set_linewidth(0.4)
    cb.ax.tick_params(length=2, pad=1, width=0.4)
    if rotate == 0:
        t = fig.text(0.0, 0.5, key.title, ha="left", va="bottom", fontsize=fs, multialignment="left")
        _column(fig, [[t], [cax]], 0.0, 0.0, 2 / 72 * 25.4)
        return [t, cax]
    title = _wrap(fig, key.title, fs, length)
    t = fig.text(0.0, 0.5, title, rotation=90, ha="left", va="center", fontsize=fs, multialignment="center")
    _row(fig, [[t], [cax]], 0.0, 0.0, 0.8)
    return [t, cax]


def _draw_note(fig, key):
    import matplotlib.pyplot as plt
    return [fig.text(0.0, 0.5, key.text, ha="left", va="top", fontsize=plt.rcParams["xtick.labelsize"])]


def _row(fig, groups, x, top, gap):
    """Groups of pieces side by side from x, centred on the tallest, whose top is at `top`."""
    boxes = [_box(fig, g) for g in groups]
    tall = max(b[3] - b[1] for b in boxes)
    cy, cx = top - tall / 2, x
    for g in groups:
        b = _to(fig, g, x=cx, cy=cy)
        cx = b[2] + gap


def _column(fig, groups, x, top, gap):
    """Groups of pieces one under the other from `top` down, each starting at x."""
    ty = top
    for g in groups:
        b = _to(fig, g, x=x, top=ty)
        ty = b[1] - gap


def _draw(fig, keys, rotate, arrangement):
    """All keys in one block (pieces moved later). Returns its pieces."""
    main, notes = [], []
    for k in keys:
        if isinstance(k, SizeKey):
            main.append(_draw_size(fig, k, rotate))
        elif isinstance(k, ColorKey):
            main.append(_draw_color(fig, k, rotate))
        elif isinstance(k, NoteKey):
            notes.append(_draw_note(fig, k))
        else:
            raise TypeError(f"not a key: {k!r}")
    if main:
        (_column if arrangement == "stacked" else _row)(fig, main, 0.0, 0.0, KEY_GAP_MM)
    block = [a for g in main for a in g]
    if notes:
        _column(fig, [block] + notes if block else notes, 0.0, 0.0, KEY_GAP_MM * 0.6)
    return block + [a for g in notes for a in g]


# ---------------------------------------------------------------- the corner

def _apart(rect, poly):
    """True when the box `rect` (4 corners) and the convex `poly` (4 corners) do not overlap (separating axes)."""
    axes = [(1.0, 0.0), (0.0, 1.0)]
    for i in range(len(poly)):
        ex, ey = poly[(i + 1) % len(poly)] - poly[i]
        axes.append((-ey, ex))
    for a in axes:
        p, q = rect @ a, poly @ a
        if p.max() <= q.min() or q.max() <= p.min():
            return True
    return False


def overlaps(box, shapes, gap=0.0):
    """Whether the box (x0, y0, x1, y1) mm, grown by `gap` on each side, overlaps any of `shapes` (corner arrays,
    obstacles_mm(..., shapes=True))."""
    if not len(shapes):
        return False
    x0, y0, x1, y1 = box[0] - gap, box[1] - gap, box[2] + gap, box[3] + gap
    arr = np.asarray(shapes, dtype=float)
    lo, hi = arr.min(axis=1), arr.max(axis=1)
    near = np.nonzero((lo[:, 0] < x1) & (hi[:, 0] > x0) & (lo[:, 1] < y1) & (hi[:, 1] > y0))[0]
    rect = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]])
    return any(not _apart(rect, arr[i]) for i in near)


def corner_mm(fig, corner_of, obstacles=None):
    """The corner box (x0, y0, x1, y1) mm: from the lower-left of what is drawn to the lower-left of `corner_of`
    (an axes, or a point (x, y) in mm)."""
    obs = obstacles_mm(fig) if obstacles is None else obstacles
    edge = _union(obs) or (0.0, 0.0) + _size_mm(fig)
    if hasattr(corner_of, "get_position"):
        W, H = _size_mm(fig)
        p = corner_of.get_position()
        cx, cy = p.x0 * W, p.y0 * H
    else:
        cx, cy = corner_of
    return (max(edge[0], 0.0), max(edge[1], 0.0), float(cx), float(cy))


def place(fig, keys, corner_of, rotate=None, gap=GAP_MM, why=None):
    """Draw `keys` (SizeKey, ColorKey, NoteKey) in the empty lower-left corner of `fig`: left of and below
    `corner_of` (the plot's main axes, or a point in mm), at the left edge of what is drawn, as low as they fit,
    `gap` mm clear of everything else. Arrangements tried in turn (rotate 0, then 90, unless `rotate` is given):
    stacked, then side by side. Returns None (nothing added) when none fits, else {rotate, arrangement, box_mm,
    corner_mm, artists}. why: a list that gets, when nothing fits, a line on the corner and the keys' sizes."""
    if rotate is not None and rotate not in ROTATIONS:
        raise UserFixableError(f"--legend-rotate takes 0 or 90, got {rotate!r}")
    shapes = obstacles_mm(fig, shapes=True)
    boxes = [(float(s[:, 0].min()), float(s[:, 1].min()), float(s[:, 0].max()), float(s[:, 1].max()))
             for s in shapes]
    cx0, cy0, cx1, cy1 = corner_mm(fig, corner_of, boxes)
    tries = [(0, "stacked"), (0, "side"), (90, "side"), (90, "stacked")]
    if rotate is not None:
        tries = [t for t in tries if t[0] == rotate]
    sizes = []
    for rot, arrangement in tries:
        pieces = _draw(fig, keys, rot, arrangement)
        b = _box(fig, pieces)
        w, h = b[2] - b[0], b[3] - b[1]
        sizes.append(f"{w:.0f} x {h:.0f} mm {'level' if rot == 0 else 'turned'} {arrangement}")
        # each piece (a legend, a title, a colour bar) is tested by its own box, so that a key may reach into the
        # free triangle beside a slanted name where the block's whole box would not
        parts = [_box(fig, [a]) for a in pieces]
        parts = [(p[0] - b[0], p[1] - b[1], p[2] - b[0], p[3] - b[1]) for p in parts if p is not None]
        spot = None
        if cx0 + w <= cx1 - gap:
            for y in np.arange(cy0, cy1 - gap - h + 1e-9, STEP_MM):
                if not any(overlaps((cx0 + p[0], y + p[1], cx0 + p[2], y + p[3]), shapes, gap) for p in parts):
                    spot = float(y)
                    break
        if spot is None:
            _remove(pieces)
            continue
        box = _to(fig, pieces, x=cx0, y=spot)
        return {"rotate": rot, "arrangement": arrangement, "box_mm": [round(v, 2) for v in box],
                "corner_mm": [round(v, 2) for v in (cx0, cy0, cx1, cy1)], "artists": pieces}
    if why is not None:
        slanted = any(abs(s[0, 1] - s[1, 1]) > 1e-6 and abs(s[0, 0] - s[1, 0]) > 1e-6 and b[0] < cx1 and b[3] > cy0
                      for s, b in zip(shapes, boxes))
        why.append(f"corner at most {cx1 - cx0:.0f} x {cy1 - cy0:.0f} mm"
                   + (", less where the slanted names reach into it" if slanted else "")
                   + f"; keys {', '.join(sizes)}")
    return None


def placed_info(placed):
    """The part of `place`'s result for a Record (no artists)."""
    return None if placed is None else {k: v for k, v in placed.items() if k != "artists"}
