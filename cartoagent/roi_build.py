"""Build ROIs from other geometry: cell boundaries, hexagon labels, a size-bounded upload pack, and the overlap
of labelled regions with anchor layers. Library behind `cartoagent roi from-cells | from-hex | pack | concordance`.

Every ROI is read and written through cartoagent.roi (load_rois, write_roi, write_roi_collection, roi_doc), so the
files load in CartoScope, punkst and pmpoint like any other ROI file. Coordinates are µm in the Catalog frame.

1. Cell boundaries -> one ROI per cell (`read_boundaries`, `boundary_cells`, `filter_within`, `filter_exclude`,
   `cell_rois`). Input rows come from `pmpoint export-polygon --write-vertices` (X Y <id> Vertices topK, the raw
   export), from an `extract --cells` table (roi cell_id K name x y area vertices), or from
   molecules.load_boundaries. Each ring is closed (first == last); a ring with fewer than 3 distinct vertices or
   with zero area (all vertices collinear) is skipped and counted (it cannot form a polygon, and the raw length is
   the wrong floor: [A, B, A] is 3 rows but 2 positions); when one id has several fragments (pmpoint emits one
   per tile) the largest one is kept. A Vertices value that is not a list of [x, y] pairs is refused with its line
   and id.
   A cell is kept when its centroid lies inside the parent ROI (holes are subtracted: a cell in a hole is outside)
   and, with an exclusion set, when no existing ROI centroid lies closer than the exclusion distance (strictly
   less than it counts as overlap). The exclusion distance has no default: it was tuned on one dataset in
   carto-ops (Parameter file key xr_boundaries.exclude_distance).

2. Hexagon labels -> one ROI per label (`label_codes`, `hex_rois`): exact outlines on the hexagon lattice
   (cartoagent.hexgrid.layer_outlines), pieces with fewer than `min_hex` hexagons dropped, rings simplified at
   `tol_pitch` pitches (Douglas-Peucker). Holes are kept apart: the ROI is the exterior rings (what pmpoint and
   punkst can read), and each hole is returned as its own polygon for display.

3. Upload pack (`pack_items`, `simplify_parts`, `build_payloads`, `simplify_to_budget`). A CartoScope bookmark
   save stores every session asset in one DynamoDB item, which has a hard 400 KB limit (measured live in 2026:
   `Item size has exceeded the maximum allowed size` on about 2 MB of raw polygon geometry). Polygons are
   simplified with shapely simplify(preserve_topology=True), the tolerance rising x1.6 per step from 5 µm to a
   200 µm ceiling (an unsimplified pass is tried first), until the payload fits the target. A pack that loses any
   polygon part is refused: a lost part shrinks the payload, so it would make the budget check pass for the wrong
   reason.

4. Concordance (`rename_title`, `read_rename`, `concordance`): for each region (a feature of a partition), the
   area of the region covered by each anchor layer and the anchor title covering most of it. In a two-level
   partition GeoJSON (features with a `level` property) only `level == "class"` features take part. Anchor titles
   are renamed through a two-column TSV; the lookup strips a `DOM.` prefix and a `/D###` suffix and tries the
   unpadded and zero-padded number, so C1, C01, DOM.C01 and DOM.C01/D012 all hit the key C1 (or C01).
"""

import json
import logging
import math
import re
from pathlib import Path

import numpy as np
import pandas as pd
import shapely
from shapely.geometry import MultiPolygon, Polygon
from shapely.ops import unary_union

from cartoagent import hexgrid, roi as roimod
from cartoagent.errors import UserFixableError
from cartoagent.tsv import read_header, read_tsv

log = logging.getLogger("cartoagent")


_polygons = roimod.polygons   # flat polygon list of any geometry


class RoiBuildError(UserFixableError, ValueError):
    """An input the user can fix (exit 4); also a ValueError, as the carto-ops readers raised."""


def catalog_meta(ds=None, catalog_id=None, zoom=None):
    """(catalogId, zoomLevel) to write into CartoScope ROI files: the given values, else the Dataset's Catalog
    (roi.catalog_id, roi.roi_zoom), else ('', 18)."""
    if catalog_id is None:
        f = getattr(roimod, "catalog_id", None)
        if f is None:
            from cartoagent.commands.roi import catalog_id as f
        catalog_id = f(ds) if ds is not None else ""
    if zoom is None:
        zf = getattr(roimod, "roi_zoom", None)
        zoom = zf(ds) if (zf is not None and ds is not None) else getattr(roimod, "DEFAULT_ZOOM", 18)
    return catalog_id or "", int(zoom)


# ======================================================================== 1. cell boundaries

CELL_COLUMNS = ["cell_id", "K", "name", "x", "y", "area", "vertices"]


def shoelace(ring):
    """Unsigned area of a ring of [x, y] pairs (closed or not)."""
    a = np.asarray(ring, float)
    if len(a) < 3:
        return 0.0
    x, y = a[:, 0], a[:, 1]
    return float(abs(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y)) / 2.0)


def parse_vertices(text, where):
    """JSON text of a ring -> list of [x, y] (floats). `where` names the row in errors."""
    if isinstance(text, (list, tuple)):
        verts = [list(v) for v in text]
    else:
        try:
            verts = json.loads(text)
        except (json.JSONDecodeError, TypeError) as e:
            raise RoiBuildError(f"{where}: Vertices is not valid JSON ({getattr(e, 'msg', e)})") from e
    if not isinstance(verts, list):
        raise RoiBuildError(f"{where}: Vertices is not a list of [x, y] pairs")
    try:
        out = [[float(v[0]), float(v[1])] for v in verts]
        if any(len(v) != 2 for v in verts):
            raise TypeError("a vertex does not have 2 coordinates")
    except (TypeError, IndexError, ValueError) as e:
        raise RoiBuildError(f"{where}: Vertices is not a list of [x, y] pairs ({e})") from e
    return out


def close_ring(verts):
    """The ring closed (first == last), or None when it has fewer than 3 distinct vertices."""
    if len({tuple(v) for v in verts}) < 3:
        return None
    if verts[0] != verts[-1]:
        verts = verts + [verts[0]]
    return verts


def boundary_cells(rows, where="boundaries"):
    """Normalise boundary rows (an iterable of dicts with cell_id, vertices and optional K, name, x, y) into the
    cell table (cell_id K name x y area vertices): rings closed, rings with < 3 distinct vertices or zero area
    (collinear vertices) skipped and counted in stats['skipped_short'], the largest fragment kept per cell_id;
    x, y default to the polygon centroid. Returns (DataFrame, stats)."""
    best, n_rows, skipped = {}, 0, 0
    for i, r in enumerate(rows):
        n_rows += 1
        cid = str(r["cell_id"])
        verts = close_ring(parse_vertices(r["vertices"], f"{where} line {r.get('line', i + 2)} (cell {cid!r})"))
        area = shoelace(verts) if verts is not None else 0.0
        if verts is None or not area > 0:   # < 3 distinct vertices, or all collinear: no polygon
            skipped += 1
            continue
        if cid in best and area <= best[cid]["area"]:
            continue
        x, y = r.get("x"), r.get("y")
        if x is None or y is None or not (np.isfinite(x) and np.isfinite(y)):
            c = Polygon(verts).centroid
            x, y = c.x, c.y
        k = r.get("K")
        k = int(k) if k is not None and np.isfinite(k) else -1
        name = r.get("name")
        blank = name is None or name == "" or (isinstance(name, float) and math.isnan(name))
        name = ("NA" if k < 0 else str(k)) if blank else str(name)
        best[cid] = {"cell_id": cid, "K": k, "name": name, "x": float(x), "y": float(y), "area": area,
                     "vertices": verts}
    if skipped:
        log.warning("%s: skipped %d ring(s) with fewer than 3 distinct vertices or zero area (cannot form a "
                    "polygon)", where, skipped)
    n_frag = n_rows - skipped
    if len(best) < n_frag:
        log.info("%s: %d rings -> %d cells (%d extra fragment(s) of the same id; the largest kept)", where, n_frag,
                 len(best), n_frag - len(best))
    df = pd.DataFrame(list(best.values()), columns=CELL_COLUMNS)
    return df, {"rows": n_rows, "skipped_short": skipped, "duplicates": n_frag - len(best), "cells": len(df)}


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def read_boundaries(path):
    """Cell table from a boundaries TSV: a raw `pmpoint export-polygon --write-vertices` table (Vertices column; id
    `cell_id`, `barcode` or the first non-geometry column; X Y topK optional) or an `extract --cells`
    <out>.boundaries.tsv (cell_id K name x y area vertices). Returns (DataFrame, stats)."""
    from cartoagent import molecules as M

    path = Path(path)
    if not path.exists():
        raise RoiBuildError(f"boundaries table not found: {path}")
    hdr = read_header(path) if path.stat().st_size else []
    if not [c for c in hdr if c]:      # export-polygon writes a 0-byte file when no polygon meets the region
        return pd.DataFrame(columns=CELL_COLUMNS), {"rows": 0, "skipped_short": 0, "duplicates": 0, "cells": 0}
    vcol = "Vertices" if "Vertices" in hdr else ("vertices" if "vertices" in hdr else None)
    if vcol is None:
        raise RoiBuildError(f"{path}: no Vertices / vertices column (columns: {', '.join(hdr)})")
    idc = "cell_id" if "cell_id" in hdr else M.polygon_id_col([c for c in hdr if c not in ("vertices", "K", "name",
                                                                                         "x", "y", "area", "roi")])
    raw = read_tsv(path, dtype=str, keep_default_na=False)
    xc = "X" if "X" in hdr else ("x" if "x" in hdr else None)
    yc = "Y" if "Y" in hdr else ("y" if "y" in hdr else None)
    kc = "topK" if "topK" in hdr else ("K" if "K" in hdr else None)
    nc = "name" if "name" in hdr else None

    def rows():
        for i, r in enumerate(raw.to_dict("records")):
            yield {"line": i + 2, "cell_id": r[idc], "vertices": r[vcol],
                   "x": _num(r[xc]) if xc else None, "y": _num(r[yc]) if yc else None,
                   "K": _num(r[kc]) if kc else None, "name": r[nc] if nc else None}

    return boundary_cells(rows(), where=str(path))


def frame_cells(df, where="boundaries"):
    """Cell table from a molecules.load_boundaries frame (roi cell_id K name x y area vertices), normalised like
    read_boundaries; a cell met by several ROIs is kept once."""
    if df is None or df.empty:
        return pd.DataFrame(columns=CELL_COLUMNS), {"rows": 0, "skipped_short": 0, "duplicates": 0, "cells": 0}
    recs = ({"cell_id": r["cell_id"], "vertices": r["vertices"], "x": _num(r.get("x")), "y": _num(r.get("y")),
             "K": _num(r.get("K")), "name": r.get("name")} for r in df.to_dict("records"))
    return boundary_cells(recs, where=where)


def filter_within(cells, parent):
    """Cells whose centroid lies inside `parent` (a Roi or a shapely geometry; holes are subtracted, the edge counts
    as inside). Returns the kept rows."""
    if cells.empty:
        return cells
    m = roimod.contains_xy(parent, cells["x"].to_numpy(float), cells["y"].to_numpy(float))
    return cells[m].reset_index(drop=True)


def filter_exclude(cells, existing, distance):
    """Drop cells whose centroid lies strictly closer than `distance` µm to the centroid of any existing ROI
    (a list of Roi). Returns (kept, n_excluded)."""
    from scipy.spatial import cKDTree

    if distance is None or not math.isfinite(float(distance)) or float(distance) < 0:
        raise RoiBuildError(f"the exclusion distance must be a number >= 0, got {distance!r}")
    if not existing:
        raise RoiBuildError("the exclusion ROI file holds no ROI, so no cell could be excluded")
    if cells.empty:
        return cells, 0
    cen = np.array([[r.geom.centroid.x, r.geom.centroid.y] for r in existing])
    d, _ = cKDTree(cen).query(cells[["x", "y"]].to_numpy(float), k=1)
    keep = d >= float(distance)
    return cells[keep].reset_index(drop=True), int((~keep).sum())


def cell_title(prefix, cell_id):
    return f"{prefix}{cell_id}"


def cell_rois(cells, prefix="XR_", color="#BBBBBB"):
    """One Roi per cell (name <prefix><cell_id>) with properties cell_id, K, label (the cluster name), area,
    centroid_x, centroid_y."""
    out = []
    for r in cells.itertuples(index=False):
        props = {"color": color, "cell_id": str(r.cell_id), "K": int(r.K), "label": str(r.name),
                 "area": round(float(r.area), 3), "centroid_x": round(float(r.x), 4),
                 "centroid_y": round(float(r.y), 4)}
        out.append(roimod.Roi(cell_title(prefix, r.cell_id), Polygon(r.vertices), props))
    return out


def parse_ks(text, what="--factors"):
    """'1,3, 5' -> [1, 3, 5]; None or '' -> None."""
    if text is None or str(text).strip() == "":
        return None
    try:
        return sorted({int(t) for t in str(text).split(",") if t.strip()})
    except ValueError as e:
        raise RoiBuildError(f"{what} must be a comma list of integers, got {text!r}") from e


# ======================================================================== 2. hexagon labels

MISSING_LABELS = ("", "-", "NA", "nan", "NaN", "None")


def label_codes(values):
    """Labels -> (int codes >= 0, -1 for missing; {code: label text}). Integer labels keep their value; other
    labels are numbered in sorted order."""
    s = pd.Series(values)
    num = pd.to_numeric(s, errors="coerce")
    missing = s.isna() | s.astype(str).isin(MISSING_LABELS)
    if bool((num.notna() | missing).all()) and bool(((num.dropna() % 1) == 0).all()):
        codes = num.fillna(-1).astype(np.int64).to_numpy().copy()
        codes[codes < 0] = -1
        return codes, {int(c): str(int(c)) for c in np.unique(codes) if c >= 0}
    text = s.astype(str)
    uniq = sorted(set(text[~missing]))
    lut = {t: i for i, t in enumerate(uniq)}
    codes = np.array([-1 if m else lut[t] for t, m in zip(text, missing)], np.int64)
    return codes, {i: t for t, i in lut.items()}


def _piece_hexagons(poly, x, y):
    """Number of hexagon centres (x, y) inside one polygon [outer, hole, ...] (exact outline)."""
    g = Polygon(poly[0], poly[1:])
    shapely.prepare(g)
    return int(shapely.contains_xy(g, x, y).sum())


def hex_rois(x, y, labels, pitch, names=None, prefix="region", tol_pitch=0.0, min_hex=1, sections=None,
             digits=None):
    """Outline every label >= 0 of the hexagons (x, y) on their lattice.

    Returns a list of dicts: title (<prefix>_<label text>), label (code), label_name, hexagons (all hexagons of the
    label), hexagons_kept (in the pieces kept), pieces, pieces_dropped (fewer than min_hex hexagons), geom (shapely
    MultiPolygon of the exterior rings), holes (list of shapely Polygons, one per interior ring), simplified_pitch.
    """
    x, y = np.asarray(x, float), np.asarray(y, float)
    labels = np.asarray(labels, np.int64)
    pitch = float(pitch)
    digits = hexgrid.coord_decimals(pitch, 2) if digits is None else int(digits)
    names = names or {}
    feats = hexgrid.layer_outlines(x, y, labels, pitch, tol_pitch=0.0, digits=digits, prefix=prefix,
                                   sections=sections)
    out = []
    for f in feats:
        code = int(f["properties"]["region"])
        m = labels == code
        lx, ly = x[m], y[m]
        polys = f["geometry"]["coordinates"]
        kept, n_kept, dropped = [], 0, 0
        for poly in polys:
            n = _piece_hexagons(poly, lx, ly) if (min_hex > 1 or len(polys) > 1) else int(m.sum())
            if n < min_hex:
                dropped += 1
                continue
            kept.append(poly)
            n_kept += n
        if not kept:
            log.info("label %s: every piece has fewer than %d hexagons; no ROI", names.get(code, code), min_hex)
            continue
        if tol_pitch > 0:
            kept = [[[list(v) for v in hexgrid.simplify([tuple(p) for p in ring], tol_pitch * pitch)] for ring in poly]
                    for poly in kept]
        exteriors = [Polygon(poly[0]) for poly in kept]
        holes = [Polygon(h) for poly in kept for h in poly[1:]]
        text = names.get(code, str(code))
        out.append({"title": f"{prefix}_{text}", "label": code, "label_name": text, "hexagons": int(m.sum()),
                    "hexagons_kept": n_kept, "pieces": len(kept), "pieces_dropped": dropped,
                    "geom": exteriors[0] if len(exteriors) == 1 else MultiPolygon(exteriors), "holes": holes,
                    "simplified_pitch": float(tol_pitch), "pitch": pitch})
    return out


# ======================================================================== 3. upload pack

ITEM_LIMIT_KB = 400.0     # PHYSICAL: DynamoDB's item limit; a bookmark save stores the whole session in one item
TOL_START = 5.0           # CONVENTION (carto-ops partition_payloads.py): first simplification tolerance, µm
TOL_FACTOR = 1.6          # CONVENTION (same source): tolerance growth per step
TOL_CAP = 200.0           # CONVENTION (same source): the last rung, µm
PACK_DIGITS = 1           # CONVENTION (same source): payload coordinates rounded to 0.1 µm


def tolerance_ladder(start=TOL_START, factor=TOL_FACTOR, cap=TOL_CAP):
    """0 (no simplification), then start, start*factor, ... and the cap itself as the last rung."""
    out, tol = [0.0], float(start)
    while tol < cap:
        out.append(round(tol, 4))   # rounded so the tolerance reported (and written to pack.tsv) is the one used
        tol *= factor
    out.append(float(cap))
    return out


def raw_parts(geometry):
    """Number of polygons in a GeoJSON geometry dict (Polygon 1, MultiPolygon its length)."""
    if not geometry:
        return 0
    if geometry.get("type") == "Polygon":
        return 1
    if geometry.get("type") == "MultiPolygon":
        return len(geometry.get("coordinates") or [])
    if geometry.get("type") == "GeometryCollection":
        return sum(raw_parts(g) for g in geometry.get("geometries") or [])
    return 0


def file_features(path):
    """(title, n_parts, properties) of every feature of an ROI file, in file order, without merging features that
    share a title (load_rois merges them)."""
    path = Path(path)
    try:
        feats = list(roimod.iter_features(path))   # (name, geometry dict, props), features not merged
    except OSError as e:
        raise RoiBuildError(f"cannot read {path}: {e}") from e
    except UserFixableError as e:
        raise RoiBuildError(f"cannot read {path}: {e}") from e
    single = len(feats) == 1
    out = []
    for i, (name, g, props) in enumerate(feats):
        name = name or (path.stem if single else f"{path.stem}_{i + 1}")
        out.append((str(name), raw_parts(g), props))
    return out


def is_hole(props):
    return str((props or {}).get("role", "")).lower() == "hole"


def colors_by(rois, prop):
    """{roi name: hex}: one palette colour per distinct value of property `prop` (file order); an ROI without the
    property gets its own colour."""
    from cartoagent import colors as colmod

    values = []
    for r in rois:
        v = r.props.get(prop)
        if v is not None and v not in values:
            values.append(v)
    if not values:
        raise RoiBuildError(f"--color-by {prop}: no ROI has this property")
    pal = dict(zip(values, colmod.palette(len(values))))
    return {r.name: pal.get(r.props.get(prop), r.color) for r in rois}


def _round_geom(geom, digits):
    return shapely.transform(geom, lambda c: np.round(c, digits))


def simplify_parts(geom, tol, digits=PACK_DIGITS):
    """Simplify (shapely, preserve_topology=True) at `tol` µm and round to `digits`. Returns the geometry (None when
    nothing with an area is left)."""
    g = shapely.simplify(geom, tol, preserve_topology=True) if tol > 0 else geom
    g = _round_geom(g, digits)
    polys = []
    for p in _polygons(g):
        if p.is_empty or p.area <= 0:
            continue
        q = shapely.simplify(p, 0.0, preserve_topology=False)   # drops exactly collinear vertices only
        polys.append(q if (q.geom_type == "Polygon" and q.is_valid and q.area > 0) else p)
    if not polys:
        return None
    return polys[0] if len(polys) == 1 else MultiPolygon(polys)


def pack_items(rois, raw, color_map=None):
    """Upload items from loaded Rois: [{title, geom, color, parts_in, parts_file, holes_in, vertices_in}],
    skipping 'role: hole' display features. raw: file_features() of the same file.

    parts_in counts the polygons of the geometry as load_rois validated it, so the lost-part check of
    build_payloads compares simplification with its own input. parts_file is the count written in the file; when
    the two differ, load_rois repaired invalid geometry (make_valid merges overlapping parts of a MultiPolygon and
    drops zero-area parts); `roi pack` refuses that as an invalid input, not as a part lost to simplification."""
    parts = {}
    for title, n, props in raw:
        if not is_hole(props):
            parts[title] = parts.get(title, 0) + n
    items = []
    for r in rois:
        if is_hole(r.props):
            continue
        polys = _polygons(r.geom)
        items.append({"title": r.name, "geom": r.geom, "color": (color_map or {}).get(r.name, r.color),
                      "parts_in": len(polys), "parts_file": parts.get(r.name, len(polys)),
                      "holes_in": sum(len(p.interiors) for p in polys),
                      "vertices_in": _n_vertices(r.geom)})
    return items


def repaired_items(items):
    """[(title, parts in the file, parts after load_rois repaired the geometry)] for items whose part count changed
    on load (invalid geometry repaired with make_valid)."""
    return [(it["title"], it["parts_file"], it["parts_in"]) for it in items
            if it.get("parts_file", it["parts_in"]) != it["parts_in"]]


def _n_vertices(geom):
    return int(sum(len(p.exterior.coords) + sum(len(i.coords) for i in p.interiors) for p in _polygons(geom)))


def build_payloads(items, tol, catalog_id="", zoom=18, digits=PACK_DIGITS):
    """CartoScope upload wrappers for `items` at tolerance `tol`. Returns (payloads, rows, lost) where lost lists
    (title, parts lost, parts in) for every item that lost a polygon part (a whole item included)."""
    payloads, rows, lost = [], [], []
    for it in items:
        g = simplify_parts(it["geom"], tol, digits)
        doc = None
        if g is not None:
            try:
                doc = roimod.roi_doc(g, it["title"], it["color"], catalog_id, zoom)
            except UserFixableError:
                doc = None
        coords = doc["geometry"]["geometry"]["coordinates"] if doc else []
        n_out = len(coords)
        if n_out < it["parts_in"]:
            lost.append((it["title"], it["parts_in"] - n_out, it["parts_in"]))
        if doc is None:
            continue
        payloads.append(doc)
        rows.append({"title": it["title"], "color": it["color"], "parts": n_out, "holes_dropped": it["holes_in"],
                     "vertices_before": it["vertices_in"],
                     "vertices_after": int(sum(len(ring) for poly in coords for ring in poly)),
                     "tolerance": tol})
    return payloads, rows, lost


def payload_kb(payloads):
    return len(json.dumps(payloads, separators=(",", ":"))) / 1024.0


def simplify_to_budget(items, target_kb, catalog_id="", zoom=18, digits=PACK_DIGITS, ladder=None):
    """Walk the tolerance ladder until the payload fits `target_kb`. Returns a dict: payloads, rows, lost,
    tolerance (the one that produced the payloads), kb, fit, tried (list of (tolerance, kb))."""
    tried = []
    res = None
    for tol in (ladder or tolerance_ladder()):
        payloads, rows, lost = build_payloads(items, tol, catalog_id, zoom, digits)
        kb = payload_kb(payloads)
        tried.append((tol, round(kb, 2)))
        res = {"payloads": payloads, "rows": rows, "lost": lost, "tolerance": tol, "kb": kb, "fit": kb <= target_kb,
               "tried": tried}
        if res["fit"]:
            break
    return res


# ======================================================================== 4. concordance

_CORE = re.compile(r"^([A-Za-z]+)(\d+)$")


def rename_candidates(title):
    """Keys tried for an anchor title, in order: the title, the core without a `DOM.` prefix and a `/D###` suffix,
    then the core's number unpadded and zero-padded to two digits (C01 -> C1, C1 -> C01)."""
    title = str(title)
    core = title[4:] if title.startswith("DOM.") else title
    core = re.sub(r"/D\d+$", "", core)
    cands = [title, core]
    m = _CORE.match(core)
    if m:
        pre, num = m.group(1), m.group(2)
        cands += [f"{pre}{int(num)}", f"{pre}{int(num):02d}"]
    return list(dict.fromkeys(cands))


def rename_title(title, rename, matched=None):
    """The renamed label of an anchor title (unchanged when no key matches); matched collects the keys used."""
    for k in rename_candidates(title):
        if k in rename:
            if matched is not None:
                matched.add(k)
            return rename[k]
    return title


def read_rename(path):
    """Two-column TSV old<TAB>new ('#' lines and blank lines ignored) -> ({old: new}, lines skipped)."""
    path = Path(path)
    if not path.exists():
        raise RoiBuildError(f"rename table not found: {path}")
    rename, bad = {}, 0
    for line in path.read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 2 or not parts[0].strip() or not parts[1].strip():
            bad += 1
            continue
        rename[parts[0].strip()] = parts[1].strip()
    if bad:
        log.warning("%s: skipped %d line(s) without a tab-separated new title", path, bad)
    return rename, bad


def two_level(rois):
    return any("level" in r.props for r in rois)


def voting_features(rois, level="class", what="anchors"):
    """In a two-level partition (features with a `level` property) only the features at `level` take part; hole
    display features never do. Other files: every feature."""
    rois = [r for r in rois if not is_hole(r.props)]
    if level and level != "all" and two_level(rois):
        kept = [r for r in rois if str(r.props.get("level")) == level]
        log.info("%s: two-level partition, using its %d level=%s feature(s) only", what, len(kept), level)
        return kept
    return rois


def anchor_layer(rois, rename=None, matched=None):
    """{label: shapely geometry} of one anchor layer, titles renamed (labels that share a name are unioned)."""
    groups = {}
    for r in rois:
        lab = rename_title(r.name, rename or {}, matched)
        groups.setdefault(lab, []).append(r.geom)
    return {lab: (gs[0] if len(gs) == 1 else unary_union(gs)) for lab, gs in groups.items()}


def concordance(regions, layers, min_cover):
    """Per region and anchor layer: the area covered by the layer and the anchor label covering most of it.

    regions: list of Roi. layers: list of (layer name, {label: geometry}). A region whose covered fraction is below
    min_cover gets majority_title '-' (low coverage, not discordance). Rows: region, region_area, anchor_layer,
    majority_title, majority_frac, covered_frac, second_title, second_frac, n_labels."""
    rows = []
    for lname, labs in layers:
        names = list(labs)
        geoms = [labs[n] for n in names]
        tree = shapely.STRtree(geoms) if geoms else None
        cover_all = unary_union(geoms) if geoms else Polygon()
        for reg in regions:
            g, area = reg.geom, float(reg.geom.area)
            hits = []
            if tree is not None and area > 0:
                for i in tree.query(g):
                    a = float(g.intersection(geoms[int(i)]).area)
                    if a > 0:
                        hits.append((a, names[int(i)]))
            hits.sort(key=lambda t: (-t[0], t[1]))
            covered = float(g.intersection(cover_all).area) / area if (hits and area > 0) else 0.0
            if sum(a for a, _ in hits) > covered * area * 1.01 + 1e-9:
                log.info("%s: anchors of %s overlap inside region %s (their areas are each counted)", lname, lname,
                         reg.name)
            vote = covered >= min_cover and bool(hits)
            rows.append({"region": reg.name, "region_area": round(area, 2), "anchor_layer": lname,
                         "majority_title": hits[0][1] if vote else "-",
                         "majority_frac": round(hits[0][0] / area, 4) if hits else 0.0,
                         "covered_frac": round(covered, 4),
                         "second_title": hits[1][1] if len(hits) > 1 else "",
                         "second_frac": round(hits[1][0] / area, 4) if len(hits) > 1 else 0.0,
                         "n_labels": len(hits)})
    return rows
