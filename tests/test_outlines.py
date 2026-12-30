"""Platform outline files (one row per corner): cartoagent.outlines and `cartoagent roi from-cells` with them, --margin
and --one-file. Offline: made-up nuclei on a toy Catalog."""

import json

import numpy as np
import pandas as pd
import pytest

from cartoagent import outlines as OL, roi as roimod
from cartoagent.tsv import read_tsv
from helpers.catalogs import make_single
from helpers.frames import fake_boundaries, fake_cells, patch_loaders

# (cell, label, centre x, centre y): cell c1 has two nuclei; c4 lies outside the region but reaches into it; c5 crosses
# the region with every corner outside it
NUCLEI = [("c1", 1, 20.0, 20.0, 3.0), ("c1", 2, 28.0, 20.0, 2.0), ("c2", 3, 40.0, 30.0, 3.0), ("c3", 4, 90.0, 45.0, 3.0),
          ("c4", 5, 52.0, 20.0, 3.0), ("c5", 6, 30.0, 25.0, None)]
CELLS = pd.DataFrame({"roi": "all", "cell_id": ["c1", "c2", "c3", "c4", "c5"], "x": [24.0, 40, 90, 52, 30],
                      "y": [20.0, 30, 45, 20, 25], "K": [0, 1, 1, 0, -1], "name": ["zero", "one", "one", "zero", "NA"]})
CELLS.attrs.update(cell_model="seg", source="fake", route="pmtiles")


def _corners():
    rows = []
    for cell, lab, x, y, h in NUCLEI:
        box = [(-20, y - 0.5), (120, y - 0.5), (120, y + 0.5), (-20, y + 0.5)] if h is None else \
            [(x - h, y - h), (x + h, y - h), (x + h, y + h), (x - h, y + h)]
        rows += [(cell, a + 0.00004, b, lab) for a, b in box + box[:1]]
    return pd.DataFrame(rows, columns=["cell_id", "vertex_x", "vertex_y", "label_id"])


@pytest.fixture
def toy(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    t = _corners()
    t.to_parquet(tmp_path / "nuclei.parquet")
    t.to_csv(tmp_path / "nuclei.csv.gz", index=False)
    t.drop(columns="label_id").to_csv(tmp_path / "old.csv.gz", index=False)
    roi = tmp_path / "region.geojson"
    roimod.write_roi(roi, roimod.rect(10, 10, 50, 40), "R")
    return {"cat": str(make_single(tmp_path / "cat")), "dir": tmp_path, "roi": str(roi)}


@pytest.mark.parametrize("name", ["nuclei.parquet", "nuclei.csv.gz"])
def test_read_vertex_table(toy, name):
    path = toy["dir"] / name
    assert OL.is_vertex_table(path)
    whole, st = OL.read_vertex_table(path)
    assert whole["cell_id"].tolist() == ["c1", "c1_2", "c2", "c3", "c4", "c5"] and st["file_outlines"] == 6
    assert whole["cell"].tolist() == ["c1", "c1", "c2", "c3", "c4", "c5"]
    assert whole["label_id"].tolist() == ["1", "2", "3", "4", "5", "6"] and (whole["K"] == -1).all()
    assert np.allclose(whole["area"][:2], [36, 16]) and np.allclose(whole["x"][1], 28, atol=1e-3)
    # pieces of 7 rows cut most outlines (5 rows each) in two: nothing changes
    for rows in (1, 3, 7):
        cut, st = OL.read_vertex_table(path, rows=rows)
        pd.testing.assert_frame_equal(cut, whole)
    # a box keeps what overlaps it, also an outline without a corner in it, and does not change the names
    some, st = OL.read_vertex_table(path, bbox=(26.5, 15, 45, 35), rows=7)
    assert some["cell_id"].tolist() == ["c1_2", "c2", "c5"] and st["file_outlines"] == 6
    # without label_id: one outline per run of rows of one cell
    old, _ = OL.read_vertex_table(toy["dir"] / "old.csv.gz")
    assert set(old["cell"]) == {"c1", "c2", "c3", "c4", "c5"} and (old["label_id"] == "").all()


def test_other_tables_are_not_vertex_tables(toy):
    p = toy["dir"] / "x.csv"
    p.write_text("cell_id,x,y\na,1,2\n")
    assert not OL.is_vertex_table(p) and not OL.is_vertex_table(toy["dir"] / "none.csv.gz")
    assert not OL.is_vertex_table(toy["roi"])
    (toy["dir"] / "bad.parquet").write_text("no")
    assert not OL.is_vertex_table(toy["dir"] / "bad.parquet")


def _run(run_json, toy, *more, out="o", name="nuclei.parquet", code=0):
    got, p = run_json("roi", "from-cells", toy["cat"], "--boundaries", str(toy["dir"] / name), "-r", toy["roi"], "-o",
                      str(toy["dir"] / out), *more)
    assert got == code, p
    return p["result"] if code == 0 else p


def test_margin_and_centroid(run_json, toy):
    names = [r["roi"] for r in _run(run_json, toy)["rois"]]
    assert names == ["XR_c1", "XR_c1_2", "XR_c2"], "the centroid lies inside"
    touch = _run(run_json, toy, "--margin", "0", out="m")
    assert [r["roi"] for r in touch["rois"]] == ["XR_c1", "XR_c1_2", "XR_c2", "XR_c4", "XR_c5"]
    rec = json.loads((toy["dir"] / "m.rois.provenance.json").read_text())
    assert rec["params"]["margin_um"] == 0 and "one_file" not in rec["params"]
    assert len(_run(run_json, toy, "--margin", "40", out="w")["rois"]) == 6
    code, p = run_json("roi", "from-cells", toy["cat"], "--boundaries", str(toy["dir"] / "nuclei.parquet"), "--margin",
                       "5", "-o", str(toy["dir"] / "n"))
    assert code == 4 and "--margin needs the region" in p["message"]


def test_clusters_factors_one_file(run_json, toy, monkeypatch):
    calls = patch_loaders(monkeypatch, cells=CELLS)
    p = _run(run_json, toy, "--cell-model", "seg", "--margin", "0", "--one-file", "--max-rois", "1")
    assert sorted(f.name for f in toy["dir"].glob("o.*")) == ["o.cells.tsv", "o.rois.geojson", "o.rois.provenance.json"]
    box = calls["cells"][0]["bbox"]
    assert box[0] < 17 - 90 and box[2] > 55 + 90, "the cells around the outlines are read"
    t = read_tsv(toy["dir"] / "o.cells.tsv", dtype=str, keep_default_na=False, na_values=[])
    assert list(t.columns) == ["cell_id", "roi", "K", "label", "x", "y", "area", "label_id"]
    assert t["cell_id"].tolist() == ["c1", "c1", "c2", "c4", "c5"] and t["roi"].tolist()[1] == "XR_c1_2"
    assert t["K"].tolist() == ["0", "0", "1", "0", "-1"] and t["label"].tolist() == ["zero", "zero", "one", "zero", "NA"]
    feats = json.loads((toy["dir"] / "o.rois.geojson").read_text())["features"]
    f = feats[1]
    assert f["properties"]["name"] == "XR_c1_2" and f["properties"]["cell_id"] == "c1" and f["properties"]["label_id"] == "2"
    assert f["geometry"]["coordinates"][0][:2] == [[26.0, 18.0], [30.0, 18.0]], "corners as they are, to 0.0001 µm"
    rec = json.loads((toy["dir"] / "o.rois.provenance.json").read_text())
    assert rec["params"]["one_file"] is True and "one row per corner" in rec["params"]["outline_file"]
    assert p["counts"]["no_cell"] == 0 and rec["inputs"]["cell_model"] == "seg"
    assert len(roimod.load_rois(toy["dir"] / "o.rois.geojson")) == 5
    # only one cluster; one file per outline too without --one-file
    p = _run(run_json, toy, "--cell-model", "seg", "--margin", "0", "--factors", "0", out="k", name="nuclei.csv.gz")
    assert [r["roi"] for r in p["rois"]] == ["XR_c1", "XR_c1_2", "XR_c4"]
    one = json.loads((toy["dir"] / "k.XR_c1_2.geojson").read_text())
    assert one["geometry"]["properties"]["label_id"] == "2" and one["geometry"]["properties"]["cell_id"] == "c1"


def test_stops(run_json, toy, monkeypatch):
    p = _run(run_json, toy, "--factors", "1", code=4)
    assert "name the cell model with --cell-model" in p["message"]
    patch_loaders(monkeypatch, cells=CELLS.assign(cell_id=["z1", "z2", "z3", "z4", "z5"]))
    p = _run(run_json, toy, "--cell-model", "seg", code=4)
    assert "none of the 3 outlines has a cell of seg" in p["message"]


def test_dry_run_writes_nothing(run_json, toy):
    code, p = run_json("--dry-run", "roi", "from-cells", toy["cat"], "--boundaries", str(toy["dir"] / "nuclei.parquet"),
                       "-r", toy["roi"], "--cell-model", "seg", "--factors", "1", "--one-file", "-o", str(toy["dir"] / "d"))
    assert code == 0 and p["result"]["dry_run"] and not list(toy["dir"].glob("d.*"))


def test_margin_with_the_catalog_route(run_json, toy, monkeypatch):
    """The Catalog's own outlines: with --margin the boundaries around the region are read."""
    cells = fake_cells(1, 1).iloc[[0, 0, 0]].reset_index(drop=True)
    cells["cell_id"], cells["x"], cells["y"] = ["in", "rim", "far"], [30.0, 53.0, 80.0], [25.0, 25.0, 25.0]
    calls = patch_loaders(monkeypatch, boundaries=fake_boundaries(cells=cells))
    code, p = run_json("roi", "from-cells", toy["cat"], "-r", toy["roi"], "--cell-model", "seg", "--margin", "10", "-o",
                       str(toy["dir"] / "c"))
    assert code == 0 and [r["cell_id"] for r in p["result"]["rois"]] == ["in", "rim"]
    assert calls["boundaries"][0]["rois"][0].bounds[2] == pytest.approx(60)
    code, p = run_json("roi", "from-cells", toy["cat"], "-r", toy["roi"], "--cell-model", "seg", "-o",
                       str(toy["dir"] / "e"))
    assert [r["cell_id"] for r in p["result"]["rois"]] == ["in"]
    assert calls["boundaries"][1]["rois"][0].bounds[2] == pytest.approx(50)
