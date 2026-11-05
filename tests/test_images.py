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


def test_compact_small_png_kept(tmp_path):
    p = tmp_path / "s.png"
    Image.new("RGB", (20, 10)).save(p)
    data, mime, info = compact(p, fmt="auto")
    assert mime == "image/png" and data == p.read_bytes() and not info["resized"]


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


def test_write_compact_rejects_other_extensions(tmp_path):
    p = _noisy_png(tmp_path / "x.png")
    with pytest.raises(ValueError):
        write_compact(p, tmp_path / "x.jpg")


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


def test_compact_wider_than_webp_limit_without_max_px(tmp_path):
    p = _wide_png(tmp_path / "wide.png")
    data, mime, info = compact(p, fmt="auto", min_bytes=0)   # no WebP possible: the PNG as it is
    assert mime == "image/png" and data == p.read_bytes() and not info["resized"]
    info = write_compact(p, tmp_path / "wide.webp")          # .webp: downscaled to fit, and reported
    assert info["resized"] and info["orig_size"] == [17000, 40] and max(info["size"]) <= 16383
    assert Image.open(tmp_path / "wide.webp").size == tuple(info["size"])
    info = write_compact(p, tmp_path / "wide.webp", max_bytes=1)   # lossy path also fits the limit
    assert info["lossy"] and max(info["size"]) <= 16383
    info = write_compact(p, tmp_path / "wide2.png")          # .png has no such limit
    assert not info["resized"] and Image.open(tmp_path / "wide2.png").size == (17000, 40)


def test_write_compact_png_reports_downscale(tmp_path):
    p = _noisy_png(tmp_path / "x.png")
    info = write_compact(p, tmp_path / "y.png", max_bytes=50_000)
    assert info["resized"] and info["orig_size"] == [900, 600] and info["size"][0] < 900
    assert Image.open(tmp_path / "y.png").size == tuple(info["size"]) and not info["lossy"]


def test_write_compact_png_to_png_never_larger(tmp_path):
    p = tmp_path / "plain.png"
    Image.new("RGB", (400, 300), (5, 5, 5)).save(p, compress_level=0)     # an unoptimized PNG
    info = write_compact(p, tmp_path / "opt.png")
    assert info["format"] == "image/png" and info["bytes"] < p.stat().st_size
    assert np.array_equal(np.asarray(Image.open(tmp_path / "opt.png").convert("RGB")),
                          np.asarray(Image.open(p).convert("RGB")))


def test_compact_16bit_png_scaled_to_8bit(tmp_path):
    a = np.zeros((50, 60), np.uint16)
    a[:, 30:] = 4000                                         # well above 255: clipped to white before
    a[:25, :30] = 2000
    p = tmp_path / "d16.png"
    Image.fromarray(a).save(p)
    assert Image.open(p).mode.startswith("I")
    data, mime, info = compact(p, fmt="webp")
    back = np.asarray(Image.open(io.BytesIO(data)).convert("L"))
    assert back[0, 59] == 255 and back[0, 0] == 128 and back[49, 0] == 0
    info = write_compact(p, tmp_path / "d16_copy.png")       # .png: the 16-bit file kept as it is
    assert (tmp_path / "d16_copy.png").read_bytes() == p.read_bytes()


def test_compact_keeps_transparency_colour(tmp_path):
    a = np.full((40, 40, 3), 200, np.uint8)
    a[:10, :10] = 0
    p = tmp_path / "t.png"
    Image.fromarray(a).save(p, transparency=(0, 0, 0))
    assert "transparency" in Image.open(p).info
    data, mime, info = compact(p, fmt="webp")
    back = Image.open(io.BytesIO(data))
    assert back.mode == "RGBA"
    alpha = np.asarray(back)[..., 3]
    assert alpha[0, 0] == 0 and alpha[20, 20] == 255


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


def test_report_image_command_reports_resize(tmp_path, run_json):
    p = _noisy_png(tmp_path / "x.png")
    code, res = run_json("report", "image", "--max-mb", "0.05", str(p), str(tmp_path / "y.png"))
    assert code == 0, res
    img = res["result"]["images"][0]
    assert img["resized"] and img["orig_size"] == [900, 600] and img["size"][0] < 900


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
