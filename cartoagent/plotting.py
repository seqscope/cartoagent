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
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch, Rectangle  # noqa: E402

from cartoagent import colors as colmod  # noqa: E402

log = logging.getLogger("cartoagent")
logging.getLogger("fontTools").setLevel(logging.WARNING)   # subsetting chatter at INFO

MM = 1 / 25.4
FONT_SIZE = 6.5
FONTS = ("Arial", "Helvetica", "Liberation Sans", "DejaVu Sans")
MISSING_COLOR = "#e6e6e6"   # unlabeled share
OTHER_COLOR = "#a6a6a6"     # lumped labels
MASK_COLOR = "#f2f2f2"      # masked heatmap cells
INK = "#222222"
MUTED = "#666666"
SEQ_CMAP = "Blues"          # magnitude: one hue, light -> dark
DIV_CMAP = "RdBu_r"         # polarity: blue - light - red, centred at 0
MEMBER_MODES = ("members:name", "name (members)")   # label groups: '10, 37 Macrophage', 'Macrophage (10, 37)'
LABEL_MODES = ("K", "name", "K:name") + MEMBER_MODES


def cmap(name, bad=MASK_COLOR):
    """Named colormap with NaN/masked cells drawn in `bad`."""
    return matplotlib.colormaps[name].with_extremes(bad=bad)


def mm(w, h=None):
    """mm -> inches; mm(w, h) -> (w_in, h_in) for figsize."""
    return w * MM if h is None else (w * MM, h * MM)


def pick_font(candidates=FONTS):
    """First installed font family of `candidates` (DejaVu Sans always exists)."""
    for f in candidates:
        try:
            font_manager.findfont(font_manager.FontProperties(family=f), fallback_to_default=False)
            return f
        except Exception:  # noqa: BLE001 - matplotlib raises ValueError or its own error
            continue
    return "DejaVu Sans"


_STYLED = [FONT_SIZE]        # the font size of the last style() call: figure() keeps it


def style(font_size=FONT_SIZE):
    """Apply the figure rcParams (idempotent). Returns the chosen font family. The font size given is the one
    every figure() made afterwards has, until the next call (a command calls style once, with its --font-size)."""
    fam = pick_font()
    _STYLED[0] = font_size
    small = max(font_size - 0.5, 5)
    plt.rcParams.update({
        "font.family": "sans-serif", "font.sans-serif": [fam, "DejaVu Sans"],
        "font.size": font_size, "axes.titlesize": font_size + 0.5, "axes.labelsize": font_size,
        "xtick.labelsize": small, "ytick.labelsize": small, "legend.fontsize": small,
        "legend.title_fontsize": font_size, "figure.titlesize": font_size + 1,
        "axes.linewidth": 0.5, "axes.edgecolor": INK, "axes.labelcolor": INK, "text.color": INK,
        "xtick.color": INK, "ytick.color": INK, "axes.titleweight": "bold",
        "xtick.major.width": 0.5, "ytick.major.width": 0.5, "xtick.major.size": 2,
        "ytick.major.size": 2, "xtick.major.pad": 1.5, "ytick.major.pad": 1.5,
        "axes.spines.top": False, "axes.spines.right": False, "axes.titlepad": 3,
        "axes.labelpad": 2, "legend.frameon": False, "legend.handlelength": 1.0,
        "legend.handleheight": 0.8, "legend.handletextpad": 0.4, "legend.borderaxespad": 0,
        "legend.borderpad": 0, "legend.labelspacing": 0.25, "legend.columnspacing": 0.8,
        "pdf.fonttype": 42, "ps.fonttype": 42, "svg.fonttype": "none",
        "savefig.dpi": 300, "figure.dpi": 300,  # layout measures text at the output dpi
        "image.interpolation": "none",
        "lines.linewidth": 0.75, "patch.linewidth": 0.3,
    })
    return fam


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
    for fmt in formats:
        p = Path(f"{out_prefix}.{fmt}")
        keep = [im.get_interpolation() for im in images]
        if fmt == "pdf":
            for im in images:
                im.set_interpolation("none")
        # With SOURCE_DATE_EPOCH set (a notebook step sets it) the SVG gets fixed element ids, so two runs give
        # the same bytes; matplotlib makes new ids at every run otherwise.
        salt = {"svg.hashsalt": "cartoagent"} if fmt == "svg" and os.environ.get("SOURCE_DATE_EPOCH") else {}
        if trim:                 # the PDF and SVG have a box of their own: no letter of theirs is cut (trim.box)
            cut = dict(bbox_inches=T.page(trim, fmt), pad_inches=0)
        with plt.rc_context(salt):
            fig.savefig(p, dpi=dpi, facecolor="white", **cut,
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


_GENE_TOKEN = re.compile(r"[A-Z][A-Z0-9\-/]*[0-9A-Z]\+?")   # a gene symbol ('CD8A', 'HLA-DRA', 'PDGFRB+')


def shorten_genes(name, n_genes):
    """Keep the first `n_genes` genes of each comma-separated gene list inside parentheses of a label name, with
    no ellipsis: 'Podocyte (NPHS1, NPHS2, PODXL)' -> 'Podocyte (NPHS1, NPHS2)' for n_genes 2. A parenthesis whose
    items are not all gene symbols ('(P2)', '(early, late)') is kept as it is; ';' separates lists inside one
    parenthesis. n_genes None or < 1: the name unchanged."""
    if name is None or not n_genes or int(n_genes) < 1:
        return name
    n = int(n_genes)

    def seg(x):
        items = [t.strip() for t in x.split(",")]
        if len(items) > n and all(_GENE_TOKEN.fullmatch(t) for t in items):
            return ", ".join(items[:n])
        return x.strip()

    def rep(m):
        return "(" + "; ".join(seg(x) for x in m.group(1).split(";")) + ")"
    return re.sub(r"\(([^()]*)\)", rep, str(name))


def members_text(members, max_members=None):
    """'10, 37' from a member list (K ints or strings, or a 'K,K' string); with max_members, the first
    max_members then '+n' for the rest ('10, 37, +3')."""
    if members is None:
        return ""
    if isinstance(members, str):
        members = [m.strip() for m in members.split(",") if m.strip()]
    vals = []
    for m in members:
        if m is None or (isinstance(m, float) and np.isnan(m)):
            continue
        vals.append(str(int(m)) if isinstance(m, (int, np.integer, float)) and float(m).is_integer() else str(m))
    if max_members is not None and int(max_members) >= 0 and len(vals) > int(max_members):
        rest = len(vals) - int(max_members)
        vals = vals[:int(max_members)] + [f"+{rest}"]
    return ", ".join(vals)


def label_text(k, name=None, mode="K:name", members=None, max_members=None, name_genes=None):
    """Display label of label K: 'K', 'name', 'K:name' (name == str(K) collapses to 'K'), or with members
    'members:name' -> '10, 37 Macrophage' and 'name (members)' -> 'Macrophage (10, 37)'. members: the labels a
    group holds (a list or 'K,K'); None means the label stands for itself (members = [K]); an empty list (a
    background group) shows the name alone. max_members caps the list ('+n' for the rest); name_genes shortens
    gene lists in parentheses of the name to their first N genes (shorten_genes)."""
    k = str(int(k)) if isinstance(k, (int, np.integer, float)) and float(k).is_integer() else str(k)
    name = None if name is None or (isinstance(name, float) and np.isnan(name)) else str(name)
    if name is not None and name_genes:
        name = shorten_genes(name, name_genes)
    if mode in MEMBER_MODES:
        mem = members_text([k] if members is None else members, max_members)
        if not name:
            return mem or k
        if not mem:
            return name
        return f"{mem} {name}" if mode == "members:name" else f"{name} ({mem})"
    if mode == "K" or not name or name == k:
        return k
    if mode == "name":
        return name
    return f"{k}:{name}"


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


def _swatch_edge(c):
    """A thin grey edge for near-white swatches (e.g. #FFFFFF), which vanish on a white legend."""
    try:
        r, g, b = matplotlib.colors.to_rgb(c)
    except ValueError:
        return "none"
    return "#999999" if 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.92 else "none"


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


def size_handles(values, to_size, fmt="{:g}", face=MUTED, edge="none", lw=0.0):
    """Legend handles of dot sizes (for size_legend or a place_legends spec's `handles`): `to_size(v)` gives
    the scatter `s` (points^2)."""
    return [Line2D([], [], ls="", marker="o", markersize=np.sqrt(float(to_size(v))), markerfacecolor=face,
                   markeredgecolor=edge, markeredgewidth=lw, label=fmt.format(v)) for v in values]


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

SIZE_SCALES = ("sqrt", "linear")
DOT_SIZE_SCALES = SIZE_SCALES + ("log1p",)    # log1p: `plot crosstab --size-scale log1p`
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


def dot_area_fraction(f, scale="sqrt", s0=0.01):
    """Dot area as a fraction of the largest dot, for a size f in [0, 1] (f = 1 fills the cell): 'sqrt' (area ~
    sqrt f), 'linear' (area ~ f) or 'log1p' (area ~ log(1 + f / s0), s0 a share, e.g. 0.01 for 1%: a log scale,
    so a big share is drawn much less than proportionally larger than a small one)."""
    f = np.asarray(f, dtype=float)
    if scale == "sqrt":
        return np.sqrt(f)
    if scale == "linear":
        return f
    if scale == "log1p":
        if not s0 > 0:
            raise ValueError(f"dot size scale log1p needs s0 above 0, got {s0!r}")
        return np.log1p(f / s0) / np.log1p(1.0 / s0)
    raise ValueError(f"unknown dot size scale {scale!r} ({', '.join(DOT_SIZE_SCALES)})")


def dot_matrix(ax, color, size, vmax=None, smax=1.0, cell_mm=3.0, cmap_name=DIV_CMAP, grid=True, vmin=None,
               edge=INK, edge_lw=0.2, scale="sqrt", s0=0.01):
    """Dot plot of two rows x cols matrices on `ax` (row i at y = i + 0.5, top to bottom): dot colour =
    `color` (log2 enrichment; diverging map centred at 0, +-vmax, default the 98th percentile of |color|
    and at least 1; values beyond take the end colours; vmin: a sequential range vmin..vmax instead). Dot
    area grows with `size` / smax (share in [0, 1] by default; a dot of `smax` fills a `cell_mm` cell):
    scale "sqrt" (default, the manuscript convention: area ~ sqrt(share), so small shares stay visible),
    "linear" (area ~ share) or "log1p" (area ~ log(1 + share / s0), see dot_area_fraction). NaN cells are left
    empty. Returns (scatter, to_s, vmax): to_s maps a size value to the scatter `s` (points^2), for
    `size_legend` / `size_handles`."""
    if scale not in DOT_SIZE_SCALES:
        raise ValueError(f"unknown dot size scale {scale!r} ({', '.join(DOT_SIZE_SCALES)})")
    if scale == "log1p":
        dot_area_fraction(0.0, scale, s0)        # checks s0
    c, s = np.asarray(color, dtype=float), np.asarray(size, dtype=float)
    nr, nc = c.shape
    finite = c[np.isfinite(c)]
    vmax = vmax or (max(1.0, float(np.percentile(np.abs(finite), 98))) if finite.size else 1.0)
    vmin = -vmax if vmin is None else vmin
    dmax = (cell_mm * 0.95 / 25.4 * 72) ** 2   # points^2 of a dot filling a cell

    def to_s(v):
        f = np.clip(np.nan_to_num(v) / smax, 0, 1)
        if scale == "log1p":
            return dmax * dot_area_fraction(f, scale, s0)
        return dmax * (np.sqrt(f) if scale == "sqrt" else f)

    yy, xx = np.mgrid[0:nr, 0:nc]
    ok = np.isfinite(c) & np.isfinite(s)
    sc = ax.scatter(xx[ok] + 0.5, yy[ok] + 0.5, s=to_s(s[ok]), c=np.clip(c[ok], vmin, vmax), cmap=cmap(cmap_name),
                    vmin=vmin, vmax=vmax, edgecolors=edge, linewidths=edge_lw)
    ax.set_xlim(0, nc)
    ax.set_ylim(nr, 0)
    if grid:
        for i in range(nr):
            ax.axhline(i + 0.5, color="#eeeeee", lw=0.3, zorder=0)
    return sc, to_s, vmax


# ---------------------------------------------------------------- layout in mm

def add_axes_mm(fig, x, y, w, h, **kw):
    """Axes at (x, y) mm from the figure's lower-left corner, size w x h mm."""
    W, H = (v / MM for v in fig.get_size_inches())
    return fig.add_axes([x / W, y / H, w / W, h / H], **kw)


def renderer(fig):
    fig.canvas.draw()
    return fig.canvas.get_renderer()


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

UNLABELED_COLOR = "#d9d9d9"   # 'Unlabeled' nodes of a Sankey (missing in that layer)
PT_TO_MM = 25.4 / 72


def spread_positions(ys, min_gap, lo=None, hi=None):
    """Move sorted label centres `ys` apart so neighbours are >= min_gap (least movement: a
    forward then a backward pass, clamped to [lo, hi] when given). Returns a new list."""
    ys = [float(y) for y in ys]
    n = len(ys)
    if n == 0:
        return ys
    out = list(ys)
    for i in range(1, n):
        out[i] = max(out[i], out[i - 1] + min_gap)
    if hi is not None and out[-1] > hi:
        out[-1] = hi
    for i in range(n - 2, -1, -1):
        out[i] = min(out[i], out[i + 1] - min_gap)
    if lo is not None and out[0] < lo:
        out[0] = lo
        for i in range(1, n):
            out[i] = max(out[i], out[i - 1] + min_gap)
    return out


def _band(x0, x1, y0t, y0b, y1t, y1b, curvature=0.5):
    """Closed path of a smooth band from [y0t, y0b] at x0 to [y1t, y1b] at x1 (cubic Beziers)."""
    from matplotlib.path import Path as MPath
    c = curvature * (x1 - x0)
    verts = [(x0, y0t), (x0 + c, y0t), (x1 - c, y1t), (x1, y1t), (x1, y1b),
             (x1 - c, y1b), (x0 + c, y0b), (x0, y0b), (x0, y0t)]
    codes = [MPath.MOVETO, MPath.CURVE4, MPath.CURVE4, MPath.CURVE4, MPath.LINETO,
             MPath.CURVE4, MPath.CURVE4, MPath.CURVE4, MPath.CLOSEPOLY]
    return MPath(verts, codes)


def alluvial_layout(columns, flows, height, gap, small=None, small_gap=None, align="center"):
    """Node and band geometry (mm, y down) for `alluvial`.

    columns: [{'nodes': [{'key', 'mass', ...}] in top-to-bottom order}]; flows: [(col, key_from,
    key_to, mass)] between column col and col+1. Node heights are proportional to mass on one
    scale for all columns (the tallest column fills `height` minus its gaps; `small(col, node)` True
    -> a narrower `small_gap` after that node, so tiny nodes do not spread a column). Bands leave a node in
    the order of their targets and enter in the order of their sources. align: 'center' (a shorter column sits
    in the middle of `height`) or 'top' (every column starts at the top). Returns (nodes
    {(col, key): (y0, y1)}, bands [(col, key_from, key_to, mass, y0t, y0b, y1t, y1b)])."""
    small_gap = gap if small_gap is None else small_gap

    def gaps(ci, c):   # gap after each node but the last
        ns = c["nodes"]
        return [small_gap if (small and (small(ci, ns[i]) or small(ci, ns[i + 1]))) else gap
                for i in range(len(ns) - 1)] + [0.0]
    tot = [sum(n["mass"] for n in c["nodes"]) for c in columns]
    gp = [gaps(ci, c) for ci, c in enumerate(columns)]
    scale = min((height - sum(g)) / t for t, g in zip(tot, gp) if t > 0) if any(tot) else 1.0
    nodes, order = {}, {}
    for ci, c in enumerate(columns):
        used = tot[ci] * scale + sum(gp[ci])
        y = 0.0 if align == "top" else (height - used) / 2
        for i, n in enumerate(c["nodes"]):
            h = n["mass"] * scale
            nodes[(ci, n["key"])] = (y, y + h)
            order[(ci, n["key"])] = i
            y += h + gp[ci][i]
    out_off = {k: v[0] for k, v in nodes.items()}
    in_off = dict(out_off)
    fl = [f for f in flows if f[3] > 0 and (f[0], f[1]) in nodes and (f[0] + 1, f[2]) in nodes]
    bands = {}
    for f in sorted(fl, key=lambda f: (f[0], order[(f[0], f[1])], order[(f[0] + 1, f[2])])):
        ci, a, b, m = f
        h = m * scale
        y0 = out_off[(ci, a)]
        out_off[(ci, a)] += h
        bands[(ci, a, b)] = [y0, y0 + h]
    for f in sorted(fl, key=lambda f: (f[0], order[(f[0] + 1, f[2])], order[(f[0], f[1])])):
        ci, a, b, m = f
        h = m * scale
        y1 = in_off[(ci + 1, b)]
        in_off[(ci + 1, b)] += h
        bands[(ci, a, b)] += [y1, y1 + h]
    return nodes, [(ci, a, b, m, *bands[(ci, a, b)]) for ci, a, b, m in fl]


def alluvial(fig, columns, flows, x, y, width, height, node_w=2.6, gap=1.6, band_alpha=0.45,
             band_color="source", min_label=0.01, label_fontsize=None, title_fontsize=None,
             footers=None, label_gap=1.0, node_edge=None, footer_fontsize=None, label_weight="normal",
             brackets=None, align="center", small_gap=None, label_collide="spread", label_box=True):
    """node_edge: (colour, width in pt) outline of every node (default: a thin grey edge on near-white nodes only).
    brackets: per column a list of {'first', 'last' (node keys), 'label', 'color'}: a bracket beyond the node
    labels spanning the nodes first..last, with its label outside it (label groups, `sankey --group-headers`);
    drawn on the first and last columns only (inner columns would cross the bands).
    align: 'center' (default) or 'top' columns (alluvial_layout). gap: mm between nodes; small_gap: mm next to a
    node below min_label (default 0.35 x gap). label_collide: 'spread' (default: labels that would overlap move
    apart both ways, a leader line joins a moved label to its node) or 'down' (each label that would overlap the
    one above moves down only, no leader lines; labels may then end below the diagram: the footers move below
    the lowest label, and the geometry's 'label_bottom' says how far down, in mm, the labels reach, so the caller
    can leave that room under the axes). label_box False: middle-column labels keep their white halo
    but lose the pale box behind them.
    Draw an alluvial (Sankey) diagram into a new axes at (x, y) mm of size width x height mm.

    columns: [{'title': str, 'nodes': [{'key', 'label', 'color', 'mass', 'pct'}]}] (nodes in
    top-to-bottom order; 'pct' in [0, 1] is appended to the label, e.g. 'B cell 41%').
    flows: [(col, key_from, key_to, mass)]. Labels: left of the first column, right of the others
    (with a white halo over bands), spread apart so they never overlap (a thin leader line joins a
    moved label to its node); nodes below `min_label` of their column are not labelled.
    footers: per-column small text under the column (e.g. coverage). Returns (ax, geometry dict
    with node boxes {(col, key): (x0, x1, y0, y1)} in mm, y down)."""
    from matplotlib import patheffects
    from matplotlib.patches import PathPatch
    fs = label_fontsize or plt.rcParams["font.size"]
    ax = add_axes_mm(fig, x, y, width, height)
    ax.set_xlim(0, width)
    ax.set_ylim(height, 0)
    ax.set_axis_off()
    nc = len(columns)
    xs = [0.0] if nc == 1 else [i * (width - node_w) / (nc - 1) for i in range(nc)]
    nodes, bands = alluvial_layout(columns, flows, height, gap,
                                   small=lambda ci, n: n.get("pct") is None or n["pct"] < min_label,
                                   small_gap=0.35 * gap if small_gap is None else small_gap, align=align)
    colors = {(ci, n["key"]): n["color"] for ci, c in enumerate(columns) for n in c["nodes"]}
    for ci, a, b, m, y0t, y0b, y1t, y1b in bands:
        c = colors[(ci, a)] if band_color == "source" else colors[(ci + 1, b)] if band_color == "target" \
            else "#9e9e9e"
        ax.add_patch(PathPatch(_band(xs[ci] + node_w, xs[ci + 1], y0t, y0b, y1t, y1b), facecolor=c,
                               edgecolor="none", alpha=band_alpha, lw=0, zorder=1))
    geom = {}
    halo = [patheffects.withStroke(linewidth=1.6, foreground="white")]
    line_h = fs * PT_TO_MM * 1.15
    texts = {}
    label_bottom = height   # the lowest label edge (mm, y down); below `height` only with label_collide 'down'
    for ci, c in enumerate(columns):
        labs = []
        for n in c["nodes"]:
            y0, y1 = nodes[(ci, n["key"])]
            ec, elw = (node_edge if node_edge else
                       (_swatch_edge(n["color"]) if n["color"] else "none", 0.3))
            ax.add_patch(Rectangle((xs[ci], y0), node_w, max(y1 - y0, 0.05), facecolor=n["color"],
                                   edgecolor=ec, lw=elw, zorder=3))
            geom[(ci, n["key"])] = (xs[ci], xs[ci] + node_w, y0, y1)
            if n.get("pct") is not None and n["pct"] >= min_label:
                labs.append(((y0 + y1) / 2, f"{n['label']} {100 * n['pct']:.0f}%"))
        if not labs:
            continue
        want = [yc for yc, _ in labs]
        if label_collide == "down":   # each label at its node, or just below the one above it
            got = []
            for yc in want:
                got.append(yc if not got else max(yc, got[-1] + line_h))
            label_bottom = max(label_bottom, got[-1] + line_h / 2)
        else:
            got = spread_positions(want, line_h, lo=line_h / 2 - 1.0, hi=height - line_h / 2 + 0.6)
        left = ci == 0 and nc > 1
        xt = xs[ci] - label_gap if left else xs[ci] + node_w + label_gap
        inner = not (left or ci == nc - 1)   # a middle column: its labels lie over the bands leaving it
        for (yc, txt), yl in zip(labs, got):
            if abs(yl - yc) > 0.3 and label_collide != "down":
                xa = xs[ci] if left else xs[ci] + node_w
                xm = xt + (0.6 if left else -0.6) * label_gap
                ax.plot([xa, xm], [yc, yl], color=MUTED, lw=0.3, zorder=4)
            texts.setdefault(ci, []).append(
                ax.text(xt, yl, txt, ha="right" if left else "left", va="center", fontsize=fs, color=INK,
                        fontweight=label_weight, zorder=5, path_effects=halo if inner else None,
                        # a pale backing, so the text reads on a dark or busy band (the band still shows through)
                        bbox={"facecolor": "white", "alpha": 0.72, "edgecolor": "none", "pad": 0.5}
                        if inner and label_box else None))
    if brackets:
        _alluvial_brackets(fig, ax, brackets, texts, nodes, xs, node_w, label_gap, fs)
    tfs = title_fontsize or plt.rcParams["axes.titlesize"]
    for ci, c in enumerate(columns):
        xa = xs[ci] + node_w / 2
        if c.get("title"):
            ax.text(xa, -2.0, c["title"], ha="center", va="bottom", fontsize=tfs, fontweight="bold", clip_on=False)
        if footers and footers[ci]:
            ax.text(xa, label_bottom + 2.2, footers[ci], ha="center", va="top",
                    fontsize=footer_fontsize if footer_fontsize else fs - 0.5, color=MUTED,
                    clip_on=False)
    return ax, {"nodes": geom, "x": xs, "node_w": node_w, "width": width, "height": height,
                "label_bottom": label_bottom}


BRACKET_TICK = 0.8   # mm: the bracket's end ticks, pointing back at the nodes
BRACKET_GAP = 1.2    # mm between the node labels and the bracket


def _alluvial_brackets(fig, ax, brackets, texts, nodes, xs, node_w, label_gap, fs):
    """Group brackets of `alluvial` on the first and last columns: a vertical line beyond the labels from the
    top of the first node to the bottom of the last, end ticks toward the nodes, the label outside."""
    nc = len(xs)
    r = renderer(fig)
    inv = ax.transData.inverted()
    for ci in sorted({0, nc - 1}):
        items = brackets[ci] if ci < len(brackets) else None
        if not items:
            continue
        left = ci == 0 and nc > 1
        ext = [inv.transform(t.get_window_extent(r)) for t in texts.get(ci, [])]
        if left:
            edge = min([e[:, 0].min() for e in ext] + [xs[ci] - label_gap]) - BRACKET_GAP
        else:
            edge = max([e[:, 0].max() for e in ext] + [xs[ci] + node_w + label_gap]) + BRACKET_GAP
        tick = BRACKET_TICK if left else -BRACKET_TICK
        for b in items:
            if (ci, b["first"]) not in nodes or (ci, b["last"]) not in nodes:
                continue
            y0, y1 = nodes[(ci, b["first"])][0], nodes[(ci, b["last"])][1]
            ax.plot([edge + tick, edge, edge, edge + tick], [y0, y0, y1, y1], color=b.get("color") or MUTED,
                    lw=0.6, solid_capstyle="butt", clip_on=False, zorder=4)
            if b.get("label"):
                ax.text(edge - tick, (y0 + y1) / 2, b["label"], ha="right" if left else "left", va="center",
                        fontsize=fs, fontweight="bold", color=INK, clip_on=False, zorder=5)
