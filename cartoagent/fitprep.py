"""Punkst-format fit inputs: `fit prep` directories, hexagon units, and the punkst fit commands.

Library behind `cartoagent fit` (cartoagent/commands/fit.py) and `de samples --method pois|nb`. Inputs come from one of
two Routes (`source`: auto | pmtiles | fic; docs/adr/0010, which amends docs/adr/0005):
  pmtiles  a Catalog: the Sample's genes_all.pmtiles (molecules.export_genes_all, cached) and a model's hexagon
           PMTiles and model matrix (sections 1 and 2 below);
  fic      a local Run directory's FICTURE2 output, reused only when the hexagon width asked for (the model's t<w>
           for a prep, --hex-size for de) equals the run's own `<s>.hex_<N>` (the width is never taken from the run,
           docs/adr/0006): `<s>.hex_<N>.txt/.json` (the per-hexagon counts), `<s>.<m>.results.tsv.gz` (theta, one row
           per hex.txt row, same order; checked by centre) and `fic/<m>.model.tsv` (the punkst model matrix).
  auto (default) is fic when every one of those files exists, else pmtiles. Results record the concrete route
  (`source_route`) and the Dataset's provenance record (`dataset_record`, Dataset.provenance_record).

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

   fic route (`_prep_from_fic`): hex.txt and hex.json copied from the run (ROIs: the rows whose centre lies in an
   ROI, rewritten by hexgrid.write_hex in run order), hex.feature.stats.tsv copied from the run's sidecar when it has
   one (whole Sample), else computed from those counts,
   <model>.results.tsv from the run's theta and <model>.model.tsv from fic/<m>.model.tsv.

2. `hex_units(ds, sample, hex_size)`: punkst hexagon units `<s>.hex_<N>.txt` / `.json` (+ `.feature.stats.tsv`) of a
   whole Sample, the input of punkst multi-conditional-de-pois. On the fic route the run's own files, read in place;
   else it reuses (1) when an LDA model of the Sample has hexagon PMTiles at that pitch, else runs pts2tiles +
   tiles2hex. Results of the pmtiles route are cached under the extract cache
   (<cache>/extracts/<dataset key>/<sample>/hexunits_<N>/).

3. `topic_model(...)`, `lda_transform(...)`: the punkst calls of `fit lda` and `fit transform`; `epochs(...)` is the
   epochs rule of the earlier peel.punkst_fit (max(min_epochs, round(unit_epochs / n_units))).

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
#: the centroid error of hexagons read with pmpoint (a file without stored centres), and still tells t10 from t12
#: (17 % apart).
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
    hexagon (pieces the pmpoint route did not join; none on the route that reads every hexagon once) and is dropped. pitch / 4 is far below the lattice spacing, so two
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


# ---------------------------------------------------------------- the fic route (a Run directory's own files)

def fic_units_unavailable(ds, model, hex_size, results=False):
    """None when a Run directory Sample has hexagon units at exactly `hex_size` (`<s>.hex_<N>.txt/.json`) and, with
    `model`, its `fic/<m>.model.tsv` (and, results=True, `<s>.<m>.results.tsv.gz`); else why not (text). Checks only:
    nothing is recorded for provenance. Ported from the earlier analysis code hex_units / model_file."""
    why = M._fic_off(ds)
    if why:
        return why
    tag = size_tag(hex_size)
    if ds.hex_units(float(hex_size), record=False) is None:
        have = sorted(p.name[:-len(".json")] for p in ds.fic.sdir.glob(f"{ds.fic_sample}.hex_*.json"))
        return (f"no {ds.fic_sample}.hex_{tag}.txt + .json in {ds.fic.sdir} (the run's hexagon units are reused only "
                f"at their own width)" + (f"; the run has {', '.join(have)}" if have else ""))
    if model is not None:
        mid = ds.entry(model)["id"]
        if ds.fic.model_tsv(mid) is None:
            return f"no model matrix fic/{ds.fic.stem(mid)}.model.tsv for {mid}"
        if results and ds.hex_results(mid, record=False) is None:
            return f"no {ds.fic_sample}.{ds.fic.stem(mid)}.results.tsv.gz (hexagon theta) for {mid}"
    return None


def units_route(dss, model, hex_size, source="auto", results=False):
    """The Route of hexagon units ('fic' | 'pmtiles') for every Dataset in `dss` (one run never mixes them): 'auto' is
    fic when every Sample has the run's units at hex_size (fic_units_unavailable), else pmtiles; an explicit 'fic'
    that a Sample cannot meet exits 4 saying why."""
    M._check_source(source)
    if source == "pmtiles":
        return "pmtiles"
    whys = [(d, fic_units_unavailable(d, model, hex_size, results)) for d in dss]
    bad = [(d, w) for d, w in whys if w]
    if not bad:
        return "fic"
    if source == "fic":
        raise FitPrepError("source 'fic' is not available for the hexagon units: "
                           + "; ".join(f"{d.sample}: {w}" for d, w in bad) + ". Use --source pmtiles (or auto)")
    return "pmtiles"


def fic_model_matrix(ds, mid):
    """The Run directory's model matrix of `mid` (fic/<m>.model.tsv) as model_matrix() returns a Catalog one: genes x
    int factor columns. Returns (DataFrame, path)."""
    import pandas as pd
    path = ds.fic.model_tsv(mid) if ds.fic is not None else None
    if path is None:
        raise FitPrepError(f"{ds.name}/{ds.sample}: no fic model matrix for {mid}")
    genes, beta = hexgrid.read_model(path)
    hdr = read_header(path)
    ks = [int(c) for c in hdr[1:] if c.strip().lstrip("-").isdigit()]
    return pd.DataFrame(beta, index=pd.Index(genes, name="gene"), columns=ks), path


def write_fic_model(ds, mid, path, K):
    """fic/<m>.model.tsv as a punkst model.tsv (`Feature 0 .. K-1`): copied byte for byte when its header already
    reads so, else rewritten. Returns ('copied' | 'rewritten', source path)."""
    mm, src = fic_model_matrix(ds, mid)
    want = ["Feature"] + [str(k) for k in range(K)]
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if read_header(src) == want:
        shutil.copyfile(src, path)
        return "copied", src
    if sorted(mm.columns) != list(range(K)):
        raise FitPrepError(f"{src}: factor columns {list(mm.columns)[:6]}.. are not 0..{K - 1}")
    hexgrid.write_model(path, list(map(str, mm.index)), mm[list(range(K))].to_numpy(float))
    return "rewritten", src


def write_feature_stats(path, counts, names):
    """A punkst feature.stats.tsv sidecar (the tiles2hex format hexgrid.write_hex writes) for a (hexagons x features)
    count matrix whose columns are `names`."""
    from scipy import sparse
    m = sparse.csr_matrix(counts, dtype=np.int64)
    with open(path, "w") as fh:
        fh.write("#feature\ttotal_count\tn_units_present\tn_units_count_gt1\tn_units_count_gt2\t"
                 "n_units_count_gt_mean\tidf\tinfo_weight\n")
        for name, total, present, gt1, gt2, gtm, idf, info in hexgrid._feature_stats(m, list(names)):
            fh.write(f"{name}\t{total}\t{present}\t{gt1}\t{gt2}\t{gtm}\t{idf:.6f}\t{info:.6f}\n")
    return Path(path)


def read_fic_results(path, K):
    """(x, y, theta (N, K)) of a Run directory's `<s>.<m>.results.tsv.gz` (columns x y topK topP 0..K-1, by name)."""
    want = ["x", "y"] + [str(k) for k in range(K)]
    hdr = read_header(path)
    miss = [c for c in want if c not in hdr]
    if miss:
        raise FitPrepError(f"{path}: no column(s) {', '.join(miss[:4])} (expected x y topK topP 0..{K - 1})")
    df = read_tsv(path, usecols=want, dtype={c: "float64" for c in want})
    return df["x"].to_numpy(float), df["y"].to_numpy(float), df[[str(k) for k in range(K)]].to_numpy(float)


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
               units_only=False, chunk=CHUNK, source="auto"):
    """Write a punkst-format prep directory (see the module docstring). Returns a summary dict (route: hexagon-pmtiles
    | punkst-tiles2hex | fic; source_route: the Route, pmtiles | fic; files, counts, theta row sums; dataset_record:
    Dataset.provenance_record); {'dry_run': True, ...} under --dry-run. source: auto | pmtiles | fic (the fic route
    needs the run's `<s>.hex_<N>` units at the model's own t<w> pitch, its results and its model matrix)."""
    e = ds.entry(model)
    mid = e["id"]
    if e["kind"] != "lda":
        raise FitPrepError(f"model {mid} is a {e['kind']} model; fit prep needs an LDA model (t<w>-f<K>)")
    pitch = model_pitch(mid)
    K = ds.n_factors(mid)
    out_dir = Path(out_dir)
    paths = hexgrid.prep_paths(out_dir, mid)
    units = _units(rois, pitch)
    if units_route([ds], mid, pitch, source, results=not units_only) == "fic":
        res = _prep_from_fic(ds, mid, K, pitch, out_dir, paths, units, units_only)
    else:
        _check_remote_whole(ds, units, allow_remote_whole)
        if ds.hex_pmtiles(mid) is None:
            res = _prep_by_punkst(ds, mid, K, pitch, out_dir, paths, units, refresh, units_only)
        else:
            res = _prep_from_pmtiles(ds, mid, K, pitch, out_dir, paths, units, refresh, seed, units_only, chunk)
        res["source_route"] = "pmtiles"
    if not res.get("dry_run") and hasattr(ds, "provenance_record"):
        res["dataset_record"] = ds.provenance_record(route=res["source_route"],
                                                     files=res.pop("_fic_extra", None))
    return res


def _prep_from_fic(ds, mid, K, pitch, out_dir, paths, units, units_only):
    """The fic route of write_prep: the Run directory's own hexagon units, theta and model matrix (module docstring).
    Ported from the earlier analysis code hex_units / model_file (there for de pois only)."""
    h = ds.hex_units(pitch)                       # recorded for provenance
    res_path = None if units_only else ds.hex_results(mid)
    files = {k: str(v) for k, v in paths.items() if k in ("hex", "meta", "features")}
    if not units_only:
        files.update(results=str(paths["results"]), model=str(paths["model"]))
    if tools.is_dry_run():
        return {"dry_run": True, "route": "fic", "source_route": "fic", "model": mid, "files": files,
                "fic": {"hex": str(h["txt"]), "results": str(res_path) if res_path else None},
                "commands": tools.commands_run()}
    hx = hexgrid.read_hex(h["txt"])
    keys = np.asarray(hx.keys, dtype=object)
    measured = check_lattice(hx.x, hx.y, pitch)
    whole = units[0][1] is None
    sel = np.ones(len(hx.x), bool)
    if not whole:
        sel[:] = False
        for reg, _ in units:
            sel |= reg.contains(hx.x, hx.y)
    out_dir.mkdir(parents=True, exist_ok=True)
    if whole:
        shutil.copyfile(h["txt"], paths["hex"])
        shutil.copyfile(h["json"], paths["meta"])
        stats = hexgrid.features_path(h["txt"])
        if stats.exists():   # the run's own tiles2hex sidecar
            shutil.copyfile(stats, paths["features"])
        else:
            write_feature_stats(paths["features"], hx.counts, hx.features)
    else:
        hexgrid.write_hex(paths["hex"], hx.x[sel], hx.y[sel], hx.counts[sel], hx.features, pitch, keys=keys[sel],
                          sort_keys=False, decimals=hexgrid.coord_decimals(pitch, 4))
    nmol = int(hx.nmol[sel].sum())
    res = {"route": "fic", "source_route": "fic", "model": mid, "K": K, "pitch": pitch,
           "measured_pitch": round(measured, 4), "n_hexagons": int(sel.sum()), "n_features": len(hx.features),
           "molecules": nmol, "molecules_assigned": nmol, "files": files,
           "fic": {"hex": str(h["txt"]), "meta": str(h["json"])}}
    if not whole:
        res["outside_roi"] = int((~sel).sum())
    if units_only:
        return res
    rx, ry, theta = read_fic_results(res_path, K)
    tol = hexgrid.join_tol(pitch)
    if len(rx) != len(hx.x) or (len(rx) and max(np.abs(rx - hx.x).max(), np.abs(ry - hx.y).max()) > tol):
        raise FitPrepError(f"{res_path}: its rows are not the hexagons of {h['txt']} in the same order ({len(rx)} vs "
                           f"{len(hx.x)} rows, or centres more than {tol:g} apart); use --source pmtiles")
    hexgrid.write_results(paths["results"], keys[sel], hx.x[sel], hx.y[sel], theta[sel],
                          decimals=hexgrid.coord_decimals(pitch, 4))
    res["model_file"], msrc = write_fic_model(ds, mid, paths["model"], K)
    rs = theta[sel].sum(1) if sel.any() else np.zeros(0)
    res["theta_row_sum"] = ({"min": round(float(rs.min()), 4), "median": round(float(np.median(rs)), 4),
                             "max": round(float(rs.max()), 4)} if len(rs) else None)
    res["theta_note"] = ("theta from the Run directory's own hexagon decode (<s>.<m>.results.tsv.gz, written as "
                         "stored), one row per hex.txt row")
    res["fic"].update(results=str(res_path), model=str(msrc))
    res["_fic_extra"] = [str(msrc)]
    return res


def _prep_from_pmtiles(ds, mid, K, pitch, out_dir, paths, units, refresh, seed, units_only, chunk):
    hex_frames, exports = [], []
    for reg, box in units:
        # the hexagon PMTiles, never the run's results.tsv.gz: this is the pmtiles Route (source_route)
        hx = M.load_hexes(ds, model=mid, bbox=box, refresh=refresh, source="pmtiles")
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

def hex_units(ds, sample=None, hex_size=None, model=None, refresh=False, allow_remote_whole=False, source="auto"):
    """Whole-Sample punkst hexagon units at pitch `hex_size` for punkst multi-conditional-de-pois: returns
    {txt, json, features, route, source_route, hex_size, model, cached}. fic route (source auto | fic; units_route):
    the Run directory's own `<s>.hex_<N>.txt/.json`, read in place (features: its .feature.stats.tsv or None).
    pmtiles route: files
    `<s>.hex_<N>.txt`, `.json`, `.feature.stats.tsv` under the extract cache (<s>: the Sample key); reuses write_prep
    when an LDA model of the Sample (`model` first) has hexagon PMTiles at this pitch, else punkst pts2tiles +
    tiles2hex. Cached: a second call reads the files."""
    if hex_size is None:
        raise FitPrepError("hex_units: give the hexagon size (pitch, Catalog coordinate units)")
    hex_size = float(hex_size)
    if not (math.isfinite(hex_size) and hex_size > 0):
        raise FitPrepError(f"hex_units: hexagon size must be a finite number > 0, got {hex_size!r}")
    sds = ds
    if sample is not None and sample != ds.sample:
        sds = open_dataset(ds.catalog_url, sample=sample, model=ds.model)
    if units_route([sds], model, hex_size, source) == "fic":
        h = sds.hex_units(hex_size)               # recorded for provenance
        stats = hexgrid.features_path(h["txt"])
        return {"txt": str(h["txt"]), "json": str(h["json"]),
                "features": str(stats) if stats.exists() else None, "hex_size": hex_size,
                "sample": sds.sample, "cached": False, "route": "fic", "source_route": "fic", "model": model}
    tag = size_tag(hex_size)
    d = M.cache_root() / M.dataset_key(sds) / M.safe_name(sds.sample) / f"hexunits_{tag}"
    stem = f"{M.safe_name(sds.sample)}.hex_{tag}"
    out = {"txt": d / f"{stem}.txt", "json": d / f"{stem}.json", "features": d / f"{stem}.feature.stats.tsv"}
    info = {"hex_size": hex_size, "sample": sds.sample}
    if not refresh and all(p.exists() for p in out.values()):
        return {**{k: str(v) for k, v in out.items()}, **info, "cached": True, "route": "cache",
                "source_route": "pmtiles", "model": None}
    pick = _lattice_model(sds, hex_size, model)
    work = d / "prep"
    if pick is not None:
        res = write_prep(sds, pick, work, allow_remote_whole=allow_remote_whole, refresh=refresh, units_only=True,
                         source="pmtiles")
    else:
        units = _units(None, hex_size)
        _check_remote_whole(sds, units, allow_remote_whole)
        pre = M.export_genes_all(sds, refresh=refresh)
        res = {"route": "punkst-tiles2hex", "columns": punkst_hexagons(f"{pre}.tsv", hex_size, work / "hex.txt",
                                                                        work / "work")}
    if tools.is_dry_run():
        return {**{k: str(v) for k, v in out.items()}, **info, "dry_run": True, "route": res["route"],
                "source_route": "pmtiles", "model": pick, "cached": False}
    src = hexgrid.prep_paths(work)
    for key, p in (("hex", out["txt"]), ("meta", out["json"]), ("features", out["features"])):
        os.replace(src[key], p)
    shutil.rmtree(work, ignore_errors=True)
    return {**{k: str(v) for k, v in out.items()}, **info, "cached": False, "route": res["route"],
            "source_route": "pmtiles", "model": pick}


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
    """the earlier peel.punkst_fit's epochs rule: max(min_epochs, round(unit_epochs / n_units)), so a small prep gets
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
    """punkst topic-model on a prep (the canonical invocation of the earlier peel.punkst_fit): --seed, --transform,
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
