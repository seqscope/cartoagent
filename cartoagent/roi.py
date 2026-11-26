"""ROI geometry I/O (CartoScope wrapper), circles/rects, hashing, point-in-polygon, ROI auto-detection.

Coordinates are in µm (the Catalog frame, y up). Accepted inputs: the CartoScope single-ROI
wrapper `{catalogId, expectedLoadingOption, zoomLevel, title, color, geometry: Feature}`, a JSON
list of such wrappers, a Feature, a FeatureCollection, or a bare Polygon/MultiPolygon.

What the tools accept (read from source and verified by running them, see tests/test_roi.py):
- punkst `--extract-region-geojson`: wrapper, Feature, FeatureCollection, bare geometry. All
  rings of all features are unioned. Interior rings (holes) are NOT subtracted: each ring is
  treated as a filled region, so a hole is filled in. Self-intersecting or zero-area rings are
  silently dropped. Points on the boundary count as inside.
- pmpoint `--polygon`: wrapper, Feature, FeatureCollection (not a bare geometry). It aborts with
  "Holes are not supported" on any interior ring.
- Neither tool reads `catalogId`/`title`/`color`; an empty `catalogId` is fine for them (CartoScope
  upload, however, refuses a `catalogId` that differs from the loaded Dataset).
Hence files written here are single-feature wrappers with exterior rings only.

Auto-detection (`detect`, deterministic; every step is a parameter, recorded by the caller):
 1. target factors: given, and/or picked from marker genes (pick_factors): each marker gene votes for
    the factor that holds the largest share of its model-matrix weight; a voted factor is kept when it
    holds at least min_share of the markers' weight (shares averaged over genes).
 2. per molecule of one decode layer, target mass = sum of P over the top-3 slots whose K is a target.
 3. rasterize total and target mass on a `grid` µm grid, gaussian-smooth both (`sigma` µm),
    target fraction = smoothed target / smoothed total.
 4. mask = fraction >= min_frac and smoothed density >= min_density molecules/µm²; 8-connected
    components; components smaller than a circle of radius min_radius/2 are dropped.
 5. circle: equal-area circle per component (fit_circle); overlapping circles are merged and refit on
    the union of their components. blob: union of the component's grid cells, closed and simplified by
    one grid step, holes filled; overlapping blobs are merged.
 6. grow by `pad` µm, then keep ROIs whose equal-area radius minus the pad is in [min_radius,
    max_radius] and whose target mass (molecules inside the final ROI) is >= min_mass.
 7. score = target mass / molecules inside the ROI. ROIs are numbered by descending score.

Window fields (`detect_windows`): the best N non-overlapping W x H µm windows, scored on a grid of `step` µm:
 - factors: mean over the window's hexagons of the summed posterior of the target factors; with host factors, only
   hexagons whose top factor (target factors excluded) is a host count, and a window needs at least min_host of
   its hexagons kept (halved until some window passes);
 - genes: mean over genes of the capped log ratio of the gene's molecules in the window to its expectation from
   the window's share of tissue cells.
 Windows whose tissue (hexagons, or grid cells holding molecules) is below min_tissue x the fullest window's are
 skipped; equal scores go to the window with more kept hexagons (or tissue). Each pick records score,
 section_mean and kept_share.

Ring controls (`ring_roi`): the annulus between GAP and OUTER µm around source ROIs, optionally intersected with
the hexagons of chosen context factors (hex_union), holes opened by a thin slit (open_holes) so the tools read it.

Browser imports: load_rois also reads the browser download FeatureCollection (`roi-bookmark-` ids, `status`) and
a Playwright MCP result spilled to a file (parse_doc).
"""

import hashlib
import json
import logging
import math
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
import shapely
from shapely.geometry import LineString, MultiPolygon, Polygon, shape
from shapely.ops import unary_union

from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

DEFAULT_COLOR = "#00FFAA"
_AREA_TYPES = ("Polygon", "MultiPolygon")


@dataclass
class Roi:
    name: str
    geom: object                      # shapely Polygon or MultiPolygon (µm)
    props: dict = field(default_factory=dict)   # color, catalogId, feature properties
    source: Path | None = None        # file it came from
    tool_ok: bool = False             # source file can be passed to punkst/pmpoint as is

    @property
    def color(self):
        return self.props.get("color", DEFAULT_COLOR)

    @property
    def area(self):
        return self.geom.area

    @property
    def bounds(self):
        return tuple(self.geom.bounds)


# ---------------------------------------------------------------- reading

def _geom(obj):
    """shapely geometry of a Roi or a geometry."""
    return obj.geom if isinstance(obj, Roi) else obj


def has_holes(geom):
    return any(len(p.interiors) for p in _polygons(geom))


def _polygons(geom):
    """Flat list of the Polygons in any geometry (collections are walked)."""
    geom = _geom(geom)
    if isinstance(geom, Polygon):
        return [geom]
    return [p for g in getattr(geom, "geoms", []) for p in _polygons(g)]


def _area_only(geom):
    """Keep the polygonal part of a geometry (make_valid may return a GeometryCollection)."""
    polys = [p for p in _polygons(geom) if not p.is_empty and p.area > 0]
    if not polys:
        return Polygon()
    return polys[0] if len(polys) == 1 else MultiPolygon(polys)


def _clean(geom, label):
    """Validate a geometry; returns (geom, changed)."""
    if geom.geom_type not in _AREA_TYPES:
        raise UserFixableError(f"ROI {label}: geometry type {geom.geom_type} is not Polygon/MultiPolygon")
    changed = False
    if not geom.is_valid:
        log.warning("ROI %s: invalid geometry (%s); repaired with make_valid",
                    label, shapely.is_valid_reason(geom))
        geom = _area_only(shapely.make_valid(geom))
        changed = True
    if geom.is_empty or geom.area <= 0:
        raise UserFixableError(f"ROI {label}: empty or zero-area geometry")
    return geom, changed


BOOKMARK_PREFIX = "roi-bookmark-"     # CartoScope restores bookmarked ROIs with this id prefix
DROP_KEYS = ("_pad", "status")         # browser download: padding filler, session load status
SPILL_MARK = "### Result"              # Playwright MCP result section header
GEOJSON_TYPES = ("Feature", "FeatureCollection", "Polygon", "MultiPolygon", "GeometryCollection")


def _strip_bookmark(v):
    s = str(v)
    return s[len(BOOKMARK_PREFIX):] if s.startswith(BOOKMARK_PREFIX) else s


def _is_spill(doc):
    """True for a Playwright MCP result spilled to a file: a list of content items ({type: 'text', text}), none of
    them GeoJSON."""
    return (isinstance(doc, list) and bool(doc) and all(isinstance(d, dict) for d in doc)
            and any(isinstance(d.get("text"), str) for d in doc)
            and not any("geometry" in d or d.get("type") in GEOJSON_TYPES for d in doc))


def _spill_payload(doc, label):
    """The JSON value inside a Playwright MCP spill file: the first item's 'text' after '### Result', up to the
    next '### ' section; a JSON string inside it (double-encoded result) is decoded once more."""
    texts = [d["text"] for d in doc if isinstance(d.get("text"), str) and SPILL_MARK in d["text"]]
    if not texts:
        raise UserFixableError(f"ROI file {label}: looks like a Playwright MCP result (a list of 'text' items) but "
                               f"has no '{SPILL_MARK}' section; save the browser download as GeoJSON instead")
    seg = texts[0].split(SPILL_MARK, 1)[1].lstrip("\n").split("\n### ")[0].strip()
    if seg.startswith("```"):                      # a fenced block: drop the fence lines
        seg = "\n".join(seg.split("\n")[1:]).rsplit("```", 1)[0].strip()
    try:
        val = json.loads(seg)
        if isinstance(val, str):                   # double-encoded (JSON string in JSON)
            val = json.loads(val)
    except json.JSONDecodeError as e:
        raise UserFixableError(f"ROI file {label}: the '{SPILL_MARK}' section of the Playwright MCP result is not "
                               f"JSON ({e})") from e
    return val


def parse_doc(doc, label="ROI file"):
    """Unwrap a parsed ROI file to its GeoJSON-ish content: a Playwright MCP spill file (see _spill_payload) or a
    JSON string holding the document are decoded; the download's '_pad' filler is dropped."""
    if _is_spill(doc):
        doc = _spill_payload(doc, label)
    if isinstance(doc, str):
        try:
            doc = json.loads(doc)
        except json.JSONDecodeError as e:
            raise UserFixableError(f"{label}: a JSON string that is not a GeoJSON document ({e})") from e
    if isinstance(doc, dict) and "_pad" in doc:
        doc = {k: v for k, v in doc.items() if k != "_pad"}
    return doc


def _features(doc):
    """Yield (name|None, geometry dict, props dict, wrapped) from a parsed GeoJSON-ish doc.

    Feature names: properties title, name, id, else the Feature id; a CartoScope bookmark id loses its
    'roi-bookmark-' prefix. The browser download's 'status' property is dropped."""
    if isinstance(doc, list):
        for d in doc:
            yield from _features(d)
        return
    if not isinstance(doc, dict):
        raise UserFixableError(f"ROI file: expected a JSON object or list, got {type(doc).__name__}")
    typ = doc.get("type")
    if typ is None and isinstance(doc.get("geometry"), dict):   # CartoScope wrapper
        meta = {k: v for k, v in doc.items() if k != "geometry"}
        for name, g, props, _ in _features(doc["geometry"]):
            yield (doc.get("title") or name), g, {**props, **meta}, True
    elif typ == "FeatureCollection":
        for f in doc.get("features") or []:
            yield from _features(f)
    elif typ == "Feature":
        props = {k: v for k, v in (doc.get("properties") or {}).items() if k not in DROP_KEYS}
        name = props.get("title") or props.get("name")
        if not name:
            fid = props.get("id") if props.get("id") not in (None, "") else doc.get("id")
            name = _strip_bookmark(fid) if fid not in (None, "") else None
        if doc.get("geometry") is None:
            return
        yield (str(name) if name is not None else None), doc["geometry"], props, False
    elif typ in _AREA_TYPES or typ == "GeometryCollection":
        yield None, doc, {}, False
    elif typ is None:
        keys = ", ".join(sorted(map(str, doc))[:8]) or "none"
        raise UserFixableError(f"ROI file: unrecognised wrapper (an object with keys {keys}); expected a CartoScope "
                               "ROI export, a GeoJSON Feature / FeatureCollection / Polygon, a browser download "
                               "FeatureCollection or a Playwright MCP result file")
    else:
        raise UserFixableError(f"ROI file: unsupported GeoJSON type {typ!r}")


def iter_features(path):
    """Yield (name|None, geometry dict, props dict) of every feature of an ROI file, in file order, without merging
    features that share a name (load_rois merges them) and without checking the geometry. Accepts every shape
    load_rois accepts (a Playwright MCP spill file or a padded download is unwrapped first)."""
    path = Path(path)
    if not path.exists():
        raise UserFixableError(f"ROI file not found: {path}")
    try:
        raw = json.loads(path.read_text())
    except json.JSONDecodeError as e:
        raise UserFixableError(f"ROI file {path} is not valid JSON: {e}") from e
    for name, g, props, _wrapped in _features(parse_doc(raw, f"ROI file {path}")):
        yield name, g, props


polygons = _polygons   # public name: flat list of the Polygons in any geometry


def load_rois(path, merge=True):
    """Load ROIs from a GeoJSON file in any supported shape. Returns a list of Roi.

    Accepted: the CartoScope wrapper (or a list of them), a Feature, a FeatureCollection (including the browser
    download, `downloadRoisGeojson`), a bare Polygon/MultiPolygon, and a Playwright MCP result spilled to a file
    (plain or double-encoded; its '_pad' filler and the features' 'status' are dropped). Names come from
    `title`, `properties.title/name/id` (a 'roi-bookmark-' id prefix removed), else `<stem>_<i>`. Features that
    share a name are unioned into one ROI (the tables of the analysis commands have one row per name).
    Coordinates are read as they are (µm).

    merge=False is for drawing outlines: every feature stays an ROI of its own, in file order, also when two share
    a name, and a feature whose title or name is empty or only spaces gets the name '' (nothing to write beside
    it). A feature with no title or name at all is named from its id or the file, as with merge.
    """
    path = Path(path)
    if not path.exists():
        raise UserFixableError(f"ROI file not found: {path}")
    try:
        raw = json.loads(path.read_text())
    except json.JSONDecodeError as e:
        raise UserFixableError(f"ROI file {path} is not valid JSON: {e}") from e
    doc = parse_doc(raw, f"ROI file {path}")
    wrapped = doc is not raw          # a spill, a string or a padded download: not a tool input as it is
    feats = list(_features(doc))
    if not feats:
        raise UserFixableError(f"ROI file {path}: no features")
    rois, order = {}, []
    for i, (name, g, props, _) in enumerate(feats):
        name = name or (path.stem if len(feats) == 1 else f"{path.stem}_{i + 1}")
        geom = shape(g)
        if geom.geom_type == "GeometryCollection":
            geom = _area_only(geom)
        geom, changed = _clean(geom, f"{path.name}:{name}")
        if not merge:
            blank = [k for k in ("title", "name") if isinstance(props.get(k), str) and not props[k].strip()]
            if not name.strip() or (blank and not any(str(props.get(k) or "").strip() for k in ("title", "name"))):
                name = ""
            rois[i] = Roi(name, geom, props, path, not changed)
            order.append(i)
            continue
        if name in rois:
            log.warning("ROI %s: several features share this name; unioned", name)
            prev = rois[name]
            rois[name] = Roi(name, unary_union([prev.geom, geom]), prev.props, path, False)
            continue
        rois[name] = Roi(name, geom, props, path, not changed)
        order.append(name)
    out = [rois[n] for n in order]
    single = len(out) == 1 and len(feats) == 1 and isinstance(doc, dict) and not wrapped
    bare = isinstance(doc, dict) and doc.get("type") in _AREA_TYPES
    for r in out:
        # A source file is reusable by both tools only if it holds exactly this ROI, is not a bare
        # geometry (pmpoint needs a Feature), and has no holes (pmpoint aborts, punkst fills them).
        r.tool_ok = r.tool_ok and single and not bare and not has_holes(r.geom) and punkst_ok(r.geom)
        if has_holes(r.geom):
            log.warning("ROI %s has holes: punkst fills them and pmpoint rejects them; "
                        "tool copies keep exterior rings only", r.name)
    cid = {r.props.get("catalogId") for r in out} - {None, ""}
    log.debug("loaded %d ROI(s) from %s%s", len(out), path,
              f" (catalogId {', '.join(sorted(cid))})" if cid else "")
    return out


def load_roi(path, name=None):
    """Load exactly one ROI (by name if the file has several)."""
    rois = load_rois(path)
    if name is not None:
        rois = [r for r in rois if r.name == name]
        if not rois:
            raise UserFixableError(f"no ROI named {name!r} in {path}")
    if len(rois) != 1:
        raise UserFixableError(f"{path} holds {len(rois)} ROIs; pick one by name: "
                               + ", ".join(r.name for r in rois))
    return rois[0]


# ---------------------------------------------------------------- punkst ring check

PUNKST_SCALE = 10   # punkst snaps GeoJSON coordinates to llround(x * 10) (region_query.cpp)


def _punkst_ints(ring):
    """Ring coords as punkst sees them: llround(x*10), closing point and repeats dropped,
    collinear vertices trimmed (Clipper TrimCollinear)."""
    a = np.asarray(ring, dtype=float)[:, :2] * PUNKST_SCALE
    p = (np.sign(a) * np.floor(np.abs(a) + 0.5)).astype(np.int64)
    while len(p) > 1 and (p[0] == p[-1]).all():
        p = p[:-1]
    keep = np.r_[True, (np.diff(p, axis=0) != 0).any(axis=1)]
    p = p[keep]
    while len(p) >= 3:
        prv, nxt = np.roll(p, 1, axis=0), np.roll(p, -1, axis=0)
        cross = (p[:, 0] - prv[:, 0]) * (nxt[:, 1] - prv[:, 1]) - (p[:, 1] - prv[:, 1]) * (nxt[:, 0] - prv[:, 0])
        if (cross != 0).all():
            break
        p = p[np.r_[np.flatnonzero(cross == 0)[0] != np.arange(len(p))]]
    return p


def punkst_bad_vertices(ring):
    """Vertex indices (of `_punkst_ints(ring)`) that make punkst reject the ring.

    punkst's has_self_intersection() uses Clipper2 SegmentsIntersect(inclusive=true), which returns
    true whenever the start of one segment lies on the infinite LINE of a non-parallel,
    non-adjacent segment. Rings traced on a regular grid (detect blobs) hit this all the
    time, and punkst then aborts with "No valid Polygon or MultiPolygon rings".
    Returns (ints, bad_index_array); an empty array means punkst accepts the ring.
    """
    p = _punkst_ints(ring)
    n = len(p)
    if n < 4:
        return p, (np.arange(n) if n < 3 else np.array([], dtype=int))
    a, d = p.astype(float), (np.roll(p, -1, axis=0) - p).astype(float)
    i, j = np.triu_indices(n, k=2)
    adj = (i == 0) & (j == n - 1)
    i, j = i[~adj], j[~adj]
    ai, aj, bi, bj = a[i], a[j], a[i] + d[i], a[j] + d[j]
    shared = ((ai == aj).all(1) | (ai == bj).all(1) | (bi == aj).all(1) | (bi == bj).all(1))
    d1, d2 = d[i], d[j]
    cp = d1[:, 1] * d2[:, 0] - d2[:, 1] * d1[:, 0]
    dx, dy = ai[:, 0] - aj[:, 0], ai[:, 1] - aj[:, 1]
    t1 = dx * d2[:, 1] - dy * d2[:, 0]
    t2 = dx * d1[:, 1] - dy * d1[:, 0]
    pass1 = np.where(t1 > 0, (cp >= 0) & (t1 <= cp), (cp <= 0) & (t1 >= cp))
    hit2 = np.where(t2 > 0, (cp > 0) & (t2 <= cp), (cp < 0) & (t2 >= cp))
    inter = (cp != 0) & ((t1 == 0) | (pass1 & ((t2 == 0) | hit2)))
    bad = shared | inter
    return p, np.unique(np.r_[i[bad], j[bad]])


def punkst_ok(geom):
    """True if punkst keeps every exterior ring of `geom` (see punkst_bad_vertices)."""
    return all(len(punkst_bad_vertices(q.exterior.coords)[1]) == 0 for q in _polygons(geom))


def _punkst_nudge(poly, label, tries=60):
    """Move offending vertices by ~0.1-0.2 µm until punkst accepts the ring (deterministic)."""
    ring = np.asarray(poly.exterior.coords)[:-1, :2]
    rng = np.random.default_rng(len(ring))
    moved = 0
    for _ in range(tries):
        ints, bad = punkst_bad_vertices(np.vstack([ring, ring[:1]]))
        if len(bad) == 0:
            break
        # map punkst-int vertices back to ring rows by nearest position
        pts = ints[bad] / PUNKST_SCALE
        rows = np.unique(np.argmin(((ring[None, :, :] - pts[:, None, :]) ** 2).sum(-1), axis=1))
        ring[rows] += rng.choice([-1, 1], size=(len(rows), 2)) * rng.uniform(0.1, 0.2, size=(len(rows), 2))
        ring = np.round(ring, WRITE_DIGITS)
        moved += len(rows)
    else:
        log.warning("ROI %s: could not make the ring acceptable to punkst", label)
        return poly
    out = Polygon(ring)
    if not out.is_valid:
        return poly
    log.info("ROI %s: nudged %d vertex move(s) by <= 0.2 µm so punkst accepts the ring", label, moved)
    return out


def punkst_safe(geom, label="roi"):
    """Geometry whose exterior rings punkst accepts (unchanged if already fine)."""
    polys = [q if punkst_ok(q) else _punkst_nudge(Polygon(q.exterior), label) for q in _polygons(geom)]
    if all(a is b for a, b in zip(polys, _polygons(geom))):
        return geom
    return polys[0] if len(polys) == 1 else MultiPolygon(polys)


# ---------------------------------------------------------------- writing

def exterior_only(geom):
    """Drop interior rings (the tools cannot represent holes)."""
    polys = [Polygon(p.exterior) for p in _polygons(geom)]
    return polys[0] if len(polys) == 1 else MultiPolygon(polys)


WRITE_DIGITS = 4   # coordinates are written rounded to 1e-4 µm


def _round(geom, ndigits=WRITE_DIGITS):
    return shapely.transform(geom, lambda c: np.round(c, ndigits))


def _coords(geom):
    """MultiPolygon coordinates (closed exterior rings), rounded as written."""
    return [[_round(p.exterior).coords[:]] for p in _polygons(geom)]


def _tool_safe(geom, label):
    geom = _geom(geom)
    geom, _ = _clean(geom, label)
    if has_holes(geom):
        log.warning("ROI %s: dropping %d hole(s); punkst/pmpoint cannot use them", label,
                    sum(len(p.interiors) for p in _polygons(geom)))
        geom = exterior_only(geom)
    return punkst_safe(_round(geom), label)


def tool_safe(geom, label="roi"):
    """The geometry exactly as `write_roi` / `write_roi_collection` will write it (valid, holes dropped,
    rounded, nudged so punkst accepts it). Apply it once before writing one ROI to several files, so
    the nudge (and its log line) happens once."""
    return _tool_safe(geom, label)


DEFAULT_ZOOM = 18          # CartoScope zoomLevel when the Catalog states none (the genes PMTiles max zoom it uses)
# PROVISIONAL: no CartoStore catalog.yaml states a CartoScope zoom yet, so these key names are a guess; PMTiles
# max-zoom keys (max_zoom, maxzoom) are deliberately not read, they are not the CartoScope zoomLevel.
ZOOM_KEYS = ("zoomLevel", "zoom")


def catalog_id(ds):
    """The Catalog `id` of the Sample (CartoScope catalogId), or ''."""
    if ds is None:
        return ""
    try:
        for cat, _ in ds.catalogs():
            if cat.get("id"):
                return str(cat["id"])
    except Exception as e:   # noqa: BLE001 - only a convenience default
        log.debug("catalog id lookup failed: %s", e)
    return ""


_dataset_catalog_id = catalog_id     # roi_doc / write_roi take a `catalog_id` argument of the same name


def catalog_zoom(ds):
    """The zoom level the Sample's catalog.yaml states (top level, or under assets.sge), else None."""
    if ds is None:
        return None
    try:
        cats = [c for c, _ in ds.catalogs()]
    except Exception as e:   # noqa: BLE001 - only a convenience default
        log.debug("catalog zoom lookup failed: %s", e)
        return None
    for cat in cats:
        sge = (cat.get("assets") or {}).get("sge") if isinstance(cat.get("assets"), dict) else None
        for where in (cat, sge if isinstance(sge, dict) else {}):
            for k in ZOOM_KEYS:
                v = where.get(k)
                if isinstance(v, (int, float, str)) and not isinstance(v, bool):
                    try:
                        return int(v)
                    except ValueError:
                        log.warning("catalog %s %r is not a zoom level; using %d", k, v, DEFAULT_ZOOM)
    return None


def roi_zoom(ds=None, zoom=None):
    """zoomLevel to write: `zoom` when given, else the Catalog's (catalog_zoom), else DEFAULT_ZOOM."""
    if zoom is not None:
        return int(zoom)
    z = catalog_zoom(ds)
    return DEFAULT_ZOOM if z is None else z


def _zoom_prop(props):
    """A source file's zoomLevel (int) or None."""
    try:
        z = props.get("zoomLevel")
        return int(z) if z is not None and not isinstance(z, bool) else None
    except (TypeError, ValueError):
        return None


def roi_doc(geom, name, color=DEFAULT_COLOR, catalog_id=None, zoom=None, dataset=None, **props):
    """CartoScope single-ROI wrapper dict (MultiPolygon, exterior rings only).

    dataset: a Dataset whose Catalog supplies the catalogId (when `catalog_id` is None) and the zoomLevel (when
    `zoom` is None and catalog.yaml states one; else 18)."""
    geom = _tool_safe(geom, name)
    if catalog_id is None:
        catalog_id = _dataset_catalog_id(dataset)
    return {
        "catalogId": catalog_id or "",
        "expectedLoadingOption": "all",
        "zoomLevel": roi_zoom(dataset, zoom),
        "title": name,
        "color": color,
        "geometry": {
            "type": "Feature",
            "properties": dict(props),
            "geometry": {"type": "MultiPolygon", "coordinates": _coords(geom)},
        },
    }


def write_roi(path, geom, name, color=DEFAULT_COLOR, catalog_id=None, zoom=None, dataset=None, **props):
    """Write the CartoScope wrapper format (loads in CartoScope, punkst and pmpoint).

    `geom` may be a shapely geometry or a Roi. Holes are dropped with a warning. Extra keyword
    arguments go into the Feature's `properties`. CartoScope refuses an upload whose catalogId differs from the
    loaded Dataset: pass the Dataset as `dataset` (its Catalog id and zoom are written) or the id as `catalog_id`
    ('' writes an empty one). Returns the path.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(roi_doc(geom, name, color, catalog_id, zoom, dataset, **props), indent=2) + "\n")
    return path


def write_roi_collection(path, rois):
    """Write several ROIs as a FeatureCollection (properties: title, name, color, + props).

    For tools this file means the UNION of all ROIs; use one file per ROI to extract each.
    """
    feats = []
    for r in rois:
        geom = _tool_safe(r.geom, r.name)
        props = {k: v for k, v in r.props.items() if not isinstance(v, (dict, list))}
        props.update(title=r.name, name=r.name, color=r.color)
        feats.append({"type": "Feature", "properties": props,
                      "geometry": {"type": "MultiPolygon", "coordinates": _coords(geom)}})
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"type": "FeatureCollection", "features": feats}, indent=2) + "\n")
    return path


def roi_hash(roi, ndigits=2, length=12):
    """Stable short hash of the geometry (coords rounded to `ndigits` µm), for cache keys.

    Independent of the name, color, ring start point and orientation, and identical for a
    geometry and its written copy (coords are first rounded as `write_roi` rounds them, and a
    one-part MultiPolygon, as written, hashes like its Polygon).
    """
    polys = _polygons(roi)
    geom = polys[0] if len(polys) == 1 else _geom(roi)
    geom = shapely.normalize(shapely.set_precision(_round(geom), 10.0 ** -ndigits))
    wkt = shapely.to_wkt(geom, rounding_precision=ndigits, trim=True)
    return hashlib.sha1(wkt.encode()).hexdigest()[:length]


def tool_geojson(roi, tmpdir=None):
    """Path to a GeoJSON file that punkst and pmpoint both accept for this one ROI.

    Reuses the source file when it already qualifies; otherwise writes a content-addressed
    wrapper `<tmpdir>/<name>.<hash>.geojson` (default tmpdir: $TMPDIR/cartoagent-roi).
    """
    if not isinstance(roi, Roi):
        roi = Roi("roi", roi)
    if roi.tool_ok and roi.source is not None and Path(roi.source).exists():
        return Path(roi.source)
    tmpdir = Path(tmpdir) if tmpdir else Path(tempfile.gettempdir()) / "cartoagent-roi"
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in roi.name) or "roi"
    path = tmpdir / f"{safe}.{roi_hash(roi)}.geojson"
    if not path.exists():
        write_roi(path, roi.geom, roi.name, roi.color, roi.props.get("catalogId", ""),
                  zoom=_zoom_prop(roi.props))
    return path


# ---------------------------------------------------------------- shapes

def circle(cx, cy, r, n=72):
    """Regular n-gon inscribed in the circle (area = n/2 r^2 sin(2pi/n), 0.13% low for n=72)."""
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    return Polygon(np.column_stack([cx + r * np.cos(t), cy + r * np.sin(t)]))


def rect(xmin, ymin, xmax, ymax):
    if xmax <= xmin or ymax <= ymin:
        raise UserFixableError(f"empty rectangle ({xmin}, {ymin}, {xmax}, {ymax})")
    return shapely.box(xmin, ymin, xmax, ymax)


def parse_bbox(s):
    """'xmin,ymin,xmax,ymax' (µm) -> tuple of floats, or None for an empty value."""
    if not s:
        return None
    try:
        v = [float(x) for x in str(s).split(",")]
    except ValueError:
        v = []
    if len(v) != 4 or v[0] >= v[2] or v[1] >= v[3]:
        raise UserFixableError(f"--bbox must be xmin,ymin,xmax,ymax with min < max, got '{s}'")
    return tuple(v)


def fit_circle(obj, method="area"):
    """Return (cx, cy, r) for a Roi, polygon, or (N, 2) point array.

    method="area": centroid + equal-area radius (points: of their convex hull).
    method="mec":  minimum enclosing circle.
    """
    if isinstance(obj, (Roi,)) or hasattr(obj, "geom_type"):
        geom = _geom(obj)
    else:
        pts = np.asarray(obj, dtype=float).reshape(-1, 2)
        geom = shapely.multipoints(pts)
    if method == "mec":
        c = shapely.centroid(shapely.minimum_bounding_circle(geom))
        return float(c.x), float(c.y), float(shapely.minimum_bounding_radius(geom))
    if method != "area":
        raise ValueError(f"fit_circle: unknown method {method!r} (area|mec)")
    if geom.area <= 0:
        geom = geom.convex_hull
    if geom.area <= 0:
        raise UserFixableError("fit_circle: geometry has no area")
    c = geom.centroid
    return float(c.x), float(c.y), math.sqrt(geom.area / math.pi)


# ---------------------------------------------------------------- set ops / queries

def bounds(rois, pad=0.0):
    """(xmin, ymin, xmax, ymax) of one or several Rois/geometries, padded by `pad` µm."""
    items = rois if isinstance(rois, (list, tuple)) else [rois]
    b = np.array([_geom(r).bounds for r in items])
    return (float(b[:, 0].min() - pad), float(b[:, 1].min() - pad),
            float(b[:, 2].max() + pad), float(b[:, 3].max() + pad))


def union(rois, name="union", **props):
    """One Roi covering all given Rois/geometries."""
    return Roi(name, _area_only(unary_union([_geom(r) for r in rois])), dict(props))


def buffer(roi, d, name=None, **kw):
    """Roi grown (d > 0) or shrunk (d < 0) by d µm. kw go to shapely buffer (e.g. quad_segs)."""
    src = roi if isinstance(roi, Roi) else Roi("roi", roi)
    geom = _area_only(shapely.buffer(src.geom, d, **kw))
    if geom.is_empty:
        raise UserFixableError(f"ROI {src.name}: buffer({d}) is empty")
    return Roi(name or f"{src.name}_buf{d:g}", geom, dict(src.props))


def contains_xy(roi, x, y, boundary=True):
    """Vectorized point-in-ROI mask. boundary=True counts edge points as inside (like punkst)."""
    geom = _geom(roi)
    shapely.prepare(geom)
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    return shapely.intersects_xy(geom, x, y) if boundary else shapely.contains_xy(geom, x, y)


# ---------------------------------------------------------------- auto-detection (module doc)

SHAPE_DEFAULTS = {   # per-shape defaults (compact structures such as glomeruli: circles; infiltrates: blobs)
    "circle": dict(sigma=8.0, min_frac=0.5, min_radius=40.0, max_radius=200.0, min_mass=500.0, pad=0.0),
    "blob": dict(sigma=12.0, min_frac=0.3, min_radius=25.0, max_radius=None, min_mass=1000.0, pad=0.0),
}


def pick_factors(mm, genes, min_share=0.1):
    """Target factors for marker genes from a genes x factors model matrix.

    Each gene votes for its top-share factor; voted factors with gene-averaged share >= min_share
    are kept. Returns (factors sorted by share, table K share mass_frac enrichment votes picked).
    Genes missing from the matrix are dropped with a warning (error if none remain).
    """
    have = [g for g in genes if g in mm.index]
    miss = [g for g in genes if g not in mm.index]
    if miss:
        log.warning("marker genes not in the model matrix (dropped): %s", ", ".join(miss))
    if not have:
        raise UserFixableError(f"none of the marker genes {genes} is in the model matrix")
    sub = mm.loc[have].astype(float)
    share = sub.div(sub.sum(axis=1).replace(0, np.nan), axis=0).fillna(0)
    tab = pd.DataFrame({"K": [int(k) for k in mm.columns],
                        "share": share.mean(axis=0).to_numpy(),
                        "mass_frac": (sub.sum(axis=0) / sub.to_numpy().sum()).to_numpy(),
                        "enrichment": ((sub.sum(axis=0) / mm.sum(axis=0)) /
                                       (sub.to_numpy().sum() / mm.to_numpy().sum())).to_numpy()})
    votes = share.idxmax(axis=1)
    tab["votes"] = [",".join(g for g, k in votes.items() if k == K) for K in tab["K"]]
    tab["picked"] = (tab["votes"] != "") & (tab["share"] >= min_share)
    tab = tab.sort_values(["share", "K"], ascending=[False, True]).reset_index(drop=True)
    picked = [int(k) for k in tab.loc[tab["picked"], "K"]]
    if not picked:
        raise UserFixableError(f"no factor holds >= {min_share} of the markers' weight; "
                               "lower --pick-min-share or give --factors")
    return picked, tab


def target_mass(df, lid, factors):
    """Per-molecule mass of the target factors: sum of P over top-k slots with K in factors."""
    fs = np.asarray(sorted(factors))
    out = np.zeros(len(df))
    for i in (1, 2, 3):
        k, p = f"{lid}_K{i}", f"{lid}_P{i}"
        if k in df.columns:
            out += np.where(np.isin(df[k].to_numpy(), fs), df[p].to_numpy(dtype=float), 0.0)
    return out


class Grid:
    """Regular grid over bounds; cell (row j, col i) covers x0+i*g .. and y0+j*g .. (row 0 = ymin)."""

    def __init__(self, bounds, step):
        self.x0, self.y0, x1, y1 = map(float, bounds)
        self.step = float(step)
        self.nx = int(math.floor((x1 - self.x0) / step)) + 1
        self.ny = int(math.floor((y1 - self.y0) / step)) + 1

    @property
    def shape(self):
        return (self.ny, self.nx)

    @property
    def extent(self):
        return (self.x0, self.x0 + self.nx * self.step, self.y0, self.y0 + self.ny * self.step)

    def index(self, x, y):
        i = np.clip(((np.asarray(x) - self.x0) // self.step).astype(np.int64), 0, self.nx - 1)
        j = np.clip(((np.asarray(y) - self.y0) // self.step).astype(np.int64), 0, self.ny - 1)
        return j, i

    def accumulate(self, x, y, w=None):
        j, i = self.index(x, y)
        return np.bincount(j * self.nx + i, weights=w, minlength=self.nx * self.ny).astype(float).reshape(self.shape)

    def cell_boxes(self, mask):
        j, i = np.nonzero(mask)
        x = self.x0 + i * self.step
        y = self.y0 + j * self.step
        return shapely.box(x, y, x + self.step, y + self.step)


def density_maps(df, tmass, grid, sigma):
    """Raw and smoothed (total, target) rasters and the smoothed target fraction."""
    from scipy import ndimage
    x, y = df["x"].to_numpy(), df["y"].to_numpy()
    tot = grid.accumulate(x, y)
    tgt = grid.accumulate(x, y, tmass)
    s = sigma / grid.step
    stot = ndimage.gaussian_filter(tot, s, mode="constant")
    stgt = ndimage.gaussian_filter(tgt, s, mode="constant")
    frac = np.divide(stgt, stot, out=np.zeros_like(stot), where=stot > 1e-9)
    return {"tot": tot, "tgt": tgt, "stot": stot, "stgt": stgt, "frac": frac,
            "density": stot / grid.step ** 2}


def components(maps, grid, min_frac, min_density, min_area=0.0):
    """Connected components of the thresholded fraction map -> list of shapely geometries."""
    from scipy import ndimage
    mask = (maps["frac"] >= min_frac) & (maps["density"] >= min_density)
    lab, n = ndimage.label(mask, structure=np.ones((3, 3), dtype=int))
    if n == 0:
        return []
    sizes = np.bincount(lab.ravel())[1:] * grid.step ** 2
    keep = np.nonzero(sizes >= min_area)[0] + 1
    log.info("mask: %d component(s); %d with area >= %.0f µm²", n, len(keep), min_area)
    return [shapely.coverage_union_all(grid.cell_boxes(lab == c)) for c in keep]


def merge_circles(geoms):
    """Equal-area circles per geometry; overlapping circles are merged (refit on the union)."""
    groups = [[g] for g in geoms]
    while True:
        circ = [fit_circle(shapely.union_all(gs), method="area") for gs in groups]
        merged = False
        for a in range(len(circ)):
            for b in range(a + 1, len(circ)):
                (xa, ya, ra), (xb, yb, rb) = circ[a], circ[b]
                if math.hypot(xa - xb, ya - yb) < ra + rb:
                    groups[a] += groups.pop(b)
                    merged = True
                    break
            if merged:
                break
        if not merged:
            return circ, groups


def blob_geoms(geoms, grid_step, pad):
    """Smoothed, hole-free polygons; overlapping ones (after padding) merged."""
    out = []
    for g in geoms:
        g = g.buffer(grid_step, quad_segs=4).buffer(-grid_step, quad_segs=4).simplify(grid_step / 2)
        g = exterior_only(_area_only(g))
        if pad:
            g = g.buffer(pad, quad_segs=8)
        out.append(g)
    if not out:
        return []
    u = shapely.union_all(out)
    return [exterior_only(p) for p in _polygons(u)]


def roi_stats(geom, x, y, tmass):
    """(n_molecules, target_mass) of molecules inside geom."""
    xmin, ymin, xmax, ymax = geom.bounds
    sel = np.nonzero((x >= xmin) & (x <= xmax) & (y >= ymin) & (y <= ymax))[0]
    inside = sel[contains_xy(geom, x[sel], y[sel])]
    return int(len(inside)), float(tmass[inside].sum())


def gene_mass(df, genes):
    """Per-molecule mass of the target genes: 1 for a molecule of one of `genes`, else 0 (no model involved)."""
    return np.isin(df["gene"].astype(str).to_numpy(), np.asarray(sorted(genes))).astype(float)


def detect(df, lid, factors, shape="circle", grid=4.0, sigma=None, min_frac=None, min_density=0.05,
           min_mass=None, min_radius=None, max_radius=None, pad=None, bounds=None, centre_box=None,
           prefix="roi", genes=None):
    """Detect ROIs in a decode table (x y gene <lid>_K1..P3). Returns (table, [Roi], maps, Grid, params).
    The target mass of a molecule is the P of the target factors, or with `genes` (model-free) 1 for a
    molecule of one of those genes. Unset parameters take the SHAPE_DEFAULTS of `shape`. centre_box: keep
    only ROIs whose centre lies in (xmin, ymin, xmax, ymax), so ROIs cut by the loaded window's edge can be
    excluded."""
    if shape not in SHAPE_DEFAULTS:
        raise UserFixableError(f"unknown ROI shape '{shape}' ({', '.join(SHAPE_DEFAULTS)})")
    par = dict(SHAPE_DEFAULTS[shape])
    for k, v in dict(sigma=sigma, min_frac=min_frac, min_mass=min_mass, min_radius=min_radius,
                     max_radius=max_radius, pad=pad).items():
        if v is not None:
            par[k] = v
    par.update(shape=shape, grid=grid, min_density=min_density, factors=sorted(factors),
               genes=sorted(genes) if genes else None, target="genes" if genes else "factors")
    if bounds is None:
        bounds = (df["x"].min(), df["y"].min(), df["x"].max(), df["y"].max())
    g = Grid(bounds, grid)
    tm = gene_mass(df, genes) if genes else target_mass(df, lid, factors)
    maps = density_maps(df, tm, g, par["sigma"])
    comps = components(maps, g, par["min_frac"], min_density, min_area=math.pi * (par["min_radius"] / 2) ** 2)
    x, y = df["x"].to_numpy(), df["y"].to_numpy()
    cands = []
    if shape == "circle":
        circ, _ = merge_circles(comps)
        if len(circ) < len(comps):
            log.info("merged %d overlapping circles into %d", len(comps), len(circ))
        for cx, cy, r in circ:
            r += par["pad"]
            cands.append(("circle", circle(cx, cy, r), cx, cy, r))
    else:
        for geom in blob_geoms(comps, grid, par["pad"]):
            c = geom.centroid
            cands.append(("blob", geom, c.x, c.y, math.sqrt(geom.area / math.pi)))
    rows, dropped = [], {"radius": 0, "mass": 0, "centre": 0}
    for kind, geom, cx, cy, r in cands:
        if centre_box is not None and not (centre_box[0] <= cx <= centre_box[2] and
                                           centre_box[1] <= cy <= centre_box[3]):
            dropped["centre"] += 1
            continue
        r0 = r - par["pad"]   # size filter on the unpadded radius
        if r0 < par["min_radius"] or (par["max_radius"] is not None and r0 > par["max_radius"]):
            dropped["radius"] += 1
            continue
        n, mass = roi_stats(geom, x, y, tm)
        if mass < par["min_mass"]:
            dropped["mass"] += 1
            continue
        rows.append(dict(kind=kind, cx=cx, cy=cy, radius=r, area=geom.area, score=mass / max(n, 1),
                         n_molecules=n, target_mass=mass, geom=geom))
    log.info("%d candidate ROI(s): %d kept, %d dropped by radius [%s, %s], %d by min mass %.0f%s",
             len(cands), len(rows), dropped["radius"], par["min_radius"], par["max_radius"],
             dropped["mass"], par["min_mass"],
             f", {dropped['centre']} with centre outside the bbox" if centre_box is not None else "")
    rows.sort(key=lambda r: (-r["score"], r["cx"], r["cy"]))
    rois, recs = [], []
    width = max(2, len(str(len(rows))))
    for i, r in enumerate(rows, 1):
        rid = f"{prefix}_{i:0{width}d}"
        geom = r.pop("geom")
        rois.append(Roi(rid, geom, {"kind": r["kind"], "score": round(r["score"], 4)}))
        recs.append({"roi_id": rid, **r, "factors": ",".join(map(str, sorted(factors))),
                     "genes": ",".join(sorted(genes)) if genes else "",
                     "min_frac": par["min_frac"], "sigma": par["sigma"]})
    cols = ["roi_id", "kind", "cx", "cy", "radius", "area", "score", "n_molecules", "factors", "genes",
            "target_mass", "min_frac", "sigma"]
    return pd.DataFrame(recs, columns=cols), rois, maps, g, par


# ---------------------------------------------------------------- ring controls

HEX_DISK = 0.6      # a hexagon centre stands for a disk of 0.6 x pitch (just over the 0.577 circumradius)
SLIT_UM = 0.5       # width of the cut that opens a hole (the tools cannot represent holes)


def hex_union(x, y, pitch, smooth=None):
    """Union of the hexagons centred at x, y (disks of HEX_DISK x pitch), closed by `smooth` µm (default one
    pitch: gaps of about a hexagon close and jagged edges round) and simplified by a quarter pitch."""
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    if len(x) == 0:
        return Polygon()
    u = shapely.union_all(shapely.buffer(shapely.points(np.column_stack([x, y])), HEX_DISK * pitch, quad_segs=2))
    s = pitch if smooth is None else smooth
    if s:
        u = u.buffer(s, quad_segs=4).buffer(-s, quad_segs=4)
    return _area_only(u.simplify(pitch * 0.25))


def open_holes(geom, slit=SLIT_UM):
    """The geometry with every hole opened by a `slit` µm wide vertical cut from the hole up through the
    polygon's top edge, so it is written without losing the hole (punkst fills holes, pmpoint rejects them).
    Only the slit's area is lost."""
    out = []
    for p in _polygons(geom):
        q = p
        for _ in range(4 * len(p.interiors) + 4):
            holes = [h for part in _polygons(q) for h in part.interiors]
            if not holes:
                break
            pt = Polygon(holes[0]).representative_point()
            cut = LineString([(pt.x, pt.y), (pt.x, q.bounds[3] + 1.0)]).buffer(slit / 2, cap_style="flat")
            q = _area_only(q.difference(cut))
        else:
            log.warning("could not open every hole of a ring part; its holes will be filled when written")
        out += [r for r in _polygons(q) if r.area > 0]
    if not out:
        return Polygon()
    return out[0] if len(out) == 1 else MultiPolygon(out)


def ring_roi(source, gap, outer, context=None, name="ring", min_part=0.0, slit=SLIT_UM, **props):
    """A control ring around source ROI(s): the annulus between `gap` and `outer` µm from the union of the source
    polygons, optionally intersected with a context geometry (e.g. hex_union of the hexagons of chosen factors),
    holes opened (open_holes), parts smaller than `min_part` µm² dropped. The ring never touches the source
    (gap > 0). Ported from carto-ops-custom roi_story.hotspots_and_ring."""
    if not (gap > 0 and outer > gap):
        raise UserFixableError(f"--ring GAP,OUTER needs 0 < GAP < OUTER (µm), got {gap:g},{outer:g}")
    items = source if isinstance(source, (list, tuple)) else [source]
    hot = _area_only(unary_union([_geom(r) for r in items]))
    if hot.is_empty:
        raise UserFixableError("ring: the source ROI is empty")
    # the inner buffer's round corners are polygons inscribed in the arc: widen them so no point is < gap (before
    # the rounding and punkst nudge of write_roi, which can move a vertex ~0.2 µm)
    q = 8
    inner = shapely.buffer(hot, gap / math.cos(math.pi / (4 * q)), quad_segs=q)
    ring = shapely.difference(shapely.buffer(hot, outer, quad_segs=q), inner)
    if context is not None:
        ring = shapely.intersection(ring, _geom(context))
    ring = _area_only(ring)
    parts = [p for p in _polygons(ring) if p.area >= min_part]
    if not parts:
        raise UserFixableError("ring: empty (no context tissue between GAP and OUTER around the source)")
    ring = open_holes(parts[0] if len(parts) == 1 else MultiPolygon(parts), slit)
    return Roi(name, ring, dict(props))


# ---------------------------------------------------------------- window fields

GENE_LOG_CAP = 8.0   # field_pick: a gene's log ratio is capped at log(8), so one dense gene cannot carry a window


def window_bins(size, step):
    """(columns, rows) of grid cells a W x H µm window spans: rounded up, so the scored window holds the field."""
    w, h = size
    if not (w > 0 and h > 0 and step > 0):
        raise UserFixableError(f"--size W,H and --step-um must be positive, got size {w:g},{h:g} step {step:g}")
    return max(1, int(math.ceil(w / step - 1e-9))), max(1, int(math.ceil(h / step - 1e-9)))


def box_sum(a, wb, hb):
    """Sum of `a` (rows = y) over every hb x wb window: element (j, i) = window with first row j, first col i."""
    s = np.pad(a, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    return s[hb:, wb:] - s[:-hb, wb:] - s[hb:, :-wb] + s[:-hb, :-wb]


def _check_window(grid, wb, hb):
    if wb > grid.nx or hb > grid.ny:
        raise UserFixableError(f"the window ({wb * grid.step:g} x {hb * grid.step:g} µm) is larger than the "
                               f"searched area ({grid.nx * grid.step:g} x {grid.ny * grid.step:g} µm)")


def factor_window_scores(hexes, factors, grid, wb, hb, within=None, min_host=None):
    """Mean posterior of `factors` (summed per hexagon) over each window's hexagons (ms_hex_pick).

    hexes: load_hexes table (x y and factor columns 0..K-1). within: host factors; a hexagon counts only when its
    top factor, the listed program factors excluded, is a host, and a window needs at least min_host of its
    hexagons kept. Returns dict(score, tissue (hexagons per window), kept, valid, v, keep, P)."""
    ks = sorted(c for c in hexes.columns if isinstance(c, (int, np.integer)))
    P = hexes[ks].to_numpy(dtype=float)
    col = {int(k): i for i, k in enumerate(ks)}
    miss = [k for k in factors if int(k) not in col]
    if miss:
        raise UserFixableError(f"factor(s) {miss} not in the hexagon table (factors 0..{len(ks) - 1})")
    fi = [col[int(k)] for k in factors]
    v = P[:, fi].sum(axis=1)
    keep = np.ones(len(P), dtype=bool)
    if within:
        Q = P.copy()
        Q[:, fi] = -1.0                                   # host = top factor besides the program
        keep = np.isin(np.asarray(ks)[Q.argmax(axis=1)], np.asarray(sorted(within)))
    j, i = grid.index(hexes["x"].to_numpy(), hexes["y"].to_numpy())
    flat = j * grid.nx + i
    size = grid.nx * grid.ny

    def acc(w=None, m=None):
        sel = slice(None) if m is None else m
        wts = None if w is None else w[sel]
        return np.bincount(flat[sel], weights=wts, minlength=size).astype(float).reshape(grid.shape)

    t = box_sum(acc(), wb, hb)
    a = box_sum(acc(v, keep), wb, hb)
    n = box_sum(acc(None, keep), wb, hb)
    score = a / np.maximum(n, 1)
    valid = n > 0
    if within:
        valid &= n >= (min_host or 0.0) * t
    return {"score": score, "tissue": t, "kept": n, "valid": valid, "v": v, "keep": keep, "P": P, "ks": ks,
            "fi": fi, "flat_ij": (j, i)}


def gene_window_scores(df, genes, grid, wb, hb, weights=None, cap=GENE_LOG_CAP):
    """Co-enrichment of `genes` per window (field_pick): mean over genes of min(log((c + 1) / (E + 1)), log(cap)),
    c = the gene's molecules in the window, E = its section total x the window's share of the tissue cells
    (grid cells holding any molecule). Molecules are weighted by `count`. Returns dict(score, tissue, counts)."""
    x, y = df["x"].to_numpy(), df["y"].to_numpy()
    w = df["count"].to_numpy(dtype=float) if "count" in df.columns else np.ones(len(df))
    tissue = (grid.accumulate(x, y, w) > 0).astype(float)
    T = box_sum(tissue, wb, hb)
    ntis = max(tissue.sum(), 1.0)
    g = df["gene"].astype(str).to_numpy()
    weights = list(weights) if weights else [1.0] * len(genes)
    if len(weights) != len(genes):
        raise UserFixableError(f"--gene-weights needs one weight per gene ({len(genes)}), got {len(weights)}")
    score = np.zeros_like(T)
    counts = {}
    for gene, wt in zip(genes, weights):
        m = g == gene
        H = grid.accumulate(x[m], y[m], w[m])
        c = box_sum(H, wb, hb)
        E = H.sum() * T / ntis
        score += wt * np.minimum(np.log((c + 1) / (E + 1)), math.log(cap))
        counts[gene] = c
    score /= sum(weights)
    return {"score": score, "tissue": T, "valid": T > 0, "counts": counts}


def molecule_window_scores(df, layer, factors, grid, wb, hb, report=()):
    """Soft-mass share of `factors` per window, on molecules (ported from the miniagent zoom-window pick):
    score = sum over the window's molecules of count x P of the factors (top-3 slots of `layer`) / sum of count.
    `report`: further labels whose share is computed too, not scored. Returns dict(score, tissue (molecules per
    window), valid, shares {K: share per window}, cells_total, cells_target (per grid cell))."""
    x, y = df["x"].to_numpy(), df["y"].to_numpy()
    w = df["count"].to_numpy(dtype=float) if "count" in df.columns else np.ones(len(df))
    tot_cells = grid.accumulate(x, y, w)
    T = box_sum(tot_cells, wb, hb)
    labels = list(dict.fromkeys([int(k) for k in factors] + [int(k) for k in report or ()]))
    cells = {k: grid.accumulate(x, y, w * target_mass(df, layer, [k])) for k in labels}
    tgt_cells = sum((cells[int(k)] for k in factors), np.zeros(grid.shape))
    valid = T > 0.5                                   # molecule counts are whole numbers
    den = np.where(valid, T, 1.0)
    shares = {k: np.where(valid, box_sum(cells[k], wb, hb) / den, 0.0) for k in labels}
    score = np.where(valid, box_sum(tgt_cells, wb, hb) / den, 0.0)
    return {"score": score, "tissue": T, "valid": valid, "shares": shares, "cells_total": tot_cells,
            "cells_target": tgt_cells}


def inside_cells(grid, geom):
    """1.0 for the grid cells whose centre lies inside `geom` (on its edge counts as inside), else 0.0."""
    xs = grid.x0 + (np.arange(grid.nx) + 0.5) * grid.step
    ys = grid.y0 + (np.arange(grid.ny) + 0.5) * grid.step
    X, Y = np.meshgrid(xs, ys)
    return contains_xy(geom, X.ravel(), Y.ravel()).reshape(grid.shape).astype(float)


def window_reach(bounds, size, min_inside, cell):
    """The box that holds every window with at least `min_inside` of its cells inside a region whose box is
    `bounds`: a window sticks out by at most the share of it allowed outside, plus a grid cell (never by more
    than its own size)."""
    px, py = (min(float(s), (1.0 - float(min_inside)) * float(s) + 2.0 * float(cell)) for s in size)
    return (bounds[0] - px, bounds[1] - py, bounds[2] + px, bounds[3] + py)


def pick_windows(score, tissue, valid, wb, hb, top, min_tissue, tiebreak=None):
    """Greedy non-overlapping picks: the best window whose tissue is >= min_tissue x the fullest window's, then
    the best one not overlapping any pick, and so on, up to `top`. Equal scores go to the window with the larger
    `tiebreak` (default: tissue), not to the first in the grid (the section's edge). Returns [(j, i, score)] and
    the gate mask."""
    ok = valid & (tissue >= min_tissue * tissue.max()) & np.isfinite(score)
    s = np.where(ok, score, -np.inf)
    tb = tissue if tiebreak is None else tiebreak
    picks = []
    for _ in range(int(top)):
        if not np.isfinite(s).any():
            break
        best = s.max()
        tie = s >= best - 1e-9 * max(1.0, abs(best))
        j, i = np.unravel_index(int(np.argmax(np.where(tie, tb, -np.inf))), s.shape)
        picks.append((int(j), int(i), float(s[j, i])))
        s[max(0, j - hb + 1):j + hb, max(0, i - wb + 1):i + wb] = -np.inf   # every window overlapping this one
    return picks, ok


def window_rect(grid, j, i, wb, hb, size):
    """The W x H µm rectangle centred on the scored window (j, i), and its centre."""
    cx = grid.x0 + (i + wb / 2) * grid.step
    cy = grid.y0 + (j + hb / 2) * grid.step
    w, h = size
    return shapely.box(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2), cx, cy


WINDOW_COLS = ["roi_id", "kind", "cx", "cy", "width", "height", "score", "section_mean", "kept_share",
               "section_kept_share", "tissue", "factors", "within_factors", "genes", "counts", "field_top",
               "min_host_used"]
WINDOW_REGION_COLS = ["region", "inside"]     # added after WINDOW_COLS when windows are searched inside an ROI
WINDOW_MOLECULE_COLS = ["molecules"]          # added with molecule scoring, then share_<K> per -k / report label


def window_columns(region=False, molecules=False, labels=()):
    """The columns of a window table: WINDOW_COLS, then the region and molecule columns when they apply."""
    return (WINDOW_COLS + (WINDOW_REGION_COLS if region else [])
            + (WINDOW_MOLECULE_COLS + [f"share_{k}" for k in labels] if molecules else []))


def _window_grid(bounds, step, cell):
    """(Grid, stride) for windows on a `cell` µm grid slid by `step` µm: the origin is snapped down to a multiple of
    `step`, so windows of every region lie on one lattice; `step` must be a whole number of cells."""
    stride = int(round(step / cell))
    if stride < 1 or abs(stride * cell - step) > 1e-6 * step:
        raise UserFixableError(f"--step-um ({step:g}) must be a whole multiple of --grid ({cell:g})")
    b = (math.floor(bounds[0] / step) * step, math.floor(bounds[1] / step) * step, bounds[2], bounds[3])
    return Grid(b, cell), stride


def detect_windows(size, top, min_tissue, step, bounds, prefix="win", hexes=None, factors=None, within=None,
                   min_host=None, molecules=None, genes=None, weights=None, cap=GENE_LOG_CAP, layer=None,
                   cell=None, area=None, min_inside=None, region=None, report=None):
    """Best `top` non-overlapping W x H windows (rect ROIs) over `bounds`, scored on hexagons (factors), on
    molecules (genes), or, with `layer`, on the soft mass of `factors` among the molecules of that decode layer
    (molecule_window_scores). Returns (table, [Roi], info). See factor_window_scores / gene_window_scores; windows
    below min_tissue are skipped; with `within`, min_host is halved (down to 0.02) until some window passes, and the
    value used is recorded. Ported from carto-ops-custom ms_hex_pick.py and field_pick.py (screenshot constants
    and the 16 px centre offset dropped).

    Inside a region (miniagent zoom-window pick): `area` is the search polygon (already eroded); a window is
    eligible only when at least `min_inside` of its grid cells have their centre inside it. `cell`: the grid in
    µm (default `step`); windows slide by `step` (a whole number of cells). With `area` or `layer` the grid origin
    is snapped to a multiple of `step` and the tissue gate is measured against the fullest eligible window.
    `region`: the region's name for the table; `report`: labels whose share is written but not scored."""
    new = area is not None or layer is not None
    if area is not None:   # a window may reach out of the region's box by up to 1 - min_inside of it
        bounds = (bounds[0] - size[0], bounds[1] - size[1], bounds[2] + size[0], bounds[3] + size[1])
    if new:
        grid, stride = _window_grid(bounds, float(step), float(step if cell is None else cell))
    else:
        grid, stride = Grid(bounds, step), 1
    wb, hb = window_bins(size, grid.step)
    if layer is not None and max(abs(wb * grid.step - size[0]), abs(hb * grid.step - size[1])) > 1e-6 * grid.step:
        raise UserFixableError(f"--size {size[0]:g},{size[1]:g} must be a whole number of --grid cells "
                               f"({grid.step:g} µm) with --score molecules, so that the molecules counted are "
                               "exactly those of the window written")
    _check_window(grid, wb, hb)
    info = {"grid": float(grid.step), "window_bins": [wb, hb], "min_tissue": min_tissue}
    gate, ins = None, None
    if new:
        gate = np.ones((grid.ny - hb + 1, grid.nx - wb + 1), dtype=bool)
        if stride > 1:
            J, I = np.indices(gate.shape)
            gate &= (J % stride == 0) & (I % stride == 0)
        info.update(step=float(step), stride_cells=stride, grid_origin=[grid.x0, grid.y0])
        if area is not None:
            ins = box_sum(inside_cells(grid, area), wb, hb) / float(wb * hb)
            gate &= ins >= float(min_inside) - 1e-9
            info.update(region=region, min_inside=float(min_inside), n_windows_inside=int(gate.sum()))

    def gated(sc):
        """(valid, tissue) for pick_windows: the region and step gates applied, the tissue measured against
        the fullest eligible window."""
        if gate is None:
            return sc["valid"], sc["tissue"]
        valid = sc["valid"] & gate
        return valid, np.where(valid, sc["tissue"], 0.0)

    if layer is not None:
        sc = molecule_window_scores(molecules, layer, factors, grid, wb, hb, report)
        valid, tis = gated(sc)
        picks, ok = pick_windows(sc["score"], tis, valid, wb, hb, top, min_tissue)
        inner = inside_cells(grid, area) if area is not None else np.ones(grid.shape)
        n_all = float((sc["cells_total"] * inner).sum())
        section_mean = float((sc["cells_target"] * inner).sum() / n_all) if n_all else float("nan")
        section_kept, mh = 1.0, None
        info.update(target="factors", score="molecules", layer=layer, factors=sorted(factors),
                    report_factors=[int(k) for k in (report or []) if int(k) not in factors],
                    section_mean_is=("share of the factors' soft mass among the molecules of the " +
                                     ("region (grid cells inside it)" if area is not None else "searched area")),
                    score_is="soft mass of the factors (count x P over the top-3 labels) / molecules in the window",
                    n_molecules=int(round(n_all)))
    elif genes:
        sc = gene_window_scores(molecules, genes, grid, wb, hb, weights, cap)
        valid, tis = gated(sc)
        picks, ok = pick_windows(sc["score"], tis, valid, wb, hb, top, min_tissue)
        section_mean = float(sc["score"][ok].mean()) if ok.any() else float("nan")
        section_kept, mh = 1.0, None
        info.update(target="genes", genes=list(genes), section_mean_is="mean score of the windows that pass the "
                    "tissue gate", log_cap=cap)
    else:
        if within and min_host is None:
            raise UserFixableError("window scoring within host factors needs min_host (--min-host)")
        mh = min_host if within else None
        while True:   # sparse hosts: relax the host share, and say so
            sc = factor_window_scores(hexes, factors, grid, wb, hb, within, mh)
            valid, tis = gated(sc)
            picks, ok = pick_windows(sc["score"], tis, valid, wb, hb, top, min_tissue, tiebreak=sc["kept"])
            if picks or not within or mh < 0.02:
                break
            mh /= 2
        if within and mh != min_host:
            log.warning("no window has >= %.3g of its hexagons led by host factors %s; relaxed to %.3g",
                        min_host, sorted(within), mh)
        section_mean = float(sc["v"].mean()) if len(sc["v"]) else float("nan")
        section_kept = float(sc["keep"].mean()) if len(sc["keep"]) else float("nan")
        info.update(target="factors", factors=sorted(factors), within=sorted(within) if within else None,
                    min_host=min_host, min_host_used=mh, section_mean_is="mean summed posterior of the factors "
                    "over every hexagon", n_hexes=int(len(sc["v"])))
    info.update(section_mean=section_mean, section_kept_share=section_kept, n_windows_ok=int(ok.sum()))
    if not picks:
        log.warning("no window passes the tissue gate (min_tissue %.2f)%s", min_tissue,
                    f" inside {region or 'the region'} (min_inside {min_inside:g})" if area is not None else "")
    tsrc = tis if gate is not None else sc["tissue"]
    tmax = float(tsrc.max()) if tsrc.size else 0.0
    labels = ([int(k) for k in sorted(factors)] + info["report_factors"]) if layer is not None else []
    width = max(2, len(str(len(picks))))
    rows, rois = [], []
    for n, (j, i, s) in enumerate(picks, 1):
        rid = f"{prefix}_{n:0{width}d}"
        geom, cx, cy = window_rect(grid, j, i, wb, hb, size)
        rec = {"roi_id": rid, "kind": "window", "cx": round(cx, 2), "cy": round(cy, 2), "width": float(size[0]),
               "height": float(size[1]), "score": round(s, 4), "section_mean": round(section_mean, 4),
               "kept_share": 1.0, "section_kept_share": round(section_kept, 4),
               "tissue": round(float(sc["tissue"][j, i]) / tmax, 3) if tmax else 0.0,
               "factors": ",".join(map(str, sorted(factors or []))), "within_factors":
               ",".join(map(str, sorted(within or []))), "genes": ",".join(genes or []), "counts": "",
               "field_top": "", "min_host_used": mh}
        if area is not None:
            rec.update(region=region or "", inside=round(float(ins[j, i]), 4))
        if layer is not None:
            rec["molecules"] = int(round(float(sc["tissue"][j, i])))
            rec.update({f"share_{k}": round(float(sc["shares"][k][j, i]), 4) for k in labels})
        elif genes:
            rec["counts"] = ",".join(f"{g}:{int(round(sc['counts'][g][j, i]))}" for g in genes)
        else:
            t = sc["tissue"][j, i]
            rec["kept_share"] = round(float(sc["kept"][j, i] / t), 4) if t else 0.0
            hj, hi = sc["flat_ij"]
            inwin = (hj >= j) & (hj < j + hb) & (hi >= i) & (hi < i + wb)
            if inwin.any():   # what the field holds besides the program: top factor shares
                Q = sc["P"][inwin].copy()
                Q[:, sc["fi"]] = -1.0
                tops = np.bincount(Q.argmax(axis=1), minlength=len(sc["ks"])) / inwin.sum()
                rec["field_top"] = ",".join(f"{sc['ks'][k]}:{tops[k]:.3f}" for k in np.argsort(-tops)[:4]
                                            if tops[k] > 0)
        rows.append(rec)
        rois.append(Roi(rid, geom, {"kind": "window", "score": rec["score"], "section_mean": rec["section_mean"],
                                    "kept_share": rec["kept_share"]}))
    cols = window_columns(area is not None, layer is not None, labels) if new else WINDOW_COLS
    return pd.DataFrame(rows, columns=cols), rois, info
