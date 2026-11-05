"""Tests for cartoagent.raster: go-pmtiles 1.20 header fallback, auto zoom, raster kinds, backgrounds, threaded tile
fetch, and a real crop of a public DAPI raster over https (network).

A fake `pmtiles` (CARTOAGENT_PMTILES) that behaves like go-pmtiles 1.20 (no `show --header-json`) serves
solid-colour tiles, so most tests need no data.
"""

import os
import sys
import textwrap

import numpy as np
import pytest
from PIL import Image

from cartoagent import raster as R, tools
from cartoagent.errors import UserFixableError

DAPI = ("s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/"
        "xenium-human-kidney-igan-bull2024-20260516/dapi.pmtiles")

SHOW_120 = """pmtiles spec version: 3
tile type: Raster PNG
bounds: (long: 0.000000, lat: -0.000000) (long: 0.114770, lat: 0.089480)
min zoom: 10
max zoom: 19
center: (long: 0.057385, lat: 0.044740)
clustered: true
tile compression: 1
name hne.pmtiles
format png
"""


def test_parse_show_text_120():
    h = R.parse_show_text(SHOW_120)
    assert h["tile_type"] == "png" and h["minzoom"] == 10 and h["maxzoom"] == 19
    assert h["bounds"] == [0.0, -0.0, 0.11477, 0.08948]
    assert R.parse_show_text("tile type: Vector Protobuf (MVT)\n")["tile_type"] == "mvt"
    assert R.parse_show_text("tile type: Raster Jpeg\n")["tile_type"] == "jpeg"


def test_lonlat_um_and_um_per_px():
    x, y = R.lonlat_to_um(0.114770, 0.089480)
    assert abs(x - 12776.1) < 0.5 and abs(y - 9960.9) < 0.5
    assert abs(R.um_per_px(18) - 0.29858) < 1e-4 and abs(R.um_per_px(16, 256) - 2.3887) < 1e-3


@pytest.fixture
def fake_pmtiles(tmp_path, monkeypatch):
    """go-pmtiles 1.20 stand-in: `show` text (rejects --header-json), `tile` = a 512 px PNG of colour (X%250, Y%250, z)
    for tiles with X even, else 'Tile not found' (exit 0). Calls logged to calls.txt."""
    script = tmp_path / "pmtiles"
    script.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import io, sys
        from PIL import Image
        a = sys.argv[1:]
        open({str(tmp_path / 'calls.txt')!r}, "a").write(" ".join(a) + "\\n")
        if a[0] == "show":
            if "--header-json" in a:
                sys.stderr.write("Error: unknown flag --header-json\\n"); sys.exit(1)
            sys.stdout.write({SHOW_120!r}); sys.exit(0)
        if a[0] == "tile":
            z, X, Y = map(int, a[2:5])
            if X % 2:
                print("Tile not found"); sys.exit(0)
            buf = io.BytesIO(); Image.new("RGB", (512, 512), (X % 250, Y % 250, z)).save(buf, "PNG")
            sys.stdout.buffer.write(buf.getvalue()); sys.exit(0)
        sys.exit(2)
        """))
    script.chmod(0o755)
    monkeypatch.setenv("CARTOAGENT_PMTILES", str(script))
    monkeypatch.setattr(R, "_HEADER_CACHE", {})
    monkeypatch.setattr(R, "_TILE_PX", {})
    tools.configure()
    ref = tmp_path / "fake.pmtiles"
    ref.write_bytes(b"")
    return ref


def test_header_fallback_without_header_json(fake_pmtiles):
    h = R.header(fake_pmtiles)
    assert h["tile_type"] == "png" and (h["minzoom"], h["maxzoom"]) == (10, 19)
    assert h["header_source"] == "show (text)"
    assert abs(h["bounds_um"][2] - 12776.1) < 0.5 and abs(h["bounds_um"][3] - 9960.9) < 0.5


def test_auto_zoom(fake_pmtiles):
    assert R.tile_px(fake_pmtiles) == 512
    assert R.auto_zoom(fake_pmtiles, 0.5) == 18        # z18 0.299 <= 0.5 < z17 0.597
    assert R.auto_zoom(fake_pmtiles, 0.5972) == 17
    assert R.auto_zoom(fake_pmtiles, 0.1) == 19        # finer than max zoom: capped
    assert R.auto_zoom(fake_pmtiles, 1000) == 10       # coarser than min zoom: min zoom
    d = R.describe(fake_pmtiles)
    assert [z["zoom"] for z in d["zooms"]] == list(range(10, 20)) and d["tile_px"] == 512


def test_resample_threads_background_and_zoom(fake_pmtiles, tmp_path):
    """Tiles of odd X are missing -> background colour; tile colours land where the tile maths says; the
    result is the same with 1 and 8 threads; nearest (labels) defaults to max zoom."""
    tools.configure(threads=8)
    b = (5500, 2200, 5700, 2400)
    info = R.raster_resample(fake_pmtiles, b, (400, 400), tmp_path / "a.png", resample="nearest",
                             background=(255, 255, 255))
    assert info["zoom"] == 19 and info["zoom_mode"] == "max" and info["missing_tiles"] > 0
    a = np.asarray(Image.open(info["path"]))
    ts = 2 * R.R / 2 ** 19
    seen = set()
    for col in (0, 200, 399):
        X = int((b[0] + (col + 0.5) * 0.5 + R.R) // ts)
        Y = int((R.R - (b[1] + 0.25)) // ts)                    # row 0 = ymin
        want = (255, 255, 255) if X % 2 else (X % 250, Y % 250, 19)
        assert tuple(a[0, col]) == want, (col, X)
        seen.add(X % 2)
    assert seen == {0, 1}
    tools.configure(threads=1)
    one = R.raster_resample(fake_pmtiles, b, (400, 400), tmp_path / "b.png", zoom=19, resample="nearest",
                            background=(255, 255, 255))
    tools.configure()
    assert one["zoom_mode"] == "fixed"
    assert (np.asarray(Image.open(one["path"])) == a).all()


def test_label_raster_defaults_to_max_zoom(fake_pmtiles, tmp_path):
    b = (5500, 2200, 5700, 2400)
    lab = R.raster_resample(fake_pmtiles, b, (40, 40), tmp_path / "l.png", resample="nearest")
    assert (lab["zoom"], lab["zoom_mode"]) == (19, "max")
    img = R.raster_resample(fake_pmtiles, b, (40, 40), tmp_path / "c.png", resample="bilinear")
    assert (img["zoom"], img["zoom_mode"]) == (R.auto_zoom(fake_pmtiles, 5.0), "auto") and img["zoom"] < 19
    crop = R.raster_crop(fake_pmtiles, b, tmp_path / "crop.png", zoom=19)
    assert all(abs(s - 200 / R.um_per_px(19)) <= 1 for s in crop["size"])   # native px, each edge rounded


def test_remote_ref_is_passed_as_https(fake_pmtiles, tmp_path, monkeypatch):
    """s3:// references reach go-pmtiles as public https URLs (never downloaded whole); offline they are refused."""
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    with pytest.raises(UserFixableError, match="CARTOAGENT_OFFLINE"):
        R.header(DAPI)
    assert not (tmp_path / "calls.txt").exists()                        # the tool never ran
    monkeypatch.delenv("CARTOAGENT_OFFLINE")
    R.header(DAPI)
    calls = (tmp_path / "calls.txt").read_text()
    assert "https://cartostore.s3.amazonaws.com/data/" in calls and "s3://" not in calls
    with pytest.raises(UserFixableError):
        R.header(tmp_path / "missing.pmtiles")


def test_raster_kind_and_background():
    class DS:
        def basemap_names(self):
            return ["sge", "dapi", "hne", "topact_1um"]
    ds = DS()
    assert R.raster_kind(ds, "hne") == "continuous" and R.raster_kind(ds, "dapi") == "continuous"
    assert R.raster_kind(ds, "topact-1um") == "label" and R.raster_kind(ds, "t12-f48") == "label"
    assert R.default_background("hne", "continuous") == (255, 255, 255)
    assert R.default_background("dapi", "continuous") == (0, 0, 0)
    assert R.parse_color("white") == (255, 255, 255) and R.parse_color("#102030") == (16, 32, 48)
    assert R.parse_color("1,2,3") == (1, 2, 3)
    with pytest.raises(UserFixableError):
        R.parse_color("nope")


@pytest.mark.network
def test_dapi_crop_bull2024(tmp_path, monkeypatch):
    """A 100 x 100 µm DAPI crop read tile by tile from CartoStore with go-pmtiles over https."""
    if os.environ.get("CARTOAGENT_OFFLINE", "") not in ("", "0"):
        pytest.skip("CARTOAGENT_OFFLINE is set")
    if not tools.find_binary("pmtiles"):
        pytest.skip("go-pmtiles not installed")
    monkeypatch.setattr(R, "_HEADER_CACHE", {})
    monkeypatch.setattr(R, "_TILE_PX", {})
    tools.configure()
    try:
        h = R.header(DAPI)
    except UserFixableError as e:
        pytest.skip(f"CartoStore not reachable: {e}")
    assert h["tile_type"] == "png" and h["maxzoom"] >= 17
    info = R.raster_resample(DAPI, (900, 4000, 1000, 4100), (200, 200), tmp_path / "dapi.png", resample="lanczos")
    a = np.asarray(Image.open(info["path"]))
    assert a.shape[:2] == (200, 200) and info["missing_tiles"] == 0 and a.std() > 1
