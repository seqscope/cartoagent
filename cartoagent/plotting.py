"""matplotlib helpers for publication-style figures: style, mm sizes, PDF+PNG save, scale bars, legends,
dot matrices and alluvial (Sankey) diagrams.

Conventions: sizes in mm (`mm(w, h)` -> inches); fonts 6-7 pt Arial (Helvetica, then DejaVu Sans
as fallback); PDFs embed TrueType (fonttype 42) so text stays editable; PNGs are 300 dpi.
Color tables are the `colors.py` format (`K name hex r g b`). Missing (unlabeled) is light grey,
lumped "other" is mid grey; neither is ever a label color from the table.
Dot plots: colour = log2 enrichment (diverging, centred at 0), dot area = share (of the gene's molecules
within the method; never scaled across methods); see `dot_matrix`.
Label text (`label_text`): K, name, K:name, or for label groups members:name ('10, 37 Macrophage') and
'name (members)', with an optional cap on the member list ('+n') and gene lists in parentheses cut to N genes.
"""

import logging
import os
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch, Rectangle  # noqa: E402

from cartoagent import colors as colmod  # noqa: E402
from cartoagent import lite as _lite  # noqa: E402

log = logging.getLogger("cartoagent")
logging.getLogger("fontTools").setLevel(logging.WARNING)   # subsetting chatter at INFO

# The figure style and the drawing helpers several plots share are cartoagent-lite's (`cartoagent_lite.figstyle`;
# docs/adr/0022-cartoagent-lite-is-the-base.md): the names below are lite's own objects, kept once.
_fs = _lite.load("figstyle", needs=("style", "dot_matrix", "label_text", "size_handles", "save_figure",
                                   "add_axes_mm", "swatch_edge", "paged"))
MM = _fs.MM
FONT_SIZE = _fs.FONT_SIZE
FONTS = _fs.FONTS
OTHER_COLOR = _fs.OTHER_COLOR       # lumped labels
MASK_COLOR = _fs.MASK_COLOR         # masked heatmap cells
INK = _fs.INK
MUTED = _fs.MUTED
DIV_CMAP = _fs.DIV_CMAP             # polarity: blue - light - red, centred at 0
MEMBER_MODES = _fs.MEMBER_MODES     # label groups: '10, 37 Macrophage', 'Macrophage (10, 37)'
LABEL_MODES = _fs.LABEL_MODES
cmap = _fs.cmap
mm = _fs.mm
pick_font = _fs.pick_font
_STYLED = _fs._STYLED               # the same list: figure() keeps the font size of the last style() call
style = _fs.style
_GENE_TOKEN = _fs._GENE_TOKEN
shorten_genes = _fs.shorten_genes
members_text = _fs.members_text
label_text = _fs.label_text
size_handles = _fs.size_handles
SIZE_SCALES = _fs.SIZE_SCALES
DOT_SIZE_SCALES = _fs.DOT_SIZE_SCALES
dot_area_fraction = _fs.dot_area_fraction
dot_matrix = _fs.dot_matrix

MISSING_COLOR = "#e6e6e6"   # unlabeled share
SEQ_CMAP = "Blues"          # magnitude: one hue, light -> dark


def figure(width_mm, height_mm, **kw):
    """New styled figure of the given size in mm, in the font size of the last style() call (the default size
    when style was not called): a command's --font-size holds for every figure it makes."""
    style(_STYLED[0])
    return plt.figure(figsize=mm(width_mm, height_mm), **kw)


def save_figure(fig, out_prefix, dpi=300, formats=("pdf", "png"), close=True, native_pdf_images=False, trim=None):
    """Save <out_prefix>.pdf (vector, TrueType fonts) and .png (dpi). Returns the paths.
    native_pdf_images: the PDF embeds every image at its own pixel size (interpolation 'none'; vector
    backends then skip resampling to dpi), the PNG keeps each image's interpolation.
    trim: a cartoagent.trim.Trim (--trim): every file is cut to the box of what is drawn plus its margin,
    instead of the tight box with a 0.02 in margin; trim.report then holds the size written."""
    from cartoagent import figspec, trim as T
    trim = trim or T.active()
    figspec.apply(fig, final=True, prefix=out_prefix)      # --text / texts: of a figure spec (nothing without)
    cut = dict(bbox_inches="tight", pad_inches=0.02)
    if trim:
        T.box(fig, dpi, trim)
    paths = []
    Path(out_prefix).parent.mkdir(parents=True, exist_ok=True)
    images = [im for ax in fig.axes for im in ax.get_images()] if native_pdf_images else []
    with _fs.paged(fig) as bg:   # --page: white, or black with the neutral colours swapped (cartoagent.page)
        for fmt in formats:
            p = Path(f"{out_prefix}.{fmt}")
            keep = [im.get_interpolation() for im in images]
            if fmt == "pdf":
                for im in images:
                    im.set_interpolation("none")
            # With SOURCE_DATE_EPOCH set (a notebook step sets it) the SVG gets fixed element ids, so two runs give
            # the same bytes; matplotlib makes new ids at every run otherwise.
            salt = {"svg.hashsalt": "cartoagent"} if fmt == "svg" and os.environ.get("SOURCE_DATE_EPOCH") else {}
            if trim:             # the PDF and SVG have a box of their own: no letter of theirs is cut (trim.box)
                cut = dict(bbox_inches=T.page(trim, fmt), pad_inches=0)
            with plt.rc_context(salt):
                fig.savefig(p, dpi=dpi, facecolor=bg, **cut,
                            metadata={"Creator": "cartoagent"} if fmt == "pdf" else None)
            for im, ip in zip(images, keep):
                im.set_interpolation(ip)
            paths.append(str(p))
    if close:
        plt.close(fig)
    return paths


# ---------------------------------------------------------------- colors and labels

def read_colors(path, layer=None):
    """Color table from a TSV (see colors.read_layer_colors: K/name/hex tables with an optional
    `layer` column, cartloader -rgb.tsv, `R G B Color_hex Name` cmap)."""
    return colmod.read_layer_colors(path, layer=layer)


def color_map(table):
    """K -> hex from a color table."""
    return {int(k): h for k, h in zip(table["K"], table["hex"])}


def name_map(table):
    return {int(k): str(n) for k, n in zip(table["K"], table["name"])}


def color_for(table, k, default=colmod.MISSING_HEX):
    """Hex color of label k (table may be a DataFrame or a K->hex dict)."""
    cmap = table if isinstance(table, dict) else color_map(table)
    return cmap.get(int(k), default)


def colors_for(table, ks, default=colmod.MISSING_HEX):
    cmap = table if isinstance(table, dict) else color_map(table)
    return [cmap.get(int(k), default) for k in ks]


def is_dark(hex_color):
    """True if white text reads better than black on this color (relative luminance)."""
    r, g, b = (c / 255 for c in colmod.hex_to_rgb(hex_color))
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b)]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2] < 0.25


def text_color(hex_color):
    return "white" if is_dark(hex_color) else "black"


def generated_colors(ks):
    """K-indexed palette for a layer without a color table (palette(max K + 1))."""
    ks = sorted({int(k) for k in ks if int(k) >= 0})
    n = (max(ks) + 1) if ks else 0
    pal = colmod.palette(n)
    return colmod.make_table(ks, [pal[k] for k in ks])


# ---------------------------------------------------------------- legends and scale bars

def legend_handles(entries, marker="s"):
    """entries: [(label, hex)] -> legend handles (squares by default, 'o' for dots)."""
    if marker == "s":
        return [Patch(facecolor=c, edgecolor=_swatch_edge(c), lw=0.4, label=lab) for lab, c in entries]
    return [Line2D([], [], ls="", marker=marker, markersize=4, markerfacecolor=c,
                   markeredgecolor=_swatch_edge(c), markeredgewidth=0.4, label=lab) for lab, c in entries]


_swatch_edge = _fs.swatch_edge   # a thin grey edge for near-white swatches (cartoagent-lite's figstyle)


def categorical_legend(ax, table, ks=None, mode="K:name", title=None, ncol=None, loc="upper left",
                       bbox_to_anchor=None, extra=(), marker="s", max_rows=24, members=None, max_members=None,
                       name_genes=None, **kw):
    """Legend for a color table on `ax` (a free axes is turned off). `ks` selects and orders the
    labels (default: all rows by K); `extra` appends [(label, hex)] such as other/missing; members,
    max_members, name_genes: as table_entries."""
    entries = table_entries(table, ks, mode, members, max_members, name_genes) + list(extra)
    if ncol is None:
        ncol = max(1, -(-len(entries) // max_rows))
    if not ax.has_data() and not ax.images:
        ax.set_axis_off()
    return ax.legend(handles=legend_handles(entries, marker), title=title, ncol=ncol, loc=loc,
                     bbox_to_anchor=bbox_to_anchor, alignment="left", **kw)


def nice_length(x):
    """Largest 1/2/5 x 10^n not above x (scale bar lengths)."""
    if x <= 0:
        return 0
    e = 10 ** np.floor(np.log10(x))
    for m in (5, 2, 1):
        if m * e <= x:
            return float(m * e)
    return float(e)


def scale_bar(ax, length=None, units_per_um=1.0, loc="lower right", color="white", label=True,
              frac=0.25, pad=0.04, lw=1.5, fontsize=None, label_suffix=None):
    """Draw a horizontal scale bar on an axes whose data units are `1/units_per_um` µm (data
    coordinates in µm by default; an expansion assay's Catalog units are 1/E tissue µm, so pass
    units_per_um=E). `length` in µm, default a 1/2/5 length near `frac` of the axes width.
    label_suffix: text after the length (e.g. 'expansion-corrected (3x)'). Returns the length in µm."""
    x0, x1 = sorted(ax.get_xlim())
    y0, y1 = ax.get_ylim()
    width_um = (x1 - x0) / units_per_um
    length = length or nice_length(width_um * frac)
    L = length * units_per_um
    h = abs(y1 - y0)
    right = "right" in loc
    lower = "lower" in loc
    xs = (x1 - pad * (x1 - x0) - L) if right else (x0 + pad * (x1 - x0))
    # y axis may be inverted (image convention); place relative to the visual bottom/top
    vis_bottom, vis_top = (max(y0, y1), min(y0, y1)) if ax.yaxis_inverted() else (min(y0, y1), max(y0, y1))
    sgn = -1 if ax.yaxis_inverted() else 1
    yb = vis_bottom + sgn * pad * h if lower else vis_top - sgn * (pad + 0.06) * h
    ax.plot([xs, xs + L], [yb, yb], color=color, lw=lw, solid_capstyle="butt", zorder=10)
    if label:
        txt = f"{length:g} µm" + (f", {label_suffix}" if label_suffix else "")
        ax.text(xs + L / 2, yb + sgn * 0.015 * h, txt, color=color, ha="center", va="bottom",
                fontsize=fontsize or plt.rcParams["xtick.labelsize"], zorder=10)
    return length


def color_strip(ax, hexes, orientation="vertical"):
    """Thin strip of colors (marginal annotation of a heatmap), one cell per entry."""
    n = len(hexes)
    for i, c in enumerate(hexes):
        xy = (0, i) if orientation == "vertical" else (i, 0)
        ax.add_patch(Rectangle(xy, 1, 1, facecolor=c, edgecolor="white", lw=0.3))
    if orientation == "vertical":
        ax.set_xlim(0, 1)
        ax.set_ylim(n, 0)
    else:
        ax.set_xlim(0, n)
        ax.set_ylim(1, 0)
    ax.set_xticks([])
    ax.set_yticks([])
    for s in ax.spines.values():
        s.set_visible(False)
    return ax


def size_legend(ax, values, to_size, fmt="{:g}", title=None, loc="upper left", bbox_to_anchor=None, **kw):
    """Legend of dot sizes: `to_size(v)` gives the scatter `s` (points^2)."""
    handles = size_handles(values, to_size, fmt)
    return ax.legend(handles=handles, title=title, loc=loc, bbox_to_anchor=bbox_to_anchor,
                     alignment="left", **kw)


# ---------------------------------------------------------------- ordering

def cluster_order(mat, metric="euclidean"):
    """Row order by average-linkage clustering with optimal leaf ordering (n <= 2: as is)."""
    mat = np.asarray(mat, dtype=float)
    n = mat.shape[0]
    if n <= 2:
        return np.arange(n)
    from scipy.cluster import hierarchy
    from scipy.spatial.distance import pdist
    with np.errstate(divide="ignore", invalid="ignore"):
        d = pdist(np.nan_to_num(mat), metric=metric)
    if metric == "correlation":      # a constant row has no correlation: as far as two unrelated rows
        d = np.where(np.isfinite(d), d, 1.0)
    if not np.isfinite(d).all() or d.max() == 0:
        return np.arange(n)
    z = hierarchy.optimal_leaf_ordering(hierarchy.linkage(d, "average"), d)
    return hierarchy.leaves_list(z)


def diagonal_order(mat, row_order=None):
    """Column order that puts each column's mass near the diagonal: sort columns by their argmax
    row (in `row_order`), then by descending peak value. Returns (row_order, col_order)."""
    mat = np.nan_to_num(np.asarray(mat, dtype=float))
    rows = np.arange(mat.shape[0]) if row_order is None else np.asarray(row_order)
    m = mat[rows]
    pos = np.argmax(m, axis=0)
    peak = m[pos, np.arange(m.shape[1])]
    cols = np.lexsort((-peak, pos))
    return rows, cols


ORDERS = ("diagonal", "cluster", "mass", "K")
CLUSTER_ON = ("share", "log2oe")
CLUSTER_METRICS = ("euclidean", "correlation")


def matrix_order(joint, how="diagonal", log2oe=None, cluster_on="share", metric="euclidean", same_order=False,
                 vlim=4.0):
    """(row labels, column labels) in display order for a table of two layers' labels (`plot crosstab` and any
    plot of a label x label table). joint: DataFrame of the joint mass, rows x columns (labels as index and
    columns); log2oe: DataFrame of log2 observed/expected on any superset of those labels (needed for
    cluster_on 'log2oe'; NaN counts as 0).
    how: 'K' (labels sorted), 'mass' (heaviest first), 'cluster' (rows and columns clustered) or 'diagonal'
    (rows clustered, each column after the row holding most of its mass). Clustering is average linkage with
    optimal leaf ordering on each row's profile: cluster_on 'share' = the row's share of its mass in each column
    (columns: the column's share in each row), 'log2oe' = the log2oe row (column) clipped at +-vlim; metric
    'euclidean' or 'correlation'.
    same_order: one order for rows and columns (the two must hold the same labels, else ValueError); each label is
    clustered on its row and its column profile together, and 'diagonal' gives the clustered order too."""
    if how not in ORDERS or cluster_on not in CLUSTER_ON or metric not in CLUSTER_METRICS:
        raise ValueError(f"matrix_order: how {how!r}, cluster_on {cluster_on!r} or metric {metric!r} unknown")
    rows, cols = list(joint.index), list(joint.columns)
    if same_order:
        if set(rows) != set(cols):
            raise ValueError("one order for rows and columns needs the same labels on both: rows only "
                             f"{sorted(set(rows) - set(cols))}, columns only {sorted(set(cols) - set(rows))}")
        joint = joint.reindex(columns=rows)
        cols = rows
    if how == "K":
        return (sorted(rows),) * 2 if same_order else (sorted(rows), sorted(cols))
    rs, cs = joint.sum(axis=1), joint.sum(axis=0)
    if how == "mass":
        if same_order:
            o = list((rs + cs.reindex(rs.index)).sort_values(ascending=False).index)
            return o, list(o)
        return list(rs.sort_values(ascending=False).index), list(cs.sort_values(ascending=False).index)
    fb = joint.div(cs.replace(0, 1), axis=1).to_numpy()
    if cluster_on == "log2oe":
        if log2oe is None:
            raise ValueError("matrix_order: cluster_on 'log2oe' needs the log2oe table")
        lo = log2oe.reindex(index=rows, columns=cols).to_numpy(dtype=float)
        rf = np.clip(np.nan_to_num(lo), -vlim, vlim)
        cf = rf.T
    else:
        rf, cf = joint.div(rs.replace(0, 1), axis=0).to_numpy(), fb.T
    if same_order:
        o = cluster_order(np.hstack([rf, cf]), metric)
        return [rows[i] for i in o], [rows[i] for i in o]
    r = cluster_order(rf, metric)
    if how == "cluster":
        c = cluster_order(cf, metric)
    else:
        _, c = diagonal_order(fb, r)
    return [rows[i] for i in r], [cols[i] for i in c]


# ---------------------------------------------------------------- dot matrix

SIZE_STEPS = (0.1, 0.5, 1, 5, 20, 50, 100)    # round percentages a size legend picks from (1, 5, 20, 50 ...)


def size_steps(shares_pct, steps=SIZE_STEPS, most=5):
    """Round percentages for a dot-size legend that span the drawn shares (in %, NaN and 0 left out): the steps
    from the smallest to the largest share (e.g. 0.8-63% -> 1, 5, 20, 50), with the step just outside each end
    added while fewer than two fall inside, and at most `most` (the largest ones). None when nothing is drawn."""
    v = np.asarray(shares_pct, dtype=float).ravel()
    v = v[np.isfinite(v) & (v > 0)]
    if not v.size:
        return None
    lo, hi = float(v.min()), float(v.max())
    inside = [s for s in steps if lo <= s <= hi]
    if len(inside) < 2:
        below = [s for s in steps if s < lo][-1:]
        above = [s for s in steps if s > hi][:1]
        inside = below + inside + above
    return [float(s) for s in inside[-most:]]


# ---------------------------------------------------------------- layout in mm

add_axes_mm = _fs.add_axes_mm   # axes at (x, y) mm, size w x h mm (cartoagent-lite's figstyle)
renderer = _fs.renderer


def extent_mm(artist, fig):
    """(x0, y0, x1, y1) of an artist in mm from the figure's lower-left corner."""
    bb = artist.get_window_extent(renderer(fig))
    s = 25.4 / fig.dpi
    return bb.x0 * s, bb.y0 * s, bb.x1 * s, bb.y1 * s


def place_legends(fig, specs, x, y, max_width=None, gap=4.0, row_gap=3.0):
    """Place legends left to right starting at (x, y) mm (upper-left anchor), wrapping to a new
    row below when `max_width` mm is exceeded. specs: dicts with `entries` [(label, hex)] (or ready
    matplotlib `handles`, e.g. from size_handles), and optional title, ncol, marker. Returns (legends,
    bottom_y_mm, right_x_mm)."""
    W, H = (v / MM for v in fig.get_size_inches())
    cx, cy, row_bottom, right, out = x, y, y, x, []
    for spec in specs:
        handles = spec.get("handles") or legend_handles(spec["entries"], spec.get("marker", "s"))
        # anchor in fig.transFigure, not the default BboxTransformTo(fig.bbox): savefig(bbox_inches=
        # "tight") swaps fig.bbox, and a legend moved by set_bbox_to_anchor (row wrap) was then drawn
        # off the canvas (repeated legends in a panel showed only the first)
        leg = fig.legend(handles=handles, title=spec.get("title"), ncol=spec.get("ncol", 1),
                         loc="upper left", bbox_to_anchor=(cx / W, cy / H), bbox_transform=fig.transFigure,
                         alignment="left")
        x0, y0, x1, y1 = extent_mm(leg, fig)
        if max_width is not None and cx > x and x1 > x + max_width:
            cx, cy = x, row_bottom - row_gap
            leg.set_bbox_to_anchor((cx / W, cy / H), transform=fig.transFigure)
            x0, y0, x1, y1 = extent_mm(leg, fig)
        out.append(leg)
        row_bottom = min(row_bottom, y0)
        right = max(right, x1)
        cx = x1 + gap
    return out, row_bottom, right


def table_entries(table, ks=None, mode="K:name", members=None, max_members=None, name_genes=None):
    """[(label, hex)] for legend entries of a color table (ks selects/orders). members: {K: [member K]} of a
    grouped table (label groups) for the members label modes; a K absent from it stands for itself."""
    cmap, names = color_map(table), name_map(table)
    ks = list(table["K"]) if ks is None else [int(k) for k in ks]
    members = members or {}
    return [(label_text(k, names.get(int(k)), mode, members=members.get(int(k)), max_members=max_members,
                        name_genes=name_genes), cmap.get(int(k), colmod.MISSING_HEX)) for k in ks]


def fig_title(fig, text, axes, gap=1.5, x=None):
    """Bold title placed `gap` mm above the union of the axes' tight bboxes (labels included),
    left-aligned at `x` mm (default: their left edge). A blank text draws nothing (returns None)."""
    if not str(text or "").strip():
        return None
    r = renderer(fig)
    s = 25.4 / fig.dpi
    bbs = [a.get_tightbbox(r) for a in axes]
    top = max(b.y1 for b in bbs) * s
    left = min(b.x0 for b in bbs) * s if x is None else x
    W, H = (v / MM for v in fig.get_size_inches())
    return fig.text(left / W, (top + gap) / H, text, ha="left", va="bottom", fontweight="bold",
                    fontsize=plt.rcParams["axes.titlesize"])


# ---------------------------------------------------------------- alluvial (Sankey) diagram

# The alluvial drawing is cartoagent-lite's (cartoagent_lite.sankey; docs/adr/0022-cartoagent-lite-is-the-base.md).
_sk = _lite.load("sankey", needs=("alluvial", "alluvial_layout", "spread_positions", "band_path"))
UNLABELED_COLOR = _sk.UNLABELED_COLOR   # 'Unlabeled' nodes of a Sankey (missing in that layer)
PT_TO_MM = _sk.PT_TO_MM
BRACKET_TICK = _sk.BRACKET_TICK         # mm: the bracket's end ticks, pointing back at the nodes
BRACKET_GAP = _sk.BRACKET_GAP           # mm between the node labels and the bracket
spread_positions = _sk.spread_positions
_band = _sk.band_path
alluvial_layout = _sk.alluvial_layout
alluvial = _sk.alluvial
_alluvial_brackets = _sk._alluvial_brackets
