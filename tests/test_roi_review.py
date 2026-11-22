"""`cartoagent roi review build | merge` and cartoagent.review (ported from carto-ops percell_rois._selftest).

Offline: a synthetic local Catalog (tests/helpers) supplies the catalogId; cell polygons come from small GeoJSON
files or boundaries frames written here.
"""

import csv
import gzip
import json

import pytest

from cartoagent import review as R
from cartoagent.errors import UserFixableError

from helpers.catalogs import make_single
from helpers.frames import fake_boundaries


def _fc(tmp_path, name="cells.geojson"):
    fc = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"cell": "c1", "call": "osteoclast-type", "envclass": "bone-embedded",
                                           "depth": 300},
         "geometry": {"type": "MultiPolygon", "coordinates": [[[[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]],
                                                              [[[20, 20], [21, 20], [21, 21], [20, 20]]]]}},
        {"type": "Feature", "properties": {"cell": "c2", "call": "septoclast-like", "envclass": "mixed", "depth": 200},
         "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [5, 0], [5, 5], [0, 5]]]}}]}
    p = tmp_path / name
    p.write_text(json.dumps(fc))
    return p


def _sel(tmp_path, text, name="sel.tsv"):
    p = tmp_path / name
    p.write_text(text)
    return p


SEL = "cell\ttitle\treason\nc1\tOCB_spill_01\tmost matrix RNA\nc2\tSCL_hyp_01\tclean\n"
COLS = ["call", "envclass", "depth"]
COLORS = {"OCB": "#3399FF", "SCL": "#FF9900"}


def _build(tmp_path, gj, sel, out, **kw):
    kw.setdefault("sheet_cols", COLS)
    kw.setdefault("colors", COLORS)
    return R.build(R.cells_from_geojson(gj), R.read_selection(sel), out, "cat-x", 18, **kw)


def _ring(roi):
    return [list(p) for p in roi["geometry"]["geometry"]["coordinates"][0][0]]


def _read(path):
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def test_build_writes_rois_sheet_and_largest_fragment(tmp_path):
    gj, sel = _fc(tmp_path), _sel(tmp_path, SEL)
    rois, sheet, outputs = _build(tmp_path, gj, sel, tmp_path / "o", stage_js=True)
    assert [r["list_order"] for r in sheet] == [0, 1]
    assert [r["title"] for r in rois] == ["OCB_spill_01", "SCL_hyp_01"] and rois[0]["color"] == "#3399FF"
    assert rois[0]["catalogId"] == "cat-x" and rois[0]["zoomLevel"] == 18
    ring = _ring(rois[0])
    assert len(ring) == 5 and ring[0] == ring[-1] and {tuple(p) for p in ring} == {(0, 0), (10, 0), (10, 10), (0, 10)}
    ring1 = _ring(rois[1])
    assert ring1[0] == ring1[-1] and len(ring1) == 5      # an open ring is closed
    assert sheet[0]["depth"] == 300 and sheet[0]["verdict"] == "" and sheet[0]["n_fragments"] == 2
    assert sheet[1]["n_fragments"] == 1
    o = tmp_path / "o"
    assert (o / "stage_rois.js").read_text().startswith("window._roiUploadData = ")
    assert sorted(p.name for p in (o / "per_roi").iterdir()) == ["00_OCB_spill_01.geojson", "01_SCL_hyp_01.geojson"]
    assert json.loads((o / "rois_native.json").read_text()) == json.loads(json.dumps(rois))
    rows = _read(o / "verification_sheet.tsv")
    assert list(rows[0]) == R.SHEET_HEAD + COLS + R.SHEET_TAIL
    assert rows[0]["envclass"] == "bone-embedded" and rows[0]["cell"] == "c1"
    # each per-ROI file is a single-ROI wrapper cartoagent (and so punkst/pmpoint/CartoScope) reads
    from cartoagent import roi as roimod
    r = roimod.load_roi(o / "per_roi" / "00_OCB_spill_01.geojson")
    assert r.name == "OCB_spill_01" and r.area == pytest.approx(100.0)


def test_group_prefix_keeps_class_colour(tmp_path):
    gj, sel = _fc(tmp_path), _sel(tmp_path, SEL)
    g, gsheet, _ = _build(tmp_path, gj, sel, tmp_path / "g", group="pv")
    assert [r["title"] for r in g] == ["pv/OCB_spill_01", "pv/SCL_hyp_01"] and g[0]["color"] == "#3399FF"
    assert gsheet[0]["title"] == "pv/OCB_spill_01"
    assert sorted(p.name for p in (tmp_path / "g" / "per_roi").iterdir()) == [
        "00_pv_OCB_spill_01.geojson", "01_pv_SCL_hyp_01.geojson"]
    assert not (tmp_path / "g" / "stage_rois.js").exists()


def test_selection_colour_wins_and_fallback(tmp_path):
    gj = _fc(tmp_path)
    sel = _sel(tmp_path, "cell\ttitle\treason\tcolor\nc1\tOCB_a\t\t#123456\nc2\tXYZ_b\t\t\n")
    rois, _, _ = _build(tmp_path, gj, sel, tmp_path / "o")
    assert rois[0]["color"] == "#123456" and rois[1]["color"] == R.FALLBACK_COLOR


def test_abut_order_is_deterministic_and_given_keeps_order(tmp_path):
    fc = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"cell": k},
         "geometry": {"type": "Polygon", "coordinates": [[[x, 0], [x + 4, 0], [x + 4, 4], [x, 4], [x, 0]]]}}
        for k, x in (("a", 0), ("b", 100), ("c", 10))]}
    gj = tmp_path / "cells3.geojson"
    gj.write_text(json.dumps(fc))
    sel = _sel(tmp_path, "cell\ttitle\treason\na\tOCB_x_01\t\nb\tOCB_x_02\t\nc\tOCB_x_03\t\n")
    r3, s3, _ = _build(tmp_path, gj, sel, tmp_path / "o3", sheet_cols=[])
    assert [r["title"] for r in r3] == ["OCB_x_01", "OCB_x_03", "OCB_x_02"]
    assert [x["list_order"] for x in s3] == [0, 1, 2]
    assert sorted(p.name for p in (tmp_path / "o3" / "per_roi").iterdir()) == [
        "00_OCB_x_01.geojson", "01_OCB_x_03.geojson", "02_OCB_x_02.geojson"]
    again, _, _ = _build(tmp_path, gj, sel, tmp_path / "o3b", sheet_cols=[])
    assert [r["title"] for r in again] == [r["title"] for r in r3]
    r3g, _, _ = _build(tmp_path, gj, sel, tmp_path / "o3g", sheet_cols=[], order="given")
    assert [r["title"] for r in r3g] == ["OCB_x_01", "OCB_x_02", "OCB_x_03"]


def test_rebuild_removes_stale_per_roi_files(tmp_path):
    gj = _fc(tmp_path)
    _build(tmp_path, gj, _sel(tmp_path, SEL), tmp_path / "o", stage_js=True)
    _build(tmp_path, gj, _sel(tmp_path, "cell\ttitle\treason\nc2\tSCL_hyp_01\tclean\n", "sel1.tsv"), tmp_path / "o")
    assert sorted(p.name for p in (tmp_path / "o" / "per_roi").iterdir()) == ["00_SCL_hyp_01.geojson"]
    assert not (tmp_path / "o" / "stage_rois.js").exists()


def test_numeric_ids_match_text_and_duplicates_refused(tmp_path):
    fcn = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"cell": 7}, "geometry": {
        "type": "Polygon", "coordinates": [[[0, 0], [4, 0], [4, 4], [0, 4], [0, 0]]]}}]}
    gjn = tmp_path / "cells_num.geojson"
    gjn.write_text(json.dumps(fcn))
    rn, sn, _ = _build(tmp_path, gjn, _sel(tmp_path, "cell\ttitle\treason\n7\tOCB_n_01\t\n"), tmp_path / "on",
                       sheet_cols=[])
    assert [r["title"] for r in rn] == ["OCB_n_01"] and sn[0]["cell"] == "7"
    gj = _fc(tmp_path)
    with pytest.raises(UserFixableError, match="c1"):
        _build(tmp_path, gj, _sel(tmp_path, "cell\ttitle\treason\nc1\tOCB_d_01\t\nc1\tOCB_d_02\t\n", "d.tsv"),
               tmp_path / "od")
    with pytest.raises(UserFixableError, match="unique"):
        _build(tmp_path, gj, _sel(tmp_path, "cell\ttitle\treason\nc1\tOCB_t\t\nc2\tOCB_t\t\n", "t.tsv"),
               tmp_path / "ot")
    with pytest.raises(UserFixableError, match="c9"):
        _build(tmp_path, gj, _sel(tmp_path, "cell\ttitle\treason\nc9\tOCB_t\t\n", "m.tsv"), tmp_path / "om")


def test_sheet_columns_required_empty_and_clash(tmp_path):
    with pytest.raises(UserFixableError, match="--sheet-cols"):
        R.sheet_columns(None)
    assert R.sheet_columns([]) == R.SHEET_HEAD + R.SHEET_TAIL
    assert R.parse_sheet_cols("") == [] and R.parse_sheet_cols(None) is None and R.parse_sheet_cols("a, b") == ["a", "b"]
    with pytest.raises(UserFixableError):
        R.sheet_columns(["verdict"])
    with pytest.raises(UserFixableError):
        R.sheet_columns(["a", "a"])
    gj, sel = _fc(tmp_path), _sel(tmp_path, SEL)
    with pytest.raises(UserFixableError):
        _build(tmp_path, gj, sel, tmp_path / "none", sheet_cols=None)
    assert not (tmp_path / "none").exists()      # refused before anything is written
    _, sheet, _ = _build(tmp_path, gj, sel, tmp_path / "e", sheet_cols=[])
    assert list(_read(tmp_path / "e" / "verification_sheet.tsv")[0]) == R.SHEET_HEAD + R.SHEET_TAIL


def test_parse_colors():
    assert R.parse_colors("OCB=#3399FF, SCL=#ff9900") == {"OCB": "#3399FF", "SCL": "#ff9900"}
    assert R.parse_colors(None) == {}
    with pytest.raises(UserFixableError):
        R.parse_colors("OCB:#3399FF")


def test_build_from_boundaries_frame(tmp_path):
    bnd = fake_boundaries(n=6, K=2, side=6.0, seed=1)
    bnd = bnd.copy()
    bnd["cell_id"] = range(100, 106)            # numeric ids, as a parsed TSV may give them
    twice = bnd.iloc[[0]].assign(roi="other")   # one cell listed under two ROIs: kept once
    import pandas as pd
    cells = R.cells_from_boundaries(pd.concat([bnd, twice], ignore_index=True))
    assert sorted(cells) == [str(i) for i in range(100, 106)]
    assert len(cells["100"]["geometry"]["coordinates"]) == 1
    sel = R.read_selection(_sel(tmp_path, "cell\ttitle\treason\n101\tA_1\tx\n103\tA_2\ty\n"))
    rois, sheet, _ = R.build(cells, sel, tmp_path / "b", "cat-x", sheet_cols=["K", "name", "area"], order="given")
    assert [r["title"] for r in rois] == ["A_1", "A_2"]
    assert sheet[0]["K"] == int(bnd.loc[1, "K"]) and sheet[0]["area"] == pytest.approx(36.0)
    from shapely.geometry import Polygon
    assert Polygon(_ring(rois[0])).area == pytest.approx(36.0, rel=1e-3)


def test_boundaries_tsv_through_cli(tmp_path, run_json):
    cat = make_single(tmp_path / "cat")
    bnd = fake_boundaries(n=4, K=2, side=6.0, seed=2)
    bpath = tmp_path / "x.boundaries.tsv"
    bnd.to_csv(bpath, sep="\t", index=False)
    ids = list(bnd["cell_id"].astype(str))
    sel = _sel(tmp_path, f"cell_id\ttitle\treason\n{ids[0]}\tA_1\tx\n{ids[2]}\tB_1\ty\n")
    code, res = run_json("roi", "review", "build", str(cat), "--boundaries", str(bpath), "--select", str(sel),
                         "--sheet-cols", "", "--group", "pv", "--colors", "A=#ff0000", "-o", str(tmp_path / "rv"))
    assert code == 0, res
    r = res["result"]
    assert r["n_rois"] == 2 and r["catalog_id"] == "toy-single" and r["titles"] == ["pv/A_1", "pv/B_1"]
    doc = json.loads((tmp_path / "rv" / "per_roi" / "00_pv_A_1.geojson").read_text())
    assert doc["catalogId"] == "toy-single" and doc["color"] == "#ff0000"
    assert (tmp_path / "rv" / "review.provenance.json").exists()
    code, res = run_json("roi", "review", "build", str(cat), "--boundaries", str(bpath), "--select", str(sel),
                         "-o", str(tmp_path / "rv2"))
    assert code == 4 and "--sheet-cols" in res["message"]


def test_zoom_comes_from_the_catalog_unless_given(tmp_path, run_json):
    import yaml
    cat = make_single(tmp_path / "cat")
    y = cat / "catalog.yaml"
    doc = yaml.safe_load(y.read_text())
    doc["zoomLevel"] = 15
    y.write_text(yaml.safe_dump(doc, sort_keys=False))
    bnd = fake_boundaries(n=4, K=2, side=6.0, seed=2)
    bpath = tmp_path / "x.boundaries.tsv"
    bnd.to_csv(bpath, sep="\t", index=False)
    ids = list(bnd["cell_id"].astype(str))
    sel = _sel(tmp_path, f"cell_id\ttitle\treason\n{ids[0]}\tA_1\tx\n")
    base = ["roi", "review", "build", str(cat),"--boundaries", str(bpath), "--select", str(sel),
            "--sheet-cols", ""]
    code, res = run_json(*base, "-o", str(tmp_path / "z"))
    assert code == 0, res
    assert res["result"]["zoom"] == 15
    assert json.loads((tmp_path / "z" / "per_roi" / "00_A_1.geojson").read_text())["zoomLevel"] == 15
    prov = json.loads((tmp_path / "z" / "review.provenance.json").read_text())
    assert prov["params"]["zoom"] == 15
    code, res = run_json(*base, "--zoom", "12", "-o", str(tmp_path / "z2"))
    assert code == 0, res
    assert json.loads((tmp_path / "z2" / "per_roi" / "00_A_1.geojson").read_text())["zoomLevel"] == 12


def _filled(tmp_path, verdict="spillover"):
    gj, sel = _fc(tmp_path), _sel(tmp_path, SEL)
    _build(tmp_path, gj, sel, tmp_path / "o")
    rows = _read(tmp_path / "o" / "verification_sheet.tsv")
    for r in rows:
        r["verdict"], r["note"] = verdict, "osteoblast next door"
    filled = tmp_path / "filled.tsv"
    with open(filled, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]), delimiter="\t")
        w.writeheader()
        w.writerows(rows)
    return filled


def test_merge_by_cell_id(tmp_path):
    filled = _filled(tmp_path)
    cells = tmp_path / "cells.tsv"
    cells.write_text("cell_id\tcall\nc1\tosteoclast-type\nc2\tseptoclast-like\nc3\tx\n")
    res = R.merge(filled, cells, tmp_path / "out.tsv")
    assert res["n_merged"] == 2 and res["verdicts"] == {"spillover": 2} and res["absent_from_table"] == []
    rows = _read(tmp_path / "out.tsv")
    assert rows[0]["verdict"] == "spillover" and rows[2]["verdict"] == "" and rows[1]["roi_title"] == "SCL_hyp_01"
    assert rows[0]["note"] == "osteoblast next door"


def test_merge_custom_id_col_numeric_ids_and_gz(tmp_path):
    filled = _filled(tmp_path)
    cells = tmp_path / "cells.tsv.gz"
    with gzip.open(cells, "wt") as fh:
        fh.write("cell\tcall\nc2\ta\n7\tb\n")
    res = R.merge(filled, cells, tmp_path / "out.tsv", id_col="cell")
    assert res["n_merged"] == 1 and res["absent_from_table"] == ["c1"]
    with pytest.raises(UserFixableError, match="id column"):
        R.merge(filled, cells, tmp_path / "out2.tsv")


def test_merge_rejects_verdicts_outside_vocabulary(tmp_path, run_json):
    filled = _filled(tmp_path, verdict="looks fine")
    cells = tmp_path / "cells.tsv"
    cells.write_text("cell_id\tcall\nc1\ta\n")
    with pytest.raises(UserFixableError, match="vocabulary"):
        R.merge(filled, cells, tmp_path / "out.tsv")
    code, res = run_json("roi", "review", "merge", "--sheet", str(filled), "--cells", str(cells),
                         "-o", str(tmp_path / "out.tsv"))
    assert code == 4 and "looks fine" in res["message"]
    assert not (tmp_path / "out.tsv").exists()
    for v in R.VERDICTS:
        filled = _filled(tmp_path, verdict=v)
        assert R.merge(filled, cells, tmp_path / f"ok_{v}.tsv")["n_merged"] == 1


def test_merge_cli_writes_provenance(tmp_path, run_json):
    filled = _filled(tmp_path, verdict="clean")
    cells = tmp_path / "cells.tsv"
    cells.write_text("cell_id\tcall\nc1\ta\nc2\tb\n")
    code, res = run_json("roi", "review", "merge", "--sheet", str(filled), "--cells", str(cells),
                         "-o", str(tmp_path / "cells_verified.tsv"))
    assert code == 0 and res["result"]["n_merged"] == 2
    assert (tmp_path / "cells_verified.verdicts.provenance.json").exists()
    code, res = run_json("roi", "review", "merge", "--sheet", str(filled), "--cells", str(cells),
                         "-o", str(cells))
    assert code == 4


def test_records_store_the_hashes_of_their_inputs(tmp_path, run_json):
    """Both Records of `roi review` hold a sha256 beside each input file, in the form the notebook status reads,
    so the merged table is found older than its basis; a Record written before that is still read."""
    from pathlib import Path

    from cartoagent import tools
    from cartoagent.notebook import status as ST
    root = tmp_path / "rb"
    root.mkdir()
    cat = make_single(tmp_path / "cat")
    gj, sel = _fc(root), _sel(root, SEL)
    code, res = run_json("roi", "review", "build", str(cat), "--geojson", str(gj), "--select", str(sel),
                         "--sheet-cols", "call", "-o", str(root / "rv"))
    assert code == 0, res
    inp = json.loads((root / "rv" / "review.provenance.json").read_text())["inputs"]
    assert inp["select_sha256"] == tools.sha256_file(sel) and inp["geojson_sha256"] == tools.sha256_file(gj)
    assert inp["select"] == str(sel) and inp["geojson"] == str(gj) and "boundaries_sha256" not in inp
    rows = _read(root / "rv" / "verification_sheet.tsv")
    for r in rows:
        r["verdict"] = "clean"
    filled = root / "filled.tsv"
    with open(filled, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]), delimiter="\t")
        w.writeheader()
        w.writerows(rows)
    cells = root / "cells.tsv"
    cells.write_text("cell_id\tcall\nc1\ta\nc2\tb\n")
    code, res = run_json("roi", "review", "merge", "--sheet", str(filled), "--cells", str(cells),
                         "-o", str(root / "cells_verified.tsv"))
    assert code == 0, res
    rec_path = root / "cells_verified.verdicts.provenance.json"
    rec = json.loads(rec_path.read_text())
    inp = rec["inputs"]
    assert inp == {"sheet": str(filled), "cells": str(cells), "sheet_sha256": tools.sha256_file(filled),
                   "cells_sha256": tools.sha256_file(cells)}
    assert sorted(Path(t).name for _, t, _, _ in ST._basis(inp)) == ["cells.tsv", "filled.tsv"]
    assert ST.judgements_older(root) == []
    # the sheet filled in again after the merge: the merged table is older than it
    filled.write_text(filled.read_text().replace("clean", "spillover"))
    notes = [n for n in ST.judgements_older(root) if n["path"] == "cells_verified.tsv"]
    assert len(notes) == 1 and notes[0]["command"] == "roi review"
    assert notes[0]["basis"] == [{"path": "filled.tsv", "detail": "changed"}]
    # a Record written before the hashes were stored is still read: it has no basis, so nothing is reported
    old = dict(rec, inputs={"sheet": str(filled), "cells": str(cells)})
    assert ST._basis(old["inputs"]) == []
    rec_path.write_text(json.dumps(old))
    assert ST.judgements_older(root) == []
