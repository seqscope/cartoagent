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
has s in [s0, s1) and d in [dmin, dmax]}, built per segment (rectangles cut at the bisectors of
interior vertices, plus the round outer wedge of a vertex in the zone that starts at or before it), so
a break may sit on a bent vertex; exact up to the arc polygon unless the band folds onto a
non-adjacent part of the axis (checked by sampling, warned); intersected with the ROI union. Masks are per molecule
and cannot be part of a polygon: a zone file selects the band geometry only. Statistical tests on zones go
through punkst (`cartoagent composition / markers / de region -r <zone file>`).
"""

import json
import logging
from pathlib import Path

import numpy as np
import pandas as pd
import shapely
from shapely.geometry import LineString, Polygon, shape
from shapely.ops import unary_union

from cartoagent import roi as roimod, summaries as S
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

PROFILE_COLS = ["layer", "bin", "s_start", "s_mid", "s_end", "K", "name", "color", "mass", "fraction",
                "per1k", "n_molecules", "coverage"]
PROFILE_EXTRA = ["bin_molecules", "bin_count", "labeled_mass", "weight", "sample", "dataset"]
PROFILE2D_COLS = ["layer", "bin", "s_start", "s_mid", "s_end", "dbin", "d_start", "d_mid", "d_end", "K",
                  "name", "color", "mass", "fraction", "per1k", "n_molecules", "coverage"]
GENES_COLS = ["bin", "s_start", "s_mid", "s_end", "gene", "count", "per1k", "bin_count"]
SUMMARY_COLS = ["layer", "K", "name", "color", "mass", "share", "mean_s", "s_q10", "s_q50", "s_q90",
                "peak_mass_s", "peak_mass", "peak_fraction_s", "peak_fraction"]
ZONES_COLS = ["zone", "s_start", "s_end", "d_min", "d_max", "area_um2", "n_molecules", "count", "file"]
ZONE_COLORS = ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd", "#8c564b", "#e377c2", "#7f7f7f",
               "#bcbd22", "#17becf"]
SIGN_CONVENTION = "d > 0 left of the travel direction (y-up frame); right of it in y-down images"


# ---------------------------------------------------------------- axis

class Axis:
    """A polyline in µm with projection of points to (s, d)."""

    def __init__(self, coords, source=None):
        c = np.asarray(coords, dtype=float).reshape(-1, 2)
        if len(c) < 2:
            raise UserFixableError("the axis needs at least 2 vertices")
        if not np.isfinite(c).all():
            raise UserFixableError("axis coordinates must be finite numbers")
        seg = np.hypot(*np.diff(c, axis=0).T)
        keep = np.r_[True, seg > 1e-9]
        if not keep.all():
            log.warning("axis: dropping %d repeated vertex(es)", int((~keep).sum()))
            c = c[keep]
            if len(c) < 2:
                raise UserFixableError("the axis has no length (all vertices coincide)")
        self.coords, self.source = c, source
        self.seg_len = np.hypot(*np.diff(c, axis=0).T)
        self.cum = np.r_[0.0, np.cumsum(self.seg_len)]
        self.length = float(self.cum[-1])

    @property
    def line(self):
        return LineString(self.coords)

    def project(self, x, y):
        """(s, d, inside) per point: arc length of the nearest axis point, signed distance (> 0 left of
        the travel direction, y-up frame) and whether the nearest point is not beyond an end."""
        x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
        n = len(x)
        best = np.full(n, np.inf)
        s = np.zeros(n)
        d = np.zeros(n)
        inside = np.ones(n, dtype=bool)
        nseg = len(self.seg_len)
        for i in range(nseg):
            ax, ay = self.coords[i]
            ux, uy = (self.coords[i + 1] - self.coords[i]) / self.seg_len[i]
            px, py = x - ax, y - ay
            t = px * ux + py * uy                                   # along the segment, µm
            tc = np.clip(t, 0.0, self.seg_len[i])
            qx, qy = px - tc * ux, py - tc * uy                      # point minus its nearest point
            dist2 = qx * qx + qy * qy
            better = dist2 < best - 1e-12
            if not better.any():
                continue
            best = np.where(better, dist2, best)
            s = np.where(better, self.cum[i] + tc, s)
            # sign: cross(u, p - q); for a point off a vertex (q = vertex) this is the side w.r.t. this segment
            cross = ux * qy - uy * qx
            sign = np.where(cross >= 0, 1.0, -1.0)
            d = np.where(better, sign * np.sqrt(dist2), d)
            out = np.zeros(n, dtype=bool)
            if i == 0:
                out |= t < 0
            if i == nseg - 1:
                out |= t > self.seg_len[i]
            inside = np.where(better, ~out, inside)
        return s, d, inside

    def band_polygon(self, dmin, dmax, s0=0.0, s1=None, check=True):
        """Polygon of points with nearest-axis arc length in [s0, s1] and d in [dmin, dmax], built to
        match `project`: per segment the rectangle of its s range, cut at each interior vertex by the
        bisector between the two segments (inner side: the nearer segment wins), plus the round wedge
        of each interior vertex with s0 <= s(vertex) < s1 on the outer side (points whose nearest axis
        point is the vertex itself). Only the neighbouring segments compete, so a band that folds onto
        a non-adjacent part of the axis is approximate (checked by sampling; a warning is logged)."""
        s1 = self.length if s1 is None else min(float(s1), self.length)
        s0 = max(0.0, float(s0))
        if not s1 > s0:
            raise UserFixableError(f"empty axis piece between s = {s0:g} and {s1:g}")
        c, L, cum = self.coords, self.seg_len, self.cum
        u = np.diff(c, axis=0) / L[:, None]
        nrm = np.c_[-u[:, 1], u[:, 0]]                          # left normal
        big = 4.0 * (self.length + abs(dmin) + abs(dmax) + 1.0)
        parts = []
        for i in range(len(L)):
            a, b = max(s0, cum[i]), min(s1, cum[i + 1])
            if b <= a:
                continue
            ta, tb = a - cum[i], b - cum[i]
            A = c[i]
            rect = Polygon([A + ta * u[i] + dmin * nrm[i], A + tb * u[i] + dmin * nrm[i],
                            A + tb * u[i] + dmax * nrm[i], A + ta * u[i] + dmax * nrm[i]])
            for j in (i, i + 1):                                 # start vertex (keep ahead), end vertex (keep behind)
                if (j == i and i == 0) or (j == i + 1 and i == len(L) - 1):
                    continue
                m = u[j - 1] + u[j]                              # normal of the bisector line through the vertex
                if np.hypot(*m) < 1e-9:
                    log.warning("axis reverses at vertex %d; the band polygon there is approximate", j)
                    continue
                m = m / np.hypot(*m)
                v = c[j]
                # half-plane {(p - v) . m <= 0} behind the end vertex, {>= 0} ahead of the start vertex
                sgn = 1.0 if j == i + 1 else -1.0
                w = np.r_[-m[1], m[0]]
                half = Polygon([v + big * w, v + big * w - sgn * big * m, v - big * w - sgn * big * m, v - big * w])
                rect = rect.intersection(half)
            if not rect.is_empty:
                parts.append(rect)
        for j in range(1, len(c) - 1):                           # outer wedges at interior vertices
            if not s0 <= cum[j] < s1:
                continue
            turn = u[j - 1][0] * u[j][1] - u[j - 1][1] * u[j][0]  # > 0: left turn, outer side = right (d < 0)
            if abs(turn) < 1e-12 and float(np.dot(u[j - 1], u[j])) > 0:
                continue
            sig = -1.0 if turn > 0 else 1.0
            lo, hi = (max(0.0, -dmax), -dmin) if sig < 0 else (max(0.0, dmin), dmax)
            if hi <= lo:
                continue
            a0 = np.arctan2(*(sig * nrm[j - 1])[::-1])
            a1 = np.arctan2(*(sig * nrm[j])[::-1])
            da = (a1 - a0 + np.pi) % (2 * np.pi) - np.pi
            ang = a0 + da * np.linspace(0.0, 1.0, max(3, int(np.ceil(abs(da) / (np.pi / 64))) + 1))
            outer = c[j] + hi * np.c_[np.cos(ang), np.sin(ang)]
            inner = c[j] + lo * np.c_[np.cos(ang), np.sin(ang)] if lo > 0 else c[j][None, :]
            parts.append(Polygon(list(map(tuple, outer)) + list(map(tuple, inner[::-1]))))
        poly = unary_union(parts)
        if not poly.is_valid:
            poly = shapely.make_valid(poly)
        # close float slivers between neighbouring pieces
        poly = poly.buffer(1e-6, join_style="mitre").buffer(-1e-6, join_style="mitre")
        if poly.is_empty or poly.area <= 0:
            raise UserFixableError(f"zone s = {s0:g}..{s1:g}, d = {dmin:g}..{dmax:g} has no area")
        if check:
            self._check_polygon(poly, dmin, dmax, s0, s1)
        return poly

    def _check_polygon(self, poly, dmin, dmax, s0, s1, n=20000):
        """Warn when the polygon and the projection selection disagree on > 1% of sampled points."""
        x0, y0, x1, y1 = poly.bounds
        pad = 0.05 * max(x1 - x0, y1 - y0)
        rng = np.random.default_rng(0)
        x, y = rng.uniform(x0 - pad, x1 + pad, n), rng.uniform(y0 - pad, y1 + pad, n)
        s, d, inside = self.project(x, y)
        sel = inside & (s >= s0) & ((s < s1) | (s1 >= self.length)) & (d >= dmin) & (d <= dmax)
        inpoly = roimod.contains_xy(poly, x, y)
        ref = max(int(sel.sum()), 1)
        bad = int((sel != inpoly).sum())
        if bad > 0.01 * ref:
            log.warning("band polygon s = %g..%g differs from the projection on %.1f%% of sampled points "
                        "(the band folds onto another part of the axis: tight bend or vertices closer than "
                        "the band width); zone files are approximate there", s0, s1, 100.0 * bad / ref)
        return bad / ref

    def to_geojson(self, name="axis", **props):
        return {"type": "Feature", "properties": {"name": name, "length_um": round(self.length, 3), **props},
                "geometry": {"type": "LineString", "coordinates": [[round(float(a), 4), round(float(b), 4)]
                                                                     for a, b in self.coords]}}


def parse_axis_coords(spec):
    try:
        v = [float(t) for t in str(spec).replace(";", ",").split(",") if t.strip()]
    except ValueError:
        v = []
    if len(v) < 4 or len(v) % 2:
        raise UserFixableError(f"--axis needs X0,Y0,X1,Y1[,X2,Y2..] in um (an even number >= 4 of values), "
                               f"got '{spec}'")
    return Axis(np.array(v).reshape(-1, 2), source="--axis")


def _lines(doc):
    """LineStrings in a GeoJSON doc (bare geometry, Feature, FeatureCollection, CartoScope wrapper, list)."""
    if isinstance(doc, list):
        for d in doc:
            yield from _lines(d)
        return
    if not isinstance(doc, dict):
        return
    typ = doc.get("type")
    if typ == "FeatureCollection":
        for f in doc.get("features") or []:
            yield from _lines(f)
    elif typ == "Feature":
        if doc.get("geometry"):
            yield from _lines(doc["geometry"])
    elif typ in ("LineString", "MultiLineString"):
        g = shape(doc)
        yield from (getattr(g, "geoms", None) or [g])
    elif "geometry" in doc:   # CartoScope wrapper
        yield from _lines(doc["geometry"])


def load_axis(path):
    p = Path(path)
    if not p.exists():
        raise UserFixableError(f"axis file not found: {path}")
    try:
        doc = json.loads(p.read_text())
    except json.JSONDecodeError as e:
        raise UserFixableError(f"{path}: not JSON ({e})")
    lines = list(_lines(doc))
    if len(lines) != 1:
        raise UserFixableError(f"{path}: expected exactly one LineString (the axis), found {len(lines)}")
    return Axis(np.asarray(lines[0].coords)[:, :2], source=str(p))


def parse_range(spec, what="--depth-range"):
    try:
        a, b = (float(t) for t in str(spec).split(","))
    except ValueError:
        raise UserFixableError(f"{what} needs DMIN,DMAX in um, got '{spec}'")
    if not a < b:
        raise UserFixableError(f"{what}: DMIN must be < DMAX, got '{spec}'")
    return a, b


def parse_masks(specs):
    """--mask LAYER:K,K (repeatable) -> [(layer, set of K)]."""
    out = []
    for spec in specs or []:
        layer, sep, ks = str(spec).rpartition(":")
        try:
            vals = {int(k) for k in ks.split(",") if k.strip()}
        except ValueError:
            vals = set()
        if not sep or not layer or not vals:
            raise UserFixableError(f"--mask needs LAYER:K,K with integer K, got '{spec}'")
        out.append((layer, vals))
    return out


def parse_breaks(spec, length=None):
    """'S0,S1,..' in um; the word 'end' stands for the axis length."""
    try:
        v = [float(length if t.strip().lower() == "end" and length is not None else t)
             for t in str(spec).split(",") if t.strip()]
    except ValueError:
        v = []
    if len(v) < 2 or any(b <= a for a, b in zip(v, v[1:])):
        raise UserFixableError(f"--write-zones needs >= 2 increasing positions S0,S1,.. in um, got '{spec}'")
    if length is not None and (v[0] < 0 or v[-1] > length + 1e-6):
        raise UserFixableError(f"--write-zones positions must lie in 0..{length:.1f} (the axis length), got '{spec}'")
    return v


# ---------------------------------------------------------------- molecule selection

def select(df, axis, dmin, dmax, rois=None, masks=()):
    """Molecules of the band (adds columns s, d). rois: list of Roi (union) or None. masks: [(layer, Ks)].
    Returns (table, counts) where counts records how many molecules each step kept."""
    s, d, inside = axis.project(df["x"].to_numpy(), df["y"].to_numpy())
    keep = inside & (d >= dmin) & (d <= dmax)
    counts = {"extracted": int(len(df)), "in_band": int(keep.sum())}
    if rois:
        geom = unary_union([r.geom for r in rois])
        keep &= roimod.contains_xy(geom, df["x"].to_numpy(), df["y"].to_numpy())
        counts["in_roi"] = int(keep.sum())
    for layer, ks in masks:
        col = f"{layer}_K1"
        if col not in df.columns:
            raise UserFixableError(f"--mask layer '{layer}' is not in the molecule table")
        keep &= np.isin(df[col].to_numpy(), list(ks))
        counts[f"mask {layer}:{','.join(map(str, sorted(ks)))}"] = int(keep.sum())
    out = df.loc[keep].copy()
    out["s"], out["d"] = s[keep], d[keep]
    return out.reset_index(drop=True), counts


def bin_edges(length, width):
    """Bin edges 0, width, 2*width, .., length (the last bin may be shorter)."""
    if width <= 0:
        raise UserFixableError("bin width must be > 0")
    n = max(1, int(np.ceil(length / width - 1e-9)))
    e = width * np.arange(n + 1, dtype=float)
    e[-1] = length
    return e


def depth_edges(dmin, dmax, width):
    """d bin edges from dmin in steps of width (the last bin ends at dmax and may be shorter)."""
    return dmin + bin_edges(dmax - dmin, width)


def _bin_index(v, edges):
    i = np.searchsorted(edges, v, side="right") - 1
    return np.clip(i, 0, len(edges) - 2)


# ---------------------------------------------------------------- aggregation

def _label_mass(g, lid, hard, n, idx, nb):
    """(nb x n) mass and K1 molecule counts by index `idx` (0..nb-1) for one layer."""
    mass = np.zeros(nb * n)
    for k, w in S.slots(g, lid, hard):
        ok = k >= 0
        mass += np.bincount(idx[ok] * n + k[ok], weights=w[ok], minlength=nb * n)
    k1 = g[f"{lid}_K1"].to_numpy().astype(np.int64)
    ok = k1 >= 0
    nmol = np.bincount(idx[ok] * n + k1[ok], minlength=nb * n)
    return mass.reshape(nb, n), nmol.reshape(nb, n)


def n_labels(lay, g, hard):
    return S._n_labels(lay, [k for k, _ in S.slots(g, lay.id, hard)])


def profile_table(ds, g, lays, edges, hard=False):
    """Long table PROFILE_COLS + PROFILE_EXTRA (one row per bin x layer x K, zero rows included)."""
    nb = len(edges) - 1
    idx = _bin_index(g["s"].to_numpy(), edges)
    cnt = g["count"].to_numpy(dtype=float)
    bin_count = np.bincount(idx, weights=cnt, minlength=nb)
    bin_mol = np.bincount(idx, minlength=nb)
    rows = []
    for ly in lays:
        n = n_labels(ly, g, hard)
        mass, nmol = _label_mass(g, ly.id, hard, n, idx, nb)
        lab = mass.sum(axis=1)
        names, colors = S._names_colors(ly, n)
        with np.errstate(invalid="ignore", divide="ignore"):
            frac = mass / lab[:, None]
            per1k = 1000.0 * mass / bin_count[:, None]
            cov = lab / bin_count
        b = np.repeat(np.arange(nb), n)
        rows.append(pd.DataFrame({
            "layer": ly.id, "bin": b, "s_start": edges[b], "s_mid": (edges[b] + edges[b + 1]) / 2,
            "s_end": edges[b + 1], "K": np.tile(np.arange(n), nb), "name": np.tile(names, nb),
            "color": np.tile(colors, nb), "mass": mass.ravel(), "fraction": frac.ravel(),
            "per1k": per1k.ravel(), "n_molecules": nmol.ravel(), "coverage": np.repeat(cov, n),
            "bin_molecules": np.repeat(bin_mol, n), "bin_count": np.repeat(bin_count, n),
            "labeled_mass": np.repeat(lab, n), "weight": "top" if hard else "posterior",
            **S._identity(ds)}))
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(columns=PROFILE_COLS + PROFILE_EXTRA)


def profile2d_table(ds, g, lays, edges, dedges, hard=False):
    """Long table PROFILE2D_COLS (+ bin_count labeled_mass weight sample dataset); only (bin, dbin)
    cells holding molecules are written, each with every K of the layer."""
    nb, nd = len(edges) - 1, len(dedges) - 1
    cell = _bin_index(g["s"].to_numpy(), edges) * nd + _bin_index(g["d"].to_numpy(), dedges)
    cnt = g["count"].to_numpy(dtype=float)
    ccount = np.bincount(cell, weights=cnt, minlength=nb * nd)
    occupied = np.flatnonzero(np.bincount(cell, minlength=nb * nd) > 0)
    rows = []
    for ly in lays:
        n = n_labels(ly, g, hard)
        mass, nmol = _label_mass(g, ly.id, hard, n, cell, nb * nd)
        mass, nmol = mass[occupied], nmol[occupied]
        lab = mass.sum(axis=1)
        cc = ccount[occupied]
        names, colors = S._names_colors(ly, n)
        with np.errstate(invalid="ignore", divide="ignore"):
            frac = mass / lab[:, None]
            per1k = 1000.0 * mass / cc[:, None]
            cov = lab / cc
        bi, di = np.repeat(occupied // nd, n), np.repeat(occupied % nd, n)
        rows.append(pd.DataFrame({
            "layer": ly.id, "bin": bi, "s_start": edges[bi], "s_mid": (edges[bi] + edges[bi + 1]) / 2,
            "s_end": edges[bi + 1], "dbin": di, "d_start": dedges[di], "d_mid": (dedges[di] + dedges[di + 1]) / 2,
            "d_end": dedges[di + 1], "K": np.tile(np.arange(n), len(occupied)),
            "name": np.tile(names, len(occupied)), "color": np.tile(colors, len(occupied)),
            "mass": mass.ravel(), "fraction": frac.ravel(), "per1k": per1k.ravel(), "n_molecules": nmol.ravel(),
            "coverage": np.repeat(cov, n), "bin_count": np.repeat(cc, n), "labeled_mass": np.repeat(lab, n),
            "weight": "top" if hard else "posterior", **S._identity(ds)}))
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(columns=PROFILE2D_COLS)


def genes_table(g, genes, edges):
    """Per (bin, gene): molecule count (sum of `count`) and per 1000 molecules of the bin."""
    nb = len(edges) - 1
    idx = _bin_index(g["s"].to_numpy(), edges)
    cnt = g["count"].to_numpy(dtype=float)
    bin_count = np.bincount(idx, weights=cnt, minlength=nb)
    gene = g["gene"].astype(str).to_numpy()
    rows = []
    for name in genes:
        m = gene == name
        c = np.bincount(idx[m], weights=cnt[m], minlength=nb)
        with np.errstate(invalid="ignore", divide="ignore"):
            per1k = 1000.0 * c / bin_count
        rows.append(pd.DataFrame({"bin": np.arange(nb), "s_start": edges[:-1], "s_mid": (edges[:-1] + edges[1:]) / 2,
                                  "s_end": edges[1:], "gene": name, "count": c, "per1k": per1k,
                                  "bin_count": bin_count}))
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(columns=GENES_COLS)


def weighted_quantiles(v, w, qs):
    """Quantiles of v with weights w (lower weighted quantile: smallest v whose cumulative weight >= q)."""
    w = np.asarray(w, dtype=float)
    if w.sum() <= 0:
        return [np.nan] * len(qs)
    o = np.argsort(v, kind="stable")
    v, cw = np.asarray(v)[o], np.cumsum(w[o])
    cw /= cw[-1]
    return [float(v[min(np.searchsorted(cw, q - 1e-12), len(v) - 1)]) for q in qs]


def summary_table(g, lays, prof, hard=False, peak_min_count=0.0):
    """Per (layer, K): SUMMARY_COLS, from the molecules (mean / quantiles of s) and the profile (peaks).
    The fraction peak only considers bins holding >= peak_min_count molecules (a near-empty bin can
    have any fraction); the mass peak considers every bin."""
    s = g["s"].to_numpy()
    rows = []
    for ly in lays:
        p = prof[prof.layer == ly.id]
        n = int(p["K"].max()) + 1 if len(p) else 0
        tot = np.zeros(n)
        mean_s = np.full(n, np.nan)
        qs = np.full((n, 3), np.nan)
        per_k = {}
        for k, w in S.slots(g, ly.id, hard):
            for kk in np.unique(k[k >= 0]):
                m = k == kk
                ss, ww = per_k.get(kk, ([], []))
                per_k[kk] = (ss + [s[m]], ww + [w[m]])
        for kk, (ss, ww) in per_k.items():
            sv, wv = np.concatenate(ss), np.concatenate(ww)
            tot[kk] = wv.sum()
            if tot[kk] > 0:
                mean_s[kk] = float((sv * wv).sum() / tot[kk])
                qs[kk] = weighted_quantiles(sv, wv, (0.1, 0.5, 0.9))
        lab = tot.sum()
        for kk in range(n):
            pk = p[p.K == kk]
            if pk.empty:
                continue
            im = pk["mass"].idxmax() if pk["mass"].max() > 0 else None
            fr = pk["fraction"].where(pk["bin_count"] >= peak_min_count).fillna(-1)
            jf = fr.idxmax() if fr.max() > 0 else None
            rows.append({"layer": ly.id, "K": kk, "name": pk["name"].iloc[0], "color": pk["color"].iloc[0],
                         "mass": tot[kk], "share": tot[kk] / lab if lab > 0 else np.nan, "mean_s": mean_s[kk],
                         "s_q10": qs[kk, 0], "s_q50": qs[kk, 1], "s_q90": qs[kk, 2],
                         "peak_mass_s": pk.at[im, "s_mid"] if im is not None else np.nan,
                         "peak_mass": pk.at[im, "mass"] if im is not None else 0.0,
                         "peak_fraction_s": pk.at[jf, "s_mid"] if jf is not None else np.nan,
                         "peak_fraction": pk.at[jf, "fraction"] if jf is not None else 0.0})
    return pd.DataFrame(rows, columns=SUMMARY_COLS)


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
    files = files or {}
    rows = []
    for z in zones:
        m = (g["s"] >= z.props["s_start"]) & (g["s"] < z.props["s_end"])
        rows.append({"zone": z.name, "s_start": z.props["s_start"], "s_end": z.props["s_end"], "d_min": dmin,
                     "d_max": dmax, "area_um2": z.geom.area, "n_molecules": int(m.sum()),
                     "count": float(g.loc[m, "count"].sum()), "file": str(files.get(z.name, ""))})
    return rows
