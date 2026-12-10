"""Gradient profiles along a tissue axis (`cartoagent profile axis`): label mass per position bin along a polyline.

Geometry (µm, the Catalog frame, y up):
- The axis is a polyline P0..Pn (GeoJSON LineString, or X0,Y0,X1,Y1,..). Each molecule is projected
  onto its nearest point of the polyline: `s` = arc length of that point from P0, `d` = signed
  distance to it, POSITIVE TO THE LEFT of the travel direction P0 -> Pn in the y-up frame (the
  CartoScope view). In `cartoagent draw` images, which are y-down, the positive side therefore appears on
  the RIGHT of the travel direction.
- Molecules whose nearest point is an end vertex reached from beyond the end (before P0 or after Pn)
  are dropped: the band has flat caps at both ends. At an outer corner the nearest point is the
  vertex itself (a round wedge), at an inner corner the nearer segment wins; keep vertices further
  apart than the band width and bends gentle so the band does not fold onto itself.
- Kept molecules: dmin <= d <= dmax (`--band B` = [-B, B]; `--depth-range`), inside the ROI union
  when ROIs are given, and with K1 in the given label set for every `--mask LAYER:K,K`.

Aggregation (no statistics; weights exactly as `summaries.slots`, i.e. as `cartoagent composition`):
- bins of width `bin` along s from 0 (the last bin may be shorter: s_end = axis length);
- per (bin, layer, K): mass = sum of count*P over the K1..K3 slots with that K (top: count where
  K1 == K), fraction = mass / labeled mass of the (bin, layer), per1k = 1000 * mass / bin_count,
  n_molecules = molecules with K1 == K, coverage = labeled mass / bin_count (missing never a label);
- optional d bins (`depth_bin`) give the same per (bin, dbin, layer, K) (profile2d);
- optional genes: count and per1k (per 1000 molecules of the bin) per (bin, gene);
- summary per (layer, K): total mass, share of the layer's labeled mass, mass-weighted mean s and
  the 10/50/90% points of the label's mass along s (weighted quantiles over molecules), and the
  bins where its mass and its fraction peak.

Zones: polygons of the band between consecutive s breakpoints, i.e. {points whose nearest axis point
has s in [s0, s1) and d in [dmin, dmax]}: the outline is lite's (`band_rings`: round on the outer side of a
bend, the bisector on the inner side, so a break may sit on a bent vertex); exact unless the band folds onto a
non-adjacent part of the axis (checked by sampling, warned); intersected with the ROI union here. Masks are per
molecule and cannot be part of a polygon: a zone file selects the band geometry only. Statistical tests on zones go
through punkst (`cartoagent composition / markers / de region -r <zone file>`).

The axis, its projection, the outlines, the bins, the tables, the summary and the zone rows are cartoagent-lite's
(`cartoagent_lite.axis_profile`; docs/adr/0022-cartoagent-lite-is-the-base.md), kept once. Here: cartoagent's
Layers and Dataset identity, its errors (exit 4), shapely for the ROI union, and the zone ROIs.
"""

import functools
import logging
from pathlib import Path

import shapely
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

from cartoagent import lite as _lite, roi as roimod, summaries as S
from cartoagent.errors import UserFixableError

_ap = _lite.load("axis_profile", needs=(
    "Axis", "coords_from_text", "coords_from_file", "parse_range", "parse_masks", "parse_breaks", "select",
    "bin_edges", "depth_edges", "profile_table", "profile2d_table", "genes_table", "weighted_quantiles",
    "summary_table", "zone_rows", "AxisProfileError"))

log = logging.getLogger("cartoagent")

PROFILE_COLS = _ap.PROFILE_COLS
PROFILE_EXTRA = _ap.PROFILE_EXTRA
PROFILE2D_COLS = _ap.PROFILE2D_COLS
GENES_COLS = _ap.GENES_COLS
SUMMARY_COLS = _ap.SUMMARY_COLS
ZONES_COLS = _ap.ZONES_COLS
ZONE_COLORS = _ap.ZONE_COLORS
SIGN_CONVENTION = _ap.SIGN_CONVENTION


def _user(fn):
    """fn with lite's AxisProfileError turned into UserFixableError (exit 4), same sentence."""
    @functools.wraps(fn)
    def wrapped(*a, **k):
        try:
            return fn(*a, **k)
        except _ap.AxisProfileError as e:
            raise UserFixableError(str(e)) from None
    return wrapped


# ---------------------------------------------------------------- axis

class Axis(_ap.Axis):
    """cartoagent-lite's axis (projection to (s, d), outlines) with cartoagent's errors and shapely polygons."""

    def __init__(self, coords, source=None):
        try:
            super().__init__(coords, source, note=log.warning)
        except _ap.AxisProfileError as e:
            raise UserFixableError(str(e)) from None

    @property
    def line(self):
        return LineString(self.coords)

    def band_polygon(self, dmin, dmax, s0=0.0, s1=None, check=True):
        """Polygon of points with nearest-axis arc length in [s0, s1] and d in [dmin, dmax]: lite's outline
        (`band_rings`) as a shapely Polygon. check: warn when the band folds (lite's sampled check)."""
        rings = _user(self.band_rings)(dmin, dmax, s0, s1, note=log.warning if check else _ap._quiet)
        poly = Polygon(rings[0])
        if not poly.is_valid:
            poly = shapely.make_valid(poly)
        if poly.is_empty or poly.area <= 0:
            raise UserFixableError(f"zone s = {s0:g}..{s1 if s1 is not None else self.length:g}, d = "
                                   f"{dmin:g}..{dmax:g} has no area")
        return poly


def parse_axis_coords(spec):
    return Axis(_user(_ap.coords_from_text)(spec), source="--axis")


def load_axis(path):
    return Axis(_user(_ap.coords_from_file)(path), source=str(Path(path)))


parse_range = _user(_ap.parse_range)
parse_masks = _user(_ap.parse_masks)
parse_breaks = _user(_ap.parse_breaks)
bin_edges = _user(_ap.bin_edges)
depth_edges = _user(_ap.depth_edges)
genes_table = _ap.genes_table
weighted_quantiles = _ap.weighted_quantiles


# ---------------------------------------------------------------- molecule selection

def select(df, axis, dmin, dmax, rois=None, masks=()):
    """Molecules of the band (adds columns s, d). rois: list of Roi (union) or None. masks: [(layer, Ks)].
    Returns (table, counts) where counts records how many molecules each step kept."""
    inside = None
    if rois:
        geom = unary_union([r.geom for r in rois])
        inside = lambda x, y: roimod.contains_xy(geom, x, y)   # noqa: E731
    try:
        return _ap.select(df, axis, dmin, dmax, inside=inside, masks=masks)
    except _ap.AxisProfileError as e:
        raise UserFixableError(str(e)) from None


# ---------------------------------------------------------------- aggregation

def profile_table(ds, g, lays, edges, hard=False):
    """Long table PROFILE_COLS + PROFILE_EXTRA (one row per bin x layer x K, zero rows included)."""
    return _user(_ap.profile_table)(g, [S._LiteLayer(ly) for ly in lays], edges, hard=hard,
                                    identity=S._identity(ds), note=log.warning)


def profile2d_table(ds, g, lays, edges, dedges, hard=False):
    """Long table PROFILE2D_COLS (+ bin_count labeled_mass weight sample dataset); only (bin, dbin)
    cells holding molecules are written, each with every K of the layer."""
    return _user(_ap.profile2d_table)(g, [S._LiteLayer(ly) for ly in lays], edges, dedges, hard=hard,
                                      identity=S._identity(ds), note=log.warning)


def summary_table(g, lays, prof, hard=False, peak_min_count=0.0):
    """Per (layer, K): SUMMARY_COLS (lite's summary_table)."""
    return _ap.summary_table(g, [ly.id for ly in lays], prof, hard=hard, peak_min_count=peak_min_count)


# ---------------------------------------------------------------- zones

def zone_rois(axis, breaks, dmin, dmax, rois=None, prefix="zone"):
    """[Roi] for the band between consecutive breakpoints (clipped to the ROI union)."""
    clip = unary_union([r.geom for r in rois]) if rois else None
    out = []
    for i, (a, b) in enumerate(zip(breaks, breaks[1:]), start=1):
        geom = axis.band_polygon(dmin, dmax, a, b)
        if clip is not None:
            geom = geom.intersection(clip)
            if geom.is_empty or geom.area <= 0:
                log.warning("zone %d (s %g..%g) lies outside the ROI(s); skipped", i, a, b)
                continue
            geom = roimod.exterior_only(geom)
        name = f"{prefix}{i:02d}"
        out.append(roimod.Roi(name, geom, {"color": ZONE_COLORS[(i - 1) % len(ZONE_COLORS)], "s_start": a,
                                           "s_end": b, "d_min": dmin, "d_max": dmax}))
    return out


def zone_rows(zones, g, dmin, dmax, files=None):
    """ZONES_COLS rows: per zone its s range, band, area, and the band molecules (count, n) whose s lies in it."""
    return _ap.zone_rows([(z.name, z.props["s_start"], z.props["s_end"], z.geom.area) for z in zones], g, dmin, dmax,
                         files)
