"""Inputs and outputs of `cartoagent sections`: Catalog adapters that feed cartoagent.sections, and the section ROIs.

cartoagent.sections works on numpy rasters ([y, x] arrays) and point lattices and never reads a Catalog. This module
builds those inputs from a Dataset and writes the results back in the Catalog's micrometre frame.

Sources (`--source`):

    hex[:MODEL]     the model's hexagon centres for the whole Sample (molecules.load_hexes on the Catalog's hexagon
                    PMTiles): a regular lattice, so the point-lattice path (sections.point_sections) runs on it, with
                    the touching-pair split and the review flags
    raster[:NAME]   a raster PMTiles of the Sample (a basemap such as sge or dapi, or a model raster), resampled with
                    go-pmtiles (raster.raster_resample, box filter) onto a grid of --um-per-bin pixels; the pixel
                    intensity is the density (brightest channel; 255 minus the mean for a brightfield image)
    cells[:CM]      the cell centroids of a cell model for the whole Sample (molecules.load_cells), counted per bin
    npz:FILE[:KEY]  a user raster (`[y, x]` array KEY of FILE; the only array when FILE holds one). FILE may carry
                    `um_per_bin` and `origin_um` (x, y of pixel [0, 0]'s corner); with --cores the array is read as
                    an extent raster (covered fraction per bin) and sections run on the two-signal path
    auto            hex when a model has hexagon PMTiles, else a raster (sge, then dapi, then other basemaps, then
                    model rasters), else cells

Every raster carries its origin: pixel [r, c] covers x in origin_x + [c, c + 1) * um_per_bin and y in
origin_y + [r, r + 1) * um_per_bin (row 0 = smallest y, the frame cartoagent.sections and the review figure use), so
the tables, the fixture and the ROIs are shifted back into the Catalog frame.

Section ROIs: on the point path each section's hexagons are outlined exactly on their lattice (roi_build.hex_rois);
on a raster path each section's pixels are unioned into a polygon (pixel-run boxes). Holes are dropped when the ROI
files are written (punkst and pmpoint cannot read them).
"""

import logging
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from cartoagent import molecules as M, tools
from cartoagent.errors import AmbiguousError, UserFixableError

log = logging.getLogger("cartoagent")

KINDS = ("auto", "hex", "raster", "cells", "npz")
RASTER_PREFERENCE = ("sge", "dapi")      # auto: density-like basemaps first
PAD_BINS = 10                            # empty bins around a rasterised Sample, so opening/closing see no edge


@dataclass
class SectionInput:
    """What one source gives cartoagent.sections. kind: 'points' (xy + pitch_um) or 'raster' (density, or extent +
    cores, at um_per_bin with origin_um). source: the resolved spec (e.g. 'hex:t12-f48'). inputs: provenance."""
    kind: str
    source: str
    xy: np.ndarray | None = None
    pitch_um: float | None = None
    density: np.ndarray | None = None
    extent: np.ndarray | None = None
    cores: np.ndarray | None = None
    um_per_bin: float | None = None
    origin_um: tuple = (0.0, 0.0)
    inputs: dict = field(default_factory=dict)

    @property
    def path(self):
        """The sections path: 'points', 'extent' (two-signal) or 'density'."""
        if self.kind == "points":
            return "points"
        return "extent" if self.extent is not None else "density"


# ---------------------------------------------------------------- source specs

def parse_source(spec):
    """'hex:t12-f48' -> ('hex', 't12-f48'); 'auto' -> ('auto', None); 'npz:a/b.npz:mid' -> ('npz', ('a/b.npz', 'mid')).
    For npz a trailing ':KEY' is split off unless the text ends in '.npz'."""
    s = str(spec or "auto").strip()
    kind, sep, arg = s.partition(":")
    kind = kind.lower()
    if kind not in KINDS:
        raise UserFixableError(f"--source {s!r}: use auto, hex[:MODEL], raster[:NAME], cells[:CELL_MODEL] or "
                               f"npz:FILE[:KEY]")
    arg = arg.strip() or None
    if kind == "auto":
        if arg:
            raise UserFixableError(f"--source auto takes no argument (got {s!r})")
        return kind, None
    if kind == "npz":
        if not arg:
            raise UserFixableError("--source npz needs a file: npz:FILE[:KEY]")
        if arg.lower().endswith(".npz") or ":" not in arg:
            return kind, (arg, None)
        path, key = arg.rsplit(":", 1)
        return kind, (path, key or None)
    return kind, arg


def _hex_models(ds):
    return [mid for mid in ds._entries() if ds.hex_pmtiles(mid) is not None]


def _pick_raster(ds):
    names = ds.raster_names()
    if not names:
        return None
    base = ds.basemap_names()
    for want in RASTER_PREFERENCE:
        for n in names:
            if n.lower().replace("-", "_") == want:
                return n
    others = [n for n in names if n in base] + [n for n in names if n not in base]
    return others[0]


def resolve(ds, kind, arg, model=None, cell_model=None):
    """(kind, arg) with auto and the missing names filled in from the Dataset. Raises AmbiguousError (exit 3) when
    several models could serve and none was named, UserFixableError when the Sample has no such input."""
    if kind == "npz":
        return kind, arg
    if ds is None:
        raise UserFixableError(f"--source {kind} reads a Dataset: pass DATASET (only npz:FILE works without one)")
    if kind == "auto":
        hexes = _hex_models(ds)
        if hexes:
            from cartoagent.dataset import canonical_model_id
            m = canonical_model_id(model) if model else None
            m = m if m in hexes else None
            return resolve(ds, "hex", m, model=m)
        if _pick_raster(ds) is not None:
            return "raster", _pick_raster(ds)
        if ds.cell_models or cell_model:
            return resolve(ds, "cells", cell_model, cell_model=cell_model)
        raise UserFixableError(f"{ds.name}/{ds.sample}: no hexagon PMTiles, raster PMTiles or cell model to find "
                               "Tissue sections on; pass --source npz:FILE")
    if kind == "hex":
        mid = arg or model
        if mid is None:
            hexes = _hex_models(ds)
            if not hexes:
                raise UserFixableError(f"{ds.name}/{ds.sample}: no model has hexagon PMTiles")
            if len(hexes) > 1:
                raise AmbiguousError(f"{ds.name}/{ds.sample}: several models have hexagons ({', '.join(hexes)}); "
                                     "pick one with --source hex:MODEL", choices=[f"hex:{m}" for m in hexes])
            mid = hexes[0]
        mid = ds.entry(mid)["id"]
        if ds.hex_pmtiles(mid) is None:
            raise UserFixableError(ds.hex_stop(mid) or f"{ds.name}/{ds.sample}: model {mid} has no hexagon PMTiles")
        return kind, mid
    if kind == "raster":
        name = arg or _pick_raster(ds)
        if name is None:
            raise UserFixableError(f"{ds.name}/{ds.sample}: no raster PMTiles")
        if ds.raster_pmtiles(name) is None:
            raise UserFixableError(f"{ds.name}/{ds.sample}: no raster '{name}' (rasters: "
                                   f"{', '.join(ds.raster_names()) or 'none'})")
        return kind, name
    cid = ds.cell_entry(arg or cell_model)["id"]       # several and none named: AmbiguousError (exit 3)
    return "cells", cid


# ---------------------------------------------------------------- adapters

def rasterise(x, y, um_per_bin, pad_bins=PAD_BINS, weights=None):
    """Counts (or summed weights) of points per bin -> (density [y, x], origin_um). The origin is a whole number of
    bins below the smallest coordinate, minus pad_bins empty bins."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    if not len(x):
        raise UserFixableError("no points to rasterise")
    um = float(um_per_bin)
    ox = (math.floor(x.min() / um) - pad_bins) * um
    oy = (math.floor(y.min() / um) - pad_bins) * um
    gx = ((x - ox) // um).astype(np.int64)
    gy = ((y - oy) // um).astype(np.int64)
    dens = np.zeros((int(gy.max()) + pad_bins + 1, int(gx.max()) + pad_bins + 1),
                    np.float64 if weights is not None else np.int32)
    np.add.at(dens, (gy, gx), 1 if weights is None else np.asarray(weights, float))
    return dens, (ox, oy)


def hex_input(ds, model):
    """The model's hexagon centres for the whole Sample (point path), on the auto Route (a Run directory's
    results.tsv.gz when it has one; the Route is in the inputs). pitch: median nearest-neighbour spacing."""
    from cartoagent import hexgrid
    df = M.load_hexes(ds, model=model)
    if tools.is_dry_run():
        return None
    if len(df) < 2:
        raise UserFixableError(f"{ds.name}/{ds.sample}: {len(df)} hexagon(s) for {model}; nothing to section")
    xy = df[["x", "y"]].to_numpy(float)
    pitch = hexgrid.sample_pitch(xy)
    return SectionInput("points", f"hex:{model}", xy=xy, pitch_um=pitch,
                        inputs={"model": model, "hexagons": str(df.attrs.get("source")),
                                "route": df.attrs.get("route"), "n_hexagons": len(df), "pitch_um": pitch})


def raster_intensity(png, brightfield=False):
    """[y, x] float intensity of a resampled raster PNG (row 0 = ymin, as raster_resample writes it): the brightest
    channel, or 255 minus the channel mean for a brightfield image (tissue is darker than the glass)."""
    from PIL import Image
    a = np.asarray(Image.open(png).convert("RGB"), dtype=np.float64)
    return 255.0 - a.mean(axis=2) if brightfield else a.max(axis=2)


def raster_input(ds, name, um_per_bin, out_png, pad_bins=PAD_BINS):
    """A raster PMTiles of the Sample resampled onto um_per_bin pixels over its bounds plus pad_bins empty bins
    (box filter at the coarsest zoom that is fine enough). The resampled PNG is kept at out_png."""
    from cartoagent import raster as R
    ref = ds.raster_pmtiles(name)
    if ref is None:
        raise UserFixableError(f"{ds.name}/{ds.sample}: no raster '{name}'")
    try:
        b = list(ds.bbox())
        where = "catalog bbox"
    except UserFixableError:
        b = (R.header(ref) or {}).get("bounds_um")
        where = "raster header"
    if not b:
        if tools.is_dry_run():
            return None
        raise UserFixableError(f"{ds.name}/{ds.sample}: no bounds for raster '{name}'")
    um = float(um_per_bin)
    x0 = (math.floor(b[0] / um) - pad_bins) * um
    y0 = (math.floor(b[1] / um) - pad_bins) * um
    w = int(math.ceil((b[2] - x0) / um)) + pad_bins
    h = int(math.ceil((b[3] - y0) / um)) + pad_bins
    kind = R.raster_kind(ds, name)
    bg = R.default_background(name, kind)
    info = R.raster_resample(ref, [x0, y0, x0 + w * um, y0 + h * um], (w, h), out_png, resample="box",
                             background=bg)
    if info is None:                                   # dry run
        return None
    bright = tuple(bg) == (255, 255, 255)
    dens = raster_intensity(out_png, brightfield=bright)
    return SectionInput("raster", f"raster:{name}", density=dens, um_per_bin=um, origin_um=(x0, y0),
                        inputs={"raster": name, "raster_pmtiles": str(ref), "bounds_from": where,
                                "resampled_png": str(out_png), "zoom": info.get("zoom"),
                                "native_um_per_px": info.get("native_um_per_px"), "brightfield": bright,
                                "intensity": "255 - channel mean" if bright else "brightest channel"})


def cells_input(ds, cell_model, um_per_bin, pad_bins=PAD_BINS):
    """Cell centroids of the whole Sample counted per bin (auto Route; the Route is in the inputs)."""
    df = M.load_cells(ds, cell_model=cell_model)
    if tools.is_dry_run():
        return None
    if not len(df):
        raise UserFixableError(f"{ds.name}/{ds.sample}: no cells for {cell_model}")
    dens, origin = rasterise(df["x"].to_numpy(float), df["y"].to_numpy(float), um_per_bin, pad_bins)
    return SectionInput("raster", f"cells:{cell_model}", density=dens, um_per_bin=float(um_per_bin), origin_um=origin,
                        inputs={"cell_model": cell_model, "cells_source": str(df.attrs.get("source")),
                                "route": df.attrs.get("route"), "n_cells": len(df)})


def npz_input(path, key=None, um_per_bin=None, cores=None):
    """A user raster from an .npz file. um_per_bin: the file's `um_per_bin`, else the argument (one of them must
    give it). cores: a second key read as a nuclei / cell-centroid count raster (two-signal path; KEY is then the
    extent raster)."""
    p = Path(path)
    if not p.is_file():
        raise UserFixableError(f"npz file not found: {path}")
    try:
        f = np.load(p)
    except (OSError, ValueError) as e:
        raise UserFixableError(f"{path}: not a readable .npz ({e})") from None
    arrays = [k for k in f.files if np.asarray(f[k]).ndim == 2]
    if key is None:
        if len(arrays) != 1:
            raise UserFixableError(f"{path}: name the raster with npz:FILE:KEY (2-D arrays: {', '.join(arrays)})")
        key = arrays[0]
    for k in (key, cores):
        if k is not None and k not in arrays:
            raise UserFixableError(f"{path}: no 2-D array '{k}' (2-D arrays: {', '.join(arrays) or 'none'})")
    file_um = float(f["um_per_bin"]) if "um_per_bin" in f.files else None
    if file_um is not None and um_per_bin is not None and not math.isclose(file_um, float(um_per_bin)):
        raise UserFixableError(f"{path} says um_per_bin {file_um:g} but --um-per-bin is {um_per_bin:g}; drop the flag "
                               "or fix the file")
    um = file_um if file_um is not None else um_per_bin
    if um is None:
        raise UserFixableError(f"{path} has no um_per_bin: pass --um-per-bin (the raster's bin size in µm)")
    if "origin_um" in f.files:
        o = np.asarray(f["origin_um"], float).ravel()
        origin = (float(o[0]), float(o[1]))
    else:
        origin = (0.0, 0.0)
        log.warning("%s has no origin_um: section geometry and ROIs are in the raster's own frame (pixel [0, 0] at "
                    "0, 0), which is the Catalog frame only if the raster starts there", path)
    src = f"npz:{path}:{key}"
    arr = np.asarray(f[key])
    if cores is None:
        return SectionInput("raster", src, density=arr, um_per_bin=float(um), origin_um=origin,
                            inputs={"npz": str(path), "key": key, "origin_from_file": "origin_um" in f.files})
    c = np.asarray(f[cores])
    if c.shape != arr.shape:
        raise UserFixableError(f"{path}: '{key}' {arr.shape} and '{cores}' {c.shape} differ in shape")
    return SectionInput("raster", src, extent=arr, cores=c, um_per_bin=float(um), origin_um=origin,
                        inputs={"npz": str(path), "extent_key": key, "cores_key": cores,
                                "origin_from_file": "origin_um" in f.files})


def load(ds, kind, arg, um_per_bin=None, cores=None, raster_png=None):
    """The SectionInput of a resolved source (see resolve). None in dry-run mode."""
    if cores is not None and kind != "npz":
        raise UserFixableError("--cores names a second array of an npz source (two-signal path); use it with "
                               "--source npz:FILE:EXTENT_KEY")
    if kind == "hex":
        return hex_input(ds, arg)
    if kind == "raster":
        return raster_input(ds, arg, um_per_bin, raster_png)
    if kind == "cells":
        return cells_input(ds, arg, um_per_bin)
    if kind == "npz":
        path, key = arg
        return npz_input(path, key, um_per_bin, cores)
    raise UserFixableError(f"unresolved source {kind}")


# ---------------------------------------------------------------- frames and geometry

GEOM_X = ("centroid_x_um", "bbox_x_min_um", "bbox_x_max_um")
GEOM_Y = ("centroid_y_um", "bbox_y_min_um", "bbox_y_max_um")


def shift_rows(rows, origin):
    """Copies of section / component rows of a raster (cartoagent.sections.extract) with their centroid and bbox
    moved by origin (x, y) into the Catalog frame. extract places centroids at pixel centres (pixel [r, c] spans
    [c, c + 1) x [r, r + 1) bins, the frame of its bboxes and of assign_points), so they agree with the ROI
    outlines."""
    ox, oy = origin
    out = []
    for r in rows:
        r = dict(r)
        for k in GEOM_X:
            if k in r:
                r[k] = float(r[k]) + ox
        for k in GEOM_Y:
            if k in r:
                r[k] = float(r[k]) + oy
        out.append(r)
    return out


def mask_geometry(mask, um_per_bin, origin=(0.0, 0.0)):
    """Union of a boolean [y, x] mask's pixels as a shapely geometry in µm (row r spans origin_y + [r, r + 1) bins).
    Built from horizontal runs, so a section of n rows costs about n boxes per run, not one per pixel."""
    import shapely
    from shapely.geometry import box
    m = np.asarray(mask, bool)
    um = float(um_per_bin)
    ox, oy = origin
    boxes = []
    for r in np.flatnonzero(m.any(axis=1)):
        row = np.r_[False, m[r], False].astype(np.int8)
        d = np.diff(row)
        for c0, c1 in zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1)):
            boxes.append(box(ox + c0 * um, oy + r * um, ox + c1 * um, oy + (r + 1) * um))
    if not boxes:
        return None
    return shapely.union_all(boxes).simplify(0)          # drops the collinear vertices the boxes leave


def raster_section_geoms(sections, um_per_bin, origin):
    """{section index (1-based): geometry} of a section raster (ids 1..S)."""
    from scipy import ndimage
    out = {}
    for i, sl in enumerate(ndimage.find_objects(np.asarray(sections)), start=1):
        if sl is None:
            continue
        ys, xs = sl
        o = (origin[0] + xs.start * um_per_bin, origin[1] + ys.start * um_per_bin)
        g = mask_geometry(np.asarray(sections)[sl] == i, um_per_bin, o)
        if g is not None:
            out[i] = g
    return out


def point_section_geoms(xy, section, pitch):
    """{section index (1-based): geometry} of hexagon sections, each outlined exactly on its own lattice. A section
    whose hexagons do not fit one lattice is outlined from its hexagons rasterised at the pitch instead."""
    from cartoagent import hexgrid, roi_build as RB
    xy = np.asarray(xy, float)
    sec = np.asarray(section, np.int64)
    out = {}
    try:
        items = RB.hex_rois(xy[:, 0], xy[:, 1], sec, pitch, prefix="s", sections=sec)
        for it in items:
            out[int(it["label"]) + 1] = it["geom"]
        return out
    except hexgrid.HexgridError as e:
        log.warning("hexagon outlines failed (%s); outlining sections from their hexagons at %.3g µm bins", e, pitch)
    for s in range(int(sec.max()) + 1):
        q = xy[sec == s]
        dens, origin = rasterise(q[:, 0], q[:, 1], pitch, pad_bins=1)
        g = mask_geometry(dens > 0, pitch, origin)
        if g is not None:
            out[s + 1] = g
    return out
