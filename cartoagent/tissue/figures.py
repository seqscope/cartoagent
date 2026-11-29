"""Overview and zoom figures of a finished tissue-domain run (report only: reads the run's outputs, writes figures).

Library behind `cartoagent tissue-domains figures` (cartoagent/commands/tissue_domains.py). Ported from carto-ops
cartoops/td_figures.py (see PROVENANCE.tsv): drawn with cartoagent.plotting (sizes in mm, PDF + 300 dpi PNG) and
oriented with cartoagent.orient (`--orient` / `--rotate-deg`) instead of its own rot90 / flip list.

  overview.{pdf,png}  A Tissue regions (the record draw of the peel, or the tree's chosen lambda): coloured so that
                      neighbouring regions differ, closed borders, unassigned tissue solid plum. B Large program domains
                      (at or above the area floor; program supported), rescued ones (a program its Tissue region's
                      average hides, added after the peel) outlined red. C Small program domains (below the floor:
                      layers, sheaths, fronts, compact bodies; program supported). D composite with the zoom windows.
  zooms.{pdf,png}     up to `max_zooms` windows of `zoom_mm`, picked greedily where the most distinct program-supported
                      programs meet (large and small domains counted apart); a window needs >= `min_programs`. When no
                      window qualifies there is no zooms figure.

Each figure also gets <item>.caption.md (what is drawn) and <item>.message.md (the numbers in one line).

Every element carries its own id, numbered by area like clusters: R1... Tissue regions, L1... Large and S1... Small
program domains (one id per program: all of a program's domains of that size share it). No element is 100 % one
program, so legends say "L1 · top program 2 · Name, 41 % of molecules" (the program's share of the element's
attributed molecules, from the census) and its program-mass enrichment (theta mass, not a fold of its own genes).
Program names come from the Dataset (Dataset.name_sources of the fine model): a name is DRAFT unless its status is
approved (a Names table row) or published (the Catalog's manual alias).

Orientation: the hexagon lattice is rasterized on its half-pitch grid (each pointy-top hexagon fills two adjacent
pixels, no moire), row 0 = smallest y (the raw convention of cartoagent.orient), then oriented. Quarter turns and the
flip are exact pixel permutations; another angle first resamples the raster to square pixels, then rotates it by
nearest neighbour (frame expanded, corners empty).
"""

import logging
import math
import os
import textwrap

import numpy as np
import pandas as pd

from cartoagent.errors import UserFixableError
from cartoagent.orient import Orient

log = logging.getLogger("cartoagent")

CAT = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#4a3aa7", "#0fa3b1"]   # no red: red is
PASTEL = ["#c6d8ee", "#f4d2bd", "#cde7d7", "#f1e3b0", "#e9cde1", "#d6d1ec", "#d8e7c0", "#f1c9c6", "#c9e4ea",  # the
          "#e6dccb"]                                                                              # rescued outline
OTHER, INK, MUTED, BG = "#5c5b55", "#1f1e1b", "#6b6a64", "#ffffff"
GREY, BORDER, FAINT, FAINT_LINE = "#d9d8d0", "#6f6e67", "#ebeae4", "#c9c8c0"
UNASSIGNED = "#8e1b6e"                   # unassigned tissue: solid plum; no region colour or grey uses it
RESCUED = "#c0262d"                      # outline of rescued large domains
LARGE_D, SMALL_D = "#eb6834", "#2a78d6"  # panel D
#: Figure choices (CONVENTION: carto-ops td_figures defaults; display only, no statistical meaning).
DEFAULTS = dict(zoom_mm=3.0, max_zooms=4, min_programs=5)
NAMED_STATUSES = ("approved", "published")   # a name with another status is DRAFT
MAP_MM, LEGEND_MM, MAX_MAP_H_MM = 78.0, 60.0, 105.0   # one map panel, its legend column, the tallest map
GAP_MM, MARGIN_MM = 3.0, 2.0
STRIP_MM = 6.0                           # the scale-bar strip under each map
WRAP = 64                                # legend label characters per line at the legend font size
LEGEND_PT, LABEL_PT = 5.5, 5.5
OUTLINE_PT = 0.8                         # rescued outline on the overview, in points at print size
N_REGION_ITEMS = 16                      # Tissue regions listed in panel A's legend


# ------------------------------------------------------------------------------------------------ inputs
def load(rows, beds, home):
    """Rows of the region draw of record (rows npz, beds tsv) with their Tissue region, program-supported (kept) large /
    small program domain and rescued flag (home stage dir: thin_beds.npz, home_verdicts.tsv; census/theta_mass_beds.tsv
    and region_composition.tsv when present). Without large domains in the run (home.large_domains off) the rescued
    coarse families stand in."""
    for p in (rows, beds, os.path.join(home, "thin_beds.npz"), os.path.join(home, "home_verdicts.tsv")):
        if not os.path.exists(p):
            raise UserFixableError(f"tissue-domains figures: {p} is missing (run the pipeline through home first)")
    z = np.load(rows)
    bt = pd.read_csv(beds, sep="\t")
    stable = bt.bed[(bt.bed >= 0) & (bt.stable == 1) & (bt.n_hex > 0)].astype(int).tolist()
    region = np.where(np.isin(z["bed"], stable), z["bed"], -1).astype(float)
    tissue = z["intissue"].astype(bool) if "intissue" in z.files else np.ones(len(region), bool)
    tb = np.load(os.path.join(home, "thin_beds.npz"))
    if len(tb["prog"]) != len(region):
        raise UserFixableError(f"tissue-domains figures: {home}/thin_beds.npz has {len(tb['prog'])} rows, the region "
                               f"rows {rows} {len(region)}: the home stage was built from another draw")
    hv = pd.read_csv(os.path.join(home, "home_verdicts.tsv"), sep="\t")
    kept = {t: set(hv.factor[(hv.tier == t) & hv.kept.astype(bool)].astype(int)) for t in ("fine", "coarse", "large")}
    enr = {(t, int(f)): e for t, f, e in zip(hv.tier, hv.factor, hv.enrichment)}
    small = np.where(np.isin(tb["prog"], list(kept["fine"])), tb["prog"], -1).astype(float)
    n = len(small)
    if "lfam" in tb.files:
        large = np.where(np.isin(tb["lfam"], list(kept["large"])), tb["lfam"], -1).astype(float)
        rescued = (tb["lres"] == 1) & (large >= 0)
        ltier, lpre = "large", "L"
    else:                                     # no large domains in this run: only the rescued coarse families exist
        cf = tb["cfam"] if "cfam" in tb.files else -np.ones(n, int)
        large = np.where(np.isin(cf, list(kept["coarse"])), cf, -1).astype(float)
        rescued = large >= 0
        ltier, lpre = "coarse", "CF"
    share = {}
    tmf = os.path.join(home, "census", "theta_mass_beds.tsv")
    if os.path.exists(tmf):                   # the element's own program, as a share of the molecules attributed in it
        tm = pd.read_csv(tmf, sep="\t")
        tot = tm.groupby("bed").mass.sum()
        for f, b, m in zip(tm.factor, tm.bed, tm.mass):
            share[(str(b), int(f))] = m / tot[b] if tot[b] > 0 else np.nan
    comp = os.path.join(home, "region_composition.tsv")
    comp = pd.read_csv(comp, sep="\t") if os.path.exists(comp) else None
    return dict(x=np.asarray(z["x"], float), y=np.asarray(z["y"], float), region=region, tissue=tissue, small=small,
                large=large, rescued=rescued, enr=enr, share=share, comp=comp, ltier=ltier, lpre=lpre,
                v1="presence" in hv.columns)


def names_from_sources(sources):
    """{K: (name, status)} from Dataset.name_sources() ({K: (name, source, status)}); labels without a name (source
    'K') are left out."""
    return {int(k): (str(n), st) for k, (n, src, st) in (sources or {}).items() if src != "K" and n}


def _norm_names(N):
    """{K: (name, status)} from {K: (name, status)} or {K: name} (a bare name is DRAFT)."""
    out = {}
    for k, v in (N or {}).items():
        name, st = (v if isinstance(v, (tuple, list)) else (v, None))[:2]
        if name not in (None, "") and str(name) != str(k):
            out[int(k)] = (str(name), st)
    return out


def names_mode(N):
    """'none' (no names), 'draft' (every name a draft), 'named' (every name approved or published), 'mixed'."""
    if not N:
        return "none"
    named = [st in NAMED_STATUSES for _, st in N.values()]
    return "named" if all(named) else "draft" if not any(named) else "mixed"


def lab(f, N):
    """'24 · Nerve' ('24 · Nerve (draft)' when names are mixed and this one is a draft); '24' without a name."""
    if f not in N:
        return f"{f}"
    name, st = N[f]
    mark = " (draft)" if names_mode(N) == "mixed" and st not in NAMED_STATUSES else ""
    return f"{f} · {name}{mark}"


def ids_by_area(arr, prefix):
    """{value: 'R1'...} numbered by area (rows), largest first, like cluster ids."""
    c = pd.Series(arr[arr >= 0]).value_counts()
    return {int(v): f"{prefix}{i + 1}" for i, v in enumerate(c.index)}


# ------------------------------------------------------------------------------------------------ raster
class Raster:
    """The oriented hexagon raster: grids (row 0 at the top), pixel size pw x ph in µm, and the map from output pixels
    back to Catalog coordinates (`to_catalog`)."""

    def __init__(self, grids, pw, ph, M, x0, y0, sx, sy, ox=None, oy=None):
        self.grids, self.pw, self.ph = grids, pw, ph
        self._inv = np.linalg.inv(M)
        self._x0, self._y0, self._sx, self._sy = x0, y0, sx, sy
        # where the first hexagon's centre sits in raw pixel coordinates (Catalog units from the raster's corner):
        # each hexagon fills two pixels, so its centre is on their shared edge (one pixel in x) and mid-row in y
        self._ox = sx if ox is None else ox
        self._oy = sy / 2 if oy is None else oy

    @property
    def shape(self):
        return self.grids[0].shape

    def to_catalog(self, u, v):
        """Continuous output pixel coordinates (u right, v down; pixel (i, j) spans [j, j+1) x [i, i+1)) ->
        Catalog (x, y). A hexagon's two pixels map back to its centre."""
        a, b, _ = self._inv @ np.array([u, v, 1.0])
        return self._x0 + a * self._sx - self._ox, self._y0 + b * self._sy - self._oy


def hex_raster(x, y, arrs, pitch, units_per_um, orient=None):
    """Raster of a pointy-top hexagon lattice on the half-pitch grid (each hexagon fills two adjacent pixels, no moire),
    row 0 = smallest y, then oriented by `orient` (cartoagent.orient.Orient; None = raw). x, y and pitch in Catalog
    units (units_per_um per µm). Returns a Raster (pixel size in µm)."""
    o = orient or Orient()
    dy = pitch * np.sqrt(3) / 2
    ix = np.round((x - x.min()) / (pitch / 2)).astype(int)
    iy = np.round((y - y.min()) / dy).astype(int)
    H, W = iy.max() + 1, ix.max() + 2
    raw = []
    for a in arrs:
        g = np.full((H, W), np.nan)
        g[iy, ix] = a
        g[iy, ix + 1] = a
        raw.append(g)
    pw, ph = pitch / 2 / units_per_um, dy / units_per_um
    sx, sy = pitch / 2, dy                         # Catalog units per raw pixel
    ox, oy = pitch / 2, dy / 2                     # hexagon (0, 0)'s centre: the edge of its two pixels, mid-row
    if o.exact:
        out = [o.apply(g) for g in raw]
        M = o.px_matrix(W, H)
        if o.quarter % 2:
            pw, ph = ph, pw
    else:                                          # square pixels first, so a free rotation keeps the shapes
        n = int(math.ceil(H * ph / pw))
        src = np.minimum(((np.arange(n) + 0.5) * pw / ph).astype(int), H - 1)
        raw = [g[src] for g in raw]
        out = [o.resample(g, fill=np.nan) for g in raw]
        M = o.px_matrix(W, n)
        ph, sy = pw, sx
    return Raster([np.ascontiguousarray(g) for g in out], pw, ph, M, x.min(), y.min(), sx, sy, ox, oy)


def edges(G):
    """Pixels on a boundary between two different finite values (both sides marked)."""
    b = np.zeros(G.shape, bool)
    d = np.isfinite(G[:, :-1]) & np.isfinite(G[:, 1:]) & (G[:, :-1] != G[:, 1:])
    b[:, :-1] |= d
    b[:, 1:] |= d
    d = np.isfinite(G[:-1, :]) & np.isfinite(G[1:, :]) & (G[:-1, :] != G[1:, :])
    b[:-1, :] |= d
    b[1:, :] |= d
    return b


def outline(mask, width=1):
    """Pixels of `mask` within `width` px of a non-mask pixel: a closed outline. The raster's edge is not a boundary (a
    cropped zoom window does not outline what it cuts)."""
    from scipy import ndimage
    if not mask.any():
        return mask
    p = np.pad(mask, width, mode="edge")
    inner = ndimage.binary_erosion(p, iterations=width, border_value=1)[width:-width, width:-width]
    return mask & ~inner


def line_px(G, panel_mm, pts=OUTLINE_PT):
    """Outline width in raster pixels that prints `pts` points wide when the raster fills `panel_mm` (one raster pixel
    is often under one printed pixel)."""
    return max(1, int(round(G.shape[1] / (panel_mm / 25.4) * pts / 72)))


def region_colours(GR, n_col=len(PASTEL)):
    """Greedy map colouring: regions touching in the raster get different colours (most neighbours first, then
    largest)."""
    adj = {}
    for a, b in ((GR[:, :-1], GR[:, 1:]), (GR[:-1, :], GR[1:, :])):
        m = (a >= 0) & (b >= 0) & (a != b)
        for u, v in set(zip(a[m].astype(int).tolist(), b[m].astype(int).tolist())):
            adj.setdefault(u, set()).add(v)
            adj.setdefault(v, set()).add(u)
    size = pd.Series(GR[GR >= 0]).value_counts()
    col = {}
    for r in sorted(size.index.astype(int), key=lambda r: (-len(adj.get(r, ())), -size[r])):
        used = {col[v] for v in adj.get(r, ()) if v in col}
        col[r] = next((c for c in range(n_col) if c not in used), int(r) % n_col)
    return {r: PASTEL[c] for r, c in col.items()}


# ------------------------------------------------------------------------------------------------ drawing helpers
def _rgb(c):
    import matplotlib.colors as mc
    return np.array(mc.to_rgb(c))


def backdrop(GR, GT, mode, rcol=None):
    """RGB backdrop. mode 'regions': each region its colour, closed dark borders (region | region, region |
    unassigned, tissue | off-tissue), unassigned solid plum. 'grey': regions grey with borders, unassigned solid plum.
    'faint': one light tone, light borders. 'zoom': regions in their colours faded towards white, dark borders,
    unassigned solid plum."""
    rgb = np.ones(GR.shape + (3,)) * _rgb(BG)
    tis = GT == 1
    reg = tis & (GR >= 0)
    un = tis & ~reg
    if mode == "faint":
        rgb[tis] = _rgb(FAINT)
    else:
        rgb[un] = _rgb(UNASSIGNED)      # solid fill: a pixel hatch vanishes when the raster is downsampled
        if mode == "grey":
            rgb[reg] = _rgb(GREY)
        else:
            for r, c in (rcol or {}).items():
                m = GR == r
                rgb[m] = _rgb(c) if mode == "regions" else 0.3 * _rgb(c) + 0.7 * np.ones(3)  # zoom: borders carry it
    lab_ = np.where(tis, np.where(GR >= 0, GR, -1.0), np.nan)
    bd = edges(lab_) & tis
    if mode == "faint":
        bd &= reg & edges(np.where(reg, GR, np.nan))
    rgb[bd] = _rgb(FAINT_LINE if mode == "faint" else BORDER)
    return rgb


def paint(rgb, G, colours, alpha=1.0):
    for v, c in colours.items():
        m = G == v
        rgb[m] = (1 - alpha) * rgb[m] + alpha * _rgb(c)
    return rgb


def label_box(text, px_per_mm, size=LABEL_PT):
    """(rows, cols) raster pixels a bold label of `text` at `size` pt covers at print; px_per_mm = (rows per mm, cols
    per mm) of the drawn map (pixels are often not square)."""
    pt_mm = 25.4 / 72
    w = (0.66 * len(text) + 0.4) * size * pt_mm             # bold sans: ~0.66 em per character, plus the halo
    h = 1.3 * size * pt_mm
    return max(1, int(math.ceil(h * px_per_mm[0]))), max(1, int(math.ceil(w * px_per_mm[1])))


def anchor(G, v, ext, avoid=None, box=None):
    """A label point inside the largest connected piece of value v (extent coordinates): among its pixels farthest
    from the piece's edge and the raster's edge, the one nearest the piece's centre. avoid: pixels a label of another
    layer owns. box: (rows, cols) the label covers; only points where the whole box lies inside the piece qualify
    (a sliver too thin for its label gets none). None when no pixel qualifies."""
    from scipy import ndimage
    mask = G == v
    if avoid is not None:
        mask &= ~avoid
    lb, n = ndimage.label(mask)
    if n == 0:
        return None
    big = 1 + int(np.argmax(ndimage.sum(np.ones_like(lb), lb, range(1, n + 1))))
    piece = lb == big
    if box is not None:                                     # where a centred box fits (the raster's edge is outside)
        piece = ndimage.binary_erosion(piece, structure=np.ones(box, bool), border_value=0)
        if not piece.any():
            return None
    dist = ndimage.distance_transform_edt(np.pad(piece, 1))[1:-1, 1:-1]
    ys, xs = np.where(piece)
    cy, cx = ys.mean(), xs.mean()
    cand_y, cand_x = np.where(dist >= dist.max() - 0.5)
    k = int(np.argmin((cand_y - cy) ** 2 + (cand_x - cx) ** 2))
    yy, xx = cand_y[k], cand_x[k]
    H, W = G.shape
    x0, x1, y0, y1 = ext
    return x0 + (xx + 0.5) / W * (x1 - x0), y1 - (yy + 0.5) / H * (y1 - y0)


def put_labels(ax, G, ids, values, ext, size=LABEL_PT, avoid=None, px_per_mm=None):
    """Bold id labels of `values` on G. px_per_mm (rows, cols per print mm): a label goes only where it fits whole
    inside its piece; None places one in every piece (the overview)."""
    import matplotlib.patheffects as pe
    halo = [pe.withStroke(linewidth=1.6, foreground="white")]
    for v in values:
        p = anchor(G, v, ext, avoid, label_box(ids[v], px_per_mm, size) if px_per_mm else None)
        if p:
            ax.text(*p, ids[v], fontsize=size, color=INK, ha="center", va="center", fontweight="bold",
                    path_effects=halo, zorder=6)


def present(G):
    """Values of G (>= 0), largest area first."""
    a = pd.Series(G[np.isfinite(G) & (G >= 0)]).value_counts()
    return [int(v) for v in a.index]


def by_id(values, ids):
    """values in the order of their ids (R1, R2, ...: area in rows), not of their pixel counts after orientation."""
    return sorted(values, key=lambda v: int(ids[v][1:]) if v in ids else 1 << 30)


def describe(d, N, f, bed, tier):
    """'top program 2 · Name, 41 % of molecules; program mass 8x enriched' (the share when the census is present).
    Not "mostly": the top program often holds well under half of an element's molecules. The x value is the program's
    theta-mass enrichment in the element (home_verdicts.tsv `enrichment`), not a fold of its own genes: the core-gene
    evidence is the presence label, not this number."""
    s = d["share"].get((bed, f))
    e = d["enr"].get((tier, f))
    out = f"top program {lab(f, N)}"
    if s is not None and np.isfinite(s):
        out += f", {s:.0%} of molecules"
    if e is not None and np.isfinite(e):
        out += f"; program mass {e:.0f}× enriched"
    return out


def region_text(d, N, b):
    """A Tissue region's two main fine programs with their shares, from region_composition.tsv ('' without it)."""
    if d["comp"] is None:
        return ""
    sug = dict(zip(d["comp"].region.astype(str), d["comp"].suggested.fillna("")))
    toks = [(int(t.split(":")[0]), float(t.split(":")[1])) for t in str(sug.get(f"P{b}", "")).split()[:2]]
    return ", ".join(f"{lab(f, N) if f in N else f'program {f}'} {s:.0%}" for f, s in toks)


def _region_item(d, N, rid, b):
    t = region_text(d, N, b)
    return f"{rid[b]}" + (f" · {t}" if t else "")


# ------------------------------------------------------------------------------------------------ zoom choice
def pick_zooms(GD, GF, win, max_n, min_programs, min_px=8):
    """Greedy windows (win = (rows, cols) pixels) holding the most distinct program-supported programs (large and small
    domains counted apart); each next window does not overlap the earlier ones. Returns [(row0, col0, n_programs)].
    One uniform_filter per program, O(programs x pixels): fine at ~200 programs on a slide raster."""
    from scipy import ndimage
    H, W = GD.shape
    wy, wx = win
    if wy >= H or wx >= W:
        return []
    score = np.zeros((H, W))
    for G in (GD, GF):
        for v in np.unique(G[np.isfinite(G) & (G >= 0)]):
            px = ndimage.uniform_filter((G == v).astype(float), size=(wy, wx), mode="constant") * wy * wx
            score += px >= min_px
    hy, hx = wy // 2, wx // 2
    valid = np.zeros((H, W), bool)
    valid[hy:H - (wy - hy) + 1, hx:W - (wx - hx) + 1] = True        # the whole window inside the raster
    score[~valid] = 0
    out = []
    while len(out) < max_n:
        i, j = np.unravel_index(np.argmax(score), score.shape)
        if score[i, j] < min_programs:
            break
        out.append((int(i - hy), int(j - hx), int(score[i, j])))
        score[max(i - wy, 0):i + wy, max(j - wx, 0):j + wx] = 0     # no overlap with this window
    return out


# ------------------------------------------------------------------------------------------------ layout (mm)
def _wrap(text, width=WRAP, indent="   "):
    return "\n".join(textwrap.fill(line, width, break_long_words=False, subsequent_indent=indent)
                     for line in str(text).split("\n"))


def _legend(fig, x, y_top, items, title):
    """A legend with its upper-left corner at (x, y_top) mm. items: (label, face[, edge]). Returns its bottom in mm."""
    from matplotlib.patches import Patch

    from cartoagent import plotting as P
    W, H = (v / P.MM for v in fig.get_size_inches())
    hs = [Patch(facecolor=it[1], edgecolor=(it[2] if len(it) > 2 and it[2] else P._swatch_edge(it[1])),
                linewidth=(1.0 if len(it) > 2 and it[2] else 0.4), label=_wrap(it[0])) for it in items]
    leg = fig.legend(handles=hs, title=_wrap(title), loc="upper left", bbox_to_anchor=(x / W, y_top / H),
                     bbox_transform=fig.transFigure, alignment="left", fontsize=LEGEND_PT,
                     title_fontsize=LEGEND_PT + 0.5, handlelength=1.1, handleheight=0.9, labelspacing=0.35)
    return P.extent_mm(leg, fig)[1]


def _map_box(R):
    """(width, height) mm of one map panel for raster R."""
    H, W = R.shape
    asp = (H * R.ph) / (W * R.pw)
    w = MAP_MM
    h = w * asp
    if h > MAX_MAP_H_MM:
        h, w = MAX_MAP_H_MM, MAX_MAP_H_MM / asp
    return w, h


def _image(fig, x, y_top, w, h, rgb, ext, title):
    """A map w x h mm with its top at y_top mm, its title above and a scale bar (µm) in a strip under it (never on the
    labels). Returns (axes, bottom in mm)."""
    from cartoagent import plotting as P
    ax = P.add_axes_mm(fig, x, y_top - h - STRIP_MM, w, h + STRIP_MM)
    ax.imshow(rgb, extent=ext, interpolation="nearest", aspect="auto")
    ax.set_xlim(ext[0], ext[1])
    ax.set_ylim(ext[2] - (ext[3] - ext[2]) * STRIP_MM / h, ext[3])
    ax.set_axis_off()
    ax.set_title(title, loc="left", fontsize=P.FONT_SIZE + 0.5, color=INK, pad=2)
    P.scale_bar(ax, units_per_um=1.0, loc="lower left", color=INK, frac=0.2, pad=1.0 / (h + STRIP_MM), lw=1.2,
                fontsize=LEGEND_PT)
    return ax, y_top - h - STRIP_MM


def _page(width_mm, height_mm=900.0):
    """A tall page laid out top-down; save_figure's tight box crops the unused bottom. Laid out at 72 dpi (text sizes
    in mm do not depend on it); saved at 300 dpi."""
    from cartoagent import plotting as P
    P.style()                 # the default font size, whatever a command run before in this process set
    return P.figure(width_mm, height_mm, dpi=72, facecolor="white"), height_mm


def _names_note(N):
    mode = names_mode(N)
    return {"none": "Programs carry no names (ids only).",
            "draft": "Program names are draft names (not approved by the user).",
            "named": "Program names are approved (Names table) or the Catalog's manual alias.",
            "mixed": "Program names marked (draft) are draft names, not approved by the user."}[mode]


# ------------------------------------------------------------------------------------------------ figures
def overview(d, R, N, fc, prefix):
    """overview.{pdf,png}: four panels (A Tissue regions, B large and C small program domains, D composite)."""
    import matplotlib.patheffects as pe
    from matplotlib import patches as mp

    from cartoagent import plotting as P
    GR, GL, GS, GT, GX = R.grids
    H, W = GR.shape
    pw, ph = R.pw, R.ph
    ext = (0, W * pw, 0, H * ph)
    mw, mh = _map_box(R)
    col_w = mw + GAP_MM + LEGEND_MM
    fig, FH = _page(2 * col_w + GAP_MM * 2 + 2 * MARGIN_MM)
    x_cols = (MARGIN_MM, MARGIN_MM + col_w + 2 * GAP_MM)
    top = FH - MARGIN_MM
    fig.text(x_cols[0] / (fig.get_size_inches()[0] / P.MM), top / FH, fc["title"], ha="left", va="top",
             fontsize=P.FONT_SIZE + 2, fontweight="bold", color=INK)
    note = (f"Programs from {fc['model_label']}. Ids are per figure, numbered by area (R Tissue regions, L large and S "
            f"small program domains); '24 · Name' = program 24 of that model. {_names_note(N)} "
            f"Orientation: {fc['orient_name']}.")
    fig.text(x_cols[0] / (fig.get_size_inches()[0] / P.MM), (top - 5.0) / FH, _wrap(note, 190, ""), ha="left", va="top",
             fontsize=LEGEND_PT + 0.5, color=MUTED)
    rid, lid, sid = d["rid"], d["lid"], d["sid"]
    kept_by = ("program supported by its own core genes (the home check's presence rule)" if d.get("v1") else
               "kept by an earlier home check without the presence rule")
    panels = {}
    y_row = top - 16.0                                       # top of the first row's maps (titles above)
    # ---------------- row 1: A, B
    bottoms = []
    # A: Tissue regions
    ax, bottom = _image(fig, x_cols[0], y_row, mw, mh, backdrop(GR, GT, "regions", d["rcol"]), ext,
                        "A  Tissue regions")
    region, tissue = d["region"], d["tissue"]
    size = pd.Series(region[(region >= 0) & tissue]).value_counts()
    big = [int(b) for b in size.index[size >= 0.01 * max(tissue.sum(), 1)]]
    put_labels(ax, GR, rid, big, ext)
    cov = float((region >= 0)[tissue].mean()) if tissue.any() else 0.0
    items = [(_region_item(d, N, rid, b), d["rcol"].get(b, GREY)) for b in big[:N_REGION_ITEMS]]
    if len(big) > N_REGION_ITEMS:
        items.append((f"{len(big) - N_REGION_ITEMS} more labelled regions (R{N_REGION_ITEMS + 1}–R{len(big)})", GREY))
    items.append((f"unassigned tissue (no stable region), {1 - cov:.0%}", UNASSIGNED))
    bottoms.append(_legend(fig, x_cols[0] + mw + GAP_MM, y_row, items,
                           f"Tissue regions: {size.size}, {cov:.0%} of tissue. Mixtures, listed by their main fine "
                           "programs (share of molecules). Colours only separate neighbours."))
    bottoms.append(bottom)
    panels["A"] = {"regions": int(size.size), "labelled": len(big), "coverage": round(cov, 4)}
    # B, C: large and small program domains

    def program_panel(x, y_top, Gx, ids, tier, pre, letter, what):
        """One program-domain map with its legend; returns the lowest point (mm) of the map and the legend."""
        rgb = backdrop(GR, GT, "faint")
        order = by_id(present(Gx), ids)                     # L1, L2, ...: colours and legend follow the ids
        colours = {v: (CAT[i] if i < len(CAT) else OTHER) for i, v in enumerate(order)}
        rgb = paint(rgb, Gx, colours)
        if letter == "B":
            rgb[outline(GX == 1, line_px(GX, mw))] = _rgb(RESCUED)
        ax, bottom = _image(fig, x, y_top, mw, mh, rgb, ext, f"{letter}  {what}: {len(order)} programs")
        put_labels(ax, Gx, ids, order[:len(CAT)], ext)
        items = [(ids[v] + " · " + describe(d, N, v, pre + str(v), tier), colours[v]) for v in order[:len(CAT)]]
        if len(order) > len(CAT):
            items.append((f"{len(order) - len(CAT)} more ({ids[order[len(CAT)]]}–{ids[order[-1]]}), one neutral "
                          "colour", OTHER))
        if not order:
            items = [("none: no program of this size is program supported", "#ffffff")]
        if letter == "B":
            if (GX == 1).any():
                items.append(("red outline: rescued, a program its Tissue region's average hides, added after the "
                              "peel", "#ffffff", RESCUED))
            title = f"Large program domains: at or above the area floor; one fine program dominates; {kept_by}"
        else:
            title = f"Small program domains: below the area floor (layers, sheaths, fronts, compact bodies); {kept_by}"
        panels[letter] = {"programs": len(order), "ids": {ids[v]: v for v in order}}
        return min(_legend(fig, x + mw + GAP_MM, y_top, items, title), bottom)

    bottoms.append(program_panel(x_cols[1], y_row, GL, lid, d["ltier"], d["lpre"], "B", "Large program domains"))
    panels["B"]["rescued_programs"] = sorted(int(v) for v in np.unique(GL[(GX == 1) & np.isfinite(GL)]) if v >= 0)
    # ---------------- row 2: C, D (below everything in row 1)
    row2 = min(bottoms) - 10.0
    program_panel(x_cols[0], row2, GS, sid, "fine", "T", "C", "Small program domains")
    # D: composite with the zoom windows
    rgb = backdrop(GR, GT, "grey")
    rgb = paint(rgb, np.where(GL >= 0, 1.0, np.nan), {1.0: LARGE_D}, alpha=0.85)
    rgb = paint(rgb, np.where(GS >= 0, 1.0, np.nan), {1.0: SMALL_D})
    ax, _ = _image(fig, x_cols[1], row2, mw, mh, rgb, ext, "D  Composite")
    wy, wx = d["win"]
    for k, (i, j, _n) in enumerate(d["zooms"]):
        ax.add_patch(mp.Rectangle((j * pw, (H - i - wy) * ph), wx * pw, wy * ph, fill=False, ec=INK, lw=0.8, zorder=7))
        ax.text(j * pw, (H - i) * ph, f" Z{k + 1}", fontsize=LABEL_PT + 0.5, color=INK, va="top",   # inside the
                fontweight="bold", zorder=7,                                                       # frame: never
                path_effects=[pe.withStroke(linewidth=1.6, foreground="white")])                  # on a neighbour
    items = [("Tissue region", GREY), ("unassigned tissue", UNASSIGNED), ("large program domain", LARGE_D),
             ("small program domain (drawn on top)", SMALL_D)]
    if d["zooms"]:
        items.append((f"Z1–Z{len(d['zooms'])}: zoom windows", "#ffffff", INK))
    _legend(fig, x_cols[1] + mw + GAP_MM, row2, items, "Composite")
    panels["D"] = {"zoom_windows": len(d["zooms"])}
    paths = P.save_figure(fig, prefix, native_pdf_images=True)
    return paths, panels


def zoom_page(d, R, N, fc, prefix):
    """zooms.{pdf,png}: each zoom window with regions (faded), large domains (tint + outline, red = rescued) and small
    domains (solid), two windows per row."""
    from matplotlib import patches as mp

    from cartoagent import plotting as P
    zs, (wy, wx) = d["zooms"], d["win"]
    pw, ph = R.pw, R.ph
    asp = (wy * ph) / (wx * pw)
    zw = MAP_MM
    zh = zw * asp
    if zh > MAX_MAP_H_MM:
        zh, zw = MAX_MAP_H_MM, MAX_MAP_H_MM / asp
    col_w = zw + GAP_MM + LEGEND_MM
    ncol = min(len(zs), 2)
    fig, FH = _page(ncol * col_w + (ncol - 1) * 2 * GAP_MM + 2 * MARGIN_MM)
    Wmm = fig.get_size_inches()[0] / P.MM
    top = FH - MARGIN_MM
    fig.text(MARGIN_MM / Wmm, top / FH, f"{fc['title']}: zooms where the most distinct programs meet (picked "
             "automatically)", ha="left", va="top", fontsize=P.FONT_SIZE + 2, fontweight="bold", color=INK)
    fig.text(MARGIN_MM / Wmm, (top - 5.0) / FH, _wrap(f"Programs from {fc['model_label']}. {_names_note(N)} "
                                                      f"Orientation: {fc['orient_name']}.", 190, ""),
             ha="left", va="top", fontsize=LEGEND_PT + 0.5, color=MUTED)
    rid, lid, sid = d["rid"], d["lid"], d["sid"]
    y_row = top - 14.0
    row_bottoms = []
    out = []
    for k, (i, j, nprog) in enumerate(zs):
        c = k % 2
        if c == 0 and k:
            y_row = min(row_bottoms) - 10.0
            row_bottoms = []
        x = MARGIN_MM + c * (col_w + 2 * GAP_MM)
        sl = (slice(i, i + wy), slice(j, j + wx))
        gr, gl, gs_, gt, gx = (g[sl] for g in R.grids)
        ext = (0, wx * pw, 0, wy * ph)
        rgb = backdrop(gr, gt, "zoom", d["rcol"])
        larges, smalls = present(gl), present(gs_)
        lcol = {v: (CAT[q] if q < len(CAT) else OTHER) for q, v in enumerate(larges)}
        scol = {v: (CAT[q] if q < len(CAT) else OTHER) for q, v in enumerate(smalls)}
        lw = line_px(gr, zw, 0.6)
        rgb = paint(rgb, gl, lcol, alpha=0.35)                               # large: light tint + outline
        for v in larges:
            rgb[outline(gl == v, lw)] = _rgb(lcol[v])
        rgb[outline(gx == 1, lw)] = _rgb(RESCUED)
        rgb = paint(rgb, gs_, scol)                                          # small: solid
        ax, bottom = _image(fig, x, y_row, zw, zh, rgb, ext,
                    f"Z{k + 1}  {wx * pw / 1000:.1f} mm window, {nprog} distinct programs")
        ax.add_patch(mp.Rectangle((ext[0], ext[2]), ext[1] - ext[0], ext[3] - ext[2], fill=False, lw=0.8, ec=INK,
                                  zorder=5))
        regs = [b for b in present(gr) if (gr == b).sum() >= 0.02 * gr.size]
        small_px = np.isfinite(gs_) & (gs_ >= 0)                           # labels never share a spot: small ids on
        put_labels(ax, gs_, sid, smalls[:len(CAT)], ext)                     # their domains, large ids off them,
        ppm = (gr.shape[0] / zh, gr.shape[1] / zw)                           # region ids off both; a piece too thin
        put_labels(ax, gl, lid, larges, ext, avoid=small_px, px_per_mm=ppm)  # for its label (a sliver at the
        put_labels(ax, gr, rid, regs, ext, avoid=small_px | (np.isfinite(gl) & (gl >= 0)),   # window's edge) gets none
                   px_per_mm=ppm)
        items = [(_region_item(d, N, rid, b), d["rcol"].get(b, GREY)) for b in regs[:6]]
        items += [(lid[v] + " · " + describe(d, N, v, d["lpre"] + str(v), d["ltier"]), lcol[v], lcol[v])
                  for v in larges[:len(CAT)]]
        items += [(sid[v] + " · " + describe(d, N, v, "T" + str(v), "fine"), scol[v]) for v in smalls[:len(CAT)]]
        rest = len(smalls) - len(CAT)
        if rest > 0:
            items.append((f"{rest} more small program domains in view (unlabelled, neutral colour)", OTHER))
        row_bottoms.append(_legend(fig, x + zw + GAP_MM, y_row, items,
                                   "Tissue regions R (faded colours, dark borders); large program domains L (tint + "
                                   "outline; red outline = rescued); small program domains S (solid)"))
        row_bottoms.append(bottom)
        cx, cy = R.to_catalog(j + wx / 2, i + wy / 2)
        out.append({"zoom": f"Z{k + 1}", "programs": nprog, "row0": i, "col0": j, "centre": [round(float(cx), 2),
                    round(float(cy), 2)], "regions": [rid[b] for b in regs], "large": [lid[v] for v in larges],
                    "small": [sid[v] for v in smalls]})
    paths = P.save_figure(fig, prefix, native_pdf_images=True)
    return paths, out


# ------------------------------------------------------------------------------------------------ captions
def overview_caption(d, panels, N, fc):
    z = (f" Panel D frames the {len(d['zooms'])} zoom windows Z1–Z{len(d['zooms'])} of zooms.png." if d["zooms"]
         else " No window held enough distinct programs for a zoom figure.")
    return (f"**{fc['title']}: Tissue regions and program domains.** "
            f"(A) Tissue regions ({panels['A']['regions']} regions covering {panels['A']['coverage']:.0%} of the "
            "tissue), from the region draw of record; colours only separate neighbouring regions; unassigned tissue "
            "(no stable region) is plum. Each region is listed by its main fine programs and their shares of the "
            f"region's molecules. (B) Large program domains ({panels['B']['programs']} programs): areas at or above "
            "the area floor where one fine program dominates; rescued domains (a program its region's average hides, "
            "added after the peel) are outlined red. (C) Small program domains "
            f"({panels['C']['programs']} programs): coherent structures below the area floor. Only program-supported "
            "programs are drawn (the home check's presence rule). (D) Composite: large program domains in orange, "
            f"small ones on top in blue.{z} Ids are numbered by area per figure (R, L, S); legends give the top "
            "program's share of the element's molecules (census) and its program-mass enrichment (theta mass, not a "
            f"fold of its own genes). Programs from {fc['model_label']}. {_names_note(N)} Orientation: "
            f"{fc['orient_name']}. Scale bars in µm (tissue).\n")


def overview_message(d, panels):
    return (f"{panels['A']['regions']} Tissue regions cover {panels['A']['coverage']:.0%} of the tissue; "
            f"{panels['B']['programs']} programs form program-supported large program domains "
            f"({len(panels['B']['rescued_programs'])} rescued) and {panels['C']['programs']} form small program "
            f"domains.\n")


def zooms_caption(d, zinfo, N, fc):
    wy, wx = d["win"]
    return (f"**{fc['title']}: zoom windows where the most distinct programs meet.** {len(zinfo)} windows of "
            f"{fc['zoom_mm']:g} mm, picked greedily without overlap where the most distinct program-supported "
            f"programs meet (large and small program domains counted apart; a window needs at least "
            f"{fc['min_programs']} programs, each with at least 8 pixels in it). Tissue regions R are faded with dark "
            "borders; large program domains L are tinted and outlined in their colour (red outline = rescued); small "
            "program domains S are solid. Ids match overview.png. Programs from "
            f"{fc['model_label']}. {_names_note(N)} Orientation: {fc['orient_name']}.\n")


def zooms_message(zinfo):
    return ("; ".join(f"{z['zoom']}: {z['programs']} distinct programs" for z in zinfo) + ".\n") if zinfo else ""


# ------------------------------------------------------------------------------------------------ run
def run_files(rows, beds, home, out_dir, name, lattice_um, units_per_um=1.0, names=None, orient=None, title=None,
              model_label=None, zoom_mm=DEFAULTS["zoom_mm"], max_zooms=DEFAULTS["max_zooms"],
              min_programs=DEFAULTS["min_programs"], log=log.info):
    """Draw overview (and zooms when a window qualifies) from explicit files: the region draw of record (rows npz, beds
    tsv) and the home stage dir. names: {K: (name, status)} or {K: name} of the fine model (a bare name is DRAFT).
    orient: an Orient (None = raw). Returns a dict (outputs, panels, zooms, ...)."""
    if not (zoom_mm > 0):
        raise UserFixableError(f"--zoom-mm must be > 0, got {zoom_mm}")
    if max_zooms < 0 or min_programs < 1:
        raise UserFixableError("--max-zooms must be >= 0 and --min-programs >= 1")
    o = orient or Orient()
    fc = dict(title=title or name, model_label=model_label or "the fine model", zoom_mm=float(zoom_mm),
              max_zooms=int(max_zooms), min_programs=int(min_programs), orient_name=o.name)
    os.makedirs(out_dir, exist_ok=True)
    d = load(rows, beds, home)
    N = _norm_names(names)
    pitch = lattice_um * units_per_um
    R = hex_raster(d["x"], d["y"], [d["region"], d["large"], d["small"], d["tissue"].astype(float),
                                    d["rescued"].astype(float)], pitch, units_per_um, o)
    d["rid"] = ids_by_area(d["region"][d["tissue"]], "R")
    d["lid"] = ids_by_area(d["large"], "L")
    d["sid"] = ids_by_area(d["small"], "S")
    d["rcol"] = region_colours(R.grids[0])
    zum = fc["zoom_mm"] * 1000.0
    d["win"] = (max(int(round(zum / R.ph)), 10), max(int(round(zum / R.pw)), 10))
    d["zooms"] = pick_zooms(R.grids[1], R.grids[2], d["win"], fc["max_zooms"], fc["min_programs"]) \
        if fc["max_zooms"] else []
    outputs = []
    ov = os.path.join(out_dir, "overview")
    paths, panels = overview(d, R, N, fc, ov)
    outputs += paths
    for suf, text in (("caption.md", overview_caption(d, panels, N, fc)), ("message.md", overview_message(d, panels))):
        p = f"{ov}.{suf}"
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
        outputs.append(p)
    zinfo = []
    if d["zooms"]:
        zp = os.path.join(out_dir, "zooms")
        paths, zinfo = zoom_page(d, R, N, fc, zp)
        outputs += paths
        for suf, text in (("caption.md", zooms_caption(d, zinfo, N, fc)), ("message.md", zooms_message(zinfo))):
            p = f"{zp}.{suf}"
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(text)
            outputs.append(p)
    else:                                         # a zooms figure of an earlier call no longer applies
        for suf in ("pdf", "png", "caption.md", "message.md"):
            p = os.path.join(out_dir, f"zooms.{suf}")
            if os.path.exists(p):
                os.remove(p)
    log(f"figures: {', '.join(p for p in outputs if p.endswith('.png'))} ({len(d['zooms'])} zooms)")
    return {"outputs": outputs, "panels": panels, "zooms": zinfo, "window_px": list(d["win"]),
            "pixel_um": [round(R.pw, 4), round(R.ph, 4)], "orient": o.name, "names": names_mode(N),
            "large_tier": d["ltier"], "presence_rule_v1": bool(d["v1"])}


def run(cfg, out_dir=None, names=None, **kw):
    """run_files() on a loaded pipeline config (cartoagent.tissue.pipeline.load_config): the region draw of record and
    the home stage, which must be done under this config with its outputs intact."""
    from cartoagent.tissue import pipeline as TD
    TD._require(cfg, "home")
    rows, beds = TD._record_draw(cfg)
    kw.setdefault("model_label", f"the fine model {cfg['fine']['model']}")
    res = run_files(rows, beds, TD.stage_dir(cfg, "home"), out_dir or os.path.join(cfg["out"], "figures"),
                    cfg["name"], cfg["lattice_um"], cfg["units_per_um"], names=names, **kw)
    res["inputs"] = {"rows": rows, "beds": beds, "home": TD.stage_dir(cfg, "home")}
    return res
