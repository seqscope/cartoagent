"""Labels by the distance from the edge of a structure (`cartoagent profile edge`): what cartoagent adds to
cartoagent-lite's `edge_profile` (docs/adr/0022-cartoagent-lite-is-the-base.md), where the distance, the shares, the
ratios, the interval, the notes and the check map are kept once.

Here: cartoagent's errors (exit 4), shapely outlines -> lite's polygons, the units of a region (molecules, hexagons or
segmented cells) from the loaders of cartoagent.molecules, and the values of a structure that labels or genes make,
which have no default (docs/adr/0006-parameter-files.md).

The weight is always transcripts. A molecule: count x probability of its up to three labels. A hexagon: its transcripts
x the probability of every label of the model. The transcripts of a hexagon are not in the hexagon results table: they
come from the same FICTURE2 output (hexagon_counts: `<s>.<m>.unsorted.unit_stats.tsv`, else the units `<s>.hex_<N>.txt`
the model was fitted on), joined by the place of the hexagon. The Catalog's hexagon PMTiles hold no count, so on that
Route `--units hexagons` stops and names `--units molecules`. A segmented cell counts one: a share of cells.
"""

import functools
import json
import logging
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import shape

from cartoagent import lite as _lite, roi as roimod
from cartoagent.errors import UserFixableError
from cartoagent.tsv import read_header, read_tsv

_ep = _lite.load("edge_profile", needs=(
    "parse_bins", "parse_zones", "check_zones", "parse_compare", "parse_labels", "parse_relative", "check_relative",
    "grid_step", "reach_of", "breaks_of", "Structure", "measure", "edge_tables", "join_tables", "points_from_molecules",
    "points_from_hexagons", "points_from_cells", "notes_text", "draw_map", "panel_lines", "panels_figure", "outlines_of",
    "outlines_for", "write_structures", "used_words", "hole_words", "edge_file_words",
    "EdgeProfileError"))
_ap = _lite.load("axis_profile", needs=("parse_masks",))
_bs = _lite.load("boundary_spread", needs=("grid_inside", "file_tags"))

log = logging.getLogger("cartoagent")

MOD = "profile_edge"
# key of the Parameter file -> (flag, the key of lite's rule, metavar, help). No defaults: values of one tissue.
PARAMS = {
    "structure_sigma_um": ("--structure-sigma", "sigma_um", "UM",
                           "width (sd) of the Gaussian that smooths the counts, µm"),
    "structure_min_fraction": ("--structure-min-fraction", "min_fraction", "F",
                               "least smoothed share of the structure labels or genes"),
    "tissue_min_density": ("--tissue-min-density", "min_density", "PER_UM2",
                           "least smoothed density of ALL counted units per µm² (transcripts; cells when the structure "
                           "is counted in cells): thinner tissue has no edge, so the rim of the tissue is not an edge. "
                           "Not the --structure-min-density of `profile distance`, which is the density of the "
                           "structure signal alone"),
    "structure_min_area_um2": ("--structure-min-area", "min_area_um2", "UM2",
                               "smaller pieces, and smaller holes, are dropped, µm²"),
}

NoEdge = _ep.NoEdge
Structure = _ep.Structure


def user(fn):
    """fn with lite's errors turned into UserFixableError (exit 4), same sentence; NoEdge passes, for a region that is
    left out."""
    @functools.wraps(fn)
    def wrapped(*a, **k):
        try:
            return fn(*a, **k)
        except NoEdge:
            raise
        except (_ep.EdgeProfileError, _ap.AxisProfileError, _bs.BoundarySpreadError) as e:
            raise UserFixableError(str(e)) from None
    return wrapped


# ---------------------------------------------------------------- outlines

def rings(geom):
    """[[outer, hole, ..], ..] (closed (n, 2) arrays, µm) of a shapely geometry, as lite reads polygons."""
    return [[np.asarray(r.coords, dtype=float)[:, :2] for r in (p.exterior, *p.interiors)]
            for p in roimod.polygons(geom) if not p.is_empty and p.area > 0]


def structure_outlines(path):
    """[lite's Outlines] of a GeoJSON file, one per feature: its polygons as they are (not joined by name, holes kept;
    an invalid one is repaired and its polygons kept) and the Sample, region and tissue it names."""
    out, fixed = [], 0
    for name, g, props in roimod.iter_features(path):
        if (g or {}).get("type") not in ("Polygon", "MultiPolygon", "GeometryCollection"):
            continue
        geom = shape(g)
        if not geom.is_valid:
            geom = shapely.make_valid(geom)
            fixed += 1
        polys = rings(geom)
        if polys:
            out.append(user(_ep.outlines_of)(name, props, polys))
    if fixed:
        log.warning("%s: %d invalid outline(s) repaired", path, fixed)
    if not out:
        raise UserFixableError(f"{path} holds no polygon; a line must be closed into a region first")
    return out


def structure_polygons(path):
    """Every polygon of a GeoJSON file."""
    return [p for o in structure_outlines(path) for p in o.polys]


# ---------------------------------------------------------------- transcripts per hexagon

def _key(x, y):
    """The place of a hexagon in whole hundredths of a µm."""
    return np.c_[np.round(np.asarray(x, float) * 100), np.round(np.asarray(y, float) * 100)].astype(np.int64)


@functools.lru_cache(maxsize=4)
def _count_table(path, stamp):
    """(x, y, transcripts) of a unit statistics table or a punkst hexagon units file; stamp = (size, mtime)."""
    if str(path).endswith(".tsv"):
        t = read_tsv(path, usecols=["x", "y", "total_count"])
        return t["x"].to_numpy(float), t["y"].to_numpy(float), t["total_count"].to_numpy(float)
    meta = json.loads(Path(path).with_suffix(".json").read_text())
    ix, iy, it = int(meta.get("icol_x", 1)), int(meta.get("icol_y", 2)), int(meta.get("offset_data", 3)) + 1
    rows = []
    with open(path) as fh:
        for line in fh:
            p = line.split("\t", it + 1)
            rows.append((float(p[ix]), float(p[iy]), float(p[it])))
    a = np.array(rows, dtype=float).reshape(-1, 3)
    return a[:, 0], a[:, 1], a[:, 2]


def count_files(ds, mid):
    """The files of the Run directory's FICTURE2 output that hold the transcripts of the model's hexagons, best first:
    the unit statistics of the fit, then the units the model was fitted on (one modality)."""
    fs = getattr(ds, "fic", None)
    if fs is None:
        return []
    e = ds.entry(mid)
    m = e.get("extra_of") or e["id"]
    stem = fs.stem(m)
    out = [p for p in (fs.s(f"{stem}.unsorted.unit_stats.tsv"), fs.s(f"{stem}.unit_stats.tsv"))
           if p.is_file() and {"x", "y", "total_count"} <= set(read_header(p))]
    width = (fs.train.get(m) or {}).get("train_width")
    if width is not None:
        h = fs.hex_units(float(width))
        if h is not None and int(json.loads(Path(h["json"]).read_text()).get("n_modalities", 1)) == 1:
            out.append(h["txt"])
    return out


def hexagon_counts(ds, hexes):
    """(transcripts per row of a load_hexes table, the file they came from). A stop (exit 4) that names --units molecules
    when they cannot be had: every hexagon must weigh its transcripts, never the same."""
    mid = hexes.attrs.get("model")
    instead = "use --units molecules, which counts the transcripts themselves"
    if hexes.attrs.get("route") != "fic":
        raise UserFixableError(f"{ds.name}/{ds.sample}: the Catalog's hexagon file of {mid} does not store how many "
                               f"transcripts a hexagon holds, and a share needs that weight; {instead} (or read a Run "
                               "directory's FICTURE2 output, --source fic)")
    files = count_files(ds, mid)
    if not files:
        raise UserFixableError(f"{ds.name}/{ds.sample}: the FICTURE2 output has no transcript count of the hexagons of "
                               f"{mid} (no unit_stats.tsv and no hex_<N>.txt of its width), and a share needs that "
                               f"weight; {instead}")
    path = Path(files[0])
    st = path.stat()
    x, y, n = _count_table(str(path), (st.st_size, st.st_mtime_ns))
    want, have = _key(hexes["x"], hexes["y"]), _key(x, y)
    order = np.lexsort((have[:, 1], have[:, 0]))
    have, n = have[order], n[order]
    if len(have) > 1 and (np.diff(have, axis=0) == 0).all(axis=1).any():
        raise UserFixableError(f"{path}: two hexagons lie at one place, so the transcripts cannot be joined; {instead}")
    both, code = np.unique(np.vstack([have, want]), axis=0, return_inverse=True)
    code = code.ravel()
    at = np.full(len(both), np.nan)
    at[code[:len(have)]] = n
    out = at[code[len(have):]]
    if np.isnan(out).any():
        raise UserFixableError(f"{path} has no count for {int(np.isnan(out).sum())} of {len(out)} hexagons of {mid}; "
                               f"{instead}")
    return out, str(path)


# ---------------------------------------------------------------- units

def hexagon_matrix(hexes):
    """The probabilities of a load_hexes table, hexagons x labels."""
    ks = sorted(c for c in hexes.columns if isinstance(c, (int, np.integer)))
    return hexes[ks].to_numpy(np.float32)


def hexagon_points(ds, hexes, lid, hard=False):
    """(Points, the file of the transcript counts) of a load_hexes table."""
    n, src = hexagon_counts(ds, hexes)
    return user(_ep.points_from_hexagons)(hexes["x"].to_numpy(float), hexes["y"].to_numpy(float),
                                          hexagon_matrix(hexes), n, lid, hard), src


def cell_points(cells, lid):
    return _ep.points_from_cells(cells["x"].to_numpy(float), cells["y"].to_numpy(float), cells["K"].to_numpy(), lid)


def structure_units(points, lid, ks, rule):
    """The Structure whose signal is the weight on the labels ks of layer lid, out of all labelled weight."""
    W = points.weights[lid]
    if W.matrix is not None:
        P, n = np.asarray(W.matrix, dtype=float), np.asarray(W.count, dtype=float)
        return Structure(x=points.x, y=points.y, all_w=P.sum(axis=1) * n, sig_w=P[:, list(ks)].sum(axis=1) * n,
                         rule=rule)
    return Structure(x=points.x, y=points.y, all_w=sum(np.where(k >= 0, w, 0.0) for k, w in W.slots),
                     sig_w=sum(np.where(np.isin(k, list(ks)), w, 0.0) for k, w in W.slots), rule=rule)


def grown(roi, by):
    """The region read around an ROI, so that no distance within `by` µm is cut by the edge of what is read."""
    return filled(roimod.buffer(roi, by, name=roi.name))


def filled(roi):
    """The region without its holes, as every tool reads it; the units inside a hole are taken out here afterwards."""
    return roimod.Roi(roi.name, roimod.exterior_only(roi.geom))


def in_holes(roi, x, y):
    """How many of the points lie inside a hole of the region (0 without a hole)."""
    if roi is None or not roimod.has_holes(roi.geom):
        return 0
    return int((roimod.contains_xy(filled(roi).geom, x, y) & ~roimod.contains_xy(roi.geom, x, y)).sum())


def draft_layers(lays):
    """The layers whose label names are drafts: an AI alias table, or draft rows of a Names table."""
    out = []
    for ly in lays:
        try:
            src = ly.name_sources
        except Exception:   # noqa: BLE001 - names are cosmetic; never fail a table on them
            continue
        if any(s == "alias_ai" or st == "draft" for _, s, st in src.values()):
            out.append(ly.id)
    return out
