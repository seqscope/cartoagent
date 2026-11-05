"""ROI molecule table and other ROI extracts (hexagons, cells, cell boundaries) from a Catalog.

    df = load_molecules(ds, rois=[roi], layers="t12-f48,xeniumranger-cell")
    # columns: x y gene count cell_id roi  <layer>_K1 <layer>_P1 .. (_K3/_P3 for decode layers)

Base table: `punkst export-pmtiles --in genes_all.pmtiles --tile-size 500 [--extract-region-geojson roi]`
on the genes PMTiles the Catalog references (a local Catalog directory, or a public bucket: punkst reads
s3:// URLs directly and fetches only the tiles it needs). It carries every built-in decode as
`<decode_id>_K1..P3`. With `genes` and no ROI, the smaller `genes_bin<N>.pmtiles` are used.
Coordinates are quantized by the PMTiles encoding at the archive's max zoom (extent 4096): zoom 18 gives a
0.0373 µm grid (the gene bins), zoom 19 a 0.0187 µm grid (genes_all of dense Catalogs, which cartloader's
tippecanoe run extends to zoom 19). Raw FICTURE2 outputs are not read (docs/adr/0001).

Joined afterwards: '<cell>-cell' layers on `cell_id` (the cells PMTiles `topK`), or by position (point
in polygon on the boundaries PMTiles, attach_polygon_layer) for square-bin models (SpaceRanger
sq016/sq008) and for cell models of a Dataset whose molecules carry no cell ids (Visium HD). Match
rates are logged and kept in `df.attrs["joins"]`. Missing labels are K = -1, P = 0.

Per-molecule labels from elsewhere (e.g. a TopACT table) join on molecule_key (the PMTiles quantization
cell of (x, y) plus gene, computed identically from raw and exported coordinates), with nn_match as the
one-to-one nearest-neighbour fallback. molecule_key must use the max zoom of the archive the coordinates came
from (zoom=18 or 19): keys of a zoom-19 genes_all export and of a zoom-18 gene-bin export do not agree.

Extracts are cached under <cache>/extracts/<dataset key>/<sample>/<key>/ (cache = paths.cache_dir(); dataset
key = Sample id + hash of its catalog location (dataset_key); key = roi_hash, or 'all' for the whole sample): genes_all.tsv/.index and genes_bin<N>.*, <cell>-cells.*,
<model>-hex.tsv, <cell>-boundaries.tsv (also the polygons of attach_polygon_layer), plus roi.geojson.
Delete a directory (or call clear_cache) to re-extract; `refresh=True` re-runs the tools.

PMTiles references go to punkst as s3:// URLs and to pmpoint as their public https:// form.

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
"""

import difflib
import hashlib
import json
import logging
import os
import shutil
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import layers as laymod, paths, roi as roimod, tools
from cartoagent.dataset import MAX_GENE_BINS, fetch, is_remote, offline, require_online, to_https, to_s3
from cartoagent.errors import UserFixableError
from cartoagent.tsv import read_header, read_tsv

log = logging.getLogger("cartoagent")

BASE_COLS = ["x", "y", "gene", "count", "cell_id"]
TILE_SIZE = 500
CELL_MARGIN = 60.0          # µm around an ROI when fetching cell labels (cells straddle the edge)
LABEL_MIN_FRAC = 0.5        # below this labelled fraction a cells PMTiles' topK is treated as missing
PMT_BOUND = 20037508.3428   # pmpoint EPSG_3857_bound
PMT_ZOOM = 18               # default max zoom of genes PMTiles (gene bins; genes_all of dense Catalogs: 19)
PMT_STEP = 2.0 * PMT_BOUND / 2 ** (PMT_ZOOM + 12)   # quantization step at zoom 18, extent 4096
SOURCES = ("auto", "pmtiles")   # molecule table sources; only the Catalog's PMTiles remain (ADR 0001)
SQUARE_TOL = 0.01           # µm slack of the point-in-square test (squares are centre +- half side, axis-aligned)
NO_CELL = ("UNASSIGNED", "", "nan", "NA", "-1")   # cell_id values meaning "not in a cell"
POLY_COLS = ("X", "Y", "Vertices", "topK", "count", "")   # export-polygon columns that are not the polygon id
RENAME = {"X": "x", "Y": "y", "feature": "gene", "Feature": "gene"}   # tool header -> table column


# ---------------------------------------------------------------- cache / regions / tool inputs

def cache_root():
    """Root of the extract cache (next to the remote-file cache `<cache>/remote/`)."""
    return paths.cache_dir() / "extracts"


def dataset_key(ds):
    """Cache folder name of a Dataset Sample: '<Sample id>-<hash of its catalog.yaml location>'. Never a Runbook
    Alias (which may name different Datasets in different Runbooks); the location hash keeps two Catalogs with
    one id apart (e.g. a local cartloader re-run of a CartoStore Dataset), and a Sample opened by its own id or
    through its Multi-sample dataset shares one folder."""
    sid = ds.sample_id() if hasattr(ds, "sample_id") else (getattr(ds, "id", None) or ds.name)
    loc = ds.sample_catalog_url() if hasattr(ds, "sample_catalog_url") else getattr(ds, "catalog_url", None)
    if loc is None:
        return safe_name(sid)
    loc = to_s3(loc) if is_remote(loc) else str(Path(loc).resolve())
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
            roimod.write_roi(d / "roi.geojson", self.roi.geom, self.roi.name, self.roi.color,
                             self.roi.props.get("catalogId", ""))
        return d

    def geojson(self, ds):
        """GeoJSON path accepted by punkst/pmpoint, or None for the whole sample."""
        if self.roi is None:
            return None
        # dry-run: a temp copy (if one is needed at all) instead of a cache stub
        return roimod.tool_geojson(self.roi, tmpdir=None if tools.is_dry_run() else self.dir(ds))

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


def _publish(tmp_prefix, prefix, exts):
    """Atomically move <tmp>.<ext> -> <prefix>.<ext> once a tool has finished."""
    for e in exts:
        os.replace(f"{tmp_prefix}{e}", f"{prefix}{e}")


def _cached_run(cmd_fn, prefix, exts=(".tsv", ".index"), refresh=False):
    """Run cmd_fn(tmp_prefix) unless <prefix><ext> all exist. Returns False in dry-run."""
    if _have(prefix, exts) and not refresh:
        log.debug("cache hit: %s", prefix)
        return True
    tmp = f"{prefix}.tmp{os.getpid()}"
    tools.run(cmd_fn(tmp))
    if tools.is_dry_run():
        return False
    _publish(tmp, prefix, exts)
    return True


# ---------------------------------------------------------------- reading

def read_table(path, columns=None):
    """Read a punkst/pmpoint TSV by header name, normalizing X/Y/feature/Feature -> x/y/gene.
    columns: normalized names to keep (missing ones raise)."""
    hdr = read_header(path)
    norm = [RENAME.get(c, c) for c in hdr]
    # segmentation-free platforms (e.g. Visium HD) have no cell_id column: add it as all-missing
    no_cell = columns is not None and "cell_id" in columns and "cell_id" not in norm
    if no_cell:
        columns = [c for c in columns if c != "cell_id"]
    if columns is not None:
        missing = [c for c in columns if c not in norm]
        if missing:
            raise UserFixableError(f"{path}: missing columns {missing}; has {norm}")
    dtype = {}
    for raw, c in zip(hdr, norm):
        if columns is not None and c not in columns:
            continue
        if c in ("x", "y"):
            dtype[raw] = "float64"
        elif c in ("gene", "cell_id"):
            dtype[raw] = "category"
        elif c == "count":
            dtype[raw] = "int32"
        elif c.endswith(("_K1", "_K2", "_K3")) or c in ("K1", "K2", "K3"):
            # empty for unlabelled molecules AND for every molecule of a tile punkst dropped the column of:
            # read as NaN, stored as -1 below; callers reading decode labels run check_export_labels
            dtype[raw] = "float32"
        elif c.endswith(("_P1", "_P2", "_P3")) or c in ("P1", "P2", "P3"):
            dtype[raw] = "float32"
    use = None if columns is None else [h for h, c in zip(hdr, norm) if c in columns]
    # low_memory=True: chunked parsing (low_memory=False tokenizes every column of the file at once,
    # 5+ GB for a whole-sample genes_all export); dtypes are explicit so chunking is safe
    df = read_tsv(path, usecols=use, dtype=dtype, low_memory=True)
    df = df.rename(columns=dict(zip(hdr, norm)))
    for c in df.columns:
        if c.endswith(("_K1", "_K2", "_K3")) or c in ("K1", "K2", "K3"):
            df[c] = df[c].fillna(-1).astype("int16")
    if no_cell:
        df["cell_id"] = pd.Categorical.from_codes(np.full(len(df), -1, dtype=np.int8), ["UNASSIGNED"])
    return df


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
        c = ["punkst", "export-pmtiles", "--in", punkst_src(ref), "--tile-size", TILE_SIZE, "--out", out]
        if geo is not None:
            c += ["--extract-region-geojson", geo]
        if bounds is not None:
            c += ["--xmin", bounds[0], "--ymin", bounds[1], "--xmax", bounds[2], "--ymax", bounds[3]]
        return c

    ok = _cached_run(cmd, prefix, refresh=refresh)
    return prefix if ok else None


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

GENES_ALL_WARN = 0.95       # kept fraction below this: a warning (provenance, --json 'genes_all_kept')
GENES_ALL_FAIL = 0.50       # kept fraction below this: exit 4 unless ALLOW_INCOMPLETE_ENV=1
ALLOW_INCOMPLETE_ENV = "CARTOAGENT_ALLOW_INCOMPLETE_GENES_ALL"
CHECK_ZOOM = 18             # the box is one tile at this zoom (the genes_bin<N> files' max zoom)
CHECK_TILE_UM = 2.0 * PMT_BOUND / 2 ** CHECK_ZOOM   # 152.87 µm
CHECK_MIN_MOLECULES = 100   # a probe tile with fewer molecules (genes_all + first gene bin) is glass: try the next
CHECK_FILE = "genes_all_check.json"
CHECK_KEY = "genes_all_check"   # cache folder of the check's tile exports
CHECK_VERSION = 2           # bump when the cached record changes shape (older records are measured again)
CHECK_PARALLEL = 4          # tile exports run at once by the check (a 50-bin Catalog has 51)
CHECK_RETRIES = 2           # extra attempts of a failed tile export (remote reads fail now and then)
LABEL_MIN_UNLABELLED = 10   # an export with fewer unlabelled molecules than this is never flagged (a few are normal)
PMTILES_MAGIC = b"PMTiles"
_UNCHECKED_WARN = ("offline", "empty", "tool_failed")   # reasons a check could not run that deserve a warning
PUNKST_DROP = ("punkst export-pmtiles writes a <decode_id>_K1 column empty for every molecule of a tile when that "
               "tile mixes integer and string ('NA') values in the column (a punkst issue; the PMTiles tiles carry "
               "the labels)")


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
    tmp = p.with_suffix(f".tmp{os.getpid()}")
    tmp.write_text(json.dumps(tools.json_safe(allrec), indent=1) + "\n")
    os.replace(tmp, p)


def _export_sum(prefix, decode_ids=None):
    """(molecule count, {decode id: labelled count (K1 non-empty and >= 0)}) of one export (molecules = sum of
    `count`), for every decode column or only `decode_ids` (ids without a column are left out). A 0-byte export
    (nothing in the box) is (0, {})."""
    path = f"{prefix}.tsv"
    if Path(path).stat().st_size == 0:
        return 0.0, {}
    hdr = [RENAME.get(h, h) for h in read_header(path)]
    dec = [h[:-3] for h in hdr if h.endswith("_K1") and (decode_ids is None or h[:-3] in set(decode_ids))]
    cols = ["count"] + [f"{d}_K1" for d in dec]
    df = read_tsv(path, usecols=[h for h in read_header(path) if RENAME.get(h, h) in cols], dtype="float64")
    df = df.rename(columns=RENAME)
    cnt = df["count"].to_numpy()
    return float(cnt.sum()), {d: float(cnt[df[f"{d}_K1"].to_numpy() >= 0].sum()) for d in dec}


def label_shares(df, decode_ids, prefix=""):
    """{decode id: (labelled molecules, molecules)} of a table read with read_table (molecules = sum of `count`;
    labelled: K1 >= 0, i.e. non-empty). Columns are `<prefix><decode id>_K1` (prefix '' for raw export columns)."""
    cnt = df["count"].to_numpy(dtype=float) if "count" in df.columns else np.ones(len(df))
    tot = float(cnt.sum())
    return {i: (float(cnt[df[f"{prefix}{i}_K1"].to_numpy() >= 0].sum()), tot)
            for i in decode_ids if f"{prefix}{i}_K1" in df.columns}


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
            tmp = side.with_suffix(f".tmp{os.getpid()}")
            tmp.write_text(json.dumps({"stamp": stamp, "shares": have}) + "\n")
            os.replace(tmp, side)
    return {i: tuple(have[i]) for i in decode_ids if i in have}


def check_export_labels(ds, source, shares, enforce=True):
    """Act on the decode-label shares of one export that is read for decode Layers (label_shares /
    export_label_shares: {decode id: (labelled, molecules)}). Raw PMTiles tiles are labelled on about 99.9% of
    their molecules, so a low share means punkst dropped the column for some tiles (PUNKST_DROP). Below
    GENES_ALL_WARN: a warning; with enforce, below GENES_ALL_FAIL: UserFixableError (exit 4) unless
    CARTOAGENT_ALLOW_INCOMPLETE_GENES_ALL=1. Exports with fewer than LABEL_MIN_UNLABELLED unlabelled molecules
    are never flagged. Returns {decode id: labelled share (None for an empty export)}."""
    out, low = {}, {}
    for i, (lab, tot) in shares.items():
        out[i] = round(lab / tot, 6) if tot > 0 else None
        if tot > 0 and tot - lab >= LABEL_MIN_UNLABELLED and out[i] < GENES_ALL_WARN:
            low[i] = out[i]
    if not low:
        return out
    name = f"{ds.name}/{ds.sample}"
    lst = ", ".join(f"{i} {f:.1%}" for i, f in low.items())
    allow = _allow_incomplete()
    bad = {i: f for i, f in low.items() if f < GENES_ALL_FAIL}
    if enforce and bad and not allow:
        raise UserFixableError(
            f"{name}: most molecules read from {Path(str(source)).name} have no decode label (labelled: {lst}; "
            f"{source}). Molecule counts are complete; the labels are lost on export: {PUNKST_DROP}. The "
            f"genes_bin<N>.pmtiles are affected the same way, so cartoagent has no complete source for these "
            f"labels here and will not read them as 'unlabelled'. Try a region on other tiles, or set "
            f"{ALLOW_INCOMPLETE_ENV}=1 to read them anyway and say in the report that the labels are partial.")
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
    integer on 152,853 of 152,856 features, the string 'NA' on 3). But `punkst export-pmtiles` writes a decode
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
            f"{PUNKST_DROP}. The genes_bin<N>.pmtiles are affected the same way, so cartoagent has no complete "
            f"source for these labels. To use them anyway, set {ALLOW_INCOMPLETE_ENV}=1 and say in the report that "
            f"the labels are partial.")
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


def _cell_label_table(ds, layer, region, refresh):
    """(DataFrame cell_id K, source description) for a '-cell' layer: a cell_id/topK table when the
    Catalog references one (ds.cell_clusters), else the cells PMTiles over the region + CELL_MARGIN; when
    those carry no labels (cartloader cells PMTiles have an empty topK), the boundaries PMTiles labels."""
    mid = layer.model
    table = ds.cell_clusters(mid)
    if table is not None:
        df = read_tsv(fetch(table), dtype={"cell_id": str})
        kcol = "topK" if "topK" in df.columns else df.columns[-1]
        return pd.DataFrame({"cell_id": df["cell_id"], "K": df[kcol]}), str(table)
    ref = ds.cells_pmtiles(mid)
    if ref is None:
        raise UserFixableError(f"no cell labels for {mid} (the Catalog references no cells PMTiles)")
    bounds = region.bounds(CELL_MARGIN)
    name = f"{mid}-cells.box{int(CELL_MARGIN)}" if bounds else f"{mid}-cells"
    p = export_pmtiles(ds, region, ref, name=name, refresh=refresh, bounds=bounds)
    if p is None:
        return pd.DataFrame({"cell_id": [], "K": []}), str(ref)
    df = read_tsv(f"{p}.tsv", dtype={"cell_id": str})
    k = df["topK"] if "topK" in df.columns else pd.Series(np.nan, index=df.index)
    k, lut, src = _fill_from_boundaries(ds, mid, region, df["cell_id"], k, refresh)
    # cells PMTiles rows first (attach_cell_layer keeps the first labelled row per cell), then every
    # boundaries polygon over the ROI (cells whose centroid lies beyond CELL_MARGIN)
    return pd.DataFrame({"cell_id": np.concatenate([df["cell_id"].astype(str).to_numpy(), lut.index.to_numpy()]),
                         "K": np.concatenate([k.to_numpy(dtype=float), lut.to_numpy(dtype=float)])}), str(src or ref)


def attach_cell_layer(df, ds, layer, region, refresh=False):
    """Add <layer>_K1/_P1 from the cell's own cluster (cell_id join). Returns join stats."""
    lab, src = _cell_label_table(ds, layer, region, refresh)
    lab = lab.dropna().drop_duplicates("cell_id")
    lut = pd.Series(pd.to_numeric(lab["K"], errors="coerce").values, index=lab["cell_id"].astype(str))
    cid = df["cell_id"].astype(str)
    k = cid.map(lut)
    in_cell = ~cid.isin(NO_CELL) & df["cell_id"].notna()
    unresolved = int((in_cell & k.isna()).sum())
    k = k.fillna(-1).astype("int16")
    df[f"{layer.id}_K1"] = k.values
    df[f"{layer.id}_P1"] = (k.values >= 0).astype("float32")
    st = {"layer": layer.id, "how": "cell_id", "source": src, "n_molecules": len(df),
          "in_cell": int(in_cell.sum()), "labeled": int((k >= 0).sum()), "unresolved_cells": unresolved}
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


def _export_boundaries(ds, region, cid, refresh=False):
    """`pmpoint export-polygon --write-vertices` of a model's boundaries PMTiles: the polygons
    intersecting the ROI (whole sample without one) -> cached <dir>/<cid>-boundaries.tsv, or None
    (dry-run). Rows: X Y Vertices <id> topK; one polygon can come back once per tile it touches."""
    ref = ds.boundaries_pmtiles(cid)
    if ref is None:
        raise UserFixableError(f"no boundaries PMTiles for {cid} in {ds.name}/{ds.sample}")
    prefix = region.dir(ds) / f"{cid}-boundaries"
    geo = region.geojson(ds)
    if geo is None:
        log.info("%s: whole-sample polygon export (once, then cached)", cid)

    def cmd(out):
        require_online(ref)
        c = ["pmpoint", "export-polygon", "--in", https_src(ref), "--write-vertices", "--out-tsv", f"{out}.tsv"]
        return c + (["--polygon", geo] if geo is not None else [])

    return prefix if _cached_run(cmd, prefix, exts=(".tsv",), refresh=refresh) else None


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
    """export-polygon TSV -> DataFrame with the id column renamed `id`, K (topK; NA -> -1), X, Y,
    Vertices (str)."""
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
    """Half side (µm) of square polygons, the median over up to n vertex rings (JSON strings)."""
    h = []
    for v in list(vertices)[:n]:
        a = np.asarray(json.loads(v), dtype=float)
        h.append(max(np.ptp(a[:, 0]), np.ptp(a[:, 1])) / 2)
    return float(np.median(h)) if h else float("nan")


def assign_squares(px, py, cx, cy, ck, half, tol=SQUARE_TOL):
    """Square label of each point: the nearest centre in Chebyshev distance, if within half + tol
    (axis-aligned squares, centre +- half: exact point-in-square). Returns (K, square index); -1 where the
    point is in no square."""
    from scipy.spatial import cKDTree
    k = np.full(len(px), -1, dtype=np.int64)
    idx = np.full(len(px), -1, dtype=np.int64)
    if len(px) == 0 or len(cx) == 0:
        return k, idx
    d, i = cKDTree(np.c_[cx, cy]).query(np.c_[px, py], k=1, p=np.inf)
    ok = d <= half + tol
    idx[ok] = i[ok]
    k[ok] = np.asarray(ck)[i[ok]]
    return k, idx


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
    """Polygon label of each point (shapely STRtree, point within polygon). rings: [[x, y], ..] lists;
    pk: label per polygon. A point inside several polygons takes the first one listed. Returns (K, polygon
    index, number of points inside polygons of different labels)."""
    import shapely
    k = np.full(len(px), -1, dtype=np.int64)
    idx = np.full(len(px), -1, dtype=np.int64)
    if len(px) == 0 or len(rings) == 0:
        return k, idx, 0
    polys = rings_to_polygons(rings)
    tree = shapely.STRtree(polys)
    pi, gi = tree.query(shapely.points(np.c_[px, py]), predicate="within")
    order = np.lexsort((gi, pi))
    pi, gi = pi[order], gi[order]
    first = np.r_[True, pi[1:] != pi[:-1]]
    pk = np.asarray(pk)
    idx[pi[first]] = gi[first]
    k[pi[first]] = pk[gi[first]]
    conflict = int(pd.Series(pk[gi]).groupby(pi).nunique().gt(1).sum()) if len(pi) else 0
    return k, idx, conflict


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
    x, y = df["x"].to_numpy(dtype=float), df["y"].to_numpy(dtype=float)
    key = np.round(x * 100).astype(np.int64) * 4_000_000_000 + np.round(y * 100).astype(np.int64)
    codes, _ = pd.factorize(key, sort=False)
    _, first = np.unique(codes, return_index=True)
    ux, uy = x[first], y[first]
    n_conflict = 0
    if fam == "square":
        half = square_half_side(t["Vertices"])
        k, idx = assign_squares(ux, uy, t["X"].to_numpy(float), t["Y"].to_numpy(float), t["K"].to_numpy(), half)
        how = f"point in square (nearest centre, half side {half:.3f} µm)"
    else:
        rings = [json.loads(v) for v in t["Vertices"]]
        k, idx, n_conflict = assign_polygons(ux, uy, rings, t["K"].to_numpy())
        how = "point in polygon (STRtree within)"
    kk = k[codes].astype("int16")
    df[f"{layer.id}_K1"] = kk
    df[f"{layer.id}_P1"] = (kk >= 0).astype("float32")
    inside = (idx >= 0)[codes]
    cnt = df["count"].to_numpy(dtype=float)
    st = {"layer": layer.id, "how": how, "source": src, "n_molecules": len(df), "n_positions": len(ux),
          "positions_inside": int((idx >= 0).sum()), "in_cell": int(inside.sum()), "labeled": int((kk >= 0).sum()),
          "labeled_count_frac": round(float(cnt[kk >= 0].sum() / max(cnt.sum(), 1)), 6),
          "n_polygons": int(t["id"].nunique()), "unlabeled_polygon_molecules": int((inside & (kk < 0)).sum()),
          "positions_in_conflicting_polygons": n_conflict}
    log.info("%s [%s]: %s; %d/%d positions inside a %s, %d/%d molecules labeled (%.1f%% of the count)%s",
             layer.id, region.name, how, st["positions_inside"], len(ux), "square" if fam == "square" else "cell",
             st["labeled"], len(df), 100 * st["labeled_count_frac"],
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


def _check_source(source):
    if source not in SOURCES:
        raise UserFixableError(f"unknown molecule source '{source}' ({', '.join(SOURCES)}); raw FICTURE2 "
                               "outputs are not read by cartoagent (docs/adr/0001)")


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


def _load_region(ds, region, lays, genes, refresh):
    decodes = [ly for ly in lays if ly.kind == "decode"]
    out_cols = BASE_COLS + [c for ly in lays for c in ly.columns]
    joins, parts = [], []
    want = BASE_COLS + [c for ly in decodes for c in laymod.k_cols(ly.decode_id)]
    for prefix, _ in _base_pmtiles(ds, region, genes, refresh, [ly.decode_id for ly in decodes]):
        if prefix is None:   # dry-run
            return _empty(out_cols + ["roi"]), joins
        hdr = [RENAME.get(h, h) for h in read_header(f"{prefix}.tsv")]
        miss = [ly.decode_id for ly in decodes if f"{ly.decode_id}_K1" not in hdr]
        if miss:
            have = sorted({h[:-3] for h in hdr if h.endswith("_K1")})
            raise UserFixableError(f"{prefix}.tsv has no decode columns for {miss}; has {have}")
        part = _read_base(f"{prefix}.tsv", [c for c in want if c in BASE_COLS or c in hdr])
        # measured on the whole export, before any gene filter: empty K cells are a dropped tile or unlabelled
        labelled = check_export_labels(ds, f"{prefix}.tsv", label_shares(part, [ly.decode_id for ly in decodes]))
        for c in want:   # a decode published with top-1 only (no _K2.._P3): the other slots are empty
            if c not in part.columns:
                part[c] = np.full(len(part), -1, dtype=np.int16) if c[-2] == "K" else np.zeros(len(part), np.float32)
        parts.append(part[[c for c in want if c in part.columns]])
        joins.append({"how": "base", "source": f"{prefix}.tsv", **({"decode_labelled": labelled} if labelled else {})})
    has_ids = all(p.attrs.get("cell_ids", True) for p in parts)
    df = parts[0] if len(parts) == 1 else pd.concat(parts, ignore_index=True)
    df = df.rename(columns={f"{ly.decode_id}_{s}": f"{ly.id}_{s}" for ly in decodes
                            for s in ("K1", "P1", "K2", "P2", "K3", "P3")})
    for ly in lays:
        if ly.kind == "cell" and cell_attach(ds, ly.model, has_ids) == "polygon":
            joins.append(attach_polygon_layer(df, ds, ly, region, refresh))
        elif ly.kind == "cell":
            joins.append(attach_cell_layer(df, ds, ly, region, refresh))
    if genes:
        df = df[df["gene"].isin(genes)].reset_index(drop=True)
        for c in ("gene", "cell_id"):
            if isinstance(df[c].dtype, pd.CategoricalDtype):
                df[c] = df[c].cat.remove_unused_categories()
    df["roi"] = pd.Categorical.from_codes(np.zeros(len(df), dtype=np.int8), [region.name])
    return df[BASE_COLS + ["roi"] + [c for ly in lays for c in ly.columns]], joins


def _explicit_none(layers):
    """True for an explicit empty list/tuple of layers (no labels wanted); None means the default model."""
    return layers is not None and not isinstance(layers, str) and len(layers) == 0


def load_molecules(ds, rois=None, layers=None, genes=None, bbox=None, source="auto", refresh=False):
    """Molecule table for ROI(s) (or bbox, or the whole sample) with the requested layers.

    rois: Roi, list of Roi, or GeoJSON path(s); one extract per ROI, `roi` column = ROI name
    (a molecule inside two overlapping ROIs appears once per ROI). layers: comma list or list of
    ids / Layer objects (None: ds.model; an empty list: no layers, for gene-only or density tables).
    genes: keep only these genes. bbox: (xmin, ymin, xmax, ymax). source: auto | pmtiles (both: the
    Catalog's genes PMTiles; kept so callers can record it). refresh: re-extract even if cached.
    df.attrs: 'layers' (ids), 'source', 'joins' (per-region join stats; base exports read for decode Layers carry
    'decode_labelled', the labelled share measured by check_export_labels: exit 4 below 50%), 'coord_mode',
    'genes_all_kept' (the check_genes_all record, when it ran).
    """
    _check_source(source)
    lays = [] if _explicit_none(layers) else laymod.resolve_many(ds, layers)
    genes = _check_genes(ds, genes)
    frames, joins = [], []
    for reg in regions(rois, bbox):
        df, js = _load_region(ds, reg, lays, genes, refresh)
        frames.append(df)
        joins += [dict(j, roi=reg.name, region_key=reg.key) for j in js]
    out = frames[0] if len(frames) == 1 else pd.concat(frames, ignore_index=True)
    out.attrs.update({"layers": [ly.id for ly in lays], "source": ["pmtiles"], "joins": joins,
                      "coord_mode": "pmtiles"})
    chk = getattr(ds, "_genes_all_check", None)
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


def load_decode(ds, layer, bbox=None, rois=None, refresh=False):
    """One decode layer: columns x y gene count roi <layer>_K1.._P3 of the molecule table (whole sample
    by default). In miniagent this read a local FICTURE2 `.bin`; here it is load_molecules restricted
    to that layer, kept so callers that need only one decode stay unchanged."""
    ly = layer if isinstance(layer, laymod.Layer) else laymod.resolve(ds, layer)
    if ly.kind != "decode":
        raise UserFixableError(f"load_decode needs a decode layer, not '{ly.id}' ({ly.kind})")
    df = load_molecules(ds, rois=rois, layers=[ly], bbox=bbox, refresh=refresh)
    out = df[["x", "y", "gene", "count", "roi"] + ly.columns]
    out.attrs.update(df.attrs)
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
    """pmpoint export-polygon rows are tile-clipped fragments. Fragments of one hexagon share
    every attribute value; union them and use the union centroid as the centre."""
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


def load_hexes(ds, rois=None, model=None, bbox=None, refresh=False):
    """Hexagon results of a model with centre inside each ROI: roi x y topK topP 0..K-1.
    pmpoint export-polygon on the Catalog's hex PMTiles, fragments merged (dedup_hex_fragments),
    then filtered by centre."""
    mid = ds.entry(model)["id"]
    n = ds.n_factors(mid)
    ref = ds.hex_pmtiles(mid)
    if ref is None:
        raise UserFixableError(f"no hexagon PMTiles for {mid} in {ds.name}/{ds.sample}")
    frames = []
    for reg in regions(rois, bbox):
        prefix = reg.dir(ds) / f"{mid}-hex"
        geo = reg.geojson(ds)
        if geo is None:
            log.warning("whole-sample hexagon export from %s (slow for remote archives)", ref)

        def cmd(out, geo=geo):
            require_online(ref)
            c = ["pmpoint", "export-polygon", "--in", https_src(ref), "--write-vertices", "--out-tsv", f"{out}.tsv"]
            return c + (["--polygon", geo] if geo is not None else [])

        if not _cached_run(cmd, prefix, exts=(".tsv",), refresh=refresh):
            frames.append(_empty(["roi", "x", "y", "topK", "topP"]))
            continue
        if Path(f"{prefix}.tsv").stat().st_size == 0:   # export-polygon: 0 bytes when no hexagon meets the ROI
            raw = pd.DataFrame(columns=["X", "Y", "Vertices", "topK", "topP"])
        else:
            raw = read_tsv(f"{prefix}.tsv", dtype={"Vertices": str})
        df = dedup_hex_fragments(raw)
        log.info("%s hexagons [%s]: %d fragments -> %d hexagons", mid, reg.name, len(raw), len(df))
        df = df[reg.contains(df["x"].values, df["y"].values)]
        df = _hex_columns(df.reset_index(drop=True), n)
        df.insert(0, "roi", reg.name)
        df.attrs["source"] = str(ref)
        frames.append(df)
    out = frames[0] if len(frames) == 1 else pd.concat(frames, ignore_index=True)
    out.attrs["model"] = mid
    return out


# ---------------------------------------------------------------- cells

def load_cells(ds, rois=None, cell_model=None, bbox=None, refresh=False):
    """Cell centroids inside each ROI: roi cell_id x y K name. Source: the cells PMTiles (punkst
    export-pmtiles), else a cell_id/X/Y/topK table the Catalog references (ds.cell_xy), else (square
    models, which have no centroid layer) the centres of the boundaries polygons."""
    cid = ds.cell_entry(cell_model)["id"]   # several cell models and none given: AmbiguousError (exit 3)
    names = ds.factor_names(f"{cid}-cell")
    ref = ds.cells_pmtiles(cid)
    xy = ds.cell_xy(cid) if ref is None else None
    if ref is None and xy is None and ds.boundaries_pmtiles(cid) is not None:
        bnd = load_boundaries(ds, rois=rois, cell_model=cid, bbox=bbox, refresh=refresh)
        keep = np.zeros(len(bnd), dtype=bool)
        for reg in regions(rois, bbox):
            m = (bnd["roi"] == reg.name).to_numpy()
            keep[m] = reg.contains(bnd["x"].to_numpy()[m], bnd["y"].to_numpy()[m])
        res = bnd.loc[keep, ["roi", "cell_id", "x", "y", "K", "name"]].reset_index(drop=True)
        res["name"] = res["name"].where(res["K"] >= 0, "NA")
        res.attrs.update(cell_model=cid, source=bnd.attrs.get("source"))
        return res
    frames = []
    for reg in regions(rois, bbox):
        if ref is not None:
            p = export_pmtiles(ds, reg, ref, name=f"{cid}-cells", refresh=refresh)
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
    res.attrs.update(cell_model=cid, source=str(ref if ref is not None else xy))
    return res


def load_boundaries(ds, rois=None, cell_model=None, bbox=None, refresh=False):
    """Cell (or square) polygons intersecting each ROI (pmpoint export-polygon): roi cell_id K name x y
    (centroid) area vertices (JSON [[x, y], ..], exterior ring). cell_id is the polygon id (`cell_id`, or
    `barcode` for SpaceRanger squares). Copies of one polygon exported from several tiles are merged:
    squares by dropping duplicate ids, cells by a union of the pieces (largest piece kept). K = -1 for a
    polygon without a cluster (topK NA)."""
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
