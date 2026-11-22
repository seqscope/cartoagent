"""The view description (ADR 0016): one plain dictionary that says what to show, from which both drawings are
derived. The static image is made from it by the `cartoagent draw` commands (`draw_commands`) and stays the
record; the map shows the same description live.

Fields (version 1):

    version      1
    dataset      what `cartoagent -d` accepts: a Runbook Alias, a CartoStore id, an s3:// or https:// URL, or a
                 relative local path
    sample       text or null
    frame        bbox   [xmin, ymin, xmax, ymax] in Catalog µm, or null
                 roi    list of ROI GeoJSON paths. Without bbox: one file, and the frame is the ROI box + pad
                        (the draw commands make one image per ROI, so two files without a bbox are refused
                        here; a single file that holds several shapes also gives several images, which only
                        the code that reads the file can see: the map message builder must refuse it).
                        With bbox: the files are only outlined, and each needs an outline layer when any
                        outline is drawn (`--outline` outlines every `--roi` file)
                 pad    µm, default 0
                 scale  µm per pixel of the static image, or null (the draw commands choose)
    orient       "raw" (default), "yup", "rot90", "yup+rot90", ... as `--orient`
    rotate_deg   number or null, as `--rotate-deg`
    scalebar     tissue µm or null (static image only; the map has its own live bar)
    layers       list, drawn bottom to top. Every entry has kind, visible (default true; the map's switch) and
                 opacity (default 1), and:
       kind "raster"    name, zoom, resample, background, draw_extra
       kind "cells"     cell_model, fill, edges, edge_width_um, colors, unlabeled, draw_extra
       kind "outline"   file, label, color (a colour, or "roi" = each shape's own), width (pixels)
       kinds "factors", "hex", "genes", "molecules" are refused: they are not built yet.

`draw_extra` is a list of further `cartoagent draw` options of that layer, passed on unchanged (for example
`--grow 0.1`), so a description made from a draw command loses nothing. It may not repeat an option that has a
field of its own (`--out`, `--bbox`, `--roi`, `--zoom`, ...), so every command of one description keeps the same
frame, and its paths (`--rigid`, `--groups`, `--runbook`, `--names`, `--colors`) are relative like every other.

Numbers may be any real number type (numpy values too); they are stored as plain numbers.

Every path is relative: to the unit folder of the notebook (the working folder the notebook helper sets), or to
the current folder outside a notebook. Absolute paths are refused.

Pure Python. The rest of cartoagent is reached only through `host.py`, and only when a function needs it.
"""

import copy
import json
import math
import numbers
import os
from pathlib import Path

VERSION = 1
KINDS = ("raster", "cells", "outline")
RESERVED_KINDS = ("factors", "hex", "genes", "molecules")
OUTLINE_COLOR = "#ffffff"       # the default of `--outline`
OUTLINE_WIDTH = 2               # the default of `--outline-width`

_TOP = ("version", "dataset", "sample", "frame", "orient", "rotate_deg", "scalebar", "layers")
_FRAME = ("bbox", "roi", "pad", "scale")
_LAYER = {
    "raster": {"name": None, "zoom": None, "resample": None, "background": None, "draw_extra": []},
    "cells": {"cell_model": None, "fill": True, "edges": None, "edge_width_um": None, "colors": None,
              "unlabeled": None, "draw_extra": []},
    "outline": {"file": None, "label": None, "color": OUTLINE_COLOR, "width": OUTLINE_WIDTH},
}
# draw arguments that have a field of their own; every other option goes to draw_extra
_COMMON_ARGS = {"dataset", "sample", "out", "bbox", "roi", "pad", "scale", "outline", "outline_width",
                "scalebar", "orient", "rotate_deg"}
_KIND_ARGS = {"raster": {"raster", "zoom", "resample", "background"},
              "cells": {"cell_model", "opacity", "edges", "edge_width", "colors", "unlabeled"}}


def _error(msg):
    from . import host
    return host.UserFixableError(msg)


# ---------------------------------------------------------------- small checks

def _number(v, what, low=None, above=None, none=False):
    if v is None and none:
        return None
    if isinstance(v, bool) or not isinstance(v, numbers.Real) or not math.isfinite(v):
        raise _error(f"view description: {what} must be a number, got {v!r}")
    v = float(v)
    if low is not None and v < low:
        raise _error(f"view description: {what} must be at least {low:g}, got {v:g}")
    if above is not None and not v > above:
        raise _error(f"view description: {what} must be above {above:g}, got {v:g}")
    return v


def _whole(v):
    """A whole number as a plain int, or None when v is not one (true and false are not numbers here)."""
    return int(v) if isinstance(v, numbers.Integral) and not isinstance(v, bool) else None


def _text(v, what, none=False):
    if v is None and none:
        return None
    if not isinstance(v, str) or not v.strip():
        raise _error(f"view description: {what} must be text, got {v!r}")
    return v.strip()


def _is_url(s):
    return "://" in s


def _rel_path(v, what, none=False):
    """A relative path as text. Absolute paths (and paths starting with ~) are refused."""
    if v is None and none:
        return None
    if isinstance(v, os.PathLike):
        v = os.fspath(v)
    p = _text(v, what)
    if p.startswith("~") or os.path.isabs(p) or (len(p) > 1 and p[1] == ":" and p[0].isalpha()):
        raise _error(f"view description: {what} is an absolute path ({p}); give it relative to the unit folder "
                     f"of the notebook (the folder the notebook is in)")
    return p


def _keys(d, allowed, what):
    if not isinstance(d, dict):
        raise _error(f"view description: {what} must be a dictionary, got {d!r}")
    unknown = [k for k in d if k not in allowed]
    if unknown:
        raise _error(f"view description: unknown field{'s' if len(unknown) > 1 else ''} "
                     f"{', '.join(map(repr, unknown))} in {what} (fields: {', '.join(allowed)})")


def _str_list(v, what):
    if v is None:
        return []
    if isinstance(v, str) or not isinstance(v, (list, tuple)) or not all(isinstance(x, str) for x in v):
        raise _error(f"view description: {what} must be a list of texts, got {v!r}")
    return list(v)


def _num_text(v):
    """A number as a command-line argument: 25 for 25.0, the shortest exact text otherwise."""
    v = float(v)
    return str(int(v)) if v == int(v) and abs(v) < 1e15 else repr(v)


# ---------------------------------------------------------------- checking a whole description

def _check_layer(entry, i):
    what = f"layer {i + 1}"
    if not isinstance(entry, dict):
        raise _error(f"view description: {what} must be a dictionary, got {entry!r}")
    kind = entry.get("kind")
    if kind in RESERVED_KINDS:
        raise _error(f"view description: {what} has kind {kind!r}, which is not built yet "
                     f"(kinds that work now: {', '.join(KINDS)})")
    if kind not in KINDS:
        raise _error(f"view description: {what} has unknown kind {kind!r} (kinds: {', '.join(KINDS)})")
    fields = _LAYER[kind]
    _keys(entry, ("kind", "visible", "opacity") + tuple(fields), f"{what} ({kind})")
    out = {"kind": kind}
    vis = entry.get("visible", True)
    if not isinstance(vis, bool):
        raise _error(f"view description: visible of {what} must be true or false, got {vis!r}")
    out["visible"] = vis
    out["opacity"] = _number(entry.get("opacity", 1.0), f"opacity of {what}", low=0.0)
    if out["opacity"] > 1:
        raise _error(f"view description: opacity of {what} must be between 0 and 1, got {out['opacity']:g}")
    g = lambda k: entry.get(k, copy.copy(fields[k]))       # noqa: E731
    if kind == "raster":
        out["name"] = _text(g("name"), f"name of {what} (a raster name, for example dapi)")
        if "," in out["name"]:
            raise _error(f"view description: {what} names one raster; make one layer for each of {out['name']!r}")
        z = g("zoom")
        if z is not None and _whole(z) is None:
            raise _error(f"view description: zoom of {what} must be a whole number or null, got {z!r}")
        out["zoom"] = _whole(z)
        out["resample"] = _text(g("resample"), f"resample of {what}", none=True)
        out["background"] = _text(g("background"), f"background of {what}", none=True)
    elif kind == "cells":
        out["cell_model"] = _text(g("cell_model"), f"cell_model of {what}", none=True)
        fill = g("fill")
        if not isinstance(fill, bool):
            raise _error(f"view description: fill of {what} must be true or false, got {fill!r}")
        out["fill"] = fill
        out["edges"] = _text(g("edges"), f"edges of {what} (a colour, or 'fill')", none=True)
        out["edge_width_um"] = _number(g("edge_width_um"), f"edge_width_um of {what}", above=0.0, none=True)
        out["colors"] = _rel_path(g("colors"), f"colors of {what} (a colour table file)", none=True)
        if out["colors"] and not out["cell_model"]:
            raise _error(f"view description: {what} has a colour table, so it must also name its cell_model "
                         f"(the static image needs it to know which layer the table recolours)")
        out["unlabeled"] = _text(g("unlabeled"), f"unlabeled of {what} (a colour)", none=True)
    else:
        out["file"] = _rel_path(g("file"), f"file of {what} (a GeoJSON of ROIs, Tissue sections or domains)")
        label = g("label")
        out["label"] = _text(label, f"label of {what}") if label is not None else _stem(out["file"])
        out["color"] = _text(g("color"), f"color of {what} (a colour, or 'roi')")
        w = g("width")
        if _whole(w) is None or w < 1:
            raise _error(f"view description: width of {what} must be a whole number of pixels, 1 or more, "
                         f"got {w!r}")
        out["width"] = _whole(w)
    if "draw_extra" in fields:
        out["draw_extra"] = _str_list(g("draw_extra"), f"draw_extra of {what}")
        _check_extra(kind, out["draw_extra"], what)
    return out


# where to put an option that has a field of its own, for the message of _check_extra
_FIELD_OF = {"dataset": "dataset", "sample": "sample", "out": "the out argument of draw_commands",
             "bbox": "frame bbox", "roi": "frame roi", "pad": "frame pad", "scale": "frame scale",
             "outline": "an outline layer", "outline_width": "width of an outline layer", "scalebar": "scalebar",
             "orient": "orient", "rotate_deg": "rotate_deg", "raster": "name of the layer",
             "edge_width": "edge_width_um of the layer"}
_EXTRA_PATHS = ("rigid", "groups", "runbook")        # options of draw_extra whose value is a path
_EXTRA_LAYER_PATHS = ("names", "colors")             # ... whose value is LAYER:PATH


def _check_extra(kind, extra, what):
    """Refuse a draw_extra list that the real `draw <kind>` parser does not accept, that repeats an option with
    a field of its own (the last one given would win, so this layer's command could use another frame, Dataset
    or output than the others), or that holds an absolute path."""
    if not extra:
        return
    from . import host
    own = (_COMMON_ARGS | _KIND_ARGS[kind]) - {"colors"}    # colour tables without a place stay in draw_extra
    for dest, opt in host.named_options(kind, extra):
        if dest in own:
            raise _error(f"view description: draw_extra of {what} has {opt}, which has a field of its own; "
                         f"set {_FIELD_OF.get(dest, dest + ' of the layer')} instead")
    base = ["draw", kind, "--dataset", "x", "--out", "x"] + (["--raster", "x"] if kind == "raster" else [])
    try:
        a = host.parse_draw(base + extra)
    except host.UserFixableError as e:
        raise _error(f"view description: draw_extra of {what} is {e}") from None
    for dest in _EXTRA_PATHS + _EXTRA_LAYER_PATHS:
        v = getattr(a, dest, None)
        for x in (v if isinstance(v, (list, tuple)) else [v] if v else []):
            path = x.partition(":")[2] if dest in _EXTRA_LAYER_PATHS and ":" in x else x
            if path and not _is_url(path):
                _rel_path(path, f"--{dest} in draw_extra of {what}")


def _stem(path):
    name = path.replace("\\", "/").rsplit("/", 1)[-1]
    for end in (".geojson", ".json"):
        if name.lower().endswith(end):
            return name[:-len(end)]
    return name


def check(data):
    """A complete, checked copy of a view description dictionary: missing fields filled with their defaults.
    Raises UserFixableError with one line saying what is wrong."""
    _keys(data, _TOP, "the view description")
    version = data.get("version", VERSION)
    if version != VERSION:
        raise _error(f"view description: version {version!r} is not known to this cartoagent (it reads version "
                     f"{VERSION})")
    dataset = _text(data.get("dataset"), "dataset")
    if not _is_url(dataset):
        dataset = _rel_path(dataset, "dataset")
    frame = data.get("frame") or {}
    _keys(frame, _FRAME, "frame")
    bbox = frame.get("bbox")
    if bbox is not None:
        try:                                         # any sequence of four numbers (a numpy array too)
            bbox = None if isinstance(bbox, (str, bytes, dict)) else list(bbox)
        except TypeError:
            bbox = None
        if bbox is None or len(bbox) != 4:
            raise _error(f"view description: frame bbox must be [xmin, ymin, xmax, ymax] in µm, "
                         f"got {frame.get('bbox')!r}")
        bbox = [_number(v, "frame bbox value") for v in bbox]
        if bbox[0] >= bbox[2] or bbox[1] >= bbox[3]:
            raise _error(f"view description: frame bbox must be [xmin, ymin, xmax, ymax] with min below max, "
                         f"got {bbox}")
    roi = frame.get("roi")
    if isinstance(roi, (str, os.PathLike)):
        roi = [roi]
    roi = [_rel_path(p, "a frame roi file") for p in (roi or [])]
    if bbox is None and len(roi) > 1:
        raise _error(f"view description: the frame has {len(roi)} ROI files and no bbox, so the draw commands "
                     f"would make one image for each ROI and there is no single frame; give a bbox (the ROI "
                     f"files are then only outlined), or one ROI file")
    from . import host
    orient = _text(data.get("orient", "raw") or "raw", "orient").lower()
    rotate = _number(data.get("rotate_deg"), "rotate_deg", none=True)
    host.orient(orient, rotate)                      # refuses an unknown orientation in the draw commands' words
    layers = data.get("layers")
    if not isinstance(layers, (list, tuple)) or not layers:
        raise _error("view description: layers must be a list with at least one layer")
    return {
        "version": VERSION,
        "dataset": dataset,
        "sample": _text(data.get("sample"), "sample", none=True),
        "frame": {"bbox": bbox, "roi": roi, "pad": _number(frame.get("pad", 0.0) or 0.0, "frame pad"),
                  "scale": _number(frame.get("scale"), "frame scale (µm per pixel)", above=0.0, none=True)},
        "orient": orient,
        "rotate_deg": rotate,
        "scalebar": _number(data.get("scalebar"), "scalebar (tissue µm)", above=0.0, none=True),
        "layers": [_check_layer(e, i) for i, e in enumerate(layers)],
    }


# ---------------------------------------------------------------- the class

class ViewDescription:
    """A checked view description. `to_dict()` gives the plain dictionary; two descriptions are equal when
    their dictionaries are."""

    def __init__(self, data):
        self._data = check(data)

    # -------------------------------------------------------- reading

    def to_dict(self):
        return copy.deepcopy(self._data)

    dataset = property(lambda self: self._data["dataset"])
    sample = property(lambda self: self._data["sample"])
    frame = property(lambda self: copy.deepcopy(self._data["frame"]))
    orient = property(lambda self: self._data["orient"])
    rotate_deg = property(lambda self: self._data["rotate_deg"])
    scalebar = property(lambda self: self._data["scalebar"])
    layers = property(lambda self: copy.deepcopy(self._data["layers"]))

    def uses_rigid(self):
        """True when a layer passes `--rigid` to its draw command (the map cannot show such a view)."""
        return any("--rigid" in e.get("draw_extra", []) for e in self._data["layers"])

    def __eq__(self, other):
        return isinstance(other, ViewDescription) and self._data == other._data

    __hash__ = None

    def __repr__(self):
        d = self._data
        names = [e.get("name") or e.get("label") or e["kind"] for e in d["layers"]]
        where = f"bbox {d['frame']['bbox']}" if d["frame"]["bbox"] else (
            f"{len(d['frame']['roi'])} ROI file(s)" if d["frame"]["roi"] else "whole Sample")
        return f"ViewDescription({d['dataset']}, {where}, {d['orient']}, layers: {', '.join(names)})"

    # -------------------------------------------------------- files

    def save(self, path):
        """Write the description as JSON (suggested name `<name>.view.json`). Returns the path."""
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self._data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        return p

    @classmethod
    def load(cls, path):
        p = Path(path)
        if not p.is_file():
            raise _error(f"view description not found: {path}")
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except ValueError as e:
            raise _error(f"{path} is not a view description: it is not valid JSON ({e})") from None
        return cls(data)

    # -------------------------------------------------------- to draw commands

    def _outline_args(self):
        """(roi files to pass, outline arguments) shared by every draw command of this description."""
        d = self._data
        norm = os.path.normpath
        roi = list(d["frame"]["roi"])
        outs = [e for e in d["layers"] if e["kind"] == "outline"]
        if not outs:
            return roi, []
        in_roi = {norm(p) for p in roi}
        if d["frame"]["bbox"] is not None:          # with --bbox, --roi is outline only: other files can be added
            for e in outs:
                if norm(e["file"]) not in in_roi:
                    roi.append(e["file"])
                    in_roi.add(norm(e["file"]))
            drawn = outs
        else:
            drawn = [e for e in outs if norm(e["file"]) in in_roi]
        if not drawn:
            return roi, []
        has_layer = {norm(e["file"]) for e in outs}
        bare = [p for p in d["frame"]["roi"] if norm(p) not in has_layer]
        if bare:
            raise _error("the static image outlines every frame ROI file once one outline is drawn, but "
                         + ", ".join(bare) + (" has" if len(bare) == 1 else " have")
                         + " no outline layer, so the map would not show it. Add an outline layer for it, or "
                           "take it out of the frame's roi list")
        styles = sorted({(e["color"], e["width"]) for e in drawn})
        if len(styles) > 1:
            raise _error("the static image draws every outline in one colour and one width, but the outline "
                         "layers of this view description ask for "
                         + "; ".join(f"{c} at {w} px" for c, w in styles)
                         + ". Give them the same colour and width (or 'roi' for each shape's own colour)")
        color, width = styles[0]
        return roi, ["--outline", color] + (["--outline-width", str(width)] if width != OUTLINE_WIDTH else [])

    def draw_commands(self, out):
        """The `cartoagent draw ...` argument lists that make the static image of this description: one per
        cells layer and one per run of raster layers that are next to each other and share their settings, in
        the order of the layers (bottom to top), all with the same frame, orientation, scale-bar and outline
        arguments, so their PNGs overlay pixel for pixel.

        `out` is the output prefix (relative, for example "cache/fig1a"). Each command writes
        `<out>.<what>.png`, as the draw commands name their images; a second command of the same kind writes
        under `<out>.2`, a third under `<out>.3`, so no command overwrites another's provenance file.

        Outline layers whose file is in `frame.roi` become `--outline`. Other outline files are added as
        `--roi` only when `frame.bbox` is set (with `--bbox`, `--roi` is outline only); without a bbox they
        are left out of the static image, because adding them would change the frame. A frame ROI file with
        no outline layer is refused when any outline is drawn, because `--outline` would outline it too.

        Fields only the map uses (the static image ignores them; `map_only_notes()` lists the ones that are
        set): `visible` of every layer (the static image draws every layer); `opacity` of a raster layer;
        `opacity` of a cells layer with `fill` false (the command gets `--opacity 0`, the only way
        `draw cells` leaves cells unfilled); `opacity` of an outline layer.

        Nothing is run here. In a notebook, `nb.draw(desc, out=...)` runs each list as a step."""
        out = _rel_path(out, "the output prefix")
        d = self._data
        head = ["--dataset", d["dataset"]] + (["--sample", d["sample"]] if d["sample"] else [])
        f = d["frame"]
        roi, outline = self._outline_args()
        shared = []
        if f["bbox"] is not None:
            shared += ["--bbox"] + [_num_text(v) for v in f["bbox"]]
        for p in roi:
            shared += ["--roi", p]
        if f["pad"]:
            shared += ["--pad", _num_text(f["pad"])]
        if f["scale"] is not None:
            shared += ["--scale", _num_text(f["scale"])]
        if d["orient"] != "raw":
            shared += ["--orient", d["orient"]]
        if d["rotate_deg"] is not None:
            shared += ["--rotate-deg", _num_text(d["rotate_deg"])]
        if d["scalebar"] is not None:
            shared += ["--scalebar", _num_text(d["scalebar"])]
        shared += outline

        jobs, last = [], None           # (kind, raster names, layer); neighbouring rasters with the same
        for e in d["layers"]:           # settings are joined, so the commands keep the order of the layers
            if e["kind"] == "raster":
                key = (e["zoom"], e["resample"], e["background"], tuple(e["draw_extra"]))
                if key == last:
                    jobs[-1][1].append(e["name"])
                    continue
                jobs.append(("raster", [e["name"]], e))
                last = key
            elif e["kind"] == "cells":
                jobs.append(("cells", None, e))
                last = None
        cmds, seen = [], {}
        for kind, names, e in jobs:
            n = seen[kind] = seen.get(kind, 0) + 1
            own = []
            if kind == "raster":
                own += ["--raster", ",".join(names)]
                if e["zoom"] is not None:
                    own += ["--zoom", str(e["zoom"])]
                if e["resample"]:
                    own += ["--resample", e["resample"]]
                if e["background"]:
                    own += ["--background", e["background"]]
            else:
                if e["cell_model"]:
                    own += ["--cell-model", e["cell_model"]]
                if not e["fill"]:
                    if not e["edges"]:
                        raise _error(f"layer {d['layers'].index(e) + 1} (cells) has fill false and no edges, so "
                                     f"the static image would show nothing; give edges a colour")
                    own += ["--opacity", "0"]           # `draw cells` has no other way to leave cells unfilled
                elif e["opacity"] != 1:
                    own += ["--opacity", _num_text(e["opacity"])]
                if e["edges"]:
                    own += ["--edges", e["edges"]]
                if e["edge_width_um"] is not None:
                    own += ["--edge-width", _num_text(e["edge_width_um"])]
                if e["colors"]:
                    own += ["--colors", f"{e['cell_model']}-cell:{e['colors']}"]
                if e["unlabeled"]:
                    own += ["--unlabeled", e["unlabeled"]]
            cmds.append(["draw", kind] + head + ["--out", out if n == 1 else f"{out}.{n}"] + shared + own
                        + list(e["draw_extra"]))
        if not cmds:
            raise _error("this view description has no raster or cells layer, so there is no static image to "
                         "draw")
        return cmds

    def map_only_notes(self):
        """One plain line for each field of this description that is set and that only the map uses, so the
        static image will differ from the map there (see `draw_commands`). An empty list when there is none.
        In a notebook, `nb.draw` can print these lines."""
        d = self._data
        in_roi = {os.path.normpath(p) for p in d["frame"]["roi"]}
        notes = []
        for i, e in enumerate(d["layers"]):
            what = f"layer {i + 1} ({e.get('name') or e.get('label') or e['kind']})"
            if not e["visible"]:
                notes.append(f"{what} is switched off on the map; the static image draws it")
            left_out = (e["kind"] == "outline" and d["frame"]["bbox"] is None
                        and os.path.normpath(e["file"]) not in in_roi)
            if left_out:
                notes.append(f"{what} is on the map only: without a bbox the static image outlines only the "
                             f"frame's ROI file")
            elif e["opacity"] != 1 and (e["kind"] != "cells" or not e["fill"]):
                notes.append(f"{what} has opacity {e['opacity']:g} on the map; the static image draws it "
                             + ("with unfilled cells and full-strength edges" if e["kind"] == "cells"
                                else "at full strength"))
        return notes

    # -------------------------------------------------------- from a draw command

    @classmethod
    def from_draw_argv(cls, argv):
        """The view description of one draw command, given as its argument list, for example
        `["draw", "cells", "-d", "kidney", "--bbox", "0", "0", "500", "400", "--out", "cache/a"]` (a leading
        "cartoagent" is allowed). `draw raster` and `draw cells` are understood. `--raster a,b` gives one layer
        for each name; `--outline` gives one outline layer for each `--roi` file; `--out` is dropped (it is given
        again to `draw_commands`); every option without a field of its own is kept in the layer's `draw_extra`.
        `--opacity 0` with `--edges` is read as `fill` false. The general options before "draw" (`-v`,
        `--json`, `--dry-run`, `--threads N`) are dropped: they do not change the picture.
        The list is parsed with the real cartoagent parser, so the option names cannot drift."""
        from . import host
        argv = [str(a) for a in argv]
        if argv[:1] == ["cartoagent"]:
            argv = argv[1:]
        general = host.general_options()
        while argv and argv[0] != "draw":            # the general options, each with its value when it has one
            name, eq, _ = argv[0].partition("=")
            if name[:2] != "--" and len(name) > 2 and all(general.get("-" + c) == 0 for c in name[1:]):
                name = name[:2]                      # -vv
            if name not in general:
                break
            argv = argv[1 + (general[name] if not eq else 0):]
        if argv[:1] != ["draw"] or len(argv) < 2:
            raise _error("a view description is made from a draw command: the list must start with "
                         "\"draw\", \"raster\" or \"draw\", \"cells\"")
        kind = argv[1]
        if kind in RESERVED_KINDS:
            raise _error(f"'draw {kind}' cannot be turned into a view description: it is not built yet "
                         f"(draw commands that work now: {', '.join(host.DRAW_KINDS)})")
        if kind not in host.DRAW_KINDS:
            raise _error(f"'draw {kind}' cannot be turned into a view description (draw commands that can: "
                         f"{', '.join(host.DRAW_KINDS)})")
        a = host.parse_draw(argv)
        defaults = host.option_defaults(kind)

        def val(name):                               # None when the option was left at its default
            v = getattr(a, name, None)
            return None if v == defaults.get(name) else v

        skip = set(_COMMON_ARGS) | set(_KIND_ARGS[kind])
        bbox = None
        if a.bbox:
            parts = [p for v in a.bbox for p in str(v).replace(",", " ").split()]
            try:
                bbox = [float(x) for x in parts]
            except ValueError:
                raise _error(f"--bbox must be XMIN YMIN XMAX YMAX in µm, got {' '.join(a.bbox)}") from None
        layers = []
        if kind == "raster":
            names = [n.strip() for n in str(a.raster).split(",") if n.strip()]
            extra = host.extra_args(kind, a, skip)
            layers += [{"kind": "raster", "name": n, "zoom": a.zoom, "resample": a.resample,
                        "background": a.background, "draw_extra": list(extra)} for n in names]
        else:
            entry = {"kind": "cells", "cell_model": a.cell_model, "opacity": a.opacity, "edges": a.edges,
                     "edge_width_um": a.edge_width, "unlabeled": val("unlabeled")}
            if a.opacity == 0 and a.edges:           # how draw_commands writes cells that are not filled
                entry.update(fill=False, opacity=1.0)
            colors = list(a.colors or [])
            layer, sep, path = (colors[0].partition(":") if len(colors) == 1 else ("", "", ""))
            if sep and a.cell_model and layer.strip() in (a.cell_model, f"{a.cell_model}-cell") and path.strip():
                entry["colors"] = path.strip()
            else:
                skip.discard("colors")               # kept word for word in draw_extra
            entry["draw_extra"] = host.extra_args(kind, a, skip)
            layers.append(entry)
        if a.outline:
            layers += [{"kind": "outline", "file": p, "color": a.outline, "width": a.outline_width}
                       for p in a.roi]
        return cls({"dataset": a.dataset, "sample": a.sample,
                    "frame": {"bbox": bbox, "roi": list(a.roi), "pad": a.pad, "scale": a.scale},
                    "orient": a.orient, "rotate_deg": a.rotate_deg, "scalebar": a.scalebar, "layers": layers})


# ---------------------------------------------------------------- the functions a notebook cell uses

def _layer_entry(v):
    if isinstance(v, dict):
        return dict(v)
    if not isinstance(v, str) or not v.strip():
        raise _error(f"view: a layer is a name (\"dapi\", \"cells\", \"cells:<cell model>\") or a dictionary, "
                     f"got {v!r}")
    name = v.strip()
    if name == "cells":
        return {"kind": "cells"}
    if name.startswith("cells:"):
        return {"kind": "cells", "cell_model": name[len("cells:"):].strip() or None}
    return {"kind": "raster", "name": name}


def _outline_entry(v):
    if isinstance(v, dict):
        return dict(v, kind="outline")
    if isinstance(v, (str, os.PathLike)):
        return {"kind": "outline", "file": os.fspath(v)}
    if isinstance(v, (list, tuple)) and len(v) == 2:
        return {"kind": "outline", "file": os.fspath(v[0]), "label": v[1]}
    raise _error(f"view: an outline is a GeoJSON path or a (path, label) pair, got {v!r}")


def describe(dataset, *, sample=None, bbox=None, roi=(), pad=0.0, scale=None, orient="raw", rotate_deg=None,
         layers=("dapi",), outlines=(), scalebar=None):
    """Build a view description in a notebook cell.

    layers     names, bottom to top: a raster name ("dapi", "hne", ...), "cells" or "cells:<cell model>"; or
               full dictionaries (see the fields at the top of this file)
    outlines   GeoJSON paths, or (path, label) pairs, drawn above the layers
    bbox       [xmin, ymin, xmax, ymax] in µm (a list, a tuple or an array); roi: ROI GeoJSON paths (without
               bbox: one file, and the frame is the ROI box + pad). Paths are relative to the unit folder."""
    if isinstance(roi, (str, os.PathLike)):
        roi = [roi]
    if isinstance(layers, (str, dict)):
        layers = [layers]
    if isinstance(outlines, (str, os.PathLike, dict)):
        outlines = [outlines]
    entries = [_layer_entry(v) for v in layers] + [_outline_entry(v) for v in outlines]
    return ViewDescription({
        "dataset": dataset, "sample": sample,
        "frame": {"bbox": bbox, "roi": [os.fspath(p) for p in roi],
                  "pad": pad, "scale": scale},
        "orient": orient, "rotate_deg": rotate_deg, "scalebar": scalebar, "layers": entries})


def load(path):
    """Read a saved view description (`<name>.view.json`). In a notebook, list the file in the needs list."""
    return ViewDescription.load(path)
