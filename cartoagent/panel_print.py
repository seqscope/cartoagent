"""Print additions of `cartoagent plot panel`: what a figure of maps needs at its printed size.

- FreeSpace: where text may go on a map (the pixels that show only the background), on a 0.2 mm grid;
- legend_inside: a one-column legend drawn inside the map ("K name 77.7%" beside a 1.6 mm swatch), in empty space;
- print_scale_bar: a 0.5 mm thick bar with its label beside it, in readable units ("2 mm" for 2000 µm);
- inset: a second, closer draw over a corner of the map, with its box marked on the map;
- frame_box / side_connectors: a box on a whole-section map and dashed lines from it to the image's left and
  right edges (they meet the neighbouring panels on the page);
- draw_strip: the letter-and-title strip of fixed height above a panel;
- tile_band_mm / draw_tile_title: the line of tile titles under the strip of a row of tiles that is one panel
  (`plot panel --one-letter`).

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
BAR_PLACES = ("black-space", "lower-left", "lower-right")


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


def legend_inside(cv, fs, entries, size_pt=INSIDE_PT, color="white"):
    """One column of (label, colour) lines in the empty space of the map `fs` describes, drawn on canvas `cv`.
    Returns {x_mm, y_mm, w_mm, h_mm, drawn_fraction_under, allowed_drawn_fraction}; the box is marked as taken."""
    ll = line_mm(size_pt)
    w = max(cv.text_mm(lab, size_pt, weight="bold") for lab, _ in entries) + SWATCH_MM + SWATCH_GAP_MM
    h = len(entries) * ll + (len(entries) - 1) * ROW_GAP * ll
    if w > cv.w - 2 * MARGIN_MM:
        log.warning("legend inside the map: the widest line is %.1f mm, the map %.1f mm; shorten the names "
                    "(--label-mode K) or widen the panel", w, cv.w)
    pos, step = place_free(fs, w, h, prefer_left_of=0.55 * cv.w, row_mm=ll)
    if pos is None:
        pos = fs.least(w, h) or (MARGIN_MM, MARGIN_MM)
        log.warning("legend inside the map: no place with under 5 %% drawn pixels; it lies over the map where "
                    "the fewest pixels are drawn (%.1f %% under it). Use --legend for a legend below instead",
                    100 * fs.under(pos[0], pos[1], w, h))
    x, y = pos
    yy = y
    for lab, hexcol in entries:
        cv.rect(x, yy + 0.5 * ll - SWATCH_MM / 2 + 0.15, SWATCH_MM, SWATCH_MM, fc=hexcol, ec="#9a9a9a", lw=0.3)
        cv.text(x + SWATCH_MM + SWATCH_GAP_MM, yy + 0.78 * ll, lab, fontsize=size_pt, fontweight="bold",
                color=color)
        yy += ll + ROW_GAP * ll
    under = fs.under(x, y, w, h)
    fs.take(x, y, w, h)
    return {"x_mm": round(x, 2), "y_mm": round(y, 2), "w_mm": round(w, 2), "h_mm": round(h, 2),
            "drawn_fraction_under": round(under, 5), "allowed_drawn_fraction": step}


# ---------------------------------------------------------------- scale bar in print units

def print_scale_bar(cv, um, um_per_mm, size_pt, where="lower-right", label=None, color="white", fs=None,
                    suffix=None):
    """A 0.5 mm thick bar of `um` µm with its label beside it on canvas `cv` (the map shows `um_per_mm` µm per
    mm). where: 'lower-left' (label right of the bar), 'lower-right' (label left of it) or 'black-space' (the
    lowest empty place of `fs`, label right of the bar; lower-right when there is none). Returns the record."""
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
    if placed != "black-space":
        pos = (EDGE_MM if placed == "lower-left" else cv.w - EDGE_MM - w, cv.h - EDGE_MM - h)
        if fs is not None and fs.is_taken(pos[0], pos[1], w, h):
            log.warning("the scale bar at the %s lies on the inset or on the legend inside the map: give another "
                        "--scale-bar-where (black-space keeps clear of both)", placed.replace("-", " "))
    x, y = pos
    bar_x = x + (tw + BAR_GAP_MM if (placed == "lower-right" and text) else 0.0)
    cv.rect(bar_x, y + 0.55 * h, blen, BAR_MM, fc=color, ec="none", lw=0)
    if text:
        tx = x if placed == "lower-right" else x + blen + BAR_GAP_MM
        cv.text(tx, y + 0.8 * h, text, fontsize=size_pt, color=color, ha="left")
    rec = {"um": float(um), "label": text, "where": placed, "x_mm": round(x, 2), "y_mm": round(y, 2),
           "w_mm": round(w, 2), "h_mm": round(h, 2), "bar_mm": [round(blen, 3), BAR_MM], "pt": size_pt}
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


def draw_strip(fig, x_mm, bottom_mm, w_mm, strip_mm, letter, title, pt, W, H, family=None):
    """The strip above a panel whose top left corner is (x_mm, bottom_mm) in mm from the figure's lower left
    corner (W x H mm): the letter in bold at the strip's top left, the title in bold with its bottom 0.5 mm above
    the panel, starting 1.2 mm right of the letter (0.3 mm from the left without one). Returns the record."""
    from cartoagent import figures as F
    rec = {"strip_mm": float(strip_mm), "letter": letter, "title": title or None}
    tx = x_mm + TITLE_LEFT_MM
    if letter:
        cap = CAP * pt["letter"] * PT
        if cap + LETTER_TOP_MM > strip_mm:
            log.warning("--strip-mm %g is lower than a %g pt letter (%.1f mm): the letter runs over the image",
                        strip_mm, pt["letter"], cap)
        fig.text(x_mm / W, (bottom_mm + strip_mm - LETTER_TOP_MM - cap) / H, letter, ha="left", va="baseline",
                 fontweight="bold", fontsize=pt["letter"])
        tx = x_mm + F.text_mm(letter, pt["letter"], weight="bold", family=family) + TITLE_AFTER_LETTER_MM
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
