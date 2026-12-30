"""Outline files of a platform: tables with one row per corner (Xenium `nucleus_boundaries` and `cell_boundaries`,
.parquet, .csv or .csv.gz), read into the cell table of cartoagent.roi_build for `cartoagent roi from-cells`.

Columns: cell_id, vertex_x, vertex_y (µm, the Catalog frame) and, in newer files, label_id (one per outline). The rows
of one outline are next to each other. An outline is (cell_id, label_id), or a run of rows of one cell_id where the
table has no label_id: both nuclei of a cell with two are kept. The unique name of an outline is its cell id; the
second outline of a cell is `<cell_id>_2`, and so on, in file order (counted over the whole file, so that a name does
not depend on the region read).

A section has millions of corners: the file is read in pieces, and of a piece only the outlines whose bounding box
meets the box asked for are kept.
"""

import json
import logging
from pathlib import Path

import numpy as np
import pandas as pd
import shapely
from shapely.geometry import Polygon

from cartoagent import roi as roimod, roi_build as RB
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

CORNERS = ("cell_id", "vertex_x", "vertex_y")
OUTLINE_COLUMNS = RB.CELL_COLUMNS + ["cell", "label_id"]   # cell_id = the unique name, cell = the platform's cell id
PIECE = 5_000_000                                          # rows read at a time
CELLS_AROUND = 100.0                                       # µm around the outlines in which their cells are looked up
WRITE_DIGITS = roimod.WRITE_DIGITS


def _is_parquet(path):
    return str(path).lower().endswith((".parquet", ".pq"))


def _columns(path):
    if _is_parquet(path):
        import pyarrow.parquet as pq
        return list(pq.ParquetFile(path).schema_arrow.names)
    return list(pd.read_csv(path, nrows=0).columns)


def is_vertex_table(path):
    """True for a table with one row per corner (columns cell_id, vertex_x, vertex_y), told by its columns."""
    path = Path(path)
    if not path.is_file() or not (_is_parquet(path) or str(path).lower().endswith((".csv", ".csv.gz"))):
        return False
    try:
        return set(CORNERS) <= set(_columns(path))
    except (OSError, ValueError, pd.errors.ParserError):   # ArrowInvalid is a ValueError: not such a table
        return False


def _text(v):
    return v.decode() if isinstance(v, (bytes, bytearray)) else str(v)


def _pieces(path, columns, rows):
    """DataFrames of `columns`, at most `rows` rows each, in file order."""
    if _is_parquet(path):
        import pyarrow.parquet as pq
        for b in pq.ParquetFile(path).iter_batches(batch_size=rows, columns=columns):
            yield b.to_pandas()
        return
    dtype = {c: str for c in ("cell_id", "label_id") if c in columns}
    yield from pd.read_csv(path, usecols=columns, dtype=dtype, keep_default_na=False, chunksize=rows)


def _starts(t):
    """The first row of every outline of a piece."""
    new = np.ones(len(t), bool)
    new[1:] = False
    for c in ("cell_id", "label_id"):
        if c in t:
            v = t[c].to_numpy()
            new[1:] |= v[1:] != v[:-1]
    return np.flatnonzero(new)


def read_vertex_table(path, bbox=None, rows=None):
    """(outlines, stats) of a corner table: OUTLINE_COLUMNS, one row per outline whose bounding box meets bbox (xmin,
    ymin, xmax, ymax; None: every outline). K is -1 and name NA (attach_clusters fills them in); x, y the centroid of
    the outline. stats: as roi_build.boundary_cells, `rows` = the outlines read, plus `file_outlines`."""
    path, rows = Path(path), rows or PIECE
    have = _columns(path)
    columns = list(CORNERS) + (["label_id"] if "label_id" in have else [])
    held, seen, recs, extra, total = None, {}, [], {}, 0

    def take(t, starts):
        nonlocal total
        ends = np.r_[starts[1:], len(t)]
        x, y = t["vertex_x"].to_numpy(float), t["vertex_y"].to_numpy(float)
        ids = t["cell_id"].to_numpy()[starts]
        lab = t["label_id"].to_numpy()[starts] if "label_id" in t else None
        lo = np.minimum.reduceat(x, starts), np.minimum.reduceat(y, starts)
        hi = np.maximum.reduceat(x, starts), np.maximum.reduceat(y, starts)
        keep = np.ones(len(starts), bool) if bbox is None else \
            (hi[0] >= bbox[0]) & (lo[0] <= bbox[2]) & (hi[1] >= bbox[1]) & (lo[1] <= bbox[3])
        for i, k in enumerate(keep):
            total += 1
            cell = _text(ids[i])
            n = seen[cell] = seen.get(cell, 0) + 1
            if not k:
                continue
            name = cell if n == 1 else f"{cell}_{n}"
            a, b = starts[i], ends[i]
            recs.append({"cell_id": name, "vertices": np.column_stack([x[a:b], y[a:b]]).tolist(), "line": int(total)})
            extra[name] = (cell, _text(lab[i]) if lab is not None else "")

    for t in _pieces(path, columns, rows):
        if held is not None:
            t = pd.concat([held, t], ignore_index=True)
        if not len(t):
            continue
        starts = _starts(t)
        held = t.iloc[starts[-1]:].reset_index(drop=True)      # the last outline may go on in the next piece
        if len(starts) > 1:
            take(t.iloc[:starts[-1]], starts[:-1])
    if held is not None and len(held):
        take(held, np.array([0]))
    cells, stats = RB.boundary_cells(recs, where=str(path))
    cells["cell"] = [extra[c][0] for c in cells["cell_id"]]
    cells["label_id"] = [extra[c][1] for c in cells["cell_id"]]
    return cells[OUTLINE_COLUMNS], {**stats, "file_outlines": total}


def attach_clusters(cells, labels):
    """(outlines with the K and name of their cell, how many found no cell). labels: a molecules.load_cells table,
    joined on the platform's cell id."""
    lab = labels.drop_duplicates("cell_id")
    ks = dict(zip(lab["cell_id"].astype(str), lab["K"].astype(int)))
    names = dict(zip(lab["cell_id"].astype(str), lab["name"].astype(str)))
    out = cells.copy()
    found = out["cell"].isin(ks.keys()).to_numpy()
    out["K"] = [ks.get(c, -1) for c in out["cell"]]
    out["name"] = [names.get(c, "NA") if k >= 0 else "NA" for c, k in zip(out["cell"], out["K"])]
    return out, int((~found).sum())


def touching(cells, region, margin=0.0):
    """The outlines that touch the region (a Roi or a shapely geometry) grown by `margin` µm, whole or in part."""
    if cells.empty:
        return cells
    geom = roimod._geom(region)
    if margin > 0:
        geom = shapely.buffer(geom, margin)
    polys = np.array([Polygon(v) for v in cells["vertices"]], dtype=object)
    bad = ~shapely.is_valid(polys)
    polys[bad] = shapely.make_valid(polys[bad])
    shapely.prepare(geom)
    return cells[shapely.intersects(geom, polys)].reset_index(drop=True)


def write_outlines(path, rois):
    """A FeatureCollection of outlines with the corners as they are (rounded to 0.0001 µm): write_roi_collection moves
    corners by up to 0.2 µm so that punkst accepts every ring. For `profile edge --structure-file` and `plot panel
    --overlay`, not for punkst or pmpoint."""
    feats = []
    for r in rois:
        props = {"title": r.name, "name": r.name, **{k: v for k, v in r.props.items() if not isinstance(v, (dict, list))}}
        rings = [np.round(np.asarray(q.coords)[:, :2], WRITE_DIGITS).tolist() for q in (r.geom.exterior,
                                                                                         *r.geom.interiors)]
        feats.append({"type": "Feature", "properties": props, "geometry": {"type": "Polygon", "coordinates": rings}})
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"type": "FeatureCollection", "features": feats}, separators=(",", ":")) + "\n")
    return path


def cells_box(cells, around=CELLS_AROUND):
    """The box in which the cells of these outlines lie."""
    b = np.array([Polygon(v).bounds for v in cells["vertices"]])
    return (float(b[:, 0].min() - around), float(b[:, 1].min() - around), float(b[:, 2].max() + around),
            float(b[:, 3].max() + around))


def clusters_of(ds, cells, cell_model, refresh=False):
    """attach_clusters with the Dataset's cells around the outlines; a stop when no outline finds its cell."""
    from cartoagent import molecules as M
    if cells.empty:
        return cells, 0
    labels = M.load_cells(ds, cell_model=cell_model, bbox=cells_box(cells), source="auto", refresh=refresh)
    out, missing = attach_clusters(cells, labels)
    if missing == len(cells):
        raise UserFixableError(f"none of the {len(cells)} outlines has a cell of {cell_model}: do the file and the "
                               "Dataset belong together?")
    return out, missing
