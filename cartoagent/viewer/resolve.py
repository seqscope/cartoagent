"""From a view description and its opened Dataset to the map message: the plain JSON the browser draws from.

    resolve(desc, *, runbook=None, base=None, ds=None) -> Resolved
    availability(desc, *, runbook=None, base=None, ds=None) -> (bool, str)

A `Resolved` has

    ok        true when there is a map to show
    why       the one line saying why there is none (empty when ok)
    message   the map message (None when not ok); its fields are listed in `cartoagent/viewer/__init__.py` and an
              example is tests/data/viewer/message.example.json
    files     {key: Path} of the local files the map may read, for the widget's own channel. The message holds
              only the short keys ("k0", "k1"), never a path
    notes     the lines shown under the map (the same list as message["notes"]; kept when not ok too)

Where each file is read from (one route per source, chosen from the reference the Dataset returns):

    a remote reference (s3:// or https://)   -> {"url": "https://..."}; the browser reads byte ranges itself
    a local file                             -> {"key": "k3"}; the widget answers byte ranges over its channel
                                                (`viewer/widget.py`: no web server, no second port). The file
                                                is checked here, when the map is made: a file that is missing,
                                                empty, unreadable or not a PMTiles file is left out with one line
    nothing                                  -> the layer is left out, with one line naming what exists

There is no map at all, with one line, when: the Dataset was opened as FICTURE2 output only (it has no tiles);
CARTOAGENT_OFFLINE is set and a layer would be read from the network, or the Dataset itself cannot be opened
without it (any other mistake in opening it is an error, as when online); a layer uses `--rigid`; or no layer
is left. Whether the optional extra (`cartoagent[map]`) is installed is not checked here: that belongs to the
code that shows the map.

A faulty description is refused with an error instead (UserFixableError): a frame ROI file that holds several
shapes when there is no bbox (the draw commands would make one image per shape, so there is no single frame), a
missing ROI or outline file, a bad colour.

Step A: outlines of cells only, in one colour; no colour table is sent (`colors` is null for every layer), and
one line says that cell colours are in the static image only.

Pure Python. The rest of cartoagent is reached only through `host.py`.
"""

import json
import math
import os
from pathlib import Path

from . import coords
from .description import ViewDescription

MAX_OUTLINE_BYTES = 5 * 1024 * 1024      # GeoJSON of one outline layer inside the message (draft)
LONLAT_DIGITS = 9                        # about 0.0001 µm
CELL_COLOURS_NOTE = "cell colours are shown in the static image only"
DEFAULT_EDGES = "#ffffff"                # cell outlines on the map when the description gives no colour (draft)
DEFAULT_BACKGROUND = "#000000"
PMTILES_MAGIC = b"PMTiles"               # the first bytes of every PMTiles file


class Resolved:
    """What `resolve` returns; see the top of this file."""

    def __init__(self, ok, why="", message=None, files=None, notes=None):
        self.ok, self.why, self.message = bool(ok), why, message
        self.files = dict(files or {})
        self.notes = list(notes or [])

    def __repr__(self):
        if not self.ok:
            return f"Resolved(no map: {self.why})"
        return f"Resolved({len(self.message['layers'])} layer(s), {len(self.files)} local file(s))"


def _error(msg):
    from . import host
    return host.UserFixableError(msg)


def _no_map(why, notes=()):
    return Resolved(False, why=why, notes=notes)


# ---------------------------------------------------------------- small helpers

def _under(base, rel):
    """A path of the description (relative to the unit folder) as a path that can be opened."""
    return Path(os.path.normpath(os.path.join(str(base), rel)))


def _dataset_spec(desc, base):
    """The description's dataset as `open_dataset` takes it: a relative local path is read from `base`."""
    spec = desc.dataset
    if "://" not in spec:
        p = _under(base, spec)
        if p.exists():
            return str(p)
    return spec


class _Files:
    """The table of local files of one map: one short key per file."""

    def __init__(self):
        self.by_key, self._by_path = {}, {}
        self.problem = ""              # why the last local file was not taken ("is missing or empty", ...)

    def source(self, ref):
        """The `source` of a message layer for a reference the Dataset returned, or None when a local file
        cannot be shown; `self.problem` then says why. A local file is checked here, when the map is made, and
        not when the browser first asks for it: it must be there, not empty, readable, and a PMTiles file
        (the only kind of file the map's channel hands out)."""
        from . import host
        if host.is_remote(ref):
            return {"url": host.to_https(ref)}
        p = Path(ref).resolve()
        if not p.is_file() or p.stat().st_size == 0:
            self.problem = "is missing or empty"
            return None
        try:
            with open(p, "rb") as f:
                magic = f.read(len(PMTILES_MAGIC))
        except OSError as e:
            self.problem = f"cannot be read ({e.strerror or type(e).__name__})"
            return None
        if magic != PMTILES_MAGIC:
            self.problem = "is not a PMTiles file"
            return None
        if p not in self._by_path:
            key = f"k{len(self.by_key)}"
            self._by_path[p] = key
            self.by_key[key] = p
        return {"key": self._by_path[p]}


def _layer(i, entry, label, **more):
    out = {"id": f"l{i}", "kind": entry["kind"], "label": label, "visible": entry["visible"],
           "opacity": entry["opacity"], "source": None, "role": None, "paint": None, "colors": None,
           "geojson": None, "min_show_zoom": None, "max_request_bytes": None}
    out.update(more)
    return out


def _is_quarter(angle):
    return abs(angle / 90.0 - round(angle / 90.0)) < 1e-9


# ---------------------------------------------------------------- outlines: µm shapes -> lon/lat GeoJSON

def _ring(coords_um):
    return [[round(v, LONLAT_DIGITS) for v in coords.um_to_lonlat(x, y)] for x, y, *_ in coords_um]


def _outer_rings(geom):
    """The outer ring of every polygon of a shape, as the static image outlines it (holes are not drawn)."""
    polys = list(getattr(geom, "geoms", [geom]))
    return [_ring(p.exterior.coords) for p in polys if getattr(p, "exterior", None) is not None and not p.is_empty]


def outline_geojson(rois):
    """A GeoJSON FeatureCollection in lon/lat with one feature per shape: properties `name` and `color` (the
    shape's own colour), geometry = its outer rings."""
    feats = []
    for r in rois:
        rings = _outer_rings(r.geom)
        if not rings:
            continue
        geometry = ({"type": "Polygon", "coordinates": [rings[0]]} if len(rings) == 1
                    else {"type": "MultiPolygon", "coordinates": [[ring] for ring in rings]})
        feats.append({"type": "Feature", "properties": {"name": str(r.name), "color": str(r.color)},
                      "geometry": geometry})
    return {"type": "FeatureCollection", "features": feats}


# ---------------------------------------------------------------- one function per kind
#
# Each takes (index, checked layer entry, state) and returns a message layer, or None after adding the line
# that says why the layer is left out to state.notes.

class _State:
    def __init__(self, ds, base, cells_layers):
        self.ds, self.base = ds, base
        self.files, self.notes = _Files(), []
        self.cells_layers = cells_layers
        self.remote = False            # a layer is read from the network
        self.background = None         # of the lowest raster layer that is shown

    def note(self, line):
        if line not in self.notes:
            self.notes.append(line)


def _raster_layer(i, e, st):
    from . import host
    name = e["name"]
    ref = host.raster_ref(st.ds, name)
    if ref is None:
        if host.raster_listed(st.ds, name):
            st.note(f"the Catalog lists raster '{name}' but its file is missing; the map leaves it out")
            return None
        have = host.raster_names(st.ds)
        st.note(f"no raster '{name}' in this Catalog (rasters: {', '.join(have) if have else 'none'}); the map "
                f"leaves it out")
        return None
    source = st.files.source(ref)
    if source is None:
        st.note(f"the file of raster '{name}' {st.files.problem}; the map leaves it out")
        return None
    st.remote = st.remote or "url" in source
    if st.background is None:
        st.background = host.background_hex(st.ds, name, e["background"])
    return _layer(i, e, name, source=source, role="raster")


def _cells_layer(i, e, st):
    from . import host
    ref, mid, why = host.cells_ref(st.ds, e["cell_model"])
    if ref is None:
        st.note(f"{why}; the map leaves the cell outlines out")
        return None
    source = st.files.source(ref)
    if source is None:
        st.note(f"the file of the cell outlines of '{mid}' {st.files.problem}; the map leaves it out")
        return None
    st.remote = st.remote or "url" in source
    if e["fill"] or e["edges"] == "fill" or e["colors"] or e["unlabeled"]:
        st.note(CELL_COLOURS_NOTE)
    edges = e["edges"] if e["edges"] and e["edges"] != "fill" else None
    paint = {"edges": host.color_hex(edges) if edges else DEFAULT_EDGES, "edge_width_um": e["edge_width_um"]}
    label = "cells" if st.cells_layers == 1 else f"cells ({mid})"
    return _layer(i, e, label, source=source, role="polygons", paint=paint)


def _outline_layer(i, e, st):
    from . import host
    data = outline_geojson(host.load_rois(_under(st.base, e["file"])))
    size = len(json.dumps(data, separators=(",", ":")).encode("utf-8"))
    if size > MAX_OUTLINE_BYTES:
        st.note(f"outline '{e['label']}' is left out of the map: its {len(data['features'])} shapes take "
                f"{size / 1e6:.1f} MB and the map takes at most {MAX_OUTLINE_BYTES / 1e6:.0f} MB per outline "
                f"layer (simplify the shapes or keep fewer)")
        return None
    color = "roi" if e["color"].lower() == "roi" else host.color_hex(e["color"])
    return _layer(i, e, e["label"], paint={"color": color, "width": e["width"]}, geojson=data)


_KINDS = {"raster": _raster_layer, "cells": _cells_layer, "outline": _outline_layer}


# ---------------------------------------------------------------- the frame and the camera

def _frame(desc, ds, base):
    """The one frame of the description, as the draw commands make it."""
    from . import host
    f = desc.frame
    roi = [str(_under(base, p)) for p in f["roi"]]
    frames = host.frames_for(ds, roi, f["bbox"], f["pad"], f["scale"])
    if len(frames) != 1:
        raise _error(f"view description: the frame's ROI file {f['roi'][0] if f['roi'] else ''} holds "
                     f"{len(frames)} shapes and there is no bbox, so the draw commands would make one image for "
                     f"each shape and there is no single frame; give a bbox (the shapes are then only outlined), "
                     f"or a file with one shape")
    return frames[0][1]


def _max_bounds(ds_box, frame_box):
    """[[west, south], [east, north]] in lon/lat: the Sample and the frame, with room around them so that the
    first view (also a turned one) always fits and is never zoomed in by the limit."""
    xmin, ymin = min(ds_box[0], frame_box[0]), min(ds_box[1], frame_box[1])
    xmax, ymax = max(ds_box[2], frame_box[2]), max(ds_box[3], frame_box[3])
    diagonal = math.hypot(frame_box[2] - frame_box[0], frame_box[3] - frame_box[1])
    margin = max(0.5 * max(xmax - xmin, ymax - ymin), diagonal)
    lo, hi = coords.R - 1.0, coords.R - 1.0
    west, south = coords.um_to_lonlat(max(xmin - margin, -lo), max(ymin - margin, -lo))
    east, north = coords.um_to_lonlat(min(xmax + margin, hi), min(ymax + margin, hi))
    return [[west, south], [east, north]]


# ---------------------------------------------------------------- the public functions

def resolve(desc, *, runbook=None, base=None, ds=None):
    """The map message of a view description; see the top of this file.

    runbook   passed on when the Dataset is opened, so a Runbook Alias resolves (None = as the commands do)
    base      the folder the description's paths are relative to (None = the current folder, which in a
              notebook is the unit folder)
    ds        an already opened Dataset to use instead of opening `desc.dataset`"""
    from . import host
    if not isinstance(desc, ViewDescription):
        desc = ViewDescription(desc)
    base = Path(base) if base is not None else Path.cwd()
    if desc.uses_rigid():
        return _no_map("no map: a layer of this view uses --rigid (it is drawn in another Sample's frame), "
                       "which the map cannot show; the static image is shown.")
    if ds is None:
        try:
            ds = host.open_dataset(_dataset_spec(desc, base), sample=desc.sample, runbook=runbook)
        except host.UserFixableError as e:
            if host.offline_refusal(e):          # only the network rule; any other mistake fails as when online
                return _no_map(f"no map: the Dataset could not be opened without the network ({e}); the static "
                               f"image is shown.")
            raise
    ok, why = host.map_availability(ds)
    if not ok:
        return _no_map(why)

    frame = _frame(desc, ds, base)
    o = host.orient(desc.orient, desc.rotate_deg)
    width, height = (int(v) for v in host.placement(frame, desc.orient, desc.rotate_deg).size)
    mirror, bearing = coords.camera_rule(o.flip, o.angle)

    entries = desc.layers
    st = _State(ds, base, sum(1 for e in entries if e["kind"] == "cells"))
    layers = []
    for i, e in enumerate(entries):
        made = _KINDS[e["kind"]](i, e, st)
        if made is not None:
            layers.append(made)
    if not layers:
        return _no_map("no map: none of the layers of this view can be shown on a map ("
                       + "; ".join(st.notes) + "); the static image is shown.", st.notes)
    if st.remote and host.offline():
        return _no_map("no map: CARTOAGENT_OFFLINE is set and this view reads its tiles from the network; the "
                       "static image is shown.", st.notes)
    if not _is_quarter(o.angle):
        st.note(f"this view is turned by {o.angle:g} degrees: the static image is black in the corners outside "
                f"the turned frame, and the map shows the tissue there")

    message = {
        "frame_lonlat": coords.frame_corners(frame.bounds),
        "bearing": bearing,
        "mirror": mirror,
        "aspect": width / height,
        "box": [width, height],
        "um_per_px": float(frame.scale),
        "max_bounds": _max_bounds(host.dataset_bbox(ds), frame.bounds),
        "expansion": host.expansion(ds),
        "background": st.background or DEFAULT_BACKGROUND,
        "layers": layers,
        "notes": list(st.notes),
    }
    return Resolved(True, message=message, files=st.files.by_key, notes=st.notes)


def availability(desc, *, runbook=None, base=None, ds=None):
    """(True, "") when this view can be shown as a map, else (False, the one line saying why not)."""
    r = resolve(desc, runbook=runbook, base=base, ds=ds)
    return r.ok, r.why
