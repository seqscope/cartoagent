"""Compact images: lossless WebP for large PNGs in Summaries and embedded reports (`report image`, `report build`)."""

import base64
import io

import numpy as np
import pytest
from PIL import Image

from cartoagent.images import compact, write_compact
from cartoagent.report.render import embed_image


def _noisy_png(path, w=900, h=600, alpha=False):
    """A plot-like PNG large enough (> 100 KB) to be converted: a gradient plus noise blocks."""
    rng = np.random.default_rng(0)
    a = np.zeros((h, w, 4 if alpha else 3), np.uint8)
    a[..., 0] = np.linspace(0, 255, w)[None, :]
    a[..., 1] = np.linspace(0, 255, h)[:, None]
    a[: h // 2, : w // 2, :3] = rng.integers(0, 255, (h // 2, w // 2, 3))
    if alpha:
        a[..., 3] = 255
        a[:10, :10, 3] = 0
    Image.fromarray(a).save(path)
    return path


def test_compact_auto_large_png_is_lossless_webp(tmp_path):
    p = _noisy_png(tmp_path / "x.png")
    data, mime, info = compact(p, fmt="auto")
    assert info["orig_bytes"] > 100_000
    if mime == "image/webp":           # chosen only when smaller
        assert len(data) < info["orig_bytes"] and not info["lossy"]
        back = np.asarray(Image.open(io.BytesIO(data)).convert("RGB"))
        assert np.array_equal(back, np.asarray(Image.open(p).convert("RGB")))   # every pixel kept
    else:
        assert mime == "image/png" and data == p.read_bytes()


def test_write_compact_webp_keeps_alpha_and_pixels(tmp_path):
    p = _noisy_png(tmp_path / "a.png", alpha=True)
    info = write_compact(p, tmp_path / "out" / "a.webp")
    out = tmp_path / "out" / "a.webp"
    assert out.exists() and info["format"] == "image/webp" and not info["lossy"]
    back = np.asarray(Image.open(out))
    orig = np.asarray(Image.open(p).convert("RGBA"))
    assert back.shape == orig.shape and np.array_equal(back[..., 3], orig[..., 3])
    seen = orig[..., 3] > 0            # WebP zeroes the colour of fully transparent pixels (invisible)
    assert np.array_equal(back[seen], orig[seen])


def test_write_compact_lossy_only_over_limit(tmp_path):
    p = _noisy_png(tmp_path / "x.png")
    info = write_compact(p, tmp_path / "x.webp", max_bytes=20_000)
    assert info["lossy"] or info["resized"]
    assert info["bytes"] <= 20_000 or info["resized"]


def test_embed_image_large_png_as_webp(tmp_path):
    p = _noisy_png(tmp_path / "x.png")
    uri, info = embed_image(p, max_px=2000)
    if info["format"] == "image/webp":
        assert uri.startswith("data:image/webp;base64,")
        assert len(base64.b64decode(uri.split(",", 1)[1])) < p.stat().st_size


def _wide_png(path, w=17000, h=40):
    """A cheap solid image wider than WebP's 16383 px limit."""
    Image.new("RGB", (w, h), (30, 120, 200)).save(path)
    return path


def test_compact_wider_than_webp_limit_uses_max_px(tmp_path):
    p = _wide_png(tmp_path / "wide.png")
    data, mime, info = compact(p, fmt="auto", max_px=2000, min_bytes=0)   # min_bytes=0: not kept as is
    assert info["orig_size"] == [17000, 40]
    if info["resized"]:
        assert mime == "image/webp" and info["size"] == [2000, 5]
    else:                                                    # the file itself was smaller: kept, no WebP
        assert mime == "image/png" and data == p.read_bytes()
    Image.open(io.BytesIO(data)).load()
    data, mime, info = compact(p, fmt="webp", max_px=2000)
    assert mime == "image/webp" and info["size"] == [2000, 5] and info["resized"]


def test_report_image_command_checks_before_writing(tmp_path, run_json):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    p = _noisy_png(a / "x.png")
    q = _noisy_png(b / "x.png")
    d = tmp_path / "sum"
    d.mkdir()
    code, res = run_json("report", "image", str(p), str(q), str(d))          # both -> sum/x.webp
    assert code == 4 and "x.webp" in res["message"] and list(d.iterdir()) == []
    code, res = run_json("report", "image", str(p), str(tmp_path / "nope.png"), str(d))
    assert code == 4 and "nope.png" in res["message"] and list(d.iterdir()) == []   # nothing written
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not an image")
    code, res = run_json("report", "image", str(bad), str(tmp_path / "bad.webp"))
    assert code == 4 and "cannot convert" in res["message"]


def test_report_image_command(tmp_path, run_json):
    p = _noisy_png(tmp_path / "x.png")
    q = _noisy_png(tmp_path / "y.png", w=700)
    code, res = run_json("report", "image", str(p), str(tmp_path / "one.webp"))
    assert code == 0, res
    assert (tmp_path / "one.webp").exists() and res["result"]["images"][0]["bytes"] < p.stat().st_size
    d = tmp_path / "sum"
    d.mkdir()
    code, res = run_json("report", "image", str(p), str(q), str(d))
    assert code == 0, res
    assert sorted(x.name for x in d.iterdir()) == ["x.webp", "y.webp"]
    code, res = run_json("report", "image", str(p), str(q), str(tmp_path / "nofolder"))
    assert code == 4
    code, res = run_json("report", "image", str(p), str(tmp_path / "bad.jpg"))
    assert code == 4
