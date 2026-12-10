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
   the frame of an ROI. This code is kept in cartoagent-lite (`cartoagent_lite.hex_outline`); the names here call it.

2. Pitch and joins (`sample_pitch`, `join_tol`, `coord_decimals`, `co_ordered`, `to_master` / `on_master`,
   `kit_key_join`, `kdtree_join`). Tolerances and decimals scale with the pitch: join_tol(pitch) = min(0.01, pitch / 1000)
   and coord_decimals(pitch) keep the values used on lattices of 10 or more coordinate units and shrink below that (an
   18 um pitch stored in metres is 1.8e-5, where a fixed 0.01 matches dozens of rows). Every join refuses an ambiguous
   match instead of taking the first candidate, and `kdtree_join` lets each hexagon be claimed by one row at most.
   This code is kept in cartoagent-lite (`cartoagent_lite.punkst_io`); the names here call it.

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
import functools
import json
import math
import os
from pathlib import Path
from typing import NamedTuple

import numpy as np

from . import lite as _lite
from .errors import UserFixableError


class HexgridError(UserFixableError, ValueError):
    """A lattice, join or prep-file problem the user can fix (exit 4)."""


# ======================================================================== 1. outlines on a hexagon lattice

# The outline code is cartoagent-lite's (cartoagent_lite.hex_outline, docs/adr/0022-cartoagent-lite-is-the-base.md);
# each name below calls it and turns lite's ValueError into HexgridError with the same sentence.
_ho = _lite.load("hex_outline", needs=("lattice", "outline", "simplify", "layer_outlines", "inside"))


def _hexgrid_errors(fn):
    """fn with lite's ValueError turned into HexgridError (same sentence)."""
    @functools.wraps(fn)
    def call(*a, **k):
        try:
            return fn(*a, **k)
        except HexgridError:
            raise
        except ValueError as e:
            raise HexgridError(str(e)) from None
    call.__module__ = __name__
    return call


lattice = _hexgrid_errors(_ho.lattice)                # centres -> integer (column, row) and the origin (x0, y0)
inside = _hexgrid_errors(_ho.inside)                  # even-odd point-in-polygon over closed rings
outline = _hexgrid_errors(_ho.outline)                # lattice cells of one region -> [outer, hole, ...] polygons
simplify = _hexgrid_errors(_ho.simplify)              # Douglas-Peucker on one closed ring
layer_outlines = _hexgrid_errors(_ho.layer_outlines)  # one GeoJSON MultiPolygon Feature per label


# ======================================================================== 2. pitch, tolerances and joins

# The pitch rules and the joins are cartoagent-lite's (cartoagent_lite.punkst_io); lite's ValueError becomes
# HexgridError with the same sentence.
_pio = _lite.load("punkst_io", needs=("JOIN_TOL", "_check_pitch", "_tokens", "join_tol", "coord_decimals",
                                      "sample_pitch", "co_ordered", "to_master", "on_master", "kit_key_join",
                                      "kdtree_join"))

JOIN_TOL = _pio.JOIN_TOL                              # coordinate units: the joins used on lattices of 12-36 units
_check_pitch = _hexgrid_errors(_pio._check_pitch)     # a finite pitch > 0, else HexgridError
_tokens = _pio._tokens                                # 'g c\tg c ...' -> (n, 2) int64 [gene index, count]
join_tol = _hexgrid_errors(_pio.join_tol)             # min(JOIN_TOL, pitch / 1000)
coord_decimals = _hexgrid_errors(_pio.coord_decimals)  # decimals a coordinate writer keeps at this pitch
sample_pitch = _hexgrid_errors(_pio.sample_pitch)     # median nearest-neighbour distance of the rows
to_master = _hexgrid_errors(_pio.to_master)           # order-preserving subsequence walk onto master rows
on_master = _hexgrid_errors(_pio.on_master)           # scatter values onto the master rows
kit_key_join = _hexgrid_errors(_pio.kit_key_join)     # label per point on rounded (x, y) keys
kdtree_join = _hexgrid_errors(_pio.kdtree_join)       # nearest row within tol, each row claimed once


@functools.wraps(_pio.co_ordered)
def co_ordered(hex_path, results_path, max_rows=0, tol=JOIN_TOL):
    try:
        yield from _pio.co_ordered(hex_path, results_path, max_rows=max_rows, tol=tol)
    except HexgridError:
        raise
    except ValueError as e:
        raise HexgridError(str(e)) from None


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
