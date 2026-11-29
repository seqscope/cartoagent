"""Marks drawn over a map from a file (`plot panel --overlay FILE`).

The file is YAML with one top-level list `overlays:`. Each entry is one layer, drawn in the order given, in the
image's µm frame and its orientation (the image's `cartoagent draw` sidecar, as --roi):

    overlays:
      - {kind: lines, file: surface.geojson, feature: luminal_surface, style: dotted, width_pt: 0.75}
      - {kind: polygons, file: zones.geojson, fill: "@zone", alpha: 0.5, edge: none, key: "@name"}
      - {kind: circles, file: dividing.tsv, x: x, y: y, r_um: 8, style: dotted, width_pt: 0.6}
      - {kind: markers, file: cells.tsv, x: x, y: y, text: label, shape: arrowhead, r_um: 8}

Paths are read relative to the overlay file. `load` checks the whole file before anything is drawn (an unknown
kind or key is a UserFixableError that lists the valid ones); `draw` draws the layers on one image and returns
what it drew. Shapes (lines, polygons, circles) lie in listed order under the legend, the scale bar and every
text; markers are drawn above them and their texts are placed after the legend and the scale bar."""

import json
import logging
import os
from pathlib import Path

import numpy as np

from cartoagent import panel_print as PP
from cartoagent.errors import UserFixableError

log = logging.getLogger(__name__)

STYLES = ("solid", "dashed", "dotted")
SHAPES = ("arrowhead", "dot")
DIRECTIONS = {"N": (0, -1), "NE": (1, -1), "E": (1, 0), "SE": (1, 1), "S": (0, 1), "SW": (-1, 1), "W": (-1, 0),
              "NW": (-1, -1)}                    # on the page, in mm from the top left (y grows downwards)
# every key a layer may carry, per kind, with its default (REQUIRED: must be given)
REQUIRED = object()
KINDS = {
    "lines": {"file": REQUIRED, "feature": None, "style": "solid", "width_pt": 0.6, "color": "#ffffff", "key": None},
    "polygons": {"file": REQUIRED, "feature": None, "edge": "#ffffff", "fill": "none", "colors": None, "alpha": 0.5,
                 "style": "solid", "width_pt": 0.6, "key": None},
    "circles": {"file": REQUIRED, "x": "x", "y": "y", "r_um": REQUIRED, "style": "solid", "width_pt": 0.6,
                "color": "#ffffff", "key": None},
    "markers": {"file": REQUIRED, "x": "x", "y": "y", "text": None, "shape": "arrowhead", "size_mm": 1.2,
                "text_pt": 6.0, "color": "#ffffff", "r_um": 0.0, "direction": "auto", "key": None},
}
ARROW_WIDTH = 0.7                     # an arrowhead's width, in lengths
ARROW_NOTCH = 0.75                    # where its back is notched, in lengths from the tip
TEXT_GAP_MM = 0.3                     # a marker to its text
POINT_CLEAR_MM = 0.4                  # a text stays this far from another marker's point (or its r_um, if larger)
TABLE_COLUMNS = ("image", "layer", "kind", "x_um", "y_um", "text")


# ---------------------------------------------------------------- reading and checking the file

def _colour(value, where, none_ok=False):
    from matplotlib.colors import is_color_like, to_hex
    if none_ok and (value is None or str(value).lower() == "none"):
        return "none"
    if not isinstance(value, str) or not is_color_like(value):
        raise UserFixableError(f"{where}: '{value}' is not a colour; give a hex colour such as \"#ffffff\""
                               + (" or none" if none_ok else ""))
    return to_hex(value)


def _number(value, where, above=None, least=None, most=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not np.isfinite(value):
        raise UserFixableError(f"{where}: '{value}' is not a number")
    if above is not None and not value > above:
        raise UserFixableError(f"{where} must be above {above:g} (it is {value:g})")
    if least is not None and value < least or most is not None and value > most:
        raise UserFixableError(f"{where} must be between {least:g} and {most:g} (it is {value:g})")
    return float(value)


def _choice(value, choices, where):
    if value not in choices:
        raise UserFixableError(f"{where}: '{value}' is not one of {', '.join(choices)}")
    return value


def _geojson(path, where, feature, want):
    """[(name, properties, shapely geometry)] of the features of a GeoJSON file whose geometry is one of `want`
    (geometry type names), kept by `feature` (a name, or a list of names) when given."""
    from shapely.geometry import shape
    try:
        doc = json.loads(Path(path).read_text())
    except OSError as e:
        raise UserFixableError(f"{where}: cannot read {path}: {e.strerror or e}") from None
    except ValueError as e:
        raise UserFixableError(f"{where}: {path} is not GeoJSON ({e})") from None
    if not isinstance(doc, dict):
        raise UserFixableError(f"{where}: {path} is not GeoJSON")
    feats = doc.get("features") if doc.get("type") == "FeatureCollection" else [doc]
    out, seen, names = [], set(), []
    wanted = None if feature is None else [str(f) for f in (feature if isinstance(feature, list) else [feature])]
    for k, f in enumerate(feats or []):
        if not isinstance(f, dict):
            continue
        g = f.get("geometry") if f.get("type") == "Feature" else f
        props = (f.get("properties") or {}) if f.get("type") == "Feature" else {}
        if not isinstance(g, dict) or "type" not in g:
            continue
        name = next((str(props[c]) for c in ("name", "title", "id") if props.get(c) not in (None, "")),
                    str(f.get("id")) if f.get("id") not in (None, "") else "")
        seen.add(g["type"])
        if g["type"] not in want:
            continue
        names.append(name or f"#{k + 1}")
        if wanted is not None and name not in wanted:
            continue
        try:
            geom = shape(g)
        except Exception as e:   # noqa: BLE001 - shapely raises several kinds for broken coordinates
            raise UserFixableError(f"{where}: feature {k + 1} of {path} cannot be read ({e})") from None
        if not geom.is_empty:
            out.append((name, props, geom))
    if not out and wanted is not None and names:
        raise UserFixableError(f"{where}: {path} has no {' or '.join(want[:1])} feature named "
                               f"{', '.join(wanted)} (it has: {', '.join(dict.fromkeys(names))})")
    if not out:
        raise UserFixableError(f"{where}: {path} has no {' / '.join(want)} feature"
                               + (f" (it holds: {', '.join(sorted(seen))})" if seen else ""))
    return out


def _table(path, where, columns):
    """The rows of a tab-separated file with the named columns (exit 4 naming the columns it has)."""
    import pandas as pd
    try:
        df = pd.read_csv(path, sep="\t", comment="#")
    except OSError as e:
        raise UserFixableError(f"{where}: cannot read {path}: {e.strerror or e}") from None
    except (ValueError, pd.errors.ParserError, pd.errors.EmptyDataError) as e:
        raise UserFixableError(f"{where}: {path} is not a tab-separated table ({e})") from None
    for key, col in columns.items():
        if col is not None and col not in df.columns:
            raise UserFixableError(f"{where}: {path} has no column '{col}' (given as {key}); its columns are: "
                                   + ", ".join(map(str, df.columns)))
    for key in ("x", "y"):
        v = pd.to_numeric(df[columns[key]], errors="coerce")
        if v.isna().any() or not np.isfinite(v).all():
            raise UserFixableError(f"{where}: column '{columns[key]}' of {path} has a value that is not a number "
                                   f"(row {int(np.flatnonzero(~np.isfinite(v.fillna(np.inf)))[0]) + 1})")
        df[columns[key]] = v.astype(float)
    return df


def _layer(raw, n, base, path):
    where = f"{path}: layer {n}"
    if not isinstance(raw, dict):
        raise UserFixableError(f"{where} is not a set of `key: value` pairs; a layer looks like "
                               "{kind: lines, file: FILE.geojson}")
    kind = raw.get("kind")
    if kind not in KINDS:
        raise UserFixableError(f"{where}: " + (f"'{kind}' is not a kind of overlay" if kind is not None
                                               else "no `kind:`") + f"; the kinds are: {', '.join(KINDS)}")
    where = f"{path}: layer {n} ({kind})"
    keys = KINDS[kind]
    unknown = [k for k in raw if k != "kind" and k not in keys]
    if unknown:
        raise UserFixableError(f"{where}: unknown key {', '.join(map(str, unknown))}; the keys of a {kind} layer "
                               f"are: kind, {', '.join(keys)}")
    missing = [k for k, v in keys.items() if v is REQUIRED and raw.get(k) is None]
    if missing:
        raise UserFixableError(f"{where}: `{missing[0]}:` is needed")
    o = {k: raw.get(k, v) if raw.get(k) is not None or k in ("edge", "fill") else v for k, v in keys.items()}
    if not isinstance(o["file"], str):
        raise UserFixableError(f"{where}: file: '{o['file']}' is not a path")
    file = Path(os.path.expanduser(o["file"]))
    file = file if file.is_absolute() else base / file
    if not file.is_file():
        raise UserFixableError(f"{where}: file {o['file']} not found (looked for {file}; a path is read relative "
                               "to the overlay file)")
    lay = {"n": n, "kind": kind, "file": str(file), "where": where}
    if o["key"] is not None and not isinstance(o["key"], str):
        o["key"] = str(o["key"])
    for k in ("style",):
        if k in o:
            lay[k] = _choice(o[k], STYLES, f"{where}: {k}")
    if "width_pt" in o:
        lay["width_pt"] = _number(o["width_pt"], f"{where}: width_pt", above=0)
    if "color" in o:
        lay["color"] = _colour(o["color"], f"{where}: color")
    if kind == "lines":
        lay["feature"] = o["feature"]
        lay["features"] = _geojson(file, where, o["feature"], ("LineString", "MultiLineString"))
        lay["keys"] = [(o["key"], lay["color"])] if o["key"] else []
    elif kind == "polygons":
        lay["feature"] = o["feature"]
        lay["features"] = feats = _geojson(file, where, o["feature"], ("Polygon", "MultiPolygon"))
        lay["edge"] = _colour(o["edge"], f"{where}: edge", none_ok=True)
        lay["alpha"] = _number(o["alpha"], f"{where}: alpha", least=0, most=1)
        lay["fill"], lay["fills"], by_value = _fills(o["fill"], o["colors"], feats, where, file)
        if lay["edge"] == "none" and lay["fill"] == "none":
            raise UserFixableError(f"{where}: edge and fill are both none, so nothing would be drawn; give one")
        lay["keys"] = _polygon_keys(o["key"], lay, feats, by_value, where)
    else:
        cols = {"x": o["x"], "y": o["y"], **({"text": o["text"]} if kind == "markers" else {})}
        df = _table(file, where, cols)
        lay["xy"] = np.column_stack([df[o["x"]].to_numpy(float), df[o["y"]].to_numpy(float)])
        lay["columns"] = {k: v for k, v in cols.items() if v is not None}
        lay["r_um"] = _number(o["r_um"], f"{where}: r_um", **({"above": 0} if kind == "circles" else {"least": 0,
                                                                                                    "most": 1e9}))
        if kind == "markers":
            col = o["text"]
            lay["texts"] = ["" if (col is None or v != v or v is None) else str(v).strip()
                            for v in (df[col].tolist() if col is not None else [None] * len(df))]
            lay["shape"] = _choice(o["shape"], SHAPES, f"{where}: shape")
            lay["size_mm"] = _number(o["size_mm"], f"{where}: size_mm", above=0)
            lay["text_pt"] = _number(o["text_pt"], f"{where}: text_pt", above=0)
            lay["direction"] = _choice(str(o["direction"]), ("auto",) + tuple(DIRECTIONS), f"{where}: direction")
        lay["keys"] = [(o["key"], lay["color"])] if o["key"] else []
    return lay


def _fills(fill, colors, feats, where, file):
    """(what the fill is: 'none', a hex colour or '@property'; the fill of each feature; {value: hex} or None)."""
    from matplotlib.colors import is_color_like
    from cartoagent.colors import palette
    if colors is not None and not isinstance(colors, dict):
        raise UserFixableError(f"{where}: colors: must be `value: colour` pairs, e.g. {{mucosa: \"#1b9e77\"}}")
    if fill is None or str(fill).lower() == "none":
        return "none", ["none"] * len(feats), None
    if not isinstance(fill, str):
        raise UserFixableError(f"{where}: fill: '{fill}' is not a colour, none, or a property name")
    if not fill.startswith("@") and is_color_like(fill):
        return _colour(fill, f"{where}: fill"), [_colour(fill, f"{where}: fill")] * len(feats), None
    prop = fill.lstrip("@")
    have = list(dict.fromkeys(k for _, p, _ in feats for k in p))
    if not any(prop in p for _, p, _ in feats):
        raise UserFixableError(f"{where}: fill: '{fill}' is not a colour, and no feature of {file} has a property "
                               f"'{prop}' (the properties are: {', '.join(have) or 'none'})")
    values = list(dict.fromkeys(str(p.get(prop)) for _, p, _ in feats if p.get(prop) is not None))
    given = {str(k): _colour(v, f"{where}: colors: {k}") for k, v in (colors or {}).items()}
    extra = [k for k in given if k not in values]
    if extra:
        raise UserFixableError(f"{where}: colors: no feature has {prop} = {', '.join(extra)} (the values are: "
                               f"{', '.join(values)})")
    by_value = {}
    rest = [v for v in values if v not in given]
    own = [v for v in rest if v.startswith("#") and is_color_like(v)]      # the property holds the colour itself
    pal = iter(palette(len(rest) - len(own)))
    for v in values:
        by_value[v] = given[v] if v in given else (_colour(v, where) if v in own else next(pal))
    fills = ["none" if p.get(prop) is None else by_value[str(p.get(prop))] for _, p, _ in feats]
    return f"@{prop}", fills, by_value


def _polygon_keys(key, lay, feats, by_value, where):
    """The legend lines of a polygons layer: one line `key`, or with key '@property' and a fill by property one
    line per fill value, named by that property of the first feature with the value."""
    if not key:
        return []
    if key.startswith("@"):
        prop, fprop = key[1:], lay["fill"][1:] if lay["fill"].startswith("@") else None
        if fprop is None:
            raise UserFixableError(f"{where}: key: {key} names a property, which gives one legend line per fill "
                                   "value: it needs fill: \"@PROPERTY\" too. For one line, give the text itself")
        if not any(prop in p for _, p, _ in feats):
            have = list(dict.fromkeys(k for _, p, _ in feats for k in p))
            raise UserFixableError(f"{where}: key: no feature has a property '{prop}' (the properties are: "
                                   f"{', '.join(have) or 'none'})")
        out = []
        for value, hexcol in by_value.items():
            p = next(p for _, p, _ in feats if str(p.get(fprop)) == value)
            out.append((str(p.get(prop, value)), hexcol))
        return out
    first = next((c for c in lay["fills"] if c != "none"), None)
    return [(key, first if first is not None else lay["edge"])]


def load(path):
    """The checked layers of one overlay file: {file, layers: [...], files: [every file it names]}."""
    from cartoagent import figspec
    p = Path(os.path.expanduser(str(path)))
    try:
        text = p.read_text()
    except OSError as e:
        raise UserFixableError(f"--overlay: cannot read {path}: {e.strerror or e}") from None
    try:
        import yaml
        try:
            data = figspec._yaml(text)
        except yaml.YAMLError as e:
            raise UserFixableError(f"is not YAML ({' '.join(str(e).split())})") from None
    except UserFixableError as e:
        raise UserFixableError(f"--overlay {path}: {e}") from None
    if not isinstance(data, dict) or list(data) != ["overlays"] or not isinstance(data["overlays"], list):
        extra = [str(k) for k in data if k != "overlays"] if isinstance(data, dict) else []
        raise UserFixableError(f"--overlay {path}: the file must hold one list named `overlays:`, one layer per "
                               "entry" + (f" (it also has: {', '.join(extra)})" if extra else "")
                               + f"; the kinds of layer are: {', '.join(KINDS)}")
    if not data["overlays"]:
        raise UserFixableError(f"--overlay {path}: `overlays:` is empty; the kinds of layer are: "
                               + ", ".join(KINDS))
    layers = [_layer(raw, n, p.resolve().parent, path) for n, raw in enumerate(data["overlays"], 1)]
    return {"file": str(p), "layers": layers, "files": list(dict.fromkeys(lay["file"] for lay in layers))}


def record_inputs(loaded):
    """inputs.overlays of the Record: the overlay files and every file they name (sha256 and size are added by
    tools.write_provenance), so the item is out of date when one of them changes."""
    out = []
    for ov in loaded:
        out.append({"file": ov["file"], "role": "overlay"})
        out += [{"file": f, "role": "named in " + Path(ov["file"]).name} for f in ov["files"]]
    return out


def key_entries(loaded):
    """[(text, hex colour)] of the layers' `key:` lines, in layer order."""
    return [e for ov in loaded for lay in ov["layers"] for e in lay["keys"]]


# ---------------------------------------------------------------- drawing

class Frame:
    """µm -> the display units of the panel's axes, and -> mm from the image's top left corner, for an image
    `m` shown w x h mm: through its recorded µm -> pixel map when it was drawn rotated or flipped (`place`), else
    from its µm bounds (as the ROI outlines of `plot panel`)."""

    def __init__(self, m, place, w, h):
        self.m, self.place, self.w, self.h = m, place, float(w), float(h)
        b = m["bounds"]
        self.um_per_mm = (m["size"][0] * place.scale if place is not None else (b[2] - b[0])) / self.w

    def data(self, x, y):
        x, y = np.asarray(x, float), np.asarray(y, float)
        if self.place is None:
            return x, y
        u, v = self.place.to_px(x, y)
        return np.asarray(u) * self.place.scale, np.asarray(v) * self.place.scale

    def mm(self, x, y):
        x, y = np.asarray(x, float), np.asarray(y, float)
        if self.place is None:
            b = self.m["bounds"]
            return (x - b[0]) / (b[2] - b[0]) * self.w, (y - b[1]) / (b[3] - b[1]) * self.h
        u, v = self.place.to_px(x, y)
        return np.asarray(u) / self.m["size"][0] * self.w, np.asarray(v) / self.m["size"][1] * self.h

    def shows(self, x, y):
        """True when the box around the points reaches into the image."""
        xm, ym = self.mm(x, y)
        return bool(xm.max() >= 0 and xm.min() <= self.w and ym.max() >= 0 and ym.min() <= self.h)


def line_look(style, width_pt, color):
    """Line2D keywords of a line style: round caps and joins; dotted = round dots one line width across."""
    kw = {"color": color, "lw": width_pt, "solid_capstyle": "round", "dash_capstyle": "round",
          "solid_joinstyle": "round", "dash_joinstyle": "round"}
    if style == "dashed":
        kw["ls"] = (0, (3.0, 2.5))
    elif style == "dotted":
        kw["ls"] = (0, (0.01, 2.2))
    return kw


def _stroke(ax, fr, x, y, look, z):
    from matplotlib.lines import Line2D
    xd, yd = fr.data(x, y)
    ax.add_line(Line2D(xd, yd, zorder=z, **look))


def _draw_lines(ax, fr, lay, z, rows):
    look, n = line_look(lay["style"], lay["width_pt"], lay["color"]), 0
    for name, _, geom in lay["features"]:
        for part in getattr(geom, "geoms", [geom]):
            x, y = (np.asarray(v, float) for v in part.xy)
            if len(x) < 2 or not fr.shows(x, y):
                continue
            _stroke(ax, fr, x, y, look, z)
            mid = part.interpolate(0.5, normalized=True)
            rows.append((mid.x, mid.y, name))
            n += 1
    return n


def _draw_polygons(ax, fr, lay, z, rows):
    from matplotlib.colors import to_rgba
    from matplotlib.patches import PathPatch
    from matplotlib.path import Path as MPath
    from shapely.geometry.polygon import orient
    look = line_look(lay["style"], lay["width_pt"], lay["edge"]) if lay["edge"] != "none" else None
    n = 0
    for (name, _, geom), fill in zip(lay["features"], lay["fills"]):
        for part in getattr(geom, "geoms", [geom]):
            x, y = (np.asarray(v, float) for v in part.exterior.xy)
            if part.is_empty or not fr.shows(x, y):
                continue
            part = orient(part)                   # outline one way, holes the other: the holes stay open
            rings = [part.exterior] + list(part.interiors)
            if fill != "none":
                verts, codes = [], []
                for ring in rings:
                    xd, yd = fr.data(*ring.xy)
                    verts += list(zip(xd, yd))
                    codes += [MPath.MOVETO] + [MPath.LINETO] * (len(xd) - 2) + [MPath.CLOSEPOLY]
                ax.add_patch(PathPatch(MPath(verts, codes), fc=to_rgba(fill, lay["alpha"]), ec="none", lw=0,
                                       zorder=z))
            if look is not None:
                for ring in rings:
                    _stroke(ax, fr, *ring.xy, look, z + 0.0005)
            pt = part.representative_point()
            rows.append((pt.x, pt.y, name))
            n += 1
    return n


def _draw_circles(ax, fr, lay, z, rows):
    look, n = line_look(lay["style"], lay["width_pt"], lay["color"]), 0
    t = np.linspace(0.0, 2 * np.pi, 73)
    for cx, cy in lay["xy"]:
        x, y = cx + lay["r_um"] * np.cos(t), cy + lay["r_um"] * np.sin(t)
        if not fr.shows(x, y):
            continue
        _stroke(ax, fr, x, y, look, z)
        rows.append((cx, cy, ""))
        n += 1
    return n


def _overlap(a, b, clear=0.0):
    return a[0] < b[0] + b[2] + clear and b[0] < a[0] + a[2] + clear and a[1] < b[1] + b[3] + clear \
        and b[1] < a[1] + a[3] + clear


def _near_point(box, q, r):
    dx = max(box[0] - q[0], 0.0, q[0] - box[0] - box[2])
    dy = max(box[1] - q[1], 0.0, q[1] - box[1] - box[3])
    return dx * dx + dy * dy < r * r


def point_clear(shape, size, r_mm):
    """How far another marker's text stays from a marker's point: its r_um, or its dot and the space around a
    text, at least POINT_CLEAR_MM."""
    return max(r_mm, POINT_CLEAR_MM, size / 2 + PP.LABEL_CLEAR_MM if shape == "dot" else 0.0)


def marker_shape(p, direction, shape, size, r_mm, text_size):
    """One marker at point p (mm) whose arrowhead and text stand on the `direction` side of it: (the arrowhead's
    corners or None for a dot, the box of the mark [x, y, w, h], the box of the text or None)."""
    d = np.asarray(DIRECTIONS[direction], float)
    u = d / np.hypot(*d)
    p = np.asarray(p, float)
    if shape == "arrowhead":
        tip = p + u * r_mm
        back = tip + u * size
        side = np.array([-u[1], u[0]]) * size * ARROW_WIDTH / 2
        pts = [tip, back + side, tip + u * size * ARROW_NOTCH, back - side]
        lo, hi = np.min(pts, 0), np.max(pts, 0)
        mark, anchor = [lo[0], lo[1], hi[0] - lo[0], hi[1] - lo[1]], back + u * TEXT_GAP_MM
    else:
        pts, mark = None, [p[0] - size / 2, p[1] - size / 2, size, size]
        anchor = p + u * (max(r_mm, size / 2) + TEXT_GAP_MM)
    box = None
    if text_size[0] > 0:
        tw, th = text_size
        c = anchor + np.sign(d) * np.array([tw / 2, th / 2])
        box = [c[0] - tw / 2, c[1] - th / 2, tw, th]
    return pts, mark, box


def place_markers(points, texts, sizes, wanted, shape, size, r_mm, w_mm, h_mm, fs=None, taken=None, others=()):
    """The side every marker of one layer stands on. points: (x, y) mm of each; sizes: (w, h) mm of each text box
    ((0, 0): no text); wanted: 'auto' or a direction, for all. taken: boxes [x, y, w, h] already used by the
    markers and texts of earlier layers (the new ones are added to it); others: (x, y, r) mm of the points of
    other layers' markers; fs: the map's FreeSpace (the legend inside the map, the scale bar and the inset).

    Rule, per marker: a side is 'clear' when the mark and its text lie inside the map (0.3 mm from its edge), the
    text is off every other marker's text, mark and point, and mark and text are off the legend, the scale bar and
    the inset. 'auto' takes the clear side nearest to the direction of the image centre. A given direction is
    kept when it is clear; else the marker is 'turned' to the clear side nearest to it. With no clear side the
    marker takes the side inside the map that is off the other texts ('crowded': it may lie on the legend, the
    scale bar or another marker's point), else the first side inside the map; 'left out': no side inside the map;
    'outside': the point is not on this map. Markers whose given direction lies inside the map are placed first,
    then those with the fewest sides inside the map. Returns one record per marker, in input order."""
    taken = [] if taken is None else taken
    n = len(points)
    names = list(DIRECTIONS)
    m = PP.MARGIN_MM
    pts_all = [(p[0], p[1], point_clear(shape, size, r_mm)) for p in points] + list(others)
    out = [{"status": "outside", "direction": None} for _ in range(n)]
    cand = {}
    for i, p in enumerate(points):
        if not (0 <= p[0] <= w_mm and 0 <= p[1] <= h_mm):
            continue
        cand[i] = {}
        for dname in names:
            pts, mark, box = marker_shape(p, dname, shape, size, r_mm, sizes[i])
            parts = [mark] + ([box] if box else [])
            if all(b[0] >= m and b[1] >= m and b[0] + b[2] <= w_mm - m and b[1] + b[3] <= h_mm - m for b in parts):
                cand[i][dname] = (pts, mark, box)

    def order(i):                         # the sides, the one nearest to the image centre (or the given one) first
        p = points[i]
        if wanted != "auto":
            c = np.asarray(DIRECTIONS[wanted], float)
        else:
            c = np.array([w_mm / 2 - p[0], h_mm / 2 - p[1]])
            if np.hypot(*c) < 1e-6:
                c = np.array([1.0, -1.0])
        a0 = np.arctan2(c[1], c[0])

        def turn(dname):
            d = DIRECTIONS[dname]
            return abs((np.arctan2(d[1], d[0]) - a0 + np.pi) % (2 * np.pi) - np.pi)
        return sorted(names, key=lambda dname: (round(turn(dname), 6), names.index(dname)))

    def level(i, dname):                  # 0 clear, 1 off the other texts only, 2 inside the map
        pts, mark, box = cand[i][dname]
        parts = ([mark] if pts is not None else []) + ([box] if box else [])    # a dot stays where its point is
        off_texts = not any(_overlap(b, t, PP.LABEL_CLEAR_MM) for b in parts for t in taken)
        if not off_texts:
            return 2
        if box and any(_near_point(box, q, q[2]) for k, q in enumerate(pts_all) if k != i):
            return 1
        if fs is not None and any(fs.is_taken(*b) for b in parts):
            return 1
        return 0

    fixed = [i for i in cand if wanted != "auto" and wanted in cand[i]]
    rest = sorted((i for i in cand if i not in fixed), key=lambda i: (len(cand[i]), i))
    for i in fixed + rest:
        if not cand[i]:
            out[i] = {"status": "left out", "direction": None}
            continue
        sides = [d for d in order(i) if d in cand[i]]
        lv, pick = min(((level(i, d), k) for k, d in enumerate(sides)))
        pick = sides[pick]
        pts, mark, box = cand[i][pick]
        status = ("clear", "crowded", "crowded")[lv]
        if wanted != "auto" and pick != wanted:
            status = "turned" if lv == 0 else "crowded"
        out[i] = {"status": status, "direction": pick, "arrow_mm": pts, "mark_mm": mark, "text_mm": box}
        taken.append(mark)
        if box:
            taken.append(box)
    return out


def _draw_markers(cv, fr, lay, z, rows, fs, taken, others, image):
    xm, ym = fr.mm(lay["xy"][:, 0], lay["xy"][:, 1])
    points = list(zip(xm.tolist(), ym.tolist()))
    sizes = [PP.roi_label_size(cv, t, lay["text_pt"]) for t in lay["texts"]]
    r_mm = lay["r_um"] / fr.um_per_mm
    places = place_markers(points, lay["texts"], sizes, lay["direction"], lay["shape"], lay["size_mm"], r_mm,
                           cv.w, cv.h, fs, taken, others)
    labels, recs = [], []
    for (x, y), p, text, pm in zip(lay["xy"].tolist(), places, lay["texts"], points):
        what = f"the marker{' ' + repr(text) if text else ''} at {x:g}, {y:g} µm"
        if p["status"] == "outside":
            continue
        if p["status"] == "left out":
            log.warning("%s: %s is left out: the mark and its text do not fit inside the map on any side "
                        "(use a smaller size_mm or text_pt)", image, what)
            recs.append({"x_um": x, "y_um": y, "text": text, "status": "left out"})
            continue
        if p["status"] == "turned":
            log.info("%s: %s stands on the %s side, not %s, to stay inside the map and clear of the other "
                     "texts, the legend and the scale bar", image, what, p["direction"], lay["direction"])
        elif p["status"] == "crowded":
            log.warning("%s: %s has no side clear of the other texts, the legend and the scale bar: it stands on "
                        "the %s side and may lie on one of them (look at the picture)", image, what, p["direction"])
        if p["arrow_mm"] is not None:
            cv.polygon([tuple(q) for q in p["arrow_mm"]], fc=lay["color"], ec="none", lw=0, zorder=z)
        else:
            from matplotlib.patches import Ellipse
            cx, cy = cv.xy(*pm)
            cv.ax.add_patch(Ellipse((cx, cy), lay["size_mm"] / cv.w, lay["size_mm"] / cv.h, fc=lay["color"],
                                    ec="none", lw=0, transform=cv.ax.transAxes, zorder=z))
        if p["text_mm"]:
            labels.append({"name": text, "x_mm": p["text_mm"][0], "y_mm": p["text_mm"][1], "leader_mm": None})
        if fs is not None:
            for b in (p["mark_mm"], p["text_mm"]):
                if b:
                    fs.take(*b, margin=0.0)
        rows.append((x, y, text))
        recs.append({"x_um": x, "y_um": y, "text": text, "status": p["status"], "direction": p["direction"],
                     "point_mm": [round(v, 3) for v in pm],
                     "mark_mm": [round(float(v), 3) for v in p["mark_mm"]],
                     "text_mm": [round(float(v), 3) for v in p["text_mm"]] if p["text_mm"] else None})
    PP.draw_roi_labels(cv, labels, lay["text_pt"], [lay["color"]] * len(labels))
    return recs


SHAPE_Z = 3.0                         # shapes: over the image and the ROI outlines, under legend, bar and texts
MARKER_Z = 21.5


def draw(ax, cv, loaded, m, place, fs=None):
    """Draw every layer of the loaded overlay files on one image (axes `ax`, canvas `cv`, image record `m`, its
    orient.Placement or None). fs: the map's FreeSpace once the legend, the scale bar and the inset have taken
    their boxes; the markers' texts keep off them and take their own boxes. Returns (per layer {overlay, layer,
    kind, drawn[, markers]}, table rows (image, layer, kind, x_um, y_um, text))."""
    fr = Frame(m, place, cv.w, cv.h)
    out, table, taken, k = [], [], [], 0
    layers = [(ov, lay) for ov in loaded for lay in ov["layers"]]
    others = []
    for _, lay in layers:                 # every marker point is known before the first text is placed
        if lay["kind"] == "markers":
            xm, ym = fr.mm(lay["xy"][:, 0], lay["xy"][:, 1])
            r = point_clear(lay["shape"], lay["size_mm"], lay["r_um"] / fr.um_per_mm)
            lay["_points"] = [(x, y, r) for x, y in zip(xm.tolist(), ym.tolist())]
    for ov, lay in layers:
        k += 1
        rows, z = [], SHAPE_Z + 0.001 * k
        rec = {"overlay": ov["file"], "layer": lay["n"], "kind": lay["kind"]}
        if lay["kind"] == "lines":
            rec["drawn"] = _draw_lines(ax, fr, lay, z, rows)
        elif lay["kind"] == "polygons":
            rec["drawn"] = _draw_polygons(ax, fr, lay, z, rows)
        elif lay["kind"] == "circles":
            rec["drawn"] = _draw_circles(ax, fr, lay, z, rows)
        else:
            others = [q for _, o in layers if o["kind"] == "markers" and o is not lay for q in o["_points"]]
            rec["markers"] = _draw_markers(cv, fr, lay, MARKER_Z + 0.001 * k, rows, fs, taken, others, m["path"])
            rec["drawn"] = len(rows)
        if not rec["drawn"]:
            log.warning("%s: layer %d (%s) of %s draws nothing on this image: none of its marks lies on it",
                        m["path"], lay["n"], lay["kind"], ov["file"])
        table += [(m["path"], f"{Path(ov['file']).name}#{lay['n']}", lay["kind"], round(float(x), 3),
                   round(float(y), 3), text) for x, y, text in rows]
        out.append(rec)
    return out, table


def layer_params(loaded):
    """params.overlays of the Record: every layer as it was read (kind, file, look), without the data."""
    keep = ("kind", "file", "feature", "style", "width_pt", "color", "edge", "fill", "alpha", "columns", "r_um",
            "shape", "size_mm", "text_pt", "direction")
    out = []
    for ov in loaded:
        for lay in ov["layers"]:
            d = {"overlay": ov["file"], "layer": lay["n"], **{k: lay[k] for k in keep if lay.get(k) is not None}}
            if lay["keys"]:
                d["key"] = [t for t, _ in lay["keys"]]
            out.append(d)
    return out


def write_table(path, rows):
    """The table of drawn marks: one row per mark (image, layer = overlay file # layer number, kind, x_um, y_um
    of the mark: a circle's or marker's point, the middle of a line, a point inside a polygon; text)."""
    with open(path, "w") as f:
        f.write("\t".join(TABLE_COLUMNS) + "\n")
        for r in rows:
            f.write("\t".join("" if v is None else str(v) for v in r) + "\n")
    return str(path)
