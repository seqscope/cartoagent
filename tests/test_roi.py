"""Tests for cartoagent.roi: the CartoScope wrapper, shapes, hashing, punkst ring safety and auto-detection.
The tool-acceptance test reads a public CartoStore genes PMTiles with punkst (network)."""

import json
import math
import os
import subprocess

import numpy as np
import pandas as pd
import pytest
import shapely

from cartoagent import roi as R, tools
from cartoagent.errors import UserFixableError

BIN50 = ("s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/"
         "xenium-human-kidney-igan-bull2024-20260516/genes_bin50.pmtiles")


def test_roundtrip_cartoscope(tmp_path):
    r = R.Roi("glom", R.circle(950.123456, 4050.5, 60), {"color": "#FF0000", "catalogId": "cat"})
    p = R.write_roi(tmp_path / "glom.geojson", r, r.name, r.color, "cat", extra="x")
    doc = json.loads(p.read_text())
    assert doc["catalogId"] == "cat" and doc["title"] == "glom" and doc["geometry"]["properties"] == {"extra": "x"}
    assert doc["geometry"]["geometry"]["type"] == "MultiPolygon"
    r2 = R.load_roi(p)
    assert (r2.name, r2.color, r2.tool_ok) == ("glom", "#FF0000", True)
    assert r2.geom.symmetric_difference(r.geom).area < 0.05       # coords rounded to 1e-4 µm
    assert R.roi_hash(r2) == R.roi_hash(r)
    assert R.tool_geojson(r2) == p                                 # a qualifying source file is reused


def test_shapes_and_hash():
    c = R.circle(100, 200, 50)
    assert c.area == pytest.approx(math.pi * 50 ** 2, rel=2e-3)
    assert R.circle(0, 0, 10, n=720).area == pytest.approx(math.pi * 100, rel=1e-4)
    assert R.fit_circle(c) == pytest.approx((100, 200, 50), rel=1e-3)
    assert R.fit_circle(c, method="mec") == pytest.approx((100, 200, 50), abs=1e-6)
    pts = np.array([[0, 0], [10, 0], [10, 10], [0, 10], [5, 5]])
    assert R.fit_circle(pts, "mec") == pytest.approx((5, 5, math.sqrt(50)))
    assert R.fit_circle(pts)[2] == pytest.approx(math.sqrt(100 / math.pi))
    b = R.rect(0, 0, 10, 20)
    assert b.area == 200 and R.bounds([b, c], pad=1) == (-1, -1, 151, 251)
    # hash: independent of ring start/orientation and sub-0.005 µm noise; sensitive to real change
    rev = shapely.Polygon(list(b.exterior.coords)[::-1])
    assert R.roi_hash(b) == R.roi_hash(rev) == R.roi_hash(R.Roi("other", b))
    assert R.roi_hash(R.rect(0, 0, 10.001, 20)) == R.roi_hash(b)
    assert R.roi_hash(R.rect(0, 0, 10.1, 20)) != R.roi_hash(b)
    with pytest.raises(UserFixableError):
        R.rect(1, 0, 0, 1)
    assert R.parse_bbox("1,2,3,4") == (1, 2, 3, 4) and R.parse_bbox("") is None
    with pytest.raises(UserFixableError):
        R.parse_bbox("3,2,1,4")


def test_load_shapes(tmp_path):
    poly = R.rect(0, 0, 10, 10)
    gj = shapely.geometry.mapping(poly)
    (tmp_path / "bare.geojson").write_text(json.dumps(gj))
    (tmp_path / "feat.geojson").write_text(json.dumps({"type": "Feature", "properties": {"name": "A"}, "geometry": gj}))
    fc = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": "A"}, "geometry": gj},
        {"type": "Feature", "properties": {}, "geometry": shapely.geometry.mapping(R.rect(20, 0, 30, 10))},
        {"type": "Feature", "properties": {"name": "A"}, "geometry": shapely.geometry.mapping(R.rect(10, 0, 15, 10))},
    ]}
    (tmp_path / "fc.geojson").write_text(json.dumps(fc))
    bare = R.load_rois(tmp_path / "bare.geojson")
    assert [r.name for r in bare] == ["bare"] and not bare[0].tool_ok   # pmpoint rejects bare geometry
    feat = R.load_rois(tmp_path / "feat.geojson")
    assert feat[0].name == "A" and feat[0].tool_ok
    rois = R.load_rois(tmp_path / "fc.geojson")
    assert [r.name for r in rois] == ["A", "fc_2"]
    assert rois[0].area == pytest.approx(150)                        # same-name parts unioned
    assert not any(r.tool_ok for r in rois)                          # file = union of all ROIs
    p = R.tool_geojson(rois[1], tmp_path / "t")
    assert p.parent == tmp_path / "t" and R.load_roi(p).area == pytest.approx(100)
    out = R.write_roi_collection(tmp_path / "out.geojson", rois)
    assert [r.name for r in R.load_rois(out)] == ["A", "fc_2"]
    assert R.load_roi(tmp_path / "fc.geojson", name="fc_2").area == pytest.approx(100)
    with pytest.raises(UserFixableError):
        R.load_roi(tmp_path / "fc.geojson")
    with pytest.raises(UserFixableError):
        R.load_rois(tmp_path / "missing.geojson")


def test_holes_invalid_and_ops(tmp_path):
    ring = R.rect(0, 0, 10, 10)
    holed = ring.difference(R.rect(4, 4, 6, 6))
    (tmp_path / "h.geojson").write_text(json.dumps(
        {"type": "Feature", "properties": {}, "geometry": shapely.geometry.mapping(holed)}))
    r = R.load_roi(tmp_path / "h.geojson")
    assert R.has_holes(r.geom) and not r.tool_ok
    doc = json.loads(R.tool_geojson(r, tmp_path).read_text())
    assert len(doc["geometry"]["geometry"]["coordinates"][0]) == 1    # exterior ring only
    bowtie = {"type": "Polygon", "coordinates": [[[0, 0], [10, 10], [10, 0], [0, 10], [0, 0]]]}
    (tmp_path / "b.geojson").write_text(json.dumps(bowtie))
    b = R.load_roi(tmp_path / "b.geojson")
    assert b.geom.is_valid and b.area == pytest.approx(50) and not b.tool_ok
    assert R.union([R.rect(0, 0, 1, 1), R.rect(1, 0, 2, 1)]).area == pytest.approx(2)
    assert R.buffer(R.Roi("c", R.circle(0, 0, 10)), 5).name == "c_buf5"
    assert R.contains_xy(ring, [0, 5, 11], [5, 5, 5]).tolist() == [True, True, False]
    assert R.contains_xy(ring, [0], [5], boundary=False).tolist() == [False]


def _grid_blob():
    """A staircase ring on a 4 µm grid (like a detect blob): many vertices lie on the lines of non-adjacent
    edges, which punkst's Clipper check treats as self-intersections."""
    from shapely.geometry import box
    from shapely.ops import unary_union
    cells = [box(x, y, x + 4, y + 4) for x in range(1000, 1060, 4) for y in range(4400, 4460, 4)
             if (x - 1030) ** 2 + (y - 4430) ** 2 < 28 ** 2]
    return unary_union(cells).simplify(0.01)


def test_punkst_ring_check_and_nudge(tmp_path):
    g = _grid_blob()
    assert g.is_valid and not R.punkst_ok(g)
    assert R.punkst_ok(R.circle(1000, 4400, 50)) and R.punkst_ok(R.rect(0, 0, 10, 10))
    r = R.load_roi(R.write_roi(tmp_path / "blob.geojson", g, "blob"))
    assert R.punkst_ok(r.geom) and r.tool_ok
    assert r.geom.hausdorff_distance(g) < 0.5 and r.geom.symmetric_difference(g).area < 0.01 * g.area
    raw = tmp_path / "raw.geojson"   # a hand-written unsafe file is not reused by tool_geojson
    raw.write_text(json.dumps({"type": "Feature", "properties": {}, "geometry": shapely.geometry.mapping(g)}))
    rr = R.load_roi(raw)
    assert not rr.tool_ok and R.tool_geojson(rr, tmp_path) != raw


def test_detect_synthetic():
    """Two dense discs of target-factor molecules on a uniform background -> two circle ROIs at their centres."""
    rng = np.random.default_rng(0)
    bg = rng.uniform(0, 600, (60000, 2))
    discs = []
    for cx, cy in ((150, 150), (420, 380)):
        a, rr = rng.uniform(0, 2 * np.pi, 8000), 60 * np.sqrt(rng.uniform(0, 1, 8000))
        discs.append(np.c_[cx + rr * np.cos(a), cy + rr * np.sin(a)])
    xy = np.vstack([bg] + discs)
    k = np.r_[rng.integers(0, 3, len(bg)), np.full(16000, 5)]
    df = pd.DataFrame({"x": xy[:, 0], "y": xy[:, 1], "m_K1": k, "m_P1": 1.0})
    table, rois, maps, grid, par = R.detect(df, "m", [5], bounds=(0, 0, 600, 600))
    assert len(rois) == 2 and list(table["roi_id"]) == ["roi_01", "roi_02"]
    got = sorted(zip(table["cx"].round(), table["cy"].round()))
    assert got[0] == pytest.approx((150, 150), abs=5) and got[1] == pytest.approx((420, 380), abs=5)
    assert (table["radius"].between(50, 75)).all() and (table["score"] > 0.5).all()
    assert par["sigma"] == R.SHAPE_DEFAULTS["circle"]["sigma"] and grid.shape == (151, 151)
    blob_table, blobs, *_ = R.detect(df, "m", [5], shape="blob", bounds=(0, 0, 600, 600))
    assert len(blobs) == 2 and all(not R.has_holes(b.geom) for b in blobs)
    mm = pd.DataFrame({0: [9.0, 1.0, 0.0], 1: [1.0, 9.0, 5.0]}, index=["g1", "g2", "g3"])
    picked, tab = R.pick_factors(mm, ["g2", "g3", "missing"])
    assert picked == [1] and tab.loc[tab["K"] == 1, "votes"].item() == "g2,g3"


@pytest.mark.network
def test_punkst_accepts_nudged_blob(tmp_path):
    """punkst rejects the grid-traced ring as is and accepts the nudged copy written by tool_geojson."""
    if os.environ.get("CARTOAGENT_OFFLINE", "") not in ("", "0"):
        pytest.skip("CARTOAGENT_OFFLINE is set")
    punkst = tools.find_binary("punkst")
    if not punkst:
        pytest.skip("punkst not built")
    g = _grid_blob()
    raw = tmp_path / "raw.geojson"
    raw.write_text(json.dumps({"type": "Feature", "properties": {}, "geometry": shapely.geometry.mapping(g)}))

    def run(f, out):
        return subprocess.run([punkst, "export-pmtiles", "--in", BIN50, "--tile-size", "500",
                               "--extract-region-geojson", str(f), "--out", str(tmp_path / out)],
                              capture_output=True, text=True)
    good = run(R.tool_geojson(R.load_roi(raw), tmp_path), "ok")
    if good.returncode != 0 and "No valid Polygon" not in good.stderr:
        pytest.skip(f"punkst could not read CartoStore: {good.stderr.strip()[-200:]}")
    assert good.returncode == 0
    assert run(raw, "raw").returncode != 0
