"""Hexagon lattices: exact region outlines, coordinate joins, and the punkst-format files of a `fit prep` directory.

Library only; no command line. Four parts:

1. Outlines on a hexagon lattice (`lattice`, `outline`, `simplify`, `layer_outlines`). A region is a set of pointy-top
   hexagons on one lattice: rows pitch * sqrt(3) / 2 apart, alternate rows shifted pitch / 2 (the punkst `tiles2hex`
   grid). Its outline is every hexagon edge whose neighbour across it is not in the region. Edges are chained into rings
   on integer vertex keys, so rings close exactly; outer rings keep the hexagons' winding and holes the opposite, and each
   hole goes to the smallest outer ring that contains it. Every hexagon centre of a region lies inside its outline under
   the even-odd rule, and no other region's centre does. `simplify` (Douglas-Peucker per ring, tolerance in pitches)
   cuts the vertex count about 5-10x at 1 pitch; edge hexagons can then fall on either side. With a section id per
   hexagon the lattice is fitted per section, so Tissue sections on lattices offset from each other each get exact
   outlines. Coordinates stay in the input frame: hexagon centres from `molecules.load_hexes` are Catalog micrometres,
   the frame of an ROI.

2. Pitch and joins (`sample_pitch`, `join_tol`, `coord_decimals`, `co_ordered`, `to_master` / `on_master`,
   `kit_key_join`, `kdtree_join`). Tolerances and decimals scale with the pitch: join_tol(pitch) = min(0.01, pitch / 1000)
   and coord_decimals(pitch) keep the values used on lattices of 10 or more coordinate units and shrink below that (an
   18 um pitch stored in metres is 1.8e-5, where a fixed 0.01 matches dozens of rows). Every join refuses an ambiguous
   match instead of taking the first candidate, and `kdtree_join` lets each hexagon be claimed by one row at most.

3. Readers and writers of the punkst-format files that cartoagent itself writes in a `fit prep` directory
   (`prep_paths` names them):
     hex.txt                `key x y nfeat nmol "gene count" "gene count" ...` (one line per hexagon; gene = index
                            into the dictionary of hex.json), with hex.json (punkst metadata: offset_data, hex_size,
                            n_units, n_features, dictionary, header_info) and hex.feature.stats.tsv (the punkst
                            `tiles2hex` feature sidecar, one row per feature in index order)
     <model>.results.tsv    `#random_key x y 0 .. K-1`: one row per hexagon, in hex.txt row order (a fit may drop
                            rows, never reorder them), the K posteriors
     <model>.model.tsv      `Feature 0 .. K-1`: gene x factor pseudo-counts
   These readers are used on prep directories that cartoagent wrote: from Catalog data, by running punkst on them,
   or, on the fic route of a local Run directory (docs/adr/0010-local-ficture2-route.md, which amends
   docs/adr/0005), with the run's own `<s>.hex_<N>.txt/.json` copied in and its theta and model matrix rewritten
   in these layouts (cartoagent.fitprep). Per-hexagon gene counts are not in a Catalog: on the pmtiles route `fit
   prep` builds them by assigning Catalog molecules to hexagon centres (`assign_to_centres`, `count_matrix`); a
   Run directory has them already.

4. `assign_to_centres(mx, my, cx, cy, pitch)`: the nearest hexagon centre of each point within pitch / sqrt(3) (the
   hexagon's circumradius, so every point inside a hexagon reaches its centre), -1 when none is that close.

Errors are `HexgridError`, a user-fixable error (exit 4) that is also a ValueError.
"""
import json
import math
import os
from pathlib import Path
from typing import NamedTuple

import numpy as np

from .errors import UserFixableError


class HexgridError(UserFixableError, ValueError):
    """A lattice, join or prep-file problem the user can fix (exit 4)."""


# ======================================================================== 1. outlines on a hexagon lattice

# vertex k of a pointy-top hexagon in integer units (x in pitch / 2, y in R / 2 with R = pitch / sqrt(3)); edge k runs k -> k+1
_VX = (0, 1, 1, 0, -1, -1)
_VY = (-2, -1, 1, 2, 1, -1)
_NB = ((1, -1), (2, 0), (1, 1), (-1, 1), (-2, 0), (-1, -1))   # the neighbour across edge k, in (column, row) lattice steps


def lattice(x, y, pitch):
    """Hexagon centres -> integer (column, row) on the brick lattice, plus the origin (x0, y0). Columns count pitch / 2,
    rows pitch * sqrt(3) / 2; a centre's column and row share parity. Refuses coordinates that are not on one lattice."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    ux, uy = pitch / 2.0, pitch * np.sqrt(3) / 2.0
    y0 = float(np.median(y - np.round(y / uy) * uy)); r = np.round((y - y0) / uy).astype(np.int64)
    x0 = float(np.median(x - np.round(x / ux) * ux)); c = np.round((x - x0) / ux).astype(np.int64)
    if ((c + r) % 2 != 0).mean() > 0.5:
        c, x0 = c - 1, x0 + ux
    off = ((c + r) % 2 != 0).mean()
    err = max(np.abs(x - (x0 + c * ux)).max(), np.abs(y - (y0 + r * uy)).max()) if len(x) else 0.0
    if off > 0.01 or err > pitch / 4:
        raise HexgridError(f"not one hexagon lattice at pitch {pitch}: {off:.3f} of centres off parity, "
                           f"max offset {err:.3g}")
    return c, r, x0, y0


def _rings(cells):
    nxt = {}
    for c, r in cells:
        for k, (dc, dr) in enumerate(_NB):
            if (c + dc, r + dr) not in cells:
                a = (c + _VX[k], 3 * r + _VY[k]); b = (c + _VX[(k + 1) % 6], 3 * r + _VY[(k + 1) % 6])
                nxt.setdefault(a, []).append(b)
    rings = []
    while nxt:
        start = next(iter(nxt)); ring = [start]; v = start
        while True:                      # in-degree = out-degree everywhere, so the walk returns to its start
            ends = nxt[v]; w = ends.pop()
            if not ends:
                del nxt[v]
            ring.append(w); v = w
            if v == start:
                break
        rings.append(ring)
    return rings


def _area2(ring):
    a = np.asarray(ring, float)
    return float(np.sum(a[:-1, 0] * a[1:, 1] - a[1:, 0] * a[:-1, 1]))


def inside(pt, rings):
    """Even-odd point-in-polygon over any number of closed rings (holes and separate pieces alike)."""
    x, y = pt; hit = 0
    for ring in rings:
        a = np.asarray(ring, float); x1, y1, x2, y2 = a[:-1, 0], a[:-1, 1], a[1:, 0], a[1:, 1]
        cross = (y1 > y) != (y2 > y)
        xs = (x2 - x1) * (y - y1) / np.where(y2 == y1, 1.0, y2 - y1) + x1
        hit += int(np.count_nonzero(cross & (x < xs)))
    return hit % 2 == 1


def outline(c, r, x0, y0, pitch):
    """Integer lattice cells of one region -> list of polygons, each [outer, hole, ...] of (x, y) rings, first == last."""
    cells = set(zip(np.asarray(c).tolist(), np.asarray(r).tolist()))
    rings = _rings(cells)
    ref = np.sign(_area2([(_VX[k], _VY[k]) for k in range(6)] + [(_VX[0], _VY[0])]))
    outer = [g for g in rings if np.sign(_area2(g)) == ref]; holes = [g for g in rings if np.sign(_area2(g)) != ref]
    polys = [[o] for o in outer]
    for h in holes:
        p = np.mean(np.asarray(h[:-1], float), 0)
        cand = [(abs(_area2(o)), i) for i, o in enumerate(outer) if inside(p, [o])]
        if cand:
            polys[min(cand)[1]].append(h)
        else:                            # a hole whose vertex mean falls outside every outer: keep it as its own piece
            polys.append([h[::-1]])
    R = pitch / np.sqrt(3)
    return [[[(x0 + X * pitch / 2.0, y0 + Y * R / 2.0) for X, Y in ring] for ring in poly] for poly in polys]


def simplify(ring, tol):
    """Douglas-Peucker on a closed ring (first == last), split at the vertex farthest from the first; keeps >= 4 points."""
    a = np.asarray(ring, float)[:-1]
    if len(a) < 8 or tol <= 0:
        return ring
    far = int(np.argmax(((a - a[0]) ** 2).sum(1)))
    b = np.vstack([a, a[:1]]); keep = np.zeros(len(b), bool); keep[[0, far, len(a)]] = True
    stack = [(0, far), (far, len(a))]
    while stack:
        i, j = stack.pop()
        if j - i < 2:
            continue
        p, q = b[i], b[j]; seg = q - p; L = float(np.hypot(*seg)) or 1.0
        d = np.abs(seg[0] * (b[i + 1:j, 1] - p[1]) - seg[1] * (b[i + 1:j, 0] - p[0])) / L
        k = int(np.argmax(d))
        if d[k] > tol:
            m = i + 1 + k; keep[m] = True; stack += [(i, m), (m, j)]
    out = [tuple(v) for v in b[keep]]
    return out if len(out) >= 4 else ring


def layer_outlines(x, y, labels, pitch, mask=None, tol_pitch=0.0, digits=1, prefix="region", sections=None):
    """One GeoJSON Feature (a MultiPolygon) per label >= 0 of the hexagons (x, y), restricted to `mask`, coordinates
    rounded to `digits`. Properties: title `<prefix>_<label>`, region (the label), hexagons (its count). tol_pitch > 0
    simplifies every ring at that many pitches. sections: a section id per hexagon; the lattice is then fitted per
    section (Tissue sections may sit on lattices offset from each other) and a label's pieces in every section go into
    its one MultiPolygon."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    labels = np.asarray(labels); mask = np.ones(len(labels), bool) if mask is None else np.asarray(mask, bool)
    sec = np.zeros(len(labels), np.int64) if sections is None else np.asarray(sections)
    fits = []
    for s in np.unique(sec):
        ms = np.flatnonzero(sec == s)
        try:
            fits.append((ms, lattice(x[ms], y[ms], pitch)))
        except HexgridError as e:
            raise HexgridError(f"section {s}: {e}") from None
    feats = []
    for reg in sorted(set(labels[mask & (labels >= 0)].tolist())):
        m = mask & (labels == reg)
        polys = []
        for ms, (c, r, x0, y0) in fits:
            sel = m[ms]
            if sel.any():
                polys += outline(c[sel], r[sel], x0, y0, pitch)
        if tol_pitch > 0:
            polys = [[simplify(ring, tol_pitch * pitch) for ring in poly] for poly in polys]
        geo = [[[[round(float(px), digits), round(float(py), digits)] for px, py in ring] for ring in poly]
               for poly in polys]
        feats.append({"type": "Feature",
                      "properties": {"title": f"{prefix}_{reg}", "region": int(reg), "hexagons": int(m.sum())},
                      "geometry": {"type": "MultiPolygon", "coordinates": geo}})
    return feats


# ======================================================================== 2. pitch, tolerances and joins

JOIN_TOL = 0.01                  # coordinate units: the joins used on lattices of 12-36 units


def _check_pitch(pitch):
    pitch = float(pitch)
    if not (math.isfinite(pitch) and pitch > 0):
        raise HexgridError(f"pitch must be a finite number > 0, got {pitch!r}")
    return pitch


def join_tol(pitch):
    """Coordinate tolerance of the co-ordered / subsequence joins on a lattice of pitch `pitch`: min(JOIN_TOL, pitch / 1000),
    which is exactly 0.01 on every lattice of 10 or more coordinate units."""
    return min(JOIN_TOL, _check_pitch(pitch) / 1000.0)


def coord_decimals(pitch, base=2):
    """Decimals a coordinate writer keeps on a lattice of pitch `pitch`: `base` while pitch >= 1 coordinate unit, one more
    per decade below it, so the written resolution stays <= pitch / 10**base."""
    pitch = _check_pitch(pitch)
    return int(base) if pitch >= 1 else int(base) + int(math.ceil(-math.log10(pitch) - 1e-12))


def sample_pitch(xy, n=20000, seed=0):
    """Median nearest-neighbour distance of the rows xy (N, 2), on a sample of up to n rows (exact duplicates removed
    first: a repeated centre is not a lattice step). Use it to pick a tolerance or decimals, not as a result."""
    from scipy.spatial import cKDTree
    xy = np.unique(np.asarray(xy, np.float64).reshape(-1, 2), axis=0)
    if len(xy) < 2:
        raise HexgridError("a pitch needs at least two distinct rows")
    pick = np.random.default_rng(seed).choice(len(xy), n, replace=False) if len(xy) > n else np.arange(len(xy))
    return float(np.median(cKDTree(xy).query(xy[pick], k=2)[0][:, 1]))


def _tokens(s):
    """'g c\\tg c ...' -> (n, 2) int64 [gene index, count]."""
    if not s:
        return np.zeros((0, 2), np.int64)
    return np.array(s.split(), dtype=np.int64).reshape(-1, 2)


def co_ordered(hex_path, results_path, max_rows=0, tol=JOIN_TOL):
    """Yield (i, tokens (n, 2) int64 [gene index, count], theta) per hex-file row; theta is the co-ordered results row's
    K posterior STRINGS, or None when the fit dropped that row. Two-pointer walk: a results row belongs to the current hex
    row when both coordinates agree within tol (use join_tol(pitch)). A results row that also lies within tol of the next
    hex row is ambiguous and refused. A full pass (max_rows 0) refuses results rows left over at the end."""
    with open(results_path) as theta_f:
        K = len(theta_f.readline().rstrip("\n").split("\t")) - 3
        tcur = theta_f.readline()
        last = None                                  # (x, y) of the results row matched on the previous hex row
        with open(hex_path) as hex_f:
            for i, hline in enumerate(hex_f):
                if max_rows and i >= max_rows:
                    return
                hf = hline.rstrip("\n").split("\t", 5)
                hx, hy = float(hf[1]), float(hf[2])
                if last is not None and abs(last[0] - hx) <= tol and abs(last[1] - hy) <= tol:
                    raise HexgridError(f"hex rows {i - 1} and {i} both lie within {tol} of results row ({last[0]}, "
                                       f"{last[1]}): ambiguous co-ordered match (tolerance too coarse for this lattice)")
                tk = _tokens(hf[5].replace("\t", " ") if len(hf) > 5 else "")
                th = None; last = None
                if tcur:
                    tf = tcur.split("\t", 3)
                    tx, ty = float(tf[1]), float(tf[2])
                    if abs(tx - hx) <= tol and abs(ty - hy) <= tol:
                        th = tcur.rstrip("\n").split("\t")[3:3 + K]
                        tcur = theta_f.readline(); last = (tx, ty)
                yield i, tk, th
        if tcur:
            raise HexgridError(f"{results_path}: results rows left over after the hex file ended: the two files are not "
                               "co-ordered")


def to_master(keys, x, y, mkeys, mx, my, tol=JOIN_TOL):
    """Position of each row (x, y[, keys]) in the master (mx, my[, mkeys]): an order-preserving subsequence walk;
    coordinates compared within tol (use join_tol(pitch)), keys too when given. Without keys, a row within tol of two or
    more master rows is ambiguous and refused: the walk would take the first."""
    if keys is None and len(x) and len(mx):
        from scipy.spatial import cKDTree
        q = np.column_stack([np.asarray(x, np.float64), np.asarray(y, np.float64)])
        n = cKDTree(np.column_stack([np.asarray(mx, np.float64), np.asarray(my, np.float64)])).query_ball_point(
            q, r=tol, p=np.inf, return_length=True)
        if (n > 1).any():
            i = int(np.argmax(n > 1))
            raise HexgridError(f"row {i} ({x[i]}, {y[i]}) lies within {tol} of {int(n[i])} master rows: ambiguous "
                               f"coordinate match ({int((n > 1).sum())} such rows; tolerance too coarse for this lattice)")
    idx = np.empty(len(x), np.int64)
    j, nm = 0, len(mx)
    for i in range(len(x)):
        while j < nm and (abs(mx[j] - x[i]) > tol or abs(my[j] - y[i]) > tol
                          or (keys is not None and mkeys[j] != keys[i])):
            j += 1
        if j >= nm:
            raise HexgridError(f"row {i} ({x[i]}, {y[i]}) not found in the master after its predecessor: "
                               "not an order-preserving subsequence")
        idx[i] = j
        j += 1
    return idx


def on_master(n, idx, arr, fill=-1):
    """Scatter arr onto n master rows at positions idx (from to_master); other rows get `fill`."""
    out = np.full(n, fill, np.int64)
    out[idx] = arr
    return out


def kit_key_join(xy, kx, ky, kdom, missing=-2, decimals=2):
    """Label kdom of the row (kx, ky) at each point of xy, matched on (round(x, d), round(y, d)) with d = decimals (use
    coord_decimals(pitch)); `missing` where no row has that key. Two rows on one key with different labels are
    ambiguous and refused (a dict would keep the last); repeated rows with the same label are fine."""
    key = {}
    for x, y, d in zip(kx, ky, kdom):
        k = (round(float(x), decimals), round(float(y), decimals))
        if key.get(k, int(d)) != int(d):
            raise HexgridError(f"rows at {k} (rounded to {decimals} decimals) carry labels {key[k]} and {int(d)}: "
                               "ambiguous key join (too few decimals for this lattice)")
        key[k] = int(d)
    return np.array([key.get((round(float(x), decimals), round(float(y), decimals)), missing) for x, y in xy],
                    dtype=np.int64)


def kdtree_join(hx, hy, px, py, tol):
    """Nearest hex row (hx, hy) of every row (px, py) within `tol` -> (ii, ok, dd): index, within-tol flag, distance.
    Refuses when two rows claim one hex row. A tolerance of pitch / 4 suits rows stored as float32 coordinates, which
    rounded-key joins would partly drop."""
    from scipy.spatial import cKDTree
    dd, ii = cKDTree(np.column_stack([hx, hy]).astype(np.float64)).query(
        np.column_stack([px, py]).astype(np.float64))
    ok = dd <= tol
    if len(np.unique(ii[ok])) != int(ok.sum()):
        raise HexgridError(f"two rows claim one hexagon within {tol}: tolerance too coarse or duplicate rows")
    return ii, ok, dd


# ======================================================================== 3. punkst-format prep files

def prep_paths(directory, model=None):
    """The file names of a `fit prep` directory: hex (hex.txt), meta (hex.json), features (hex.feature.stats.tsv), and,
    with a model id, results (<model>.results.tsv) and model (<model>.model.tsv)."""
    d = Path(directory)
    out = {"hex": d / "hex.txt", "meta": d / "hex.json", "features": d / "hex.feature.stats.tsv"}
    if model is not None:
        out["results"] = d / f"{model}.results.tsv"
        out["model"] = d / f"{model}.model.tsv"
    return out


def _prefix(hex_path):
    """punkst's output prefix: the hex file path without its last extension (hex.txt -> hex)."""
    p = str(hex_path)
    stem, ext = os.path.splitext(p)
    return stem if ext else p


def meta_path(hex_path):
    return Path(_prefix(hex_path) + ".json")


def features_path(hex_path):
    return Path(_prefix(hex_path) + ".feature.stats.tsv")


def count_matrix(hex_index, gene_index, n_hex, n_genes, counts=None):
    """Sparse (n_hex, n_genes) int64 CSR of molecule counts; rows with hex_index < 0 (unassigned) are ignored."""
    from scipy import sparse
    h = np.asarray(hex_index, np.int64); g = np.asarray(gene_index, np.int64)
    c = np.ones(len(h), np.int64) if counts is None else np.asarray(counts, np.int64)
    keep = h >= 0
    m = sparse.coo_matrix((c[keep], (h[keep], g[keep])), shape=(int(n_hex), int(n_genes)), dtype=np.int64).tocsr()
    m.sum_duplicates()
    return m


def random_keys(n, seed=1):
    """n reproducible random keys (8 hex digits): punkst's first hex-file column, sorted to shuffle rows for training."""
    v = np.random.default_rng(seed).integers(0, 2 ** 32, size=int(n), dtype=np.uint64)
    return np.array([f"{int(k):08x}" for k in v], dtype=object)


def _feature_stats(m, names, idf_q=95.0, idf_power=0.3, idf_min=0.1, idf_max=5.0):
    """punkst FeatureOccurrenceStats::writeTsv rows from a CSR count matrix (emitted units only)."""
    n_units = m.shape[0]
    F = m.shape[1]
    csc = m.tocsc()
    total = np.asarray(m.sum(0)).ravel().astype(np.int64)
    present = np.diff(csc.indptr).astype(np.int64)
    data = csc.data
    col = np.repeat(np.arange(F), np.diff(csc.indptr))
    gt1 = np.bincount(col[data > 1], minlength=F).astype(np.int64)
    gt2 = np.bincount(col[data > 2], minlength=F).astype(np.int64)
    gtm = np.bincount(col[data * n_units > total[col]], minlength=F).astype(np.int64) if n_units else np.zeros(F, np.int64)
    raw_idf = np.maximum(0.0, np.log(n_units / (1.0 + present))) if n_units else np.zeros(F)
    q = float(np.percentile(raw_idf, min(100.0, max(0.0, idf_q)))) if F else 0.0
    idf = np.minimum(1.0, (raw_idf / q) ** idf_power) if q > 0 else np.zeros(F)
    idf = idf_min + (1.0 - idf_min) * idf
    corpus = int(total.sum())
    with np.errstate(divide="ignore"):
        raw_info = np.where(total > 0, np.log2(corpus / np.maximum(total, 1)), np.inf) if corpus else np.zeros(F)
    mean = float(np.sum(total[total > 0] / corpus * raw_info[total > 0])) if corpus else 0.0
    if not math.isfinite(mean) or mean <= 0:
        mean = 1.0
    info = np.where(np.isfinite(raw_info), np.minimum(idf_max, raw_info / mean), idf_max)
    return [(names[i], total[i], present[i], gt1[i], gt2[i], gtm[i], idf[i], info[i]) for i in range(F)]


def write_hex(path, x, y, counts, features, pitch, *, keys=None, seed=1, min_count=1, sort_keys=True, decimals=None):
    """Write a punkst hex file and its sidecars: `path` (hex.txt), <prefix>.json and <prefix>.feature.stats.tsv.

    x, y: hexagon centres (N,); counts: (N, F) molecule counts (a scipy sparse matrix or dense array; see count_matrix);
    features: the F gene names in column order (the hex.json dictionary); pitch: centre-to-centre distance (hex.json
    stores punkst's hex_size = pitch / sqrt(3)). Hexagons with fewer than `min_count` molecules are left out, as punkst
    `tiles2hex --min-count` does. keys: punkst random keys (default: random_keys(N, seed)); with sort_keys the lines are
    ordered by key, which shuffles them for `topic-model` the way punkst's `sort -k1,1` does. decimals: coordinate
    decimals (default coord_decimals(pitch, 4); punkst writes 4).

    Returns `order`: for each written line, the index of its input hexagon. Write the results file in this order."""
    from scipy import sparse
    pitch = _check_pitch(pitch)
    x = np.asarray(x, np.float64); y = np.asarray(y, np.float64)
    m = sparse.csr_matrix(counts, dtype=np.int64)
    m.sum_duplicates(); m.eliminate_zeros()
    n, F = m.shape
    features = [str(f) for f in features]
    if len(x) != n or len(y) != n:
        raise HexgridError(f"{n} count rows for {len(x)} x and {len(y)} y")
    if len(features) != F:
        raise HexgridError(f"{len(features)} feature names for {F} count columns")
    if len(set(features)) != F:
        raise HexgridError("feature names repeat: the hex.json dictionary needs unique names")
    if m.nnz and int(m.data.min()) < 0:
        raise HexgridError("negative molecule counts")
    keys = random_keys(n, seed) if keys is None else np.asarray(keys, dtype=object)
    if len(keys) != n:
        raise HexgridError(f"{len(keys)} keys for {n} hexagons")
    nmol = np.asarray(m.sum(1)).ravel().astype(np.int64)
    order = np.flatnonzero(nmol >= int(min_count))
    if sort_keys:
        order = order[np.argsort(keys[order].astype(str), kind="stable")]
    dec = coord_decimals(pitch, 4) if decimals is None else int(decimals)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as fh:
        for i in order:
            a, b = m.indptr[i], m.indptr[i + 1]
            toks = "\t".join(f"{g} {c}" for g, c in zip(m.indices[a:b].tolist(), m.data[a:b].tolist()))
            fh.write(f"{keys[i]}\t{x[i]:.{dec}f}\t{y[i]:.{dec}f}\t{b - a}\t{nmol[i]}" + (f"\t{toks}" if toks else "")
                     + "\n")
    kept = m[order]
    meta = {"n_modalities": 1, "coord_dim": 2, "random_key": 0, "icol_x": 1, "icol_y": 2,
            "hex_size": pitch / math.sqrt(3), "hex_grid_dist": pitch, "offset_data": 3,
            "header_info": ["random_key", "x", "y"], "seed": int(seed), "n_units": int(len(order)),
            "n_features": int(F), "dictionary": {f: i for i, f in enumerate(features)},
            "written_by": "cartoagent.hexgrid"}
    with open(meta_path(path), "w") as fh:
        json.dump(meta, fh, indent=4)
        fh.write("\n")
    with open(features_path(path), "w") as fh:
        fh.write("#feature\ttotal_count\tn_units_present\tn_units_count_gt1\tn_units_count_gt2\t"
                 "n_units_count_gt_mean\tidf\tinfo_weight\n")
        for name, total, present, gt1, gt2, gtm, idf, info in _feature_stats(kept, features):
            fh.write(f"{name}\t{total}\t{present}\t{gt1}\t{gt2}\t{gtm}\t{idf:.6f}\t{info:.6f}\n")
    return order


def read_hex_meta(hex_path):
    """The hex.json metadata of a hex file (path of the hex file or of the .json)."""
    p = Path(hex_path)
    p = p if p.suffix == ".json" else meta_path(p)
    try:
        meta = json.loads(p.read_text())
    except FileNotFoundError:
        raise HexgridError(f"{p}: no hex metadata (a fit prep directory has hex.json next to hex.txt)") from None
    if "offset_data" not in meta:
        raise HexgridError(f"{p}: offset_data missing: not punkst hex metadata")
    return meta


def read_features(path):
    """Feature names in hex-file index order: the first column of a feature.stats.tsv (the hex build's own sidecar,
    which lists every feature the hex rows index)."""
    with open(path) as fh:
        return [line.split("\t", 1)[0].rstrip("\n") for line in fh if not line.startswith("#") and line.strip()]


def feature_names(hex_path):
    """Feature names of a hex file in index order, from the hex.json dictionary (n_features long)."""
    meta = read_hex_meta(hex_path)
    names = [str(i) for i in range(int(meta.get("n_features", 0)))]
    for name, i in (meta.get("dictionary") or {}).items():
        if int(i) >= len(names):
            names += [str(j) for j in range(len(names), int(i) + 1)]
        names[int(i)] = name
    return names


def iter_hex(path):
    """Yield (key, x, y, nmol, tokens (n, 2) int64 [gene index, count]) per hex-file line (one modality, 2D)."""
    with open(path) as fh:
        for ln, line in enumerate(fh):
            p = line.rstrip("\n").split("\t", 5)
            if len(p) < 5:
                raise HexgridError(f"{path}:{ln + 1}: {len(p)} columns; a hex line has key, x, y, nfeat, nmol, tokens")
            tk = _tokens(p[5].replace("\t", " ") if len(p) > 5 else "")
            if len(tk) != int(p[3]) or int(tk[:, 1].sum()) != int(p[4]):
                raise HexgridError(f"{path}:{ln + 1}: nfeat / nmol do not match the gene tokens")
            yield p[0], float(p[1]), float(p[2]), int(p[4]), tk


class Hexes(NamedTuple):
    keys: list
    x: np.ndarray
    y: np.ndarray
    nmol: np.ndarray
    counts: object              # scipy.sparse CSR (N, F) int64
    features: list


def read_hex(path):
    """A whole hex file in memory: Hexes(keys, x, y, nmol, counts CSR (N, F), features) with F and the names from
    hex.json. For large files stream with iter_hex."""
    from scipy import sparse
    names = feature_names(path)
    F = len(names)
    keys, xs, ys, tot, indptr, idx, cnt = [], [], [], [], [0], [], []
    for k, hx, hy, nm, tk in iter_hex(path):
        if len(tk) and int(tk[:, 0].max()) >= F:
            raise HexgridError(f"{path}: gene index {int(tk[:, 0].max())} >= n_features {F} of hex.json")
        keys.append(k); xs.append(hx); ys.append(hy); tot.append(nm)
        idx.append(tk[:, 0]); cnt.append(tk[:, 1]); indptr.append(indptr[-1] + len(tk))
    ind = np.concatenate(idx) if idx else np.zeros(0, np.int64)
    dat = np.concatenate(cnt) if cnt else np.zeros(0, np.int64)
    m = sparse.csr_matrix((dat, ind, np.asarray(indptr, np.int64)), shape=(len(keys), F), dtype=np.int64)
    return Hexes(keys, np.asarray(xs), np.asarray(ys), np.asarray(tot, np.int64), m, names)


class Results(NamedTuple):
    keys: list
    xy: np.ndarray              # float64 (N, 2)
    theta: np.ndarray           # float32 (N, K)
    factors: np.ndarray         # int (K,): the factor ids of the header


def write_results(path, keys, x, y, theta, factors=None, decimals=4, prob_decimals=4,
                  header_info=("random_key", "x", "y")):
    """Write a punkst results.tsv: `#random_key x y <factor ids>`, one row per hexagon in the given order (use the order
    write_hex returned). factors: the K factor ids (default 0..K-1)."""
    theta = np.asarray(theta, np.float64)
    if theta.ndim != 2 or theta.shape[0] != len(keys) or len(x) != len(keys) or len(y) != len(keys):
        raise HexgridError(f"results: {len(keys)} keys, {len(x)} x, {len(y)} y, theta {theta.shape}")
    K = theta.shape[1]
    factors = list(range(K)) if factors is None else [int(f) for f in factors]
    if len(factors) != K:
        raise HexgridError(f"{len(factors)} factor ids for {K} theta columns")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as fh:
        fh.write("#" + "\t".join(list(header_info) + [str(f) for f in factors]) + "\n")
        for k, hx, hy, row in zip(keys, np.asarray(x, float), np.asarray(y, float), theta):
            fh.write(f"{k}\t{hx:.{decimals}f}\t{hy:.{decimals}f}\t" + "\t".join(f"{v:.{prob_decimals}f}" for v in row)
                     + "\n")
    return path


def read_results(path, log=None):
    """Results(keys, xy float64 (N, 2), theta float32 (N, K), factors int (K,)) from a prep's results.tsv; two streaming
    passes into preallocated arrays (a list-of-lists parse of 0.5 M x 192 strings needs > 4 GB)."""
    with open(path) as fh:
        hdr = fh.readline().rstrip("\n").split("\t"); K = len(hdr) - 3
        topics = hdr[3:]
        if K < 1 or not all(t.strip().lstrip("-").isdigit() for t in topics):
            raise HexgridError(f"{path}: factor columns are not factor ids: {hdr[:6]}")
        N = sum(1 for _ in fh)
    keys = []; xy = np.empty((N, 2)); P = np.empty((N, K), np.float32)
    with open(path) as fh:
        fh.readline()
        for i, line in enumerate(fh):
            p = line.rstrip("\n").split("\t")
            if len(p) < 3 + K:
                raise HexgridError(f"{path}:{i + 2}: {len(p)} columns, header has {3 + K}")
            keys.append(p[0]); xy[i, 0] = float(p[1]); xy[i, 1] = float(p[2])
            P[i] = np.array(p[3:3 + K], dtype=np.float32)
            if log and i % 100000 == 0:
                log(f"  read {i} rows")
    return Results(keys, xy, P, np.array([int(t) for t in topics]))


def write_model(path, genes, beta, factors=None, digits=6):
    """Write a punkst model.tsv: `Feature <factor ids>`, one row per gene of the (G, K) pseudo-count matrix beta."""
    B = np.asarray(beta, np.float64)
    if B.ndim != 2 or B.shape[0] != len(genes):
        raise HexgridError(f"model: {len(genes)} genes, beta {B.shape}")
    factors = list(range(B.shape[1])) if factors is None else [int(f) for f in factors]
    if len(factors) != B.shape[1]:
        raise HexgridError(f"{len(factors)} factor ids for {B.shape[1]} beta columns")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as fh:
        fh.write("Feature\t" + "\t".join(str(f) for f in factors) + "\n")
        for g, row in zip(genes, B):
            fh.write(f"{g}\t" + "\t".join(f"{v:.{digits}g}" for v in row) + "\n")
    return path


def read_model(path, k=None):
    """(genes, beta float64 (G, K)) from a model.tsv with header `Feature 0 1 ...`. The factor columns are the
    integer-named ones; when k is given and that count differs from k, columns 1..k are taken in order."""
    import csv
    with open(path) as fh:
        rd = csv.reader(fh, delimiter="\t"); h = next(rd)
        cols = [i for i, c in enumerate(h) if i > 0 and c.strip().lstrip("-").isdigit()]
        if k is not None and len(cols) != k:
            cols = list(range(1, 1 + k))
        if not cols:
            raise HexgridError(f"{path}: no factor columns in the header {h[:6]}")
        genes, rows = [], []
        for r in rd:
            if not r:
                continue
            genes.append(r[0]); rows.append([float(r[i]) for i in cols])
    return genes, np.array(rows, dtype=np.float64).reshape(len(genes), len(cols))


# ======================================================================== 4. points to hexagon centres

def assign_to_centres(mx, my, cx, cy, pitch):
    """Index of the nearest hexagon centre (cx, cy) of every point (mx, my) within pitch / sqrt(3), the hexagon's
    circumradius (a point on a vertex counts); -1 when no centre is that close. A point inside a hexagon is nearer its
    own centre than any other, so on a full lattice this is the hexagon holding the point; on an edge the tie goes to
    either neighbour."""
    from scipy.spatial import cKDTree
    pitch = _check_pitch(pitch)
    cxy = np.column_stack([np.asarray(cx, np.float64), np.asarray(cy, np.float64)])
    mxy = np.column_stack([np.asarray(mx, np.float64), np.asarray(my, np.float64)])
    out = np.full(len(mxy), -1, np.int64)
    if not len(cxy) or not len(mxy):
        return out
    bound = pitch / math.sqrt(3) * (1 + 1e-9)
    dd, ii = cKDTree(cxy).query(mxy, distance_upper_bound=bound)
    ok = np.isfinite(dd) & (dd <= bound)
    out[ok] = ii[ok]
    return out
