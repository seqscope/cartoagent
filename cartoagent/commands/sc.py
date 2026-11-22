"""`cartoagent sc mex`: segmented cells (or square pseudo-cells) of a Dataset as single-cell data (10x MEX), built
from the molecules of its Catalog, or (fic route) from a local Run directory's cell x gene sparse TSV.

Per Sample, in OUT/<sample>/:
  barcodes.tsv.gz features.tsv.gz matrix.mtx.gz   genes x cells integer counts (barcode = cell_id, or '<ix>_<iy>'
                                                  for a pseudo-cell: the square [ix*B, (ix+1)*B) x [iy*B, (iy+1)*B))
  cells.tsv.gz         barcode x y label label_name n_counts n_genes   (x, y = count-weighted mean position of the
                       cell's molecules inside the region; label NA = no label)
  cell_factors.tsv.gz  with -l: barcode <layer>_<K> .. <layer>_missing = counts of the cell's molecules by their
                       top factor (K1) in each layer
  summary.tsv label_counts.tsv sc_mex.provenance.json
and OUT/summary.tsv, OUT/label_counts.tsv (every Sample of the run) and OUT/sc_mex.provenance.json.

Molecules: `punkst export-pmtiles` of the Sample's genes_all.pmtiles (molecules.export_genes_all; with --zoom, that
zoom level), one export per ROI, or with --whole one per horizontal strip of the Sample's bbox; each chunk is read,
summed per cell and dropped, so memory follows the matrix, not the molecule count (a whole Xenium Sample is about
1e8 rows). A molecule counts once: strips keep y in [lo, hi), and a molecule inside several ROIs goes to the first.
Cells cut by a strip edge are summed back. Molecules without a cell_id are counted in `molecules_not_in_cell`.

Cells: the molecules' cell_id. Datasets whose molecules carry no cell_id (Visium HD), or --bin-um B, use B x B µm
square pseudo-cells on a grid anchored at x = y = 0 (default B = 8 when there is no cell_id).
Labels: the '<cell model>-cell' layer (molecules.attach_cell_layer: the cells PMTiles topK, the boundaries
PMTiles when those are empty; or point in polygon for square-bin models and segmentation-free Datasets), read as
the label holding most of the cell's labelled counts (one label per real cell; a pseudo-cell takes its majority).

Checks: the summed cell counts equal the counts of the molecules in cells, and the matrix read back from disk
equals the counts of the kept cells (cells with fewer than --min-tx counts are dropped and reported); a mismatch
is exit 5. The export zoom is recorded; below the archive's max zoom the molecules are a subsample, the run warns
and the matrix is marked not for per-cell DE (singlecell.require_full_resolution).
Routes (--source, docs/adr/0010; `route` in summary.tsv and the provenance):
  pmtiles  the molecule chunks above (every -r / --whole / --bin-um / --zoom / -l combination).
  fic      the sptsv route of a Run directory: `spatula sptsv2mex --tsv <s>.<c>.sptsv.tsv --json <s>.<c>.sptsv.json`
           (the cell x gene counts FICTURE2's cell pipeline wrote), then the same MEX layout (barcodes and genes
           sorted, genes without counts dropped, cells below --min-tx dropped), labels from `<s>.<c>.leiden.tsv.gz`
           (the cluster of each cell, which every molecule of the cell carries in '<c>-cell'), x, y from
           `<s>.<c>.sptsv.cell.metadata.tsv` (the mean molecule position, as the molecule route) or else the
           `<s>.<c>.leiden.xy.tsv.gz` centroid. Checks: the matrix sums to the sptsv cell totals and, when present,
           to `<s>.<c>.sptsv.feature.counts.tsv` per gene (exit 5 otherwise). Whole Samples of real cells only.
           The sptsv is the per-cell table FICTURE2 made, and it holds only the cells and genes that passed its
           filter (spatula pixel2sptsv: genes under --min-feature-count counts in cells dropped first, then cells
           under --min-cell-count counts over the kept genes). The values are read from the command in the run's
           own Makefiles (FicSample.sptsv_filter; 'filter unknown' when it is not there) and stated in the output,
           the provenance (notes.sptsv_filter) and summary, with the cells and genes of the table against every cell
           with molecules in `<s>.tiled.tsv` and every gene in `<s>.tiled.features.tsv`. The counts of every cell it
           has are the molecule route's (checked on a Xenium run: identical per cell x gene); --source pmtiles
           builds the table from every cell.
  auto (default) is fic for `--whole` without --bin-um, --zoom or -l when the Run directory has the sptsv, else
  pmtiles. (Ported from miniagent commands/sc.py; labels and checks as there.)
"""

import gzip
import json
import logging
import os
import time
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import fic as ficmod, layers as laymod, molecules as M, raster, roi as roimod
from cartoagent import singlecell as SC, tools
from cartoagent.cli import add_group, echo, stripped
from cartoagent.dataset import is_remote, open_from_args, require_online
from cartoagent.errors import AmbiguousError, CartoagentError, ToolFailure, UserFixableError
from cartoagent.tsv import read_header, write_tsv

log = logging.getLogger("cartoagent")

AUTO_BIN_UM = 8.0       # pseudo-cell side when the molecules carry no cell_id (Space Ranger's 8 µm bin, about a cell)
STRIP_PAD = 1.0         # µm added around each strip export; the strip filter is exact
LABEL = "__label__"     # accumulator key of the label layer
NOT_FOR_DE = "not for per-cell DE"
SUMMARY_COLS = ["sample", "mode", "route", "cell_model", "bin_um", "region", "n_cells", "n_genes", "counts", "n_labelled",
                "frac_labelled", "molecules_in_cell", "molecules_not_in_cell", "cells_below_min_tx",
                "counts_below_min_tx", "molecule_rows", "export_zoom", "max_zoom", "subsampled", "for_per_cell_de",
                "catalog_total_count", "status", "dir"]


def register(subparsers):
    sub = add_group(subparsers, "sc", help="segmented cells (or square pseudo-cells) as single-cell data: mex",
                    description="Segmented cells, or square pseudo-cells, of a Dataset as single-cell data built "
                                "from the molecules of its Catalog.")
    p = sub.add_parser(
        "mex", help="cells x genes counts (10x MEX) and a cells table per Sample, from the Catalog's molecules",
        description="Sum the molecules of each Sample (genes_all.pmtiles, exported per ROI or in strips with "
                    "--whole) per segmented cell (cell_id), or per B x B µm square pseudo-cell for Datasets "
                    "without cell ids or with --bin-um, and write OUT/<sample>/ barcodes.tsv.gz, features.tsv.gz, "
                    "matrix.mtx.gz, cells.tsv.gz (barcode x y label label_name n_counts n_genes), "
                    "cell_factors.tsv.gz (with -l), summary.tsv, label_counts.tsv and provenance. The matrix sum "
                    "is checked against the molecule counts (exit 5 on a mismatch).")
    g = p.add_argument_group("dataset")
    ref_help = ("Dataset: an Alias of the active Runbook, a CartoStore Dataset or Multi-sample dataset id, a local "
                "catalog.yaml / multi-catalog.yaml (or its directory), a local Run directory (fic/ and cartl/), or an "
                "s3:// / https:// Catalog URL")
    g.add_argument("dataset_pos", nargs="?", metavar="DATASET", type=stripped, help=ref_help)
    g.add_argument("--dataset", "-d", type=stripped, help="the Dataset, as an option (same forms as DATASET)")
    g.add_argument("--samples", "--sample", "-s", dest="samples", default="all", type=stripped,
                   help="Samples to convert: 'all' (default: every Sample) or a comma list of Sample keys or ids")
    g.add_argument("--runbook", type=stripped, default=None,
                   help="Runbook whose Aliases name Datasets (default: $CARTOAGENT_RUNBOOK, or the Runbook "
                        "OUT lies in, else the Runbook the current folder lies in)")
    g.add_argument("--cell-model", type=stripped, default=None,
                   help="cell or square-bin model whose '<model>-cell' labels the cells (default: the Sample's only "
                        "cell model; asks when there are several). With pseudo-cells it labels each square by "
                        "majority and is used only when given or when the Sample has one cell model")
    r = p.add_argument_group("region (one of -r or --whole)")
    r.add_argument("--roi", "-r", action="append", default=[],
                   help="ROI GeoJSON (repeatable; one Sample only). A molecule inside several ROIs counts once")
    r.add_argument("--whole", action="store_true",
                   help="the whole Sample, exported in horizontal strips of --strip-um and summed chunk by chunk")
    r.add_argument("--allow-remote-whole", action="store_true",
                   help="allow --whole on a remote Catalog (streams the whole genes_all.pmtiles: about 1e8 "
                        "molecules for a whole Xenium Sample)")
    r.add_argument("--strip-um", type=float, default=500.0,
                   help="--whole: strip height in µm (default 500; smaller strips use less memory)")
    r.add_argument("--keep-strips", action="store_true",
                   help="--whole: keep the strip exports in the extract cache (default: delete each after use)")
    p.add_argument("--layers", "-l", action="append", default=[],
                   help="layer(s) whose top factor (K1) counts per cell go to cell_factors.tsv.gz; repeatable or a "
                        "comma list, e.g. -l t12-f48 -l xeniumranger-cell")
    p.add_argument("--bin-um", type=float, default=None,
                   help="use B x B µm square pseudo-cells even when the molecules carry cell ids (default: cells "
                        f"from cell_id; {AUTO_BIN_UM:g} µm squares, Space Ranger's 8 µm bin size, for Datasets "
                        "without cell ids)")
    p.add_argument("--min-tx", type=int, default=5,
                   help="drop cells with fewer counts than this (default 5: a conventional low-count floor, not tuned "
                        "on any Dataset; the number dropped is reported in the summary)")
    p.add_argument("--zoom", type=int, default=None,
                   help="export this zoom level of genes_all.pmtiles (default: its max zoom, every molecule). Below "
                        "the max zoom the molecules are a subsample: quick per-cell factor composition only, "
                        "marked not for per-cell DE")
    p.add_argument("--source", choices=M.SOURCES, default="auto",
                   help="where the cell x gene counts come from: auto (for --whole on segmented cells without "
                        "--bin-um, --zoom or -l, the per-cell table FICTURE2 made in a Run directory, when it has "
                        "one: it keeps only the cells and genes that passed its count filter, as the output states; "
                        "otherwise the Catalog's molecules), pmtiles (the Catalog's molecules, every cell; "
                        "reproduces the public numbers), fic (only FICTURE2's per-cell table; exit 4 when it is "
                        "missing)")
    p.add_argument("--force", action="store_true", help="rebuild Samples whose OUT/<sample>/ already holds a MEX")
    p.add_argument("--refresh", action="store_true", help="re-run the exports even when cached")
    p.add_argument("--out", "-o", required=True, help="output folder (one sub-folder per Sample)")
    p.set_defaults(func=run_mex)


# ---------------------------------------------------------------- samples and settings

def _all_samples(args):
    try:
        ds = open_from_args(args, sample=None)
    except AmbiguousError as e:
        if not getattr(e, "needs_sample", False) or e.choices is None:
            raise
        return list(e.choices)
    return list(ds.samples)


def _samples(args):
    spec = (args.samples or "all").strip()
    if spec.lower() == "all":
        return _all_samples(args)
    want = list(dict.fromkeys(x.strip() for x in spec.split(",") if x.strip()))
    if not want:
        raise UserFixableError("--samples: give 'all' or a comma list of Samples")
    return want


def _layer_spec(args):
    ids = [x.strip() for s in args.layers for x in str(s).split(",") if x.strip()]
    return ",".join(dict.fromkeys(ids))


def genes_max_zoom(ds):
    """Max zoom of the Sample's genes_all.pmtiles (go-pmtiles header), or None when it cannot be read."""
    ref = ds.genes_pmtiles()
    if ref is None:
        return None
    try:
        z = raster.header(ref).get("maxzoom")
    except (CartoagentError, OSError, ValueError) as e:
        log.info("cannot read the max zoom of %s: %s", ref, e)
        return None
    return int(z) if z is not None else None


def zoom_status(zoom, max_zoom):
    """(export_zoom, subsampled): no --zoom exports the max zoom (every molecule); a lower zoom is a subsample, and
    a zoom with an unknown max zoom is treated as one."""
    if zoom is None:
        return max_zoom, False
    if max_zoom is not None and zoom > max_zoom:
        raise UserFixableError(f"--zoom {zoom}: genes_all.pmtiles has tiles up to zoom {max_zoom}")
    return int(zoom), max_zoom is None or zoom < max_zoom


# ---------------------------------------------------------------- molecule chunks

def export_base(ds, region, zoom=None, refresh=False):
    """Cached genes_all export of a region (prefix of <prefix>.tsv/.index; None in dry-run). zoom None: the
    archive's max zoom, the same export load_molecules reads; otherwise `punkst export-pmtiles --zoom`."""
    if zoom is None:
        return M.export_genes_all(ds, region, refresh=refresh)
    ref = ds.genes_pmtiles()
    if ref is None:
        raise UserFixableError(f"{ds.name}/{ds.sample}: the Catalog references no genes_all.pmtiles")
    M.check_genes_all(ds)   # molecules kept by genes_all (cached per Dataset); the export below skips export_genes_all
    prefix = region.dir(ds) / f"genes_all.z{int(zoom)}"
    if all(Path(f"{prefix}{e}").exists() for e in (".tsv", ".index")) and not refresh:
        return prefix
    geo = region.geojson(ds)
    require_online(ref)
    tmp = f"{prefix}.tmp{os.getpid()}"
    cmd = ["punkst", "export-pmtiles", "--in", M.punkst_src(ref), "--tile-size", M.TILE_SIZE, "--out", tmp,
           "--zoom", int(zoom)]
    tools.run(cmd + (["--extract-region-geojson", geo] if geo is not None else []))
    if tools.is_dry_run():
        return None
    for e in (".tsv", ".index"):
        os.replace(f"{tmp}{e}", f"{prefix}{e}")
    return prefix


def read_chunk(prefix, decodes):
    """(molecule table x y gene count cell_id <layer>_K1 for each decode layer, has_cell_ids) of an export;
    has_cell_ids is None for an empty export without a header."""
    path = f"{prefix}.tsv"
    hdr = [M.RENAME.get(h, h) for h in read_header(path)] if Path(path).stat().st_size else []
    if not [h for h in hdr if h]:   # empty export without a header: says nothing about cell ids
        cols = M.BASE_COLS + [f"{ly.id}_K1" for ly in decodes]
        return pd.DataFrame({c: pd.Series(dtype=float) for c in cols}), None
    miss = [ly.decode_id for ly in decodes if f"{ly.decode_id}_K1" not in hdr]
    if miss:
        have = sorted({h[:-3] for h in hdr if h.endswith("_K1")})
        raise UserFixableError(f"{path} has no decode columns for {miss}; has {have}")
    df = M.read_table(path, M.BASE_COLS + [f"{ly.decode_id}_K1" for ly in decodes])
    df = df.rename(columns={f"{ly.decode_id}_K1": f"{ly.id}_K1" for ly in decodes})
    return df, "cell_id" in hdr


def attach(df, ds, layer, region, has_ids, refresh=False):
    """Add <layer>_K1 of a '-cell' layer to a molecule chunk (cell_id join or point in polygon)."""
    if M.cell_attach(ds, layer.model, has_ids) == "polygon":
        return M.attach_polygon_layer(df, ds, layer, region, refresh)
    return M.attach_cell_layer(df, ds, layer, region, refresh)


def strip_regions(bbox, strip_um):
    """[(Region, lo, hi)] horizontal strips over bbox (xmin, ymin, xmax, ymax); a molecule belongs to the strip
    with lo <= y < hi (the first strip starts at -inf, the last ends at +inf). Each Region is the strip padded by
    STRIP_PAD, so the export covers the edges."""
    if not strip_um or strip_um <= 0:
        raise UserFixableError(f"--strip-um must be > 0, got {strip_um}")
    x0, y0, x1, y1 = (float(v) for v in bbox)
    edges = list(np.arange(y0, y1, float(strip_um))) + [y1]
    if len(edges) < 2 or edges[-1] <= edges[-2]:
        edges = edges[:-1] if len(edges) > 2 else [y0, max(y1, y0 + float(strip_um))]
    out = []
    n = len(edges) - 1
    for i in range(n):
        a, b = float(edges[i]), float(edges[i + 1])
        box = roimod.rect(x0 - STRIP_PAD, a - STRIP_PAD, x1 + STRIP_PAD, b + STRIP_PAD)
        reg = M.Region(f"strip{i}", roimod.Roi(f"strip{i}", box))
        out.append((reg, -np.inf if i == 0 else a, np.inf if i == n - 1 else b))
    return out


def _region_cache(ds, reg):
    return M.cache_root() / M.dataset_key(ds) / M.safe_name(ds.sample) / reg.key


# ---------------------------------------------------------------- one Sample

class _Builder:
    """Streams molecule chunks of one Sample into a CellAccumulator."""

    def __init__(self, ds, lays, bin_um, cell_model_arg, refresh):
        self.ds, self.lays, self.bin_um, self.refresh = ds, lays, bin_um, refresh
        self.cell_model_arg = cell_model_arg
        self.mode = None            # 'cells' | 'squares' (decided on the first chunk)
        self.label_layer = None
        self.cell_model = None
        self.acc = None
        self.joins = []
        self.rows = 0
        self.total = 0
        self.in_cell = 0

    def _start(self, has_ids):
        ds = self.ds
        if self.bin_um is None and not has_ids:
            self.bin_um = AUTO_BIN_UM
            log.warning("%s/%s: the molecules carry no cell_id; using %g µm square pseudo-cells (--bin-um)",
                        ds.name, ds.sample, self.bin_um)
        self.mode = "squares" if self.bin_um is not None else "cells"
        cm = None
        if self.mode == "cells" or self.cell_model_arg:
            try:
                cm = ds.cell_entry(self.cell_model_arg)["id"]
            except AmbiguousError:
                raise
            except UserFixableError as e:
                log.warning("%s: cells are left without labels", e)
        elif ds.cell_model:
            cm = ds.cell_model
        else:
            log.info("%s/%s: pseudo-cells without labels (pass --cell-model to label them by majority)",
                     ds.name, ds.sample)
        if cm is not None:
            self.cell_model = cm
            self.label_layer = laymod.resolve(ds, f"{cm}-cell")
        n = {ly.id: _n_labels(ly) for ly in self.lays}
        if self.label_layer is not None:
            n[LABEL] = _n_labels(self.label_layer)
        self.n_labels = n
        self.acc = SC.CellAccumulator([ly.id for ly in self.lays] + ([LABEL] if self.label_layer else []))

    def add(self, df, has_ids, region, keep=None):
        """Sum one chunk (keep: boolean mask of the molecules that belong to it)."""
        if has_ids is None:
            return
        if self.mode is None:   # the first export with a header decides cells vs pseudo-cells
            self._start(has_ids)
        if keep is not None and not keep.all():
            df = df.loc[keep].reset_index(drop=True)
        if not len(df):
            return
        for ly in self.lays + ([self.label_layer] if self.label_layer else []):
            if ly.kind == "cell" and f"{ly.id}_K1" not in df.columns:
                st = attach(df, self.ds, ly, region, has_ids, self.refresh)
                self.joins.append(dict(st, roi=region.name))
        count = df["count"].to_numpy(dtype=np.int64)
        self.rows += len(df)
        self.total += int(count.sum())
        if self.mode == "cells":
            cid = df["cell_id"]
            inc = (cid.notna() & ~cid.isin(M.NO_CELL)).to_numpy()
            keys = cid[inc]
        else:
            inc = np.ones(len(df), dtype=bool)
            keys = square_key(df["x"].to_numpy(dtype=float), df["y"].to_numpy(dtype=float), self.bin_um)
        self.in_cell += int(count[inc].sum())
        labels = {ly.id: df[f"{ly.id}_K1"].to_numpy()[inc] for ly in self.lays}
        if self.label_layer is not None:
            labels[LABEL] = df[f"{self.label_layer.id}_K1"].to_numpy()[inc]
        self.acc.add(keys, df["gene"][inc], count[inc], df["x"].to_numpy(dtype=float)[inc],
                     df["y"].to_numpy(dtype=float)[inc], labels)


def _n_labels(layer):
    """Number of labels of a layer (cell_factors gets a column for each, observed or not), 0 when unknown."""
    try:
        return int(layer.n_labels or 0)
    except (CartoagentError, ValueError, TypeError) as e:
        log.info("number of labels of %s unknown: %s", layer.id, e)
        return 0


def square_key(x, y, bin_um):
    """int64 key of the bin_um square holding each point (grid anchored at 0); square_barcodes() names it."""
    ix = np.floor(np.asarray(x, dtype=float) / bin_um).astype(np.int64)
    iy = np.floor(np.asarray(y, dtype=float) / bin_um).astype(np.int64)
    return (ix + 2 ** 30) * 2 ** 31 + (iy + 2 ** 30)   # |ix|, |iy| < 2^30 squares: far beyond any section


def square_barcodes(keys):
    keys = np.asarray(keys, dtype=np.int64)
    ix = keys // 2 ** 31 - 2 ** 30
    iy = keys % 2 ** 31 - 2 ** 30
    return [f"{a}_{b}" for a, b in zip(ix.tolist(), iy.tolist())]


def _chunks(ds, args, zoom):
    """Yield (region, prefix or None, keep function) per chunk: one per ROI, or one per strip with --whole."""
    if args.whole:
        for reg, lo, hi in strip_regions(ds.bbox(), args.strip_um):
            existed = _region_cache(ds, reg).exists()
            prefix = export_base(ds, reg, zoom, args.refresh)
            yield reg, prefix, (lambda df, lo=lo, hi=hi: ((df["y"] >= lo) & (df["y"] < hi)).to_numpy())
            if not existed and not args.keep_strips and not tools.is_dry_run():
                M.clear_cache(ds, reg.key)
        return
    regs = M.regions(args.roi)
    for i, reg in enumerate(regs):
        prefix = export_base(ds, reg, zoom, args.refresh)

        def keep(df, i=i):
            x, y = df["x"].to_numpy(dtype=float), df["y"].to_numpy(dtype=float)
            m = reg.contains(x, y)
            for prev in regs[:i]:   # a molecule inside several ROIs counts once (first ROI)
                m &= ~prev.contains(x, y)
            return m
        yield reg, prefix, keep


def _settings(args, lays, rois):
    return {"bin_um": args.bin_um, "cell_model": args.cell_model, "layers": [ly.id for ly in lays],
            "region": "whole" if args.whole else [{"name": r.name, "key": r.key} for r in rois],
            "min_tx": args.min_tx, "zoom": args.zoom}


def _clear(d):
    for f in SC.MEX_FILES + (SC.CELLS_FILE, SC.CELL_FACTORS_FILE, "summary.tsv", "label_counts.tsv", SC.PROVENANCE):
        p = Path(d) / f
        if p.exists():
            p.unlink()


def _saved_filter_text(d):
    """The filter statement an earlier fic-route build of OUT/<sample>/ recorded in its provenance."""
    try:
        note = ((json.loads((Path(d) / SC.PROVENANCE).read_text()).get("notes") or {}).get("sptsv_filter")
                or {}).get("note")
    except (OSError, ValueError) as e:
        log.info("%s: no recorded filter (%s)", d, e)
        note = None
    return note or ("This per-cell table was made by FICTURE2 with a filter that was not recorded (filter unknown); "
                    "--force rebuilds it and states the filter. --source pmtiles builds the table from every cell.")


def convert_sample(ds, args, lays, out):
    """Build OUT/<sample>/; returns (summary row, label counts table, outputs) or (None, None, []) in dry-run."""
    t0 = time.time()
    d = Path(out) / M.safe_name(ds.sample)
    rois = M.regions(args.roi) if not args.whole else []
    settings = _settings(args, lays, rois)
    route = mex_route(ds, args, lays)
    if route == "fic":
        settings["route"] = "fic"
    if SC.mex_complete(d) and not args.force:
        meta = SC.mex_meta(d)
        if meta.get("settings") == tools.json_safe(settings) and (d / "summary.tsv").exists():
            row = pd.read_csv(d / "summary.tsv", sep="\t").iloc[0].to_dict()
            row["status"] = "skipped (exists)"
            if route == "fic":   # the per-cell table's filter is stated again (from the Sample's provenance)
                row["sptsv_filter"] = _saved_filter_text(d)
                echo(f"  {ds.sample}: {row['sptsv_filter']}")
                log.warning("%s: %s", ds.sample, row["sptsv_filter"])
            lc = pd.read_csv(d / "label_counts.tsv", sep="\t") if (d / "label_counts.tsv").exists() else None
            echo(f"  {ds.sample}: {d} already holds this MEX (--force rebuilds it)")
            return row, lc, []
        raise UserFixableError(f"{d} holds a MEX made with other settings ({meta.get('settings')}); pass --force "
                               "to rebuild it or choose another --out")
    if route == "fic":
        return convert_sample_sptsv(ds, args, d, settings, t0)
    genes_ref = ds.genes_pmtiles()
    if genes_ref is None:
        raise UserFixableError(f"{ds.name}/{ds.sample}: the Catalog references no genes_all.pmtiles")
    if args.whole and is_remote(str(genes_ref)) and not args.allow_remote_whole:
        raise UserFixableError(
            f"{ds.name}/{ds.sample}: --whole on a remote Catalog streams its whole genes_all.pmtiles (about 1e8 "
            "molecules for a whole Xenium Sample). Use -r ROI for a region, or add --allow-remote-whole")
    max_zoom = genes_max_zoom(ds)
    export_zoom, subsampled = zoom_status(args.zoom, max_zoom)
    b = _Builder(ds, lays, args.bin_um, args.cell_model, args.refresh)
    decodes = [ly for ly in lays if ly.kind == "decode"]
    dry = False
    for reg, prefix, keep in _chunks(ds, args, args.zoom):
        if prefix is None:
            dry = True
            continue
        df, has_ids = read_chunk(prefix, decodes)
        if decodes and len(df):   # punkst export can drop decode labels per tile: empty K1 reads as -1
            M.check_export_labels(ds, f"{prefix}.tsv", M.label_shares(df, [ly.id for ly in decodes]))
        b.add(df, has_ids, reg, keep(df) if len(df) else None)
        log.info("%s [%s]: %d molecule rows read, %d cells so far", ds.sample, reg.name, len(df),
                 len(b.acc.cells) if b.acc else 0)
    if dry:
        return None, None, []
    if b.acc is None:   # nothing exported at all
        b._start(True)
    res = b.acc.result(b.n_labels)
    if int(res["n_counts"].sum()) != b.in_cell:
        raise ToolFailure(f"{ds.sample}: the cells sum to {int(res['n_counts'].sum())} counts but the molecules in "
                          f"cells hold {b.in_cell} (a cartoagent bug)")
    if b.mode == "squares":
        res["barcodes"] = square_barcodes(res["barcodes"])
    keepc = res["n_counts"] >= args.min_tx
    idx = np.flatnonzero(keepc)
    X = res["X"][idx]
    barcodes = [res["barcodes"][i] for i in idx]
    if b.label_layer is not None:
        lab, _ = SC.majority_label(res["layers"][LABEL][0])
        lab = lab[idx]
        names = _names(ds, b.cell_model)
    else:
        lab, names = np.full(len(idx), -1, dtype=np.int64), {}
    d.mkdir(parents=True, exist_ok=True)
    _clear(d)
    outputs = SC.write_mex(d, X, barcodes, res["genes"])
    label = pd.array(np.where(lab >= 0, lab, 0), dtype="Int64")
    label[lab < 0] = pd.NA
    cells = pd.DataFrame({"barcode": barcodes, "x": res["x"][idx], "y": res["y"][idx], "label": label,
                          "label_name": [names.get(int(k), str(int(k))) if k >= 0 else "NA" for k in lab],
                          "n_counts": res["n_counts"][idx], "n_genes": np.diff(X.indptr)})
    cells.to_csv(d / SC.CELLS_FILE, sep="\t", index=False, na_rep="NA", float_format="%.3f")
    outputs.append(d / SC.CELLS_FILE)
    if lays:
        write_cell_factors(d / SC.CELL_FACTORS_FILE, barcodes, [(ly.id, *res["layers"][ly.id]) for ly in lays], idx)
        outputs.append(d / SC.CELL_FACTORS_FILE)
    # verify the written matrix against the molecule counts
    back = SC.read_mtx(d / "matrix.mtx.gz")
    written = int(round(float(back.sum())))
    dropped = int(res["n_counts"][~keepc].sum())
    expect = b.in_cell - dropped
    if written != expect:
        raise ToolFailure(f"{ds.sample}: matrix.mtx.gz sums to {written} counts, the molecules in the kept cells to "
                          f"{expect} ({b.in_cell} in cells, {dropped} in cells below --min-tx)")
    n_lab = int((lab >= 0).sum())
    region = "whole" if args.whole else ",".join(r.name for r in rois)
    n_cat = ds.n_molecules() if args.whole else None
    if args.whole and n_cat is not None and not subsampled and b.total != n_cat:
        log.warning("%s: the strips hold %d counts, the Catalog's metainfo %d (molecules outside its bbox?)",
                    ds.sample, b.total, n_cat)
    row = {"sample": ds.sample, "mode": b.mode, "route": "pmtiles", "cell_model": b.cell_model, "bin_um": b.bin_um,
           "region": region,
           "n_cells": len(barcodes), "n_genes": len(res["genes"]), "counts": written, "n_labelled": n_lab,
           "frac_labelled": round(n_lab / len(barcodes), 6) if len(barcodes) else None,
           "molecules_in_cell": b.in_cell, "molecules_not_in_cell": b.total - b.in_cell,
           "cells_below_min_tx": int((~keepc).sum()), "counts_below_min_tx": dropped, "molecule_rows": b.rows,
           "export_zoom": export_zoom, "max_zoom": max_zoom, "subsampled": subsampled,
           "for_per_cell_de": not subsampled, "catalog_total_count": n_cat, "status": "converted", "dir": str(d)}
    if subsampled:
        log.warning("%s: molecules exported at zoom %s below the max zoom %s are a subsample; the matrix is %s",
                    ds.sample, export_zoom, max_zoom if max_zoom is not None else "(unknown)", NOT_FOR_DE)
    lc = cells[cells["label"].notna()].groupby("label").size().rename("n_cells").reset_index()
    lc.insert(0, "sample", ds.sample)
    lc["name"] = [names.get(int(k), str(k)) for k in lc["label"]]
    lc = lc[["sample", "label", "name", "n_cells"]]
    write_tsv(pd.DataFrame([row], columns=SUMMARY_COLS), d / "summary.tsv")
    write_tsv(lc, d / "label_counts.tsv")
    outputs += [d / "summary.tsv", d / "label_counts.tsv"]
    params = dict(settings=tools.json_safe(settings), mode=b.mode, route="pmtiles",
                  source=getattr(args, "source", "auto"),
                  bin_um=b.bin_um, cell_model=b.cell_model,
                  label_layer=b.label_layer.id if b.label_layer else None, min_tx=args.min_tx,
                  export_zoom=export_zoom, max_zoom=max_zoom, subsampled=subsampled, for_per_cell_de=not subsampled,
                  strip_um=args.strip_um if args.whole else None, elapsed_s=round(time.time() - t0, 2))
    notes = {"verify": {"molecules_in_cell": b.in_cell, "counts_below_min_tx": dropped, "matrix_sum": written},
             "joins": b.joins,
             "barcodes": ("cell_id of the molecules" if b.mode == "cells" else
                          f"'<ix>_<iy>' of the {b.bin_um:g} µm square [ix*B, (ix+1)*B) x [iy*B, (iy+1)*B)"),
             "label": ("the label holding most of the cell's labelled counts in the "
                       f"{b.label_layer.id} layer" if b.label_layer else "none"),
             "label_name": "the Catalog's factor names (AI aliases stay DRAFT until approved)",
             "warning": (f"zoom-{export_zoom} tiles below the max zoom {max_zoom}: subsampled molecules, {NOT_FOR_DE}"
                         if subsampled else None)}
    inputs = {"dataset": ds.provenance_record(route="pmtiles"), "sample": ds.sample, "genes_pmtiles": str(genes_ref),
              "rois": [str(r) for r in args.roi]}
    prov = tools.write_provenance(d / "sc_mex", inputs=inputs, outputs=outputs, params=params, notes=notes)
    if prov:
        outputs.append(prov)
    echo(f"  {ds.sample}: {row['n_cells']} {'cells' if b.mode == 'cells' else 'pseudo-cells'} x {row['n_genes']} "
         f"genes, {written} counts, {n_lab} labelled; {row['molecules_not_in_cell']} counts not in a cell"
         + (f"; SUBSAMPLED (zoom {export_zoom}), {NOT_FOR_DE}" if subsampled else ""))
    return row, lc, outputs


# ---------------------------------------------------------------- the fic route (sptsv)

def sptsv_unavailable(ds, args, lays):
    """None when the sptsv route can build this Sample's matrix (a Run directory's `<s>.<c>.sptsv.tsv/.json` for a
    --whole real-cell run without --bin-um, --zoom or -l), else why not (text). Checks only: records nothing."""
    why = M._fic_off(ds)
    if why:
        return why
    if not args.whole:
        return "FICTURE2's per-cell table covers whole Samples only; with -r the cells are counted from the molecules"
    if args.bin_um is not None:
        return "--bin-um pseudo-cells are built from molecules"
    if args.zoom is not None:
        return "--zoom reads the genes PMTiles"
    if lays:
        return "-l per-cell factor counts are built from molecules"
    try:
        cm = ds.cell_entry(args.cell_model)["id"]
    except AmbiguousError:
        raise
    except UserFixableError as e:
        return str(e)
    if ds.sptsv_prefix(cm, record=False) is None:
        return (f"no FICTURE2 per-cell table for {cm} ({ds.fic_sample}.<cell model>.sptsv.tsv + .json) in "
                f"{ds.fic.sdir}")
    return None


def mex_route(ds, args, lays):
    """The Route of one Sample's MEX: 'fic' (sptsv) or 'pmtiles' (molecule chunks). auto: fic when
    sptsv_unavailable is None; an explicit fic that cannot be met exits 4 saying why."""
    source = getattr(args, "source", "auto") or "auto"
    M._check_source(source)
    if source == "pmtiles":
        return "pmtiles"
    why = sptsv_unavailable(ds, args, lays)
    if why is None:
        return "fic"
    if source == "fic":
        raise UserFixableError(f"--source fic (FICTURE2's per-cell table) is not available for "
                               f"{ds.name}/{ds.sample}: {why}. Use --source pmtiles (or auto)")
    return "pmtiles"


def _feature_counts(path):
    """{gene: count} of a two-column feature.counts.tsv (gene, count; no header), or None when it is absent."""
    if path is None or not Path(path).exists():
        return None
    t = pd.read_csv(path, sep="\t", header=None, dtype={0: str})
    t = t[pd.to_numeric(t[1], errors="coerce").notna()]
    return dict(zip(t[0].astype(str), t[1].astype(float)))


def _cells_xy(ds, cm, pre, barcodes):
    """(x, y, source) per barcode: the sptsv cell metadata (X, Y = mean molecule position), else the leiden.xy
    centroid, else NaN."""
    meta = Path(f"{pre}.cell.metadata.tsv")
    src, t = None, None
    if meta.exists():
        t, src = pd.read_csv(meta, sep="\t", dtype={"cell_id": str}, usecols=["cell_id", "X", "Y"]), str(meta)
    else:
        xy = ds.cell_xy(cm)
        if xy is not None:
            t, src = pd.read_csv(xy, sep="\t", dtype={"cell_id": str}, usecols=["cell_id", "X", "Y"]), str(xy)
    if t is None:
        nan = np.full(len(barcodes), np.nan)
        return nan, nan, None
    t = t.drop_duplicates("cell_id").set_index("cell_id")
    return t["X"].reindex(barcodes).to_numpy(float), t["Y"].reindex(barcodes).to_numpy(float), src


def _cluster_labels(ds, cm, barcodes):
    """(label per barcode as int64, -1 = none; cells in the cluster file; of them not in the matrix; path) from the
    Run directory's `<s>.<c>.leiden.tsv.gz` (cell_id, topK). Without the file every label is -1 (logged)."""
    cl = ds.cell_clusters(cm)
    if cl is None:
        log.warning("%s/%s: no %s.leiden.tsv.gz cluster file; the cells are left without labels", ds.name, ds.sample,
                    cm)
        return np.full(len(barcodes), -1, np.int64), None, None, None
    t = pd.read_csv(cl, sep="\t", dtype={"cell_id": str})
    kcol = "topK" if "topK" in t.columns else t.columns[1]
    k = pd.to_numeric(t[kcol], errors="coerce")
    lut = dict(zip(t["cell_id"], k))
    lab = np.array([lut.get(b, np.nan) for b in barcodes], float)
    lab = np.where(np.isfinite(lab), lab, -1).astype(np.int64)
    have = set(barcodes)
    return lab, int(len(t)), int((~t["cell_id"].isin(have)).sum()), str(cl)


def sptsv_filter_text(filt, sizes):
    """Plain description of the filter of a run's per-cell table (FicSample.sptsv_filter, or None) and of how much
    it kept (sizes: {cells, genes, cells_all, genes_all}; the *_all values may be None)."""
    if filt is None:
        what = ("This per-cell table was made by FICTURE2 with a filter that is not recorded in the run's Makefiles "
                "(filter unknown)")
    else:
        dflt = set(filt.get("defaulted") or [])
        parts = [f"genes with fewer than {filt['min_feature_count']} counts in cells were left out first, then "
                 f"cells with fewer than {filt['min_cell_count']} counts over the remaining genes"
                 + (" (spatula's default)" if dflt & {"min_cell_count", "min_feature_count"} else "")]
        for key, text in (("include_feature_list", "only the genes listed in {} were counted"),
                          ("exclude_feature_list", "the genes listed in {} were not counted"),
                          ("include_feature_regex", "only genes matching {} were counted"),
                          ("exclude_feature_regex", "genes matching {} were not counted"),
                          ("include_feature_substr", "only genes whose name contains {} were counted"),
                          ("exclude_feature_substr", "genes whose name contains {} were not counted"),
                          ("include_id_list", "only the cells listed in {} were kept"),
                          ("exclude_id_list", "the cells listed in {} were left out")):
            if filt.get(key):
                parts.append(text.format(filt[key]))
        what = (f"This per-cell table was made by FICTURE2 (spatula pixel2sptsv in {Path(filt['makefile']).name}): "
                + "; ".join(parts))
    have = f"it has {sizes['cells']:,} cells and {sizes['genes']:,} genes"
    if sizes.get("cells_all") is not None:
        have = f"it has {sizes['cells']:,} of the {sizes['cells_all']:,} cells with molecules"
        have += (f" and {sizes['genes']:,} of the {sizes['genes_all']:,} genes" if sizes.get("genes_all") is not None
                 else f" and {sizes['genes']:,} genes")
    return f"{what}; {have}. --source pmtiles builds the table from every cell."


def _all_cells(ds, filt, chunk=5_000_000):
    """What the run's tiled molecules (`<s>.tiled.tsv`, read in chunks) hold for the whole Sample, before any filter:
    {cells_all: distinct cell ids other than the filter's --ignore-ids (spatula's default when the filter is unknown),
    genes_all: genes of `<s>.tiled.features.tsv`, in_cell / not_in_cell: counts with and without a cell id
    (molecules.NO_CELL, the meaning of these columns on the molecule route)}; a value is None when it cannot be read."""
    out = {"cells_all": None, "genes_all": None, "in_cell": None, "not_in_cell": None}
    feats = ds.fic.features() if ds.fic is not None else None
    if feats is not None:
        out["genes_all"] = len(_feature_counts(feats))
    if ds.tiled_prefix(record=False) is None:
        return out
    pre = ds.tiled_prefix()
    path = Path(f"{pre}.tsv")
    try:
        cols = [c.lstrip("#") for c in read_header(path)]
        if "cell_id" not in cols:
            return out
        use = ["cell_id"] + (["count"] if "count" in cols else [])
        per_cell = None
        for df in pd.read_csv(path, sep="\t", comment=None, header=0, names=cols, usecols=use,
                              dtype={"cell_id": str}, keep_default_na=False, chunksize=chunk):
            cnt = df["count"] if "count" in df.columns else pd.Series(1, index=df.index)
            g = cnt.groupby(df["cell_id"]).sum()
            per_cell = g if per_cell is None else per_cell.add(g, fill_value=0)
    except (OSError, ValueError, pd.errors.ParserError, pd.errors.EmptyDataError) as e:
        log.info("%s: cells with molecules not counted (%s)", path, e)
        return out
    if per_cell is None:
        return out
    ids = per_cell.index.astype(str)
    ignore = set(str((filt or {}).get("ignore_ids") or ficmod.SPTSV_IGNORE_IDS).split(","))
    out["cells_all"] = int(sum(i not in ignore for i in ids))
    no_cell = ids.isin(M.NO_CELL)
    out["in_cell"] = int(round(float(per_cell[~no_cell].sum())))
    out["not_in_cell"] = int(round(float(per_cell[no_cell].sum())))
    return out


def convert_sample_sptsv(ds, args, d, settings, t0):
    """OUT/<sample>/ from the Run directory's sptsv (spatula sptsv2mex); returns (summary row, label counts,
    outputs), or (None, None, []) in dry-run. Ported from miniagent commands/sc.py convert_sample / _cell_table /
    _verify (here: barcodes and genes sorted, genes without counts and cells below --min-tx dropped, mismatches are
    exit 5)."""
    cm = ds.cell_entry(args.cell_model)["id"]
    pre = ds.sptsv_prefix(cm)
    tmp = Path(d) / ".sptsv2mex"
    if not tools.is_dry_run():
        d.mkdir(parents=True, exist_ok=True)
        _clear(d)
        if tmp.exists():
            for f in tmp.iterdir():
                f.unlink()
    tools.run(["spatula", "sptsv2mex", "--tsv", f"{pre}.tsv", "--json", f"{pre}.json", "--out-dir", tmp])
    if tools.is_dry_run():
        return None, None, []
    X0, bc0, genes0 = SC.read_mex(tmp)
    for f in tmp.iterdir():
        f.unlink()
    tmp.rmdir()
    X0 = X0.tocsr()
    X0.data = np.rint(X0.data)
    n_counts0 = np.asarray(X0.sum(1)).ravel().astype(np.int64)
    in_cell = int(n_counts0.sum())
    # checks: per cell against the sptsv cell metadata, per gene against its feature.counts
    meta = Path(f"{pre}.cell.metadata.tsv")
    if meta.exists():
        mt = pd.read_csv(meta, sep="\t", dtype={"cell_id": str}, usecols=["cell_id", "counts"])
        lut = dict(zip(mt["cell_id"], mt["counts"].astype(np.int64)))
        want = np.array([lut.get(b, -1) for b in bc0], np.int64)
        if (want != n_counts0).any():
            raise ToolFailure(f"{ds.sample}: {int((want != n_counts0).sum())} cells of the MEX from {pre}.tsv differ "
                              f"from their counts in {meta.name}")
    fc = _feature_counts(f"{pre}.feature.counts.tsv")
    gsum = dict(zip(genes0, np.asarray(X0.sum(0)).ravel()))
    gene_diff = (max(abs(gsum.get(g, 0.0) - fc.get(g, 0.0)) for g in set(fc) | set(gsum)) if fc is not None
                 else None)
    if gene_diff is not None and gene_diff > 0.5:
        raise ToolFailure(f"{ds.sample}: MEX gene sums differ from {pre}.feature.counts.tsv by up to {gene_diff:g}")
    # the layout of the molecule route: barcodes and genes sorted, genes without counts dropped, --min-tx
    order = np.argsort(np.asarray(bc0, dtype=object).astype(str), kind="stable")
    gtot = np.asarray(X0.sum(0)).ravel()
    gkeep = [i for i in np.argsort(np.asarray(genes0, dtype=object).astype(str), kind="stable") if gtot[i] > 0]
    keepc = n_counts0[order] >= args.min_tx
    idx = order[keepc]
    X = X0[idx][:, gkeep].tocsr()
    barcodes = [bc0[i] for i in idx]
    genes = [genes0[i] for i in gkeep]
    dropped = int(n_counts0[order][~keepc].sum())
    names = _names(ds, cm)
    lab, n_cluster, cluster_not_in_mex, cl_path = _cluster_labels(ds, cm, barcodes)
    x, y, xy_src = _cells_xy(ds, cm, pre, barcodes)
    outputs = SC.write_mex(d, X, barcodes, genes)
    label = pd.array(np.where(lab >= 0, lab, 0), dtype="Int64")
    label[lab < 0] = pd.NA
    cells = pd.DataFrame({"barcode": barcodes, "x": x, "y": y, "label": label,
                          "label_name": [names.get(int(k), str(int(k))) if k >= 0 else "NA" for k in lab],
                          "n_counts": np.asarray(X.sum(1)).ravel().astype(np.int64), "n_genes": np.diff(X.indptr)})
    cells.to_csv(d / SC.CELLS_FILE, sep="\t", index=False, na_rep="NA", float_format="%.3f")
    outputs.append(d / SC.CELLS_FILE)
    back = SC.read_mtx(d / "matrix.mtx.gz")
    written = int(round(float(back.sum())))
    if written != in_cell - dropped:
        raise ToolFailure(f"{ds.sample}: matrix.mtx.gz sums to {written} counts, the per-cell table's cells kept to "
                          f"{in_cell - dropped} ({in_cell} in cells, {dropped} in cells below --min-tx)")
    feats = ds.fic.features() if ds.fic is not None else None
    total = int(round(sum(_feature_counts(feats).values()))) if feats is not None else None
    n_lab = int((lab >= 0).sum())
    filt = ds.fic.sptsv_filter(cm) if ds.fic is not None else None
    allc = _all_cells(ds, filt)
    cells_all, genes_all = allc["cells_all"], allc["genes_all"]
    sizes = {"cells": len(bc0), "genes": len(genes0), "cells_all": cells_all, "genes_all": genes_all}
    # molecules_in_cell / not_in_cell mean what they mean on the molecule route: counts with and without a cell id
    # in the run's molecules, before the per-cell table's filter (None when the molecules carry no cell id)
    mol_in, mol_out = allc["in_cell"], allc["not_in_cell"]
    filt_text = sptsv_filter_text(filt, sizes)
    row = {"sample": ds.sample, "mode": "cells", "route": "fic", "cell_model": cm, "bin_um": None, "region": "whole",
           "n_cells": len(barcodes), "n_genes": len(genes), "counts": written, "n_labelled": n_lab,
           "frac_labelled": round(n_lab / len(barcodes), 6) if len(barcodes) else None,
           "molecules_in_cell": mol_in, "molecules_not_in_cell": mol_out,
           "cells_below_min_tx": int((~keepc).sum()), "counts_below_min_tx": dropped, "molecule_rows": None,
           "export_zoom": None, "max_zoom": None, "subsampled": False, "for_per_cell_de": True,
           "catalog_total_count": ds.n_molecules(), "status": "converted", "dir": str(d)}
    lc = cells[cells["label"].notna()].groupby("label").size().rename("n_cells").reset_index()
    lc.insert(0, "sample", ds.sample)
    lc["name"] = [names.get(int(k), str(k)) for k in lc["label"]]
    lc = lc[["sample", "label", "name", "n_cells"]]
    write_tsv(pd.DataFrame([row], columns=SUMMARY_COLS), d / "summary.tsv")
    write_tsv(lc, d / "label_counts.tsv")
    outputs += [d / "summary.tsv", d / "label_counts.tsv"]
    params = dict(settings=tools.json_safe(settings), mode="cells", route="fic",
                  source=getattr(args, "source", "auto"), bin_um=None, cell_model=cm,
                  label_layer=f"{cm}-cell" if cl_path else None, min_tx=args.min_tx, export_zoom=None,
                  max_zoom=None, subsampled=False, for_per_cell_de=True, strip_um=None,
                  elapsed_s=round(time.time() - t0, 2))
    notes = {"verify": {"counts_in_table": in_cell, "counts_below_min_tx": dropped, "matrix_sum": written,
                        "gene_sums_max_abs_diff": gene_diff, "cell_metadata_checked": meta.exists()},
             "molecules": {"in_cell": mol_in, "not_in_cell": mol_out, "total": total,
                           "in_cells_left_out_of_table": (mol_in - in_cell) if mol_in is not None else None,
                           "source": "the run's tiled molecules (<s>.tiled.tsv), cell ids not in "
                                     + ",".join(M.NO_CELL)},
             "cluster_file": {"cells": n_cluster, "not_in_matrix": cluster_not_in_mex},
             "sptsv_filter": {"known": filt is not None,
                              **({k: filt.get(k) for k in (*ficmod.SPTSV_FILTER_OPTS.values(), "ignore_ids_used",
                                                           "defaulted")} if filt else {}),
                              "makefile": (str(Path(filt["makefile"]).relative_to(ds.run_root))
                                           if filt and ds.run_root is not None else None),
                              "cells_in_table": sizes["cells"], "genes_in_table": sizes["genes"],
                              "cells_with_molecules": cells_all, "genes_in_run": genes_all,
                              "smallest_cell_counts": int(n_counts0.min()) if len(n_counts0) else None,
                              "note": filt_text},
             "barcodes": "cell_id of FICTURE2's per-cell table (spatula sptsv2mex without the random key)",
             "label": f"the cell's cluster in {Path(cl_path).name}" if cl_path else "none",
             "xy": xy_src,
             "label_name": "the Catalog's factor names (AI aliases stay DRAFT until approved)"}
    extra = [str(p) for p in (meta, Path(f"{pre}.feature.counts.tsv")) if p.exists()]
    extra += [filt["makefile"]] if filt else []
    inputs = {"dataset": ds.provenance_record(route="fic", files=extra), "sample": ds.sample,
              "sptsv": str(pre), "cell_model": cm}
    prov = tools.write_provenance(d / "sc_mex", inputs=inputs, outputs=outputs, params=params, notes=notes)
    if prov:
        outputs.append(prov)
    echo(f"  {ds.sample}: {row['n_cells']} cells x {row['n_genes']} genes, {written} counts, {n_lab} labelled "
         f"(from FICTURE2's per-cell table)")
    echo(f"  {ds.sample}: {filt_text}")
    if filt is None or (cells_all is not None and cells_all > sizes["cells"]):
        log.warning("%s: %s", ds.sample, filt_text)
    if cluster_not_in_mex:
        log.warning("%s: %d of the %d clustered cells are not in the per-cell table", ds.sample, cluster_not_in_mex,
                    n_cluster)
    row = dict(row, sptsv_filter=filt_text)
    return row, lc, outputs


def write_cell_factors(path, barcodes, layers, idx, batch=100_000):
    """cell_factors.tsv.gz: barcode, then per layer <layer>_<K> (counts with top factor K) and <layer>_missing,
    written in batches of cells so no dense cells x factors table of the whole Sample is held."""
    with gzip.open(path, "wt") as fh:
        for start in range(0, max(len(idx), 1), batch):
            sel = idx[start:start + batch]
            cf = pd.DataFrame({"barcode": [barcodes[i] for i in range(start, start + len(sel))]})
            cols = {}
            for lid, mat, miss in layers:
                dense = mat[sel].toarray()
                for k in range(dense.shape[1]):
                    cols[f"{lid}_{k}"] = dense[:, k]
                cols[f"{lid}_missing"] = miss[sel]
            cf = pd.concat([cf, pd.DataFrame(cols)], axis=1)
            cf.to_csv(fh, sep="\t", index=False, header=start == 0)
    return path


def _names(ds, cm):
    try:
        return ds.factor_names(f"{cm}-cell")
    except CartoagentError as e:
        log.info("no factor names for %s-cell: %s", cm, e)
        return {}


# ---------------------------------------------------------------- command

def run_mex(args):
    t0 = time.time()
    if not (args.dataset or args.dataset_pos):
        raise UserFixableError("no dataset given: pass a Dataset (CartoStore id, Alias, Catalog path or URL)")
    if bool(args.roi) == bool(args.whole):
        raise UserFixableError("give the region: -r ROI (repeatable) or --whole (the whole Sample, in strips)")
    if args.bin_um is not None and args.bin_um <= 0:
        raise UserFixableError(f"--bin-um must be > 0, got {args.bin_um}")
    samples = _samples(args)
    if args.roi and len(samples) > 1:
        raise UserFixableError(f"ROIs are drawn on one Sample; pass --samples with one of {', '.join(samples)}")
    out = Path(args.out)
    rows, lcs, outputs = [], [], []
    echo(f"sc mex  {args.dataset or args.dataset_pos}  -> {out}")
    for s in samples:
        ds = open_from_args(args, sample=s)
        lays = laymod.resolve_many(ds, _layer_spec(args)) if _layer_spec(args) else []
        row, lc, outs = convert_sample(ds, args, lays, out)
        if row is None:
            continue
        rows.append(row)
        if lc is not None:
            lcs.append(lc)
        outputs += outs
    if tools.is_dry_run():
        return {"dry_run": True, "commands": tools.commands_run()}
    summ = pd.DataFrame(rows, columns=SUMMARY_COLS)
    lct = pd.concat(lcs, ignore_index=True) if lcs else pd.DataFrame(columns=["sample", "label", "name", "n_cells"])
    top = [write_tsv(summ, out / "summary.tsv"), write_tsv(lct, out / "label_counts.tsv")]
    sub = [r["sample"] for r in rows if _true(r.get("subsampled"))]
    n_cells = int(summ["n_cells"].sum())
    n_lab = int(summ["n_labelled"].sum())
    warning = (f"Samples {', '.join(map(str, sub))}: tiles below max zoom (subsampled molecules); the matrix is "
               f"{NOT_FOR_DE}" if sub else None)
    # Samples read from a run's per-cell table (sptsv route): the filter that table used, in plain words
    filters = {str(r["sample"]): r["sptsv_filter"] for r in rows if r.get("sptsv_filter")}
    prov = tools.write_provenance(out / "sc_mex", inputs={"dataset": args.dataset or args.dataset_pos,
                                                          "samples": samples, "rois": list(args.roi)},
                                  outputs=[*top, *outputs],
                                  params={"whole": args.whole, "bin_um": args.bin_um, "cell_model": args.cell_model,
                                          "source": getattr(args, "source", "auto"),
                                          "routes": {str(r["sample"]): r.get("route") for r in rows},
                                          "layers": _layer_spec(args) or None, "min_tx": args.min_tx,
                                          "zoom": args.zoom, "elapsed_s": round(time.time() - t0, 2)},
                                  notes={"warning": warning, "subsampled_samples": sub,
                                         "per_cell_table_filter": filters or None})
    for o in top + ([prov] if prov else []):
        echo(str(o))
    return {"dataset": args.dataset or args.dataset_pos, "out": str(out),
            "samples": [{k: r.get(k) for k in SUMMARY_COLS} for r in rows],
            "counts": int(summ["counts"].sum()), "n_cells": n_cells, "n_labelled": n_lab,
            "frac_labelled": round(n_lab / n_cells, 6) if n_cells else None,
            "molecules_not_in_cell": int(summ["molecules_not_in_cell"].sum()),
            "subsampled": bool(sub), "for_per_cell_de": not sub, "warning": warning,
            "per_cell_table_filter": filters or None,
            "summary": str(top[0]), "label_counts": str(top[1]), "provenance": str(prov) if prov else None}


def _true(v):
    return v is True or str(v).lower() == "true"
