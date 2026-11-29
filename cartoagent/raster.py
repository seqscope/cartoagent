"""Crops of raster PMTiles (DAPI, TopACT, pixel-factor rasters) as PNG.

None of punkst/spatula/pmpoint reads raster tiles, so tiles are fetched with the go-pmtiles CLI
(`pmtiles tile <src> z x y`, local path or https URL; tools.binary("pmtiles")) and stitched with
PIL. Remote archives are never downloaded whole: an s3:// reference is passed to go-pmtiles as its
public https URL (dataset.to_https), which reads only the directory and the tiles it needs.
Coordinates are µm used as EPSG:3857 metres.
Output orientation: row 0 = ymin (same as punkst draw-* images). Pixel size = 2*R/2^z/tile_px.

    header(ref)                                 tile_type, minzoom, maxzoom, bounds (lon/lat) + bounds_um
    describe(ref)                               header + tile_px + µm/px per zoom (`raster show`)
    auto_zoom(ref, scale)                       coarsest zoom with µm/px <= scale (capped at maxzoom)
    raster_canvas(ref, bounds, zoom)            stitched RGBA tiles + geo origin (tiles fetched in a thread pool;
                                                absent tiles = background, failed fetches retried then ToolFailure)
    raster_crop(ref, bounds, out_png)           native-resolution crop (`extract --raster`)
    raster_resample(ref, bounds, size, out_png) exact resample onto a W x H grid (`draw raster`)
    register_offsets(density, image, ...)       registration check of a raster against the transcripts
                                                (`raster register`): per-window image offsets + a linear fit
    polygon_mask(geom, to_px, width, height)    pixels whose centre lies inside a polygon (`draw --mask-roi`)
    MajorityRaster(xmin, ymin, scale, W, H)     most frequent label per pixel, counted in chunks
                                                (`draw factors --pixel-mode majority`)

Header: go-pmtiles >= 1.2x `show --header-json`; older builds (e.g. 1.20) lack it, so the
plain `show` text ("tile type: Raster PNG", "min zoom: 10", "bounds: (long: .., lat: ..) (..)") is
parsed instead, with the `show --metadata` JSON (format, minzoom, maxzoom) as a last resort.
"""

import io
import json
import logging
import math
import re
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

from cartoagent import tools
from cartoagent.errors import ToolFailure, UserFixableError

log = logging.getLogger("cartoagent")

R = 20037508.342789244
PNG_COMPRESS = 3        # zlib level of the PNGs written here: ~2x faster than PIL's 6, ~4% larger


def _src(ref):
    """go-pmtiles source: an https URL for remote archives (s3:// converted), else a checked local path."""
    from cartoagent.dataset import is_remote, require_online, to_https   # lazy: works without a Catalog
    s = str(ref)
    if is_remote(s):
        require_online(s)   # go-pmtiles would read the network (CARTOAGENT_OFFLINE -> UserFixableError)
        return to_https(s) if s.startswith("s3://") else s
    if not Path(s).exists():
        raise UserFixableError(f"raster PMTiles not found: {s}")
    return s


_HEADER_CACHE = {}
_TILE_TYPES = {"png": "png", "jpeg": "jpeg", "jpg": "jpeg", "webp": "webp", "avif": "avif",
               "mvt": "mvt", "protobuf": "mvt", "pbf": "mvt"}
RASTER_TYPES = ("png", "jpeg", "webp", "avif")


def lonlat_to_um(lon, lat):
    """EPSG:4326 -> EPSG:3857 metres (= µm in cartloader rasters)."""
    x = float(lon) * R / 180.0
    y = math.log(math.tan(math.pi / 4 + math.radians(float(lat)) / 2)) * R / math.pi
    return x, y


def um_per_px(zoom, tile_px=512):
    return 2 * R / 2 ** int(zoom) / tile_px


def _tile_type(text):
    t = str(text or "").lower()
    for k, v in _TILE_TYPES.items():
        if k in t:
            return v
    return t or None


def parse_show_text(text):
    """Header dict from the plain `pmtiles show` text of go-pmtiles 1.20 (no --header-json)."""
    h = {}
    for line in str(text).splitlines():
        key, sep, val = line.partition(":")
        key, val = key.strip().lower(), val.strip()
        if not sep:
            continue
        if key == "tile type":
            h["tile_type"] = _tile_type(val)
        elif key in ("min zoom", "max zoom"):
            h[key.replace(" ", "")] = int(val)
        elif key == "tile compression":
            h["tile_compression"] = val
        elif key == "bounds":
            v = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?(?:e-?\d+)?", val)]
            if len(v) == 4:
                h["bounds"] = v
    return h


def _show(src, *flags):
    res = tools.run(["pmtiles", "show", *flags, src], capture=True, check=False)
    if res is None:
        return None
    return res.stdout if res.returncode == 0 else False


def header(ref):
    """go-pmtiles header (tile_type, minzoom, maxzoom, bounds [lon/lat]) + bounds_um [xmin, ymin, xmax, ymax]
    and header_source. Uses `show --header-json` (go-pmtiles >= 1.2x) and falls back to the plain `show` text
    and `show --metadata` JSON of older builds. {} in dry-run mode. Cached per source."""
    src = _src(ref)
    if src in _HEADER_CACHE:
        return _HEADER_CACHE[src]
    out = _show(src, "--header-json")
    if out is None:
        return {}
    h = {}
    if out:
        h = json.loads(out)
        h["tile_type"] = _tile_type(h.get("tile_type"))
        h["header_source"] = "show --header-json"
    else:
        txt = _show(src)
        if txt:
            h = parse_show_text(txt)
            h["header_source"] = "show (text)"
        if "maxzoom" not in h or "tile_type" not in h:
            meta = _show(src, "--metadata")
            if meta:
                m = json.loads(meta)
                h.setdefault("tile_type", _tile_type(m.get("format")))
                for k in ("minzoom", "maxzoom"):
                    if k not in h and k in m:
                        h[k] = int(m[k])
                h["header_source"] = h.get("header_source", "") + " + show --metadata"
        if not h:
            raise UserFixableError(f"cannot read the PMTiles header of {ref} (pmtiles show failed)")
    b = h.get("bounds")
    if b and len(b) == 4:
        x0, y0 = lonlat_to_um(b[0], b[1])
        x1, y1 = lonlat_to_um(b[2], b[3])
        h["bounds_um"] = [round(x0, 3), round(y0, 3), round(x1, 3), round(y1, 3)]
    _HEADER_CACHE[src] = h
    return h


def _raster_header(ref):
    h = header(ref)
    if tools.is_dry_run():
        return {"minzoom": 0, "maxzoom": 17}
    if h.get("tile_type") not in RASTER_TYPES:
        raise UserFixableError(f"{ref} is not a raster PMTiles (tile_type {h.get('tile_type')})")
    return h


def _max_zoom(ref):
    return int(_raster_header(ref)["maxzoom"])


TILE_ATTEMPTS = 3       # `pmtiles tile` tries per tile before a transport/tool error is final
TILE_BACKOFF = 0.5      # seconds before the first retry, doubled for each further retry


class TileFetchError(Exception):
    """A tile could not be read (transport or tool error, not an absent tile). attempts: tries made."""

    def __init__(self, msg, attempts=1):
        super().__init__(msg)
        self.attempts = attempts


def _fetch_once(src, zoom, X, Y, td):
    """One `pmtiles tile` call -> image bytes, None when the tile is absent, or TileFetchError.

    go-pmtiles 1.31 exits 0 with an empty stdout for an absent tile (outside the tissue, or a zoom outside the
    archive); 1.20 prints "Tile not found" to stdout with exit code 0. Transport and archive errors (DNS, HTTP
    404/5xx, not a PMTiles file) exit 1 with "main.go:..: Failed to show tile, ..." logged to STDOUT (stderr is
    empty), so the message is taken from whichever stream has text. None in dry-run mode."""
    f = Path(td) / f"{zoom}_{X}_{Y}.img"
    res = tools.run(["pmtiles", "tile", src, zoom, X, Y], stdout=f, check=False)
    if res is None:
        return None
    data = f.read_bytes() if f.exists() else b""
    f.unlink(missing_ok=True)
    if res.returncode != 0:
        text = (res.stderr or "").strip() or data[:2000].decode("utf-8", "replace").strip()
        tail = " | ".join(text.splitlines()[-3:])
        raise TileFetchError(f"pmtiles tile z{zoom}/{X}/{Y} exit {res.returncode}: {tail or 'no output'}")
    if _is_image(data):
        return data
    if not data.strip() or b"not found" in data[:200].lower():
        return None
    raise TileFetchError(f"pmtiles tile z{zoom}/{X}/{Y}: unexpected non-image output {data[:80]!r}")


def _fetch(src, zoom, X, Y, td, attempts=None):
    """Bytes of tile z/X/Y, or None when the tile is absent (legitimately empty). Transport/tool errors are
    retried (TILE_ATTEMPTS tries, exponential backoff from TILE_BACKOFF s); the last one is raised as
    TileFetchError."""
    attempts = max(1, int(TILE_ATTEMPTS if attempts is None else attempts))
    for i in range(attempts):
        try:
            return _fetch_once(src, zoom, X, Y, td)
        except TileFetchError as e:
            if i + 1 == attempts:
                e.attempts = attempts
                raise
            log.warning("%s; retry %d/%d", e, i + 1, attempts - 1)
            time.sleep(TILE_BACKOFF * 2 ** i)


_TILE_PX = {}


def tile_px(ref):
    """Tile edge in pixels (cartloader: 512 for H&E/DAPI, 256 for factor rasters): read from one tile at min
    zoom over the centre of the bounds; 512 when it cannot be read (or in dry-run mode)."""
    src = _src(ref)
    if src in _TILE_PX:
        return _TILE_PX[src]
    h = _raster_header(ref)
    if tools.is_dry_run():
        return 512
    z = int(h.get("minzoom", h["maxzoom"]))
    b = h.get("bounds_um") or [0, 0, 0, 0]
    cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    ts = 2 * R / 2 ** z
    with tempfile.TemporaryDirectory() as td:
        try:
            data = _fetch(src, z, int(math.floor((cx + R) / ts)), int(math.floor((R - cy) / ts)), td)
        except TileFetchError as e:
            raise ToolFailure(f"cannot read a z{z} tile of {ref} after {e.attempts} attempts: {e}") from None
    px = Image.open(io.BytesIO(data)).size[0] if data else 512
    if not data:
        log.warning("could not read a z%d tile of %s; assuming %d px tiles", z, ref, px)
    _TILE_PX[src] = px
    return px


def auto_zoom(ref, scale):
    """Coarsest zoom whose µm/px is <= scale (µm per output pixel), within [minzoom, maxzoom]: the fewest
    tiles that still give at least one source pixel per output pixel (maxzoom when scale is finer)."""
    h = _raster_header(ref)
    zmin, zmax = int(h.get("minzoom", 0)), int(h["maxzoom"])
    tp = tile_px(ref)
    for z in range(zmin, zmax + 1):
        if um_per_px(z, tp) <= float(scale) * (1 + 1e-9):
            return z
    return zmax


def describe(ref):
    """Header + tile_px + zooms [{zoom, um_per_px}] of a raster PMTiles (`raster show`)."""
    h = dict(_raster_header(ref))
    if tools.is_dry_run():
        return h
    tp = tile_px(ref)
    h["tile_px"] = tp
    h["zooms"] = [{"zoom": z, "um_per_px": um_per_px(z, tp)}
                  for z in range(int(h.get("minzoom", h["maxzoom"])), int(h["maxzoom"]) + 1)]
    return h


_IMAGE_MAGIC = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"RIFF", b"GIF8")


def _is_image(data):
    """True for PNG / JPEG / WebP / GIF / AVIF bytes (raster tile payloads); False for empty or text output."""
    return bool(data) and (any(data.startswith(m) for m in _IMAGE_MAGIC) or data[4:12] == b"ftypavif")


def raster_canvas(ref, bounds, zoom=None):
    """Stitch the tiles covering [xmin, ymin, xmax, ymax] (µm) at `zoom` (default: max zoom).
    Tiles are fetched with tools.threads() parallel `pmtiles tile` calls.
    Returns (RGBA image with row 0 = the northern edge (largest y), meta) where meta has
    zoom, um_per_px, ox, oy (µm at the canvas top-left corner), tiles, missing_tiles (absent tiles: legitimately
    empty, drawn as background), failed_tiles (always 0 on return);
    (None, meta) in dry-run mode.
    A tile that still fails after TILE_ATTEMPTS tries (network or go-pmtiles error, not an absent tile) raises
    ToolFailure with the count, so a transient outage is never drawn as empty background."""
    src = _src(ref)
    zoom = _max_zoom(ref) if zoom is None else int(zoom)
    xmin, ymin, xmax, ymax = map(float, bounds)
    ts = 2 * R / 2 ** zoom
    tx = lambda x: int(math.floor((x + R) / ts))          # noqa: E731
    ty = lambda y: int(math.floor((R - y) / ts))          # noqa: E731
    x0, x1, y0, y1 = tx(xmin), tx(xmax), ty(ymax), ty(ymin)
    keys = [(X, Y) for X in range(x0, x1 + 1) for Y in range(y0, y1 + 1)]
    tp, canvas, missing, failed = None, None, 0, []
    with tempfile.TemporaryDirectory() as td, ThreadPoolExecutor(max_workers=max(1, tools.threads())) as pool:
        def load(k):                                       # fetch + decode in the worker (PIL releases the GIL)
            try:
                data = _fetch(src, zoom, k[0], k[1], td)
            except TileFetchError as e:
                return e
            return None if data is None else Image.open(io.BytesIO(data)).convert("RGBA")
        for (X, Y), im in zip(keys, pool.map(load, keys)):
            if isinstance(im, TileFetchError):
                failed.append(im)
                continue
            if im is None:
                missing += 1
                continue
            if tp is None:
                tp = im.size[0]
                canvas = Image.new("RGBA", ((x1 - x0 + 1) * tp, (y1 - y0 + 1) * tp), (0, 0, 0, 0))
            canvas.paste(im, ((X - x0) * tp, (Y - y0) * tp))
    if failed:
        log.warning("%d/%d tiles of %s at z%d failed after %d attempts each", len(failed), len(keys), ref, zoom,
                    failed[0].attempts)
        raise ToolFailure(f"{len(failed)}/{len(keys)} raster tiles of {ref} at z{zoom} could not be read after "
                          f"{failed[0].attempts} attempts each (network or go-pmtiles error, not absent tiles); "
                          f"retry later. First error: {failed[0]}")
    if tools.is_dry_run():
        missing = 0
    meta = {"source": str(ref), "zoom": zoom, "tiles": len(keys), "missing_tiles": missing, "failed_tiles": 0,
            "ox": x0 * ts - R, "oy": R - y0 * ts, "um_per_px": ts / tp if tp else None}
    if tools.is_dry_run():
        return None, meta
    if canvas is None:
        raise UserFixableError(f"no raster tiles of {ref} at z{zoom} cover {list(bounds)}")
    return canvas, meta


def _over(im, background):
    """RGBA image composited over an RGB background colour -> RGB (None: keep RGBA)."""
    if background is None:
        return im
    bg = Image.new("RGBA", im.size, tuple(background)[:3] + (255,))
    return Image.alpha_composite(bg, im.convert("RGBA")).convert("RGB")


def raster_crop(ref, bounds, out_png, zoom=None, background=None):
    """Crop [xmin, ymin, xmax, ymax] (µm) of a raster PMTiles at `zoom` (default: max zoom) into
    out_png at native resolution, over `background` (RGB; None keeps transparency as RGBA).
    Returns {path, zoom, um_per_px, size, bounds, tiles, missing_tiles, failed_tiles}."""
    canvas, meta = raster_canvas(ref, bounds, zoom)
    if canvas is None:
        return None
    xmin, ymin, xmax, ymax = map(float, bounds)
    ppu = 1.0 / meta["um_per_px"]
    ox, oy = meta["ox"], meta["oy"]
    crop = canvas.crop((round((xmin - ox) * ppu), round((oy - ymax) * ppu),
                        round((xmax - ox) * ppu), round((oy - ymin) * ppu)))
    out = Path(out_png)
    out.parent.mkdir(parents=True, exist_ok=True)
    _over(crop, background).transpose(Image.FLIP_TOP_BOTTOM).save(out, compress_level=PNG_COMPRESS)
    info = {"path": str(out), "source": str(ref), "zoom": meta["zoom"], "um_per_px": meta["um_per_px"],
            "size": list(crop.size), "bounds": [xmin, ymin, xmax, ymax],
            "tiles": meta["tiles"], "missing_tiles": meta["missing_tiles"], "failed_tiles": meta["failed_tiles"],
            "background": None if background is None else list(background)}
    log.info("raster crop %s z%d: %dx%d px, %.3f um/px", Path(str(ref)).name, meta["zoom"], *crop.size,
             meta["um_per_px"])
    return info


# Raster kinds. label: colours stand for discrete labels (model pixel rasters such as t12-f48 or cartloader,
# TopACT basemaps) -> nearest resampling, black background. continuous: every other basemap (dapi, sge, hne,
# rna, protein ...) -> lanczos. Brightfield images (H&E) also get a white background.
LABEL_BASEMAPS = ("topact",)
BRIGHTFIELD = ("hne", "he")


def _key(name):
    return str(name).lower().replace("-", "_")


def raster_kind(ds, name):
    """'continuous' for a basemap of `ds` other than TopACT labels, else 'label' (model rasters, file names)."""
    k = _key(name)
    if k in {_key(b) for b in ds.basemap_names()} and not any(t in k for t in LABEL_BASEMAPS):
        return "continuous"
    return "label"


def default_background(name, kind="label"):
    """White for brightfield (H&E), black otherwise (fluorescence, label rasters)."""
    return (255, 255, 255) if kind == "continuous" and _key(name) in BRIGHTFIELD else (0, 0, 0)


def parse_color(value):
    """'white', '#ffffff', '255,255,255' -> (r, g, b)."""
    from PIL import ImageColor
    v = str(value).strip()
    try:
        if "," in v:
            rgb = tuple(int(x) for x in v.split(","))
            if len(rgb) == 3 and all(0 <= c <= 255 for c in rgb):
                return rgb
            raise ValueError
        return ImageColor.getrgb(v)[:3]
    except ValueError:
        raise UserFixableError(f"bad colour '{value}' (a name, #rrggbb or r,g,b)") from None


RESAMPLE = {"nearest": Image.NEAREST, "box": Image.BOX, "bilinear": Image.BILINEAR,
            "bicubic": Image.BICUBIC, "lanczos": Image.LANCZOS}


def raster_resample(ref, bounds, size, out_png, zoom=None, resample="nearest", background=(0, 0, 0)):
    """Resample [xmin, ymin, xmax, ymax] (µm) of a raster PMTiles onto an exact `size` = (W, H)
    pixel grid (pixel i covers xmin + i*(xmax-xmin)/W ..), composited over `background` (RGB) before
    resampling (missing or transparent tiles take the background colour).
    Row 0 = ymin, like punkst draw-* images, so it aligns pixel for pixel with them.
    zoom: source zoom; None = maxzoom for nearest (zoom_mode 'max': label colours stay exact), else
    auto_zoom() for the output µm/px (zoom_mode 'auto').
    resample: nearest (labels) | box | bilinear | bicubic | lanczos (continuous images)."""
    try:
        method = RESAMPLE[resample]
    except KeyError:
        raise UserFixableError(f"unknown resample '{resample}' ({', '.join(RESAMPLE)})") from None
    xmin, ymin, xmax, ymax = map(float, bounds)
    target = (xmax - xmin) / int(size[0])
    zoom_mode = "fixed" if zoom is not None else ("max" if resample == "nearest" else "auto")
    if zoom is None:
        # nearest (labels): the max zoom, the only one with exact label colours (coarser overview tiles are
        # averaged by the pyramid build); continuous images: the coarsest zoom that is fine enough
        zoom = _max_zoom(ref) if resample == "nearest" else auto_zoom(ref, target)
    canvas, meta = raster_canvas(ref, bounds, zoom)
    if canvas is None:
        return None
    ppu = 1.0 / meta["um_per_px"]
    box = ((xmin - meta["ox"]) * ppu, (meta["oy"] - ymax) * ppu,
           (xmax - meta["ox"]) * ppu, (meta["oy"] - ymin) * ppu)
    im = _over(canvas, background).resize(tuple(int(v) for v in size), method, box=box)
    im = im.transpose(Image.FLIP_TOP_BOTTOM)
    out = Path(out_png)
    out.parent.mkdir(parents=True, exist_ok=True)
    im.save(out, compress_level=PNG_COMPRESS)
    info = dict(meta, path=str(out), size=list(im.size), bounds=[xmin, ymin, xmax, ymax], zoom_mode=zoom_mode,
                native_um_per_px=meta["um_per_px"], um_per_px=(xmax - xmin) / im.size[0], resample=resample,
                background=list(background))
    log.info("raster %s z%d%s (%.3f um/px, %d tiles, %d missing) -> %dx%d px at %.3f um/px (%s)",
             Path(str(ref)).name, meta["zoom"], "" if zoom_mode == "fixed" else " " + zoom_mode, meta["um_per_px"],
             meta["tiles"], meta["missing_tiles"], *im.size, info["um_per_px"], resample)
    return info


# ---------------------------------------------------------------- registration check (`raster register`)
# Ported from carto-ops-custom scripts/roi_story.py cmd_register: on a grid of windows, cross-correlate the
# transcript density with the raster image (H&E inverted) and record where the image sits relative to the
# transcripts (image = transcripts + (dx, dy)); fit dx and dy as linear in (x, y). Image matching only, no
# statistics. Changes from the source: the score is the windowed Pearson correlation at the peak (the source
# normalised the image over the whole search crop), the peak is refined to a sub-pixel position (parabola), a
# peak on the edge of the search range is never used, and the grid pixel is --um-per-px instead of 1 µm.

REGISTER_WARN_UM = 2.0      # median |offset| (µm) above which the raster is reported as not registered
REGISTER_COLUMNS = ["window", "x0", "y0", "x1", "y1", "x_um", "y_um", "n_molecules", "dx_um", "dy_um", "corr",
                    "used", "note"]


def _box_sum(a, h, w):
    """Sum of every h x w window of `a` at the valid placements: an (H-h+1, W-w+1) array (integral image)."""
    c = np.pad(np.cumsum(np.cumsum(np.asarray(a, float), 0), 1), ((1, 0), (1, 0)))
    return c[h:, w:] - c[:-h, w:] - c[h:, :-w] + c[:-h, :-w]


def ncc_map(win, search):
    """Pearson correlation of `win` (h, w) with every h x w patch of `search` (H >= h, W >= w): an
    (H-h+1, W-w+1) map, 0 where the patch is flat. None when `win` itself is flat."""
    from scipy.signal import fftconvolve
    win, search = np.asarray(win, float), np.asarray(search, float)
    h, w = win.shape
    a = win - win.mean()
    na = math.sqrt(float((a * a).sum()))
    if na == 0:
        return None
    num = fftconvolve(search, a[::-1, ::-1], mode="valid")
    n = h * w
    s1 = _box_sum(search, h, w)
    var = _box_sum(search * search, h, w) - s1 * s1 / n
    tiny = 1e-10 * max(float((search * search).max()) * n, 1e-300)
    ok = var > tiny
    out = np.zeros_like(num)
    out[ok] = num[ok] / (na * np.sqrt(var[ok]))
    return np.clip(out, -1.0, 1.0)


def _parabola(vm, v0, vp):
    """Sub-pixel offset of a peak from three samples (0 when they do not form a maximum)."""
    d = vm - 2 * v0 + vp
    return 0.0 if d >= 0 else float(np.clip(0.5 * (vm - vp) / d, -0.5, 0.5))


def register_offsets(density, image, origin, um_per_px, window_um=300.0, search_um=100.0, step_um=None,
                     min_corr=0.2, smooth_um=3.0, invert=False, region=None):
    """Offsets of a raster image against the transcript density, window by window.

    density, image: (H, W) arrays on one grid: row 0 = ymin, column 0 = xmin, `um_per_px` µm per pixel, `origin`
    = (xmin, ymin) µm of the top-left corner. density holds molecule counts per pixel; image a grey level (0-255;
    invert=True takes 255 - image, for H&E where nuclei are dark). Both are gaussian-smoothed by smooth_um.
    Windows of window_um tile `region` (xmin, ymin, xmax, ymax µm; default: the grid less search_um on each
    side) every step_um (default window_um); each is matched against the image within +-search_um.

    Returns (rows, fit): rows a DataFrame with REGISTER_COLUMNS (dx_um, dy_um: where the image sits relative to
    the transcripts, image = transcripts + (dx, dy); corr: Pearson r at the peak; used: corr >= min_corr and the
    peak is not on the edge of the search range); fit: register_fit(rows)."""
    import pandas as pd
    from scipy.ndimage import gaussian_filter
    D, img = np.asarray(density, float), np.asarray(image, float)
    if D.shape != img.shape or D.ndim != 2:
        raise UserFixableError(f"density {D.shape} and image {img.shape} must be 2-D arrays of one shape")
    p = float(um_per_px)
    H, W = D.shape
    x0g, y0g = (float(v) for v in origin)
    win = int(round(float(window_um) / p))
    S = int(round(float(search_um) / p))
    step = int(round(float(step_um or window_um) / p))
    if win < 8:
        raise UserFixableError(f"--window {window_um:g} um is only {win} px at {p:g} um/px (need >= 8)")
    if S < 1 or step < 1:
        raise UserFixableError(f"--search {search_um:g} um and --step must each be at least one pixel ({p:g} um)")
    if invert:
        img = 255.0 - img
    sig = float(smooth_um or 0) / p
    Ds = gaussian_filter(D, sig) if sig > 0 else D
    Is = gaussian_filter(img, sig) if sig > 0 else img
    if region is None:
        c_lo, c_hi, r_lo, r_hi = S, W - S, S, H - S
    else:
        rx0, ry0, rx1, ry1 = (float(v) for v in region)
        c_lo = max(S, int(math.ceil((rx0 - x0g) / p - 1e-9)))
        r_lo = max(S, int(math.ceil((ry0 - y0g) / p - 1e-9)))
        c_hi = min(W - S, int(math.floor((rx1 - x0g) / p + 1e-9)))
        r_hi = min(H - S, int(math.floor((ry1 - y0g) / p + 1e-9)))
    if c_hi - c_lo < win or r_hi - r_lo < win:
        raise UserFixableError(f"the region ({(c_hi - c_lo) * p:g} x {(r_hi - r_lo) * p:g} um inside the search "
                               f"margin) is smaller than one --window of {window_um:g} um; use a larger ROI/--bbox "
                               "or a smaller --window")
    rows = []
    for r0 in range(r_lo, r_hi - win + 1, step):
        for c0 in range(c_lo, c_hi - win + 1, step):
            x0, y0 = x0g + c0 * p, y0g + r0 * p
            row = {"window": len(rows), "x0": round(x0, 3), "y0": round(y0, 3), "x1": round(x0 + win * p, 3),
                   "y1": round(y0 + win * p, 3), "x_um": round(x0 + win * p / 2, 3), "y_um": round(y0 + win * p / 2, 3),
                   "n_molecules": float(D[r0:r0 + win, c0:c0 + win].sum()), "dx_um": np.nan, "dy_um": np.nan,
                   "corr": np.nan, "used": False, "note": ""}
            m = ncc_map(Ds[r0:r0 + win, c0:c0 + win], Is[r0 - S:r0 + win + S, c0 - S:c0 + win + S])
            if m is None or not m.any():
                row["note"] = "no transcripts" if m is None else "flat image"
                rows.append(row)
                continue
            r, c = np.unravel_index(int(np.argmax(m)), m.shape)
            dr = _parabola(m[r - 1, c], m[r, c], m[r + 1, c]) if 0 < r < m.shape[0] - 1 else 0.0
            dc = _parabola(m[r, c - 1], m[r, c], m[r, c + 1]) if 0 < c < m.shape[1] - 1 else 0.0
            edge = r in (0, m.shape[0] - 1) or c in (0, m.shape[1] - 1)
            corr = float(m[r, c])
            row.update(dx_um=round((c + dc - S) * p, 4), dy_um=round((r + dr - S) * p, 4), corr=round(corr, 4),
                       used=bool(corr >= float(min_corr) and not edge),
                       note="peak at the edge of the search range" if edge else
                       ("" if corr >= float(min_corr) else f"corr below {float(min_corr):g}"))
            rows.append(row)
    df = pd.DataFrame(rows, columns=REGISTER_COLUMNS)
    return df, register_fit(df)


def register_fit(rows, warn_um=REGISTER_WARN_UM):
    """Fit of the used windows: dx and dy linear in (x, y) with >= 3 windows (`linear`), their means with 1-2
    (`constant`), none without. Returns {model, n_windows, n_used, dx {a, b_x, c_y}, dy {..}, affine (2x3, µm of
    the transcripts -> µm of the image), max_residual_um, median_abs_offset_um (median of |(dx, dy)|), warning}."""
    u = rows[rows["used"].astype(bool)] if len(rows) else rows
    n = len(u)
    out = {"n_windows": int(len(rows)), "n_used": int(n), "model": "none", "warn_um": float(warn_um)}
    if n == 0:
        out["warning"] = ("no window correlated well enough to measure an offset (low-texture region, wrong "
                          "raster or no tissue); the registration is not measured")
        return out
    x, y = u["x_um"].to_numpy(float), u["y_um"].to_numpy(float)
    X = np.c_[np.ones(n), x, y] if n >= 3 else np.ones((n, 1))
    coef, res = {}, {}
    for k in ("dx", "dy"):
        v = u[f"{k}_um"].to_numpy(float)
        b = np.linalg.lstsq(X, v, rcond=None)[0]
        b = np.r_[b, 0.0, 0.0][:3]
        coef[k] = {"a": round(float(b[0]), 6), "b_x": round(float(b[1]), 9), "c_y": round(float(b[2]), 9)}
        res[k] = round(float(np.abs(v - (X @ b[:X.shape[1]])).max()), 4)
    mag = np.hypot(u["dx_um"].to_numpy(float), u["dy_um"].to_numpy(float))
    med = float(np.median(mag))
    out.update(model="linear" if n >= 3 else "constant", dx=coef["dx"], dy=coef["dy"],
               affine=[[round(1 + coef["dx"]["b_x"], 9), coef["dx"]["c_y"], coef["dx"]["a"]],
                       [coef["dy"]["b_x"], round(1 + coef["dy"]["c_y"], 9), coef["dy"]["a"]]],
               affine_maps="transcript µm (x, y, 1) -> image µm",
               max_residual_um=res, median_abs_offset_um=round(med, 4),
               median_dx_um=round(float(np.median(u["dx_um"])), 4), median_dy_um=round(float(np.median(u["dy_um"])), 4))
    if med > warn_um:
        out["warning"] = (f"median |offset| {med:.2f} um exceeds {warn_um:g} um: the raster does not sit on the "
                          "transcripts; do not read factor maps against it without correcting the offset")
    return out


# ---------------------------------------------------------------- polygon masks (`draw --mask-roi`)

def polygon_mask(geom, to_px, width, height):
    """Boolean (height, width) mask of the pixels whose CENTRE lies inside a shapely Polygon / MultiPolygon.
    to_px(x, y) maps the polygon's coordinates (µm) to continuous pixel coordinates (u right, v down; pixel
    (c, r) covers [c, c+1) x [r, r+1), centre (c+0.5, r+0.5)): a draw Frame for a raw image, an orient.Placement
    for an oriented one (flip, rotation), so the same polygon masks every orientation of one map.
    Scan lines with the even-odd rule (holes are honoured): every polygon edge that passes a row of pixel centres
    toggles the pixels to its right; one pass over the edges, then one running parity per row. Parts of a
    MultiPolygon must not overlap (take their union first)."""
    W, H = int(width), int(height)
    toggles = np.zeros((H, W + 1), dtype=np.uint8)
    polys = [geom] if geom.geom_type == "Polygon" else list(getattr(geom, "geoms", []))
    for poly in polys:
        if poly.geom_type != "Polygon" or poly.is_empty:
            continue
        for ring in [poly.exterior, *poly.interiors]:
            xy = np.asarray(ring.coords, dtype=float)
            u, v = to_px(xy[:, 0], xy[:, 1])
            u, v = np.asarray(u, dtype=float), np.asarray(v, dtype=float)
            u0, v0, u1, v1 = u[:-1], v[:-1], u[1:], v[1:]
            # rows r whose centre r + 0.5 lies in [min(v0, v1), max(v0, v1)): half open, so a vertex on a row of
            # centres is counted for one of its two edges only
            r0 = np.clip(np.ceil(np.minimum(v0, v1) - 0.5), 0, H).astype(np.int64)
            r1 = np.clip(np.ceil(np.maximum(v0, v1) - 0.5), 0, H).astype(np.int64)
            n = np.maximum(r1 - r0, 0)
            if not n.sum():
                continue
            e = np.repeat(np.arange(len(n)), n)
            r = r0[e] + (np.arange(int(n.sum())) - np.repeat(np.cumsum(n) - n, n))
            x = u0[e] + (r + 0.5 - v0[e]) * (u1[e] - u0[e]) / (v1[e] - v0[e])
            c = np.clip(np.ceil(x - 0.5), 0, W).astype(np.int64)      # first column whose centre is at or past x
            np.add.at(toggles, (r, c), 1)
    return (np.cumsum(toggles[:, :W], axis=1, dtype=np.uint8) & 1).astype(bool)


GROW_BAND_PIXELS = 1 << 22      # pixels measured at a time by grow_disks (about 150 MB of working memory)


def grow_disks(seed, radius_px):
    """Boolean mask of the pixels whose centre lies within radius_px + 0.5 pixels (Euclidean, centre to centre) of
    a True pixel of `seed` (`draw factors --grow`): every seed pixel, a square of one pixel, grows by radius_px
    on every side into a round disk of diameter 2 radius_px + 1 pixels (the half pixel is the seed's own half
    width; without it a whole-pixel radius leaves a one-pixel spike on each axis). radius 0 = the seed itself.
    Exact (scipy's Euclidean distance transform), whatever the radius. The distances are measured in bands of
    rows of about GROW_BAND_PIXELS pixels (each with the rows within reach above and below it), and only in the
    columns within reach of a seed, so the memory stays small on a map of hundreds of megapixels."""
    from scipy import ndimage
    seed = np.asarray(seed, dtype=bool)
    if not seed.any() or radius_px <= 0:
        return seed.copy()
    r = int(math.ceil(radius_px)) + 2                 # no seed further than this reaches a pixel
    H, W = seed.shape
    has = seed.any(axis=1)
    cols = np.flatnonzero(seed.any(axis=0))
    c0, c1 = max(cols[0] - r, 0), min(cols[-1] + r + 1, W)
    out = np.zeros_like(seed)
    step = max(GROW_BAND_PIXELS // max(c1 - c0, 1), 2 * r, 1)
    for a in range(0, H, step):
        b = min(a + step, H)
        lo, hi = max(a - r, 0), min(b + r, H)
        if not has[lo:hi].any():
            continue
        near = ndimage.distance_transform_edt(~seed[lo:hi, c0:c1]) <= float(radius_px) + 0.5 + 1e-9
        out[a:b, c0:c1] = near[a - lo:b - lo]
    return out


# ---------------------------------------------------------------- per-pixel majority label
# (`draw factors --pixel-mode majority`). punkst draw-pixel-factors has no such mode without smoothing: with
# --top-only it colours each molecule by its own top label and averages the colours of a pixel, and its exact
# per-pixel count exists only together with --island-smooth (docs/upstream/punkst-pixel-majority.md is the
# request to add it there). Until then the count is done here.

MAJORITY_CHUNK = 4_000_000      # molecules per chunk: bounds the temporaries, whatever the size of the table
LABEL_SPAN = 1 << 16            # labels are 0 .. 65535 in the (pixel, label) key
P_UNIT = 1_000_000              # probabilities are summed as whole millionths: an exact sum, whatever the order


class MajorityRaster:
    """Counts, per pixel of a W x H grid and per label, the molecules and their summed probability, fed in chunks
    (`add`), so that a whole Sample (10^8 molecules and more) is never held at once: the memory is one chunk plus
    about 20 bytes per (pixel, label) pair seen (a few times that while new pairs are merged in). `labels()` then
    gives each pixel the most frequent label; ties go to the label with the higher summed probability, then to
    the smaller label. Each probability is rounded to 6 decimals and summed as an integer, so the result does not
    depend on the order of the molecules or on the chunks (a floating-point sum would: 0.1 + 0.2 + 0.3 differs
    from 0.3 + 0.2 + 0.1 in its last bit, which would decide a tie). Pixel of a molecule: column floor((x - xmin) / scale), row floor((y - ymin) / scale)
    (row 0 = ymin, as punkst). Molecules without a label (k < 0) and molecules outside the grid are not counted."""

    def __init__(self, xmin, ymin, scale, width, height):
        self.xmin, self.ymin, self.scale = float(xmin), float(ymin), float(scale)
        self.width, self.height = int(width), int(height)
        # the (pixel, label) pairs seen so far: sorted unique keys pixel * LABEL_SPAN + label, molecules, summed P
        self._key = np.zeros(0, dtype=np.int64)
        self._n = np.zeros(0, dtype=np.int32)
        self._p = np.zeros(0, dtype=np.int64)         # summed probability, in 1 / P_UNIT
        self._new = []              # pairs not yet in _key: [(key, n, p)], merged in when they pile up
        self.n_seen = 0             # molecules given to add()
        self.n_counted = 0          # labelled molecules inside the grid

    @staticmethod
    def _reduce(key, n, p):
        """Sorted unique keys with their summed n and p."""
        if not len(key):
            return key.astype(np.int64), n.astype(np.int32), p.astype(np.int64)
        order = np.argsort(key, kind="stable")
        ks = key[order]
        start = np.r_[0, np.flatnonzero(ks[1:] != ks[:-1]) + 1]
        return ks[start], np.add.reduceat(n[order], start).astype(np.int32), np.add.reduceat(p[order], start)

    def _merge(self):
        if not self._new:
            return
        key, n, p = self._reduce(*(np.concatenate([q[i] for q in self._new]) for i in range(3)))
        self._new = []
        pos = np.searchsorted(self._key, key)       # none of these keys is in _key: insert, keeping the order
        self._key, self._n, self._p = (np.insert(self._key, pos, key), np.insert(self._n, pos, n),
                                       np.insert(self._p, pos, p))

    def add(self, x, y, k, p=None):
        """One chunk of molecules: positions (µm), top label and its probability (None = 0 for all)."""
        x, y = np.asarray(x, dtype=np.float64), np.asarray(y, dtype=np.float64)
        k = np.asarray(k)
        if k.dtype.kind == "f":
            k = np.where(np.isfinite(k), k, -1)
        k = k.astype(np.int64)
        self.n_seen += len(k)
        if len(k) and int(k.max()) >= LABEL_SPAN:
            raise UserFixableError(f"label {int(k.max())} is too large for the per-pixel majority count "
                                   f"(labels must be below {LABEL_SPAN})")
        c = np.floor((x - self.xmin) / self.scale)
        r = np.floor((y - self.ymin) / self.scale)
        ok = (k >= 0) & (c >= 0) & (c < self.width) & (r >= 0) & (r < self.height)
        if not ok.any():
            return
        key = (r[ok].astype(np.int64) * self.width + c[ok].astype(np.int64)) * LABEL_SPAN + k[ok]
        pp = (np.zeros(len(key), dtype=np.int64) if p is None else
              np.rint(np.clip(np.nan_to_num(np.asarray(p, dtype=np.float64)[ok], posinf=0.0, neginf=0.0), 0, 1e6)
                      * P_UNIT).astype(np.int64))
        self.n_counted += len(key)
        key, n, pp = self._reduce(key, np.ones(len(key), dtype=np.int32), pp)
        if len(self._key):                          # pairs seen before: add in place
            at = np.minimum(np.searchsorted(self._key, key), len(self._key) - 1)
            hit = self._key[at] == key
            self._n[at[hit]] += n[hit]
            self._p[at[hit]] += pp[hit]
            key, n, pp = key[~hit], n[~hit], pp[~hit]
        if len(key):
            self._new.append((key, n, pp))
        if sum(len(q[0]) for q in self._new) > max(len(self._key) // 4, MAJORITY_CHUNK):
            self._merge()

    def counts(self, k):
        """(height, width) int32: the molecules of label k in each pixel, whichever label wins the pixel."""
        self._merge()
        out = np.zeros(self.width * self.height, dtype=np.int32)
        sel = (self._key % LABEL_SPAN) == int(k)
        out[self._key[sel] // LABEL_SPAN] = self._n[sel]
        return out.reshape(self.height, self.width)

    def labels(self):
        """(label, stats): label = (height, width) int32, -1 where no labelled molecule fell; stats = counts of
        the pixels with a label, with more than one label, and with a tie in the molecule count (decided by the
        summed probability, then by the smaller label)."""
        self._merge()
        out = np.full(self.width * self.height, -1, dtype=np.int32)
        stats = {"n_pixels_labeled": 0, "n_pixels_mixed": 0, "n_pixels_tied": 0}
        if not len(self._key):
            return out.reshape(self.height, self.width), stats
        pix = self._key // LABEL_SPAN
        seg = np.r_[0, np.flatnonzero(pix[1:] != pix[:-1]) + 1]     # one run per pixel, labels ascending
        size = np.diff(np.r_[seg, len(pix)])
        sid = np.repeat(np.arange(len(seg)), size)
        most = self._n == np.maximum.reduceat(self._n, seg)[sid]    # the labels with the most molecules
        ptie = np.where(most, self._p, -1)
        best = most & (ptie == np.maximum.reduceat(ptie, seg)[sid])   # among them, the highest summed P
        cand = np.flatnonzero(best)
        first = cand[np.r_[True, sid[cand[1:]] != sid[cand[:-1]]]]    # among those, the smallest label
        out[pix[first]] = (self._key[first] % LABEL_SPAN).astype(np.int32)
        stats = {"n_pixels_labeled": int(len(seg)), "n_pixels_mixed": int((size > 1).sum()),
                 "n_pixels_tied": int((np.add.reduceat(most.astype(np.int32), seg) > 1).sum())}
        return out.reshape(self.height, self.width), stats
