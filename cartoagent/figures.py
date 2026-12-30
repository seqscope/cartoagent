"""Figures at print size: fonts, panel letters, pages laid out in millimetres, and the figures manifest of a Runbook.

Five parts, the first four ported from carto-ops-custom (scripts/figtext.py, figure_composite.py, paper_style.py,
paper_build.py):

- Fonts and text in points at print (figtext): `font_file()` finds Arial, else Liberation Sans, else the DejaVu Sans
  that ships with matplotlib, and never stops when Arial is missing; `font_record()` says what was used, for the
  provenance. `pil_font`, `wrap`, `line_h`, `legend_row`, `split_long_words`, `legend_bar_row` lay text out on a
  Pillow page; `letter_name` / `letter_index` give panel letters A ... Z, AA, AB ...
- Pillow pages with live PDF text (figure_composite): `Recorder` draws on a Pillow image and keeps every text,
  rectangle, polygon and pasted image; `vector_pdf` writes the same page as a PDF at print size whose text stays
  text (TrueType embedded, pdf.fonttype 42) and whose images are placed without resampling.
- Matplotlib pages in millimetres (paper_style): `setup()` sets the print style (one sans-serif family, editable text
  in PDF and SVG, fixed SVG ids); `Page` is a figure w x h mm with the origin at the top left (tile, axes, text,
  save); `save_exact` writes .png/.pdf[/.svg] with the same bytes on every run (no creation date, SVG ids from
  content). Helpers: dark_axes, image_axes, chip_legend, inline_legend, text_mm, scalebar, page_scalebar.
- The figures manifest (paper_build): figures by id, never by number (main figures numbered in manifest order, a
  supplementary figure takes S + its main figure's number), their parts and build commands, stale detection from
  the inputs' hashes, print checks measured with pypdf (size, vector text >= min_pt, images >= min_dpi), assembly of
  every page into one PDF with pypdf, and legends with {fig:ID} / {fig:ID:B} references resolved.
- The page and its tag, shared by `figures assemble` and `figures compose`: page sizes (`page_size`), margins per
  side (`margins`), and the tag, a text in a box at a corner of the page: its look (`tag_style`), its place and the
  room it takes (`tag_layout`, `page_top`), and the drawing (`draw_tag`).

pypdf is an optional dependency (`pip install 'cartoagent[figures]'`); only the manifest checks and the assembly
need it. PyMuPDF is never used (AGPL).
"""

import copy
import datetime as _dt
import glob
import hashlib
import io
import json
import logging
import math
import os
import re
import shlex
from pathlib import Path

from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

MM_PT = 72 / 25.4          # points per millimetre
MM_IN = 1 / 25.4           # inches per millimetre


# ================================================================ fonts and text (figtext)

FONT_FAMILIES = ("Arial", "Liberation Sans", "DejaVu Sans")   # first installed wins; DejaVu ships with matplotlib
_FONT_FILES = {
    ("Arial", False): ("arial.ttf", "Arial.ttf", "ARIAL.TTF"),
    ("Arial", True): ("arialbd.ttf", "Arial Bold.ttf", "Arial_Bold.ttf", "ARIALBD.TTF"),
    ("Liberation Sans", False): ("LiberationSans-Regular.ttf",),
    ("Liberation Sans", True): ("LiberationSans-Bold.ttf",),
}
FONT_DIRS = ("/usr/share/fonts/truetype/msttcorefonts", "/usr/share/fonts/truetype/arial", "/usr/local/share/fonts/arial",
             "/usr/share/fonts/truetype", "/usr/share/fonts/truetype/liberation", "/usr/share/fonts/liberation-sans",
             "/usr/share/fonts/liberation", "/Library/Fonts", "/System/Library/Fonts/Supplemental",
             os.path.expanduser("~/Library/Fonts"), os.path.expanduser("~/.fonts"),
             os.path.expanduser("~/.local/share/fonts"), "C:/Windows/Fonts")

# point sizes at print (figtext.PT)
PT = {"title": 8, "label": 7, "note": 6, "legend": 7, "scalebar": 6}


def _dejavu(bold=False):
    import matplotlib
    return os.path.join(matplotlib.get_data_path(), "fonts", "ttf", "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")


def font_file(bold=False):
    """(path, family) of the figure font: $CARTOAGENT_FONT / $CARTOAGENT_FONT_BOLD when set, else Arial, else
    Liberation Sans, else matplotlib's DejaVu Sans. Arial is preferred (journals ask for it) but never required."""
    env = os.environ.get("CARTOAGENT_FONT_BOLD" if bold else "CARTOAGENT_FONT")
    if env and os.path.exists(env):
        return env, _family_of(env)
    for fam in FONT_FAMILIES[:-1]:
        for d in FONT_DIRS:
            for f in _FONT_FILES[(fam, bold)]:
                p = os.path.join(d, f)
                if os.path.exists(p):
                    return p, fam
    return _dejavu(bold), "DejaVu Sans"


def named_font(family, bold=False):
    """(path, family) of an installed font family in that weight. A family that is not installed gives the figure font
    (font_file), with a warning; for one without that weight matplotlib warns and gives the nearest it has."""
    path, own = font_file(bold)
    if family.lower() == own.lower():
        return path, own
    _register_fonts()
    found = _mpl_file(family, "bold" if bold else "normal")
    if not found:
        log.warning("the font '%s' is not installed; the text is drawn in %s", family, own)
        return path, own
    return found, _family_of(found)


def _family_of(path):
    try:
        from PIL import ImageFont
        return ImageFont.truetype(path, 10).getname()[0]
    except Exception:   # noqa: BLE001 - an unreadable font file: name it by its file
        return Path(path).stem


def font_record(family=None):
    """What the figure text uses, for the provenance: {family, regular, bold, arial}. `family`: the family a
    matplotlib figure resolved (mpl_family()); default the Pillow font of font_file()."""
    reg, fam = font_file(False)
    bold, _ = font_file(True)
    if family and family != fam:
        reg, bold = _mpl_file(family, "normal"), _mpl_file(family, "bold")
        fam = family
    rec = {"family": fam, "regular": os.path.basename(reg or ""), "bold": os.path.basename(bold or ""),
           "arial": fam == "Arial"}
    if fam != "Arial":
        rec["note"] = "Arial is not installed; text uses " + fam
    return rec


def pil_font(px, bold=False):
    """Pillow TrueType font of the figure family at `px` pixels (at least 6)."""
    from PIL import ImageFont
    return ImageFont.truetype(font_file(bold)[0], max(6, int(round(px))))


def default_print_cm(width_px, height_px):
    """Default printed width: 7 cm for a portrait figure, 10 cm for a landscape one."""
    return 7.0 if height_px > width_px else 10.0


def px_per_pt(width_px, print_cm):
    return width_px / (print_cm / 2.54 * 72)


def wrap(draw, text, fnt, width):
    """Lines of text that each fit `width` pixels (words broken only at spaces)."""
    lines, cur = [], ""
    for w in text.split():
        t = f"{cur} {w}".strip()
        if cur and draw.textlength(t, font=fnt) > width:
            lines.append(cur)
            cur = w
        else:
            cur = t
    if cur:
        lines.append(cur)
    return lines or [""]


def line_h(fnt):
    a, d = fnt.getmetrics()
    return int((a + d) * 1.08)


def legend_row(draw, x, y, width, items, fnt, swatch_px, gap_px, colour="black"):
    """Horizontal legend (swatch + name), wrapped to `width`; returns the height used."""
    lh = max(line_h(fnt), swatch_px)
    cx, cy = x, y
    for name, col in items:
        w = swatch_px + gap_px * 0.5 + draw.textlength(name, font=fnt)
        if cx > x and cx + w > x + width:
            cx, cy = x, cy + lh + gap_px * 0.4
        draw.rectangle([cx, cy + (lh - swatch_px) / 2, cx + swatch_px, cy + (lh + swatch_px) / 2],
                       fill=col, outline="black", width=max(1, int(swatch_px / 10)))
        draw.text((cx + swatch_px + gap_px * 0.5, cy + lh / 2), name, fill=colour, font=fnt, anchor="lm")
        cx += w + gap_px * 1.5
    return int(cy - y + lh)


def legend_bar_row(draw, x, y, width, items, fnt, swatch_px, gap_px, bar):
    """legend_row plus a last entry: a scale bar `bar` = (length px, label, height px) and its length, so the
    cells of a panel can carry the bar alone and give its length once, in the legend."""
    Lb, txt, bh = bar
    lh = max(line_h(fnt), swatch_px)
    cx, cy = x, y
    for name, col in list(items) + [(txt, None)]:
        sym = swatch_px if col else Lb
        w = sym + gap_px * 0.5 + draw.textlength(name, font=fnt)
        if cx > x and cx + w > x + width:
            cx, cy = x, cy + lh + gap_px * 0.4
        if col:
            draw.rectangle([cx, cy + (lh - swatch_px) / 2, cx + swatch_px, cy + (lh + swatch_px) / 2],
                           fill=col, outline="black", width=max(1, int(swatch_px / 10)))
        else:
            draw.rectangle([cx, cy + (lh - bh) / 2, cx + Lb, cy + (lh + bh) / 2], fill="black")
        draw.text((cx + sym + gap_px * 0.5, cy + lh / 2), name, fill="black", font=fnt, anchor="lm")
        cx += w + gap_px * 1.5
    return int(cy - y + lh)


def split_long_words(draw, text, fnt, width):
    """Words wider than `width` broken after a hyphen or slash that fits, else between letters with a hyphen, so
    a label never runs into the next cell (wrap() breaks only at spaces)."""
    out = []
    for w in text.split():
        while draw.textlength(w, font=fnt) > width and len(w) > 1:
            soft = [i for i in range(1, len(w)) if w[i - 1] in "-/" and draw.textlength(w[:i], font=fnt) <= width]
            fit = [i for i in range(1, len(w)) if draw.textlength(w[:i] + "-", font=fnt) <= width] or [1]
            i = soft[-1] if soft else fit[-1]
            out.append(w[:i] if soft else w[:i] + "-")
            w = w[i:]
        out.append(w)
    return " ".join(out)


def letter_name(n, lower=False):
    """A ... Z, AA, AB ... for the n-th panel (from 0); a ... z, aa ... with lower=True."""
    s = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(ord("A") + r) + s
    return s.lower() if lower else s


def letter_index(L):
    """Inverse of letter_name: 'A' -> 0, 'AA' -> 26 (either case)."""
    n = 0
    for ch in L.upper():
        if not "A" <= ch <= "Z":
            raise UserFixableError(f"'{L}' is not a panel letter (A ... Z, AA ...)")
        n = n * 26 + ord(ch) - ord("A") + 1
    return n - 1


def letters_from(first, n):
    """n panel letters starting at `first` ('A', 'a', 'P', 'AA'); the case of `first` is kept."""
    lower = first.islower()
    i0 = letter_index(first)
    return [letter_name(i0 + i, lower=lower) for i in range(n)]


# ================================================================ Pillow pages with live PDF text (figure_composite)

class Recorder:
    """ImageDraw stand-in for a Pillow page that also keeps every text, rectangle, polygon and pasted image in
    drawing order, so the same page can be written as a PDF with live text (vector_pdf)."""

    def __init__(self, im):
        from PIL import ImageDraw
        self.im, self.d, self.ops = im, ImageDraw.Draw(im), []

    def text(self, xy, t, fill=None, font=None, anchor=None, stroke_width=0, stroke_fill=None):
        self.d.text(xy, t, fill=fill, font=font, anchor=anchor, stroke_width=stroke_width, stroke_fill=stroke_fill)
        self.ops.append(("text", xy, t, fill, font, anchor or "la", stroke_width, stroke_fill))

    def rectangle(self, box, fill=None, outline=None, width=1):
        self.d.rectangle(box, fill=fill, outline=outline, width=width)
        self.ops.append(("rect", box, fill, outline, width))

    def paste(self, im, xy):
        self.im.paste(im, xy)
        self.ops.append(("image", im, xy))

    def polygon(self, pts, outline=None, width=1):
        self.d.line(list(pts) + [pts[0]], fill=outline, width=width, joint="curve")
        self.ops.append(("poly", list(pts), outline, width))

    def __getattr__(self, k):                      # textlength etc. for wrap / legend_row
        return getattr(self.d, k)


def vector_pdf(path, size, dpi, ops, transparent=False, literal=False):
    """The recorded page as a PDF at print size: images placed unresampled, rectangles and polygons as vectors,
    all text as live text (TrueType embedded, pdf.fonttype 42) at the PNG's positions and point sizes; a text
    outline (stroke) becomes a path halo under the live text. No creation date, so the bytes repeat.
    transparent: no white ground, for a layer that is laid over another page. literal: a text between $ signs is
    drawn as it is written, as in the PNG, and not as a formula."""
    import matplotlib
    import numpy as np
    from matplotlib import patheffects
    from matplotlib.figure import Figure
    from matplotlib.font_manager import FontProperties
    from matplotlib.patches import Polygon, Rectangle
    from PIL import ImageColor
    W, H = size
    k = 72.0 / dpi                                   # points per pixel

    def col(c):
        if c is None:
            return None
        return tuple(v / 255 for v in (c if isinstance(c, tuple) else ImageColor.getrgb(c))[:3])

    ground = "none" if transparent else "white"
    with matplotlib.rc_context({"pdf.fonttype": 42, "image.interpolation": "none", "image.resample": False}):
        fig = Figure(figsize=(W / dpi, H / dpi), dpi=dpi, facecolor=ground)
        for z, op in enumerate(ops, 1):
            if op[0] == "image":
                _, im, (x, y) = op
                ax = fig.add_axes([x / W, 1 - (y + im.height) / H, im.width / W, im.height / H], zorder=z)
                ax.imshow(np.asarray(im), interpolation="none", aspect="auto")
                ax.set_axis_off()
            elif op[0] == "rect":                    # Pillow boxes are inclusive; outlines lie inside
                _, (x0, y0, x1, y1), fill, outline, w = op
                h = w / 2 if outline else 0
                fig.add_artist(Rectangle(((x0 + h) / W, 1 - (y1 + 1 - h) / H), (x1 + 1 - x0 - 2 * h) / W,
                                         (y1 + 1 - y0 - 2 * h) / H, transform=fig.transFigure, zorder=z,
                                         facecolor=col(fill) or "none", edgecolor=col(outline) or "none",
                                         linewidth=w * k if outline else 0))
            elif op[0] == "poly":                    # outline only (locator boxes)
                _, pts, outline, w = op
                fig.add_artist(Polygon([(px / W, 1 - py / H) for px, py in pts], closed=True,
                                       transform=fig.transFigure, zorder=z, facecolor="none",
                                       edgecolor=col(outline), linewidth=w * k, joinstyle="miter"))
            else:                                    # Pillow anchor -> left baseline
                _, (x, y), t, fill, f, anchor, sw, sf = op
                a, b = f.getbbox(t, anchor=anchor), f.getbbox(t, anchor="ls")
                bx, by = x + a[0] - b[0], y + a[1] - b[1]
                fp = FontProperties(fname=f.path, size=f.size * k)
                kw = dict(fontproperties=fp, ha="left", va="baseline", transform=fig.transFigure,
                          **({"parse_math": False} if literal else {}))
                if sw:
                    fig.text(bx / W, 1 - by / H, t, color=col(sf), zorder=z - 0.5, **kw).set_path_effects(
                        [patheffects.Stroke(linewidth=2 * sw * k, foreground=col(sf))])
                fig.text(bx / W, 1 - by / H, t, color=col(fill), zorder=z, **kw)
        fig.savefig(path, format="pdf", dpi=dpi, facecolor=ground, metadata=SAVE_METADATA["pdf"])


def nice_bar(max_um):
    """Largest of 5000, 2000, 1000, 500, 200, 100, 50 µm not above max_um (at least 50)."""
    for v in (5000, 2000, 1000, 500, 200, 100, 50):
        if v <= max_um:
            return v
    return 50


# ================================================================ matplotlib pages in millimetres (paper_style)

LETTER, LABEL, TXT, SMALL, TINY = 13.0, 7.5, 6.5, 6.0, 5.5     # point sizes at print
WHITE, MUTED, GRID, TILE = "#f2f2f2", "#a6a6a6", "#3a3a3a", "#000000"
LETTER_W = 10.0                                    # strip text starts right of the panel letter (mm)
# no creation date in the PDF / SVG, so a re-run on the same data gives the same bytes (the PNG carries none)
SAVE_METADATA = {"png": None, "pdf": {"CreationDate": None, "Creator": "cartoagent"},
                 "svg": {"Date": None, "Creator": "cartoagent"}}
SVG_SALT = "cartoagent-figures"                    # SVG ids from content, not from a random uuid


def _register_fonts():
    """Add the Arial / Liberation Sans files found in FONT_DIRS to matplotlib's font list (once)."""
    from matplotlib import font_manager as fm
    if getattr(_register_fonts, "done", False):
        return
    for d in FONT_DIRS:
        for pat in ("[Aa]rial*.[Tt][Tt][Ff]", "LiberationSans-*.ttf"):
            for f in glob.glob(os.path.join(d, pat)):
                try:
                    fm.fontManager.addfont(f)
                except Exception:   # noqa: BLE001 - a broken font file is skipped
                    pass
    _register_fonts.done = True


def _mpl_file(family, weight="normal", style="normal"):
    from matplotlib import font_manager as fm
    try:
        return fm.findfont(fm.FontProperties(family=family, weight=weight, style=style), fallback_to_default=False)
    except Exception:   # noqa: BLE001 - matplotlib raises ValueError or its own error
        return None


def mpl_family():
    """The first family of FONT_FAMILIES matplotlib can draw with (its file name matches the family)."""
    _register_fonts()
    for fam in FONT_FAMILIES:
        p = _mpl_file(fam)
        if p and fam.split()[0].lower() in os.path.basename(p).lower():
            return fam
    return "DejaVu Sans"


def print_rc(family=None, font_size=TXT):
    """rcParams of the print style: one family (text, and mathtext in it), editable text in PDF (TrueType,
    fonttype 42) and SVG (fonttype none), SVG ids from content."""
    fam = family or mpl_family()
    return {"font.family": "sans-serif", "font.sans-serif": [fam, "DejaVu Sans"], "font.size": font_size,
            "mathtext.fontset": "custom", "mathtext.rm": fam, "mathtext.it": f"{fam}:italic",
            "mathtext.bf": f"{fam}:bold", "mathtext.sf": fam,
            "pdf.fonttype": 42, "ps.fonttype": 42, "svg.fonttype": "none", "svg.hashsalt": SVG_SALT,
            "axes.unicode_minus": True}


def setup():
    """matplotlib (pyplot) in the print style; returns pyplot. Never stops when Arial is missing: the family used
    is font_record(mpl_family())."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update(print_rc())
    plt.rcParams.update({"axes.linewidth": 0.5, "xtick.major.width": 0.5, "ytick.major.width": 0.5,
                         "xtick.major.size": 2, "ytick.major.size": 2, "xtick.major.pad": 1.5,
                         "ytick.major.pad": 1.5, "lines.linewidth": 1.0})
    return plt


def save_exact(fig, prefix, dpi=300, formats=("png", "pdf"), bbox_inches=None, native_pdf_images=False, close=True,
               trim=None):
    """Save <prefix>.<fmt> for each format with the same bytes on every run (no creation date, SVG ids from
    content), text editable in PDF and SVG. bbox_inches: None = the figure as it is (exact size), or a
    matplotlib Bbox in inches. native_pdf_images: the PDF and SVG embed every image at its own pixel size.
    trim: a cartoagent.trim.Trim (--trim): the files are cut to the box of what is drawn plus its margin (and
    to trim.width_mm exactly, when set) in place of bbox_inches; trim.report then holds the size written."""
    import matplotlib
    import matplotlib.pyplot as plt
    from cartoagent import figspec, trim as T
    trim = trim or T.active()
    # --text / texts: of a figure spec; a text is cut at the box that is saved, which may reach beyond the figure
    figspec.apply(fig, final=True, prefix=prefix, clip=not trim,
                  page=bbox_inches if hasattr(bbox_inches, "x0") else None)
    if trim:
        T.box(fig, dpi, trim)
    Path(prefix).parent.mkdir(parents=True, exist_ok=True)
    images = [im for ax in fig.axes for im in ax.get_images()] if native_pdf_images else []
    paths = []
    from cartoagent import page as PG
    with matplotlib.rc_context({"pdf.fonttype": 42, "svg.fonttype": "none", "svg.hashsalt": SVG_SALT}), \
            PG.paged(fig) as bg:     # --page: white, or black with the neutral colours swapped (cartoagent.page)
        for fmt in formats:
            keep = [im.get_interpolation() for im in images]
            if fmt in ("pdf", "svg"):
                for im in images:
                    im.set_interpolation("none")
            p = f"{prefix}.{fmt}"
            if trim:             # the PDF and SVG have a box of their own: no letter of theirs is cut (trim.box)
                bbox_inches = T.page(trim, fmt)
            fig.savefig(p, dpi=dpi, facecolor=bg, metadata=SAVE_METADATA.get(fmt), bbox_inches=bbox_inches,
                        pad_inches=0)
            for im, ip in zip(images, keep):
                im.set_interpolation(ip)
            paths.append(p)
    if close:
        plt.close(fig)
    return paths


class Page:
    """A figure w x h mm, origin at the top left. view() gives the same figure seen from an offset, with the panel
    letters shifted, so separately laid-out parts can share one page and one run of letters."""

    def __init__(self, plt, w, h, letter=LETTER, dpi=600, out="."):
        self.plt, self.w, self.h, self.out = plt, w, h, out
        self.fig = plt.figure(figsize=(w * MM_IN, h * MM_IN), facecolor="white")
        self.ox = self.oy = 0.0
        self.shift, self.letter, self.dpi = 0, letter, dpi

    def view(self, ox, oy, shift=0):
        v = copy.copy(self)
        v.ox, v.oy, v.shift = ox, oy, shift
        return v

    def L(self, letter):
        return letter_name(letter_index(letter) + self.shift, lower=letter.islower())

    def frac(self, x, y):
        return (self.ox + x) / self.w, 1 - (self.oy + y) / self.h

    def rect(self, x, y, w, h):
        return [(self.ox + x) / self.w, 1 - (self.oy + y + h) / self.h, w / self.w, h / self.h]

    def tile(self, x, y, w, h, letter=None, label=None, label_at="br"):
        bg = self.fig.add_axes(self.rect(x, y, w, h), zorder=0)
        bg.set_facecolor(TILE)
        bg.set_xticks([])
        bg.set_yticks([])
        for sp in bg.spines.values():
            sp.set_visible(False)
        if letter:
            self.text(x + 1.3, y + 0.9, self.L(letter), size=self.letter, weight="bold", va="top", zorder=20)
        if label:
            if label_at == "br":
                self.text(x + w - 1.2, y + h - 1.0, label, size=LABEL, ha="right", va="bottom", zorder=20)
            else:
                self.text(x + w - 1.2, y + 1.2, label, size=LABEL, ha="right", va="top", zorder=20)
        return (x, y, w, h)

    def axes(self, x, y, w, h, dark=True, z=5):
        ax = self.fig.add_axes(self.rect(x, y, w, h), zorder=z)
        if dark:
            dark_axes(ax)
        return ax

    def text(self, x, y, s, size=TXT, color=WHITE, **kw):
        kw.setdefault("zorder", 20)               # above every image axes
        return self.fig.text(*self.frac(x, y), s, size=size, color=color, **kw)

    def save(self, name, formats=("png", "pdf", "svg")):
        """<out>/<name>.png, .pdf and .svg; dpi also sets the resolution of images inside the PDF and SVG."""
        return save_exact(self.fig, os.path.join(self.out, name), dpi=self.dpi, formats=formats)


def dark_axes(ax):
    ax.set_facecolor(TILE)
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    for sp in ("left", "bottom"):
        ax.spines[sp].set_color(MUTED)
    ax.tick_params(colors=MUTED, labelcolor=WHITE, labelsize=SMALL)
    ax.xaxis.label.set_color(WHITE)
    ax.yaxis.label.set_color(WHITE)
    ax.xaxis.label.set_size(TXT)
    ax.yaxis.label.set_size(TXT)


def image_axes(page, x, y, w, h, extent, z=5, align="centre"):
    """Axes inside (x, y, w, h) mm with data limits `extent` (xmin, xmax, ymin, ymax) at equal aspect, centred
    or flush right. The axes carries its scale in mm per µm as `_mm_per_um`."""
    ex = extent[1] - extent[0]
    ey = extent[3] - extent[2]
    s = min(w / ex, h / ey)
    ww, hh = ex * s, ey * s
    xx = x + w - ww if align == "right" else x + (w - ww) / 2
    ax = page.fig.add_axes(page.rect(xx, y + (h - hh) / 2, ww, hh), zorder=z)
    ax.set_xlim(extent[0], extent[1])
    ax.set_ylim(extent[2], extent[3])
    ax.axis("off")
    ax._mm_per_um = s
    return ax


def chip_legend(page, x, y, items, kind="Gene", size=SMALL, row=3.2, box=True, italic=None):
    """Rows of [kind] ■ name in a dark rounded box. Names are italic when kind is "Gene", or when italic=True."""
    from matplotlib.patches import FancyBboxPatch
    w = 3.0 + max(len(n) for _, n in items) * size * 0.19 + (len(kind) * size * 0.2 + 1.8 if kind else 0)
    h = row * len(items) + 1.2
    if box:
        ax = page.fig.add_axes(page.rect(x, y, w, h), zorder=18)
        ax.axis("off")
        ax.add_patch(FancyBboxPatch((0, 0), 1, 1, boxstyle="round,pad=0,rounding_size=0.06", transform=ax.transAxes,
                                    fc="#000000", ec="#5a5a5a", lw=0.4, alpha=0.78))
    for k, (col, name) in enumerate(items):
        yy = y + 0.6 + row * (k + 0.5)
        xx = x + 1.0
        if kind:
            page.text(xx, yy, f" {kind} ", size=size - 0.5, color="#dddddd", va="center", zorder=19,
                      bbox=dict(boxstyle="round,pad=0.15", fc="#4a4a4a", ec="none"))
            xx += len(kind) * size * 0.2 + 1.8
        page.text(xx, yy, "■", size=size + 1, color=col, va="center", zorder=19)
        style = "italic" if (kind == "Gene" if italic is None else italic) else "normal"
        page.text(xx + 2.2, yy, name, size=size, va="center", zorder=19, style=style)
    return w, h


def text_mm(s, size, style="normal", weight="normal", family=None):
    """Ink width of a string at `size` pt in the figure family (or `family`), in millimetres."""
    import matplotlib.pyplot as plt
    from matplotlib.font_manager import FontProperties
    from matplotlib.textpath import TextPath
    fam = family or plt.rcParams["font.sans-serif"][0]
    fp = FontProperties(family=fam, size=size, style=style, weight=weight)
    return TextPath((0, 0), s, prop=fp).get_extents().width * 25.4 / 72


def inline_legend(page, x, y, items, max_w, size=TINY, sym="■", row=2.6, gap=2.4):
    """Legend entries (colour, label[, style]) left to right from (x, y) mm, wrapping before max_w mm. Returns the
    y of the last row."""
    sym_w = text_mm(sym, size + 0.5) + 0.8
    lx, ly = x, y
    for it in items:
        col, lab = it[0], it[1]
        style = it[2] if len(it) > 2 else "normal"
        wd = sym_w + text_mm(lab, size, style=style)
        if lx > x and lx + wd > x + max_w:
            lx, ly = x, ly + row
        page.text(lx, ly, sym, size=size + 0.5, color=col, va="center", weight="bold" if sym == "—" else "normal")
        page.text(lx + sym_w, ly, lab, size=size, va="center", style=style)
        lx += wd + gap
    return ly


def scalebar(ax, x0, y0, um, label, color=WHITE, size=SMALL, lw=1.2):
    ax.plot([x0, x0 + um], [y0, y0], color=color, lw=lw, solid_capstyle="butt", zorder=12)
    ax.text(x0 + um / 2, y0, label, color=color, size=size, ha="center", va="bottom", zorder=12)


def page_scalebar(page, x, y, length_mm, label, color=WHITE, size=SMALL):
    """A scale bar in page millimetres (x, y = left end of the bar)."""
    (fx0, fy), (fx1, _) = page.frac(x, y), page.frac(x + length_mm, y)
    ln = page.fig.add_artist(page.plt.Line2D([fx0, fx1], [fy, fy], color=color, lw=1.2, solid_capstyle="butt",
                                             zorder=20))
    page.text(x + length_mm / 2, y - 0.5, label, size=size, color=color, ha="center", va="bottom", zorder=20)
    return ln


def parse_text_pt(spec, defaults):
    """'label=7,letter=13' -> defaults updated; keys must be in defaults; values in points (> 0)."""
    out = dict(defaults)
    for tok in (spec or "").split(","):
        tok = tok.strip()
        if not tok:
            continue
        k, sep, v = tok.partition("=")
        k = k.strip()
        if not sep or k not in defaults:
            raise UserFixableError(f"--text-pt: '{tok}' is not KEY=PT with KEY one of {', '.join(defaults)}")
        try:
            out[k] = float(v)
        except ValueError:
            raise UserFixableError(f"--text-pt: '{v}' is not a size in points") from None
        if out[k] <= 0:
            raise UserFixableError(f"--text-pt: {k} must be > 0 pt")
    return out


# ================================================================ the page and its tag (figures assemble, compose)

# A page is a dict: width_mm, height_mm (or size) and margin_mm. DEFAULT_PAGE (below) is the page of `figures
# assemble`, with gap_mm and the header_* keys of its header; COMPOSE_PAGE is that of `figures compose`.
PAGE_SIZES = {"letter": (215.9, 279.4), "a4": (210.0, 297.0)}          # width, height (mm)
SIDES = ("left", "right", "top", "bottom")
HEADER_PLACES = ("edge", "margin", "none")  # flush with the page's corner; inside the margins; no box and no room
COMPOSE_PAGE = {"size": "letter", "margin_mm": {"left": 5.08, "right": 5.08, "top": 2.54, "bottom": 5.08}}
TAG_FILL = "#d9d9d9"
TAG_PLACES = ("top-right", "top-left", "bottom-right", "bottom-left")
TAG_HEIGHT = 6.5                            # the box of a tag of one line, when no height is given (mm)
TAG_LEADING = 1.2                           # from line to line, times the text size
# The look of a tag, a text in a box at a corner of the page: pt and border-pt in points, the other lengths in mm.
# None: the figure font; no border; a box as wide and as high as its text needs.
TAG_STYLE = {"pt": 11.0, "font": None, "weight": "bold", "color": "#262626", "fill": TAG_FILL, "border": None,
             "border-pt": 0.5, "width": None, "height": None, "pad": 2.5, "align": "center", "place": "top-right",
             "offset-x": 0.0, "offset-y": 0.0, "gap": 2.25}
_TAG_CHOICES = {"weight": ("bold", "normal"), "align": ("left", "center", "right"), "place": TAG_PLACES}


def _number(v):
    """A finite number of mm or points, or None."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def page_size(text, where="--page-size"):
    """(width, height) in mm of `letter`, `a4` or `WIDTHxHEIGHT`."""
    t = str(text).strip().lower()
    if t in PAGE_SIZES:
        return PAGE_SIZES[t]
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*[x×]\s*(\d+(?:\.\d+)?)", t)
    if m and float(m.group(1)) > 0 and float(m.group(2)) > 0:
        return float(m.group(1)), float(m.group(2))
    raise UserFixableError(f"{where} takes letter, a4, none or WIDTHxHEIGHT in mm, got '{text}'"
                           + (" (for a black page use --background black)" if t == "dark" else ""))


def margins(value, where="--margin-mm", default=None):
    """{left, right, top, bottom} in mm of a number, a text `MM` or `MM,SIDE=MM...`, or a mapping of sides. A side
    that is not named takes `default` (default: the margin of DEFAULT_PAGE)."""
    if isinstance(value, dict):
        every, sides = None, list(value.items())
    else:
        toks = str(value).split(",")
        every = toks.pop(0) if "=" not in toks[0] else None      # one number for every side
        sides = [[x.strip() for x in t.partition("=")[::2]] for t in toks]
    if every is None:
        out = margins(DEFAULT_PAGE["margin_mm"] if default is None else default, where)
    else:
        out = dict.fromkeys(SIDES, _number(every))
    out.update((side, _number(v)) for side, v in sides)
    if set(out) != set(SIDES) or any(v is None or v < 0 for v in out.values()):
        raise UserFixableError(f"{where} takes MM, or MM,SIDE=MM with SIDE one of {', '.join(SIDES)}; got '{value}'")
    return out


def _is_colour(text):
    from PIL import ImageColor
    try:
        ImageColor.getrgb(str(text))
    except ValueError:
        return False
    return True


def tag_style(text, where="--tag-style"):
    """The look of a tag: TAG_STYLE with the keys of `pt=8,place=top-left,fill=none` set."""
    given = {}
    for tok in str(text or "").split(","):
        tok = tok.strip()
        if not tok:
            continue
        k, sep, v = (x.strip() for x in tok.partition("="))
        k = k.replace("_", "-")
        if not sep or k not in TAG_STYLE:
            raise UserFixableError(f"{where}: '{tok}' is not KEY=VALUE with KEY one of {', '.join(TAG_STYLE)}")
        if k in ("color", "fill", "border"):
            none = k != "color" and v.lower() == "none"
            if not none and not _is_colour(v):
                raise UserFixableError(f"{where}: {k} '{v}' is not a colour (black, #d9d9d9 ...)"
                                       + ("" if k == "color" else " or none"))
            given[k] = None if none else v
        elif k in _TAG_CHOICES:
            if v not in _TAG_CHOICES[k]:
                raise UserFixableError(f"{where}: {k} is one of {', '.join(_TAG_CHOICES[k])}, got '{v}'")
            given[k] = v
        elif k == "font":
            if not v:
                raise UserFixableError(f"{where}: font is the name of a font family (font=Arial)")
            given[k] = v
        else:
            num = _number(v)
            rule, ok = ("in mm", True) if k.startswith("offset") else \
                ("0 or more", (num or 0) >= 0) if k in ("pad", "gap") else ("above 0", (num or 0) > 0)
            if num is None or not ok:
                raise UserFixableError(f"{where}: {k} is a number {rule}, got '{v}'")
            given[k] = num
    if "border-pt" in given and "border" not in given:
        raise UserFixableError(f"{where}: border-pt is the width of the border: also give its colour, border=black")
    return {**TAG_STYLE, **given}


def tag_layout(P, text, style, dpi):
    """The tag of a page, ready for draw_tag: `text` (a typed \\n or a real line break starts a line) in a box at a
    corner of the margins of P (width_mm, height_mm, margin_mm). style: tag_style(). Exits 4 when the text does not
    fit a width or height that is given (with the size it needs), and when the box does not fit the page.

    {style, lines: [(xy, text)], anchor, font (Pillow), box: page pixels, border_px, top_mm, bottom_mm: the room the
    panels leave free at the top and the bottom of the page, record: what the Record says}."""
    from PIL import ImageFont
    px = lambda mm: int(round(mm / 25.4 * dpi))      # noqa: E731
    mm = lambda v: v / dpi * 25.4                    # noqa: E731
    pt, m, s = style["pt"], margins(P["margin_mm"]), style
    lines = [t.strip() for t in str(text).replace("\\n", "\n").strip().splitlines()] or [""]
    bold = s["weight"] == "bold"
    path, family = named_font(s["font"], bold) if s["font"] else font_file(bold)
    font = ImageFont.truetype(path, max(6, int(round(pt / 72 * dpi))))
    edge_px = max(1, int(round(s["border-pt"] / 72 * dpi))) if s["border"] else 0
    em = pt / 72 * 25.4
    offsets = [(i - (len(lines) - 1) / 2) * em * TAG_LEADING for i in range(len(lines))]  # of the lines from the middle
    # what the text needs: its longest line; its lines at their size, and any letter that reaches beyond that
    need_w = max(int(round(font.getlength(t))) for t in lines) + 2 * px(s["pad"]) + 2 * edge_px
    big, ink = ImageFont.truetype(path, 1000), 0.0            # the same at every dpi
    for t, off in zip(lines, offsets):
        if t:
            _, above, _, below = big.getbbox(t, anchor="mm")
            ink = max(ink, -(off + above / 1000 * em), off + below / 1000 * em)
    need_h = max(em * (1 + TAG_LEADING * (len(lines) - 1)), 2 * ink) + 2 * mm(edge_px)
    short = [(what, need, s[what]) for what, need, small in
             (("width", mm(need_w), s["width"] and px(s["width"]) < need_w),
              ("height", need_h, s["height"] and s["height"] < need_h - 1e-9)) if small]
    if short:
        raise UserFixableError(f"the tag text ({pt:g} pt) does not fit its box: it needs " + " and ".join(
            f"a {what} of {math.ceil(need * 10 - 1e-6) / 10:.1f} mm ({has:g} mm is given)" for what, need, has in short)
            + ". Make the box larger or the text smaller, or break the text into other lines with \\n")
    w = px(s["width"]) if s["width"] else need_w
    line = TAG_LEADING * em
    high = s["height"] or max(max(TAG_HEIGHT, line + 2 * mm(edge_px)) + line * (len(lines) - 1), need_h)
    h = px(high)
    # the corner: the offsets count from the margins into the page
    side_y, side_x = s["place"].split("-")
    for side, k, size, page, other, how in (
            (side_x, "offset-x", w, "width_mm", "left" if side_x == "right" else "right", "wide"),
            (side_y, "offset-y", h, "height_mm", "bottom" if side_y == "top" else "top", "high")):
        if s[k] < -m[side] - 1e-9:
            raise UserFixableError(f"{k}={s[k]:g} puts the tag outside the page: the {side} margin is {m[side]:g} mm")
        room = P[page] - m[side] - s[k] - m[other]
        if size > px(room):
            raise UserFixableError(
                f"the tag is {mm(size):.1f} mm {how}, but there are {max(0.0, room):.1f} mm for it between the margins: "
                f"make its text shorter or smaller (pt), or its box or {k} smaller"
                + ("; \\n breaks the text into lines" if how == "wide" else ""))
    x0 = px(P["width_mm"] - m["right"] - s["offset-x"]) - w if side_x == "right" else px(m["left"] + s["offset-x"])
    y0 = px(m["top"] + s["offset-y"]) if side_y == "top" else px(P["height_mm"] - m["bottom"] - s["offset-y"]) - h
    x = {"left": x0 + edge_px + px(s["pad"]), "right": x0 + w - edge_px - px(s["pad"]),
         "center": x0 + w - w // 2}[s["align"]]
    free = {"top": m["top"], "bottom": m["bottom"]}
    free[side_y] = max(free[side_y], m[side_y] + s["offset-y"] + high + s["gap"])
    box_mm = [round(mm(v), 3) for v in (x0, y0, x0 + w, y0 + h)]
    look = {k: s[k] for k in ("pt", "weight", "color", "fill", "border", "align", "place")}
    record = {"text": "\n".join(lines), **look, **({"border_pt": s["border-pt"]} if s["border"] else {}),
              "width_mm": round(mm(w), 3), "height_mm": round(high, 3), "pad_mm": s["pad"], "gap_mm": s["gap"],
              "offset_mm": [s["offset-x"], s["offset-y"]], "box_mm": box_mm, "font": family}
    return {"style": s, "font": font, "box": (x0, y0, x0 + w, y0 + h), "border_px": edge_px,
            "anchor": {"left": "lm", "center": "mm", "right": "rm"}[s["align"]],
            "lines": [((x, y0 + h // 2 + px(off)), t) for t, off in zip(lines, offsets) if t],
            "top_mm": free["top"], "bottom_mm": free["bottom"], "record": record}


def draw_tag(d, tag):
    """Draw a tag of tag_layout on d, the Recorder of its page."""
    s, (x0, y0, x1, y1) = tag["style"], tag["box"]
    if s["fill"] or s["border"]:
        d.rectangle([x0, y0, x1 - 1, y1 - 1], fill=s["fill"], outline=s["border"], width=tag["border_px"] or 1)
    for xy, line in tag["lines"]:
        d.text(xy, line, fill=s["color"], font=tag["font"], anchor=tag["anchor"])


def _header_tag(P, text, dpi):
    """The header of `figures assemble` (header_place: margin) as a tag."""
    return tag_layout(P, text, {**TAG_STYLE, "pt": P["header_pt"], "height": P["header_mm"], "pad": P["header_pad_mm"],
                                "color": P.get("header_color", "black"), "fill": P.get("header_fill", TAG_FILL)}, dpi)


def page_top(P, tagged=True):
    """Millimetres from the top of a page of `figures assemble` to its first part. tagged: the page has a header."""
    if not tagged or P.get("header_place") == "none":
        return margins(P["margin_mm"])["top"]
    gap = P["header_gap_mm"] if "header_gap_mm" in P else P["gap_mm"]
    if P.get("header_place", "edge") == "edge":
        return P["header_mm"] + gap
    return margins(P["margin_mm"])["top"] + P["header_mm"] + gap


# ================================================================ the figures manifest (paper_build)

MANIFEST_NAME = "figures.yaml"
OUT_DIR = "results/figures"                         # record, status, assembled PDF, legends, proofs
# a 7.5 x 10 in page whose content box is 180 x 243 mm (margins 5.25 mm, a header band of 3.75 mm + 2 mm gap)
DEFAULT_PAGE = {"width_mm": 190.5, "height_mm": 254.0, "margin_mm": 5.25, "header_mm": 3.75, "gap_mm": 2.0,
                "header": "Figure {num}", "header_pt": 8.0, "header_pad_mm": 1.0}
DEFAULT_LIMITS = {"max_width_mm": 180.0, "max_height_mm": 243.0, "min_pt": 5.0, "min_dpi": 300,
                  "require_arial": False}
SOURCES = ("built", "external", "scheme")
_SOURCE_ALIAS = {"repo": "built", "runbook": "built"}
_REF = re.compile(r"\{fig:([A-Za-z0-9_-]+)(?::([A-Za-z0-9–-]+))?\}")


def manifest_path(manifest=None, runbook=None):
    """The manifest file: --manifest, else <Runbook>/figures.yaml of --runbook NAME / $CARTOAGENT_RUNBOOK."""
    if manifest:
        p = Path(manifest)
        if p.is_dir():
            p = p / MANIFEST_NAME
        return p
    name = runbook or os.environ.get("CARTOAGENT_RUNBOOK")
    if not name:
        raise UserFixableError("give --manifest RUNBOOK/figures.yaml (or --runbook NAME)")
    rb = Path(name)
    if not (rb / "runbook.yaml").is_file():
        from cartoagent import runbook as rbmod
        _, rb = rbmod.find(name)
    return rb / MANIFEST_NAME


def load(path):
    """The manifest (YAML or JSON) as a dict, with `_root` (its folder: every path in it is relative to that) and
    `_path`. Validates it (exit 4 with every problem listed)."""
    import yaml
    p = Path(path)
    if not p.is_file():
        raise UserFixableError(f"no figures manifest at {p}; write one (skill display-items, reference/"
                               "item-conventions.md) or give --manifest")
    try:
        man = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        raise UserFixableError(f"{p}: not valid YAML: {e}") from None
    if isinstance(man, dict) and "figures" not in man and isinstance(man.get("items"), list):
        man["figures"] = []                         # a manifest that only lists display items
    if not isinstance(man, dict) or not isinstance(man.get("figures"), list):
        raise UserFixableError(f"{p}: needs a `figures:` list")
    man["_root"], man["_path"] = p.resolve().parent, p.resolve()
    man["page"] = _manifest_page(man.get("page") or {}, p)
    man["limits"] = {**DEFAULT_LIMITS, **(man.get("limits") or {})}
    for f in man["figures"]:
        for part in f.get("parts") or []:
            if isinstance(part, dict) and part.get("source") in _SOURCE_ALIAS:
                part["source"] = _SOURCE_ALIAS[part["source"]]
    probs = validate(man)
    if probs:
        err = UserFixableError(f"{p}: " + "; ".join(probs))
        err.result = {"manifest": str(p), "problems": probs}
        raise err
    return man


def _manifest_page(page, path):
    """The `page:` block of a manifest over DEFAULT_PAGE; `size` gives the width and height that are not written
    there. A size, margin, place or colour that cannot be read exits 4."""
    P = {**DEFAULT_PAGE, **page}
    if page.get("size") is not None:
        w, h = page_size(page["size"], where=f"{path}: page: size")
        P.update({k: v for k, v in (("width_mm", w), ("height_mm", h)) if k not in page})
    margins(P["margin_mm"], where=f"{path}: page: margin_mm")
    if P.get("header_place", "edge") not in HEADER_PLACES:
        raise UserFixableError(f"{path}: page: header_place is one of {', '.join(HEADER_PLACES)}, got "
                               f"'{P['header_place']}'")
    for k in ("header_color", "header_fill"):
        if k in P and not _is_colour(P[k]):
            raise UserFixableError(f"{path}: page: {k} '{P[k]}' is not a colour (black, #d9d9d9 ...)")
    return P


def _tagged(man, fig):
    """Whether the page of a figure carries a tag. At the edge the box is there also with an empty text."""
    P = man["page"]
    place = P.get("header_place", "edge")
    return place == "edge" or (place == "margin" and bool(fig.get("header") or P["header"]))


def validate(man):
    """Problems of a manifest: unique ids, kind main|supp, a supplementary figure's `of` a main figure, use
    scheme|parts, valid part sources, built parts with file, build and inputs."""
    probs = []
    figs = man.get("figures") or []
    ids = [f.get("id") for f in figs if isinstance(f, dict)]
    if len(ids) != len(figs) or any(not isinstance(i, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", i) for i in ids):
        probs.append("every figure needs an `id` of letters, digits, '-' or '_'")
    dup = sorted({i for i in ids if ids.count(i) > 1})
    if dup:
        probs.append(f"repeated figure ids: {', '.join(map(str, dup))}")
    mains = {f.get("id") for f in figs if isinstance(f, dict) and f.get("kind") == "main"}
    for f in figs:
        if not isinstance(f, dict):
            continue
        fid = f.get("id")
        if f.get("kind") not in ("main", "supp"):
            probs.append(f"{fid}: kind must be main or supp")
        if f.get("kind") == "supp" and f.get("of") not in mains:
            probs.append(f"{fid}: `of` must name a main figure (got {f.get('of')!r})")
        if f.get("use", "parts") not in ("scheme", "parts"):
            probs.append(f"{fid}: use must be scheme or parts")
        for i, part in enumerate(f.get("parts") or []):
            if not isinstance(part, dict) or part.get("source", "built") not in SOURCES:
                probs.append(f"{fid} part {i}: source must be one of {', '.join(SOURCES)}")
                continue
            src = part.get("source", "built")
            if src == "built" and not (part.get("file") and part.get("build") and part.get("inputs")):
                probs.append(f"{fid} part {i}: a built part needs file, build and inputs")
            if src == "external" and not part.get("file"):
                probs.append(f"{fid} part {i}: an external part needs file")
        for w in ("text_waiver", "dpi_waiver"):
            if f.get(w) is not None and not (isinstance(f[w], dict) and f[w].get("note")):
                probs.append(f"{fid}: {w} needs its floor and a note (who accepted it, when, why)")
    return probs


def figure(man, fid):
    for f in man["figures"]:
        if f["id"] == fid:
            return f
    raise UserFixableError(f"no figure '{fid}' in {man.get('_path')}; ids: {', '.join(f['id'] for f in man['figures'])}")


def numbers(man):
    """{id: number string} in manifest order: main 1, 2, ...; supplementary S + main number (S2a, S2b when one main
    figure has several); a trailing * for drafts."""
    out, n, main_no = {}, 0, {}
    for f in man["figures"]:
        if f["kind"] == "main":
            n += 1
            main_no[f["id"]] = str(n)
    for f in man["figures"]:
        if f["kind"] == "supp":
            sibs = [g["id"] for g in man["figures"] if g["kind"] == "supp" and g["of"] == f["of"]]
            suffix = "abcdefghijklmnopqrstuvwxyz"[sibs.index(f["id"])] if len(sibs) > 1 else ""
            out[f["id"]] = "S" + main_no[f["of"]] + suffix
        else:
            out[f["id"]] = main_no[f["id"]]
    for f in man["figures"]:
        if f.get("draft"):
            out[f["id"]] += "*"
    return out


def fig_label(fid, panel="", man=None):
    """'Fig. 5B' for figure `fid` (draft star dropped), from the manifest's current order."""
    nums = numbers(man)
    if fid not in nums:
        raise UserFixableError(f"unknown figure id {fid!r}")
    return "Fig. " + nums[fid].rstrip("*") + (panel or "")


def resolve_refs(text, man):
    """{fig:ID} -> 'Fig. 5', {fig:ID:B} -> 'Fig. 5B' (supplementary: 'Fig. S5B'); an unknown id exits 4."""
    nums = numbers(man)

    def sub(m):
        fid, panel = m.group(1), m.group(2) or ""
        if fid not in nums:
            raise UserFixableError(f"unknown figure id {fid!r} in a reference")
        return "Fig. " + nums[fid].rstrip("*") + panel
    return _REF.sub(sub, text)


# ---------------------------------------------------------------- part geometry

def _pypdf():
    try:
        import pypdf
    except ImportError:
        raise UserFixableError("figures check / assemble need pypdf: pip install 'cartoagent[figures]' "
                               "(or pip install pypdf)") from None
    return pypdf


def _rel(man, p):
    p = Path(p)
    return p if p.is_absolute() else man["_root"] / p


def page_parts(man, fig, use=None):
    """The parts a page shows: the figure's `parts` (use parts, the default), or its rough scheme page."""
    use = use or fig.get("use", "parts")
    if use == "scheme":
        sc = fig.get("scheme") or {}
        if "page" not in sc:
            return []
        return [{"source": "scheme", "file": sc.get("file") or man.get("scheme_pdf"), "page": sc["page"],
                 "clip_mm": sc.get("clip_mm")}]
    return fig.get("parts") or []


def part_geometry(man, part):
    """{path, kind pdf|png, page, clip [x0, y0, x1, y1] pt (PDF coordinates), w, h printed pt}; None for a scheme
    part without a file. Raises FileNotFoundError for a missing file."""
    if part.get("source") == "scheme" and not part.get("file"):
        return None
    path = _rel(man, part["file"])
    if not path.exists():
        raise FileNotFoundError(part["file"])
    if path.suffix.lower() == ".pdf":
        pypdf = _pypdf()
        r = pypdf.PdfReader(str(path))
        idx = int(part.get("page", 1)) - 1
        if not 0 <= idx < len(r.pages):
            raise UserFixableError(f"{part['file']} has {len(r.pages)} page(s); page {idx + 1} asked")
        mb = r.pages[idx].mediabox
        x0, y0, x1, y1 = float(mb.left), float(mb.bottom), float(mb.right), float(mb.top)
        if part.get("clip_mm"):                     # mm from the page's top left: x0, y0, x1, y1
            c = [float(v) * MM_PT for v in part["clip_mm"]]
            x0, y0, x1, y1 = x0 + c[0], y1 - c[3], x0 + c[2], y1 - c[1]
        w, h = x1 - x0, y1 - y0
        geo = {"path": path, "kind": "pdf", "page": idx, "clip": [x0, y0, x1, y1], "w": w, "h": h}
    else:
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = None
        with Image.open(path) as im:
            px, py = im.size
            dpi = (im.info.get("dpi") or (None,))[0]
        if part.get("width_mm"):
            w = float(part["width_mm"]) * MM_PT
        elif dpi:
            w = px / float(dpi) * 72
        else:
            raise UserFixableError(f"{part['file']} has no dpi; give width_mm in the manifest")
        geo = {"path": path, "kind": "png", "page": 0, "clip": [0, 0, px, py], "w": w, "h": w * py / px,
               "px": [px, py]}
        return geo
    if part.get("width_mm"):
        s = float(part["width_mm"]) * MM_PT / geo["w"]
        geo["w"], geo["h"] = geo["w"] * s, geo["h"] * s
    return geo


def layout(man, geos, tagged=True):
    """Placed rects (x, y_top, w, h in pt from the page's top left) and the common scale of parts stacked top to
    bottom under the header band; scale < 1 when the stack does not fit the content box. tagged: the page carries
    a header (_tagged); without one its band is not kept free."""
    P = man["page"]
    W, H = P["width_mm"] * MM_PT, P["height_mm"] * MM_PT
    m, gap = {s: v * MM_PT for s, v in margins(P["margin_mm"]).items()}, P["gap_mm"] * MM_PT
    top = page_top(P, tagged) * MM_PT
    avail_w, avail_h = W - (m["left"] + m["right"]), H - top - m["bottom"]
    tot_h = sum(g["h"] for g in geos) + gap * (len(geos) - 1)
    max_w = max([g["w"] for g in geos] or [1])
    scale = min(1.0, avail_w / max_w, avail_h / tot_h if tot_h else 1.0)
    rects, y = [], top
    for g in geos:
        w, h = g["w"] * scale, g["h"] * scale
        rects.append(((W - w) / 2 + (m["left"] - m["right"]) / 2, y, w, h))
        y += h + gap * scale
    return rects, scale


# ---------------------------------------------------------------- measuring a PDF with pypdf

def _mul(a, b):
    """Product of two PDF matrices [a b c d e f] (row-vector convention: a then b)."""
    return [a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3],
            a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3],
            a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5]]


_FORM_DEPTH = 12


def _walk_images(contents, resources, ctm, images, problems, seen, depth=0, where="page"):
    """Every image a content stream paints, at any depth: Image XObjects (`Do`), inline images (BI/ID/EI), and
    those inside Form XObjects (their /Matrix and own /Resources; a form without /Resources uses its parent's).
    Appends {name, px, width_pt, cm} to images (cm: the image's unit square to page space); a part that cannot
    be read is described in problems instead of being skipped silently."""
    from pypdf.generic import ContentStream
    try:
        ops = ContentStream(contents, None).operations if contents is not None else []
    except Exception as e:   # noqa: BLE001 - an unreadable stream is reported, not ignored
        problems.append(f"cannot read the content stream of the {where} ({type(e).__name__})")
        return
    try:
        xobjs = (resources or {}).get("/XObject") or {}
        xobjs = xobjs.get_object()
    except Exception as e:   # noqa: BLE001
        problems.append(f"cannot read the XObject resources of the {where} ({type(e).__name__})")
        xobjs = {}
    stack, cm = [], list(ctm)
    for args, op in ops:
        if op == b"q":
            stack.append(cm)
        elif op == b"Q":
            cm = stack.pop() if stack else cm
        elif op == b"cm" and len(args) == 6:
            cm = _mul([float(a) for a in args], cm)
        elif op == b"INLINE IMAGE":
            st = (args or {}).get("settings") or {}
            w = st.get("/W", st.get("/Width"))
            if w is None:
                problems.append(f"an inline image in the {where} has no width")
            else:
                images.append({"name": "inline", "px": int(w), "width_pt": math.hypot(cm[0], cm[1]), "cm": cm})
        elif op == b"Do" and args:
            name = str(args[0])
            try:
                ref = xobjs.get(name) if hasattr(xobjs, "get") else None
                x = ref.get_object() if ref is not None else None
            except Exception:   # noqa: BLE001
                x = None
            if x is None:
                problems.append(f"XObject {name} in the {where} cannot be read")
                continue
            sub = x.get("/Subtype")
            if sub == "/Image":
                images.append({"name": name, "px": int(x.get("/Width", 0)), "width_pt": math.hypot(cm[0], cm[1]),
                               "cm": cm})
            elif sub == "/Form":
                key = getattr(ref, "idnum", None) or id(x)
                if key in seen or depth >= _FORM_DEPTH:
                    problems.append(f"Form XObject {name} nested too deep or recursive; not followed")
                    continue
                try:
                    mat = [float(v) for v in (x.get("/Matrix") or [1, 0, 0, 1, 0, 0])]
                    fres = x.get("/Resources")
                    fres = fres.get_object() if fres is not None else resources
                except Exception as e:   # noqa: BLE001
                    problems.append(f"cannot read Form XObject {name} ({type(e).__name__})")
                    continue
                _walk_images(x, fres, _mul(mat, cm), images, problems, seen | {key}, depth + 1,
                             where=f"form {name}")


def measure_pdf(path, page=0, clip=None, images=True):
    """Text spans and placed images of one PDF page, read with pypdf.

    spans: [{text, size (pt, as drawn on the page), font, x, y}] for text holding a letter or digit (pure symbols
    such as check marks are icons and are not measured); images: [{name, px (pixel width), width_pt, bbox}],
    including images nested in Form XObjects and inline images; unmeasured: what could not be read (the check
    reports it as a WARN). clip: [x0, y0, x1, y1] pt; only spans whose origin, and images that overlap it, are
    kept. images=False: the text alone."""
    pypdf = _pypdf()
    pg = pypdf.PdfReader(str(path)).pages[page]
    walk = images
    spans, images, raw, problems = [], [], [], []
    try:
        res = pg.get("/Resources")
        res = res.get_object() if res is not None else {}
        if walk:
            _walk_images(pg.get_contents(), res, [1, 0, 0, 1, 0, 0], raw, problems, frozenset())
    except Exception as e:   # noqa: BLE001 - odd page: say so instead of passing silently
        problems.append(f"cannot read the page's images ({type(e).__name__})")
        log.debug("cannot walk the images of %s", path, exc_info=True)
    for im in raw:
        c = im.pop("cm")
        xs = [c[4], c[4] + c[0], c[4] + c[2], c[4] + c[0] + c[2]]
        ys = [c[5], c[5] + c[1], c[5] + c[3], c[5] + c[1] + c[3]]
        bbox = [min(xs), min(ys), max(xs), max(ys)]
        if clip is not None and (bbox[2] <= clip[0] or bbox[0] >= clip[2] or bbox[3] <= clip[1] or bbox[1] >= clip[3]):
            continue
        images.append({**im, "bbox": bbox})

    def inside(x, y):
        return clip is None or (clip[0] - 0.5 <= x <= clip[2] + 0.5 and clip[1] - 0.5 <= y <= clip[3] + 0.5)

    def on_text(text, cm, tm, font_dict, font_size):
        if not text or not any(ch.isalnum() for ch in text):
            return
        m = _mul(list(map(float, tm)), list(map(float, cm)))
        size = float(font_size or 0) * math.hypot(m[2], m[3])
        if size <= 0 or not inside(m[4], m[5]):
            return
        font = ""
        if font_dict:
            font = str(font_dict.get("/BaseFont", "")).lstrip("/")
        spans.append({"text": text.strip(), "size": size, "font": font, "x": m[4], "y": m[5]})

    pg.extract_text(visitor_text=on_text)
    return {"spans": spans, "images": images, "unmeasured": problems}


def _font_ok(font):
    base = font.split("+")[-1]
    return base.startswith("Arial")


# ---------------------------------------------------------------- checks

def check_part(man, part, scale, waiver=None, dpi_waiver=None, geo=None):
    """(issues [(level, message)], metrics) of one part placed at `scale`: printed size within the content box
    (max_width_mm x max_height_mm), vector text present and >= min_pt, fonts (Arial; a WARN, or a FAIL with
    limits.require_arial), images >= min_dpi, and raster text declared with raster_text_pt. waiver / dpi_waiver:
    the floors the owner accepted for that figure."""
    lim = man["limits"]
    min_pt, min_dpi = float(lim["min_pt"]), float(lim["min_dpi"])
    if waiver:
        min_pt = float(waiver["min_pt"])
    if dpi_waiver:
        min_dpi = float(dpi_waiver["min_dpi"])
    issues, met = [], {"scale": round(scale, 3)}
    try:
        g = geo or part_geometry(man, part)
    except FileNotFoundError as e:
        return [("FAIL", f"missing file {e}")], met
    if g is None:
        return [("INFO", "empty page in the scheme")], met
    scheme = part.get("source") == "scheme"
    clip = g["clip"]
    k = (g["w"] / (clip[2] - clip[0])) * scale          # file units -> placed pt
    wmm, hmm = g["w"] * scale / MM_PT, g["h"] * scale / MM_PT
    met["printed_mm"] = f"{wmm:.0f} x {hmm:.0f}"
    own_w, own_h = g["w"] / MM_PT, g["h"] / MM_PT
    if own_w > lim["max_width_mm"] + 0.05 or own_h > lim["max_height_mm"] + 0.05:
        issues.append(("WARN" if scheme else "FAIL",
                       f"{own_w:.0f} x {own_h:.0f} mm is over the {lim['max_width_mm']:g} x {lim['max_height_mm']:g} "
                       "mm content box: build it at its final size"))
    if scale < 0.999:
        issues.append(("WARN", f"shrunk to {scale:.0%} to fit the page (text shrinks with it)"))
    sizes, fonts, dpis = [], set(), []
    if g["kind"] == "pdf":
        meas = measure_pdf(g["path"], g["page"], clip)
        sizes = [s["size"] * k for s in meas["spans"]]
        fonts = {s["font"] for s in meas["spans"] if s["font"]}
        dpis = [im["px"] / (im["width_pt"] * k / 72) for im in meas["images"] if im["width_pt"] * k > 0.5]
        if meas.get("unmeasured"):
            issues.append(("WARN", "image resolution not fully measured: " + "; ".join(meas["unmeasured"][:3])))
    else:
        dpis = [g["px"][0] / (g["w"] * scale / 72)]
    if sizes:
        met["min_pt"] = round(min(sizes), 2)
        small = sum(1 for v in sizes if v < min_pt - 1e-6)
        if small:
            issues.append(("FAIL", f"{small} text span(s) below {min_pt:g} pt at print (smallest {min(sizes):.2f} pt)"))
        bad = sorted(f for f in fonts if not _font_ok(f))
        if bad:
            issues.append(("FAIL" if lim.get("require_arial") else "WARN", "non-Arial fonts: " + ", ".join(bad)))
        met["fonts"] = ", ".join(sorted({f.split("+")[-1] for f in fonts}))
    if part.get("raster_text_pt") is not None:
        v = float(part["raster_text_pt"]) * scale
        met["raster_text_pt"] = round(v, 2)
        if v < min_pt - 1e-6:
            issues.append(("FAIL", f"text drawn into the image is {v:.2f} pt at print (< {min_pt:g})"))
    if dpis:
        met["min_dpi"] = round(min(dpis))
        if min(dpis) < min_dpi - 0.5:
            issues.append(("WARN" if scheme else "FAIL", f"image at {min(dpis):.0f} dpi at print (< {min_dpi:g})"))
    if not sizes and not scheme:
        issues.append(("FAIL", "no vector text: panel letters, titles and labels must be editable text, not pixels"))
    if scheme:
        issues.append(("INFO", "rough scheme placeholder"))
    return issues, met


def check_figure(man, fig, use=None):
    """[(part, issues, metrics)] of the figure's page parts, at the scale the page places them."""
    parts = page_parts(man, fig, use)
    out, geos = [], []
    for p in parts:
        try:
            g = part_geometry(man, p)
        except FileNotFoundError as e:
            out.append((p, [("FAIL", f"missing file {e}")], {}))
            return out
        geos.append(g)
    placed = [g for g in geos if g]
    if not placed:
        return [(p, [("INFO", "nothing to place")], {}) for p in parts]
    _, scale = layout(man, placed, _tagged(man, fig))
    for p, g in zip(parts, geos):
        iss, met = check_part(man, p, scale, fig.get("text_waiver"), fig.get("dpi_waiver"), geo=g)
        if fig.get("text_waiver"):
            iss.append(("INFO", f"owner waiver: text floor {fig['text_waiver']['min_pt']} pt "
                                f"({fig['text_waiver']['note']})"))
        if fig.get("dpi_waiver"):
            iss.append(("INFO", f"owner waiver: image floor {fig['dpi_waiver']['min_dpi']} dpi "
                                f"({fig['dpi_waiver']['note']})"))
        out.append((p, iss, met))
    return out


def verdict(results):
    levels = [lv for _, iss, _ in results for lv, _ in iss]
    return "FAIL" if "FAIL" in levels else "WARN" if "WARN" in levels else "pass"


# ---------------------------------------------------------------- build record and stale detection

def out_dir(man):
    """The folder of the manifest's own outputs: its `out_dir:` key, else results/figures; in a Runbook in the
    notebook layout the default is summary/results/figures (cartoagent.item_notebook.default_out_dir)."""
    if man.get("out_dir"):
        return _rel(man, man["out_dir"])
    from cartoagent import item_notebook
    return _rel(man, item_notebook.default_out_dir(man["_root"], OUT_DIR))


def record_path(man):
    return _rel(man, man["record"]) if man.get("record") else out_dir(man) / "build_record.json"


def _files(man, patterns):
    root, seen = man["_root"], []
    for pat in patterns:
        hits = sorted(glob.glob(str(root / pat), recursive=True)) or [str(root / pat)]
        for h in hits:
            if os.path.isdir(h):
                for d, _, fs in os.walk(h):
                    seen += [os.path.join(d, f) for f in fs]
            elif os.path.exists(h):
                seen.append(h)
            else:
                raise UserFixableError(f"input {pat} does not exist")
    return sorted(set(seen))


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def inputs_sha(man, part):
    h = hashlib.sha256()
    for f in _files(man, part.get("inputs") or []):
        h.update(os.path.relpath(f, man["_root"]).encode() + b"\0" + sha_file(f).encode() + b"\n")
    return h.hexdigest()


def load_record(man):
    p = record_path(man)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {}


def save_record(man, rec):
    p = record_path(man)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rec, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    return p


def part_key(fig, i):
    return f"{fig['id']}#{i}"


def freshness(man, fig, rec):
    """'stale' / 'unrecorded' / 'ok' / 'external' / '-' for the figure's built parts: stale when an input or the
    output changed since the build was recorded, or the output is missing."""
    states = []
    for i, p in enumerate(fig.get("parts") or []):
        if p.get("source", "built") != "built":
            states.append("external")
            continue
        r = rec.get(part_key(fig, i))
        out = _rel(man, p["file"])
        if not r:
            states.append("unrecorded")
        elif not out.exists() or r["inputs_sha"] != inputs_sha(man, p) or r["output_sha"] != sha_file(out):
            states.append("stale")
        else:
            states.append("ok")
    for s in ("stale", "unrecorded", "ok", "external"):
        if s in states:
            return s
    return "-"


def record_part(man, rec, fig, i, p, built):
    from cartoagent import tools
    rec[part_key(fig, i)] = {
        "file": p["file"], "inputs_sha": inputs_sha(man, p), "output_sha": sha_file(_rel(man, p["file"])),
        "commit_before": tools.git_commit(man["_root"]), "date": _dt.date.today().isoformat(), "built": built}


def build_commands(part):
    """The part's build commands as argument lists: one string (split like a shell line, without shell syntax)
    or a list of strings, one command each."""
    cmds = [part["build"]] if isinstance(part["build"], str) else list(part["build"])
    out = []
    for c in cmds:
        argv = shlex.split(c) if isinstance(c, str) else [str(x) for x in c]
        if any(t in ("|", "&&", "||", ";", ">", ">>", "<") for t in argv):
            raise UserFixableError(f"build command '{c}' uses shell syntax; put it in a script and build with "
                                   "`bash <script>`")
        out.append(argv)
    return out


def _own_interpreter(argv):
    """`python`, `python3` and `cartoagent` at the start of a build command mean those of this installation: the
    first `python` on PATH can be another program's (a module system, another environment), without cartoagent."""
    import sys
    if argv and argv[0] in ("python", "python3"):
        return [sys.executable, *argv[1:]]
    if argv and argv[0] == "cartoagent":
        return [sys.executable, "-m", "cartoagent", *argv[1:]]
    return argv


def build(man, ids=None, stale_only=False, force=False):
    """Run the build commands of the built parts (of `ids`, or the stale ones) from the manifest's folder and record
    them. A figure on hold is skipped unless force. Returns [{figure, part, commands, status}]."""
    from cartoagent import tools
    rec, done = load_record(man), []
    known = {f["id"] for f in man["figures"]}
    for fid in ids or []:
        if fid not in known:
            raise UserFixableError(f"no figure '{fid}' in the manifest")
    for f in man["figures"]:
        if ids and f["id"] not in ids:
            continue
        if stale_only and freshness(man, f, rec) not in ("stale", "unrecorded"):
            continue
        if f.get("hold") and not force:
            log.warning("%s is on hold (%s): not rebuilt", f["id"], f["hold"])
            done.append({"figure": f["id"], "status": "hold", "hold": f["hold"]})
            continue
        for i, p in enumerate(f.get("parts") or []):
            if p.get("source", "built") != "built":
                continue
            cmds = build_commands(p)
            for argv in cmds:
                log.info("[%s] $ %s", f["id"], shlex.join(argv))
                tools.run(_own_interpreter(argv), cwd=str(man["_root"]))
            if not tools.is_dry_run():
                if not _rel(man, p["file"]).exists():
                    raise UserFixableError(f"{f['id']}: the build ran but {p['file']} is missing")
                record_part(man, rec, f, i, p, True)
            done.append({"figure": f["id"], "part": i, "file": p["file"],
                         "commands": [shlex.join(a) for a in cmds], "status": "built"})
    if not tools.is_dry_run():
        save_record(man, rec)
    return done


def record(man, ids):
    """Record the already-built parts of `ids` as current (their outputs were just made by hand or by run.sh)."""
    rec, done = load_record(man), []
    for fid in ids:
        f = figure(man, fid)
        for i, p in enumerate(f.get("parts") or []):
            if p.get("source", "built") == "built":
                if not _rel(man, p["file"]).exists():
                    raise UserFixableError(f"{fid}: {p['file']} does not exist; build it first")
                record_part(man, rec, f, i, p, False)
                done.append(part_key(f, i))
    save_record(man, rec)
    return done


# ---------------------------------------------------------------- assembly (pypdf)

def _png_pdf(path, w_pt, h_pt):
    """A one-page PDF (bytes) of a PNG at w x h pt, every pixel kept, no creation date."""
    import matplotlib
    import numpy as np
    from matplotlib.figure import Figure
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    with Image.open(path) as im:
        arr = np.asarray(im.convert("RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB"))
    with matplotlib.rc_context({"image.interpolation": "none", "image.resample": False}):
        fig = Figure(figsize=(w_pt / 72, h_pt / 72))
        ax = fig.add_axes([0, 0, 1, 1])
        ax.imshow(arr, interpolation="none", aspect="auto")
        ax.set_axis_off()
        buf = io.BytesIO()
        fig.savefig(buf, format="pdf", metadata=SAVE_METADATA["pdf"])
    return buf.getvalue()


def _header_pdf(man, text):
    """A page-sized PDF (bytes) holding only the header: `text` right-aligned in a grey box in the top band, or
    (header_place: margin) in a box inside the margins."""
    import matplotlib
    from matplotlib.figure import Figure
    from matplotlib.patches import Rectangle
    from PIL import Image, ImageColor
    P = man["page"]
    W, H = P["width_mm"], P["height_mm"]
    if P.get("header_place", "edge") == "margin":
        rec, dpi, buf = Recorder(Image.new("RGB", (1, 1))), 600, io.BytesIO()
        draw_tag(rec, _header_tag(P, text, dpi))
        vector_pdf(buf, (int(round(W * MM_IN * dpi)), int(round(H * MM_IN * dpi))), dpi, rec.ops, transparent=True,
                   literal=True)
        return buf.getvalue()
    # 0.851 is the grey of a page that names no colour
    fill = [v / 255 for v in ImageColor.getrgb(P["header_fill"])[:3]] if "header_fill" in P else (0.851, 0.851, 0.851)
    ink = [v / 255 for v in ImageColor.getrgb(P["header_color"])[:3]] if "header_color" in P else "black"
    with matplotlib.rc_context(print_rc()):
        fig = Figure(figsize=(W * MM_IN, H * MM_IN))
        fig.patch.set_alpha(0)
        pad = P["header_pad_mm"]
        tw = text_mm(text, P["header_pt"], weight="bold")
        x0 = W - tw - 2 * pad
        fig.add_artist(Rectangle((x0 / W, 1 - P["header_mm"] / H), 1 - x0 / W, P["header_mm"] / H,
                                 transform=fig.transFigure, facecolor=fill, edgecolor="none"))
        fig.text(1 - pad / W, 1 - (P["header_mm"] - pad * 0.6) / H, text, ha="right", va="baseline",
                 size=P["header_pt"], weight="bold", color=ink)
        buf = io.BytesIO()
        fig.savefig(buf, format="pdf", metadata=SAVE_METADATA["pdf"], transparent=True)
    return buf.getvalue()


def _source_page(man, part, g):
    pypdf = _pypdf()
    if g["kind"] == "png":
        page = pypdf.PdfReader(io.BytesIO(_png_pdf(g["path"], g["w"], g["h"]))).pages[0]
        return page, [0, 0, g["w"], g["h"]]
    page = pypdf.PdfReader(str(g["path"])).pages[g["page"]]
    page.cropbox = pypdf.generic.RectangleObject(g["clip"])      # merge clips to it
    return page, g["clip"]


def assemble(man, out, scheme_all=False, proof_dir=None, proof_dpi=150):
    """One PDF page per figure, in manifest order: the page's parts stacked under the header ('Figure 3', 'Figure
    S2a'; a figure's own `header:` replaces the page's), scaled down only when they do not fit. With the page's
    header_place: none there is no header and no room for one. Same bytes on every run. proof_dir: also one PNG per
    page, put together from each part's PNG (a PDF part's PNG beside it, same name), to look at."""
    pypdf = _pypdf()
    from pypdf import PageObject, Transformation
    nums = numbers(man)
    P = man["page"]
    W, H = P["width_mm"] * MM_PT, P["height_mm"] * MM_PT
    writer = pypdf.PdfWriter()
    pages = []
    for f in man["figures"]:
        page = PageObject.create_blank_page(width=W, height=H)
        parts = page_parts(man, f, "scheme" if scheme_all else None)
        geos = []
        for p in parts:
            try:
                g = part_geometry(man, p)
            except FileNotFoundError as e:
                raise UserFixableError(f"{f['id']}: missing part file {e}") from None
            if g:
                geos.append((p, g))
        rects, tagged = [], _tagged(man, f)
        if geos:
            rects, scale = layout(man, [g for _, g in geos], tagged)
            if scale < 0.999:
                log.warning("%s: parts shrunk to %.0f%% to fit the page", f["id"], 100 * scale)
            for (p, g), (x, ytop, w, h) in zip(geos, rects):
                src, clip = _source_page(man, p, g)
                s = w / (clip[2] - clip[0])
                t = Transformation().translate(-clip[0], -clip[1]).scale(s, s).translate(x, H - ytop - h)
                page.merge_transformed_page(src, t)
        head = str(f.get("header") or P["header"]).format(num=nums[f["id"]]) if tagged else None
        if tagged:
            page.merge_page(pypdf.PdfReader(io.BytesIO(_header_pdf(man, head))).pages[0])
        writer.add_page(page)
        pages.append({"figure": f["id"], "number": nums[f["id"]], "header": head,
                      "shows": "scheme" if (scheme_all or f.get("use", "parts") == "scheme") else "parts",
                      "parts": [str(p.get("file")) for p, _ in geos],
                      "proof_parts": list(zip([p for p, _ in geos], [g for _, g in geos], rects))})
    writer.add_metadata({"/Title": str(man.get("title") or ""), "/Creator": "cartoagent figures assemble",
                         "/Producer": "pypdf"})
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    writer.write(buf)
    out.write_bytes(buf.getvalue())
    proofs = []
    if proof_dir:
        proofs = _proofs(man, pages, Path(proof_dir), proof_dpi)
    for pg in pages:
        pg.pop("proof_parts", None)
    return {"pdf": str(out), "pages": pages, "proofs": proofs}


def _part_png(man, part, g):
    if g["kind"] == "png":
        return g["path"]
    png = g["path"].with_suffix(".png")
    return png if png.exists() and part.get("source") != "scheme" and not part.get("clip_mm") else None


def _proofs(man, pages, folder, dpi):
    """page_01.png ... at `dpi`: each part's PNG resized into its placed box, the header drawn with Pillow."""
    from PIL import Image, ImageDraw
    Image.MAX_IMAGE_PIXELS = None
    P = man["page"]
    k = dpi / 72.0
    W, H = int(round(P["width_mm"] * MM_PT * k)), int(round(P["height_mm"] * MM_PT * k))
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for n, pg in enumerate(pages, 1):
        im = Image.new("RGB", (W, H), "white")
        d = ImageDraw.Draw(im)
        for part, g, (x, ytop, w, h) in pg["proof_parts"]:
            box = [int(round(x * k)), int(round(ytop * k)), int(round((x + w) * k)), int(round((ytop + h) * k))]
            png = _part_png(man, part, g)
            if png is None:
                d.rectangle(box, fill=(235, 235, 235), outline=(160, 160, 160))
                d.text((box[0] + 4, box[1] + 4), f"no PNG beside {part.get('file')}", fill=(85, 85, 85),
                       font=pil_font(7 * k))
                continue
            with Image.open(png) as src:
                im.paste(src.convert("RGB").resize((max(1, box[2] - box[0]), max(1, box[3] - box[1])),
                                                   Image.LANCZOS), box[:2])
        if pg["header"] is not None and P.get("header_place", "edge") == "margin":
            draw_tag(Recorder(im), _header_tag(P, pg["header"], dpi))
        elif pg["header"] is not None:
            f = pil_font(P["header_pt"] * k, bold=True)
            tw, pad = d.textlength(pg["header"], font=f), P["header_pad_mm"] * MM_PT * k
            hb = P["header_mm"] * MM_PT * k
            d.rectangle([W - tw - 2 * pad, 0, W, hb], fill=P.get("header_fill", TAG_FILL))
            d.text((W - pad - tw, hb - pad * 0.6), pg["header"], fill=P.get("header_color", "black"), font=f,
                   anchor="ls")
        p = folder / f"page_{n:02d}.png"
        im.save(p, dpi=(dpi, dpi))
        out.append(str(p))
    return out


# ---------------------------------------------------------------- display items listed in the manifest

ITEMS_KEY = "items"
_ITEMS_HEADER = ("# Display items (cartoagent figures add | remove | rename | verify): each has its folder "
                 "items/<name>/;\n# paths relative to this file's folder.\n")


def manifest_items(path):
    """The `items:` list of a manifest file ([] when the file or the key is missing)."""
    import yaml
    p = Path(path)
    if not p.is_file():
        return []
    try:
        doc = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        raise UserFixableError(f"{p}: not valid YAML: {e}") from None
    items = doc.get(ITEMS_KEY) if isinstance(doc, dict) else None
    return [dict(i) for i in items or [] if isinstance(i, dict)]


def write_manifest_items(path, items):
    """Replace the top-level `items:` block of the manifest with `items` (every other line, comments included,
    stays as written); create the manifest when missing."""
    import yaml
    p = Path(path)
    text = p.read_text(encoding="utf-8") if p.is_file() else "figures: []\n"
    lines = text.splitlines(keepends=True)
    start = next((i for i, ln in enumerate(lines) if re.match(rf"{ITEMS_KEY}\s*:", ln)), None)
    block = yaml.safe_dump({ITEMS_KEY: [{k: v for k, v in i.items() if v is not None} for i in items]},
                           sort_keys=False, allow_unicode=True, default_flow_style=False)
    if start is None:
        if text and not text.endswith("\n"):
            text += "\n"
        new = text + ("\n" if text.strip() else "") + _ITEMS_HEADER + block
    else:
        end = next((j for j in range(start + 1, len(lines)) if re.match(r"[^\s-]", lines[j])), len(lines))
        new = "".join(lines[:start]) + block + "".join(lines[end:])
    doc = yaml.safe_load(new)
    if not isinstance(doc, dict) or [dict(i) for i in doc.get(ITEMS_KEY) or []] != \
            [{k: v for k, v in i.items() if v is not None} for i in items]:
        raise UserFixableError(f"{p}: could not rewrite its `items:` list safely; edit it by hand")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(new, encoding="utf-8")
    return p


# ---------------------------------------------------------------- status and legends

def status_rows(man):
    """One row per figure: number, id, title, what its page shows, its parts' sources, build freshness, the print
    check verdict and what is next (hold, awaiting, approval)."""
    nums, rec, rows = numbers(man), load_record(man), []
    for f in man["figures"]:
        parts = f.get("parts") or []
        kinds = ", ".join(sorted({p.get("source", "built") for p in parts})) or "none yet"
        if parts:
            res = check_figure(man, f, "parts")
            v = verdict(res)
            mins = [m.get("min_pt") or m.get("raster_text_pt") for _, _, m in res]
            mins = [x for x in mins if x is not None]
            if f.get("text_waiver") and v != "FAIL":
                v += f" (owner waiver: text >= {f['text_waiver']['min_pt']} pt)"
            if f.get("dpi_waiver") and v != "FAIL":
                v += f" (owner waiver: images >= {f['dpi_waiver']['min_dpi']} dpi)"
            if mins:
                v += f" (min text {min(mins):.1f} pt)"
            dpis = [m["min_dpi"] for _, _, m in res if "min_dpi" in m]
            if dpis:
                v += f", {min(dpis)} dpi"
        else:
            v = "-"
        use = f.get("use", "parts")
        shows = ("current version" if use == "parts" else "rough scheme") + \
            (f", approved {str(f['approved']).split()[0]}" if f.get("approved") else "")
        if f.get("hold"):
            nxt = "HOLD: " + str(f["hold"])
        elif f.get("awaiting"):
            nxt = "awaiting " + str(f["awaiting"])
        elif use == "parts" and parts and not f.get("approved"):
            nxt = "owner review (not approved)"
        else:
            nxt = ""
        rows.append({"number": nums[f["id"]], "id": f["id"], "title": f.get("title", ""), "shows": shows,
                     "parts": kinds, "built": freshness(man, f, rec), "check": v, "next": nxt})
    return rows


def status_markdown(rows, manifest_name="figures.yaml"):
    lines = ["| Fig | id | title | page shows | final parts | built | check at print | next |",
             "|---|---|---|---|---|---|---|---|"]
    lines += [f"| {r['number']} | `{r['id']}` | {r['title']} | {r['shows']} | {r['parts']} | {r['built']} | "
              f"{r['check']} | {r['next']} |" for r in rows]
    table = "\n".join(lines)
    head = ("# Figures: status\n\nGenerated by `cartoagent figures status --write` from `" + manifest_name +
            "`; do not edit by hand. *page shows*: what the assembled PDF puts on the page. *built*: ok = the "
            "output matches its recorded inputs; stale = an input or the output changed since. *check at print*: "
            "size, text size, fonts and image resolution at the size the figure is printed.\n\n")
    return table, head + table + "\n"


# the kind word `cartoagent plot` puts between an item's prefix and the extension (<prefix>.<kind>.pdf)
PLOT_KINDS = ("panel", "composition", "crosstab", "markers", "similarity", "de", "dotplot", "da", "ceiling",
              "profile", "marker-shares", "verdicts", "sankey")


def caption_for(path):
    """The caption file of a display-item part: the part's file name without its .pdf/.png/.svg extension, then
    .caption.md (`overview.panel.pdf` -> `overview.panel.caption.md`; `fig.v2.pdf` -> `fig.v2.caption.md`). When that
    is missing and the name ends in a plot kind (.panel, .dotplot, ...), the item prefix without the kind
    (`overview.caption.md`). None when neither exists."""
    path = Path(path)
    stem = path.name[:-len(path.suffix)] if path.suffix.lower() in (".pdf", ".png", ".svg") else path.name
    cands = [path.with_name(stem + ".caption.md")]
    head, dot, kind = stem.rpartition(".")
    if dot and head and kind in PLOT_KINDS:
        cands.append(path.with_name(head + ".caption.md"))
    return next((c for c in cands if c.exists()), None)


def _legend_entries(man, f):
    lg = f.get("legend")
    if lg:
        return lg if isinstance(lg, list) else [lg]
    found = []                                   # default: each part's caption file (caption_for), when present
    for p in f.get("parts") or []:
        if p.get("file"):
            cap = caption_for(_rel(man, p["file"]))
            if cap is not None:
                found.append({"file": os.path.relpath(cap, man["_root"])})
    return found


def legends(man):
    """Markdown of every figure's legend in manifest order, figure references resolved."""
    nums, blocks = numbers(man), []
    for f in man["figures"]:
        head = f"## Figure {nums[f['id']]}" + (f" | {f['title']}" if f.get("title") else "")
        entries = _legend_entries(man, f)
        if not entries:
            blocks.append(head + "\n\n(legend not written yet)\n")
            continue
        texts = []
        for part in entries:
            path = _rel(man, part["file"])
            if not path.exists():
                raise UserFixableError(f"{f['id']}: legend file {part['file']} does not exist")
            txt = path.read_text(encoding="utf-8")
            if part.get("section"):
                m = re.search(r"^## [^\n]*" + re.escape(part["section"]) + r"[^\n]*\n(.*?)(?=^## |\Z)", txt,
                              re.S | re.M)
                if not m:
                    raise UserFixableError(f"{f['id']}: section {part['section']!r} not found in {part['file']}")
                txt = m.group(1)
            texts.append(txt.strip())
        src = ", ".join(part["file"] for part in entries)
        blocks.append(head + f"\n\n<!-- from {src} -->\n" + resolve_refs("\n\n".join(texts), man) + "\n")
    return ("# Figure legends (assembled)\n\nGenerated by `cartoagent figures legends` from each figure's legend "
            "file; figure numbers follow the manifest.\n\n" + "\n".join(blocks))
