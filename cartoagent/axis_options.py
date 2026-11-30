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
`cartoagent profile axis --axis-file`. chains, _raw_pieces, densify, arc and section_ids are kept in cartoagent-lite
(`cartoagent_lite.axis_options`) and called here; options, pick, axis_linestring and the figures are cartoagent's.
"""

import logging

import numpy as np

from cartoagent import lite as _lite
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


# The tracing (chains, _raw_pieces, densify, arc) and the section ids are cartoagent-lite's
# (cartoagent_lite.axis_options); cartoagent passes every value explicitly, so lite's profile lookup never runs, and
# turns lite's errors into its own (same sentence).
_lao = _lite.load("axis_options", needs=("chains", "_raw_pieces", "densify", "arc", "section_ids"))
_lsec = _lite.load("sections", needs=("MissingParam", "NoFloor", "SectionsError"))
_lprof = _lite.load("profiles", needs=("ProfileRequired",))

_raw_pieces = _lao._raw_pieces    # single-linkage pieces of the raw points at a link, and the raw edges used
densify = _lao.densify            # points every `step` along a polyline
arc = _lao.arc                    # cumulative arc length along a polyline (0 at the first vertex)


def _axis_errors(fn, *a, **k):
    """fn(*a, **k) with lite's errors turned into cartoagent's (same sentence): sections errors into
    cartoagent.sections', a missing lattice pitch into MissingValue, any other ValueError into AxisOptionsError."""
    from cartoagent import sections as secmod
    try:
        return fn(*a, **k)
    except UserFixableError:
        raise
    except _lsec.MissingParam as e:
        raise secmod.MissingParam(e.key, e.arg, e.module) from None
    except _lprof.ProfileRequired as e:
        if e.key == "lattice_um":
            raise MissingValue("lattice_um") from None
        raise secmod.MissingParam(e.key, None, e.module) from None
    except _lsec.NoFloor as e:
        raise secmod.NoFloor(str(e)) from None
    except _lsec.SectionsError as e:
        raise secmod.SectionsError(str(e)) from None
    except ValueError as e:
        raise AxisOptionsError(str(e)) from None


def chains(xy, link_um, min_points=None, um_per_unit=1.0, step_um=STEP_UM, log=None):
    """All chains at one link distance, longest first. Each: dict(n_points, length_um, path (k x 2, coordinate unit,
    densified every step_um)). min_points: pieces with fewer points get no chain (required: MissingValue when None).
    log: a callable given one GATE line with the pieces min_points dropped (count and points)."""
    if min_points is None:
        raise MissingValue("min_points")
    return _axis_errors(_lao.chains, xy, link_um, um_per_unit=float(um_per_unit), min_points=int(min_points),
                        step_um=step_um, log=log)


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
    xy = np.asarray(xy, float).reshape(-1, 2)
    if sections == "auto" and len(xy):
        if bg is None or not len(bg):
            raise AxisOptionsError("--sections auto needs the background points (sections are detected on the whole "
                                   "tissue, not the mask)")
        if lattice_um is None:
            raise MissingValue("lattice_um")
    return _axis_errors(_lao.section_ids, xy, bg, sections, um_per_unit=float(um_per_unit), lattice_um=lattice_um,
                        gap_um=gap_um, min_mm2=min_mm2, small_slide_share=small_slide_share)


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
