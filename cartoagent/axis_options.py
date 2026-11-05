"""Axis options: trace candidate centre lines through a point mask (for example the hexagons of one structure, such
as cartilage along a spine) and show every one of them, so a person picks the axis by eye instead of trusting a
single "longest path".

Library only (no Catalog reading); `cartoagent profile axis-options` and `profile axis-pick` are the commands.

A link distance joins mask points closer than it into pieces; each piece with >= min_points points gets its own
chain: the longest shortest path inside it, found by an iterated double sweep (a lower bound on the graph diameter,
exact on tree-like pieces). Several pieces are normal (separate cartilages, or a column a short link leaves in
bits). Nothing is merged or dropped silently: every chain is a numbered option in the table and the figure, the
pieces min_points drops are logged as a GATE line, and a chosen set of chains is written out as the axis.

Coordinates are micrometres (the Catalog frame), so um_per_unit is 1 unless a point table in other units is
traced. Distances (link, step, lengths) are micrometres.

Several Tissue sections on one slide (`sections`): 'none' (one section, the whole slide), 'auto' (detected on the
background points, the Sample's whole hexagon lattice, with `cartoagent.sections.hexagon_sections`), or a path to
an npz: either a raster fixture (`sections` [y, x] labels and `um_per_bin`) or a point table (`x`, `y`, `section`
per lattice row). Chains are traced inside each section only and numbered per section.

Values (docs/adr/0006-parameter-files.md): min_points and the link distances are dataset choices with no code
default (axis_options.min_points / axis_options.links_um in a Parameter file, or the flags); --sections auto reads
sections.hexagon_gap_um / hexagon_min_mm2 (and hexagon_small_slide_share when no piece reaches the floor). Kept in
code: the densifying step of a drawn path (a sampling step, 20 um) and the far-point tolerance of a row npz (a
quarter of the lattice pitch, a formula on the lattice).

Source: carto-ops cartoops/axis_options.py (chains, _raw_pieces, densify, arc, section_ids, _plot); the profile
lookup became explicit arguments, the npz axis output became a GeoJSON LineString (axis_linestring) readable by
`cartoagent profile axis --axis-file`.
"""

import logging

import numpy as np

from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

FIELDS = ["section", "link_um", "chain", "n_points", "length_um", "x0", "y0", "x1", "y1"]
MOD = "axis_options"
STEP_UM = 20.0          # CONVENTION: densifying step of a drawn chain (a sampling step, not a gate)
MAX_CHAINS = 10         # display: chains drawn per panel (all are listed in the table)


class AxisOptionsError(UserFixableError, ValueError):
    """A missing value or a bad input (exit 4); also a ValueError for library callers."""


class MissingValue(AxisOptionsError):
    """A value with no code default was not given. module / key name it as a Parameter-file entry."""

    def __init__(self, key, module=MOD):
        self.module, self.key = module, key
        super().__init__(f"missing value {module}.{key}: no default, because a value chosen for one dataset is not a "
                         f"default for another; pass it explicitly")


def chains(xy, link_um, min_points=None, um_per_unit=1.0, step_um=STEP_UM, log=None):
    """All chains at one link distance, longest first. Each: dict(n_points, length_um, path (k x 2, coordinate unit,
    densified every step_um)). min_points: pieces with fewer points get no chain (required: MissingValue when None).
    log: a callable given one GATE line with the pieces min_points dropped (count and points)."""
    import scipy.sparse as sp
    from scipy.sparse.csgraph import dijkstra
    from scipy.spatial import cKDTree

    if min_points is None:
        raise MissingValue("min_points")
    min_points = int(min_points)
    um_per_unit = float(um_per_unit)
    xy = np.asarray(xy, float).reshape(-1, 2)
    link = float(link_um) / um_per_unit
    if not link > 0:
        raise AxisOptionsError(f"link distance must be > 0, got {link_um}")
    if len(xy) == 0:
        return []
    # bound the radius graph: snap points to cells of link / 16 and work on the occupied cells' centroids, so a node
    # has at most ~pi * 16^2 = 800 neighbours whatever the point density. Cell size <= link / 16 moves a gap by
    # < link / 11, and paths are densified anyway.
    cell = np.floor(xy / (link / 16)).astype(np.int64)
    _, inv, cnt = np.unique(cell, axis=0, return_inverse=True, return_counts=True)
    inv = inv.ravel()
    C = np.zeros((len(cnt), 2))
    np.add.at(C, inv, xy)
    C /= cnt[:, None]
    # pieces are decided on the RAW points, exactly: two points within `link` are joined, and the single-linkage
    # components at `link` are those of the Euclidean MST edges <= link, which lie in the Delaunay triangulation.
    # Points in one cell are < link apart, so each cell has one piece.
    rcomp, raw_e = _raw_pieces(xy, link)
    ccomp = np.zeros(len(C), int)
    ccomp[inv] = rcomp
    pr = cKDTree(C).query_pairs(link, output_type="ndarray")
    pr = pr[ccomp[pr[:, 0]] == ccomp[pr[:, 1]]]                 # never join cells of different pieces
    br = np.unique(np.sort(inv[raw_e], axis=1), axis=0).reshape(-1, 2)
    br = br[br[:, 0] != br[:, 1]]                               # raw links -> cell links, so a piece stays connected
    pr = np.unique(np.r_[pr.reshape(-1, 2), br], axis=0)
    w = np.hypot(*(C[pr[:, 0]] - C[pr[:, 1]]).T) if len(pr) else np.zeros(0)
    G = sp.coo_matrix((w, (pr[:, 0], pr[:, 1])), shape=(len(C),) * 2).tocsr()
    G = G + G.T
    comp = ccomp
    npts = np.bincount(comp, weights=cnt).astype(int)           # original points per piece
    if log is not None:
        small = npts[(npts > 0) & (npts < min_points)]
        log(f"GATE axis_options.min_points={min_points} at link {link_um:g} um: dropped {len(small)} of "
            f"{int((npts > 0).sum())} pieces ({int(small.sum())} of {int(npts.sum())} points)")
    out = []
    for k in np.flatnonzero(npts >= min_points):
        idx = np.flatnonzero(comp == k)
        g = G[idx][:, idx]
        # iterated double sweep from the point farthest from the piece's centroid (row order free)
        start = int(np.argmax(np.hypot(*(C[idx] - C[idx].mean(0)).T)))
        best, keep = -1.0, None
        while True:
            a = dijkstra(g, indices=start)
            e1 = int(np.argmax(np.where(np.isfinite(a), a, -1)))
            b, pred = dijkstra(g, indices=e1, return_predecessors=True)
            e2 = int(np.argmax(np.where(np.isfinite(b), b, -1)))
            if b[e2] <= best + 1e-9:
                break
            best, keep, start = b[e2], (e1, e2, pred), e2
        e1, e2, pred = keep
        path = [e2]
        while path[-1] != e1:
            path.append(pred[path[-1]])
        P = densify(C[idx[np.array(path[::-1])]], step_um / um_per_unit)
        out.append(dict(n_points=int(npts[k]), length_um=float(arc(P)[-1] * um_per_unit), path=P))
    return sorted(out, key=lambda c: -c["length_um"])


def _raw_pieces(xy, link):
    """Single-linkage pieces of the raw points at `link` and the raw edges <= link used (from the Delaunay graph)."""
    import scipy.sparse as sp
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import Delaunay

    # duplicates first: Qhull can drop a repeated vertex, and duplicates are one place anyway
    U, first, uinv = np.unique(xy, axis=0, return_index=True, return_inverse=True)
    uinv = uinv.ravel()
    n = len(U)
    if n < 4:                                                     # Qhull needs >= 4 points: all pairs instead
        e = np.array([(i, j) for i in range(n) for j in range(i + 1, n)], int).reshape(-1, 2)
    else:
        S = Delaunay(U, qhull_options="QJ").simplices            # QJ: collinear points still triangulate
        e = np.unique(np.sort(np.r_[S[:, [0, 1]], S[:, [1, 2]], S[:, [0, 2]]], axis=1), axis=0)
    e = e[np.hypot(*(U[e[:, 0]] - U[e[:, 1]]).T) <= link] if len(e) else e
    g = sp.coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(n, n))
    return connected_components(g, directed=False)[1][uinv], first[e].reshape(-1, 2)


def densify(P, step):
    """Points every `step` along the polyline, so nearest-point positions along it are continuous."""
    P = np.asarray(P, float)
    Q = [P[0]]
    for a, b in zip(P[:-1], P[1:]):
        n = max(int(np.ceil(np.hypot(*(b - a)) / step)), 1)
        Q += [a + (b - a) * t for t in np.arange(1, n + 1) / n]
    return np.array(Q)


def arc(P):
    """Cumulative arc length along a polyline (0 at the first vertex)."""
    P = np.asarray(P, float)
    return np.r_[0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]


def section_ids(xy, bg, sections, um_per_unit=1.0, lattice_um=None, gap_um=None, min_mm2=None,
                small_slide_share=None):
    """Section id per mask point.

    'none'  -> all 0.
    'auto'  -> detected on the bg points (the whole tissue, not the mask) with cartoagent.sections.hexagon_sections
               at the lattice pitch lattice_um (required), gap_um / min_mm2 (sections.hexagon_gap_um /
               hexagon_min_mm2, required: MissingParam names them); mask points take the section of the nearest bg
               point within one lattice pitch.
    PATH    -> an npz: a raster fixture (`sections` [y, x] labels + `um_per_bin`, read with sections.assign_points; ids
               are the raster labels minus 1) or a point table (`x`, `y`, `section` per lattice row; mask points must
               sit within a quarter pitch of a row, lattice_um required)."""
    from scipy.spatial import cKDTree

    xy = np.asarray(xy, float).reshape(-1, 2)
    if sections in (None, "none") or not len(xy):
        return np.zeros(len(xy), int)
    from cartoagent import sections as secmod
    xy_um = xy * float(um_per_unit)
    if sections == "auto":
        if bg is None or not len(bg):
            raise AxisOptionsError("--sections auto needs the background points (sections are detected on the whole "
                                   "tissue, not the mask)")
        if lattice_um is None:
            raise MissingValue("lattice_um")
        bg_um = np.asarray(bg, float).reshape(-1, 2) * float(um_per_unit)
        ref = bg_um
        ids = secmod.hexagon_sections(bg_um, float(lattice_um), gap_um=gap_um, min_mm2=min_mm2,
                                      small_slide_share=small_slide_share)
        tol = float(lattice_um)
    else:
        try:
            z = np.load(sections)
        except (OSError, ValueError) as e:
            raise AxisOptionsError(f"--sections {sections}: not a readable npz ({e})") from None
        if "sections" in z.files and "um_per_bin" in z.files:     # a raster fixture
            return secmod.assign_points(z["sections"], xy_um[:, 0], xy_um[:, 1], float(z["um_per_bin"])).astype(int) - 1
        if not {"x", "y", "section"} <= set(z.files):
            raise AxisOptionsError(f"{sections}: neither a raster fixture (sections, um_per_bin) nor a point table "
                                   f"(x, y, section); keys {z.files}")
        if lattice_um is None:
            raise MissingValue("lattice_um")
        # a quarter pitch: mask points sit on the table's lattice rows (a formula on the lattice, kept in code)
        ref, ids, tol = np.c_[z["x"], z["y"]] * float(um_per_unit), z["section"], float(lattice_um) / 4
    d, j = cKDTree(ref).query(xy_um)
    far = d > tol
    if far.any():
        raise AxisOptionsError(f"{int(far.sum())} mask points are > {tol:g} um from any row of the section map")
    return np.asarray(ids)[j].astype(int)


def options(xy, sec, links, min_points, um_per_unit=1.0, step_um=STEP_UM, log=None):
    """Every chain at every link distance in every section: (rows with FIELDS, {(section, link): [chain, ..]})."""
    rows, by = [], {}
    for s_ in sorted(set(np.asarray(sec).tolist())) or [0]:
        m = np.asarray(sec) == s_
        for L in links:
            cs = chains(xy[m], L, min_points=min_points, um_per_unit=um_per_unit, step_um=step_um, log=log)
            by[(s_, float(L))] = cs
            for i, c in enumerate(cs, 1):
                P = c["path"]
                rows.append(dict(section=int(s_), link_um=float(L), chain=i, n_points=c["n_points"],
                                 length_um=round(c["length_um"]), x0=float(P[0, 0]), y0=float(P[0, 1]),
                                 x1=float(P[-1, 0]), y1=float(P[-1, 1])))
    return rows, by


def pick(xy, sec, link_um, want, section=None, min_points=None, um_per_unit=1.0, step_um=STEP_UM, log=None):
    """The chains numbered `want` (1-based, longest first) at link_um in one section -> (section, [chain, ..])."""
    S = sorted(set(np.asarray(sec).tolist())) or [0]
    if section is None and len(S) > 1:
        raise AxisOptionsError(f"several sections ({S}): pick one with --section")
    s_ = S[0] if section is None else int(section)
    if s_ not in S:
        raise AxisOptionsError(f"section {s_} not among {S}")
    cs = chains(np.asarray(xy)[np.asarray(sec) == s_], link_um, min_points=min_points, um_per_unit=um_per_unit,
                step_um=step_um, log=log)
    bad = [i for i in want if not 1 <= i <= len(cs)]
    if bad:
        raise AxisOptionsError(f"chains {bad} not among 1..{len(cs)} at link {link_um:g} um"
                               + (f" in section {s_}" if len(S) > 1 else ""))
    return s_, [cs[i - 1] for i in want]


def axis_linestring(selected, um_per_unit=1.0, reverse=False):
    """One polyline through the chosen chains, in the order given: each chain after the first is turned so that it
    starts at its end nearer to the previous chain's end, and the gap between them is a straight segment. reverse:
    run the whole line the other way (s = 0 at the other end). Returns (coords in um (k x 2), bridged gaps in um)."""
    if not selected:
        raise AxisOptionsError("no chain selected")
    parts = [np.asarray(selected[0]["path"], float)]
    if len(selected) > 1:   # the first chain's direction: its end that is nearer to the second chain comes last
        nxt = np.asarray(selected[1]["path"], float)
        dend = min(np.hypot(*(parts[0][-1] - nxt[0])), np.hypot(*(parts[0][-1] - nxt[-1])))
        dstart = min(np.hypot(*(parts[0][0] - nxt[0])), np.hypot(*(parts[0][0] - nxt[-1])))
        if dstart < dend:
            parts[0] = parts[0][::-1]
    gaps = []
    for c in selected[1:]:
        P = np.asarray(c["path"], float)
        end = parts[-1][-1]
        if np.hypot(*(P[-1] - end)) < np.hypot(*(P[0] - end)):
            P = P[::-1]
        gaps.append(float(np.hypot(*(P[0] - end)) * um_per_unit))
        parts.append(P)
    coords = np.concatenate(parts) * float(um_per_unit)
    keep = np.r_[True, np.hypot(*np.diff(coords, axis=0).T) > 1e-9]   # drop repeated vertices at the joins
    coords = coords[keep]
    if reverse:
        coords = coords[::-1]
    if len(coords) < 2:
        raise AxisOptionsError("the chosen chains give fewer than two distinct vertices")
    return coords, gaps


def draw(ax, xy, bg, cs, title, label=True):
    """One panel: background points light grey, mask points grey, each chain a coloured line from an open circle
    (its first vertex), numbered at its middle."""
    import matplotlib

    if bg is not None and len(bg):
        ax.scatter(bg[:, 0], bg[:, 1], s=0.2, c="0.88", lw=0, rasterized=True)
    if len(xy):
        ax.scatter(xy[:, 0], xy[:, 1], s=0.6, c="0.5", lw=0, rasterized=True)
    cmap = matplotlib.colormaps["tab10"]
    for i, c in enumerate(cs, 1):
        P = c["path"]
        col = cmap((i - 1) % 10)
        ax.plot(P[:, 0], P[:, 1], "-", color=col, lw=2)
        ax.plot(*P[0], "o", mfc="white", mec=col, ms=4)
        if label:
            m = P[len(P) // 2]
            ax.annotate(f"{c.get('number', i)}", m, color=col, fontsize=9, weight="bold", xytext=(4, 4),
                        textcoords="offset points")
    ax.set_aspect("equal")
    ax.set_title(title, fontsize=9)


def options_figure(xy, bg, sec, links, by, out_png, max_chains=MAX_CHAINS):
    """The options figure: one panel per (section, link), chains numbered as in the table (y up, as CartoScope)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    S = sorted(set(np.asarray(sec).tolist())) or [0]
    fig, axs = plt.subplots(len(S), len(links), figsize=(6 * len(links), 6.5 * len(S)), squeeze=False)
    for r, s_ in enumerate(S):
        m = np.asarray(sec) == s_
        for axi, L in zip(axs[r], links):
            cs = by.get((s_, float(L)), [])
            shown = cs[:max_chains]
            hidden = len(cs) - len(shown)
            draw(axi, xy[m], bg, shown,
                 (f"section {s_}, " if len(S) > 1 else "") + f"link {L:g} µm: {len(cs)} chain{'' if len(cs) == 1 else 's'}"
                 + (f" ({hidden} more in table)" if hidden else "") + "\n"
                 + ", ".join(f"{i}: {c['length_um'] / 1000:.2f} mm" for i, c in enumerate(shown[:6], 1)))
    fig.savefig(out_png, dpi=100, bbox_inches="tight")
    plt.close(fig)
    return out_png


def pick_figure(xy, bg, selected, want, title, out_png, axis_coords=None):
    """The chosen chains, numbered, and (axis_coords) the written axis as a thin black line from s = 0 (square) with
    an arrow along its travel direction."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(9, 8))
    draw(ax, xy, bg, [dict(c, number=i) for c, i in zip(selected, want)], title)
    if axis_coords is not None and len(axis_coords) >= 2:
        A = np.asarray(axis_coords, float)
        ax.plot(A[:, 0], A[:, 1], "-", color="black", lw=0.8)
        ax.plot(*A[0], "s", color="black", ms=5)
        ax.annotate("s = 0", A[0], fontsize=8, xytext=(5, -10), textcoords="offset points")
        s = arc(A)
        i = int(np.searchsorted(s, s[-1] / 2))
        i = min(max(i, 1), len(A) - 1)
        ax.annotate("", xy=A[i], xytext=A[i - 1], arrowprops=dict(arrowstyle="-|>", color="black", lw=0.8))
    fig.savefig(out_png, dpi=110, bbox_inches="tight")
    plt.close(fig)
    return out_png
