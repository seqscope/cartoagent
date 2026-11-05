"""Punkst-format fit inputs from Catalog data: `fit prep` directories, hexagon units, and the punkst fit commands.

Library behind `cartoagent fit` (cartoagent/commands/fit.py). Every input comes from a Catalog (docs/adr/0001): the
Sample's genes_all.pmtiles (molecules.export_genes_all, cached) and a model's hexagon PMTiles and model matrix. Raw
FICTURE2 / punkst outputs of the `fic` route are never read.

1. `write_prep(ds, model, out_dir, rois=None)`: a prep directory in punkst format (names: hexgrid.prep_paths)
     hex.txt, hex.json, hex.feature.stats.tsv   per-hexagon gene counts: the Catalog's molecules assigned to the
                                                centres of the model's hexagon PMTiles (molecules.load_hexes;
                                                fragments merged, centres deduplicated) by
                                                hexgrid.assign_to_centres
     <model>.results.tsv                        the hexagon PMTiles' theta, one row per hex.txt row, same order.
                                                The PMTiles store theta rounded and sparse (factors below the
                                                export precision are absent and read as 0), so rows need not sum
                                                to exactly 1; `theta_row_sum` reports how far they are
     <model>.model.tsv                          the Catalog's model matrix, header `Feature 0 .. K-1`
   The hexagon lattice must match the model's t<w> pitch (measured median centre spacing within LATTICE_TOL).
   Without hexagon PMTiles: punkst pts2tiles + tiles2hex on the genes_all export at the model's pitch, then punkst
   lda-transform with the Catalog model. A whole-Sample export of a remote Catalog streams the full archive and needs
   allow_remote_whole=True (`--allow-remote-whole`).

   With ROIs, the hexagons kept are those whose centre lies in an ROI; molecules and hexagons are read over each
   ROI's bounding box grown by one pitch, so a hexagon cut by the ROI edge still gets all its molecules. A hexagon in
   two ROIs is written once.

2. `hex_units(ds, sample, hex_size)`: punkst hexagon units `<s>.hex_<N>.txt` / `.json` (+ `.feature.stats.tsv`) of a
   whole Sample, the input of punkst multi-conditional-de-pois. It reuses (1) when an LDA model of the Sample has
   hexagon PMTiles at that pitch, else runs pts2tiles + tiles2hex. Results are cached under the extract cache
   (<cache>/extracts/<dataset key>/<sample>/hexunits_<N>/).

3. `topic_model(...)`, `lda_transform(...)`: the punkst calls of `fit lda` and `fit transform`; `epochs(...)` is the
   epochs rule of carto-ops peel.punkst_fit (max(min_epochs, round(unit_epochs / n_units))).

Errors are user-fixable (exit 4); punkst failures are ToolFailure (exit 5) from tools.run.
"""

import glob
import logging
import math
import os
import re
import shutil
from pathlib import Path

import numpy as np

from cartoagent import hexgrid, molecules as M, tools
from cartoagent.dataset import canonical_model_id, is_remote, open_dataset
from cartoagent.errors import UserFixableError
from cartoagent.tsv import read_header, read_tsv

log = logging.getLogger("cartoagent")

#: Measured median centre spacing of the hexagon PMTiles vs the model's t<w> pitch. PHYSICAL: the nearest-neighbour
#: distance of a hexagon lattice is its pitch; 5 % covers PMTiles coordinate quantization (0.04 um at zoom 18) and
#: the centroid error of hexagons merged from tile-clipped fragments, and still tells t10 from t12 (17 % apart).
LATTICE_TOL = 0.05
#: Molecules read per chunk of a genes_all export (memory, not a result).
CHUNK = 5_000_000
#: punkst pts2tiles --tile-size in coordinate units (CONVENTION: the tile size cartoagent's exports use; an I/O
#: partitioning knob, not a modelling one).
TILE_SIZE = M.TILE_SIZE
#: tiles2hex --seed: where the hexagon grid's random keys fall (CONVENTION: punkst's recipe uses 1).
HEX_SEED = 1


class FitPrepError(UserFixableError, ValueError):
    """A prep input the user can fix (exit 4)."""


# ---------------------------------------------------------------- model pitch and lattice

def model_pitch(model):
    """The hexagon pitch (centre-to-centre distance, Catalog coordinate units) of an LDA model id t<w>-f<K>[-..]:
    w, the punkst tiles2hex --hex-grid-dist cartloader trained it at. FitPrepError for an id without t<w>."""
    mid = canonical_model_id(model) or ""
    m = re.fullmatch(r"t(\d+(?:\.\d+)?)-f\d+(?:-.*)?", mid)
    if not m:
        raise FitPrepError(f"model '{model}': its id has no t<w> hexagon size (t12-f48 style), so the hexagon pitch "
                           "is unknown; fit prep needs an LDA model trained on hexagons")
    return float(m.group(1))


def size_tag(size):
    """'12' for 12.0, '7.5' for 7.5: the <N> of hex_<N> file names."""
    size = float(size)
    return str(int(size)) if size.is_integer() else f"{size:g}"


def check_lattice(x, y, pitch, tol=LATTICE_TOL):
    """Measured median centre spacing (hexgrid.sample_pitch) of hexagon centres; FitPrepError when it is off `pitch`
    by more than tol (a model whose hexagon PMTiles are not at its t<w> pitch, or wrong coordinate units)."""
    if len(x) < 2:
        raise FitPrepError(f"{len(x)} hexagon centre(s): the lattice pitch cannot be measured")
    got = hexgrid.sample_pitch(np.column_stack([x, y]))
    if not abs(got / pitch - 1) <= tol:
        raise FitPrepError(f"hexagon PMTiles: measured centre spacing {got:.4g}, but the model's t<w> pitch is "
                           f"{pitch:g} (off by more than {tol:.0%}); these hexagons are not the model's lattice")
    return got


def dedupe_centres(x, y, pitch):
    """Mask of hexagon centres to keep: a centre within pitch / 4 of an earlier one is a second copy of the same
    hexagon (fragments the merge did not join) and is dropped. pitch / 4 is far below the lattice spacing, so two
    real hexagons are never merged."""
    from scipy.spatial import cKDTree
    xy = np.column_stack([np.asarray(x, float), np.asarray(y, float)])
    keep = np.ones(len(xy), bool)
    if len(xy) < 2:
        return keep
    for i, j in sorted(cKDTree(xy).query_pairs(pitch / 4.0)):
        if keep[i] and keep[j]:
            keep[j] = False
    return keep


# ---------------------------------------------------------------- molecules -> hexagon counts

def _export_columns(path):
    """Header positions of x, y, gene, count in a punkst export (count may be absent: one molecule per row)."""
    hdr = read_header(path)
    norm = [M.RENAME.get(c, c) for c in hdr]
    pos = {c: norm.index(c) for c in ("x", "y", "gene", "count") if c in norm}
    missing = [c for c in ("x", "y", "gene") if c not in pos]
    if missing:
        raise FitPrepError(f"{path}: no {', '.join(missing)} column in the header {hdr[:8]}")
    return hdr, pos


def iter_molecules(path, chunk=CHUNK):
    """Yield (x, y, gene names, count) arrays per chunk of a genes_all export TSV (read by header name)."""
    if not Path(path).exists() or Path(path).stat().st_size == 0:
        return
    hdr, pos = _export_columns(path)
    use = [hdr[pos[c]] for c in pos]
    dtype = {hdr[pos["x"]]: "float64", hdr[pos["y"]]: "float64", hdr[pos["gene"]]: str}
    if "count" in pos:
        dtype[hdr[pos["count"]]] = "int64"
    for df in read_tsv(path, usecols=use, dtype=dtype, chunksize=chunk, low_memory=True):
        cnt = df[hdr[pos["count"]]].to_numpy(np.int64) if "count" in pos else np.ones(len(df), np.int64)
        yield (df[hdr[pos["x"]]].to_numpy(np.float64), df[hdr[pos["y"]]].to_numpy(np.float64),
               df[hdr[pos["gene"]]].astype(str).to_numpy(), cnt)


class _Counter:
    """Running (hexagon x gene) count matrix over molecule chunks, genes indexed as first seen."""

    def __init__(self, n_hex):
        from scipy import sparse
        self.n_hex = int(n_hex)
        self.genes = {}
        self.m = sparse.csr_matrix((self.n_hex, 0), dtype=np.int64)
        self.molecules = 0
        self.assigned = 0

    def add(self, hidx, genes, counts):
        codes, uniq = _factorize(genes)
        gidx = np.array([self.genes.setdefault(g, len(self.genes)) for g in uniq], np.int64)[codes]
        self.molecules += int(counts.sum())
        ok = hidx >= 0
        self.assigned += int(counts[ok].sum())
        part = hexgrid.count_matrix(hidx, gidx, self.n_hex, len(self.genes), counts)
        self.m.resize((self.n_hex, len(self.genes)))
        self.m = self.m + part

    def result(self):
        """(counts CSR with genes in sorted name order, sorted names)."""
        names = sorted(self.genes)
        cols = np.array([self.genes[g] for g in names], np.int64)
        return (self.m[:, cols].tocsr() if len(cols) else self.m), names


def _factorize(values):
    import pandas as pd
    codes, uniq = pd.factorize(values)
    return codes, [str(u) for u in uniq]


def assign_counts(export_tsv, cx, cy, pitch, counter=None, chunk=CHUNK):
    """Add the molecules of a genes_all export to `counter` (a _Counter over the centres cx, cy), each to its
    nearest centre within the hexagon circumradius (hexgrid.assign_to_centres; farther molecules are unassigned)."""
    counter = counter or _Counter(len(cx))
    for x, y, g, c in iter_molecules(export_tsv, chunk):
        counter.add(hexgrid.assign_to_centres(x, y, cx, cy, pitch), g, c)
    return counter


# ---------------------------------------------------------------- the model matrix

def write_catalog_model(ds, mid, path, K):
    """The Catalog's model matrix of `mid` as a punkst model.tsv (`Feature 0 .. K-1`): copied byte for byte when its
    header already reads so, else rewritten from Dataset.model_matrix. Returns 'copied' or 'rewritten'."""
    src = ds.table_path(mid, "model")
    if src is None:
        raise FitPrepError(f"{ds.name}/{ds.sample}: the Catalog has no model matrix for {mid}")
    want = ["Feature"] + [str(k) for k in range(K)]
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if read_header(src) == want and not str(src).endswith(".gz"):
        shutil.copyfile(src, path)
        return "copied"
    mm = ds.model_matrix(mid)
    ks = [c for c in mm.columns if isinstance(c, int)]
    if sorted(ks) != list(range(K)):
        raise FitPrepError(f"{src}: factor columns {ks[:6]}.. are not 0..{K - 1}")
    hexgrid.write_model(path, list(map(str, mm.index)), mm[list(range(K))].to_numpy(float))
    return "rewritten"


# ---------------------------------------------------------------- units of a prep (whole Sample, or ROIs)

def _units(rois, pitch):
    """[(Region, padded bbox or None)]: the whole Sample, or one per ROI with its bounds grown by one pitch."""
    regs = M.regions(rois)
    if len(regs) == 1 and regs[0].roi is None:
        return [(regs[0], None)]
    return [(r, r.bounds(pad=pitch)) for r in regs]


def _check_remote_whole(ds, units, allow_remote_whole):
    ref = ds.genes_pmtiles()
    if ref is None:
        raise FitPrepError(f"{ds.name}/{ds.sample}: the Catalog references no genes_all.pmtiles")
    if units[0][1] is None and is_remote(str(ref)) and not allow_remote_whole:
        raise FitPrepError(f"{ds.name}/{ds.sample}: a whole-Sample prep exports every molecule of the remote "
                           f"{ref} (the full archive is streamed; it can take hours and tens of GB). Pass "
                           "--allow-remote-whole to do it, or give ROIs (-r)")
    return ref


# ---------------------------------------------------------------- 1. write_prep

def write_prep(ds, model, out_dir, rois=None, allow_remote_whole=False, refresh=False, seed=HEX_SEED,
               units_only=False, chunk=CHUNK):
    """Write a punkst-format prep directory from Catalog data (see the module docstring). Returns a summary dict
    (route, files, counts, theta row sums); {'dry_run': True, ...} under --dry-run."""
    e = ds.entry(model)
    mid = e["id"]
    if e["kind"] != "lda":
        raise FitPrepError(f"model {mid} is a {e['kind']} model; fit prep needs an LDA model (t<w>-f<K>)")
    pitch = model_pitch(mid)
    K = ds.n_factors(mid)
    out_dir = Path(out_dir)
    paths = hexgrid.prep_paths(out_dir, mid)
    units = _units(rois, pitch)
    _check_remote_whole(ds, units, allow_remote_whole)
    if ds.hex_pmtiles(mid) is None:
        return _prep_by_punkst(ds, mid, K, pitch, out_dir, paths, units, refresh, units_only)
    return _prep_from_pmtiles(ds, mid, K, pitch, out_dir, paths, units, refresh, seed, units_only, chunk)


def _prep_from_pmtiles(ds, mid, K, pitch, out_dir, paths, units, refresh, seed, units_only, chunk):
    hex_frames, exports = [], []
    for reg, box in units:
        hx = M.load_hexes(ds, model=mid, bbox=box, refresh=refresh)
        pre = M.export_genes_all(ds, bbox=box, refresh=refresh)
        hex_frames.append((reg, hx))
        exports.append(pre)
    if tools.is_dry_run():
        return {"dry_run": True, "route": "hexagon-pmtiles", "commands": tools.commands_run()}
    # one lattice check over every centre read
    allx = np.concatenate([h["x"].to_numpy(float) for _, h in hex_frames])
    ally = np.concatenate([h["y"].to_numpy(float) for _, h in hex_frames])
    measured = check_lattice(allx, ally, pitch)

    xs, ys, thetas, mats, gene_lists = [], [], [], [], []
    taken = set()
    dec = hexgrid.coord_decimals(pitch, 2)
    stats = {"hexagons_read": 0, "duplicates_dropped": 0, "outside_roi": 0, "molecules": 0,
             "molecules_assigned": 0, "molecules_unassigned": 0, "molecules_in_dropped_hexagons": 0}
    for (reg, hx), pre in zip(hex_frames, exports):
        x = hx["x"].to_numpy(float); y = hx["y"].to_numpy(float)
        theta = hx[list(range(K))].to_numpy(float) if K else np.zeros((len(hx), 0))
        stats["hexagons_read"] += len(hx)
        keep = dedupe_centres(x, y, pitch)
        stats["duplicates_dropped"] += int((~keep).sum())
        x, y, theta = x[keep], y[keep], theta[keep]
        cnt = assign_counts(f"{pre}.tsv", x, y, pitch, chunk=chunk)
        m, genes = cnt.result()
        stats["molecules"] += cnt.molecules
        stats["molecules_unassigned"] += cnt.molecules - cnt.assigned
        inside = reg.contains(x, y)
        own = np.array([(round(a, dec), round(b, dec)) not in taken for a, b in zip(x, y)], bool)
        sel = inside & own
        stats["outside_roi"] += int((~inside).sum())
        mol_out = int(np.asarray(m[~sel].sum())) if (~sel).any() else 0
        stats["molecules_in_dropped_hexagons"] += mol_out
        stats["molecules_assigned"] += cnt.assigned - mol_out
        taken.update((round(a, dec), round(b, dec)) for a, b in zip(x[sel], y[sel]))
        xs.append(x[sel]); ys.append(y[sel]); thetas.append(theta[sel]); mats.append(m[sel]); gene_lists.append(genes)

    counts, genes = _stack(mats, gene_lists)
    used = np.flatnonzero(np.asarray(counts.sum(0)).ravel() > 0)   # genes only in dropped hexagons: no column
    counts, genes = counts[:, used].tocsr(), [genes[i] for i in used]
    x = np.concatenate(xs); y = np.concatenate(ys); theta = np.vstack(thetas) if thetas else np.zeros((0, K))
    keys = hexgrid.random_keys(len(x), seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    order = hexgrid.write_hex(paths["hex"], x, y, counts, genes, pitch, keys=keys, seed=seed)
    nmol = np.asarray(counts.sum(1)).ravel()
    res = {"route": "hexagon-pmtiles", "model": mid, "K": K, "pitch": pitch, "measured_pitch": round(measured, 4),
           "n_hexagons": int(len(order)), "empty_hexagons_dropped": int((nmol < 1).sum()),
           "n_features": len(genes), **stats,
           "files": {k: str(v) for k, v in paths.items() if k in ("hex", "meta", "features")}}
    if units_only:
        return res
    dec_out = hexgrid.coord_decimals(pitch, 4)
    hexgrid.write_results(paths["results"], keys[order], x[order], y[order], theta[order], decimals=dec_out)
    res["model_file"] = write_catalog_model(ds, mid, paths["model"], K)
    rs = theta[order].sum(1) if len(order) else np.zeros(0)
    res["theta_row_sum"] = ({"min": round(float(rs.min()), 4), "median": round(float(np.median(rs)), 4),
                             "max": round(float(rs.max()), 4)} if len(rs) else None)
    res["theta_note"] = ("theta from the hexagon PMTiles: rounded and sparse (absent factors read as 0); rows are "
                         "written as stored, not renormalised")
    res["files"].update(results=str(paths["results"]), model=str(paths["model"]))
    return res


def _stack(mats, gene_lists):
    """Stack per-unit count matrices whose gene columns are each in their own sorted order onto one sorted union."""
    from scipy import sparse
    names = sorted(set().union(*gene_lists)) if gene_lists else []
    pos = {g: i for i, g in enumerate(names)}
    blocks = []
    for m, genes in zip(mats, gene_lists):
        coo = sparse.csr_matrix(m).tocoo()
        cols = np.array([pos[g] for g in genes], np.int64)[coo.col] if len(genes) else coo.col
        blocks.append(sparse.csr_matrix((coo.data, (coo.row, cols)), shape=(m.shape[0], len(names)),
                                        dtype=np.int64))
    if not blocks:
        return sparse.csr_matrix((0, 0), dtype=np.int64), names
    return sparse.vstack(blocks).tocsr(), names


# ---------------------------------------------------------------- the punkst route (no hexagon PMTiles)

def punkst_hexagons(points_tsv, pitch, hex_path, work_dir, seed=HEX_SEED):
    """punkst pts2tiles + tiles2hex on a genes_all export TSV at hexagon pitch `pitch` -> hex_path (+ its .json and
    .feature.stats.tsv). pts2tiles keeps the input's column order, so tiles2hex gets the same column indices, and
    --feature-dict is required because the feature column holds gene names. Returns the commands' column indices."""
    if tools.is_dry_run() and not Path(str(points_tsv)).exists():   # the export has not run: show the usual layout
        points_tsv, pos = "<genes_all export>.tsv", {"x": 0, "y": 1, "gene": 2, "count": 3}
    else:
        _, pos = _export_columns(points_tsv)
    work_dir = Path(work_dir)
    tmp = work_dir / "tmp"
    if not tools.is_dry_run():
        tmp.mkdir(parents=True, exist_ok=True)
        Path(hex_path).parent.mkdir(parents=True, exist_ok=True)
    tiles = work_dir / "tiles"
    cols = ["--icol-x", pos["x"], "--icol-y", pos["y"], "--icol-feature", pos["gene"]]
    if "count" in pos:
        cols += ["--icol-int", pos["count"]]
    th = tools.threads()
    tools.run(["punkst", "pts2tiles", "--in-tsv", points_tsv, *cols, "--skip", 1, "--tile-size", TILE_SIZE,
               "--out-prefix", tiles, "--temp-dir", tmp, "--threads", th])
    tools.run(["punkst", "tiles2hex", "--in-tsv", f"{tiles}.tsv", "--in-index", f"{tiles}.index",
               "--feature-dict", f"{tiles}.features.tsv", *cols, "--hex-grid-dist", f"{pitch:g}",
               "--out", hex_path, "--randomize", "--seed", seed, "--temp-dir", tmp, "--threads", th])
    return {"x": pos["x"], "y": pos["y"], "feature": pos["gene"], "int": pos.get("count")}


def _filter_hex(hex_path, pitch, regs):
    """Keep the hex.txt rows whose centre lies in one of the ROIs (rewrites hex.txt, .json and .feature.stats.tsv in
    row order). Returns (kept, dropped)."""
    h = hexgrid.read_hex(hex_path)
    inside = np.zeros(len(h.x), bool)
    for r in regs:
        inside |= r.contains(h.x, h.y)
    if inside.all():
        return int(inside.sum()), 0
    keys = np.asarray(h.keys, dtype=object)
    hexgrid.write_hex(hex_path, h.x[inside], h.y[inside], h.counts[inside], h.features, pitch, keys=keys[inside],
                      sort_keys=False)
    return int(inside.sum()), int((~inside).sum())


def _prep_by_punkst(ds, mid, K, pitch, out_dir, paths, units, refresh, units_only):
    regs = [r for r, _ in units]
    box = None if units[0][1] is None else _union_box([b for _, b in units])
    pre = M.export_genes_all(ds, bbox=box, refresh=refresh)
    work = out_dir / "work"
    cols = punkst_hexagons(f"{pre}.tsv", pitch, paths["hex"], work)
    res = {"route": "punkst-tiles2hex", "model": mid, "K": K, "pitch": pitch, "columns": cols,
           "files": {k: str(v) for k, v in paths.items() if k in ("hex", "meta", "features")}}
    if not tools.is_dry_run() and box is not None:
        res["n_hexagons"], res["outside_roi"] = _filter_hex(paths["hex"], pitch, regs)
    if units_only:
        return res
    if not tools.is_dry_run():
        res["model_file"] = write_catalog_model(ds, mid, paths["model"], K)
    lda_transform(paths["hex"], paths["meta"], paths["model"], out_dir / mid)
    res["files"].update(results=str(paths["results"]), model=str(paths["model"]))
    res["theta_note"] = "theta from punkst lda-transform of these hexagons with the Catalog's model matrix"
    if tools.is_dry_run():
        res.update(dry_run=True, commands=tools.commands_run())
    else:
        shutil.rmtree(work, ignore_errors=True)
        meta = hexgrid.read_hex_meta(paths["hex"])
        res.setdefault("n_hexagons", int(meta.get("n_units", 0)))
        res["n_features"] = int(meta.get("n_features", 0))
    return res


def _union_box(boxes):
    b = np.array(boxes, float)
    return (float(b[:, 0].min()), float(b[:, 1].min()), float(b[:, 2].max()), float(b[:, 3].max()))


# ---------------------------------------------------------------- 2. hex_units

def hex_units(ds, sample=None, hex_size=None, model=None, refresh=False, allow_remote_whole=False):
    """Whole-Sample punkst hexagon units at pitch `hex_size` for punkst multi-conditional-de-pois: returns
    {txt, json, features, route, hex_size, model, cached}. Files `<s>.hex_<N>.txt`, `.json`, `.feature.stats.tsv`
    under the extract cache (<s>: the Sample key). Reuses write_prep when an LDA model of the Sample (`model` first)
    has hexagon PMTiles at this pitch; else punkst pts2tiles + tiles2hex. Cached: a second call reads the files."""
    if hex_size is None:
        raise FitPrepError("hex_units: give the hexagon size (pitch, Catalog coordinate units)")
    hex_size = float(hex_size)
    if not (math.isfinite(hex_size) and hex_size > 0):
        raise FitPrepError(f"hex_units: hexagon size must be a finite number > 0, got {hex_size!r}")
    sds = ds
    if sample is not None and sample != ds.sample:
        sds = open_dataset(ds.catalog_url, sample=sample, model=ds.model)
    tag = size_tag(hex_size)
    d = M.cache_root() / M.dataset_key(sds) / M.safe_name(sds.sample) / f"hexunits_{tag}"
    stem = f"{M.safe_name(sds.sample)}.hex_{tag}"
    out = {"txt": d / f"{stem}.txt", "json": d / f"{stem}.json", "features": d / f"{stem}.feature.stats.tsv"}
    info = {"hex_size": hex_size, "sample": sds.sample}
    if not refresh and all(p.exists() for p in out.values()):
        return {**{k: str(v) for k, v in out.items()}, **info, "cached": True, "route": "cache", "model": None}
    pick = _lattice_model(sds, hex_size, model)
    work = d / "prep"
    if pick is not None:
        res = write_prep(sds, pick, work, allow_remote_whole=allow_remote_whole, refresh=refresh, units_only=True)
    else:
        units = _units(None, hex_size)
        _check_remote_whole(sds, units, allow_remote_whole)
        pre = M.export_genes_all(sds, refresh=refresh)
        res = {"route": "punkst-tiles2hex", "columns": punkst_hexagons(f"{pre}.tsv", hex_size, work / "hex.txt",
                                                                        work / "work")}
    if tools.is_dry_run():
        return {**{k: str(v) for k, v in out.items()}, **info, "dry_run": True, "route": res["route"],
                "model": pick, "cached": False}
    src = hexgrid.prep_paths(work)
    for key, p in (("hex", out["txt"]), ("meta", out["json"]), ("features", out["features"])):
        os.replace(src[key], p)
    shutil.rmtree(work, ignore_errors=True)
    return {**{k: str(v) for k, v in out.items()}, **info, "cached": False, "route": res["route"], "model": pick}


def _lattice_model(ds, hex_size, model=None):
    """An LDA model of the Sample whose t<w> pitch is hex_size and that has hexagon PMTiles (`model` first), or None."""
    cands = []
    if model is not None:
        cands.append(canonical_model_id(model))
    cands += [m["id"] for m in ds.models() if m["kind"] == "lda" and m["id"] not in cands]
    for mid in cands:
        try:
            if abs(model_pitch(mid) - hex_size) <= 1e-9 * max(1.0, hex_size) and ds.hex_pmtiles(mid) is not None:
                return mid
        except FitPrepError:
            continue
    return None


# ---------------------------------------------------------------- 3. punkst topic-model / lda-transform

def epochs(n_units, unit_epochs, min_epochs):
    """carto-ops peel.punkst_fit's epochs rule: max(min_epochs, round(unit_epochs / n_units)), so a small prep gets
    as many document updates as a large one."""
    if n_units <= 0:
        raise FitPrepError(f"n_units {n_units}: the prep has no hexagons")
    return int(max(int(min_epochs), round(float(unit_epochs) / n_units)))


def n_units(meta_path):
    meta = hexgrid.read_hex_meta(meta_path)
    if "n_units" not in meta:
        raise FitPrepError(f"{meta_path}: no n_units")
    return int(meta["n_units"])


def _publish(tmp_prefix, prefix):
    """Rename <tmp>.* to <prefix>.* after punkst exited 0, results last (a killed fit leaves no results to reuse)."""
    tres = f"{tmp_prefix}.results.tsv"
    files = sorted(glob.glob(glob.escape(tmp_prefix) + ".*"), key=lambda f: f == tres)
    for f in files:
        os.replace(f, str(prefix) + f[len(str(tmp_prefix)):])


def topic_model(hex_path, meta_path, features, K, seed, prefix, n_epochs, minibatch=None, min_count_train=None,
                reproducible_init=True, sort_topics=False, extra=(), refresh=False, threads=None):
    """punkst topic-model on a prep (the canonical invocation of carto-ops peel.punkst_fit): --seed, --transform,
    --reproducible-init (without it --seed does not identify a fit: a same-seed replay differs as much as a seed
    change), writing <prefix>.model.tsv / .results.tsv through <prefix>.partial.*. An existing non-empty
    <prefix>.results.tsv is reused unless refresh. threads None -> tools.threads(). The one place that builds this
    command: `fit lda` and the peel's residue fits (tissue/peel.punkst_fit) both call it. Returns {'prefix', 'reused',
    'command'}."""
    prefix = Path(prefix)
    res = Path(f"{prefix}.results.tsv")
    if res.exists() and res.stat().st_size > 0 and not refresh:
        log.info("reuse %s", res)
        return {"prefix": str(prefix), "reused": True, "command": None}
    tmp = f"{prefix}.partial"
    for f in glob.glob(glob.escape(tmp) + ".*"):          # a killed earlier attempt
        os.remove(f)
    cmd = ["punkst", "topic-model", "--in-data", hex_path, "--in-meta", meta_path, "--features", features,
           "--n-topics", int(K), "--out-prefix", tmp, "--threads", tools.threads() if threads is None else int(threads),
           "--seed", int(seed),
           "--n-epochs", int(n_epochs)]
    if minibatch is not None:
        cmd += ["--minibatch-size", int(minibatch)]
    if min_count_train is not None:
        cmd += ["--min-count-train", min_count_train]
    cmd += ["--transform"] + (["--sort-topics"] if sort_topics else []) + list(extra)
    if reproducible_init:
        cmd.append("--reproducible-init")
    if not tools.is_dry_run():
        prefix.parent.mkdir(parents=True, exist_ok=True)
    tools.run(cmd, stdout=None if tools.is_dry_run() else f"{prefix}.fit.log")
    if tools.is_dry_run():
        return {"prefix": str(prefix), "reused": False, "command": cmd}
    if not Path(f"{tmp}.results.tsv").exists() or Path(f"{tmp}.results.tsv").stat().st_size == 0:
        from cartoagent.errors import ToolFailure
        raise ToolFailure(f"punkst topic-model exited 0 but wrote no {tmp}.results.tsv (log: {prefix}.fit.log)")
    _publish(tmp, prefix)
    return {"prefix": str(prefix), "reused": False, "command": cmd}


def lda_transform(hex_path, meta_path, model_path, prefix, extra=()):
    """punkst lda-transform of a prep's hexagons with a model matrix -> <prefix>.results.tsv."""
    tools.run(["punkst", "lda-transform", "--in-data", hex_path, "--in-meta", meta_path, "--in-model", model_path,
               "--out-prefix", prefix, "--threads", tools.threads(), *extra])
    return f"{prefix}.results.tsv"
