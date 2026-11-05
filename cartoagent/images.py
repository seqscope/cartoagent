"""Compact raster images for a Runbook's Summary and for embedding in its HTML report.

Plots and maps are written as PNG. Lossless WebP keeps every pixel and is usually 40-60% smaller, so large PNGs
are stored (`report image`) and embedded (`report build`) as lossless WebP. Lossy WebP (quality 90) and then
downscaling are used only when an image is still over the byte limit.
"""

import io
import logging
from pathlib import Path

log = logging.getLogger("cartoagent")

WEBP_MIN_BYTES = 100_000     # PNGs smaller than this are kept as they are
LOSSY_QUALITY = 90
WEBP_MAX_PX = 16383          # WebP cannot encode a side longer than this


def _encode(img, fmt, **kw):
    buf = io.BytesIO()
    img.save(buf, format=fmt, **kw)
    return buf.getvalue()


def _high_depth(mode):
    """True for 16/32-bit integer and float modes (I;16*, I, F): 8-bit encoders would clip them."""
    return mode.startswith("I") or mode == "F"


def _to_8bit(im):
    """An I;16 / I / F image as 8-bit L, scaled so that its maximum becomes 255 (negatives clip to 0)."""
    import numpy as np
    from PIL import Image

    a = np.asarray(im, dtype=np.float64)
    if a.ndim == 3:                       # some plugins give (h, w, 1)
        a = a[..., 0]
    a = np.nan_to_num(a, nan=0.0, posinf=0.0, neginf=0.0)
    mx = a.max() if a.size else 0.0
    a = a * (255.0 / mx) if mx > 0 else np.zeros_like(a)
    return Image.fromarray(np.clip(np.rint(a), 0, 255).astype(np.uint8), "L")


def _normalize(im):
    """RGB / RGBA / L copy of an opened image; alpha dropped when it is fully opaque. 16/32-bit and float
    images are scaled to 8 bit (maximum -> 255); a 'transparency' colour of a P / RGB / L image becomes alpha."""
    if _high_depth(im.mode):
        src = _to_8bit(im)
    elif im.mode in ("P", "LA", "PA") or "transparency" in im.info and im.mode in ("RGB", "L", "1"):
        src = im.convert("RGBA")
    else:
        src = im
    if src.mode not in ("RGB", "RGBA", "L"):
        src = src.convert("RGBA")
    if src.mode == "RGBA" and src.getextrema()[3][0] == 255:
        src = src.convert("RGB")
    return src


def compact(path, fmt="auto", max_px=None, max_bytes=None, min_bytes=WEBP_MIN_BYTES):
    """Encode the image at `path` compactly. Returns (bytes, mime, info).

    fmt: "webp" (lossless WebP), "png", or "auto" (the original bytes, or lossless WebP when the file is a
    PNG/GIF of at least `min_bytes` bytes and WebP is smaller). max_px: scale the long side down to max_px,
    but only when that makes the encoding smaller (downscaling blurs a map, and lossless WebP of a blurred
    map can be several times larger). max_bytes: a result still over it falls back to lossy WebP (quality 90),
    then to smaller sizes ("png": to smaller lossless PNGs). WebP cannot hold a side over WEBP_MAX_PX
    (16383 px): such a candidate is skipped ("auto" keeps the file or a PNG instead; "webp" is scaled down
    to fit). A PNG source with fmt "png" is kept as it is or re-encoded as an optimized PNG, whichever is
    smaller. info: orig_size, orig_bytes, size, bytes, format, resized, lossy."""
    from PIL import Image

    path = Path(path)
    raw = path.read_bytes()
    ext = path.suffix.lower()
    orig_mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
                 ".webp": "image/webp"}.get(ext)
    with Image.open(path) as im:
        im.load()
        w, h = im.size
        png_to_png = fmt == "png" and orig_mime == "image/png"
        keep_raw = orig_mime is not None and (
            fmt == "auto" and (len(raw) < min_bytes or orig_mime in ("image/webp", "image/jpeg"))
            or png_to_png and _high_depth(im.mode)       # an 8-bit re-encoding would lose precision
            or fmt == "webp" and orig_mime == "image/webp")
        raw_cand = keep_raw or png_to_png or fmt == "auto" and orig_mime == "image/png"
        webp_fit = min(1.0, WEBP_MAX_PX / max(w, h))     # largest scale WebP can encode
        info = {"orig_size": [w, h], "orig_bytes": len(raw), "resized": False, "lossy": False}
        src = None

        def encode(scale, lossy=False):
            """(bytes, mime, (w, h)) of the smallest lossless candidate at `scale` (lossy WebP if asked), or
            None when there is none (only WebP was possible and the image is too large for WebP)."""
            nonlocal src
            nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
            webp_ok = max(nw, nh) <= WEBP_MAX_PX
            if (nw, nh) == (w, h) and not lossy and raw_cand:
                if keep_raw:
                    return raw, orig_mime, (w, h)
                cands = [(raw, orig_mime)]               # the file as it is (WebP is not always smaller)
            else:
                cands = []
            if lossy and not webp_ok:
                return None
            use_png = fmt == "png" or fmt == "auto" and not webp_ok and not cands
            if not (use_png or webp_ok):
                return min(cands, key=lambda c: len(c[0])) + ((nw, nh),) if cands else None
            if src is None:
                src = _normalize(im)
            img = src.resize((nw, nh), Image.LANCZOS) if (nw, nh) != (w, h) else src
            if lossy:
                return _encode(img, "WEBP", quality=LOSSY_QUALITY, method=6), "image/webp", (nw, nh)
            if use_png:
                cands.append((_encode(img, "PNG", optimize=True), "image/png"))
            else:
                cands.append((_encode(img, "WEBP", lossless=True, method=6), "image/webp"))
            data, mime = min(cands, key=lambda c: len(c[0]))
            return data, mime, (nw, nh)

        scale = min(1.0, max_px / max(w, h)) if max_px else 1.0
        best = encode(scale) if scale < 1.0 else None    # the max_px candidate first: it may be the only one
        full = encode(1.0)
        if full is not None and (best is None or len(full[0]) <= len(best[0])):
            best, scale = full, 1.0
        if best is None:                                 # WebP only, and too large for it: scale down to fit
            scale = min(scale, webp_fit)
            best = encode(scale)
        data, mime, size = best
        lossy = False
        if max_bytes is not None and len(data) > max_bytes and fmt != "png":
            scale = min(scale, webp_fit)
            for _ in range(12):
                data, mime, size = encode(scale, lossy=True)
                lossy = True
                if len(data) <= max_bytes or scale < 0.05:
                    break
                scale *= 0.75
        elif max_bytes is not None and len(data) > max_bytes:      # png: shrink losslessly
            for _ in range(12):
                scale *= 0.75
                data, mime, size = encode(scale)
                if len(data) <= max_bytes or scale < 0.05:
                    break
        info.update(size=list(size), bytes=len(data), format=mime, resized=tuple(size) != (w, h), lossy=lossy)
        return data, mime, info


def write_compact(src, dest, max_bytes=None):
    """Write image `src` to `dest` in the format of dest's extension (.webp: lossless WebP; .png: the PNG as
    it is or an optimized PNG, whichever is smaller). Over max_bytes, a .webp becomes lossy WebP and then
    smaller, a .png is downscaled (still lossless); a .webp is also downscaled to fit WebP's 16383 px limit.
    Returns the info dict of `compact` (orig_size, size and resized say whether it was downscaled) + dest."""
    dest = Path(dest)
    ext = dest.suffix.lower()
    if ext not in (".webp", ".png"):
        raise ValueError(f"{dest}: the destination must end in .webp or .png")
    data, mime, info = compact(src, fmt=ext[1:], max_bytes=max_bytes)
    if info["resized"]:
        log.warning("%s: downscaled from %dx%d to %dx%d px", dest, *info["orig_size"], *info["size"])
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(dest)
    info["dest"] = str(dest)
    return info
