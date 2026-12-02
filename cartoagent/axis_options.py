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
(`cartoagent_lite.axis_options`) and called here; options, pick, axis_linestring and the figures are kept in
cartoagent-lite too (`cartoagent_lite.axis_trace`, moved 2026-12-02) and called with cartoagent's `chains`.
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
_lat = _lite.load("axis_trace", needs=("options", "pick", "axis_linestring", "draw", "options_figure", "pick_figure",
                                       "AxisTraceError"))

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


# The options table, the pick, the line through the chosen chains and the two figures are cartoagent-lite's
# (cartoagent_lite.axis_trace), kept once; cartoagent passes its own `chains` (MissingValue, its errors).

def _trace(fn):
    def wrapped(*a, **k):
        try:
            return fn(*a, **k)
        except _lat.AxisTraceError as e:
            raise AxisOptionsError(str(e)) from None
    wrapped.__doc__ = fn.__doc__
    return wrapped


def options(xy, sec, links, min_points, um_per_unit=1.0, step_um=STEP_UM, log=None):
    """Every chain at every link distance in every section: (rows with FIELDS, {(section, link): [chain, ..]})."""
    return _trace(_lat.options)(xy, sec, links, min_points, um_per_unit=um_per_unit, step_um=step_um, log=log,
                                chains=chains)


def pick(xy, sec, link_um, want, section=None, min_points=None, um_per_unit=1.0, step_um=STEP_UM, log=None):
    """The chains numbered `want` (1-based, longest first) at link_um in one section -> (section, [chain, ..])."""
    return _trace(_lat.pick)(xy, sec, link_um, want, section=section, min_points=min_points, um_per_unit=um_per_unit,
                             step_um=step_um, log=log, chains=chains)


axis_linestring = _trace(_lat.axis_linestring)
draw = _lat.draw
options_figure = _lat.options_figure
pick_figure = _lat.pick_figure
