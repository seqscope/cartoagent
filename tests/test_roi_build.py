"""`cartoagent roi from-cells | from-hex | pack | concordance` and cartoagent.roi_build, offline.

Ported checks: carto-ops tests/test_roi_convert.py and tests/test_xr_boundaries.py (minus the catalog-registry
mode, which cartoagent replaces by Dataset references) and tests/test_partition_payloads.py (its 8 checks), on the
carto-ops fixtures copied to tests/fixtures/carto_ops/roi/. Changes against carto-ops, pinned here: a hole in the
parent ROI now excludes the cells inside it (it was refused); --exclude without a distance exits 4 (no dataset
default); every file written reloads through roi.load_rois. Plus from-hex on a synthetic load_hexes frame and
concordance (majority, coverage, rename). No network, no external tool.
"""

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from shapely.geometry import Polygon

from cartoagent import roi as roimod, roi_build as RB
from cartoagent.errors import UserFixableError
from helpers.catalogs import make_single
from helpers.frames import fake_boundaries, fake_cells, fake_hexes, patch_loaders

FIX = Path(__file__).parent / "fixtures" / "carto_ops" / "roi"
POLY_TSV = FIX / "polygons.tsv"
XR_TSV = FIX / "xr_boundaries.tsv"
EXPECTED_FIELDS = {"catalogId", "expectedLoadingOption", "zoomLevel", "title", "color", "geometry"}


@pytest.fixture
def toy(tmp_path, monkeypatch):
    """A local single-sample Catalog (toy-single: model t12-f3, cell model seg) and an output folder."""
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    cat = make_single(tmp_path / "toy")
    out = tmp_path / "out"
    out.mkdir()
    return {"cat": str(cat), "out": out, "tmp": tmp_path}


def _ring(path):
    """The single ring of a written CartoScope ROI file: Feature -> MultiPolygon [[ring]]."""
    return json.loads(Path(path).read_text())["geometry"]["geometry"]["coordinates"][0][0]


def _fixture_vertices(cell_id):
    lines = POLY_TSV.read_text().splitlines()
    hdr = lines[0].split("\t")
    for line in lines[1:]:
        t = line.split("\t")
        if t[hdr.index("cell_id")] == cell_id:
            return json.loads(t[hdr.index("Vertices")])
    raise AssertionError(cell_id)


# ======================================================================== roi_convert checks (from-cells, table input)

def test_convert_roundtrip_fields_nesting_precision(run_json, toy):
    out = toy["out"] / "conv"
    code, p = run_json("roi", "from-cells", toy["cat"], "--boundaries", str(POLY_TSV), "--catalog-id", "test-catalog",
                       "--prefix", "roi_", "-o", str(out))
    assert code == 0, p
    assert p["result"]["counts"]["kept"] == 2
    files = sorted(f.name for f in toy["out"].glob("conv.roi_*.geojson"))
    assert files == ["conv.roi_cellA.geojson", "conv.roi_cellB.geojson"]
    roi = json.loads((toy["out"] / "conv.roi_cellA.geojson").read_text())
    assert set(roi) == EXPECTED_FIELDS
    assert roi["catalogId"] == "test-catalog" and roi["expectedLoadingOption"] == "all"
    assert roi["zoomLevel"] == 18                       # the toy Catalog states no zoom
    assert roi["title"] == "roi_cellA" and roi["color"] == "#BBBBBB"
    geom = roi["geometry"]
    assert geom["type"] == "Feature" and geom["geometry"]["type"] == "MultiPolygon"
    coords = geom["geometry"]["coordinates"]
    assert len(coords) == 1 and len(coords[0]) == 1, "MultiPolygon nesting must be [[ring]]"
    # coordinates pass through, rounded as roi.py writes them (1e-4 µm)
    expected = [[round(x, roimod.WRITE_DIGITS), round(y, roimod.WRITE_DIGITS)] for x, y in _fixture_vertices("cellA")]
    assert coords[0][0] == expected
    assert coords[0][0][0][0] == -8238310.1235
    for f in toy["out"].glob("conv.*.geojson"):          # every file reloads
        assert roimod.load_rois(f)


def test_roi_doc_shape():
    verts = [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 0.0]]
    doc = json.loads(json.dumps(roimod.roi_doc(Polygon(verts), "title1", "#FF0000", "cid", 3)))   # as written
    assert set(doc) == EXPECTED_FIELDS and doc["zoomLevel"] == 3
    assert doc["geometry"]["geometry"]["coordinates"] == [[verts]]


def test_ring_closure_short_skip_dedup_filecount(run_json, toy):
    out = toy["out"] / "edge"
    code, p = run_json("roi", "from-cells", toy["cat"], "--boundaries", str(FIX / "polygons_edge.tsv"),
                       "--prefix", "roi_", "-o", str(out))
    assert code == 0, p
    files = sorted(f.name for f in toy["out"].glob("edge.roi_*.geojson"))
    assert files == ["edge.roi_dupC.geojson", "edge.roi_openA.geojson"], \
        "empty and short rows (incl. the closed [A,B,A] row) are skipped, dupC written once"
    c = p["result"]["counts"]
    assert c["boundary_rows"] == 6 and c["skipped_short"] == 3 and c["duplicate_fragments"] == 1 and c["kept"] == 2
    ring = _ring(toy["out"] / "edge.roi_openA.geojson")
    assert len(ring) == 5 and ring[0] == ring[-1]
    assert sorted(map(tuple, ring[:-1])) == [(0.0, 0.0), (0.0, 10.0), (10.0, 0.0), (10.0, 10.0)]
    dup = _ring(toy["out"] / "edge.roi_dupC.geojson")
    assert {tuple(v) for v in dup} == {(40.0, 40.0), (60.0, 40.0), (60.0, 60.0), (40.0, 60.0)}, \
        "dedup kept the smaller fragment"


def test_zero_area_cell_skipped(run_json, toy):
    """A ring of 3+ distinct collinear vertices has no area: skipped and counted, not a crash after files exist."""
    tsv = toy["tmp"] / "collinear.tsv"
    tsv.write_text("cell_id\tVertices\n"
                   "a\t[[0, 0], [10, 0], [10, 10], [0, 10]]\n"
                   "b\t[[0, 0], [5, 0], [10, 0], [20, 0]]\n"
                   "c\t[[30, 0], [40, 0], [40, 10], [30, 10]]\n")
    df, stats = RB.read_boundaries(tsv)
    assert sorted(df["cell_id"]) == ["a", "c"] and stats["skipped_short"] == 1
    out = toy["out"] / "x"
    code, p = run_json("roi", "from-cells", toy["cat"], "--boundaries", str(tsv), "-o", str(out))
    assert code == 0, p
    assert p["result"]["counts"]["skipped_short"] == 1 and p["result"]["counts"]["kept"] == 2
    assert sorted(f.name for f in toy["out"].glob("x.XR_*.geojson")) == ["x.XR_a.geojson", "x.XR_c.geojson"]


def test_cell_refused_before_any_file_is_written(run_json, toy, monkeypatch):
    """When roi.tool_safe refuses one cell, the refusal comes before any file is written (the cell after a written
    one included)."""
    tsv = toy["tmp"] / "tiny.tsv"
    tsv.write_text("cell_id\tVertices\n"
                   "a\t[[0, 0], [10, 0], [10, 10], [0, 10]]\n"
                   "b\t[[50, 50], [60, 50], [60, 60], [50, 60]]\n")
    real = roimod.tool_safe

    def refuse_b(geom, label="roi"):
        if label == "XR_b":
            raise UserFixableError(f"ROI {label}: empty or zero-area geometry")
        return real(geom, label)

    monkeypatch.setattr(roimod, "tool_safe", refuse_b)
    out = toy["out"] / "tiny"
    code, p = run_json("roi", "from-cells", toy["cat"], "--boundaries", str(tsv), "-o", str(out))
    assert code == 4 and "XR_b" in p["message"] and "nothing written" in p["message"], p
    assert not list(toy["out"].glob("tiny*"))


def test_invalid_vertices_json(run_json, toy):
    code, p = run_json("roi", "from-cells", toy["cat"], "--boundaries", str(FIX / "polygons_bad.tsv"),
                       "-o", str(toy["out"] / "bad"))
    assert code == 4 and "line 2" in p["message"], p
    assert not list(toy["out"].glob("bad*"))


def test_malformed_vertex_shape(run_json, toy):
    bad = toy["tmp"] / "shape.tsv"
    bad.write_text("cell_id\tVertices\ncellX\t[1, 2, 3]\n")
    code, p = run_json("roi", "from-cells", toy["cat"], "--boundaries", str(bad), "-o", str(toy["out"] / "shape"))
    assert code == 4 and "line 2" in p["message"] and "cellX" in p["message"], p


def test_catalog_id_from_dataset_and_override(run_json, toy):
    code, p = run_json("roi", "from-cells", toy["cat"], "--boundaries", str(POLY_TSV), "-o", str(toy["out"] / "d"))
    assert code == 0, p
    assert json.loads((toy["out"] / "d.XR_cellB.geojson").read_text())["catalogId"] == "toy-single"
    code, p = run_json("roi", "from-cells", toy["cat"], "--boundaries", str(POLY_TSV), "--catalog-id", "cli-cat",
                       "-o", str(toy["out"] / "e"))
    assert json.loads((toy["out"] / "e.XR_cellB.geojson").read_text())["catalogId"] == "cli-cat"


# ======================================================================== xr_boundaries checks (library)

@pytest.fixture
def cells():
    df, stats = RB.read_boundaries(XR_TSV)
    return df


def _ids(df):
    return set(df["cell_id"])


def test_ring_auto_closure(cells):
    by = cells.set_index("cell_id")
    v = by.loc["open_ring", "vertices"]
    assert len(v) == 5 and v[0] == v[-1] == [0.0, 0.0]
    assert len(by.loc["closed_ring", "vertices"]) == 5, "an already closed ring is untouched"


def test_dedup_by_largest(cells):
    assert len(cells) == 4, "7 rows - 1 duplicate - 1 empty - 1 closed degenerate"
    dup = cells.set_index("cell_id").loc["dupcell"]
    assert dup["area"] == 400.0 and dup["vertices"][0] == [40.0, 40.0]


def test_empty_and_degenerate_skipped(cells):
    assert "empty_geom" not in _ids(cells) and "closed_degen" not in _ids(cells)


def test_malformed_vertices_raise(tmp_path):
    p = tmp_path / "b.tsv"
    p.write_text("X\tY\tcell_id\tVertices\ttopK\n1.0\t1.0\tbadcell\t[1, 2, 3]\tNA\n")
    with pytest.raises(ValueError, match="badcell"):
        RB.read_boundaries(p)
    with pytest.raises(UserFixableError):
        RB.read_boundaries(p)


def test_topk_parsing(cells):
    by = cells.set_index("cell_id")
    assert by.loc["open_ring", "K"] == 3
    assert by.loc["closed_ring", "K"] == -1, "topK NA means no cluster (K = -1)"
    assert by.loc["open_ring", "x"] == 5.0 and by.loc["near_cell", "y"] == 7.0, "the export's X/Y are the centroid"


def test_within_roi_feature_polygon(cells):
    kept = RB.filter_within(cells, roimod.load_roi(FIX / "parent_roi.geojson"))
    assert _ids(kept) == {"open_ring", "closed_ring", "near_cell"}


def test_within_roi_fc_multipolygon(cells):
    parent = roimod.union(roimod.load_rois(FIX / "parent_roi_multi.geojson"))
    assert _ids(RB.filter_within(cells, parent)) == {"open_ring", "closed_ring", "near_cell", "dupcell"}


def test_within_roi_unsupported_type():
    with pytest.raises(UserFixableError, match="Point"):
        roimod.load_rois(FIX / "parent_point.geojson")


def test_within_roi_hole_now_excludes(cells):
    # carto-ops refused a parent with a hole; cartoagent subtracts it: (5, 5) lies in the hole [4, 6]^2
    kept = RB.filter_within(cells, roimod.load_roi(FIX / "parent_roi_hole.geojson"))
    assert _ids(kept) == {"near_cell"}


def test_exclude_rois_thresholds(cells):
    existing = roimod.load_rois(FIX / "existing_rois.geojson")   # one square 0..10, centroid (5, 5)
    kept, n = RB.filter_exclude(cells, existing, 15.0)            # the carto-ops pup value, passed explicitly
    assert _ids(kept) == {"dupcell"} and n == 3
    kept, n = RB.filter_exclude(cells, existing, 2.0)             # near_cell (7, 7) is 2.83 away
    assert _ids(kept) == {"dupcell", "near_cell"} and n == 2
    with pytest.raises(UserFixableError):
        RB.filter_exclude(cells, existing, None)
    with pytest.raises(UserFixableError, match="no ROI"):
        RB.filter_exclude(cells, [], 5.0)


def test_cell_rois_properties(cells):
    rois = RB.cell_rois(cells, prefix="XR_", color="#123456")
    r = next(r for r in rois if r.name == "XR_open_ring")
    assert r.color == "#123456" and r.props["K"] == 3 and r.props["cell_id"] == "open_ring"
    assert r.props["centroid_x"] == 5.0 and r.props["area"] == 100.0
    doc = roimod.roi_doc(r.geom, r.name, r.color, "cat-x", 9)
    assert doc["zoomLevel"] == 9 and doc["title"] == "XR_open_ring" and doc["catalogId"] == "cat-x"
    assert doc["geometry"]["geometry"]["type"] == "MultiPolygon"


# ======================================================================== from-cells through the Catalog route

def _parent_file(tmp, name="parent", hole=None, box=(0, 0, 60, 40)):
    x0, y0, x1, y1 = box
    rings = [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]
    if hole:
        hx0, hy0, hx1, hy1 = hole
        rings.append([[hx0, hy0], [hx1, hy0], [hx1, hy1], [hx0, hy1], [hx0, hy0]])
    p = tmp / f"{name}.geojson"
    p.write_text(json.dumps({"type": "Feature", "properties": {"title": name},
                             "geometry": {"type": "Polygon", "coordinates": rings}}))
    return p


def test_from_cells_catalog_route_hole_and_reload(run_json, toy, monkeypatch):
    cells_df = fake_cells(n=60, K=2, bbox=(0, 0, 100, 50), seed=3, cell_model="seg")
    bnd = fake_boundaries(cells=cells_df, side=2.0, cell_model="seg")
    calls = patch_loaders(monkeypatch, boundaries=bnd)
    hole = (20, 10, 40, 30)
    parent = _parent_file(toy["tmp"], hole=hole)
    out = toy["out"] / "fc"
    code, p = run_json("roi", "from-cells", toy["cat"], "-r", str(parent), "--cell-model", "seg", "-o", str(out))
    assert code == 0, p
    assert calls["boundaries"] and calls["boundaries"][0]["cell_model"] == "seg"
    x, y = cells_df["x"].to_numpy(), cells_df["y"].to_numpy()
    in_box = (x >= 0) & (x <= 60) & (y >= 0) & (y <= 40)
    in_hole = (x > 20) & (x < 40) & (y > 10) & (y < 30)
    expect = set(cells_df.loc[in_box & ~in_hole, "cell_id"])
    assert in_hole.any(), "the fixture must put some cells in the hole"
    got = {r["cell_id"] for r in p["result"]["rois"]}
    assert got == expect, "cells in the parent's hole must be excluded"
    rois = roimod.load_rois(f"{out}.rois.geojson")
    assert {r.name for r in rois} == {f"XR_{c}" for c in expect}
    one = rois[0]
    assert {"cell_id", "K", "label", "area", "centroid_x", "centroid_y"} <= set(one.props)
    for c in list(expect)[:5]:
        r = roimod.load_roi(f"{out}.XR_{c}.geojson")
        assert r.name == f"XR_{c}" and abs(r.area - 4.0) < 1e-6
    tsv = pd.read_csv(f"{out}.cells.tsv", sep="\t", dtype={"cell_id": str})
    assert set(tsv["cell_id"]) == expect and list(tsv.columns) == ["cell_id", "roi", "K", "label", "x", "y", "area"]
    assert Path(f"{out}.rois.provenance.json").exists()


def test_from_cells_factors_bbox_and_max_rois(run_json, toy, monkeypatch):
    cells_df = fake_cells(n=80, K=3, bbox=(0, 0, 100, 50), seed=5, cell_model="seg")
    patch_loaders(monkeypatch, boundaries=fake_boundaries(cells=cells_df, side=2.0, cell_model="seg"))
    code, p = run_json("roi", "from-cells", toy["cat"], "--bbox", "0,0,100,50", "--cell-model", "seg",
                       "--factors", "1", "-o", str(toy["out"] / "k1"))
    assert code == 0, p
    assert {r["K"] for r in p["result"]["rois"]} == {1}
    assert p["result"]["counts"]["kept"] == int((cells_df["K"] == 1).sum())
    code, p = run_json("roi", "from-cells", toy["cat"], "--bbox", "0,0,100,50", "--cell-model", "seg",
                       "--max-rois", "3", "-o", str(toy["out"] / "many"))
    assert code == 4 and "--max-rois" in p["message"]
    assert not list(toy["out"].glob("many*"))


def test_from_cells_exclude_needs_distance(run_json, toy, monkeypatch):
    calls = patch_loaders(monkeypatch, boundaries=fake_boundaries(n=20, cell_model="seg"))
    parent = _parent_file(toy["tmp"])
    existing = str(FIX / "existing_rois.geojson")
    code, p = run_json("roi", "from-cells", toy["cat"], "-r", str(parent), "--cell-model", "seg",
                       "--exclude", existing, "-o", str(toy["out"] / "x"))
    assert code == 4 and "xr_boundaries.exclude_distance" in p["message"], p
    assert not calls["boundaries"], "the missing gate must stop the run before any boundary export"
    # the value from a Parameter file works, and is reported as a gate
    pf = toy["tmp"] / "params.yaml"
    pf.write_text("xr_boundaries:\n  exclude_distance:\n    value: 15\n    class: TUNED\n"
                  "    source: test value\n")
    code, p = run_json("roi", "from-cells", toy["cat"], "-r", str(parent), "--cell-model", "seg",
                       "--exclude", existing, "--params", str(pf), "-o", str(toy["out"] / "y"))
    assert code == 0, p
    gate = p["result"]["gates"][0]
    assert gate["key"] == "exclude_distance" and gate["origin"] == "params-file" and gate["value"] == 15
    code, p = run_json("roi", "from-cells", toy["cat"], "-r", str(parent), "--cell-model", "seg",
                       "--exclude-distance", "3", "-o", str(toy["out"] / "z"))
    assert code == 4 and "--exclude" in p["message"]


def test_from_cells_empty_result(run_json, toy, monkeypatch):
    """Nothing kept still writes its artifacts: an empty FeatureCollection, an empty cells table."""
    patch_loaders(monkeypatch, boundaries=fake_boundaries(n=10, bbox=(0, 0, 10, 10), cell_model="seg"))
    parent = _parent_file(toy["tmp"], box=(80, 30, 100, 50))
    out = toy["out"] / "none"
    code, p = run_json("roi", "from-cells", toy["cat"], "-r", str(parent), "--cell-model", "seg", "-o", str(out))
    assert code == 0, p
    assert json.loads(Path(f"{out}.rois.geojson").read_text()) == {"type": "FeatureCollection", "features": []}
    assert Path(f"{out}.cells.tsv").exists() and p["result"]["counts"]["kept"] == 0


def test_dry_run_writes_nothing(run_json, toy, monkeypatch):
    patch_loaders(monkeypatch, boundaries=fake_boundaries(n=10, cell_model="seg"),
                  hexes=fake_hexes(n=100, K=3, pitch=10.0))
    parent = _parent_file(toy["tmp"])
    code, p = run_json("--dry-run", "roi", "from-cells", toy["cat"], "-r", str(parent), "--cell-model", "seg",
                       "-o", str(toy["out"] / "dry"))
    assert code == 0 and p["result"]["dry_run"] is True
    code, p = run_json("--dry-run", "roi", "from-hex", toy["cat"], "-m", "t12-f3", "-o", str(toy["out"] / "dryh"))
    assert code == 0 and p["result"]["dry_run"] is True
    assert not list(toy["out"].iterdir())


# ======================================================================== from-hex

def _hex_lattice(nx=12, ny=10, pitch=10.0):
    x, y = [], []
    for r in range(ny):
        for c in range(nx):
            x.append(c * pitch + (r % 2) * pitch / 2.0)
            y.append(r * pitch * math.sqrt(3) / 2.0)
    return np.array(x), np.array(y)


def _check_centres(items, x, y, labels):
    for it in items:
        inside = roimod.contains_xy(it["geom"], x, y, boundary=False)
        for h in it["holes"]:
            inside &= ~roimod.contains_xy(h, x, y, boundary=True)
        own = labels == it["label"]
        assert inside[own].all(), f"{it['title']}: a hexagon centre lies outside its outline"
        assert not inside[~own].any(), f"{it['title']}: another label's centre lies inside its outline"


def test_hex_rois_every_centre_inside():
    df = fake_hexes(n=400, K=3, pitch=10.0, seed=2)
    x, y, lab = df["x"].to_numpy(), df["y"].to_numpy(), df["topK"].to_numpy()
    items = RB.hex_rois(x, y, lab, 10.0, prefix="t12-f3")
    assert sorted(it["label"] for it in items) == sorted(set(lab.tolist()))
    assert sum(it["hexagons"] for it in items) == len(df)
    _check_centres(items, x, y, lab)


def test_hex_rois_hole_and_min_hex():
    x, y = _hex_lattice()
    lab = np.zeros(len(x), np.int64)
    centre = int(np.argmin((x - 55) ** 2 + (y - 43) ** 2))
    lab[centre] = 1                                   # one hexagon of label 1 inside label 0: a hole
    far = int(np.argmin((x - 0) ** 2 + (y - 0) ** 2))
    lab[far] = 2
    items = RB.hex_rois(x, y, lab, 10.0, prefix="L")
    by = {it["label"]: it for it in items}
    assert len(by[0]["holes"]) == 1 and by[0]["geom"].geom_type == "Polygon"
    _check_centres(items, x, y, lab)
    # min_hex drops pieces smaller than N hexagons (labels 1 and 2 are single hexagons)
    items = RB.hex_rois(x, y, lab, 10.0, prefix="L", min_hex=2)
    assert [it["label"] for it in items] == [0]
    # simplification at 1 pitch keeps one ROI per label and cuts vertices
    exact = RB.hex_rois(x, y, lab, 10.0)[0]
    simp = RB.hex_rois(x, y, lab, 10.0, tol_pitch=1.0)[0]
    assert len(simp["geom"].exterior.coords) < len(exact["geom"].exterior.coords)
    assert simp["simplified_pitch"] == 1.0


def test_label_codes():
    codes, names = RB.label_codes(["a", "-", "b", "a", ""])
    assert codes.tolist() == [0, -1, 1, 0, -1] and names == {0: "a", 1: "b"}
    codes, names = RB.label_codes(["3", "NA", "7"])
    assert codes.tolist() == [3, -1, 7] and names == {3: "3", 7: "7"}


def test_from_hex_command_whole_sample(run_json, toy, monkeypatch):
    x, y = _hex_lattice()
    lab = np.zeros(len(x), np.int64)
    lab[int(np.argmin((x - 55) ** 2 + (y - 43) ** 2))] = 1
    lab[x > 90] = 2
    df = pd.DataFrame({"roi": "all", "x": x, "y": y, "topK": lab, "topP": 0.9})
    for k in range(3):
        df[k] = np.where(lab == k, 0.9, 0.05)
    df.attrs.update({"model": "t12-f3", "source": "fake"})
    patch_loaders(monkeypatch, hexes=df)
    out = toy["out"] / "hex"
    code, p = run_json("roi", "from-hex", toy["cat"], "-m", "t12-f3", "-o", str(out))
    assert code == 0, p
    r = p["result"]
    assert abs(r["pitch_um"] - 10.0) < 1e-6 and r["holes_dropped"] == 1
    assert any("hole" in w for w in p["warnings"])
    rois = roimod.load_rois(f"{out}.rois.geojson")
    names = {x.name for x in rois}
    assert {"t12-f3_0", "t12-f3_1", "t12-f3_2"} <= names
    hole = [x for x in rois if x.props.get("role") == "hole"]
    assert len(hole) == 1 and hole[0].props["parent"] == "t12-f3_0"
    lab0 = next(x for x in rois if x.name == "t12-f3_0")
    assert lab0.props["hexagons"] == int((lab == 0).sum()) and lab0.props["simplified_pitch"] == 0.0
    for t in ("t12-f3_0", "t12-f3_1", "t12-f3_2"):
        one = roimod.load_roi(f"{out}.{t}.geojson")
        assert not roimod.has_holes(one.geom)
        assert roimod.contains_xy(one, x[lab == int(t[-1])], y[lab == int(t[-1])]).all()
    tab = pd.read_csv(f"{out}.labels.tsv", sep="\t")
    assert set(tab["title"]) == {"t12-f3_0", "t12-f3_1", "t12-f3_2"}
    # --factors and --min-prob filter the labels
    code, p = run_json("roi", "from-hex", toy["cat"], "-m", "t12-f3", "-k", "2", "-o", str(toy["out"] / "k2"))
    assert code == 0 and [r["title"] for r in p["result"]["labels"]] == ["t12-f3_2"]
    code, p = run_json("roi", "from-hex", toy["cat"], "-m", "t12-f3", "--min-prob", "0.95", "-o",
                       str(toy["out"] / "none"))
    assert code == 4


def test_from_hex_region_and_labels_table(run_json, toy, monkeypatch):
    x, y = _hex_lattice()
    df = fake_hexes(n=len(x), K=2, pitch=10.0, seed=1)
    df["x"], df["y"] = x, y
    calls = patch_loaders(monkeypatch, hexes=df)
    box = "0,0,60,50"
    code, p = run_json("roi", "from-hex", toy["cat"], "-m", "t12-f3", "--bbox", box, "-o", str(toy["out"] / "b"))
    assert code == 0, p
    assert len(calls["hexes"]) == 2, "a region is loaded once for the pitch, then padded by one pitch"
    inside = (x >= 0) & (x <= 60) & (y >= 0) & (y <= 50)
    assert sum(r["hexagons"] for r in p["result"]["labels"]) == int(inside.sum())
    # a label table with sections
    lt = toy["tmp"] / "labels.tsv"
    sec = np.where(x < 50, "s1", "s2")
    lab = np.where(y < 30, "cortex", "medulla")
    pd.DataFrame({"x": x, "y": y, "cls": lab, "sec": sec}).to_csv(lt, sep="\t", index=False)
    code, p = run_json("roi", "from-hex", toy["cat"], "--labels", str(lt), "--label-col", "cls", "--sections-col",
                       "sec", "-o", str(toy["out"] / "t"))
    assert code == 0, p
    assert {r["title"] for r in p["result"]["labels"]} == {"cls_cortex", "cls_medulla"}
    assert roimod.load_rois(toy["out"] / "t.rois.geojson")
    code, p = run_json("roi", "from-hex", toy["cat"], "--label-col", "cls", "-o", str(toy["out"] / "u"))
    assert code == 4


# ======================================================================== pack (test_partition_payloads checks)

SQUARE = [[0.0, 0.0], [100.0, 0.0], [100.0, 100.0], [0.0, 100.0], [0.0, 0.0]]
COLLINEAR = [[0.0, 0.0], [25.0, 0.0], [50.0, 0.0], [75.0, 0.0], [100.0, 0.0], [0.0, 0.0]]
COLLINEAR4 = [[0.0, 0.0], [10.0, 0.0], [20.0, 0.0], [30.0, 0.0], [0.0, 0.0]]
FAT_TRIANGLE = [[0.0, 0.0], [25.0, 0.0], [50.0, 0.0], [75.0, 0.0], [100.0, 0.0], [50.0, 60.0], [0.0, 0.0]]


def wiggly_ring(n=400, r=1000.0, wig=8.0, cx=0.0):
    pts = []
    for i in range(n):
        a = 2 * math.pi * i / n
        rad = r + wig * math.sin(12 * a)
        pts.append([round(cx + rad * math.cos(a), 2), round(rad * math.sin(a), 2)])
    return pts + [pts[0]]


def feature(title, level, token, *rings, **props):
    return {"type": "Feature", "geometry": {"type": "MultiPolygon", "coordinates": [[r] for r in rings]},
            "properties": {"title": title, "level": level, "class_token": token, **props}}


def write_fc(path, feats):
    Path(path).write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    return str(path)


def _pack(run_json, gj, out, *extra):
    return run_json("roi", "pack", gj, "--catalog-id", "cat-x", "-o", str(out), *extra)


def _nothing_written(out):
    return not list(Path(out).parent.glob(Path(out).name + ".*")) and not Path(f"{out}.per_roi").exists()


def test_pack_triangle_floor():
    g = RB.simplify_parts(Polygon(FAT_TRIANGLE), 20.0)
    assert g is not None and len(g.exterior.coords) == 4, "a triangle must survive (a 3-vertex floor, not 4)"
    assert g.area == 3000.0
    assert RB.simplify_parts(Polygon(COLLINEAR), 20.0) is None, "a zero-area ring is no polygon"
    assert RB.simplify_parts(Polygon(COLLINEAR4), 20.0) is None, "short degenerate rings are checked too"
    sq = RB.simplify_parts(Polygon(SQUARE), 20.0)
    assert sq.equals(Polygon(SQUARE)), "a short valid ring survives unchanged"


def test_pack_budget_exhaustion_aborts(run_json, tmp_path):
    gj = write_fc(tmp_path / "big.geojson", [feature("DOM.C01/D001", "domain", "C01", wiggly_ring()),
                                             feature("DOM.C01", "class", "C01", wiggly_ring())])
    out = tmp_path / "res" / "unmeetable"
    code, p = _pack(run_json, gj, out, "--target-kb", "0.05")
    assert code == 4 and "at the 200.0 µm tolerance ceiling" in p["message"], p
    assert _nothing_written(out)
    assert RB.tolerance_ladder()[-1] == 200.0 and RB.tolerance_ladder()[-2] < 200.0, "the cap itself is tried"


def test_pack_reported_tolerance_is_the_one_used(run_json, tmp_path):
    gj = write_fc(tmp_path / "wiggly.geojson", [feature("DOM.C01/D001", "domain", "C01", wiggly_ring()),
                                                feature("DOM.C01", "class", "C01", wiggly_ring(cx=3000))])
    out = tmp_path / "fits"
    code, p = _pack(run_json, gj, out, "--target-kb", "1.0")
    assert code == 0, p
    tol = p["result"]["tolerance_um"]
    assert tol > 5.0, "the ladder must escalate past its first rungs"
    body = Path(f"{out}.payload.json").read_text()
    items = RB.pack_items(roimod.load_rois(gj), RB.file_features(gj))
    again, _, _ = RB.build_payloads(items, tol, "cat-x", 18)
    assert body == json.dumps(again, separators=(",", ":")), "the reported tolerance must reproduce the payload"
    assert len(body) / 1024 <= 1.0
    per = sorted(Path(f"{out}.per_roi").glob("*.geojson"))
    assert [f.name for f in per] == ["01_DOM.C01_D001.geojson", "02_DOM.C01.geojson"]
    assert [r.name for f in per for r in roimod.load_rois(f)] == ["DOM.C01/D001", "DOM.C01"]
    tab = pd.read_csv(f"{out}.pack.tsv", sep="\t")
    assert (tab["vertices_after"] < tab["vertices_before"]).all() and (tab["tolerance"] == tol).all()
    # --js writes the browser form
    code, p = _pack(run_json, gj, tmp_path / "js", "--target-kb", "1.5", "--js")
    text = Path(f"{tmp_path / 'js'}.payload.js").read_text()
    assert text.startswith("window._up = [") and text.endswith("];")


def test_pack_dropped_feature_aborts(run_json, tmp_path):
    gj = write_fc(tmp_path / "degenerate.geojson", [feature("DOM.C01/D001", "domain", "C01", COLLINEAR),
                                                    feature("DOM.C01", "class", "C01", SQUARE)])
    out = tmp_path / "res" / "dropped"
    code, p = _pack(run_json, gj, out)
    assert code == 4 and "DOM.C01/D001" in p["message"], p
    assert _nothing_written(out)


def test_pack_partial_part_loss_aborts(run_json, tmp_path):
    gj = write_fc(tmp_path / "partial.geojson", [feature("DOM.C01/D001", "domain", "C01", SQUARE, COLLINEAR),
                                                 feature("DOM.C01", "class", "C01", SQUARE)])
    out = tmp_path / "res" / "partial"
    code, p = _pack(run_json, gj, out)
    assert code == 4 and "DOM.C01/D001 (2 -> 1 parts)" in p["message"] and "invalid geometry" in p["message"], p
    assert _nothing_written(out)


def test_pack_overlapping_parts_reported_as_repair(run_json, tmp_path):
    """Two overlapping squares under one title: load_rois merges them (make_valid); the refusal names the invalid
    input, not simplification."""
    shifted = [[x + 50.0, y] for x, y in SQUARE]
    gj = write_fc(tmp_path / "overlap.geojson", [feature("A", "class", "A", SQUARE, shifted)])
    items = RB.pack_items(roimod.load_rois(gj), RB.file_features(gj))
    assert items[0]["parts_file"] == 2 and items[0]["parts_in"] == 1
    assert RB.repaired_items(items) == [("A", 2, 1)]
    out = tmp_path / "res" / "overlap"
    code, p = _pack(run_json, gj, out)
    assert code == 4 and "invalid geometry" in p["message"] and "A (2 -> 1 parts)" in p["message"], p
    assert "tolerance" not in p["message"]
    assert _nothing_written(out)


def test_pack_target_kb_at_item_limit_refused(run_json, tmp_path):
    gj = write_fc(tmp_path / "ok.geojson", [feature("DOM.C01", "class", "C01", SQUARE)])
    out = tmp_path / "res" / "over"
    code, p = _pack(run_json, gj, out, "--target-kb", "400")
    assert code == 4 and "400 KB item limit" in p["message"], p
    assert _nothing_written(out)


def test_pack_duplicate_titles_abort(run_json, tmp_path):
    gj = write_fc(tmp_path / "dups.geojson", [feature("DOM.C01/D001", "domain", "C01", SQUARE),
                                              feature("DOM.C01/D001", "domain", "C01", SQUARE),
                                              feature("DOM.C01", "class", "C01", SQUARE)])
    out = tmp_path / "res" / "dups"
    code, p = _pack(run_json, gj, out)
    assert code == 4 and "duplicate ROI titles" in p["message"], p
    assert _nothing_written(out)


def test_pack_zero_payload_refused(run_json, tmp_path):
    gj = write_fc(tmp_path / "holes.geojson", [feature("A.hole1", "class", "A", SQUARE, role="hole", parent="A")])
    out = tmp_path / "res" / "holes"
    code, p = _pack(run_json, gj, out)
    assert code == 4 and "no payload" in p["message"], p
    assert _nothing_written(out)
    # an eligible feature whose only ring is degenerate gets the geometry diagnosis, not "no payload"
    gj2 = write_fc(tmp_path / "degenerate_only.geojson", [feature("DOM.A", "class", "A", COLLINEAR)])
    code, p = _pack(run_json, gj2, out)
    assert code == 4 and "no payload" not in p["message"] and "DOM.A" in p["message"], p
    assert _nothing_written(out)


def test_pack_color_by_and_catalog(run_json, tmp_path, toy):
    gj = write_fc(tmp_path / "c.geojson", [feature("A", "class", "t1", SQUARE),
                                           feature("B", "class", "t2", [[200, 0], [300, 0], [300, 100], [200, 0]]),
                                           feature("C", "class", "t1", [[400, 0], [500, 0], [500, 100], [400, 0]])])
    code, p = run_json("roi", "pack", gj, "-d", toy["cat"], "--color-by", "class_token", "-o", str(tmp_path / "c"))
    assert code == 0, p
    pay = json.loads(Path(f"{tmp_path / 'c'}.payload.json").read_text())
    col = {d["title"]: d["color"] for d in pay}
    assert col["A"] == col["C"] != col["B"]
    assert {d["catalogId"] for d in pay} == {"toy-single"} and {d["zoomLevel"] for d in pay} == {18}
    assert p["result"]["tolerance_um"] == 0.0, "a payload that fits is not simplified"


# ======================================================================== concordance

def _sq(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]


def _fc(path, feats):
    return write_fc(path, [{"type": "Feature", "properties": props,
                            "geometry": {"type": "Polygon", "coordinates": [ring]}} for props, ring in feats])


def test_rename_normalisation():
    rename = {"C1": "lymphoid"}
    for t in ("C1", "C01", "DOM.C01", "DOM.C01/D012"):
        assert RB.rename_title(t, rename) == "lymphoid", t
    assert RB.rename_title("C2", rename) == "C2"
    assert RB.rename_title("DOM.C01", {"C01": "x"}) == "x"
    matched = set()
    RB.rename_title("DOM.C1/D3", {"C01": "x", "C9": "y"}, matched)
    assert matched == {"C01"}


def test_concordance_majority_coverage_rename(run_json, tmp_path):
    regions = _fc(tmp_path / "part.geojson", [({"title": "R1"}, _sq(0, 0, 10, 10)),
                                              ({"title": "R2"}, _sq(20, 0, 30, 10))])
    anchors = _fc(tmp_path / "hand.geojson", [({"title": "C01"}, _sq(0, 0, 7, 10)),
                                              ({"title": "DOM.C02/D003"}, _sq(7, 0, 9, 10)),
                                              ({"title": "C1"}, _sq(20, 0, 21, 10))])
    two = _fc(tmp_path / "prior.geojson", [({"title": "DOM.C09/D001", "level": "domain"}, _sq(0, 0, 30, 10)),
                                           ({"title": "DOM.C05", "level": "class"}, _sq(20, 0, 30, 10))])
    ren = tmp_path / "names.tsv"
    ren.write_text("# old\tnew\nC1\tlymphoid\nC2\tstroma\nC77\tunused\nbadline\n")
    out = tmp_path / "res" / "conc.tsv"
    code, p = run_json("roi", "concordance", "--regions", regions, "--anchors", anchors, "--anchors", two,
                       "--rename", str(ren), "-o", str(out))
    assert code == 0, p
    tab = pd.read_csv(out, sep="\t", keep_default_na=False)
    row = {(r.region, r.anchor_layer): r for r in tab.itertuples(index=False)}
    r1 = row[("R1", "hand.geojson")]
    assert r1.majority_title == "lymphoid" and r1.majority_frac == 0.7 and r1.covered_frac == 0.9
    assert r1.second_title == "stroma" and r1.second_frac == 0.2
    r2 = row[("R2", "hand.geojson")]
    assert r2.majority_title == "-" and r2.covered_frac == 0.1, "low coverage gives no vote"
    # two-level anchors vote with their class features only: the domain feature covering everything is ignored
    assert row[("R1", "prior.geojson")].majority_title == "-" and row[("R1", "prior.geojson")].covered_frac == 0.0
    assert row[("R2", "prior.geojson")].majority_title == "DOM.C05"
    res = p["result"]
    assert res["unused_rename_keys"] == ["C77"] and res["min_cover"] == 0.5
    assert res["regions_without_vote"] == {"hand.geojson": 1, "prior.geojson": 1}
    assert res["gates"][0]["origin"] == "default" and res["gates"][0]["class"] == "CONVENTION"
    # a lower --min-cover lets R2 vote
    code, p = run_json("roi", "concordance", "--regions", regions, "--anchors", anchors, "--rename", str(ren),
                       "--min-cover", "0.05", "-o", str(tmp_path / "c2.tsv"))
    r2 = next(r for r in p["result"]["rows"] if r["region"] == "R2")
    assert r2["majority_title"] == "lymphoid"


def test_concordance_two_level_regions(run_json, tmp_path):
    regions = _fc(tmp_path / "part.geojson", [({"title": "DOM.C01/D001", "level": "domain"}, _sq(0, 0, 5, 10)),
                                              ({"title": "DOM.C01", "level": "class"}, _sq(0, 0, 10, 10))])
    anchors = _fc(tmp_path / "a.geojson", [({"title": "x"}, _sq(0, 0, 10, 10))])
    code, p = run_json("roi", "concordance", "--regions", regions, "--anchors", anchors, "-o", str(tmp_path / "o.tsv"))
    assert code == 0 and [r["region"] for r in p["result"]["rows"]] == ["DOM.C01"]
    code, p = run_json("roi", "concordance", "--regions", regions, "--anchors", anchors, "--region-level", "all",
                       "-o", str(tmp_path / "o2.tsv"))
    assert sorted(r["region"] for r in p["result"]["rows"]) == ["DOM.C01", "DOM.C01/D001"]
