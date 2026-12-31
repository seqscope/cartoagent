"""ROI molecule table and other ROI extracts (hexagons, cells, cell boundaries) from a Catalog or a Run directory.

    df = load_molecules(ds, rois=[roi], layers="t12-f48,xeniumranger-cell")
    # columns: x y gene count cell_id roi  <layer>_K1 <layer>_P1 .. (_K3/_P3 for decode layers)

Two Routes (docs/adr/0010), picked by `source` (SOURCES: auto | pmtiles | fic; choose_source):
- "pmtiles" (the Catalog route): `punkst export-pmtiles --in genes_all.pmtiles --tile-size 500
  [--extract-region-geojson roi]` on the genes PMTiles the Catalog references (a local Catalog directory, or a
  public bucket: punkst reads s3:// URLs directly and fetches only the tiles it needs). It carries every built-in
  decode as `<decode_id>_K1..P3`. With `genes` and no ROI, the smaller `genes_bin<N>.pmtiles` are used.
  Coordinates are quantized by the PMTiles encoding at the archive's max zoom (extent 4096): zoom 18 gives a
  0.0373 µm grid (the gene bins), zoom 19 a 0.0187 µm grid (genes_all of dense Catalogs, which cartloader's
  tippecanoe run extends to zoom 19). This is the route of public numbers.
- "fic" (the FICTURE2 output of a local Run directory; ds.access['fic']): `punkst tile-op
  --extract-region-geojson` on `<s>.tiled` and (`--binary`) on each decode `.bin`, then one `tile-op [--merge-emb
  <other .bin> --merge-keep-all] --annotate-pts <tiled> --anno-keep-all --emb-prefix <decode ids>` pass
  (single-molecule decodes first). Raw coordinates (2 decimals; coord_mode 'raw'). A pixel-mode decode (one record
  per pixel, e.g. cell-cluster profiles decoded on a 0.5 µm grid) labels each molecule with the pixel holding it;
  merged with a single-molecule main input it needs `--pixel-res-override 0.01` (PIXEL_RES_OVERRIDE). No PUNKST_DROP
  problem: check_genes_all / check_export_labels do not apply.
- "auto": fic when the Dataset has the fic route, `<s>.tiled` and a `.bin` for every decode Layer requested; else
  pmtiles. Remote and local-catalog Datasets, and AWS Lambda, never take the fic route; an explicit 'fic' there
  exits 4 saying why. Further decodes of a Run directory (Layers '<m>-<decode>', local_only) exist only as a .bin:
  they need the fic route.
Both routes give the same molecules and, for single-molecule decodes, the same per-(gene, K) masses (two bull2024
rep1 Run directories, glomerulus ROI and whole Sample: max relative difference < 1e-15; the `localdata` test); only
x, y differ (<= 0.03 µm), and molecules within ~0.1 µm of an ROI edge can fall on one side only (tile-op snaps a
GeoJSON region to a grid, --extract-region-scale; seen up to 0.085 µm). A pixel-mode decode also differs at pixel
edges: the published PMTiles lose the label of molecules lying exactly on a pixel edge (float32), the fic route
keeps it (2.5% more labelled molecules in a glomerulus ROI; where both label a molecule, K1 agrees for 11,359 of
11,361). So cached tables, maps and coordinate joins never mix routes: route files have their own cache names
(fic.*), and df.attrs['route'] / ['coord_mode'] say which one was read.

Joined afterwards: '<cell>-cell' layers on `cell_id` (on the fic route the Run directory's
`<s>.<c>.leiden.tsv.gz`; otherwise the cells PMTiles `topK`), or by position (point
in polygon on the boundaries PMTiles, attach_polygon_layer) for square-bin models (SpaceRanger
sq016/sq008) and for cell models of a Dataset whose molecules carry no cell ids (Visium HD). Match
rates are logged and kept in `df.attrs["joins"]`. Missing labels are K = -1, P = 0.

Per-molecule labels from elsewhere (e.g. a TopACT table) join on molecule_key (the PMTiles quantization
cell of (x, y) plus gene, computed identically from raw and exported coordinates), with nn_match as the
one-to-one nearest-neighbour fallback. molecule_key must use the max zoom of the archive the coordinates came
from (zoom=18 or 19): keys of a zoom-19 genes_all export and of a zoom-18 gene-bin export do not agree.

Extracts are cached under <cache>/extracts/<dataset key>/<sample>/<key>/ (cache = paths.cache_dir(); dataset
key = Sample id + hash of its catalog location (dataset_key); key = roi_hash, or 'all' for the whole sample): genes_all.tsv/.index and genes_bin<N>.*, <cell>-cells.*,
<model>-hexagons.tsv (one row per hexagon; <model>-hex.tsv is the older pmpoint table of pieces, no
longer read), <cell>-boundaries.tsv (also the polygons of attach_polygon_layer), plus roi.geojson; on the fic
route fic.tiled.*, fic.bin.<decode id>.* and fic.<decode ids>[.res0.01].* (fic_cache_name).
Delete a directory (or call clear_cache; `cartoagent workspace cache` lists and clears them) to re-extract;
`refresh=True` re-runs the tools. Runs building one cache file at once are safe (_cached_run, _publish): each
writes under its own temporary name and the first complete copy is kept. A cached extract holds every column of its
source, so `extra_columns` needs no cache key of its own.

PMTiles references go to punkst as s3:// URLs and to pmpoint as their public https:// form.

Two kinds of PMTiles files give the same tables (checked 2026-12-21 on Xenium Catalogs of both kinds): the files
tippecanoe and pmpoint wrote, and the files punkst writes (cartloader --pmtiles-ficture2). Molecules of both, MVT or
MLT tiles, come through `punkst export-pmtiles` (the count column is `count` or `ct`: RENAME; the K1 / P1 columns a
punkst gene bin lists are empty and are no Layer). Hexagons carry their centre (lon, lat) or their place on a lattice
(hex_q, hex_r; hexagon_centres, lattice_centre). A cells file whose tiles do not list the same attributes is read
with cartoagent-lite (export_cells). Polygons are decoded here from MVT tiles only: a hexagon or boundaries file of
MLT tiles stops with one sentence (refuse_mlt).

genes_all completeness and decode labels (measured 2026-11-04; details in genes_all_completeness). Molecule counts
read from genes_all are complete on every Catalog checked. Decode labels are not always: when one tile of an
archive mixes integer and string ('NA') values in a <decode_id>_K1 column, `punkst export-pmtiles` writes that
column empty for every molecule of the tile. The tiles themselves carry the labels; genes_all and the gene bins
are hit alike, tile by tile. Two guards, both: below 95% a warning, below 50% exit 4 unless
CARTOAGENT_ALLOW_INCOMPLETE_GENES_ALL=1:
  - check_genes_all (cached, one zoom-18 tile per Dataset, before genes_all is read): the molecules genes_all
    keeps compared with the gene bins (session_genes_all_kept, df.attrs['genes_all_kept']);
  - check_export_labels (every export actually read for a decode Layer: each base export of load_molecules, and
    export_genes_all(decode_ids=...)): the share of its molecules that carry a label (df.attrs['joins']).
Empty K cells are read as K = -1 (read_table), so only check_export_labels tells a dropped tile from unlabelled
molecules.

Kept once in cartoagent-lite (`cartoagent_lite.region_counts` and `punkst_run`; docs/adr/0022): the table reader
(read_table), the label shares and their thresholds (label_shares, _export_sum, check_export_labels' arithmetic) and
the arguments of `punkst export-pmtiles`. The cache, the locks, the completeness check, the error sentences and the
environment variable stay here.
"""

import contextlib
import difflib
import functools
import glob
import hashlib
import json
import logging
import math
import os
import secrets
import shutil
import socket
import struct
import threading
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import fic as ficmod, layers as laymod, lite as _lite, paths, roi as roimod, tools
from cartoagent.dataset import MAX_GENE_BINS, fetch, is_remote, offline, require_online, to_https, to_s3
from cartoagent.errors import UserFixableError
from cartoagent.tsv import read_header, read_tsv

_rc = _lite.load("region_counts", needs=("read_export", "label_shares", "export_sum", "label_check", "RENAME",
                                         "GENES_ALL_WARN", "GENES_ALL_FAIL", "LABEL_MIN_UNLABELLED", "PUNKST_DROP"))
_pr = _lite.load("punkst_run", needs=("export_pmtiles_args", "TILE_SIZE"))
_comp = _lite.load("composition", needs=("attach_cells", "NO_CELL", "CELL_MARGIN"))
_pl = _lite.load("position_labels", needs=("assign_squares", "assign_polygons", "square_half_side", "label_positions",
                                           "SQUARE_TOL"))

log = logging.getLogger("cartoagent")

BASE_COLS = ["x", "y", "gene", "count", "cell_id"]
TILE_SIZE = _pr.TILE_SIZE
CELL_MARGIN = _comp.CELL_MARGIN   # 60 µm around an ROI when fetching cell labels (cells straddle the edge)
LABEL_MIN_FRAC = 0.5        # below this labelled fraction a cells PMTiles' topK is treated as missing
PMT_BOUND = 20037508.3428   # pmpoint EPSG_3857_bound
PMT_ZOOM = 18               # default max zoom of genes PMTiles (gene bins; genes_all of dense Catalogs: 19)
PMT_STEP = 2.0 * PMT_BOUND / 2 ** (PMT_ZOOM + 12)   # quantization step at zoom 18, extent 4096
ROUTES = ("pmtiles", "fic")     # the concrete Routes (docs/adr/0010): Catalog PMTiles, local FICTURE2 output
SOURCES = ("auto",) + ROUTES    # the values of `source` / --source
P_TINY = float(np.finfo(np.float32).tiny)   # smallest normal float32; smaller decode P are set to 0 (as in PMTiles)
PIXEL_RES_OVERRIDE = 0.01       # µm lattice of raw-float molecules merged with pixel-mode decodes (= molecule_key 'raw')
INDEX_HEADER_BYTES = 56         # punkst IndexHeader (src/tile_io.hpp), the fixed part before feature names / entries
INDEX_ENTRY_BYTES = 48          # punkst IndexEntryF: st, ed (u64), n (u32), 6 x i32, padded to 8 bytes
SQUARE_TOL = _pl.SQUARE_TOL   # µm slack of the point-in-square test (squares are centre +- half side, axis-aligned)
NO_CELL = _comp.NO_CELL     # cell_id values meaning "not in a cell": UNASSIGNED, '', nan, NA, -1
POLY_COLS = ("X", "Y", "Vertices", "topK", "count", "")   # outline-table columns that are not the polygon id
RENAME = _rc.RENAME   # tool header -> table column


# ---------------------------------------------------------------- cache / regions / tool inputs

def cache_root():
    """Root of the extract cache (next to the remote-file cache `<cache>/remote/`)."""
    return paths.cache_dir() / "extracts"


def dataset_key(ds):
    """Cache folder name of a Dataset Sample: '<Sample id>-<hash of its catalog.yaml location>'. Never a Runbook
    Alias (which may name different Datasets in different Runbooks); the location hash keeps two Catalogs with
    one id apart (e.g. a local cartloader re-run of a CartoStore Dataset), and a Sample opened by its own id or
    through its Multi-sample dataset shares one folder. A Run directory read through its public copy's Catalog
    (Access mode local-fic) adds the run root to the hash: fic route files of two runs paired with one public copy stay
    apart."""
    sid = ds.sample_id() if hasattr(ds, "sample_id") else (getattr(ds, "id", None) or ds.name)
    loc = ds.sample_catalog_url() if hasattr(ds, "sample_catalog_url") else getattr(ds, "catalog_url", None)
    if loc is None:
        return safe_name(sid)
    remote = is_remote(loc)
    loc = to_s3(loc) if remote else str(Path(loc).resolve())
    run = getattr(ds, "run_root", None)
    if remote and run is not None:
        loc += "|run:" + str(Path(run).resolve())
    return f"{safe_name(sid)}-{hashlib.sha1(loc.encode()).hexdigest()[:8]}"


def safe_name(s):
    """File-name-safe form of an id (letters, digits, '-', '_', '.'; anything else -> '_')."""
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in str(s)) or "x"


def punkst_src(ref):
    """PMTiles reference as punkst takes it: s3:// for S3-hosted archives (https S3 URLs converted back),
    other URLs and local paths unchanged."""
    s = str(ref)
    return to_s3(s) if is_remote(s) else s


def https_src(ref):
    """PMTiles reference as pmpoint and go-pmtiles take it: the public https:// URL for s3:// archives."""
    s = str(ref)
    return to_https(s) if is_remote(s) else s


class Region:
    """One extraction unit: an ROI (cache key = roi_hash) or the whole sample (key 'all')."""

    def __init__(self, name, roi=None):
        self.name, self.roi = name, roi
        self.key = roimod.roi_hash(roi) if roi is not None else "all"

    def __repr__(self):
        return f"Region({self.name!r}, key={self.key})"

    def dir(self, ds):
        """Cache directory of this region (created, with a roi.geojson stub; not in dry-run)."""
        d = cache_root() / dataset_key(ds) / safe_name(ds.sample) / self.key
        if tools.is_dry_run():
            return d
        d.mkdir(parents=True, exist_ok=True)
        if self.roi is not None and not (d / "roi.geojson").exists():
            # written under a per-writer name, then renamed: a run starting at the same time never reads half a file
            tmp = d / f"roi.geojson.tmp-{writer_tag()}"
            try:
                # without its holes, as the tools need it; what a hole means for the counts is said where they are made
                roimod.write_roi(tmp, roimod.exterior_only(self.roi.geom), self.roi.name, self.roi.color,
                                 self.roi.props.get("catalogId", ""))
                os.replace(tmp, d / "roi.geojson")
            finally:
                tmp.unlink(missing_ok=True)
        return d

    def geojson(self, ds):
        """GeoJSON path accepted by punkst/pmpoint, or None for the whole sample."""
        if self.roi is None:
            return None
        if tools.is_dry_run():   # a temp copy (if one is needed at all) instead of a cache stub
            return roimod.tool_geojson(self.roi, tmpdir=None)
        d = self.dir(ds)
        # tool_geojson writes its wrapper next to the cache files: build it in a folder of this writer's own and
        # rename it into place, so a run starting at the same time never hands half a file to a tool
        stage = d / f".stage-{writer_tag()}"
        try:
            made = roimod.tool_geojson(self.roi, tmpdir=stage)
            if Path(made).parent != stage:   # the ROI's own file qualifies: nothing written
                return made
            dest = d / Path(made).name
            if not dest.exists():
                os.replace(made, dest)
            return dest
        finally:
            shutil.rmtree(stage, ignore_errors=True)

    def bounds(self, pad=0.0):
        return roimod.bounds(self.roi, pad) if self.roi is not None else None

    def contains(self, x, y):
        if self.roi is None:
            return np.ones(len(x), dtype=bool)
        return roimod.contains_xy(self.roi, x, y)


def regions(rois=None, bbox=None):
    """Regions from ROIs (Roi objects or GeoJSON paths) and/or a bbox (xmin, ymin, xmax, ymax).
    With both, each ROI is clipped to the bbox. Neither: the whole sample."""
    rs = []
    for r in ([rois] if isinstance(rois, (str, Path, roimod.Roi)) else list(rois or [])):
        rs += [r] if isinstance(r, roimod.Roi) else roimod.load_rois(r)
    names = [r.name for r in rs]
    dup = {n for n in names if names.count(n) > 1}
    if dup:
        raise UserFixableError(f"duplicate ROI names: {', '.join(sorted(dup))}; rename them")
    if bbox is not None:
        box = roimod.rect(*map(float, bbox))
        if not rs:
            return [Region("bbox", roimod.Roi("bbox", box))]
        clipped = []
        for r in rs:
            g = r.geom.intersection(box)
            if g.is_empty:
                raise UserFixableError(f"ROI {r.name} does not intersect bbox {bbox}")
            clipped.append(roimod.Roi(r.name, roimod.exterior_only(g), dict(r.props)))
        rs = clipped
    return [Region(r.name, r) for r in rs] or [Region("all")]


def _have(prefix, exts=(".tsv", ".index")):
    return all(Path(f"{prefix}{e}").exists() for e in exts)


# Several runs may build the same cache file at once (two notebooks on one Sample, threads of one command, jobs on
# two cluster nodes sharing the cache). Each writer has its own temporary name (host, process, thread and a random
# part: two nodes can share a process id); publishing (a few renames) is serialized by a short lock on
# <prefix>.lock, and a writer that finds the files already complete keeps them and drops its own copy. Readers
# never take the lock: a file is replaced only by a rename, so an open file stays whole.

def writer_tag():
    """A name part no other writer of the cache shares: host, process id, thread id and a random part."""
    host = safe_name(socket.gethostname().split(".")[0])[:32]
    return f"{host}-{os.getpid()}-{threading.get_ident()}-{secrets.token_hex(4)}"


def tmp_prefix(prefix):
    """A temporary prefix for one writer of <prefix>.* (writer_tag)."""
    return f"{prefix}.tmp-{writer_tag()}"


def write_text_atomic(path, text):
    """Write a small cache file under a per-writer temporary name, then rename it into place."""
    path = Path(path)
    tmp = path.with_name(f"{path.name}.tmp-{writer_tag()}")
    try:
        tmp.write_text(text)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


@contextlib.contextmanager
def _publish_lock(prefix):
    """Short exclusive lock around publishing one cache entry, so two writers never mix their files (one's .tsv
    with the other's .index). Best effort: without fcntl, or on a file system that refuses locks, it goes on
    without one."""
    try:
        import fcntl
        fh = open(f"{prefix}.lock", "a+")
    except (ImportError, OSError):
        yield
        return
    try:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        except OSError:
            pass
        yield
    finally:
        fh.close()


def _complete(prefix, exts, stamp):
    return _have(prefix, exts) and (stamp is None or _stamp_ok(prefix, stamp))


def _publish(tmp_prefix, prefix, exts, stamp=None, replace=True):
    """Move <tmp>.<ext> -> <prefix>.<ext> once a tool has finished (os.replace, atomic per file), under
    _publish_lock. replace=False: when <prefix> is already complete (another writer finished first; with `stamp`,
    built from the same Run directory files), keep it and leave the temporary files to the caller. The stamp
    (<prefix>.src.json) is written after the files. Returns True when this writer's files were published."""
    with _publish_lock(prefix):
        if not replace and _complete(prefix, exts, stamp):
            log.debug("cache: %s was completed by another run meanwhile; keeping it", prefix)
            return False
        for e in exts:
            os.replace(f"{tmp_prefix}{e}", f"{prefix}{e}")
        if stamp is not None:
            write_text_atomic(f"{prefix}.src.json", json.dumps(stamp) + "\n")
    return True


def _drop_tmp(tmp_prefix):
    """Remove what is left of one writer's temporary files (a failed tool, or a copy another writer beat)."""
    p = Path(tmp_prefix)
    try:
        for f in p.parent.glob(glob.escape(p.name) + "*"):
            if f.is_file():
                f.unlink(missing_ok=True)
    except OSError:
        pass


STAMP_EXTS = ("", ".bin", ".index", ".tsv", ".json")


def run_stamp(sources):
    """{path: [size, mtime_ns]} of the Run directory files a fic-route cache was built from (a prefix expands to
    its existing .bin/.index/.tsv/.json). A file re-written in place (e.g. a model re-decoded with the same
    decode_id) changes the stamp, so the cache is rebuilt instead of reused."""
    out = {}
    for src in sources or ():
        if src is None:
            continue
        for e in STAMP_EXTS:
            f = Path(f"{src}{e}")
            if f.is_file():
                st = f.stat()
                out[str(f)] = [st.st_size, st.st_mtime_ns]
    return out


def _stamp_ok(prefix, stamp):
    try:
        return json.loads(Path(f"{prefix}.src.json").read_text()) == stamp
    except (OSError, ValueError):
        return False


def _cached_run(cmd_fn, prefix, exts=(".tsv", ".index"), refresh=False, sources=None):
    """Run cmd_fn(tmp_prefix) unless <prefix><ext> all exist. Returns False in dry-run. sources: the Run directory
    files the output is built from (fic route): their stamp (run_stamp) is kept in <prefix>.src.json and a
    different stamp re-runs the command. Safe when several runs build the same prefix at once (_publish): the
    first complete copy is kept (refresh replaces it)."""
    stamp = run_stamp(sources) if sources is not None else None
    if not refresh and _complete(prefix, exts, stamp):
        log.debug("cache hit: %s", prefix)
        return True
    tmp = tmp_prefix(prefix)
    try:
        tools.run(cmd_fn(tmp))
        if tools.is_dry_run():
            return False
        _publish(tmp, prefix, exts, stamp=stamp, replace=refresh)
    finally:
        if not tools.is_dry_run():
            _drop_tmp(tmp)
    return True


# ---------------------------------------------------------------- reading

def read_table(path, columns=None):
    """Read a punkst/pmpoint TSV by header name, normalizing X/Y/feature/Feature -> x/y/gene (lite's read_export).
    columns: normalized names to keep (missing ones raise). A segmentation-free platform (e.g. Visium HD) has no
    cell_id column: it is added as all-missing. Empty K cells are read as -1."""
    try:
        return _rc.read_export(path, columns)
    except _rc.RegionsError as e:
        raise UserFixableError(str(e)) from None


# ---------------------------------------------------------------- base extracts

def _pmtiles_name(ref):
    return Path(str(ref).rstrip("/")).name.removesuffix(".pmtiles")


def export_pmtiles(ds, region, ref, name=None, refresh=False, bounds=None):
    """`punkst export-pmtiles` of a point PMTiles over a region (or `bounds`) -> cached prefix
    (<prefix>.tsv/.index), or None in dry-run. `ref`: local path, s3:// or https URL."""
    name = name or _pmtiles_name(ref)
    prefix = region.dir(ds) / name
    geo = region.geojson(ds) if bounds is None else None
    if region.roi is None and bounds is None and is_remote(str(ref)):
        log.warning("whole-sample export of %s streams the full archive", ref)

    def cmd(out):
        require_online(ref)
        return ["punkst", *_pr.export_pmtiles_args(punkst_src(ref), out, geo, bounds)]

    ok = _cached_run(cmd, prefix, refresh=refresh)
    return prefix if ok else None


PUNKST_MIXED = "inconsistent MVT schema"   # punkst export-pmtiles: the tiles of a file do not list the same attributes
CELLS_LITE = "lite"                        # <name>.lite.tsv: a cells PMTiles read with cartoagent-lite (export_cells)
_PUNKST_REFUSED = set()                    # the cells files (str(ref)) punkst refused that way in this process


def _cells_table(ref, geo=None, bounds=None):
    """The points of a cells PMTiles as the table `punkst export-pmtiles` writes (x y and one column per attribute
    the file lists), read with cartoagent-lite's `pmtiles_read.molecule_table` (no outside program; punkst's own
    rule for what is inside the region file `geo` or the box `bounds`). topK is empty where a cell has no cluster
    (no topK attribute, or a text such as NA)."""
    import tempfile
    t = _lite.load("pmtiles_read", needs=("molecule_table", "open_archive", "TilesError"))
    with tempfile.TemporaryDirectory(prefix="cartoagent-cells-") as tmp:
        out = Path(tmp) / "cells.tsv"
        try:
            arc = t.open_archive(https_src(ref))
            refuse_mlt(arc, "cells")
            t.molecule_table(arc, str(out), roi_file=None if geo is None else str(geo),
                             boxes=None if bounds is None else [tuple(float(v) for v in bounds)])
        except t.TilesError as e:
            raise tools.ToolFailure(f"reading the cells failed: {e}") from None
        df = read_tsv(out, dtype={"cell_id": str})
    if "topK" in df.columns:   # molecule_table writes -1 for a point without a label
        k = pd.to_numeric(df["topK"], errors="coerce")
        df["topK"] = k.where(k >= 0).astype("Int64")
    return df


def export_cells(ds, region, ref, name, refresh=False, bounds=None):
    """export_pmtiles for a cells PMTiles (one point per cell: cell_id, topK), with a second way to read it. The
    cells files cartloader writes since 2026-12 leave out every attribute a cell has no value for (topK of a cell
    without a cluster, the per-factor columns), so their tiles list different attributes and `punkst
    export-pmtiles` stops with 'inconsistent MVT schema'. Such a file is then read with cartoagent-lite
    (_cells_table) and cached as <name>.lite.tsv (no .index), said once per file in the log; a cached copy is used
    before punkst is tried again, and punkst is tried once per file in a process (_PUNKST_REFUSED), not once per
    region. A refresh that punkst can export removes the cached copy, so that it is not read in place of the new
    export afterwards. Returns the prefix whose .tsv holds x, y, cell_id and (where the file has it) topK, or None
    in a dry run."""
    lite_prefix = region.dir(ds) / f"{name}.{CELLS_LITE}"
    if str(ref) not in _PUNKST_REFUSED and (refresh or not _have(lite_prefix, (".tsv",))):
        try:
            p = export_pmtiles(ds, region, ref, name=name, refresh=refresh, bounds=bounds)
            if p is not None:
                Path(f"{lite_prefix}.tsv").unlink(missing_ok=True)
            return p
        except tools.ToolFailure as e:
            if PUNKST_MIXED not in str(e):
                raise
        _PUNKST_REFUSED.add(str(ref))
        log.warning("%s: punkst export-pmtiles cannot export it (its tiles do not list the same attributes); "
                    "reading it with cartoagent-lite instead", ref)
    geo = region.geojson(ds) if bounds is None else None
    _cached_table(lambda: _cells_table(ref, geo, bounds), lite_prefix, refresh=refresh)
    return lite_prefix


def export_genes_all(ds, region=None, bbox=None, refresh=False, decode_ids=None):
    """Cached `punkst export-pmtiles` of the Sample's genes_all.pmtiles over a Region (default: the one
    `regions(None, bbox)` gives, i.e. the bbox or the whole Sample) -> prefix (<prefix>.tsv/.index), the same
    export `load_molecules` reads; None in dry-run. UserFixableError when the Catalog has no genes_all.
    Runs the cached molecule check first (check_genes_all): exit 4 when genes_all keeps less than half of the
    gene-bin molecules. With `decode_ids` (the decode Layers the caller reads, e.g. a punkst --result-set), the
    export itself is then measured (check_export_labels: exit 4 when less than half of its molecules carry a
    label of one of them). Both unless CARTOAGENT_ALLOW_INCOMPLETE_GENES_ALL=1."""
    gall = ds.genes_pmtiles()
    if gall is None:
        raise UserFixableError(f"{ds.name}/{ds.sample}: the Catalog references no genes_all.pmtiles")
    check_genes_all(ds)
    if region is None:
        (region,) = regions(None, bbox)
    prefix = export_pmtiles(ds, region, gall, name="genes_all", refresh=refresh)
    if prefix is not None and decode_ids:
        check_export_labels(ds, f"{prefix}.tsv", export_label_shares(prefix, decode_ids))
    return prefix


# ---------------------------------------------------------------- genes_all completeness

GENES_ALL_WARN = _rc.GENES_ALL_WARN   # kept fraction below 0.95: a warning (provenance, --json 'genes_all_kept')
GENES_ALL_FAIL = _rc.GENES_ALL_FAIL   # kept fraction below 0.50: exit 4 unless ALLOW_INCOMPLETE_ENV=1
ALLOW_INCOMPLETE_ENV = "CARTOAGENT_ALLOW_INCOMPLETE_GENES_ALL"
CHECK_ZOOM = 18             # the box is one tile at this zoom (the genes_bin<N> files' max zoom)
CHECK_TILE_UM = 2.0 * PMT_BOUND / 2 ** CHECK_ZOOM   # 152.87 µm
CHECK_MIN_MOLECULES = 100   # a probe tile with fewer molecules (genes_all + first gene bin) is glass: try the next
CHECK_FILE = "genes_all_check.json"
CHECK_KEY = "genes_all_check"   # cache folder of the check's tile exports
CHECK_VERSION = 2           # bump when the cached record changes shape (older records are measured again)
CHECK_PARALLEL = 4          # tile exports run at once by the check (a 50-bin Catalog has 51)
CHECK_RETRIES = 2           # extra attempts of a failed tile export (remote reads fail now and then)
LABEL_MIN_UNLABELLED = _rc.LABEL_MIN_UNLABELLED   # fewer unlabelled molecules than this: never flagged (10)
PMTILES_MAGIC = b"PMTiles"
_UNCHECKED_WARN = ("offline", "empty", "tool_failed")   # reasons a check could not run that deserve a warning
PUNKST_DROP = _rc.PUNKST_DROP   # why a label column can come back empty (a punkst older than v0.1.5)


def z18_tile_box(x, y):
    """(x0, x1, y0, y1) µm of the zoom-18 PMTiles tile that holds the point (x, y)."""
    import math
    t = CHECK_TILE_UM
    tx, ty = math.floor((x + PMT_BOUND) / t), math.floor((PMT_BOUND - y) / t)
    x0, y1 = tx * t - PMT_BOUND, PMT_BOUND - ty * t
    return (round(x0, 3), round(x0 + t, 3), round(y1 - t, 3), round(y1, 3))


def parse_box(text):
    """'x0,x1,y0,y1' (µm) -> (x0, x1, y0, y1) floats; UserFixableError when malformed or empty."""
    try:
        v = tuple(float(s) for s in str(text).split(","))
    except ValueError:
        v = ()
    if len(v) != 4 or not (v[0] < v[1] and v[2] < v[3]):
        raise UserFixableError(f"--box {text!r}: expected x0,x1,y0,y1 in µm with x0 < x1 and y0 < y1")
    return v


def _box_tag(box):
    return "x{:.2f}_{:.2f}_y{:.2f}_{:.2f}".format(*box)


def _probe_boxes(ds):
    """Zoom-18 tiles to try for the default check: the one at the Sample's bbox centre, then tiles a quarter of the
    width / height away from it (the centre can be glass)."""
    try:
        xmin, ymin, xmax, ymax = ds.bbox()
    except UserFixableError as e:
        raise UserFixableError(f"{e}; pass an explicit box (--box x0,x1,y0,y1)") from e
    cx, cy, w, h = (xmin + xmax) / 2, (ymin + ymax) / 2, xmax - xmin, ymax - ymin
    out = []
    for fx, fy in ((0, 0), (-.25, 0), (.25, 0), (0, -.25), (0, .25), (-.25, -.25), (.25, .25), (-.25, .25),
                   (.25, -.25)):
        b = z18_tile_box(cx + fx * w, cy + fy * h)
        if b not in out:
            out.append(b)
    return out


def _gene_bin_files(ds):
    """{bin number: path or URL} of every genes_bin<N>.pmtiles the Catalog lists ({} when none)."""
    fn = getattr(ds, "_gene_bin_refs", None)
    return dict(sorted(fn().items())) if callable(fn) else {}


def _check_cache_file(ds):
    return cache_root() / dataset_key(ds) / CHECK_FILE


def _read_check_cache(ds):
    p = _check_cache_file(ds)
    try:
        return json.loads(p.read_text()) if p.exists() else {}
    except (OSError, ValueError):
        return {}


def _write_check_cache(ds, tag, rec):
    if tools.is_dry_run():
        return
    p = _check_cache_file(ds)
    p.parent.mkdir(parents=True, exist_ok=True)
    allrec = _read_check_cache(ds)
    allrec[tag] = rec
    write_text_atomic(p, json.dumps(tools.json_safe(allrec), indent=1) + "\n")


_export_sum = _rc.export_sum     # (molecule count, {decode id: labelled count}) of one export file
label_shares = _rc.label_shares  # {decode id: (labelled molecules, molecules)} of a table read with read_table


def export_label_shares(prefix, decode_ids):
    """label_shares of a cached export file (<prefix>.tsv), read once per file version and kept next to it in
    <prefix>.labels.json (exports of a whole Sample are large)."""
    path, side = Path(f"{prefix}.tsv"), Path(f"{prefix}.labels.json")
    st = path.stat()
    stamp = [st.st_size, st.st_mtime_ns]
    try:
        cached = json.loads(side.read_text()) if side.exists() else {}
    except (OSError, ValueError):
        cached = {}
    have = cached.get("shares", {}) if cached.get("stamp") == stamp else {}
    need = [i for i in decode_ids if i not in have]
    if need:
        tot, lab = _export_sum(prefix, need)
        have.update({i: [lab[i], tot] for i in lab})
        if not tools.is_dry_run():
            write_text_atomic(side, json.dumps({"stamp": stamp, "shares": have}) + "\n")
    return {i: tuple(have[i]) for i in decode_ids if i in have}


def check_export_labels(ds, source, shares, enforce=True):
    """Act on the decode-label shares of one export that is read for decode Layers (label_shares /
    export_label_shares: {decode id: (labelled, molecules)}). Raw PMTiles tiles are labelled on about 99.9% of
    their molecules, so a low share means a punkst older than v0.1.5 read them (PUNKST_DROP). Below
    GENES_ALL_WARN: a warning; with enforce, below GENES_ALL_FAIL: UserFixableError (exit 4) unless
    CARTOAGENT_ALLOW_INCOMPLETE_GENES_ALL=1. Exports with fewer than LABEL_MIN_UNLABELLED unlabelled molecules
    are never flagged. Returns {decode id: labelled share (None for an empty export)}."""
    out, low, bad = _rc.label_check(shares)
    if not low:
        return out
    name = f"{ds.name}/{ds.sample}"
    lst = ", ".join(f"{i} {f:.1%}" for i, f in low.items())
    allow = _allow_incomplete()
    if enforce and bad and not allow:
        raise UserFixableError(
            f"{name}: most molecules read from {Path(str(source)).name} have no decode label (labelled: {lst}; "
            f"{source}). Molecule counts are complete; the labels are lost on export: {PUNKST_DROP} "
            f"(scripts/build-tools.sh punkst, or CARTOAGENT_PUNKST). To read them anyway, set "
            f"{ALLOW_INCOMPLETE_ENV}=1 and say in the report that the labels are partial.")
    log.warning("%s: only %s of the molecules in %s carry a decode label (expected about 99.9%%; %s)%s", name, lst,
                source, PUNKST_DROP, f"; used anyway ({ALLOW_INCOMPLETE_ENV}=1)" if allow and bad else "")
    return out


def _not_pmtiles(ref):
    """True for a local file that is not a PMTiles archive (no 'PMTiles' magic bytes; e.g. a test placeholder)."""
    if is_remote(str(ref)):
        return False
    try:
        with open(ref, "rb") as fh:
            return fh.read(len(PMTILES_MAGIC)) != PMTILES_MAGIC
    except OSError:
        return True


def _export_box(ds, refs, box, refresh):
    """{name: prefix or None (dry-run)} of `punkst export-pmtiles` (archive max zoom) of each archive over one box,
    at most CHECK_PARALLEL at once, each retried CHECK_RETRIES times when the tool fails (remote reads fail now and
    then); cached under <dataset key>/<sample>/genes_all_check/. ToolFailure when an export still fails."""
    import time
    from concurrent.futures import ThreadPoolExecutor
    from cartoagent.errors import ToolFailure
    reg = Region(CHECK_KEY)
    reg.key = CHECK_KEY
    tag = _box_tag(box)
    bounds = (box[0], box[2], box[1], box[3])

    def one(item):
        name, ref = item
        for attempt in range(CHECK_RETRIES + 1):
            try:
                return name, export_pmtiles(ds, reg, ref, name=f"{tag}.{name}", refresh=refresh, bounds=bounds)
            except ToolFailure as e:
                if attempt == CHECK_RETRIES:
                    raise
                log.info("genes_all check: export of %s failed (%s); retrying", name, str(e).splitlines()[0])
                time.sleep(1 + attempt)

    items = list(refs.items())
    if not items:
        return {}
    with ThreadPoolExecutor(max(1, min(CHECK_PARALLEL, tools.threads(), len(items)))) as ex:
        return dict(ex.map(one, items))


def genes_all_completeness(ds, box=None, refresh=False):
    """Compare genes_all.pmtiles with the genes_bin<N>.pmtiles over one small box: `punkst export-pmtiles` (each
    archive at its max zoom) of genes_all and of every gene bin, then
      kept           = molecules (sum of `count`) from genes_all / molecules from all gene bins;
      decode_labelled = per decode id, the share of genes_all's molecules with a label (<decode_id>_K1 non-empty);
      decode_labelled_gene_bins = the same over the gene bins;
      decode_kept    = per decode id, molecules genes_all labels / molecules the bins label (for reference).
    Default box: one zoom-18 tile (152.87 µm) at the Sample's bbox centre, or the next of a few tiles around it when
    the centre holds fewer than CHECK_MIN_MOLECULES molecules (glass). box: (x0, x1, y0, y1) µm. Raises ToolFailure
    when an export still fails after CHECK_RETRIES retries (check_genes_all turns that into 'unchecked').

    What was measured (2026-11-04, CartoStore Catalogs). The 2026-10 cross-platform benchmark read the zoom-18
    tiles of genes_all directly and found only 0.5% (Visium HD probe fresh frozen), 0.8% (Salus-STS) and 81%
    (Xenium Prime 5K) of the gene-bin transcripts. cartloader's tippecanoe run extends genes_all to zoom 19 on dense
    Catalogs (the gene bins stop at 18), so its zoom-18 tiles are thinned (Salus centre tile: 1.9%); the max-zoom
    export that cartoagent reads keeps every molecule (kept 1.000 on every Catalog checked).
    Decode labels: the genes_all tiles carry them (Salus zoom-19 tile 262221,262067: t18-f12-p18-a6_K1 is an
    integer on 152,853 of 152,856 features, the string 'NA' on 3). But `punkst export-pmtiles` older than v0.1.5
    (the numbers below are from such a punkst) writes a decode
    column empty for every molecule of a tile when that tile mixes integer and 'NA' values in it (PUNKST_DROP;
    raw tiles were decoded with `pmtiles tile` and a protobuf reader). So the punkst export of that tile (152,829
    rows) has no label at all, and of the four zoom-19 sub-tiles of the Xenium Prime check tile only the one
    without an 'NA' is exported with t12 labels (decode_kept 0.26; cartloader_K1 has an 'NA' in all four: 0.0).
    The gene bins have the same columns and the same problem: a 20 µm box exported from a Salus genes_bin1 has no
    label on 222 rows while the raw tile is labelled on 10,645 of 10,650 features. Neither source is complete;
    which tiles lose a column depends on the tile, so one check tile cannot vouch for a region: every export read
    for a decode Layer is measured itself (check_export_labels). Visium HD, Xenium V1, CosMx and the bull2024
    kidney Catalogs were labelled in the tiles checked. 'decode_in_gene_bins' lists the decode ids with a column
    in every gene bin.

    Returns a JSON-able dict: kept, decode_labelled, decode_labelled_gene_bins and decode_kept (None when not
    measurable; then 'reason' and 'unchecked'), genes_all_count, gene_bins_count, n_gene_bins, box, tile_zoom,
    decode_genes_all / decode_gene_bins (labelled counts); cached per Dataset key in the Extract cache
    (<cache>/extracts/<dataset key>/genes_all_check.json, one entry per box; refresh=True measures again)."""
    gall = ds.genes_pmtiles()
    if gall is None:
        raise UserFixableError(f"{ds.name}/{ds.sample}: the Catalog references no genes_all.pmtiles")
    tag = "default" if box is None else _box_tag(box)
    base = {"version": CHECK_VERSION, "kept": None, "decode_kept": {}, "decode_labelled": {},
            "decode_labelled_gene_bins": {}, "genes_all": str(gall),
            "box": list(box) if box is not None else None, "tile_zoom": CHECK_ZOOM}
    if not refresh:
        hit = _read_check_cache(ds).get(tag)
        if hit is not None and hit.get("version") == CHECK_VERSION:
            return dict(hit, cached=True)
    bins = _gene_bin_files(ds)
    if not bins:
        return dict(base, reason="the Catalog lists no genes_bin<N>.pmtiles to compare with", unchecked="no_bins")
    if _not_pmtiles(gall) or any(_not_pmtiles(r) for r in bins.values()):
        return dict(base, reason="a local genes PMTiles file is not a PMTiles archive", unchecked="not_pmtiles")
    if offline() and (is_remote(str(gall)) or any(is_remote(str(r)) for r in bins.values())):
        return dict(base, reason="CARTOAGENT_OFFLINE is set and the check is not cached", unchecked="offline")
    names = {f"genes_bin{b}": r for b, r in bins.items()}
    first = next(iter(names))
    best = None
    for b in ([tuple(box)] if box is not None else _probe_boxes(ds)):
        probe = _export_box(ds, {"genes_all": gall, first: names[first]}, b, refresh)
        if any(p is None for p in probe.values()):   # dry-run: commands printed, nothing measured
            return dict(base, box=list(b), reason="dry run", unchecked="dry_run")
        n = _export_sum(probe["genes_all"])[0] + _export_sum(probe[first])[0]
        if best is None or n > best[1]:
            best = (b, n, probe)
        if box is not None or n >= CHECK_MIN_MOLECULES:
            break
    b, _, probe = best
    prefixes = dict(probe, **_export_box(ds, {k: r for k, r in names.items() if k != first}, b, refresh))
    n_all, dec_all = _export_sum(prefixes["genes_all"])
    n_bins, dec_bins, in_every = 0.0, {}, None
    for k in names:
        c, d = _export_sum(prefixes[k])
        n_bins += c
        for i, v in d.items():
            dec_bins[i] = dec_bins.get(i, 0.0) + v
        in_every = set(d) if in_every is None else in_every & set(d)
    def share(a, b):
        return round(a / b, 6) if b > 0 else None

    rec = dict(base, box=list(b), genes_all_count=n_all, gene_bins_count=n_bins, n_gene_bins=len(names),
               kept=share(n_all, n_bins),
               decode_labelled={i: share(v, n_all) for i, v in dec_all.items()},
               decode_labelled_gene_bins={i: share(v, n_bins) for i, v in dec_bins.items()},
               decode_kept={i: share(dec_all.get(i, 0.0), v) for i, v in dec_bins.items()},
               decode_genes_all=dec_all, decode_gene_bins=dec_bins, decode_in_gene_bins=sorted(in_every or ()))
    if n_bins <= 0:
        rec.update(reason="no molecule in the box (glass?); pass --box over tissue", unchecked="empty")
    _write_check_cache(ds, tag, rec)
    log.info("genes_all check %s/%s: kept %s of %d gene-bin molecules in tile x %.1f..%.1f y %.1f..%.1f",
             ds.name, ds.sample, "?" if rec["kept"] is None else f"{rec['kept']:.1%}", int(n_bins), *b)
    return rec


def _allow_incomplete():
    return os.environ.get(ALLOW_INCOMPLETE_ENV, "") not in ("", "0")


def _set(obj, name, value):
    try:
        setattr(obj, name, value)
    except AttributeError:   # e.g. an object with __slots__: the check then runs from the disk cache next time
        pass


def check_genes_all(ds, decode_ids=None, enforce=True, refresh=False, warn=True):
    """Run the cached genes_all check (genes_all_completeness, default box) once per Dataset object and act on it.
    Molecules (kept) below GENES_ALL_WARN, and the check tile's labelled share of any decode id (decode_labelled)
    below it: a warning, once per Dataset object; the record goes to session_genes_all_kept() (provenance, --json
    'genes_all_kept'). With enforce, kept below GENES_ALL_FAIL raises UserFixableError (exit 4) unless
    CARTOAGENT_ALLOW_INCOMPLETE_GENES_ALL=1; so does decode_labelled below it for a decode id in `decode_ids`. Pass
    decode_ids only when the caller has no export of its own to measure (e.g. punkst reads the archive directly):
    the check tile says nothing about other tiles, and a caller that has the export runs check_export_labels on it.
    A check that cannot run because a tool export keeps failing is recorded as unchecked ('tool_failed') with a
    warning instead of failing the caller (`info --check-genes-all` reports the failure itself).
    warn=False: only measure (a caller deciding between genes_all and the gene bins). Returns the record (kept
    None when it could not be measured)."""
    from cartoagent.errors import ToolFailure
    rec = getattr(ds, "_genes_all_check", None)
    if rec is None or refresh:
        try:
            rec = genes_all_completeness(ds, refresh=refresh)
        except ToolFailure as e:   # not cached on disk: measured again by the next command
            rec = {"version": CHECK_VERSION, "kept": None, "decode_kept": {}, "decode_labelled": {},
                   "decode_labelled_gene_bins": {}, "box": None, "unchecked": "tool_failed",
                   "reason": f"a punkst export of the check failed ({str(e).splitlines()[0]})"}
        _set(ds, "_genes_all_check", rec)
    if not warn:
        return rec
    warned = getattr(ds, "_genes_all_warned", set())
    kept, dl = rec.get("kept"), rec.get("decode_labelled") or {}
    if kept is None:
        if rec.get("unchecked") in _UNCHECKED_WARN and "unchecked" not in warned:
            log.warning("%s/%s: genes_all.pmtiles completeness not checked (%s)", ds.name, ds.sample, rec["reason"])
            _set(ds, "_genes_all_warned", warned | {"unchecked"})
        return rec
    where = "x {:.1f}..{:.1f}, y {:.1f}..{:.1f} µm".format(*rec["box"])
    name = f"{ds.name}/{ds.sample}"
    allow = _allow_incomplete()
    bad_dec = {i: f for i, f in dl.items() if f is not None and f < GENES_ALL_FAIL and i in set(decode_ids or ())}
    if enforce and not allow and kept < GENES_ALL_FAIL:
        raise UserFixableError(
            f"{name}: genes_all.pmtiles keeps only {kept:.1%} of the molecules the genes_bin<N>.pmtiles hold "
            f"(zoom-18 tile {where}; `cartoagent info --check-genes-all`), so counts read from it would be about "
            f"{kept:.1%} of the truth. Restrict the command to a few genes (--genes / -g, at most {MAX_GENE_BINS} "
            f"gene bins): those read the genes_bin<N>.pmtiles. To use genes_all anyway, set "
            f"{ALLOW_INCOMPLETE_ENV}=1.")
    if enforce and not allow and bad_dec:
        lst = ", ".join(f"{i} {f:.1%}" for i, f in bad_dec.items())
        raise UserFixableError(
            f"{name}: in the check tile ({where}; `cartoagent info --check-genes-all`) most genes_all molecules have "
            f"no decode label ({lst} labelled). Molecule counts are complete; the labels are lost on export: "
            f"{PUNKST_DROP} (scripts/build-tools.sh punkst, or CARTOAGENT_PUNKST). To use them anyway, set "
            f"{ALLOW_INCOMPLETE_ENV}=1 and say in the report that the labels are partial.")
    msgs = []
    if kept < GENES_ALL_WARN and "kept" not in warned:
        msgs.append(f"genes_all.pmtiles keeps only {kept:.1%} of the gene-bin molecules (genes_all_kept={kept:.4f})")
        warned = warned | {"kept"}
    low = {i: f for i, f in dl.items() if f is not None and f < GENES_ALL_WARN and i not in warned}
    if low:
        msgs.append("exported decode labels cover only " + ", ".join(f"{i} {f:.1%}" for i, f in low.items())
                    + f" of its molecules ({PUNKST_DROP}; every decode read is measured itself)")
        warned = warned | set(low)
    if msgs:
        log.warning("%s: %s (check tile %s)%s", name, "; ".join(msgs), where,
                    f"; used anyway ({ALLOW_INCOMPLETE_ENV}=1)" if allow else "")
        _set(ds, "_genes_all_warned", warned)
    return rec


def session_genes_all_kept():
    """{'<dataset name>/<sample>': {kept, decode_kept, genes_all_count, gene_bins_count, box[, reason]}} of the
    Datasets opened in this command whose genes_all was checked ({} when none): for provenance and the --json
    payload ('genes_all_kept')."""
    import sys
    dsmod = sys.modules.get("cartoagent.dataset")
    opened = (getattr(dsmod, "_SESSION", None) or {}).get("opened", []) if dsmod is not None else []
    out = {}
    for ds in opened:
        rec = getattr(ds, "_genes_all_check", None)
        if rec is not None:
            out[f"{ds.name}/{ds.sample}"] = {k: rec[k] for k in ("kept", "decode_labelled", "decode_kept",
                                                                 "genes_all_count", "gene_bins_count", "box",
                                                                 "reason", "unchecked") if k in rec}
    return out


def _layer_objs(ds, layers):
    """Layers from ids/Layer objects; None or [] -> [] (no default-model substitution here)."""
    if layers is None or (not isinstance(layers, str) and len(layers) == 0) or layers == "":
        return []
    return laymod.resolve_many(ds, layers)


def _base_pmtiles(ds, region, genes, refresh, decode_ids=()):
    """[(prefix, gene subset or None)] of genes PMTiles exports for this region.

    Gene bins (genes_bin<N>.pmtiles) when genes are given and fit in at most MAX_GENE_BINS listed bins, and either
    the region is the whole Sample (no genes_all export cached) or, in the check tile, genes_all is short of
    molecules (kept below GENES_ALL_WARN) or labels a requested decode id less often than the gene bins do (and
    the bins carry that decode column). The gene bins are not a complete source of decode labels either
    (PUNKST_DROP): _load_region measures whichever export it reads (check_export_labels). Their coordinates are on
    the zoom-18 grid, genes_all's on zoom 19 for dense Catalogs: molecule_key(zoom=...) must follow the source.
    Otherwise genes_all, after check_genes_all (exit 4 when it keeps too few molecules)."""
    gall = ds.genes_pmtiles()
    if gall is None:
        raise UserFixableError(f"{ds.name}/{ds.sample}: the Catalog references no genes_all.pmtiles")
    try:
        files = ds.genes_pmtiles(genes) if genes else None
    except UserFixableError:   # no gene-bin table: genes_all is the only source
        files = None
    use_bins = bool(files) and gall not in files
    if use_bins and (region.roi is not None or _have(region.dir(ds) / "genes_all")):
        rec = check_genes_all(ds, enforce=False, warn=False)
        dl, db = rec.get("decode_labelled") or {}, rec.get("decode_labelled_gene_bins") or {}
        short = rec.get("kept") is not None and rec["kept"] < GENES_ALL_WARN
        unlabelled = [i for i in decode_ids if dl.get(i) is not None and dl[i] < GENES_ALL_WARN
                      and db.get(i) is not None and db[i] > dl[i]]
        use_bins = (short or bool(unlabelled)) and set(decode_ids) <= set(rec.get("decode_in_gene_bins") or ())
        if use_bins:
            why = (f"keeps {rec['kept']:.1%} of the molecules" if short else
                   "labels " + ", ".join(f"{i} on {dl[i]:.1%} (gene bins {db[i]:.1%})" for i in unlabelled))
            log.warning("%s/%s: in the check tile genes_all.pmtiles %s; reading %d genes_bin file(s) for %d gene(s) "
                        "instead (zoom-18 coordinates; their decode labels are measured too)",
                        ds.name, ds.sample, why, len(files), len(genes))
    if use_bins:
        return [(export_pmtiles(ds, region, ref, refresh=refresh), gs) for ref, gs in files.items()]
    return [(export_genes_all(ds, region, refresh=refresh), None)]


# ---------------------------------------------------------------- the fic route (local FICTURE2 output, ADR 0010)

def _check_source(source):
    if source not in SOURCES:
        raise UserFixableError(f"unknown molecule source '{source}' ({', '.join(SOURCES)}): 'pmtiles' reads the "
                               "Catalog's genes PMTiles, 'fic' a local Run directory's FICTURE2 output "
                               "(docs/adr/0010), 'auto' fic when it is available")


def _fic_off(ds):
    """Why this Dataset has no fic route at all (text), or None when it has one (ds.access['fic'])."""
    a = getattr(ds, "access", None) or {}
    if a.get("fic"):
        return None
    if a.get("lambda"):
        return "AWS Lambda reads Catalogs only (FICTURE2 output is read only by the command line)"
    mode = a.get("mode", "remote")
    if mode == "remote":
        return ("the Dataset is a remote Catalog (in a public bucket); FICTURE2 output is read only from a Run directory on "
                "this machine (-d <run dir>)")
    if mode == "local-catalog":
        return ("the Dataset is a Catalog on this machine (local-catalog) with no FICTURE2 output beside it; pass "
                "-d <run dir> (the folder holding fic/ and cartl/)")
    return (f"Sample {getattr(ds, 'sample', '?')} has no FICTURE2 output (fic/samples/<sample>/ficture.params.json) "
            f"in the Run directory {getattr(ds, 'run_root', None)}")


def _local_only(ds, ly):
    """True for a Layer that exists only in the Run directory's fic/ (a further decode '<m>-<decode>', or a model
    the Catalog lacks): no genes PMTiles column carries it."""
    try:
        return bool(ds.entry(ly.model).get("local_only"))
    except (UserFixableError, AttributeError):
        return False


def fic_unavailable(ds, layers=None):
    """None when the fic route can build the molecule table for these Layers, else why not (text): no fic route
    (Access mode, Lambda), no `<s>.tiled.tsv/.index`, no `.bin`/`.index` for a decode Layer, an unreadable or 3D
    decode. Checks only (nothing is recorded for provenance). Ported from the earlier analysis code fic_available."""
    off = _fic_off(ds)
    if off:
        return off
    decodes = [ly for ly in _layer_objs(ds, layers) if ly.kind == "decode"]
    if ds.tiled_prefix(record=False) is None:
        return f"no {ds.fic_sample}.tiled.tsv + .index in {ds.fic.sdir}"
    missing, bad = [], []
    for ly in decodes:
        p = ds.pixel_decode(ly.model, record=False)
        if p is None:
            missing.append(ly.id)
            continue
        try:
            info = ficmod.index_info(p)
        except UserFixableError as e:
            bad.append(f"{ly.id}: {e}")
            continue
        if info["three_d"]:
            bad.append(f"{ly.id}: {p}.bin is a 3D decode (not supported)")
    if missing:
        return f"no local .bin + .index decode for {', '.join(missing)} in {ds.fic.sdir}"
    if bad:
        return "; ".join(bad)
    return None


def fic_available(ds, layers=None):
    """True when the fic route can build the molecule table for these Layers (fic_unavailable is None)."""
    return fic_unavailable(ds, layers) is None


def choose_source(ds, layers=None, source="auto"):
    """The concrete Route ('fic' or 'pmtiles') for reading these Layers (ids or Layer objects; None or []: molecules
    only). 'auto': fic when available (fic_unavailable), else pmtiles. An explicit 'fic' that cannot be met, and a
    local-only Layer (a further decode of a Run directory) on the pmtiles route, exit 4 saying why. Callers record
    this value (provenance, cache names of derived tables), never 'auto'. Ported from the earlier analysis code
    choose_source."""
    _check_source(source)
    lays = _layer_objs(ds, layers)
    decodes = [ly for ly in lays if ly.kind == "decode"]
    why = fic_unavailable(ds, decodes) if source != "pmtiles" else None
    if source == "auto":
        route = "fic" if why is None else "pmtiles"
    elif source == "fic" and why:
        raise UserFixableError(f"source 'fic' is not available: {why}. Use --source pmtiles (or auto)")
    else:
        route = source
    local = [ly.id for ly in decodes if _local_only(ds, ly)]
    if route == "pmtiles" and local:
        why = why if why is not None else fic_unavailable(ds, decodes)
        raise UserFixableError(
            f"layer(s) {', '.join(local)} exist only in the local FICTURE2 output (no genes PMTiles column): they "
            "are read from the FICTURE2 output" + (f", which is not available: {why}" if why
                                                    else "; use --source fic or auto"))
    return route


def fic_cache_name(decode_ids, pixel_res=None):
    """Cache file stem of a merged fic-route table: 'fic.<id1>.<id2>..' (+ '.res0.01' with a pixel-resolution
    override); 'fic.tiled' without decodes."""
    ids = [safe_name(i) for i in decode_ids]
    name = "fic." + (".".join(ids) if ids else "tiled")
    return name + (f".res{pixel_res:g}" if pixel_res else "")


def _tileop_extract(ds, region, in_prefix, name, binary, refresh=False):
    """`punkst tile-op --extract-region-geojson` of a Run directory's tiled molecules (or, binary, of a decode .bin)
    over an ROI -> cached <dir>/<name>.{tsv|bin}+.index; the whole Sample: the input prefix itself. None in
    dry-run. Ported from the earlier analysis code _tileop_extract."""
    if region.roi is None:
        return Path(in_prefix)
    prefix = region.dir(ds) / name
    ext = ".bin" if binary else ".tsv"

    def cmd(out):
        c = ["punkst", "tile-op", "--in", in_prefix, "--extract-region-geojson", region.geojson(ds), "--out", out]
        return c + (["--binary"] if binary else [])

    return prefix if _cached_run(cmd, prefix, exts=(ext, ".index"), refresh=refresh, sources=[in_prefix]) else None


def _base_fic(ds, region, decodes, refresh):
    """(prefix of the annotated molecule TSV of a region, meta) on the fic route; prefix None in dry-run.
    Without decodes the tiled molecules themselves (an ROI extract, or the run's file for the whole Sample).
    meta: {route, tiled, decodes {decode id: prefix}, pixel_res_override}. Records the run files read
    (ds.tiled_prefix / ds.pixel_decode). Ported from the earlier analysis code _base_fic."""
    tiled = ds.tiled_prefix()
    if tiled is None:
        raise UserFixableError(f"{ds.name}/{ds.sample}: no molecule file {ds.fic_sample}.tiled.tsv in the FICTURE2 "
                               "output; use --source pmtiles")
    meta = {"route": "fic", "tiled": str(tiled), "decodes": {}, "pixel_res_override": None}
    q = _tileop_extract(ds, region, tiled, "fic.tiled", binary=False, refresh=refresh)
    if not decodes:
        return q, meta
    srcs = []
    for ly in decodes:
        pre = ds.pixel_decode(ly.model)
        if pre is None:
            raise UserFixableError(f"{ds.name}/{ds.sample}: no local .bin decode for {ly.id}")
        info = ficmod.index_info(pre)
        if info["three_d"]:
            raise UserFixableError(f"{pre}.bin is a 3D decode; FICTURE2 output is read for 2D decodes only (use "
                                   "--source pmtiles)")
        srcs.append((not info["single_molecule"], ly.decode_id, pre, info["mode"]))
        meta["decodes"][ly.decode_id] = str(pre)
    srcs.sort(key=lambda s: s[0])     # single-molecule (feature-bearing) decodes first: the main input (punkst rule)
    ex = [(_tileop_extract(ds, region, pre, f"fic.bin.{safe_name(did)}", binary=True, refresh=refresh), did)
          for _, did, pre, _ in srcs]
    # a raw-float single-molecule main input merged with pixel-mode decodes needs an explicit lattice: with punkst's
    # 0.001 µm fallback, molecules just above a pixel edge (float32 rounding) lose the pixel's label (~2.3% on
    # Visium HD). Molecules then take the label of the pixel holding them, floor(x / res). punkst allows the
    # override only for raw float coordinates (mode without 0x2 scaled / 0x4 integer).
    res = (PIXEL_RES_OVERRIDE if not srcs[0][0] and any(s[0] for s in srcs[1:]) and not srcs[0][3] & 0x6
           else None)
    meta["pixel_res_override"] = res
    if q is None or any(p is None for p, _ in ex):
        return None, meta   # dry-run
    ids = [d for _, d in ex]
    prefix = region.dir(ds) / fic_cache_name(ids, res)

    def cmd(out):
        c = ["punkst", "tile-op", "--in", ex[0][0], "--binary"]
        if len(ex) > 1:
            c += ["--merge-emb"] + [f"{p}.bin" for p, _ in ex[1:]] + ["--merge-keep-all"]
        c += ["--annotate-pts", q, "--icol-x", 0, "--icol-y", 1, "--icol-feature", 2,
              "--anno-keep-all", "--emb-prefix"] + ids
        if res:
            c += ["--pixel-res-override", res]
        return c + ["--out", out, "--threads", tools.threads()]

    return (prefix if _cached_run(cmd, prefix, refresh=refresh, sources=[tiled] + [pre for _, _, pre, _ in srcs])
            else None), meta


def _zero_tiny(df):
    """float32 subnormal P (< P_TINY) -> 0, as the PMTiles export writes them."""
    for c in df.columns:
        if str(c).endswith(("_P1", "_P2", "_P3")):
            v = df[c].to_numpy()
            if (v < P_TINY).any():
                df[c] = np.where(v < P_TINY, 0, v).astype(v.dtype)
    return df


def _index_rows(prefix):
    """Number of records of a punkst TSV index (`<prefix>.index`: the sum of its tile entries' n), or None when the
    file is not that layout (binary or feature-bearing indexes, other header sizes)."""
    p = Path(f"{prefix}.index")
    try:
        b = p.read_bytes()
    except OSError:
        return None
    if len(b) < INDEX_HEADER_BYTES or b[:8] != ficmod.INDEX_MAGIC:
        return None
    mode, = struct.unpack("<I", b[8:12])
    n_feat, = struct.unpack("<I", b[32:36])
    body = len(b) - INDEX_HEADER_BYTES
    if mode & (ficmod.MODE_BINARY | ficmod.MODE_SINGLE_MOLECULE) or n_feat or body % INDEX_ENTRY_BYTES:
        return None
    return sum(struct.unpack("<I", b[o + 16:o + 20])[0]
               for o in range(INDEX_HEADER_BYTES, len(b), INDEX_ENTRY_BYTES))


@functools.lru_cache(maxsize=16)
def _unit_counts_cached(tiled, features, stamp):
    rows = _index_rows(tiled)
    total = 0
    for ln in Path(features).read_text().splitlines():
        parts = ln.split("\t")
        if len(parts) < 2:
            continue
        try:
            total += float(parts[1])
        except ValueError:   # a header line
            continue
    return rows is not None and rows > 0 and rows == round(total)


def unit_counts(ds):
    """True when every tiled molecule of the Sample has count 1 (the records of its tiled index equal the summed
    counts of `<s>.tiled.features.tsv`); a single-molecule decode .bin (which carries no count) then gives every
    record count 1. False when that cannot be shown."""
    tiled = ds.tiled_prefix(record=False) if getattr(ds, "fic", None) is not None else None
    feats = ds.fic.features() if tiled is not None else None
    if tiled is None or feats is None:
        return False
    st = [Path(f).stat() for f in (f"{tiled}.index", feats)]
    return _unit_counts_cached(str(tiled), str(feats), tuple((s.st_size, s.st_mtime_ns) for s in st))


def _empty(cols):
    return pd.DataFrame({c: pd.Series(dtype="object") for c in cols})


# ---------------------------------------------------------------- joins

def _pmt_cell(x, y, zoom=PMT_ZOOM):
    """Integer PMTiles quantization cell of (x, y) (pmpoint build-point-pmtiles / tippecanoe, extent 4096) at the
    archive's max zoom (18: gene bins; 19: genes_all of dense Catalogs)."""
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    step = 2.0 * PMT_BOUND / 2 ** (int(zoom) + 12)
    return (np.floor((x + PMT_BOUND) / step + 0.5).astype(np.int64),
            np.floor((PMT_BOUND - y) / step + 0.5).astype(np.int64))


def molecule_key(x, y, gene, mode="pmtiles", zoom=PMT_ZOOM):
    """DataFrame (a, b, gene, occ) join key. mode 'pmtiles': quantization cell at `zoom`, the max zoom of the
    archive the exported coordinates came from (valid for raw and exported coordinates alike; keys made at
    different zooms do not agree); 'raw': (x, y) at 0.01 µm. occ numbers repeated keys."""
    if mode == "pmtiles":
        a, b = _pmt_cell(x, y, zoom)
    else:
        a = np.round(np.asarray(x, dtype=float) * 100).astype(np.int64)
        b = np.round(np.asarray(y, dtype=float) * 100).astype(np.int64)
    gene = np.asarray(gene)
    k = pd.DataFrame({"a": a, "b": b, "gene": gene if gene.dtype.kind in "iu" else gene.astype(object)})
    k["occ"] = k.groupby(["a", "b", "gene"], sort=False).cumcount()
    return k


def _sparse_labels(k):
    """True when fewer than LABEL_MIN_FRAC of a topK column's cells hold a cluster number. cartloader
    cells PMTiles leave topK '' / NA for (nearly) every cell; a few labelled cells near an ROI (within
    CELL_MARGIN) must not count as a labelled layer."""
    k = pd.to_numeric(pd.Series(k, dtype=object), errors="coerce")
    return len(k) > 0 and k.notna().mean() < LABEL_MIN_FRAC


def _boundary_label_lut(ds, cid, region, refresh):
    """(Series cell_id -> K (NaN without a cluster), source) from the boundaries PMTiles over a region."""
    t, _, src = polygon_labels(ds, cid, region, refresh)
    lut = pd.Series(t["K"].to_numpy(dtype=float), index=t["id"].astype(str))
    lut = lut[~lut.index.duplicated()]
    return lut.where(lut >= 0), src


def _fill_from_boundaries(ds, cid, region, cell_ids, k, refresh):
    """(K, source or None): when the cells PMTiles labels `k` (aligned with `cell_ids`) are sparse and the
    model has boundaries PMTiles, fill the cells without a label from the boundaries labels (cell_id join;
    a label the cells PMTiles do carry is kept). Otherwise `k` unchanged and None. Also returns the
    boundaries lookup (Series cell_id -> K, empty when not used)."""
    k = pd.to_numeric(pd.Series(np.asarray(k, dtype=object)), errors="coerce")
    if not _sparse_labels(k) or ds.boundaries_pmtiles(cid) is None:
        return k, pd.Series(dtype=float), None
    log.warning("%s: the cells PMTiles carry no cluster labels for %d of %d cells (topK empty); using the "
                "boundaries PMTiles labels (cell_id join)", cid, int(k.isna().sum()), len(k))
    lut, src = _boundary_label_lut(ds, cid, region, refresh)
    return k.fillna(pd.Series(np.asarray(cell_ids).astype(str)).map(lut)), lut, src


def _cell_label_table(ds, layer, region, refresh, route="pmtiles"):
    """(DataFrame cell_id K, source description) for a '-cell' layer: on the fic route the Run directory's
    cell_id/topK table (`<s>.<c>.leiden.tsv.gz`, ds.cell_clusters) when it has one; otherwise the cells PMTiles over
    the region + CELL_MARGIN; when those carry no labels (cartloader cells PMTiles have an empty topK), the
    boundaries PMTiles labels. The pmtiles route reads the Catalog only."""
    mid = layer.model
    table = ds.cell_clusters(mid) if route == "fic" else None
    if table is not None:
        df = read_tsv(fetch(table), dtype={"cell_id": str})
        kcol = "topK" if "topK" in df.columns else df.columns[-1]
        return pd.DataFrame({"cell_id": df["cell_id"], "K": df[kcol]}), str(table)
    ref = ds.cells_pmtiles(mid)
    if ref is None:
        raise UserFixableError(f"no cell labels for {mid} (the Catalog references no cells PMTiles)")
    bounds = region.bounds(CELL_MARGIN)
    name = f"{mid}-cells.box{int(CELL_MARGIN)}" if bounds else f"{mid}-cells"
    p = export_cells(ds, region, ref, name=name, refresh=refresh, bounds=bounds)
    if p is None:
        return pd.DataFrame({"cell_id": [], "K": []}), str(ref)
    df = read_tsv(f"{p}.tsv", dtype={"cell_id": str})
    k = df["topK"] if "topK" in df.columns else pd.Series(np.nan, index=df.index)
    k, lut, src = _fill_from_boundaries(ds, mid, region, df["cell_id"], k, refresh)
    # cells PMTiles rows first (attach_cell_layer keeps the first labelled row per cell), then every
    # boundaries polygon over the ROI (cells whose centroid lies beyond CELL_MARGIN)
    return pd.DataFrame({"cell_id": np.concatenate([df["cell_id"].astype(str).to_numpy(), lut.index.to_numpy()]),
                         "K": np.concatenate([k.to_numpy(dtype=float), lut.to_numpy(dtype=float)])}), str(src or ref)


def attach_cell_layer(df, ds, layer, region, refresh=False, route=None):
    """Add <layer>_K1/_P1 from the cell's own cluster (cell_id join). Returns join stats. route: the Route of the
    molecule table (default: df.attrs['route'], else 'pmtiles'); 'fic' reads the Run directory's cluster table."""
    route = route or df.attrs.get("route") or "pmtiles"
    lab, src = _cell_label_table(ds, layer, region, refresh, route)
    n = _comp.attach_cells(df, layer.id, lab)   # the join itself is cartoagent-lite's (composition.attach_cells)
    unresolved = n["unresolved_cells"]
    st = {"layer": layer.id, "how": "cell_id", "source": src, "n_molecules": n["n_molecules"],
          "in_cell": n["in_cell"], "labeled": n["labeled"], "unresolved_cells": unresolved}
    log.info("%s [%s]: %d/%d molecules in a cell, %d labeled (%.1f%%); %d in cells without a label",
             layer.id, region.name, st["in_cell"], len(df), st["labeled"],
             100 * st["labeled"] / max(len(df), 1), unresolved)
    if st["in_cell"] and not st["labeled"]:
        log.warning("%s [%s]: none of the %d molecules in cells got a cluster label (source %s)",
                    layer.id, region.name, st["in_cell"], src)
    return st


def cell_attach(ds, model, has_cell_ids=True):
    """How a '<model>-cell' layer reaches molecules: 'cell_id' (join on the molecule's cell id) or
    'polygon' (point in polygon on the boundaries PMTiles): always for square-bin models, and for cell
    models when the molecules carry no cell ids (segmentation-free platforms such as Visium HD)."""
    fam = ds.family(model)
    if fam != "square" and has_cell_ids:
        return "cell_id"
    if ds.boundaries_pmtiles(model) is None:
        if fam == "square":
            raise UserFixableError(f"square model {model}: no boundaries PMTiles in {ds.name}/{ds.sample}")
        return "cell_id"   # nothing to place molecules in; the cell_id join then labels nothing
    return "polygon"


OUTLINE_CACHE = "outlines"   # <model>-outlines.tsv: the outlines read with cartoagent-lite (read_cell_outlines);
                              # the <model>-boundaries.tsv tables pmpoint wrote before 2026-12-02 are not read


def read_cell_outlines(ref, box=None, roi=None):
    """The cell (or square) outlines of a boundaries PMTiles, read with cartoagent-lite's `pmtiles_read.cells` (no
    outside program), in the form of the table `pmpoint export-polygon --write-vertices` wrote: X Y (the mean of the
    vertices), Vertices (JSON [[x, y], ..], not closed, three decimals), the id column (`cell_id`, or `barcode` for
    SpaceRanger squares), topK ('' where a cell has no cluster). One row per outer ring: a cell stored as pieces
    that do not touch (a SpaceRanger cell with a lone 2 µm bin) gives one row per piece, largest first, with the
    same id; pmpoint left such cells out. Each cell is read once (the first copy of the tiles it is stored in).
    box: the cells whose bounding box meets it; roi (a shapely geometry): then only the cells with a piece that
    meets it. topK is taken as the file has it: a number (tippecanoe files of cells) or a text (boundaries), 'NA' or
    no attribute at all (a file punkst wrote) for a cell without a cluster; read_polygons makes all of them K, -1
    without a cluster. A failed read is a ToolFailure (exit 5); a file of MLT tiles a UserFixableError
    (refuse_mlt)."""
    import shapely
    t = _lite.load("pmtiles_read", needs=("cells", "open_archive", "TilesError", "CELL_ID_FIELDS"))
    try:
        arc = t.open_archive(https_src(ref))
        refuse_mlt(arc, "cell outlines")
        field = next((f for f in t.CELL_ID_FIELDS if f in arc.fields()), t.CELL_ID_FIELDS[0])
        found = list(t.cells(arc, box=None if box is None else tuple(float(v) for v in box)))
    except t.TilesError as e:
        raise tools.ToolFailure(f"reading the cell outlines failed: {e}") from None
    if roi is not None:
        shapely.prepare(roi)
    rows = []
    for c in found:
        parts = [np.round(np.asarray(r, dtype=float)[:-1], 3) for r in c["parts"]]
        if roi is not None and not any(roi.intersects(shapely.Polygon(r)) for r in parts if len(r) >= 3):
            continue
        k = c["attrs"].get("topK")
        for r in parts:
            rows.append({"X": round(float(r[:, 0].mean()), 3), "Y": round(float(r[:, 1].mean()), 3),
                         "Vertices": json.dumps(r.tolist(), separators=(",", ":")), field: str(c["id"]),
                         "topK": "" if k is None else k})
    return pd.DataFrame(rows, columns=["X", "Y", "Vertices", field, "topK"])


def _export_boundaries(ds, region, cid, refresh=False):
    """The outlines of a model's boundaries PMTiles that meet the region (the whole Sample without an ROI), read with
    cartoagent-lite (read_cell_outlines) -> cached <dir>/<cid>-outlines.tsv; its prefix, or None in a dry run."""
    ref = ds.boundaries_pmtiles(cid)
    if ref is None:
        raise UserFixableError(f"no boundaries PMTiles for {cid} in {ds.name}/{ds.sample}")
    prefix = region.dir(ds) / f"{cid}-{OUTLINE_CACHE}"
    if tools.is_dry_run():
        tools.plan(f"read the cell outlines of {https_src(ref)} (cartoagent-lite pmtiles_read.cells, no outside "
                   "program)")
        return None
    if region.roi is None:
        log.info("%s: whole-sample outline read (once, then cached)", cid)

    def make():
        require_online(ref)
        if region.roi is None:
            return read_cell_outlines(ref)
        return read_cell_outlines(ref, box=region.bounds(), roi=region.roi.geom)

    _cached_table(make, prefix, refresh=refresh)
    return prefix


def polygon_id_col(columns):
    """Id column of an export-polygon table: cell_id (cells), barcode (SpaceRanger squares), else the
    first column that is not geometry or label."""
    cols = list(columns)
    for c in ("cell_id", "barcode"):
        if c in cols:
            return c
    rest = [c for c in cols if c not in POLY_COLS and not str(c).startswith("Unnamed")]
    if not rest:
        raise UserFixableError(f"polygon table has no id column: {cols}")
    return rest[0]


def read_polygons(path):
    """An outlines table (read_cell_outlines, or an export-polygon TSV) -> DataFrame with the id column renamed `id`,
    K (topK; NA or empty -> -1), X, Y, Vertices (str)."""
    hdr = read_header(path) if Path(path).stat().st_size else []
    if not [c for c in hdr if c]:   # export-polygon writes a 0-byte file when no polygon intersects the region
        return pd.DataFrame({"id": pd.Series(dtype=str), "K": pd.Series(dtype=int), "X": pd.Series(dtype=float),
                             "Y": pd.Series(dtype=float), "Vertices": pd.Series(dtype=str)})
    idc = polygon_id_col(hdr)
    raw = read_tsv(path, dtype={idc: str, "Vertices": str, "topK": str}, keep_default_na=False)
    k = pd.to_numeric(raw["topK"], errors="coerce") if "topK" in raw.columns else pd.Series(np.nan, index=raw.index)
    return pd.DataFrame({"id": raw[idc].values, "K": k.fillna(-1).astype(int).values,
                         "X": raw["X"].values, "Y": raw["Y"].values, "Vertices": raw["Vertices"].values})


def square_half_side(vertices, n=1000):
    """Half side (µm) of square polygons, the median over up to n vertex rings (JSON strings); cartoagent-lite's
    position_labels.square_half_side."""
    return _pl.square_half_side([json.loads(v) for v in list(vertices)[:n]], n)


def assign_squares(px, py, cx, cy, ck, half, tol=SQUARE_TOL):
    """Square label of each point: the nearest centre in Chebyshev distance, if within half + tol
    (axis-aligned squares, centre +- half: exact point-in-square). Returns (K, square index); -1 where the
    point is in no square. cartoagent-lite's position_labels.assign_squares (numpy, no scipy)."""
    return _pl.assign_squares(px, py, cx, cy, ck, half, tol)


def rings_to_polygons(rings):
    """Array of shapely Polygons from exterior rings ([[x, y], ..] lists of any length), built in one
    vectorised call; invalid ones repaired (make_valid)."""
    import shapely
    lens = np.fromiter((len(r) for r in rings), dtype=np.int64, count=len(rings))
    coords = np.asarray([xy for r in rings for xy in r], dtype=float).reshape(-1, 2)
    polys = shapely.polygons(shapely.linearrings(coords, indices=np.repeat(np.arange(len(rings)), lens)))
    bad = ~shapely.is_valid(polys)
    if bad.any():
        polys[bad] = shapely.make_valid(polys[bad])
    return polys


def assign_polygons(px, py, rings, pk):
    """Polygon label of each point (point in polygon, a crossing test). rings: [[x, y], ..] lists;
    pk: label per polygon. A point inside several polygons takes the first one listed. Returns (K, polygon
    index, number of points inside polygons of different labels). cartoagent-lite's
    position_labels.assign_polygons (numpy, no shapely)."""
    return _pl.assign_polygons(px, py, rings, pk)


def polygon_labels(ds, cid, region, refresh=False):
    """(DataFrame id K X Y Vertices without duplicate copies, family, source) of the polygons of a cell or
    square model over a region. Squares: one row per id (a square exported from several tiles comes
    back as identical copies). Cells: every row is kept (copies or tile pieces of one cell carry the same
    id and label; the point-in-polygon test needs no union)."""
    p = _export_boundaries(ds, region, cid, refresh)
    if p is None:
        return pd.DataFrame(columns=["id", "K", "X", "Y", "Vertices"]), ds.family(cid), None
    t = read_polygons(f"{p}.tsv")
    fam = ds.family(cid)
    if fam == "square":
        t = t.drop_duplicates("id").reset_index(drop=True)
    return t, fam, str(ds.boundaries_pmtiles(cid))


def attach_polygon_layer(df, ds, layer, region, refresh=False):
    """Add <layer>_K1/_P1 by position: each distinct molecule position (x, y at 0.01 µm; a Visium HD
    2 µm bin) takes the label of the square or cell polygon holding it (assign_squares /
    assign_polygons). Molecules outside every polygon, or in one without a cluster (topK NA), are
    missing (K -1), not a class. Returns join stats."""
    t, fam, src = polygon_labels(ds, layer.model, region, refresh)
    if fam == "square":
        polys = {"family": "square", "half": square_half_side(t["Vertices"]), "rings": [],
                 "x": t["X"].to_numpy(float), "y": t["Y"].to_numpy(float), "K": t["K"].to_numpy(), "ids": list(t["id"])}
    else:
        polys = {"family": "cell", "rings": [json.loads(v) for v in t["Vertices"]], "K": t["K"].to_numpy(),
                 "ids": list(t["id"])}
    kk, _, st = _pl.label_positions(df["x"].to_numpy(dtype=float), df["y"].to_numpy(dtype=float),
                                    df["count"].to_numpy(dtype=float), polys)   # cartoagent-lite's, by position
    df[f"{layer.id}_K1"] = kk
    df[f"{layer.id}_P1"] = (kk >= 0).astype("float32")
    st = {"layer": layer.id, "how": st["how"], "source": src, **{k: v for k, v in st.items() if k != "how"}}
    n_conflict = st["positions_in_conflicting_polygons"]
    log.info("%s [%s]: %s; %d/%d positions inside a %s, %d/%d molecules labeled (%.1f%% of the count)%s",
             layer.id, region.name, st["how"], st["positions_inside"], st["n_positions"],
             "square" if fam == "square" else "cell", st["labeled"], len(df), 100 * st["labeled_count_frac"],
             f"; {n_conflict} positions in overlapping polygons of different labels (first kept)" if n_conflict else "")
    return st


def nn_match(dx, dy, dg, tx, ty, tg, tol):
    """One-to-one nearest-neighbour pairs (i into d, j into t) of points with the same gene code
    within `tol` µm, closest pairs first. Returns two int arrays."""
    from scipy.spatial import cKDTree

    dx, dy, tx, ty = (np.asarray(v, dtype=float) for v in (dx, dy, tx, ty))
    if len(dx) == 0 or len(tx) == 0:
        return np.array([], dtype=np.int64), np.array([], dtype=np.int64)
    sep = 10.0 * tol + 1.0          # genes far apart on a third axis: never within tol
    tree = cKDTree(np.c_[dx, dy, np.asarray(dg, dtype=float) * sep])
    d, i = tree.query(np.c_[tx, ty, np.asarray(tg, dtype=float) * sep], k=min(4, len(dx)),
                      distance_upper_bound=tol)
    d, i = d.reshape(len(tx), -1), i.reshape(len(tx), -1)
    j = np.repeat(np.arange(len(tx)), d.shape[1])
    ok = np.isfinite(d.ravel())
    c = pd.DataFrame({"d": d.ravel()[ok], "i": i.ravel()[ok], "j": j[ok]}).sort_values("d", kind="stable")
    got_i, got_j = [], []
    while len(c):                    # greedy: closest pair first, each point used once
        pick = c.drop_duplicates("j").drop_duplicates("i")
        got_i.append(pick["i"].to_numpy())
        got_j.append(pick["j"].to_numpy())
        c = c[~c["i"].isin(pick["i"]) & ~c["j"].isin(pick["j"])]
    if not got_i:
        return np.array([], dtype=np.int64), np.array([], dtype=np.int64)
    return np.concatenate(got_i).astype(np.int64), np.concatenate(got_j).astype(np.int64)


# ---------------------------------------------------------------- molecule table

def _check_genes(ds, genes):
    if not genes:
        return None
    genes = list(dict.fromkeys(genes))
    try:
        known = set(ds.genes()["gene"])
    except UserFixableError:
        return genes
    bad = [g for g in genes if g not in known]
    if bad:
        hints = {g: difflib.get_close_matches(g, list(known), n=3) for g in bad}
        raise UserFixableError("unknown gene(s): " + "; ".join(
            g + (f" (did you mean {', '.join(h)}?)" if h else "") for g, h in hints.items()))
    return genes


def _read_base(path, want):
    """read_table of a base extract; segmentation-free tables (no cell_id column, e.g. Visium HD) get
    an all-missing categorical cell_id so every downstream command sees the same columns."""
    hdr = {RENAME.get(h, h) for h in read_header(path)}
    if "cell_id" in want and "cell_id" not in hdr:
        df = read_table(path, [c for c in want if c != "cell_id"])
        df.insert(min(4, len(df.columns)), "cell_id",
                  pd.Categorical.from_codes(np.full(len(df), -1, dtype=np.int8), categories=[]))
        df.attrs["cell_ids"] = False   # cell layers then attach by position (cell_attach)
        return df
    return read_table(path, want)


def _read_decoded(prefix, decodes, want, extra=()):
    """The base columns plus each decode's K/P columns of an exported or merged table (plus the `extra` columns,
    checked by _check_extra); exit 4 when a decode's columns are missing; a decode published with top-1 only (no
    _K2.._P3) gets empty other slots."""
    hdr = [RENAME.get(h, h) for h in read_header(f"{prefix}.tsv")]
    miss = [ly.decode_id for ly in decodes if f"{ly.decode_id}_K1" not in hdr]
    if miss:
        have = sorted({h[:-3] for h in hdr if h.endswith("_K1")})
        raise UserFixableError(f"{prefix}.tsv has no decode columns for {miss}; has {have}")
    return _read_base(f"{prefix}.tsv", [c for c in want if c in BASE_COLS or c in hdr] + list(extra))


def _fill_slots(part, want):
    for c in want:
        if c not in part.columns:
            part[c] = np.full(len(part), -1, dtype=np.int16) if c[-2] == "K" else np.zeros(len(part), np.float32)
    return part[[c for c in want if c in part.columns]]


def _label_col(c):
    """True for a decode label column (<id>_K1.._P3, K1..P3)."""
    c = str(c)
    return c[-3:] in ("_K1", "_K2", "_K3", "_P1", "_P2", "_P3") or c in ("K1", "K2", "K3", "P1", "P2", "P3")


def parse_extra_columns(value):
    """Extra molecule-table columns from a comma list or a list -> [names] (None for none). Exit 4 for a name
    that every molecule table has anyway (x, y, gene, count, cell_id, roi) or for a decode label column (ask for
    the Layer instead)."""
    if value is None:
        return None
    items = value.split(",") if isinstance(value, str) else list(value)
    cols = list(dict.fromkeys(str(c).strip() for c in items if str(c).strip()))
    if not cols:
        return None
    always = [c for c in cols if RENAME.get(c, c) in BASE_COLS + ["roi"]]
    if always:
        raise UserFixableError(f"extra column(s) {', '.join(always)}: every molecule table has x, y, gene, count, "
                               "cell_id and roi already; name other columns of the platform's molecule table")
    labels = [c for c in cols if _label_col(c)]
    if labels:
        raise UserFixableError(f"extra column(s) {', '.join(labels)} are decode labels: ask for the Layer with "
                               "--layers instead")
    return cols


def _check_extra(ds, path, extra, route):
    """Exit 4 when the molecule table read (path) lacks one of the extra columns, naming the columns it has."""
    hdr = [RENAME.get(h, h) for h in read_header(path)]
    miss = [c for c in extra if c not in hdr]
    if not miss:
        return
    have = [c for c in hdr if c and c not in BASE_COLS and not _label_col(c)]
    lst = ", ".join(have) if have else "none besides x, y, gene, count, cell_id and the decode labels"
    msg = (f"{ds.name}/{ds.sample}: the molecule table has no column {', '.join(miss)} ({Path(str(path)).name}, "
           f"{route} route). Columns it has that --extra-columns can keep: {lst}.")
    if route == "pmtiles":
        msg += (" On the pmtiles route the molecule table is the export of the Catalog's genes PMTiles, which "
                "carries only these columns; a local Run directory's FICTURE2 output (-d <run dir>, --source fic) "
                "keeps every column of its <sample>.tiled.tsv.")
    raise UserFixableError(msg)


def _load_region(ds, region, lays, genes, refresh, route="pmtiles", extra=None):
    decodes = [ly for ly in lays if ly.kind == "decode"]
    extra = list(extra or [])
    out_cols = BASE_COLS + [c for ly in lays for c in ly.columns]
    joins, parts = [], []
    want = BASE_COLS + [c for ly in decodes for c in laymod.k_cols(ly.decode_id)]
    if route == "fic":
        # the tiled molecules annotated with every decode: no PUNKST_DROP, so no genes_all / export-label checks
        prefix, meta = _base_fic(ds, region, decodes, refresh)
        if prefix is None:   # dry-run
            return _empty(out_cols + ["roi"] + extra), joins
        if extra:
            _check_extra(ds, f"{prefix}.tsv", extra, route)
        part = _zero_tiny(_read_decoded(prefix, decodes, want, extra))
        parts.append(_fill_slots(part, want + extra))
        joins.append({"how": "base", "source": f"{prefix}.tsv", **meta})
    else:
        for prefix, _ in _base_pmtiles(ds, region, genes, refresh, [ly.decode_id for ly in decodes]):
            if prefix is None:   # dry-run
                return _empty(out_cols + ["roi"] + extra), joins
            if extra:
                _check_extra(ds, f"{prefix}.tsv", extra, route)
            part = _read_decoded(prefix, decodes, want, extra)
            # measured on the whole export, before any gene filter: empty K cells are a dropped tile or unlabelled
            labelled = check_export_labels(ds, f"{prefix}.tsv", label_shares(part, [ly.decode_id for ly in decodes]))
            parts.append(_fill_slots(part, want + extra))
            joins.append({"how": "base", "route": "pmtiles", "source": f"{prefix}.tsv",
                          **({"decode_labelled": labelled} if labelled else {})})
    has_ids = all(p.attrs.get("cell_ids", True) for p in parts)
    df = parts[0] if len(parts) == 1 else pd.concat(parts, ignore_index=True)
    df = df.rename(columns={f"{ly.decode_id}_{s}": f"{ly.id}_{s}" for ly in decodes
                            for s in ("K1", "P1", "K2", "P2", "K3", "P3")})
    for ly in lays:
        if ly.kind == "cell" and cell_attach(ds, ly.model, has_ids) == "polygon":
            joins.append(attach_polygon_layer(df, ds, ly, region, refresh))
        elif ly.kind == "cell":
            joins.append(attach_cell_layer(df, ds, ly, region, refresh, route=route))
    if genes:
        df = df[df["gene"].isin(genes)].reset_index(drop=True)
        for c in ("gene", "cell_id"):
            if isinstance(df[c].dtype, pd.CategoricalDtype):
                df[c] = df[c].cat.remove_unused_categories()
    df["roi"] = pd.Categorical.from_codes(np.zeros(len(df), dtype=np.int8), [region.name])
    return df[BASE_COLS + ["roi"] + [c for ly in lays for c in ly.columns] + extra], joins


def _explicit_none(layers):
    """True for an explicit empty list/tuple of layers (no labels wanted); None means the default model."""
    return layers is not None and not isinstance(layers, str) and len(layers) == 0


def load_molecules(ds, rois=None, layers=None, genes=None, bbox=None, source="auto", refresh=False,
                   extra_columns=None):
    """Molecule table for ROI(s) (or bbox, or the whole sample) with the requested layers.

    rois: Roi, list of Roi, or GeoJSON path(s); one extract per ROI, `roi` column = ROI name
    (a molecule inside two overlapping ROIs appears once per ROI). layers: comma list or list of
    ids / Layer objects (None: ds.model; an empty list: no layers, for gene-only or density tables).
    genes: keep only these genes. bbox: (xmin, ymin, xmax, ymax). source: auto | pmtiles | fic (choose_source;
    module docstring). refresh: re-extract even if cached. extra_columns: further columns of the platform's
    molecule table to keep (comma list or list, e.g. 'overlaps_nucleus,nucleus_distance' of a Xenium Run
    directory's <s>.tiled.tsv), appended after the layer columns as read; exit 4 naming the columns the table has
    when one is missing (the Catalog's genes PMTiles carry fewer columns than a Run directory's FICTURE2 output).
    Every cached extract holds all columns of its source, so the cache serves any choice of extra columns.
    df.attrs: 'layers' (ids), 'route' ('fic' | 'pmtiles', the concrete Route read: record it with
    ds.provenance_record(route=...)), 'source' ([route], a list as before), 'joins' (per-region join stats; base
    exports read for decode Layers on the pmtiles route carry 'decode_labelled', the labelled share measured by
    check_export_labels: exit 4 below 50%; on the fic route the run files and 'pixel_res_override'), 'coord_mode'
    ('raw' on the fic route, else 'pmtiles'), 'genes_all_kept' (the check_genes_all record, when it ran; pmtiles
    route only).
    """
    _check_source(source)
    extra = parse_extra_columns(extra_columns)
    lays = [] if _explicit_none(layers) else laymod.resolve_many(ds, layers)
    genes = _check_genes(ds, genes)
    route = choose_source(ds, lays, source)
    frames, joins = [], []
    for reg in regions(rois, bbox):
        df, js = _load_region(ds, reg, lays, genes, refresh, route, extra)
        frames.append(df)
        joins += [dict(j, roi=reg.name, region_key=reg.key) for j in js]
    out = frames[0] if len(frames) == 1 else pd.concat(frames, ignore_index=True)
    out.attrs.update({"layers": [ly.id for ly in lays], "route": route, "source": [route], "joins": joins,
                      "coord_mode": "raw" if route == "fic" else "pmtiles"})
    if extra:
        out.attrs["extra_columns"] = extra
    chk = getattr(ds, "_genes_all_check", None) if route == "pmtiles" else None
    if chk is not None:   # the completeness check ran (genes_all used or considered): callers can record it
        out.attrs["genes_all_kept"] = {k: chk.get(k) for k in ("kept", "decode_labelled", "decode_kept", "box",
                                                               "reason", "unchecked") if k in chk}
    return out


def coverage(df, layers):
    """Per (roi, layer): n_molecules, total count, labeled count (K1 >= 0), labeled mass
    (sum count * P over K >= 0) and coverage = labeled mass / total count."""
    rows = []
    lids = [ly.id if hasattr(ly, "id") else ly for ly in layers]
    for roi_name, g in df.groupby("roi", sort=False, observed=True):
        cnt = g["count"].astype(float).values
        tot = cnt.sum()
        for lid in lids:
            mass = np.zeros(len(g))
            for i in (1, 2, 3):
                kc, pc = f"{lid}_K{i}", f"{lid}_P{i}"
                if kc in g.columns:
                    mass += np.where(g[kc].values >= 0, g[pc].values.astype(float), 0.0)
            lab = g[f"{lid}_K1"].values >= 0
            rows.append({"roi": roi_name, "layer": lid, "n_molecules": len(g), "count": tot,
                         "labeled_count": float(cnt[lab].sum()), "labeled_mass": float((cnt * mass).sum()),
                         "coverage": float((cnt * mass).sum() / tot) if tot else float("nan")})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- saved molecule tables (display items)

SAVED_ROUTE = "saved"      # df.attrs['route'] of a table read from a saved piece (draw --molecules)


def saved_files(path):
    """(tsv, index or None) of a saved molecule table given as FILE.tsv[.gz] or as its prefix FILE: a punkst
    export (FILE.tsv + FILE.index, the cache's genes_all format) or a plain table written by write_saved."""
    p = Path(path)
    if not p.is_file() and Path(f"{p}.tsv").is_file():
        p = Path(f"{p}.tsv")
    if not p.is_file():
        raise UserFixableError(f"--molecules {path}: no such file")
    stem = str(p)[:-4] if p.name.endswith(".tsv") else None
    idx = Path(f"{stem}.index") if stem is not None and Path(f"{stem}.index").is_file() else None
    return p, idx


def saved_layer_prefix(header, layer):
    """The column prefix of `layer` in a saved table's header: its id ('<id>_K1'), else its decode id; None."""
    hdr = {RENAME.get(h, h) for h in header}
    for pre in (layer.id, getattr(layer, "decode_id", None)):
        if pre and f"{pre}_K1" in hdr:
            return pre
    return None


def read_saved(path, layers=(), genes=None):
    """A load_molecules-shaped table (x y gene count cell_id roi + each Layer's columns, in the saved row order)
    from a saved molecule table; a Layer's columns may be named by its id or its decode id. Exit 4 when a Layer or
    a gene is missing. attrs: route 'saved', source ['saved'], layers, joins [], coord_mode 'saved'."""
    tsv, _ = saved_files(path)
    header = read_header(tsv)
    lays = [] if _explicit_none(layers) else list(layers or [])
    want, ren = list(BASE_COLS), {}
    for ly in lays:
        pre = saved_layer_prefix(header, ly)
        if pre is None:
            have = sorted({h[:-3] for h in header if h.endswith("_K1")})
            raise UserFixableError(f"{tsv}: no columns for layer {ly.id} (has {have}); save the table with this "
                                   "layer, or draw from the Dataset (leave out --molecules)")
        norm = {RENAME.get(h, h) for h in header}
        for c in ly.columns:
            src = f"{pre}{c[len(ly.id):]}"
            if src in norm:
                want.append(src)
                ren[src] = c
    df = _read_base(tsv, list(dict.fromkeys(want)))
    df = df.rename(columns=ren)
    for ly in lays:
        for c in ly.columns:
            if c not in df.columns:
                df[c] = np.full(len(df), -1, dtype=np.int16) if c[-2] == "K" else np.zeros(len(df), np.float32)
    if genes:
        bad = [g for g in genes if g not in set(df["gene"].astype(str))]
        if bad:
            raise UserFixableError(f"{tsv}: gene(s) not in the saved table: {', '.join(bad)}")
        df = df[df["gene"].isin(genes)].reset_index(drop=True)
        for c in ("gene", "cell_id"):
            if isinstance(df[c].dtype, pd.CategoricalDtype):
                df[c] = df[c].cat.remove_unused_categories()
    df["roi"] = pd.Categorical.from_codes(np.zeros(len(df), dtype=np.int8), ["saved"])
    out = df[BASE_COLS + ["roi"] + [c for ly in lays for c in ly.columns]].copy()
    out.attrs.update({"layers": [ly.id for ly in lays], "route": SAVED_ROUTE, "source": [SAVED_ROUTE],
                      "joins": [], "coord_mode": "saved", "saved_table": str(tsv)})
    return out


def write_saved(df, path):
    """Write a load_molecules table as a saved piece that read_saved gives back exactly: every value at full
    precision (shortest round-trip repr), the rows in their order, no `roi` column."""
    cols = [c for c in df.columns if c != "roi"]
    out = df[cols].copy()
    for c in out.columns:
        if isinstance(out[c].dtype, pd.CategoricalDtype):
            out[c] = out[c].astype(str)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    out.rename(columns={"x": "#x"}).to_csv(path, sep="\t", index=False)
    return Path(path)


def load_decode(ds, layer, bbox=None, rois=None, refresh=False, source="auto"):
    """One decode layer: columns x y gene count roi <layer>_K1.._P3 (whole sample by default).

    The molecule table of load_molecules restricted to the layer, on either Route (choose_source): rows are every
    molecule of the region, those the decode left unlabelled included (K = -1, P = 0), so load_decode and
    load_molecules give the same rows. df.attrs as load_molecules, plus 'rows' = 'molecules'. Raw (fic)
    coordinates do not join with PMTiles ones: compare attrs['coord_mode']. Ported from the earlier analysis code
    load_decode."""
    ly = layer if isinstance(layer, laymod.Layer) else laymod.resolve(ds, layer)
    if ly.kind != "decode":
        raise UserFixableError(f"load_decode needs a decode layer, not '{ly.id}' ({ly.kind})")
    route = choose_source(ds, [ly], source)
    df = load_molecules(ds, rois=rois, layers=[ly], bbox=bbox, refresh=refresh, source=route)
    out = df[["x", "y", "gene", "count", "roi"] + ly.columns]
    out.attrs.update(df.attrs)
    out.attrs["rows"] = "molecules"
    return out


# ---------------------------------------------------------------- hexagons

def _hex_columns(df, n):
    """Order columns x y topK topP 0..K-1 (factor columns as ints, NA -> 0)."""
    ks = [str(k) for k in range(n)]
    for k in ks:
        if k not in df.columns:
            df[k] = 0.0
    df[ks] = df[ks].fillna(0.0)
    return df[["x", "y", "topK", "topP"] + ks].rename(columns={k: int(k) for k in ks})


def dedup_hex_fragments(df):
    """Only for the fallback of load_hexes (a hexagon file without stored centres, read with pmpoint): pmpoint
    export-polygon rows are the pieces a hexagon is cut into at tile edges. Pieces with the same attribute values
    are united and the centre is the centroid of the union. This is not exact: touching hexagons with the same
    values (one factor at posterior 1) come back as one row between them, and a hexagon cut by the edge of an ROI
    comes back with the centre of the part that was exported."""
    import shapely
    from shapely.geometry import Polygon

    attrs = [c for c in df.columns if c not in ("X", "Y", "Vertices")]
    keys = pd.util.hash_pandas_object(df[attrs].fillna(-1.0), index=False)
    rows = []
    for _, g in df.groupby(keys, sort=False):
        polys = [Polygon(json.loads(v)) for v in g["Vertices"]]
        polys = [p if p.is_valid else p.buffer(0) for p in polys]
        u = shapely.union_all(polys)
        for part in list(getattr(u, "geoms", [u])):   # identical attributes far apart = different hexagons
            c = part.centroid
            r = g.iloc[0][attrs].to_dict()
            r.update(x=c.x, y=c.y, area=part.area)
            rows.append(r)
    return pd.DataFrame(rows, columns=attrs + ["x", "y", "area"])   # columns kept when no fragment came back


HEX_CACHE = "hexagons"        # <model>-hexagons.tsv: one row per hexagon (read_hexagons)
HEX_CACHE_PMPOINT = "hex"     # <model>-hex.tsv: the pmpoint table of pieces (the fallback, and caches made before)
HEX_DECIMALS = 6              # posteriors are kept with six decimals, as the pmpoint table held them


HEX_LATTICE = ("hex_q", "hex_r")   # punkst poly2pmtiles: the place of a hexagon on its lattice, not its centre
MLT_TILES = ("6", "mlt")          # Archive.tile_type of MapLibre tiles (PMTiles tile type 6); lite decodes MVT only


def _tiles():
    """cartoagent-lite's reader of polygon PMTiles (Python; no outside program)."""
    return _lite.load("pmtiles_read", needs=("hexagons", "polygons", "open_archive", "TilesError"))


def refuse_mlt(arc, what):
    """UserFixableError (exit 4) when an opened archive holds MLT tiles, which nothing here decodes: `what` (e.g.
    'hexagons') are read from MVT tiles only."""
    if arc.tile_type in MLT_TILES:
        raise UserFixableError(f"{arc.address} holds MLT tiles (PMTiles tile type 6), which cartoagent does not "
                               f"decode: {what} are read from MVT tiles only. Write the file again with MVT tiles, or "
                               "read a Run directory's own tables (--source fic)")


def hex_lattice(meta):
    """(pitch, coord scale) of a hexagon PMTiles that punkst wrote, from its PMTiles metadata, or None when the
    metadata describes no such lattice. pitch: the distance in µm between the centres of neighbouring hexagons
    (polygon_source.parameters.hex_grid_dist_scaled over coord_scale_applied); coord scale: tile coordinates per
    µm. Only the pointy lattice punkst writes is known (hex_orientation)."""
    src = meta.get("polygon_source") if isinstance(meta, dict) else None
    par = src.get("parameters") if isinstance(src, dict) else None
    if not isinstance(par, dict) or src.get("family") != "hexgrid" or par.get("hex_orientation") != "pointy":
        return None
    try:
        dist, scale = float(par["hex_grid_dist_scaled"]), float(par.get("coord_scale_applied", 1.0))
    except (KeyError, TypeError, ValueError):
        return None
    return (dist / scale, scale) if dist > 0 and scale > 0 else None


def hexagon_pitch(ref):
    """The pitch (µm) a hexagon PMTiles states for itself (hex_lattice), or None: no file, a dry run, a remote file
    while offline, a file that cannot be read or one that states none (a tippecanoe file). Never raises. A file is
    opened once per process (_stated_pitch); a failed read is not remembered."""
    if ref is None or tools.is_dry_run() or (offline() and is_remote(str(ref))):
        return None
    t = _tiles()
    try:
        stamp = None
        if not is_remote(str(ref)):
            st = os.stat(ref)
            stamp = (st.st_size, st.st_mtime_ns)
        return _stated_pitch(str(https_src(ref)), stamp)
    except (t.TilesError, OSError):
        return None


@functools.lru_cache(maxsize=64)
def _stated_pitch(src, stamp):
    """hexagon_pitch of one file; stamp = (size, mtime) of a local file so a rewritten one is read again, None for a
    remote one."""
    lat = hex_lattice(_tiles().open_archive(src).metadata())
    return lat[0] if lat else None


def hexagon_centres(ref):
    """How a hexagon PMTiles gives the centre of every hexagon, which the one-row-per-hexagon reader needs besides
    the top factor: 'stored' (the attributes lon and lat, in µm: the files tippecanoe wrote), 'lattice' (the
    attributes hex_q and hex_r with the pitch in the metadata: the files punkst wrote, hex_lattice), or None. A
    failed read is a ToolFailure (exit 5); a file of MLT tiles a UserFixableError (refuse_mlt)."""
    t = _tiles()
    try:
        arc = t.open_archive(https_src(ref))
        names = set(arc.fields())
        lattice = hex_lattice(arc.metadata())
    except t.TilesError as e:
        raise tools.ToolFailure(f"reading the hexagons failed: {e}") from None
    refuse_mlt(arc, "hexagons")
    if {"lon", "lat", "topK"} <= names:
        return "stored"
    return "lattice" if {*HEX_LATTICE, "topK"} <= names and lattice is not None else None


def hexagons_have_centres(ref):
    """Whether a hexagon PMTiles gives the centre of every hexagon (hexagon_centres: stored, or on a lattice)."""
    return hexagon_centres(ref) is not None


def lattice_centre(q, r, pitch):
    """Centre (x, y in µm) of the hexagon at the axial place (q, r) of punkst's pointy lattice (HexGrid::axial_to_cart
    with size = pitch / sqrt(3), no offset): x = pitch * (q + r / 2), y = pitch * sqrt(3) / 2 * r. Measured on a
    Xenium Catalog (25,726 hexagons, pitch 12): within 0.012 µm of the mean of the stored vertices (one tile unit is
    0.037 µm) and within 0.00005 µm of the lon / lat a tippecanoe file of the same Sample stores."""
    return pitch * (q + r / 2.0), pitch * math.sqrt(3.0) / 2.0 * r


def _lattice_hexagons(t, arc, box, pitch, scale):
    """`pmtiles_read.hexagons` for a hexagon file punkst wrote (no lon / lat; hex_q, hex_r): the same dict of
    arrays, with x y from lattice_centre (exact; not a centroid of the stored, quantized pieces) and id the feature
    id punkst gives the hexagon, uint32(q) << 32 | uint32(r) (unsigned 64-bit: above the int64 range when q < 0).
    The pieces of a hexagon (one per tile it reaches into) share q, r; a hexagon is one row, at its first piece."""
    factors = sorted((n for n in arc.fields() if n.isdigit()), key=int)
    tb = None if box is None else tuple(v * scale for v in box)   # the box in tile coordinates
    seen, ids, cols = set(), [], []
    for p in t.polygons(arc, tb):
        a = p["attrs"]
        q, r = a.get("hex_q"), a.get("hex_r")
        if q is None or r is None or (q, r) in seen:
            continue
        if tb is not None and not any(g[:, 0].max() >= tb[0] and g[:, 0].min() <= tb[2] and g[:, 1].max() >= tb[1]
                                      and g[:, 1].min() <= tb[3] for g in p["rings"]):
            continue
        seen.add((q, r))
        ids.append(((q & 0xFFFFFFFF) << 32) | (r & 0xFFFFFFFF))
        k, top = a.get("topK"), a.get("topP")
        cols.append([*lattice_centre(q, r, pitch), k if isinstance(k, (int, float)) else -1,
                     top if isinstance(top, (int, float)) else np.nan] + [a.get(f) or 0.0 for f in factors])
    tab = np.array(cols, dtype=np.float64) if cols else np.zeros((0, 4 + len(factors)))
    return {"id": np.array(ids, dtype=np.uint64), "x": tab[:, 0], "y": tab[:, 1], "topK": tab[:, 2].astype(np.int32),
            "topP": tab[:, 3].astype(np.float32), "factors": factors, "P": tab[:, 4:].astype(np.float32)}


def read_hexagons(ref, box=None):
    """One row per hexagon of a hexagon PMTiles: id (the feature id; -1 when the file has none), x y (the centre of
    the whole hexagon, µm), topK, topP and one column per factor the file lists ('0', '1', ..; 0 where a hexagon
    stores no value). box (xmin, ymin, xmax, ymax): the hexagons with a piece that meets it (a superset of those
    with their centre inside). Two kinds of file give the same table (hexagon_centres): one with the centre stored
    (lon, lat) is read with cartoagent-lite's `pmtiles_read.hexagons`; one punkst wrote (hex_q, hex_r) with its
    `pmtiles_read.polygons`, the centre from the lattice (_lattice_hexagons; there id is unsigned 64-bit).

    A hexagon that crosses a tile edge is stored as several pieces with one id; it is one row here. Rows follow the
    tiles from west to east and, in a column of tiles, from south to north, each hexagon at its first piece: the
    order of first appearance in the table `pmpoint export-polygon` writes. Posteriors and topP are rounded to
    HEX_DECIMALS decimals, the values the pmpoint table gave."""
    t = _tiles()
    box = None if box is None else tuple(float(v) for v in box)
    try:
        arc = t.open_archive(https_src(ref))
        names = set(arc.fields())
        lattice = hex_lattice(arc.metadata()) if set(HEX_LATTICE) <= names and "lon" not in names else None
        refuse_mlt(arc, "hexagons")
        h = t.hexagons(arc, box=box) if lattice is None else _lattice_hexagons(t, arc, box, *lattice)
    except t.TilesError as e:
        raise tools.ToolFailure(f"reading the hexagons failed: {e}") from None
    df = pd.DataFrame({"id": h["id"] if h["id"].dtype.kind == "u" else h["id"].astype(np.int64),
                       "x": h["x"].astype(np.float64),
                       "y": h["y"].astype(np.float64), "topK": h["topK"].astype(np.int64),
                       "topP": np.round(h["topP"].astype(np.float64), HEX_DECIMALS)})
    post = np.round(h["P"].astype(np.float64), HEX_DECIMALS)
    return pd.concat([df, pd.DataFrame(post, columns=[str(f) for f in h["factors"]])], axis=1)


def _cached_table(make, prefix, refresh=False):
    """<prefix>.tsv written from the DataFrame make() returns unless it exists (the Python twin of _cached_run:
    a per-writer temporary file, then _publish). Returns False in dry-run, where nothing is read or written."""
    if not refresh and _have(prefix, (".tsv",)):
        log.debug("cache hit: %s", prefix)
        return True
    if tools.is_dry_run():
        return False
    tmp = tmp_prefix(prefix)
    try:
        make().to_csv(f"{tmp}.tsv", sep="\t", index=False)
        _publish(tmp, prefix, (".tsv",), replace=refresh)
    finally:
        _drop_tmp(tmp)
    return True


def _hexes_pmpoint(ds, reg, mid, ref, refresh):
    """The fallback of load_hexes for a hexagon file without stored centres: `pmpoint export-polygon`, pieces united
    (dedup_hex_fragments). Returns the frame with x y and the attribute columns, or None in dry-run."""
    prefix = reg.dir(ds) / f"{mid}-{HEX_CACHE_PMPOINT}"
    geo = reg.geojson(ds)

    def cmd(out, geo=geo):
        require_online(ref)
        c = ["pmpoint", "export-polygon", "--in", https_src(ref), "--write-vertices", "--out-tsv", f"{out}.tsv"]
        return c + (["--polygon", geo] if geo is not None else [])

    if not _cached_run(cmd, prefix, exts=(".tsv",), refresh=refresh):
        return None
    if Path(f"{prefix}.tsv").stat().st_size == 0:   # export-polygon: 0 bytes when no hexagon meets the ROI
        raw = pd.DataFrame(columns=["X", "Y", "Vertices", "topK", "topP"])
    else:
        raw = read_tsv(f"{prefix}.tsv", dtype={"Vertices": str})
    df = dedup_hex_fragments(raw)
    log.info("%s hexagons [%s]: %d pieces -> %d rows (pmpoint)", mid, reg.name, len(raw), len(df))
    return df


@functools.lru_cache(maxsize=4)
def _hex_results_table(path, stamp):
    """A Run directory's `<s>.<m>.results.tsv.gz` read by column name (x y topK topP 0..K-1); stamp = (size,
    mtime) so a rewritten file is read again."""
    df = read_tsv(path)
    df.columns = [str(c).lstrip("#") for c in df.columns]
    miss = [c for c in ("x", "y", "topK", "topP") if c not in df.columns]
    if miss:
        raise UserFixableError(f"{path}: no {', '.join(miss)} column(s) (has {list(df.columns)[:8]} ..); not a "
                               "FICTURE2 hexagon results table")
    return df


def _hex_route(ds, mid, source):
    """(route, results path or None) of load_hexes: 'fic' with the Run directory's results table when available
    (source auto | fic), else 'pmtiles'; explicit 'fic' without one exits 4."""
    _check_source(source)
    if source == "pmtiles":
        return "pmtiles", None
    why = _fic_off(ds)
    path = ds.hex_results(mid, record=False) if why is None else None
    if path is None and why is None:
        why = f"no {ds.fic_sample}.<model>.results.tsv.gz for {mid} in {ds.fic.sdir}"
    if path is None and source == "fic":
        raise UserFixableError(f"source 'fic' is not available for the hexagons of {mid}: {why}. Use --source "
                               "pmtiles (or auto)")
    return ("fic", path) if path is not None else ("pmtiles", None)


def load_hexes(ds, rois=None, model=None, bbox=None, refresh=False, source="auto"):
    """Hexagon results of a model with centre inside each ROI: roi x y topK topP 0..K-1, one row per hexagon.
    fic route (source auto | fic, Run directory): `<s>.<m>.results.tsv.gz` read by column name (exact theta, one
    row per hexagon, its centre), filtered by centre. pmtiles route: the Catalog's hexagon PMTiles read with
    cartoagent-lite's reader (read_hexagons; no outside program): every hexagon once, at the centre the file stores
    for it (lon, lat) or, in a file punkst wrote, the centre of its place on the lattice (hex_q, hex_r;
    lattice_centre), also when it crosses a tile edge and is stored as several pieces; then filtered by centre. Rows
    are in the order of first appearance in the file (read_hexagons). The table read is cached as
    <model>-hexagons.tsv.
    A hexagon file that gives no centre (neither lon / lat nor a hex_q / hex_r lattice) is read the old way, with
    pmpoint export-polygon and a warning: the commands that worked on such a file go on working, but a hexagon on a
    tile edge may then be misplaced or merged with a neighbour. The hexagon PMTiles is the Catalog's pmtiles.hex, else
    pmtiles.hex_coarse (said once in the log); pmtiles.hex_fine (hexagons that overlap) is never read
    (Dataset.hex_pmtiles). attrs: model, route, source (the file read), reader
    ('lite' | 'pmpoint'). Ported from the earlier analysis code load_hexes; one row per hexagon since 2026-11-30."""
    mid = ds.entry(model)["id"]
    n = ds.n_factors(mid)
    route, local = _hex_route(ds, mid, source)
    if route == "fic":
        ds.hex_results(mid)   # recorded for provenance_record
        st = Path(local).stat()
        table = _hex_results_table(str(local), (st.st_size, st.st_mtime_ns))
        frames = []
        for reg in regions(rois, bbox):
            df = table[reg.contains(table["x"].to_numpy(float), table["y"].to_numpy(float))].copy()
            df = _hex_columns(df.reset_index(drop=True), n)
            df.insert(0, "roi", reg.name)
            frames.append(df)
        out = frames[0] if len(frames) == 1 else pd.concat(frames, ignore_index=True)
        out.attrs.update(model=mid, route="fic", source=str(local))
        return out
    ref = ds.hex_pmtiles(mid)
    if ref is None:
        raise UserFixableError(ds.hex_stop(mid) or f"no hexagon PMTiles for {mid} in {ds.name}/{ds.sample}")
    ds.say_hex_key(mid)              # an older Catalog's hex_coarse file is said once
    if tools.is_dry_run():           # nothing is read in a dry run: say what would be
        tools.plan(f"read the hexagons of {https_src(ref)} (cartoagent-lite pmtiles_read.hexagons, no outside program)")
        out = _hex_columns(pd.DataFrame(columns=["x", "y", "topK", "topP"]), n)
        out.insert(0, "roi", pd.Series(dtype="object"))
        out.attrs.update(model=mid, route="pmtiles", source=str(ref), reader="lite")
        return out
    regs = regions(rois, bbox)
    cached = all(_have(r.dir(ds) / f"{mid}-{HEX_CACHE}", (".tsv",)) for r in regs) and not refresh
    reader = "lite"
    if not cached:
        require_online(ref)
        if not hexagons_have_centres(ref):
            reader = "pmpoint"
            log.warning("%s stores no centre for its hexagons (no lon / lat attribute, and no hex_q / hex_r lattice), "
                        "so it is read with pmpoint: a hexagon on a tile edge may count twice, be misplaced or be "
                        "merged with a neighbour", ref)
    frames = []
    for reg in regs:
        if reader == "pmpoint":
            df = _hexes_pmpoint(ds, reg, mid, ref, refresh)
        else:
            prefix = reg.dir(ds) / f"{mid}-{HEX_CACHE}"
            _cached_table(lambda reg=reg: read_hexagons(ref, reg.bounds()), prefix, refresh=refresh)
            df = read_tsv(f"{prefix}.tsv")
            log.info("%s hexagons [%s]: %d read", mid, reg.name, len(df))
        df = df[reg.contains(df["x"].to_numpy(float), df["y"].to_numpy(float))]
        df = _hex_columns(df.reset_index(drop=True), n)
        df.insert(0, "roi", reg.name)
        frames.append(df)
    out = frames[0] if len(frames) == 1 else pd.concat(frames, ignore_index=True)
    out.attrs.update(model=mid, route="pmtiles", source=str(ref), reader=reader)
    return out


# ---------------------------------------------------------------- cells

def _cells_route(ds, cid, source):
    """(route, centroid table path or None) of load_cells: 'fic' with the Run directory's
    `<s>.<c>.leiden.xy.tsv.gz` when available (source auto | fic), else 'pmtiles'; explicit 'fic' without it exits 4."""
    _check_source(source)
    if source == "pmtiles":
        return "pmtiles", None
    why = _fic_off(ds)
    path = ds.cell_xy(cid, record=False) if why is None else None
    if path is None and source == "fic":
        why = why or f"no {ds.fic_sample}.{cid}.leiden.xy.tsv.gz (cell_xy_path) in the FICTURE2 output"
        raise UserFixableError(f"source 'fic' is not available for the cells of {cid}: {why}. Use --source pmtiles "
                               "(or auto)")
    return ("fic", path) if path is not None else ("pmtiles", None)


def load_cells(ds, rois=None, cell_model=None, bbox=None, refresh=False, source="auto"):
    """Cell centroids inside each ROI: roi cell_id x y K name. fic route (source auto | fic, Run directory): the
    `<s>.<c>.leiden.xy.tsv.gz` table (cell_id X Y topK; ds.cell_xy). pmtiles route: the cells PMTiles (punkst
    export-pmtiles, or cartoagent-lite where punkst cannot export the file: export_cells; a cell without a cluster,
    topK 'NA', empty or left out, has K -1), else (square models, which have no centroid layer) the centres of the
    boundaries polygons.
    attrs: cell_model, route, source."""
    cid = ds.cell_entry(cell_model)["id"]   # several cell models and none given: AmbiguousError (exit 3)
    names = ds.factor_names(f"{cid}-cell")
    route, _ = _cells_route(ds, cid, source)
    ref = ds.cells_pmtiles(cid) if route == "pmtiles" else None
    xy = ds.cell_xy(cid) if route == "fic" else None   # recorded for provenance_record
    if ref is None and xy is None and ds.boundaries_pmtiles(cid) is not None:
        bnd = load_boundaries(ds, rois=rois, cell_model=cid, bbox=bbox, refresh=refresh)
        keep = np.zeros(len(bnd), dtype=bool)
        for reg in regions(rois, bbox):
            m = (bnd["roi"] == reg.name).to_numpy()
            keep[m] = reg.contains(bnd["x"].to_numpy()[m], bnd["y"].to_numpy()[m])
        res = bnd.loc[keep, ["roi", "cell_id", "x", "y", "K", "name"]].reset_index(drop=True)
        res["name"] = res["name"].where(res["K"] >= 0, "NA")
        res.attrs.update(cell_model=cid, route="pmtiles", source=bnd.attrs.get("source"))
        return res
    frames = []
    for reg in regions(rois, bbox):
        if ref is not None:
            p = export_cells(ds, reg, ref, name=f"{cid}-cells", refresh=refresh)
            if p is None:
                continue
            df = read_tsv(f"{p}.tsv", dtype={"cell_id": str}).rename(columns={"topK": "K"})
        elif xy is not None:
            df = read_tsv(fetch(xy), dtype={"cell_id": str}).rename(columns={"X": "x", "Y": "y", "topK": "K"})
            df = df[reg.contains(df["x"].values, df["y"].values)]
        else:
            raise UserFixableError(f"no cell centroids for {cid} in {ds.name}/{ds.sample}")
        k = pd.to_numeric(df["K"], errors="coerce") if "K" in df.columns else pd.Series(np.nan, index=df.index)
        if ref is not None:
            k, _, _ = _fill_from_boundaries(ds, cid, reg, df["cell_id"], k, refresh)
        k = k.fillna(-1).astype(int)
        out = pd.DataFrame({"roi": reg.name, "cell_id": df["cell_id"].values, "x": df["x"].values,
                            "y": df["y"].values, "K": k.values})
        out["name"] = [names.get(v, "NA") if v >= 0 else "NA" for v in out["K"]]
        frames.append(out)
    if not frames:
        return _empty(["roi", "cell_id", "x", "y", "K", "name"])
    res = pd.concat(frames, ignore_index=True)
    res.attrs.update(cell_model=cid, route=route, source=str(ref if ref is not None else xy))
    return res


def load_boundaries(ds, rois=None, cell_model=None, bbox=None, refresh=False):
    """Cell (or square) polygons intersecting each ROI (read with cartoagent-lite, _export_boundaries): roi cell_id K
    name x y (centroid) area vertices (JSON [[x, y], ..], exterior ring). cell_id is the polygon id (`cell_id`, or
    `barcode` for SpaceRanger squares). One row per cell: a cell in pieces that do not touch keeps its largest
    piece. K = -1 for a polygon without a cluster (topK NA)."""
    import shapely
    from shapely.geometry import Polygon

    cid = ds.cell_entry(cell_model)["id"]   # several cell models and none given: AmbiguousError (exit 3)
    square = ds.family(cid) == "square"
    names = ds.factor_names(f"{cid}-cell")
    frames = []
    for reg in regions(rois, bbox):
        prefix = _export_boundaries(ds, reg, cid, refresh)
        if prefix is None:
            continue
        raw = read_polygons(f"{prefix}.tsv")
        rows = []
        if square:
            for r in raw.drop_duplicates("id").itertuples(index=False):
                rows.append((r.id, int(r.K), Polygon(json.loads(r.Vertices))))
        else:
            for cell, g in raw.groupby("id", sort=False):
                polys = [Polygon(json.loads(v)) for v in g["Vertices"]]
                u = shapely.union_all([p if p.is_valid else p.buffer(0) for p in polys])
                u = u.simplify(0.005)
                if u.geom_type != "Polygon":   # fragments not touching: keep the largest piece
                    u = max(getattr(u, "geoms", [u]), key=lambda p: p.area)
                rows.append((cell, int(g["K"].iloc[0]), u))
        frames.append(pd.DataFrame([
            {"roi": reg.name, "cell_id": i, "K": k, "name": names.get(k, "NA"), "x": u.centroid.x,
             "y": u.centroid.y, "area": u.area,
             "vertices": json.dumps([[round(a, 3), round(b, 3)] for a, b in u.exterior.coords])}
            for i, k, u in rows], columns=["roi", "cell_id", "K", "name", "x", "y", "area", "vertices"]))
        log.info("%s boundaries [%s]: %d rows -> %d %s (%d without a cluster)", cid, reg.name, len(raw), len(rows),
                 "squares" if square else "cells", sum(1 for _, k, _ in rows if k < 0))
    if not frames:
        return _empty(["roi", "cell_id", "K", "name", "x", "y", "area", "vertices"])
    res = pd.concat(frames, ignore_index=True)
    res.attrs.update(cell_model=cid, source=str(ds.boundaries_pmtiles(cid)), family=ds.family(cid))
    return res


def clear_cache(ds, region_key=None):
    """Remove cached extracts of a Dataset sample (or one region key)."""
    d = cache_root() / dataset_key(ds) / safe_name(ds.sample)
    if region_key:
        d = d / region_key
    if d.exists():
        shutil.rmtree(d)


def _files(d):
    """[(relative path, bytes)] of the files below folder d (sorted; the empty <prefix>.lock files of _publish_lock
    left out); a file removed meanwhile is skipped."""
    out = []
    for f in sorted(Path(d).rglob("*")):
        try:
            if f.is_file() and f.suffix != ".lock":
                out.append((str(f.relative_to(d)), f.stat().st_size))
        except OSError:
            pass
    return out


def _region_label(d):
    """What a region folder holds: 'whole Sample' for 'all', 'ROI <name>' from its roi.geojson, else ''."""
    if d.name == "all":
        return "whole Sample"
    try:
        doc = json.loads((d / "roi.geojson").read_text())
        return f"ROI {doc.get('title') or doc.get('name')}" if (doc.get("title") or doc.get("name")) else "ROI"
    except (OSError, ValueError, AttributeError):
        return ""


def cached_datasets():
    """[{folder, samples, files, bytes}] of every Dataset folder of the extract cache (cache_root()), largest
    first. folder: the dataset_key (Sample id + hash of its Catalog location)."""
    root = cache_root()
    rows = []
    for d in sorted(root.iterdir()) if root.is_dir() else ():
        if d.is_dir():
            fs = _files(d)
            rows.append({"folder": d.name, "samples": sorted(s.name for s in d.iterdir() if s.is_dir()),
                         "files": len(fs), "bytes": sum(b for _, b in fs)})
    return sorted(rows, key=lambda r: -r["bytes"])


def cached_extracts(folder):
    """One Dataset folder of the extract cache (a Path, or a dataset_key under cache_root()) -> [{sample, region,
    what, files [{file, bytes}], bytes}], one row per region folder (key 'all', an ROI hash, or a check folder);
    files directly in a Sample or Dataset folder (e.g. genes_all_check.json) form a row with region ''."""
    d = Path(folder) if isinstance(folder, Path) else cache_root() / folder
    rows = []
    if not d.is_dir():
        return rows
    top = [(f.name, f.stat().st_size) for f in sorted(d.iterdir()) if f.is_file() and f.suffix != ".lock"]
    if top:
        rows.append({"sample": "", "region": "", "what": "Dataset files", "bytes": sum(b for _, b in top),
                     "files": [{"file": n, "bytes": b} for n, b in top]})
    for s in sorted(p for p in d.iterdir() if p.is_dir()):
        loose = [(f.name, f.stat().st_size) for f in sorted(s.iterdir()) if f.is_file() and f.suffix != ".lock"]
        if loose:
            rows.append({"sample": s.name, "region": "", "what": "Sample files", "bytes": sum(b for _, b in loose),
                         "files": [{"file": n, "bytes": b} for n, b in loose]})
        for r in sorted(p for p in s.iterdir() if p.is_dir()):
            fs = _files(r)
            rows.append({"sample": s.name, "region": r.name, "what": _region_label(r),
                         "bytes": sum(b for _, b in fs), "files": [{"file": n, "bytes": b} for n, b in fs]})
    return rows
