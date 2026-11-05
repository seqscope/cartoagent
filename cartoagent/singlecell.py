"""Segmented cells (or square pseudo-cells) as single-cell data: 10x MEX I/O, the cells table, the per-cell
accumulator that `cartoagent sc mex` streams Catalog molecules into, and the sample groups of cell-level DE.

Layout written by `cartoagent sc mex` (one folder per Sample):
  <dir>/<sample>/barcodes.tsv.gz features.tsv.gz matrix.mtx.gz   10x MEX, genes x cells, integer counts
  <dir>/<sample>/cells.tsv.gz         barcode x y label label_name n_counts n_genes   (label NA = no label)
  <dir>/<sample>/cell_factors.tsv.gz  barcode <layer>_<K> .. <layer>_missing   (with -l: molecule counts per
                                      top factor K1 of each layer; missing = molecules without a label)
  <dir>/<sample>/summary.tsv label_counts.tsv sc_mex.provenance.json

The provenance `params` say how the matrix was made (mode, export zoom, subsampled, for_per_cell_de);
`mex_meta()` reads them and `require_full_resolution()` refuses a matrix built from subsampled tiles.

The statistics run on these matrices (lognorm, Wilcoxon, Seurat fold change, gene eligibility) live in
cartoagent.stats, the one place cartoagent implements tests (docs/adr/0002).
"""

import gzip
import json
import logging
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import sparse

from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

MEX_FILES = ("barcodes.tsv.gz", "features.tsv.gz", "matrix.mtx.gz")
CELLS_FILE = "cells.tsv.gz"
CELL_FACTORS_FILE = "cell_factors.tsv.gz"
PROVENANCE = "sc_mex.provenance.json"
CELLS_COLUMNS = ["barcode", "x", "y", "label", "label_name", "n_counts", "n_genes"]


# ---------------------------------------------------------------- MEX I/O

def mex_complete(d):
    """True when <d> holds the three MEX files and cells.tsv.gz."""
    d = Path(d)
    return all((d / f).exists() for f in MEX_FILES + (CELLS_FILE,))


def _open(p):
    p = str(p)
    return gzip.open(p, "rt") if p.endswith(".gz") else open(p)


def read_mtx(path):
    """MatrixMarket coordinate file -> csr matrix (rows x cols as in the file; genes x cells for a MEX)."""
    skip = 0
    with _open(path) as fh:
        for line in fh:
            skip += 1
            if not line.startswith("%"):
                nr, nc, nnz = (int(x) for x in line.split()[:3])
                break
        else:
            raise UserFixableError(f"{path}: no MatrixMarket size line")
    if nnz == 0:
        return sparse.csr_matrix((nr, nc), dtype=np.float64)
    t = pd.read_csv(path, sep=r"\s+", header=None, skiprows=skip, names=["i", "j", "v"],
                    dtype={"i": np.int64, "j": np.int64, "v": np.float64}, engine="c")
    if len(t) != nnz:
        raise UserFixableError(f"{path}: header says {nnz} entries, read {len(t)}")
    return sparse.csr_matrix((t["v"].to_numpy(), (t["i"].to_numpy() - 1, t["j"].to_numpy() - 1)), shape=(nr, nc))


def read_mex(d):
    """<d>/{barcodes,features,matrix} -> (X csr cells x genes, barcodes list, genes list)."""
    d = Path(d)
    for f in MEX_FILES:
        if not (d / f).exists():
            raise UserFixableError(f"MEX file {d / f} not found (run `cartoagent sc mex`)")
    bc = pd.read_csv(d / "barcodes.tsv.gz", sep="\t", header=None, dtype=str)[0].tolist()
    ft = pd.read_csv(d / "features.tsv.gz", sep="\t", header=None, dtype=str)
    genes = ft[1 if ft.shape[1] > 1 else 0].tolist()
    m = read_mtx(d / "matrix.mtx.gz")
    if m.shape != (len(genes), len(bc)):
        raise UserFixableError(f"{d}: matrix {m.shape} does not match {len(genes)} features x {len(bc)} barcodes")
    return m.T.tocsr(), bc, genes


def write_mtx(path, genes_x_cells):
    """Write a genes x cells sparse matrix as gzipped MatrixMarket with integer values (entries in column-major
    order, i.e. cell by cell, as 10x writes them)."""
    m = sparse.csc_matrix(genes_x_cells)
    m.sum_duplicates()
    m.eliminate_zeros()
    m = m.tocoo()
    order = np.lexsort((m.row, m.col))
    with gzip.open(path, "wt") as fh:
        fh.write("%%MatrixMarket matrix coordinate integer general\n%\n")
        fh.write(f"{m.shape[0]} {m.shape[1]} {m.nnz}\n")
        if m.nnz:
            pd.DataFrame({"i": m.row[order] + 1, "j": m.col[order] + 1,
                          "v": np.rint(m.data[order]).astype(np.int64)}).to_csv(
                fh, sep=" ", header=False, index=False)
    return path


def write_mex(d, X_cells_x_genes, barcodes, genes):
    """Write a 10x MEX folder: barcodes, features (id, name, 'Gene Expression') and the genes x cells matrix."""
    d = Path(d)
    d.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({0: list(barcodes)}).to_csv(d / "barcodes.tsv.gz", sep="\t", header=False, index=False)
    pd.DataFrame({0: list(genes), 1: list(genes), 2: "Gene Expression"}).to_csv(
        d / "features.tsv.gz", sep="\t", header=False, index=False)
    write_mtx(d / "matrix.mtx.gz", sparse.csr_matrix(X_cells_x_genes).T)
    return [d / f for f in MEX_FILES]


def read_cells(d):
    """cells.tsv.gz of a MEX folder; `label` as nullable Int64 (NA = no label)."""
    t = pd.read_csv(Path(d) / CELLS_FILE, sep="\t", dtype={"barcode": str})
    t["label"] = pd.to_numeric(t["label"], errors="coerce").astype("Int64")
    return t


def mex_meta(d):
    """How `sc mex` made the matrix in <d> (its provenance params: mode, export_zoom, max_zoom, subsampled,
    for_per_cell_de, ...), or {} for a MEX folder made elsewhere."""
    p = Path(d) / PROVENANCE
    if not p.exists():
        return {}
    return json.loads(p.read_text()).get("params") or {}


def require_full_resolution(d):
    """UserFixableError when the MEX in <d> was built from subsampled tiles (below the archive's max zoom):
    its per-cell counts are a sample of the molecules, not for per-cell DE."""
    meta = mex_meta(d)
    if meta.get("subsampled"):
        raise UserFixableError(f"{d}: the matrix was built from zoom-{meta.get('export_zoom')} tiles below the max "
                               f"zoom {meta.get('max_zoom')} (subsampled molecules); it is not for per-cell DE. "
                               "Rebuild it with `cartoagent sc mex` without --zoom")
    return meta


class Sample:
    """One Sample of a MEX folder: X (cells x genes, aligned to `genes`) and its cells table."""

    def __init__(self, d, name=None):
        self.dir = Path(d)
        self.name = name or self.dir.name
        X, bc, genes = read_mex(self.dir)
        cells = read_cells(self.dir)
        if len(cells) != len(bc) or (cells["barcode"].astype(str).to_numpy() != np.asarray(bc, dtype=str)).any():
            cells = cells.set_index("barcode").reindex(bc).reset_index()
        self.X, self.genes, self.cells = X, list(genes), cells
        self.labels = cells["label"].to_numpy(dtype="float64", na_value=np.nan)
        self.n_counts = np.asarray(X.sum(axis=1)).ravel()

    def align(self, genes):
        """Reorder / pad columns to `genes` (genes missing in this Sample are all-zero)."""
        if self.genes == list(genes):
            return self.X
        pos = {g: i for i, g in enumerate(self.genes)}
        src = np.array([pos.get(g, -1) for g in genes])
        keep = src >= 0
        P = sparse.csr_matrix((np.ones(keep.sum()), (src[keep], np.flatnonzero(keep))),
                              shape=(len(self.genes), len(genes)))
        return (self.X @ P).tocsr()


# ---------------------------------------------------------------- per-cell accumulation

class _Vocab:
    """Stable integer ids for keys seen chunk by chunk (first sight order)."""

    def __init__(self):
        self.idx = {}
        self.keys = []

    def ids(self, values):
        """Integer id of every value (an array or Series), extending the vocabulary."""
        if isinstance(getattr(values, "dtype", None), pd.CategoricalDtype):   # codes of the categories as they are
            cat = pd.Categorical(values).remove_unused_categories()   # unused ones must not become cells
            codes, uniq = cat.codes.astype(np.int64), cat.categories
            if (codes < 0).any():
                raise ValueError("missing keys: filter molecules without a cell first")
        else:
            codes, uniq = pd.factorize(np.asarray(values), sort=False)
        m = np.empty(len(uniq), dtype=np.int64)
        for i, u in enumerate(uniq):
            j = self.idx.get(u)
            if j is None:
                j = self.idx[u] = len(self.keys)
                self.keys.append(u)
            m[i] = j
        return m[codes]

    def __len__(self):
        return len(self.keys)


class _Triplets:
    """Sparse (row, col, value) sums, compacted once they exceed `limit` entries so memory follows the matrix."""

    def __init__(self, limit=20_000_000):
        self.rows, self.cols, self.vals = [], [], []
        self.n = 0
        self.limit = limit

    def add(self, r, c, v):
        if len(r):   # summed within the chunk first: one entry per (row, col) instead of one per molecule
            r, c = np.asarray(r, dtype=np.int64), np.asarray(c, dtype=np.int64)
            m = sparse.coo_matrix((np.asarray(v, dtype=np.int64), (r, c)), shape=(int(r.max()) + 1, int(c.max()) + 1))
            m.sum_duplicates()
            self.rows.append(m.row.astype(np.int64))
            self.cols.append(m.col.astype(np.int64))
            self.vals.append(m.data.astype(np.int64))
            self.n += m.nnz
        if self.n > self.limit and len(self.rows) > 1:
            self._compact()

    def _compact(self):
        if not self.rows:
            return
        r, c, v = (np.concatenate(a) for a in (self.rows, self.cols, self.vals))
        m = sparse.coo_matrix((v, (r, c)), shape=(int(r.max()) + 1, int(c.max()) + 1)).tocsr()
        m.sum_duplicates()
        m = m.tocoo()
        self.rows, self.cols, self.vals = [m.row.astype(np.int64)], [m.col.astype(np.int64)], [m.data.astype(np.int64)]
        self.n = m.nnz

    def matrix(self, shape):
        if not self.rows:
            return sparse.csr_matrix(shape, dtype=np.int64)
        r, c, v = (np.concatenate(a) for a in (self.rows, self.cols, self.vals))
        m = sparse.coo_matrix((v, (r, c)), shape=shape).tocsr()
        m.sum_duplicates()
        return m


def _grow(a, n):
    return a if len(a) >= n else np.concatenate([a, np.zeros(n - len(a), dtype=a.dtype)])


class CellAccumulator:
    """Per-cell sums over molecule chunks (strips of a whole Sample, or ROIs), so a cell cut by a chunk edge is
    summed back: gene counts (sparse), count-weighted x and y sums, molecule rows, and for each label layer the
    count per top factor K (K < 0 = no label). Barcodes and genes come out sorted, so the result does not depend
    on how the molecules were chunked."""

    def __init__(self, layers=()):
        self.cells, self.genes = _Vocab(), _Vocab()
        self.X = _Triplets()
        self.layers = list(layers)
        self.L = {lid: _Triplets() for lid in self.layers}
        self.missing = {lid: np.zeros(0, dtype=np.int64) for lid in self.layers}
        self.sx = np.zeros(0)
        self.sy = np.zeros(0)
        self.n = np.zeros(0, dtype=np.int64)
        self.rows = np.zeros(0, dtype=np.int64)
        self.total = 0

    def add(self, keys, genes, count, x, y, labels=None):
        """keys: barcode of each molecule (str or int); count: integer counts; labels: {layer: K1 array}."""
        count = np.asarray(count, dtype=np.int64)
        if not len(count):
            return
        cell = self.cells.ids(keys)
        gene = self.genes.ids(genes)
        nc = len(self.cells)
        self.X.add(cell, gene, count)
        w = count.astype(float)
        self.sx = _grow(self.sx, nc) + np.bincount(cell, weights=np.asarray(x, dtype=float) * w, minlength=nc)
        self.sy = _grow(self.sy, nc) + np.bincount(cell, weights=np.asarray(y, dtype=float) * w, minlength=nc)
        self.n = _grow(self.n, nc) + np.bincount(cell, weights=count, minlength=nc).astype(np.int64)
        self.rows = _grow(self.rows, nc) + np.bincount(cell, minlength=nc).astype(np.int64)
        self.total += int(count.sum())
        for lid in self.layers:
            k = np.asarray((labels or {})[lid], dtype=np.int64)
            ok = k >= 0
            self.L[lid].add(cell[ok], k[ok], count[ok])
            self.missing[lid] = _grow(self.missing[lid], nc) + np.bincount(
                cell[~ok], weights=count[~ok], minlength=nc).astype(np.int64)

    def result(self, n_labels=None):
        """dict: barcodes (sorted), genes (sorted), X (csr cells x genes, int64), x, y (count-weighted means),
        n_counts, n_genes, n_rows, layers {lid: (csr cells x K, missing counts)}."""
        nc, ng = len(self.cells), len(self.genes)
        bc = [str(k) for k in self.cells.keys]
        gn = [str(g) for g in self.genes.keys]
        co = np.array(sorted(range(nc), key=lambda i: bc[i]), dtype=np.int64)
        go = np.array(sorted(range(ng), key=lambda i: gn[i]), dtype=np.int64)
        X = self.X.matrix((nc, ng))[co][:, go].tocsr() if nc else sparse.csr_matrix((0, ng), dtype=np.int64)
        n = _grow(self.n, nc)[co]
        with np.errstate(invalid="ignore", divide="ignore"):
            x = np.where(n > 0, _grow(self.sx, nc)[co] / np.maximum(n, 1), np.nan)
            y = np.where(n > 0, _grow(self.sy, nc)[co] / np.maximum(n, 1), np.nan)
        out = {"barcodes": [bc[i] for i in co], "genes": [gn[i] for i in go], "X": X, "x": x, "y": y,
               "n_counts": n, "n_genes": np.diff(X.indptr).astype(np.int64), "n_rows": _grow(self.rows, nc)[co],
               "total": self.total, "layers": {}}
        for lid in self.layers:
            tri = self.L[lid]
            kmax = max([int(np.max(c)) + 1 for c in tri.cols if len(c)] + [int((n_labels or {}).get(lid) or 0)])
            out["layers"][lid] = (tri.matrix((nc, kmax))[co].tocsr(), _grow(self.missing[lid], nc)[co])
        return out


def majority_label(M):
    """Top label per row of a cells x K count matrix (ties: the smaller K) and its share of the labelled counts;
    -1 and NaN for rows without any labelled count."""
    M = sparse.csr_matrix(M)
    lab = np.full(M.shape[0], -1, dtype=np.int64)
    frac = np.full(M.shape[0], np.nan)
    if M.shape[1] == 0 or M.nnz == 0:
        return lab, frac
    tot = np.asarray(M.sum(axis=1)).ravel()
    has = tot > 0
    arg = np.asarray(M.argmax(axis=1)).ravel()
    top = np.asarray(M.max(axis=1).toarray()).ravel()
    lab[has] = arg[has]
    frac[has] = top[has] / tot[has]
    return lab, frac


def square_keys(x, y, bin_um):
    """Barcode of the bin_um x bin_um square holding each point, on a grid anchored at x = y = 0: '<ix>_<iy>'."""
    ix = np.floor(np.asarray(x, dtype=float) / bin_um).astype(np.int64)
    iy = np.floor(np.asarray(y, dtype=float) / bin_um).astype(np.int64)
    key = pd.Series(ix).astype(str) + "_" + pd.Series(iy).astype(str)
    return key.to_numpy(dtype=object)


# ---------------------------------------------------------------- groups

def parse_groups(spec=None, tsv=None, compare=None):
    """--groups 'A:s1,s2;B:s3' or --groups-tsv (sample<TAB>group[, header]) -> ([A, B], {sample: group}).
    The group ORDER defines the contrast A_vs_B (log2fc > 0 = higher in B). With a TSV of more than two
    groups, --compare A,B picks two (in that order)."""
    groups = {}
    order = []
    if spec:
        for part in spec.split(";"):
            part = part.strip()
            if not part:
                continue
            g, sep, ss = part.partition(":")
            if not sep or not ss.strip():
                raise UserFixableError(f"--groups: '{part}' is not GROUP:s1,s2,...")
            g = g.strip()
            if g in order:
                raise UserFixableError(f"--groups: group '{g}' given twice")
            order.append(g)
            for s in ss.split(","):
                if s.strip():
                    groups[s.strip()] = g
    elif tsv:
        t = pd.read_csv(tsv, sep="\t", header=None, dtype=str, comment="#")
        if t.shape[1] < 2:
            raise UserFixableError(f"--groups-tsv {tsv}: need sample<TAB>group columns")
        hdr = [str(x).lower() for x in t.iloc[0]]
        if "group" in hdr:
            cols = list(t.iloc[0])
            t = t.iloc[1:]
            t.columns = cols
            scol = next((c for c in cols if str(c).lower() in ("sample", "id", "sample_id")), cols[0])
            t = t[[scol, cols[hdr.index("group")]]]
        t = t.iloc[:, :2]
        for s, g in zip(t.iloc[:, 0], t.iloc[:, 1]):
            if pd.isna(s) or pd.isna(g):
                continue
            groups[str(s).strip()] = str(g).strip()
            if str(g).strip() not in order:
                order.append(str(g).strip())
    else:
        raise UserFixableError("give --groups 'A:s1,s2;B:s3,s4' or --groups-tsv FILE")
    if compare:
        want = [x.strip() for x in compare.split(",") if x.strip()]
        if len(want) != 2 or any(w not in order for w in want):
            raise UserFixableError(f"--compare {compare}: need two of the groups {', '.join(order)}")
        order = want
        groups = {s: g for s, g in groups.items() if g in want}
    if len(order) != 2:
        raise UserFixableError(f"need exactly two groups, got {order or 'none'} (use --compare A,B with a TSV)")
    for g in order:
        if not any(v == g for v in groups.values()):
            raise UserFixableError(f"group '{g}' has no samples")
    return order, groups
