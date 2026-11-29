"""Print additions of `cartoagent plot panel`: what a figure of maps needs at its printed size.

- FreeSpace: where text may go on a map (the pixels that show only the background), on a 0.2 mm grid;
- legend_inside: a legend drawn inside the map ("K name 77.7%" beside a 1.6 mm swatch): one column in empty space,
  or at a fixed corner or in a row along the top or bottom, with a box behind it and the number in the swatch;
- print_scale_bar: a 0.5 mm thick bar with its label beside it, in readable units ("2 mm" for 2000 µm);
- inset: a second, closer draw over a corner of the map, with its box marked on the map;
- frame_box / side_connectors: a box on a whole-section map and dashed lines from it to the image's left and
  right edges (they meet the neighbouring panels on the page);
- draw_strip: the letter-and-title strip of fixed height above a panel;
- tile_band_mm / draw_tile_title: the line of tile titles under the strip of a row of tiles that is one panel
  (`plot panel --one-letter`);
- roi_label_places / draw_roi_labels: the name of each ROI beside its outline (`plot panel --roi-labels`).

Everything is placed in millimetres from the top left corner of a panel (Canvas). The legend and scale-bar placement
is ported from miniagent use-cases/ficture2/fig3-pup-muscle/cloud/script/items/maps.py (FreeSpace, place_labels,
place_scalebar). The command and its options are in cartoagent/commands/plot.py.
"""

import logging
from pathlib import Path

import numpy as np

from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

PT = 25.4 / 72                        # mm per point
SWATCH_MM = 1.6                       # legend swatch (square)
SWATCH_GAP_MM = 0.6                   # swatch to its text
BAR_MM = 0.5                          # scale bar thickness
BAR_GAP_MM = 1.0                      # scale bar to its label
EDGE_MM = 1.2                         # scale bar to the edge of the map (lower-left / lower-right)
MARGIN_MM = 0.3                       # clear space kept around a box placed in empty space
LINE = 1.22                           # line height, in font sizes
ROW_GAP = 0.35                        # extra space between legend lines, in line heights
# share of drawn pixels allowed under a box: the three steps of the rule (the first box under 0.3 %, else 3 %, 5 %)
DRAWN_STEPS = (0.003, 0.03, 0.05)
STRIP_PT = {"label": 7.0, "letter": 14.0, "legend": 7.0, "scalebar": 7.0, "note": 6.0}   # --strip-mm defaults
INSIDE_PT = 5.0                       # legend inside the map
TITLE_AFTER_LETTER_MM = 1.2
TITLE_LEFT_MM = 0.3                   # title start when the strip has no letter
TITLE_BOTTOM_MM = 0.5                 # title bottom above the map
LETTER_TOP_MM = 0.1                   # letter top below the strip's top
TILE_PT = 7.0                         # tile titles under the strip (--one-letter; --text-pt tile=PT)
TILE_TOP_MM = 0.4                     # tile titles' top below the strip's bottom
CAP = 0.716                           # cap height of Arial / Liberation Sans, in font sizes
CORNERS = ("lower-left", "lower-right", "upper-left", "upper-right")
BAR_PLACES = ("black-space", "lower-left", "lower-right", "upper-left", "upper-right")
# --legend-inside-where: auto = the first empty place (the rule of place_free); a corner or a row is used as given
INSIDE_PLACES = ("auto", "upper-left", "upper-right", "lower-left", "lower-right", "top-row", "bottom-row")
INSIDE_CHIPS = ("square", "number")   # --legend-inside-chip
INSIDE_WEIGHTS = ("bold", "normal")   # --legend-inside-weight
COL_GAP_MM = 1.5                      # between two columns of a legend inside the map
CHIP_PAD_MM = 0.3                     # a number to the edge of its colour square (--legend-inside-chip number)
BOX_ALPHA, BOX_EDGE_PT, BOX_PAD_MM = 0.6, 0.3, 0.5    # --legend-inside-box defaults
BOX_SLACK_MM = 0.3                    # text is measured by its ink: it starts at its left bearing, so runs a little wider
BOX_KEYS = ("fill", "alpha", "edge", "edge-pt", "pad-mm")


def line_mm(size_pt):
    return LINE * size_pt * PT


def readable_length(um):
    """'200 µm', '2 mm' (1000 µm and above), '1.5 mm'."""
    um = float(um)
    if um >= 1000:
        return f"{um / 1000:g} mm"
    return f"{um:g} µm"


def is_light(color):
    """True when black text reads better than white on this colour."""
    from matplotlib.colors import to_rgb
    r, g, b = to_rgb(color)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.5


def drawn_mask(arr, background="black"):
    """Boolean (rows x cols): pixels of an RGBA image that show something other than the background colour
    (transparent pixels show the background)."""
    from matplotlib.colors import to_rgb
    a = np.asarray(arr)
    bg = (np.asarray(to_rgb(background)) * 255).round().astype(int)
    diff = np.abs(a[..., :3].astype(int) - bg).sum(-1) > 30
    if a.shape[-1] == 4:
        diff &= a[..., 3] > 8
    return diff


class FreeSpace:
    """Where a box may go on one map shown `w_mm` wide: the share of drawn pixels per cell of `cell_mm`, and the
    cells already taken by another box. Positions are mm from the map's top left corner."""

    def __init__(self, drawn, w_mm, cell_mm=0.2):
        drawn = np.asarray(drawn, bool)
        self.mm_per_px = w_mm / drawn.shape[1]
        step = max(1, int(round(cell_mm / self.mm_per_px)))
        self.cell = step * self.mm_per_px
        hh, ww = max(1, drawn.shape[0] // step), max(1, drawn.shape[1] // step)
        d = drawn[:hh * step, :ww * step]
        if d.shape != (hh * step, ww * step):                 # an image smaller than one cell
            d = np.zeros((hh * step, ww * step), bool)
            d[:drawn.shape[0], :drawn.shape[1]] = drawn[:hh * step, :ww * step]
        self.grid = d.reshape(hh, step, ww, step).mean((1, 3))
        self.taken = np.zeros(self.grid.shape, bool)
        self.w_mm, self.h_mm = ww * self.cell, hh * self.cell

    @staticmethod
    def _sums(a, ch, cw):
        ii = np.pad(np.asarray(a, float).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
        return ii[ch:, cw:] - ii[:-ch, cw:] - ii[ch:, :-cw] + ii[:-ch, :-cw]

    def _cells(self, w_mm, h_mm, margin):
        return (int(np.ceil((w_mm + 2 * margin) / self.cell - 1e-9)),
                int(np.ceil((h_mm + 2 * margin) / self.cell - 1e-9)))

    def find(self, w_mm, h_mm, max_drawn=0.0, margin=MARGIN_MM, region=None, from_bottom=False):
        """(x, y) mm of a free w x h box with at most `max_drawn` of it over drawn pixels (0: none at all), or
        None. The top-most one, then the left-most (from_bottom: the lowest one). region = (x0, y0, x1, y1) mm
        the box and its margin must lie in."""
        cw, ch = self._cells(w_mm, h_mm, margin)
        H, W = self.grid.shape
        if ch > H or cw > W:
            return None
        occ = self._sums(self.grid, ch, cw) / (ch * cw)
        ok = ((occ <= 1e-12) if max_drawn <= 0 else (occ < max_drawn)) & (self._sums(self.taken, ch, cw) == 0)
        if region is not None:
            x0, y0, x1, y1 = region
            rr, cc = np.mgrid[0:ok.shape[0], 0:ok.shape[1]]
            ok &= (cc * self.cell >= x0 - 1e-9) & (rr * self.cell >= y0 - 1e-9) \
                & ((cc + cw) * self.cell <= x1 + 1e-9) & ((rr + ch) * self.cell <= y1 + 1e-9)
        if not ok.any():
            return None
        if from_bottom:
            r = int(np.flatnonzero(ok.any(1))[-1])
            c = int(np.argmax(ok[r]))
        else:
            r, c = (int(v) for v in np.unravel_index(np.argmax(ok), ok.shape))
        return (c * self.cell + margin, r * self.cell + margin)

    def least(self, w_mm, h_mm, margin=MARGIN_MM):
        """(x, y) mm of the box with the fewest drawn pixels under it among those no other box has taken (any
        box when all are taken); None when the box is larger than the map."""
        cw, ch = self._cells(w_mm, h_mm, margin)
        H, W = self.grid.shape
        if ch > H or cw > W:
            return None
        occ = self._sums(self.grid, ch, cw) / (ch * cw)
        free = self._sums(self.taken, ch, cw) == 0
        if free.any():
            occ = np.where(free, occ, np.inf)
        r, c = (int(v) for v in np.unravel_index(np.argmin(occ), occ.shape))
        return (c * self.cell + margin, r * self.cell + margin)

    def take(self, x, y, w, h, margin=MARGIN_MM):
        c0, r0 = int(np.floor((x - margin) / self.cell + 1e-9)), int(np.floor((y - margin) / self.cell + 1e-9))
        c1, r1 = int(np.ceil((x + w + margin) / self.cell - 1e-9)), int(np.ceil((y + h + margin) / self.cell - 1e-9))
        self.taken[max(0, r0):max(0, r1), max(0, c0):max(0, c1)] = True

    def is_taken(self, x, y, w, h):
        """True when the box lies on cells another box (the inset, the legend) has taken."""
        c0, r0 = max(0, int(np.floor(x / self.cell + 1e-9))), max(0, int(np.floor(y / self.cell + 1e-9)))
        c1, r1 = int(np.ceil((x + w) / self.cell - 1e-9)), int(np.ceil((y + h) / self.cell - 1e-9))
        return bool(self.taken[r0:max(r0, r1), c0:max(c0, c1)].any())

    def under(self, x, y, w, h):
        """Share of drawn pixels under a box (0 for a box outside the map)."""
        c0, r0 = max(0, int(np.floor(x / self.cell + 1e-9))), max(0, int(np.floor(y / self.cell + 1e-9)))
        c1, r1 = int(np.ceil((x + w) / self.cell - 1e-9)), int(np.ceil((y + h) / self.cell - 1e-9))
        part = self.grid[r0:r1, c0:c1]
        return float(part.mean()) if part.size else 0.0


def place_free(fs, w, h, prefer_left_of=None, row_mm=None, from_bottom=False):
    """((x, y), allowed share of drawn pixels) of a w x h mm box by the rule: the first box with under 0.3 % of
    drawn pixels under it, else under 3 %, else under 5 %. Top-most first (from_bottom: lowest first); among
    boxes of one row (`row_mm` high) a box that lies left of `prefer_left_of` mm wins. (None, None) when no box
    fits at 5 %."""
    for step in DRAWN_STEPS:
        best = fs.find(w, h, max_drawn=step, from_bottom=from_bottom)
        if best is None:
            continue
        if prefer_left_of is not None:
            left = fs.find(w, h, max_drawn=step, region=(0.0, 0.0, prefer_left_of, 1e9), from_bottom=from_bottom)
            if left is not None and round(left[1] / (row_mm or 1.0)) == round(best[1] / (row_mm or 1.0)):
                best = left
        return best, step
    return None, None


class Canvas:
    """Draw on a panel's axes in mm from its top left corner (the axes are w x h mm)."""

    def __init__(self, ax, w_mm, h_mm, family=None):
        self.ax, self.w, self.h, self.family = ax, float(w_mm), float(h_mm), family

    def xy(self, x, y):
        return (x / self.w, 1.0 - y / self.h)

    def rect(self, x, y, w, h, **kw):
        from matplotlib.patches import Rectangle
        kw.setdefault("zorder", 20)
        p = Rectangle((x / self.w, 1.0 - (y + h) / self.h), w / self.w, h / self.h, transform=self.ax.transAxes,
                      clip_on=False, **kw)
        self.ax.add_patch(p)
        return p

    def polygon(self, pts, **kw):
        from matplotlib.patches import Polygon
        kw.setdefault("zorder", 20)
        p = Polygon([self.xy(x, y) for x, y in pts], closed=True, transform=self.ax.transAxes, **kw)
        self.ax.add_patch(p)
        return p

    def line(self, p0, p1, **kw):
        from matplotlib.lines import Line2D
        kw.setdefault("zorder", 20)
        (x0, y0), (x1, y1) = self.xy(*p0), self.xy(*p1)
        ln = Line2D([x0, x1], [y0, y1], transform=self.ax.transAxes, **kw)
        self.ax.add_line(ln)
        return ln

    def text(self, x, y, s, **kw):
        """Text with its baseline at y mm (va can be given)."""
        kw.setdefault("zorder", 21)
        kw.setdefault("va", "baseline")
        fx, fy = self.xy(x, y)
        return self.ax.text(fx, fy, s, transform=self.ax.transAxes, **kw)

    def text_mm(self, s, size, weight="normal"):
        from cartoagent import figures as F
        return F.text_mm(s, size, weight=weight, family=self.family)


# ---------------------------------------------------------------- legend inside the map

def parse_legend_inside(spec):
    """'LAYER:K,K' or 'LAYER:COLORS.tsv:K,K' -> (layer, colour table path or None, [K])."""
    parts = str(spec).split(":")
    if len(parts) < 2 or not parts[0] or not parts[-1]:
        raise UserFixableError(f"--legend-inside needs LAYER:K,K (or LAYER:COLORS.tsv:K,K), got '{spec}'")
    try:
        ks = [int(k) for k in parts[-1].split(",") if k.strip()]
    except ValueError:
        raise UserFixableError(f"--legend-inside '{spec}': the last part is the comma list of label numbers "
                               "(K), e.g. t12-f48:3,7,12") from None
    if not ks:
        raise UserFixableError(f"--legend-inside '{spec}' names no label")
    return parts[0], (":".join(parts[1:-1]) or None), ks


def read_shares(spec):
    """--legend-shares COMPOSITION.tsv[:ROI] -> ({(layer, K): fraction}, ROI used or None, path). The table is
    a `cartoagent composition` table (roi layer K fraction ...); with several ROIs in it the ROI must be named."""
    import pandas as pd
    path, roi = str(spec), None
    if not Path(path).is_file() and ":" in path:
        path, roi = path.rsplit(":", 1)
    if not Path(path).is_file():
        raise UserFixableError(f"--legend-shares: no such table: {path}")
    t = pd.read_csv(path, sep="\t")
    need = [c for c in ("layer", "K", "fraction") if c not in t.columns]
    if need:
        raise UserFixableError(f"--legend-shares {path}: column(s) {', '.join(need)} missing; give the "
                               "<out>.composition.tsv of `cartoagent composition`")
    if "roi" in t.columns:
        t["roi"] = t["roi"].astype(str)
        bare = t["roi"]
        if "sample" in t.columns and t["sample"].nunique() > 1:      # several Samples: 'sample/roi', as in plots
            t["roi"] = t["sample"].astype(str) + "/" + bare
            if roi is not None and roi not in set(t["roi"]) and t.loc[bare == roi, "roi"].nunique() == 1:
                roi = t.loc[bare == roi, "roi"].iloc[0]              # a bare name that one Sample holds
        rois = list(dict.fromkeys(t["roi"].astype(str)))
        if roi is not None:
            if roi not in rois:
                raise UserFixableError(f"--legend-shares: no ROI '{roi}' in {path} (it holds: {', '.join(rois)})")
            t = t[t["roi"].astype(str) == roi]
        elif len(rois) > 1:
            raise UserFixableError(f"--legend-shares {path} holds several ROIs ({', '.join(rois)}): name one, "
                                   f"as {path}:{rois[0]}")
        else:
            roi = rois[0] if rois else None
    elif roi is not None:
        raise UserFixableError(f"--legend-shares: {path} has no roi column, so ':{roi}' cannot pick one")
    t = t.dropna(subset=["K", "fraction"])
    if t.duplicated(["layer", "K"]).any():
        raise UserFixableError(f"--legend-shares {path}: a label has several rows" + (f" in ROI {roi}" if roi else "")
                               + "; give a composition table of one Sample and one ROI")
    return {(str(la), int(k)): float(f) for la, k, f in zip(t["layer"], t["K"], t["fraction"])}, roi, path


def inside_label(k, name, mode="K:name", share=None):
    """'K name 77.7%': the label by --label-mode (K, name, or both with a space), then the share in percent to
    one decimal."""
    k = str(int(k))
    name = None if name is None or str(name) in ("", "nan", k) else str(name)
    if mode == "K" or not name:
        lab = k
    elif mode == "name":
        lab = name
    else:
        lab = f"{k} {name}"
    return lab if share is None else f"{lab} {100 * share:.1f}%"


def parse_inside_box(value):
    """--legend-inside-box VALUE -> None (not given: a box only where the legend covers the map), False ('off')
    or {fill, alpha, edge, edge_pt, pad_mm} ('on', or a comma list such as 'fill=#000000,alpha=0.6,edge=#ffffff,
    edge-pt=0.3,pad-mm=0.5'; a part left out keeps its default: fill and edge None = the background colour and the
    text colour)."""
    from matplotlib.colors import is_color_like, to_hex
    if value is None:
        return None
    text = str(value).strip()
    if text.lower() in ("off", "none", "no", "false"):
        return False
    box = {"fill": None, "alpha": BOX_ALPHA, "edge": None, "edge_pt": BOX_EDGE_PT, "pad_mm": BOX_PAD_MM}
    if text.lower() in ("", "on", "yes", "true"):
        return box
    usage = (f"--legend-inside-box takes on, off, or a comma list of {', '.join(k + '=VALUE' for k in BOX_KEYS)} "
             "(e.g. fill=#000000,alpha=0.6,edge=#ffffff,edge-pt=0.3,pad-mm=0.5)")
    for part in text.split(","):
        key, eq, val = (v.strip() for v in part.partition("="))
        key = key.lower().replace("_", "-")
        if not eq or key not in BOX_KEYS or not val:
            raise UserFixableError(f"{usage}; got '{part.strip()}'")
        if key in ("fill", "edge"):
            if key == "edge" and val.lower() == "none":
                box["edge"] = "none"
                continue
            if not is_color_like(val):
                raise UserFixableError(f"--legend-inside-box {key}={val}: not a colour; give a hex colour such as "
                                       "#000000" + (", or none for no edge line" if key == "edge" else ""))
            box[key] = to_hex(val)
            continue
        try:
            num = float(val)
        except ValueError:
            raise UserFixableError(f"--legend-inside-box {key}={val}: not a number. {usage}") from None
        if key == "alpha" and not 0 <= num <= 1:
            raise UserFixableError("--legend-inside-box alpha is between 0 (clear) and 1 (solid)")
        if not 0 <= num < float("inf"):
            raise UserFixableError(f"--legend-inside-box {key} must be 0 or above")
        box[key.replace("-", "_")] = num
    return box


def parse_inside_offset(value):
    """--legend-inside-offset-mm 'DX,DY' -> (dx, dy) mm from the two edges of the chosen corner, or None."""
    if value is None:
        return None
    try:
        dx, dy = (float(v) for v in str(value).split(","))
    except ValueError:
        raise UserFixableError(f"--legend-inside-offset-mm takes two numbers DX,DY in mm (the space between the "
                               f"legend and the side edge, then the top or bottom edge), e.g. 1.2,1.2; got "
                               f"'{value}'") from None
    if not (0 <= dx < float("inf") and 0 <= dy < float("inf")):
        raise UserFixableError("--legend-inside-offset-mm: both numbers must be 0 or above (they are measured from "
                               "the edges of the map inwards)")
    return dx, dy


def _inside_grid(widths, ncol, by_row, room=None):
    """(ncol, nrow, [(row, col) per entry], [column width]) of a legend of entries `widths` mm wide. by_row: the
    entries run along the rows (a row legend), else down the columns. Without ncol a row legend takes as many
    columns as fit in `room` mm (all in one row when they fit), any other legend one column."""
    n = len(widths)

    def lay(c):
        nrow = -(-n // c)
        cells = [(i // c, i % c) if by_row else (i % nrow, i // nrow) for i in range(n)]
        used = max(col for _, col in cells) + 1
        cw = [max(w for w, (_, col) in zip(widths, cells) if col == j) for j in range(used)]
        return used, nrow, cells, cw
    if ncol:
        return lay(min(int(ncol), n))
    if not by_row:
        return lay(1)
    for c in range(n, 0, -1):
        out = lay(c)
        if c == 1 or room is None or sum(out[3]) + (out[0] - 1) * COL_GAP_MM <= room + 1e-9:
            return out


def legend_inside(cv, fs, entries, size_pt=INSIDE_PT, color="white", where="auto", ncol=None, box=None,
                  chip="square", weight="bold", offset=None, background="black"):
    """A legend of (label, colour[, label number]) entries inside the map `fs` describes, drawn on canvas `cv`.

    where: 'auto' = in the empty space of the map (place_free: the first box under 0.3 % drawn, else 3 %, 5 %,
    else where the fewest pixels are drawn); a corner ('lower-right' ...) or 'top-row' / 'bottom-row' = at that
    place whatever is drawn there, `offset` (dx, dy) mm from the edges (default EDGE_MM, as the scale bar).
    ncol: columns (default 1; a row legend: all entries in one row, wrapped when wider than the map).
    box: None = a box behind the legend only where it covers the map (a fixed place with over 0.3 % drawn under
    it; 'auto' with no place under 5 %), False = never, a dict of parse_inside_box = always.
    chip: 'square' (a 1.6 mm colour square) or 'number' (the label number inside a larger colour square, white
    or black by the colour's lightness). weight: of the label text.
    Returns {x_mm, y_mm, w_mm, h_mm (the entries), drawn_fraction_under, allowed_drawn_fraction, where, ncol,
    nrow, chip, weight, box (the box drawn or None), box_by_rule, box_mm [x, y, w, h] (the box, or the entries
    and the space kept around them), offset_mm, chips_mm [x, y, side] of each entry's colour square}; the box is
    marked as taken."""
    from matplotlib.colors import to_hex, to_rgba
    ll = line_mm(size_pt)
    n = len(entries)
    labs = [e[0] for e in entries]
    tws = [cv.text_mm(lab, size_pt, weight=weight) if lab else 0.0 for lab in labs]
    if chip == "number":
        nums = [str(e[2]) for e in entries]
        cap = CAP * size_pt * PT
        side = max([SWATCH_MM, cap + 2 * CHIP_PAD_MM]
                   + [cv.text_mm(s, size_pt, weight="bold") + 2 * CHIP_PAD_MM for s in nums])
        rh = max(ll, side)
    else:
        side, rh = SWATCH_MM, ll
    widths = [(tw + side + SWATCH_GAP_MM) if lab else side for tw, lab in zip(tws, labs)]
    fixed = where != "auto"
    by_row = where in ("top-row", "bottom-row")
    pad = 0.0 if box is False else (box["pad_mm"] if box else BOX_PAD_MM)
    ox, oy = offset if offset is not None else (EDGE_MM, EDGE_MM)
    used, nrow, cells, cw = _inside_grid(widths, ncol, by_row, room=cv.w - 2 * ox - 2 * pad - BOX_SLACK_MM)
    w = sum(cw) + (used - 1) * COL_GAP_MM if used > 1 else cw[0]
    h = nrow * rh + (nrow - 1) * ROW_GAP * ll
    if w > cv.w - 2 * MARGIN_MM:
        log.warning("legend inside the map: the widest line is %.1f mm, the map %.1f mm; shorten the names "
                    "(--label-mode K) or widen the panel", w, cv.w)
    step, by_rule = None, False
    if fixed:
        bw, bh = w + BOX_SLACK_MM + 2 * pad, h + 2 * pad
        bx = cv.w - ox - bw if where.endswith("right") else ox
        by = cv.h - oy - bh if where.startswith(("lower", "bottom")) else oy
        x, y = bx + pad, by + pad
        if fs.is_taken(bx, by, bw, bh):
            log.warning("the legend inside the map at the %s lies on the inset: give another "
                        "--legend-inside-where", where.replace("-", " "))
        if box is None and fs.under(bx, by, bw, bh) > DRAWN_STEPS[0]:
            box, by_rule = parse_inside_box("on"), True
    elif box:                             # a box was asked for: the place is looked for with its padding
        pos, step = place_free(fs, w + BOX_SLACK_MM + 2 * pad, h + 2 * pad, prefer_left_of=0.55 * cv.w, row_mm=ll)
        if pos is None:
            pos = fs.least(w + BOX_SLACK_MM + 2 * pad, h + 2 * pad) or (MARGIN_MM, MARGIN_MM)
            log.warning("legend inside the map: no place with under 5 %% drawn pixels; it lies in its box over "
                        "the map where the fewest pixels are drawn (%.1f %% under it)",
                        100 * fs.under(pos[0], pos[1], w + BOX_SLACK_MM + 2 * pad, h + 2 * pad))
        (bx, by), bw, bh = pos, w + BOX_SLACK_MM + 2 * pad, h + 2 * pad
        x, y = bx + pad, by + pad
    else:
        pos, step = place_free(fs, w, h, prefer_left_of=0.55 * cv.w, row_mm=ll)
        if pos is None and box is None:   # over the map: in a box, so that it can be read
            box, by_rule = parse_inside_box("on"), True
            pad = box["pad_mm"]
            bw, bh = w + BOX_SLACK_MM + 2 * pad, h + 2 * pad
            bx, by = fs.least(bw, bh) or (MARGIN_MM, MARGIN_MM)
            x, y = bx + pad, by + pad
            log.warning("legend inside the map: no place with under 5 %% drawn pixels; it lies over the map where "
                        "the fewest pixels are drawn (%.1f %% under it), in a box so that it can be read "
                        "(--legend-inside-box off: no box). Give --legend-inside-where a corner to fix its place, "
                        "or use --legend for a legend below instead", 100 * fs.under(bx, by, bw, bh))
        else:
            if pos is None:
                pos = fs.least(w, h) or (MARGIN_MM, MARGIN_MM)
                log.warning("legend inside the map: no place with under 5 %% drawn pixels; it lies over the map "
                            "where the fewest pixels are drawn (%.1f %% under it). Use --legend for a legend below "
                            "instead", 100 * fs.under(pos[0], pos[1], w, h))
            x, y = pos
            bx, by, bw, bh = x, y, w, h
    shown = None
    if box:
        fill = box["fill"] or to_hex(background)
        color = "black" if is_light(fill) else "white"
        edge = box["edge"] or to_hex(color)
        cv.rect(bx, by, bw, bh, fc=to_rgba(fill, box["alpha"]), ec=edge, lw=box["edge_pt"] if edge != "none" else 0,
                zorder=19.5)
        shown = {"fill": fill, "alpha": box["alpha"], "edge": edge, "edge_pt": box["edge_pt"],
                 "pad_mm": box["pad_mm"]}
    xs, ys = [x], [y]
    for j in range(1, used):
        xs.append(xs[-1] + cw[j - 1] + COL_GAP_MM)
    for _ in range(1, nrow):
        ys.append(ys[-1] + rh + ROW_GAP * ll)
    chips = []
    for e, (r, c) in zip(entries, cells):
        lab, hexcol = e[0], e[1]
        ex, ey = xs[c], ys[r]
        chips.append([round(ex, 3), round(ey + ((rh - side) / 2 if chip == "number" else 0.5 * ll - SWATCH_MM / 2 + 0.15), 3),
                      round(side, 3)])
        if chip == "number":
            base = ey + rh / 2 + CAP * size_pt * PT / 2
            cv.rect(ex, ey + (rh - side) / 2, side, side, fc=hexcol, ec="#9a9a9a", lw=0.3)
            cv.text(ex + side / 2, base, str(e[2]), fontsize=size_pt, fontweight="bold", ha="center",
                    color="black" if is_light(hexcol) else "white")
            if lab:
                cv.text(ex + side + SWATCH_GAP_MM, base, lab, fontsize=size_pt, fontweight=weight, color=color)
            continue
        cv.rect(ex, ey + 0.5 * ll - SWATCH_MM / 2 + 0.15, SWATCH_MM, SWATCH_MM, fc=hexcol, ec="#9a9a9a", lw=0.3)
        cv.text(ex + SWATCH_MM + SWATCH_GAP_MM, ey + 0.78 * ll, lab, fontsize=size_pt, fontweight=weight,
                color=color)
    if box or fixed:
        under = fs.under(bx, by, bw, bh)
        fs.take(bx, by, bw, bh)
    else:
        under = fs.under(x, y, w, h)
        fs.take(x, y, w, h)
    return {"x_mm": round(x, 2), "y_mm": round(y, 2), "w_mm": round(w, 2), "h_mm": round(h, 2),
            "drawn_fraction_under": round(under, 5), "allowed_drawn_fraction": step,
            "where": where, "ncol": used, "nrow": nrow, "chip": chip, "weight": weight, "box": shown,
            "box_by_rule": by_rule, "box_mm": [round(v, 3) for v in (bx, by, bw, bh)],
            "offset_mm": [ox, oy] if fixed else None, "chips_mm": chips}


# ---------------------------------------------------------------- scale bar in print units

def bar_corner(where, w, h, cv_w, cv_h):
    """(x, y) mm of a w x h box EDGE_MM from the two edges of a corner of a map cv_w x cv_h mm: the same place on
    every map of that size."""
    return (EDGE_MM if where.endswith("left") else cv_w - EDGE_MM - w,
            EDGE_MM if where.startswith("upper") else cv_h - EDGE_MM - h)


def other_corners(where):
    """The other three corners, nearest first: across (the same height), then above or below, then opposite."""
    v, hz = where.split("-")
    v2, h2 = ("upper" if v == "lower" else "lower"), ("left" if hz == "right" else "right")
    return [f"{v}-{h2}", f"{v2}-{hz}", f"{v2}-{h2}"]


def print_scale_bar(cv, um, um_per_mm, size_pt, where="lower-right", label=None, color="white", fs=None,
                    suffix=None, move=False):
    """A 0.5 mm thick bar of `um` µm with its label beside it on canvas `cv` (the map shows `um_per_mm` µm per
    mm). where: a corner, EDGE_MM from its two edges ('lower-left', 'upper-left': label right of the bar;
    'lower-right', 'upper-right': label left of it), or 'black-space' (the lowest empty place of `fs`, label
    right of the bar; lower-right when there is none). move: when the corner is taken (by the legend inside the
    map, placed at a fixed corner), the bar goes to the nearest free corner (said in the log; `moved_from` in the
    record). Returns the record."""
    text = label if label is not None else readable_length(um) + (f", {suffix}" if suffix else "")
    blen = um / um_per_mm
    tw = cv.text_mm(text, size_pt) if text else 0.0
    w = blen + (BAR_GAP_MM + tw if text else 0.0)
    h = line_mm(size_pt)
    if w > cv.w - 2 * MARGIN_MM:
        raise UserFixableError(f"--scale-bar {um:g}: the bar and its label are {w:.1f} mm wide, the image "
                               f"{cv.w:.1f} mm; give a shorter bar")
    placed, step = where, None
    if where == "black-space":
        pos, step = place_free(fs, w, h, from_bottom=True) if fs is not None else (None, None)
        if pos is None:
            log.warning("--scale-bar-where black-space: no empty place for the bar; it goes to the lower right")
            placed = "lower-right"
    moved_from = None
    if placed != "black-space":
        pos = bar_corner(placed, w, h, cv.w, cv.h)
        if move and fs is not None and fs.is_taken(pos[0], pos[1], w, h):
            for other in other_corners(placed):
                q = bar_corner(other, w, h, cv.w, cv.h)
                if not fs.is_taken(q[0], q[1], w, h):
                    log.info("the scale bar goes to the %s: the legend inside the map is at the %s",
                             other.replace("-", " "), placed.replace("-", " "))
                    moved_from, placed, pos = placed, other, q
                    break
        if fs is not None and fs.is_taken(pos[0], pos[1], w, h):
            log.warning("the scale bar at the %s lies on the inset or on the legend inside the map: give another "
                        "--scale-bar-where (black-space keeps clear of both)", placed.replace("-", " "))
    x, y = pos
    bar_x = x + (tw + BAR_GAP_MM if (placed.endswith("right") and text) else 0.0)
    cv.rect(bar_x, y + 0.55 * h, blen, BAR_MM, fc=color, ec="none", lw=0)
    if text:
        tx = x if placed.endswith("right") else x + blen + BAR_GAP_MM
        cv.text(tx, y + 0.8 * h, text, fontsize=size_pt, color=color, ha="left")
    rec = {"um": float(um), "label": text, "where": placed, "x_mm": round(x, 2), "y_mm": round(y, 2),
           "w_mm": round(w, 2), "h_mm": round(h, 2), "bar_mm": [round(blen, 3), BAR_MM], "pt": size_pt}
    if moved_from:
        rec["moved_from"] = moved_from
    if fs is not None:
        rec["drawn_fraction_under"] = round(fs.under(x, y, w, h), 5)
        if step is not None:
            rec["allowed_drawn_fraction"] = step
        fs.take(x, y, w, h)
    return rec


# ---------------------------------------------------------------- boxes, connectors, inset

def to_panel_mm(corners_px, size_px, w_mm, h_mm):
    """Pixel corners (u, v) of an image shown w x h mm -> mm from its top left corner."""
    return [[u / size_px[0] * w_mm, v / size_px[1] * h_mm] for u, v in corners_px]


def frame_box(cv, corners_mm, lw=0.6, color="white"):
    """A solid outline through the corners (mm)."""
    cv.polygon(corners_mm, fill=False, ec=color, lw=lw, joinstyle="miter")


def _dashes(lw, on=3.0, off=2.0):
    # matplotlib scales a dash pattern by the line width: divide, so both lines get the same 3 pt / 2 pt dashes
    return (0, (on / lw, off / lw))


def side_connectors(cv, corners_mm):
    """Dashed lines (black 1.4 pt under white 0.6 pt) from the box's two left corners to the image's left edge,
    at the heights of the image's top and bottom, and the same on the right. Returns [[from, to], ...] in mm:
    upper left, lower left, upper right, lower right."""
    pts = sorted(([float(x), float(y)] for x, y in corners_mm), key=lambda p: p[0])
    out = []
    for pair, edge in ((pts[:2], 0.0), (pts[2:], cv.w)):
        upper, lower = sorted(pair, key=lambda p: p[1])
        for corner, y in ((upper, 0.0), (lower, cv.h)):
            for lw, col in ((1.4, "black"), (0.6, "white")):
                # drawn from the edge inwards, so that a dash (not a gap) lies at the image's edge
                cv.line((edge, y), corner, color=col, lw=lw, ls=_dashes(lw), dash_capstyle="butt",
                        clip_on=True)
            out.append([[round(corner[0], 3), round(corner[1], 3)], [round(edge, 3), round(y, 3)]])
    return out


def inset_rect(pos, frac, aspect, w_mm, h_mm):
    """(x, y, w, h) mm of an inset `frac` of the panel width wide in a corner of a w x h mm panel; aspect =
    inset height / width."""
    if pos not in CORNERS:
        raise UserFixableError(f"--inset-pos takes one of {', '.join(CORNERS)}, got '{pos}'")
    if not 0 < frac <= 1:
        raise UserFixableError("--inset-frac is the inset's width as a fraction of the panel's (above 0, at most 1)")
    iw = frac * w_mm
    ih = iw * aspect
    if ih > h_mm + 1e-6:
        raise UserFixableError(f"--inset-frac {frac:g}: the inset would be {ih:.1f} mm high, taller than its "
                               f"panel ({h_mm:.1f} mm); give a smaller fraction")
    return (0.0 if "left" in pos else w_mm - iw, 0.0 if "upper" in pos else h_mm - ih, iw, ih)


def draw_inset(fig, ax, cv, arr, rect, dpi=300, background="black", border_pt=0.8):
    """The inset image over the panel's axes at rect (mm from the panel's top left corner), with a white border.
    Returns (inset axes, its Canvas)."""
    x, y, iw, ih = rect
    box = ax.get_position()
    fx, fy = box.width / cv.w, box.height / cv.h
    iax = fig.add_axes([box.x0 + x * fx, box.y1 - (y + ih) * fy, iw * fx, ih * fy], zorder=ax.get_zorder() + 5)
    iax.set_facecolor(background)
    smooth = arr.shape[1] > 2 * iw / 25.4 * dpi
    iax.imshow(arr, extent=(0, arr.shape[1], arr.shape[0], 0), interpolation="antialiased" if smooth else "nearest")
    iax.set_xlim(0, arr.shape[1])
    iax.set_ylim(arr.shape[0], 0)
    iax.set_aspect("auto")
    iax.set_xticks([])
    iax.set_yticks([])
    for sp in iax.spines.values():
        sp.set_visible(True)
        sp.set_edgecolor("white")
        sp.set_linewidth(border_pt)
        sp.set_zorder(30)
    return iax, Canvas(iax, iw, ih, family=cv.family)


# ---------------------------------------------------------------- letter-and-title strip

def strip_title(text):
    """A title as typed on a command line: the two characters backslash-n become a line break."""
    return str(text).replace("\\n", "\n").strip()


def draw_strip(fig, x_mm, bottom_mm, w_mm, strip_mm, letter, title, pt, W, H, family=None, title_gap_mm=None):
    """The strip above a panel whose top left corner is (x_mm, bottom_mm) in mm from the figure's lower left
    corner (W x H mm): the letter in bold at the strip's top left, the title in bold with its bottom 0.5 mm above
    the panel, starting title_gap_mm right of the letter (`plot panel --title-gap-mm`; default 1.2 mm) or, without
    a letter, 0.3 mm from the left (the gap does not apply then). Returns the record."""
    from cartoagent import figures as F
    gap = TITLE_AFTER_LETTER_MM if title_gap_mm is None else float(title_gap_mm)
    rec = {"strip_mm": float(strip_mm), "letter": letter, "title": title or None}
    tx = x_mm + TITLE_LEFT_MM
    if letter:
        cap = CAP * pt["letter"] * PT
        if cap + LETTER_TOP_MM > strip_mm:
            log.warning("--strip-mm %g is lower than a %g pt letter (%.1f mm): the letter runs over the image",
                        strip_mm, pt["letter"], cap)
        fig.text(x_mm / W, (bottom_mm + strip_mm - LETTER_TOP_MM - cap) / H, letter, ha="left", va="baseline",
                 fontweight="bold", fontsize=pt["letter"])
        tx = x_mm + F.text_mm(letter, pt["letter"], weight="bold", family=family) + gap
    if title:
        lines = title.split("\n")
        widest = max(F.text_mm(s, pt["label"], weight="bold", family=family) for s in lines if s) if any(lines) \
            else 0.0
        if tx - x_mm + widest > w_mm + 0.05:
            log.warning("the title '%s' is %.1f mm wide beside its letter, the panel %.1f mm: break it with \\n "
                        "or shorten it", title.replace("\n", " / "), tx - x_mm + widest, w_mm)
        need = TITLE_BOTTOM_MM + len(lines) * 1.05 * pt["label"] * PT
        if need > strip_mm + 0.3:
            log.warning("the title '%s' needs about %.1f mm, the strip is %g mm high (--strip-mm)",
                        title.replace("\n", " / "), need, strip_mm)
        fig.text(tx / W, (bottom_mm + TITLE_BOTTOM_MM) / H, title, ha="left", va="bottom", fontweight="bold",
                 fontsize=pt["label"], linespacing=1.05)
        rec["title_x_mm"] = round(tx - x_mm, 3)
    return rec


# ---------------------------------------------------------------- tile titles (a row of tiles that is one panel)

def tile_band_mm(titles, size_pt):
    """Height in mm of the line of tile titles under the strip (`plot panel --one-letter`): the tallest title,
    0.5 mm clear of the tile below and TILE_TOP_MM clear of the strip above; 0 when no tile has a title."""
    lines = max([len(t.split("\n")) for t in titles if t] + [0])
    if not lines:
        return 0.0
    return round(TILE_TOP_MM + lines * 1.05 * size_pt * PT + TITLE_BOTTOM_MM, 3)


def draw_tile_title(fig, x_mm, bottom_mm, w_mm, title, size_pt, W, H, family=None):
    """A tile title (not bold) with its bottom 0.5 mm above the tile whose top left corner is (x_mm, bottom_mm)
    in mm from the figure's lower left corner, starting 0.3 mm from the tile's left edge. Returns the record."""
    from cartoagent import figures as F
    widest = max(F.text_mm(s, size_pt, family=family) for s in title.split("\n") if s) if title.strip() else 0.0
    if TITLE_LEFT_MM + widest > w_mm + 0.05:
        log.warning("the tile title '%s' is %.1f mm wide, its tile %.1f mm: break it with \\n or shorten it",
                    title.replace("\n", " / "), TITLE_LEFT_MM + widest, w_mm)
    if title:
        fig.text((x_mm + TITLE_LEFT_MM) / W, (bottom_mm + TITLE_BOTTOM_MM) / H, title, ha="left", va="bottom",
                 fontsize=size_pt, linespacing=1.05)
    return {"title": title, "x_mm": round(x_mm + TITLE_LEFT_MM, 3)}


# ---------------------------------------------------------------- names beside the ROI outlines (--roi-labels)

ROI_LABEL_PT = 6.0                    # --roi-label-pt default
ROI_HIGHLIGHT_HEX = "#ffd92f"         # --roi-highlight NAME without a colour
LABEL_CELL_MM = 0.1                   # grid on which a place is looked for
LABEL_PAD_MM = 0.25                   # the halo: a label's box is its text plus this on every side
LABEL_CLEAR_MM = 0.35                 # a label's box to any outline, other label, legend, scale bar or inset
LABEL_TOUCH_MM = 0.9                  # a label this near to its own outline needs no leader
LEADER_MAX_MM = 6.0                   # the longest leader line
LEADER_CLEAR_MM = 0.15                # a leader line to another region's outline (it never runs along one)
LABEL_HALO_PT = 1.2                   # stroke of the halo behind the text (0.6 pt on each side)
DESCENDERS = set("gjpqy,;()[]{}_|Q")


def roi_label_size(cv, name, size_pt):
    """(w, h) mm of the box of a bold name at `size_pt`: its ink plus the halo on every side. The height is the
    cap height, plus the descender when the name has one."""
    if not str(name).strip():             # no name, no label (a name of spaces has no outline to measure)
        return 0.0, 0.0
    h = CAP * size_pt * PT + (0.21 * size_pt * PT if DESCENDERS & set(name) else 0.0)
    return cv.text_mm(name, size_pt, weight="bold") + 2 * LABEL_PAD_MM, h + 2 * LABEL_PAD_MM


def roi_label_places(names, geoms, sizes, w_mm, h_mm, fs=None, lines=()):
    """Where the name of each ROI goes on a map `w_mm` x `h_mm`. geoms: the ROIs as shapely polygons in mm from
    the map's top left corner; sizes: (w, h) mm of each name's box; fs: the map's FreeSpace (drawn pixels, and
    the cells the inset, the legend inside the map and the scale bar have taken); lines: other lines drawn on
    the map, each a list of (x, y) mm (the box that marks the inset's field, a locator box and its connectors).

    A box never lies on another name, on a taken cell, on one of `lines` or within 0.3 mm of the map's edge.
    Rule, per ROI:
    1. 'beside': a box outside every region and off every outline (a region that holds this one is only an
       outline), within LABEL_TOUCH_MM of its own outline; among those, the one with the fewest drawn pixels
       under and around it (the side with the most empty space);
    2. 'leader': else the nearest such box within LEADER_MAX_MM whose leader line crosses no other region, name,
       leader or taken cell;
    3. 'inside': else a box inside its own region, off every outline and outside the regions it holds (a region
       that fills the map, or with no room around it); the emptiest place, then the nearest to its outline;
    4. 'forced': else the box near the outline that covers the least of the outlines; its leader, when it has
       one, is not checked (the caller warns);
    5. 'left out': no such box; 'outside': the ROI does not lie on this map; 'no name': the ROI has an empty
       or blank name, so nothing is written (its outline still keeps the other names off).
    The ROIs with the fewest places are placed first. Returns one record per ROI, in input order: {name, status,
    x_mm, y_mm, w_mm, h_mm, gap_mm, leader_mm [[x, y] at the box, [x, y] on the outline] or None,
    drawn_fraction_under}."""
    from PIL import Image, ImageDraw
    from scipy import ndimage
    from shapely.geometry import Polygon, box as sbox
    from shapely.ops import nearest_points, unary_union
    cell = max(LABEL_CELL_MM, max(w_mm, h_mm) / 2500.0)
    nx, ny = max(1, int(w_mm / cell + 1e-9)), max(1, int(h_mm / cell + 1e-9))
    drawn, hard = np.zeros((ny, nx)), np.zeros((ny, nx), bool)
    if fs is not None:
        ri = np.minimum(((np.arange(ny) + 0.5) * cell / fs.cell).astype(int), fs.grid.shape[0] - 1)
        ci = np.minimum(((np.arange(nx) + 0.5) * cell / fs.cell).astype(int), fs.grid.shape[1] - 1)
        drawn, hard = fs.grid[np.ix_(ri, ci)], fs.taken[np.ix_(ri, ci)].copy()
    e = max(1, int(np.ceil(MARGIN_MM / cell - 1e-9)))
    hard[:e], hard[-e:], hard[:, :e], hard[:, -e:] = True, True, True, True

    def take_line(pts):                   # a drawn line and LABEL_CLEAR_MM on both of its sides
        im = Image.new("L", (nx, ny), 0)
        ImageDraw.Draw(im).line([(x / cell, y / cell) for x, y in pts], fill=1,
                                width=2 * int(np.ceil(LABEL_CLEAR_MM / cell)) + 1)
        np.logical_or(hard, np.asarray(im, bool), out=hard)
    for pts in lines:
        take_line(pts)
    panel = sbox(0.0, 0.0, w_mm, h_mm)
    outer = []
    for g in geoms:
        u = unary_union([Polygon(p.exterior) for p in getattr(g, "geoms", [g]) if not p.is_empty])
        outer.append(u if u.is_valid else u.buffer(0))
    sums = FreeSpace._sums

    def prep(i):
        g, (bw, bh) = outer[i], sizes[i]
        if not str(names[i]).strip():
            return "no name"
        if g.is_empty or not g.intersects(panel):
            return "outside"
        cw, ch = int(np.ceil(bw / cell - 1e-9)), int(np.ceil(bh / cell - 1e-9))
        reach = LEADER_MAX_MM + max(bw, bh) + 2 * LABEL_CLEAR_MM
        x0, y0, x1, y1 = g.bounds
        c0, c1 = max(0, int((x0 - reach) / cell)), min(nx, int(np.ceil((x1 + reach) / cell)))
        r0, r1 = max(0, int((y0 - reach) / cell)), min(ny, int(np.ceil((y1 + reach) / cell)))
        if c1 - c0 < cw or r1 - r0 < ch:
            return "left out"
        own_im, oth_im = Image.new("L", (c1 - c0, r1 - r0), 0), Image.new("L", (c1 - c0, r1 - r0), 0)

        def paint(im, geom, fill):
            d = ImageDraw.Draw(im)
            for p in getattr(geom, "geoms", [geom]):
                pts = [(x / cell - c0, y / cell - r0) for x, y in p.exterior.coords]
                if fill:
                    d.polygon(pts, fill=1, outline=1)
                else:
                    d.line(pts, fill=1, width=1)
        paint(own_im, g, True)
        win = (c0 * cell, r0 * cell, c1 * cell, r1 * cell)
        for j, o in enumerate(outer):
            if j == i or o.is_empty:
                continue
            b = o.bounds
            if b[2] < win[0] or b[0] > win[2] or b[3] < win[1] or b[1] > win[3]:
                continue
            paint(oth_im, o, not o.contains(g))
        own, oth = np.asarray(own_im, bool), np.asarray(oth_im, bool)
        if not own.any():
            return "outside"
        dist = ndimage.distance_transform_edt(~own) * cell
        near = ndimage.distance_transform_edt(~(own | oth)) * cell <= LABEL_CLEAR_MM
        H, W = (r1 - r0) - ch + 1, (c1 - c0) - cw + 1
        gap = ndimage.minimum_filter(dist, size=(ch, cw), mode="nearest")[ch // 2:ch // 2 + H, cw // 2:cw // 2 + W]
        d = drawn[r0:r1, c0:c1]
        pad = max(1, int(round(1.5 / cell)))
        around = sums(np.pad(d, pad, mode="edge"), ch + 2 * pad, cw + 2 * pad) / ((ch + 2 * pad) * (cw + 2 * pad))
        cy = (r0 + np.arange(H) + ch / 2.0) * cell
        # inside its own region: off its outline and off the regions it holds
        edge_im = Image.new("L", (c1 - c0, r1 - r0), 0)
        paint(edge_im, g, False)
        edge = np.asarray(edge_im, bool)
        to_edge = ndimage.distance_transform_edt(~edge) * cell if edge.any() else np.zeros(edge.shape)
        off = (ndimage.distance_transform_edt(~(edge | oth)) * cell <= LABEL_CLEAR_MM) if (edge | oth).any() \
            else np.zeros(edge.shape, bool)
        depth = ndimage.minimum_filter(to_edge, size=(ch, cw), mode="nearest")[ch // 2:ch // 2 + H,
                                                                                cw // 2:cw // 2 + W]
        return {"g": g, "bw": bw, "bh": bh, "cw": cw, "ch": ch, "r0": r0, "r1": r1, "c0": c0, "c1": c1,
                "not_inside": sums(off | ~own, ch, cw), "depth": depth,
                "oth": (ndimage.distance_transform_edt(~oth) * cell <= LEADER_CLEAR_MM) if oth.any() else oth,
                "blocked": sums(near, ch, cw), "gap": gap, "under": sums(d, ch, cw) / (ch * cw),
                "around": around, "dy": np.abs(cy - g.centroid.y)[:, None] * np.ones((1, W))}

    def free_of(p):
        return sums(hard[p["r0"]:p["r1"], p["c0"]:p["c1"]], p["ch"], p["cw"]) == 0

    def leader_of(p, r, c):
        x, y = (p["c0"] + c) * cell, (p["r0"] + r) * cell
        a, b = nearest_points(sbox(x + LABEL_PAD_MM, y + LABEL_PAD_MM, x + p["bw"] - LABEL_PAD_MM,
                                   y + p["bh"] - LABEL_PAD_MM), p["g"].intersection(panel))
        return [[a.x, a.y], [b.x, b.y]]

    def leader_clear(p, line):
        (ax_, ay), (bx, by) = line
        n = max(2, int(np.hypot(bx - ax_, by - ay) / cell * 2))
        for t in np.linspace(0.0, 1.0, n + 1)[1:-1]:
            cc, rr = int((ax_ + t * (bx - ax_)) / cell), int((ay + t * (by - ay)) / cell)
            if not (p["r0"] <= rr < p["r1"] and p["c0"] <= cc < p["c1"]) or hard[rr, cc] \
                    or p["oth"][rr - p["r0"], cc - p["c0"]]:
                return False
        return True

    def choose(p):
        free = free_of(p)
        ok = free & (p["blocked"] == 0)
        touch = ok & (p["gap"] <= LABEL_TOUCH_MM)
        if touch.any():
            score = p["under"] + 0.5 * p["around"] + 0.02 * p["gap"] + 0.002 * p["dy"]
            r, c = np.unravel_index(np.argmin(np.where(touch, score, np.inf)), touch.shape)
            return "beside", int(r), int(c)
        lead = ok & (p["gap"] <= LEADER_MAX_MM)
        if lead.any():
            # leaders are tried on every third cell (0.3 mm), nearest first: most are stopped by a region between
            score = np.full(lead.shape, np.inf)
            score[::3, ::3] = np.where(lead, p["gap"] + 3.0 * p["under"] + p["around"], np.inf)[::3, ::3]
            for k in np.argsort(score, axis=None)[:4000]:
                r, c = np.unravel_index(k, score.shape)
                if not np.isfinite(score[r, c]):
                    break
                if leader_clear(p, leader_of(p, r, c)):
                    return "leader", int(r), int(c)
        inside = free & (p["not_inside"] == 0)
        if inside.any():
            score = p["under"] + 0.2 * p["depth"] + 0.002 * p["dy"]
            r, c = np.unravel_index(np.argmin(np.where(inside, score, np.inf)), inside.shape)
            return "inside", int(r), int(c)
        forced = free & (p["gap"] <= LEADER_MAX_MM)
        if forced.any():
            score = 10.0 * p["blocked"] / (p["ch"] * p["cw"]) + 0.5 * p["gap"] + p["under"]
            r, c = np.unravel_index(np.argmin(np.where(forced, score, np.inf)), forced.shape)
            return "forced", int(r), int(c)
        return "left out", None, None

    preps = [prep(i) for i in range(len(outer))]
    order = sorted((i for i, p in enumerate(preps) if isinstance(p, dict)), key=lambda i: (int(
        (free_of(preps[i]) & (preps[i]["blocked"] == 0) & (preps[i]["gap"] <= LABEL_TOUCH_MM)).sum()), i))
    out = [{"name": n, "status": p if isinstance(p, str) else None, "x_mm": None, "y_mm": None,
            "w_mm": round(s[0], 3), "h_mm": round(s[1], 3), "gap_mm": None, "leader_mm": None,
            "drawn_fraction_under": None} for n, p, s in zip(names, preps, sizes)]
    for i in order:
        p = preps[i]
        status, r, c = choose(p)
        out[i]["status"] = status
        if r is None:
            continue
        x, y = (p["c0"] + c) * cell, (p["r0"] + r) * cell
        gap = float(p["depth"][r, c] if status == "inside" else p["gap"][r, c])
        line = leader_of(p, r, c) if (gap > LABEL_TOUCH_MM and status != "inside") else None
        out[i].update(x_mm=round(x, 3), y_mm=round(y, 3), gap_mm=round(gap, 3),
                      leader_mm=[[round(v, 3) for v in q] for q in line] if line else None,
                      drawn_fraction_under=round(float(p["under"][r, c]), 5))
        m = LABEL_CLEAR_MM
        hard[max(0, int(np.floor((y - m) / cell))):int(np.ceil((y + p["bh"] + m) / cell)),
             max(0, int(np.floor((x - m) / cell))):int(np.ceil((x + p["bw"] + m) / cell))] = True
        if line:                          # a later name or leader keeps off this leader
            take_line(line)
    return out


def draw_roi_labels(cv, places, size_pt, colors):
    """The names at their places (roi_label_places) on canvas `cv`: bold, in each ROI's colour over a halo of the
    opposite tone (black, or white behind a dark colour), and the leader lines. The name itself stays text in the
    PDF and SVG; only its halo is an outline."""
    from matplotlib import patheffects as pe
    from matplotlib.colors import to_rgb
    for p, col in zip(places, colors):
        if p["x_mm"] is None:
            continue
        r, g, b = to_rgb(col)                     # a white halo only behind a really dark colour
        halo = "white" if 0.2126 * r + 0.7152 * g + 0.0722 * b < 0.2 else "black"
        if p["leader_mm"]:
            a, b = p["leader_mm"]
            cv.line(a, b, color=halo, lw=1.3, solid_capstyle="round", zorder=22)
            cv.line(a, b, color=col, lw=0.5, solid_capstyle="round", zorder=22.5)
        x, y = p["x_mm"] + LABEL_PAD_MM, p["y_mm"] + LABEL_PAD_MM + CAP * size_pt * PT
        cv.text(x, y, p["name"], fontsize=size_pt, fontweight="bold", color=halo, ha="left", zorder=23,
                path_effects=[pe.Stroke(linewidth=LABEL_HALO_PT, foreground=halo)])
        cv.text(x, y, p["name"], fontsize=size_pt, fontweight="bold", color=col, ha="left", zorder=24)
