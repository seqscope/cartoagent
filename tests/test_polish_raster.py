"""Regression tests for raster tile fetching: absent tiles vs transport/tool errors, retries with backoff, and
ToolFailure (never a silent black background) when tiles still fail after the retries.

Classification is tested against fake `tools.run` results that mimic go-pmtiles 1.31.2 (absent tile: exit 0 and
empty stdout; transport error: exit 1 with the log line on stdout) and 1.20 ("Tile not found", exit 0), and against
the real go-pmtiles on a local non-PMTiles file when it is installed. Stitching is tested with a fake fetcher.
"""

import io
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from cartoagent import raster as R, tools
from cartoagent.errors import ToolFailure


def _png(color=(10, 20, 30), px=256):
    buf = io.BytesIO()
    Image.new("RGB", (px, px), color).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(R, "TILE_BACKOFF", 0.0)
    monkeypatch.setattr(R, "_HEADER_CACHE", {})
    monkeypatch.setattr(R, "_TILE_PX", {})
    tools.configure()


def _fake_run(monkeypatch, returncode, out=b"", err=""):
    """tools.run stand-in that writes `out` into the stdout redirect file and returns a CompletedProcess."""
    def run(cmd, stdout=None, check=True, capture=False, cwd=None):
        Path(stdout).write_bytes(out)
        return subprocess.CompletedProcess(cmd, returncode, None, err)
    monkeypatch.setattr(R.tools, "run", run)


def test_absent_tile_is_none(monkeypatch, tmp_path):
    _fake_run(monkeypatch, 0, b"")                                  # go-pmtiles 1.31
    assert R._fetch_once("x.pmtiles", 17, 0, 0, tmp_path) is None
    _fake_run(monkeypatch, 0, b"Tile not found\n")                  # go-pmtiles 1.20
    assert R._fetch_once("x.pmtiles", 17, 0, 0, tmp_path) is None


def test_image_tile_is_returned(monkeypatch, tmp_path):
    png = _png()
    _fake_run(monkeypatch, 0, png)
    assert R._fetch_once("x.pmtiles", 17, 0, 0, tmp_path) == png
    assert R._is_image(b"\x00\x00\x00\x1cftypavif" + b"\x00" * 8)


def test_transport_error_is_tile_fetch_error(monkeypatch, tmp_path):
    msg = (b"2026/11/03 main.go:145: Failed to show tile, Failed to create range reader for a.pmtiles, "
           b"Get \"https://x.invalid/a.pmtiles\": dial tcp: lookup x.invalid: no such host\n")
    _fake_run(monkeypatch, 1, msg)                                  # error logged to stdout, stderr empty
    with pytest.raises(R.TileFetchError, match="no such host"):
        R._fetch_once("x.pmtiles", 17, 0, 0, tmp_path)
    _fake_run(monkeypatch, 1, b"", err="HTTP error: 503\n")
    with pytest.raises(R.TileFetchError, match="503"):
        R._fetch_once("x.pmtiles", 17, 0, 0, tmp_path)
    _fake_run(monkeypatch, 0, b"<html>Service Unavailable</html>")  # exit 0 but neither image nor absent
    with pytest.raises(R.TileFetchError, match="non-image"):
        R._fetch_once("x.pmtiles", 17, 0, 0, tmp_path)


def test_real_pmtiles_error_is_tile_fetch_error(tmp_path):
    """The installed go-pmtiles on a file that is not a PMTiles archive: exit 1, classified as an error."""
    if not tools.find_binary("pmtiles"):
        pytest.skip("go-pmtiles not installed")
    bad = tmp_path / "bad.pmtiles"
    bad.write_bytes(b"not a pmtiles archive")
    with pytest.raises(R.TileFetchError, match="exit 1") as ei:
        R._fetch(str(bad), 17, 0, 0, tmp_path, attempts=2)
    assert ei.value.attempts == 2


def test_fetch_retries_transient_errors(monkeypatch, tmp_path):
    calls = []

    def once(src, zoom, X, Y, td):
        calls.append((zoom, X, Y))
        if len(calls) < 3:
            raise R.TileFetchError("exit 1: HTTP error: 503")
        return b"ok"
    monkeypatch.setattr(R, "_fetch_once", once)
    assert R._fetch("x", 17, 1, 2, tmp_path) == b"ok" and len(calls) == 3


def test_fetch_does_not_retry_absent_tiles(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(R, "_fetch_once", lambda *a: calls.append(a) or None)
    assert R._fetch("x", 17, 1, 2, tmp_path) is None and len(calls) == 1


def test_fetch_gives_up_after_attempts(monkeypatch, tmp_path):
    calls = []

    def once(*a):
        calls.append(a)
        raise R.TileFetchError("exit 1: dial tcp: i/o timeout")
    monkeypatch.setattr(R, "_fetch_once", once)
    with pytest.raises(R.TileFetchError) as ei:
        R._fetch("x", 17, 1, 2, tmp_path)
    assert len(calls) == R.TILE_ATTEMPTS == ei.value.attempts == 3


@pytest.fixture
def fake_raster(tmp_path, monkeypatch):
    """A local raster ref with a fixed header; tiles come from the `tiles` dict {(X, Y): behaviour} where a
    behaviour is 'png', 'absent', 'fail' (always) or an int n (fails n times, then a PNG). Default: 'png'."""
    ref = tmp_path / "fake.pmtiles"
    ref.write_bytes(b"")
    monkeypatch.setattr(R, "_raster_header", lambda r: {"tile_type": "png", "minzoom": 17, "maxzoom": 17})
    state = {"tiles": {}, "calls": {}}

    def once(src, zoom, X, Y, td):
        n = state["calls"][(X, Y)] = state["calls"].get((X, Y), 0) + 1
        b = state["tiles"].get((X, Y), "png")
        if b == "absent":
            return None
        if b == "fail" or (isinstance(b, int) and n <= b):
            raise R.TileFetchError(f"pmtiles tile z{zoom}/{X}/{Y} exit 1: HTTP error: 503")
        return _png((X % 250, Y % 250, 0))
    monkeypatch.setattr(R, "_fetch_once", once)
    return ref, state


def _keys(bounds, zoom=17):
    ts = 2 * R.R / 2 ** zoom
    xs = range(int((bounds[0] + R.R) // ts), int((bounds[2] + R.R) // ts) + 1)
    ys = range(int((R.R - bounds[3]) // ts), int((R.R - bounds[1]) // ts) + 1)
    return [(X, Y) for X in xs for Y in ys]


BOUNDS = (100.0, 100.0, 700.0, 700.0)


def test_canvas_absent_and_transient_tiles(fake_raster):
    ref, state = fake_raster
    keys = _keys(BOUNDS)
    assert len(keys) >= 4
    state["tiles"] = {keys[0]: "absent", keys[1]: 2}             # 2 transient failures, then OK
    canvas, meta = R.raster_canvas(ref, BOUNDS)
    assert canvas is not None and meta["tiles"] == len(keys)
    assert meta["missing_tiles"] == 1 and meta["failed_tiles"] == 0
    assert state["calls"][keys[1]] == 3 and state["calls"][keys[0]] == 1


def test_canvas_persistent_failure_raises_tool_failure(fake_raster, tmp_path, caplog):
    ref, state = fake_raster
    keys = _keys(BOUNDS)
    state["tiles"] = {keys[0]: "fail", keys[2]: "fail", keys[1]: "absent"}
    out = tmp_path / "out.png"
    with pytest.raises(ToolFailure, match=rf"2/{len(keys)} raster tiles .* 3 attempts") as ei:
        R.raster_resample(ref, BOUNDS, (60, 60), out)
    assert ei.value.exit_code == 5 and "503" in str(ei.value)
    assert not out.exists()                                       # no black-background image written
    assert state["calls"][keys[0]] == 3 and "2/" in caplog.text


def test_tile_px_transport_error_raises(fake_raster, monkeypatch):
    ref, state = fake_raster
    monkeypatch.setattr(R, "_raster_header",
                        lambda r: {"tile_type": "png", "minzoom": 17, "maxzoom": 17, "bounds_um": list(BOUNDS)})
    state["tiles"] = {k: "fail" for k in _keys(BOUNDS)}
    with pytest.raises(ToolFailure, match="after 3 attempts"):
        R.tile_px(ref)
