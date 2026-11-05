"""`cartoagent roi export`: the collaborator package (MANIFEST.json, README.md with the UNSENT draft). Offline,
on a synthetic local Catalog."""

import json

import pytest
from shapely.ops import unary_union

from cartoagent import roi as roimod
from cartoagent.commands._roi import export as E

from helpers.catalogs import make_single


@pytest.fixture
def pkg(tmp_path, run_json):
    cat = make_single(tmp_path / "cat")
    code, res = run_json("roi", "make", "--circle", "30", "20", "8", "--circle", "70", "25", "5", "--name", "glom",
                         "--catalog-id", "toy-single", "-o", str(tmp_path / "roi" / "glom"))
    assert code == 0, res
    drawn = tmp_path / "drawn.geojson"
    roimod.write_roi(drawn, roimod.rect(10, 5, 40, 30), "lesion", catalog_id="toy-single")
    lim = tmp_path / "lim.md"
    lim.write_text("# Limitations\n- class A merges two cell types\n  (measured 60/40)\n- counts are a lower bound\n")
    asks = tmp_path / "asks.md"
    asks.write_text("1. re-segment the lesion\n2. call cell types in the circles\n")
    return {"cat": cat, "rois": [tmp_path / "roi" / "glom.rois.geojson", drawn], "lim": lim, "asks": asks,
            "out": tmp_path / "pkg"}


def _export(run_json, pkg, *extra):
    args = ["roi", "export", str(pkg["cat"])]
    for r in pkg["rois"]:
        args += ["-r", str(r)]
    return run_json(*args, "--limitations", str(pkg["lim"]), "--asks", str(pkg["asks"]), "-o", str(pkg["out"]),
                    *extra)


def test_export_manifest_and_readme(run_json, pkg):
    code, res = _export(run_json, pkg)
    assert code == 0, res
    assert res["result"]["sent"] is False and res["result"]["n_rois"] == 3
    out = pkg["out"]
    man = json.loads((out / "MANIFEST.json").read_text())
    assert man["dataset"]["id"] == "toy-single" and man["dataset"]["model"] == "t12-f3"
    assert man["dataset"]["sample"] and man["dataset"]["catalog_url"].endswith("catalog.yaml")
    assert man["coordinate_frame"] == "Catalog µm; CartoScope shows these as EPSG:3857 metres"
    assert man["known_limitations"] == ["class A merges two cell types (measured 60/40)", "counts are a lower bound"]
    assert man["asks"] == ["re-segment the lesion", "call cell types in the circles"]
    files = {f["file"]: f for f in man["files"]}
    assert set(files) == {"rois/glom.rois.geojson", "rois/drawn.geojson"}
    for f in pkg["rois"]:
        rois = roimod.load_rois(f)
        e = files[f"rois/{f.name}"]
        assert e["bbox"] == [round(v, 4) for v in unary_union([r.geom for r in rois]).bounds]
        assert e["area_um2"] == pytest.approx(unary_union([r.geom for r in rois]).area, abs=0.01)
        assert e["n_features"] == len(rois)
        for feat, r in zip(e["features"], rois):
            assert feat["title"] == r.name and feat["bbox"] == [round(v, 4) for v in r.geom.bounds]
        assert (out / "rois" / f.name).read_bytes() == f.read_bytes()
    g = files["rois/glom.rois.geojson"]["derived_from"]
    assert g["kind"] == "roi make" and g["params"]["name"] == "glom"
    assert files["rois/drawn.geojson"]["derived_from"]["kind"] == "unknown"
    readme = (out / "README.md").read_text()
    assert "UNSENT" in readme and "- [x] exported" in readme and "- [ ] sent" in readme
    assert "- [ ] verified" in readme and "- [ ] reviewed" in readme
    assert readme.index("Known limitations") < readme.index("## Files")
    assert "1. re-segment the lesion" in readme
    assert (out / "export.provenance.json").exists()


def test_export_refuses_overwrite_without_force(run_json, pkg):
    assert _export(run_json, pkg)[0] == 0
    code, res = _export(run_json, pkg)
    assert code == 4 and "--force" in res["message"]
    assert _export(run_json, pkg, "--force")[0] == 0


def test_missing_file_exits_4(run_json, pkg, tmp_path):
    pkg["rois"] = pkg["rois"] + [tmp_path / "nope.geojson"]
    code, res = _export(run_json, pkg)
    assert code == 4 and "nope.geojson" in res["message"]
    assert not pkg["out"].exists()


def test_empty_file_refused(run_json, pkg, tmp_path):
    empty = tmp_path / "empty.geojson"
    empty.write_text("")
    pkg["rois"] = [empty]
    assert _export(run_json, pkg)[0] == 4
    nofeat = tmp_path / "nofeat.geojson"
    nofeat.write_text(json.dumps({"type": "FeatureCollection", "features": []}))
    pkg["rois"] = [nofeat]
    code, res = _export(run_json, pkg)
    assert code == 4 and "no features" in res["message"]


def test_duplicate_titles_refused(run_json, pkg, tmp_path):
    dup = tmp_path / "other" / "lesion2.geojson"
    roimod.write_roi(dup, roimod.rect(0, 0, 5, 5), "lesion")
    pkg["rois"] = pkg["rois"] + [dup]
    code, res = _export(run_json, pkg)
    assert code == 4 and "lesion" in res["message"]
    same = tmp_path / "same.geojson"
    same.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"title": "x"}, "geometry": roimod.rect(0, 0, 1, 1).__geo_interface__},
        {"type": "Feature", "properties": {"title": "x"}, "geometry": roimod.rect(2, 2, 3, 3).__geo_interface__}]}))
    pkg["rois"] = [same]
    assert _export(run_json, pkg)[0] == 4


def test_items_and_provenance_lookup(tmp_path):
    md = tmp_path / "x.md"
    md.write_text("just one paragraph\nof text\n")
    assert E._items(md, "asks") == ["just one paragraph of text"]
    (tmp_path / "set.rois.provenance.json").write_text(json.dumps(
        {"argv": ["cartoagent", "--json", "roi", "detect", "-d", "x"], "params": {"min_frac": 0.5},
         "inputs": {"layer": "t12-f3"}}))
    f = tmp_path / "set.roi_01.geojson"
    f.write_text("{}")
    d = E.derived_from(f)
    assert d["kind"] == "roi detect" and d["params"] == {"min_frac": 0.5} and d["inputs"] == {"layer": "t12-f3"}
    assert E.provenance_for(tmp_path / "set.rois.geojson").name == "set.rois.provenance.json"


def test_provenance_found_in_parent_folder_by_outputs(tmp_path):
    rv = tmp_path / "rv"
    (rv / "per_roi").mkdir(parents=True)
    f = rv / "per_roi" / "00_A_1.geojson"
    f.write_text("{}")
    other = rv / "per_roi" / "01_B_1.geojson"
    other.write_text("{}")
    (rv / "review.provenance.json").write_text(json.dumps(
        {"argv": ["cartoagent", "roi", "review", "build", "x", "-o", "rv"], "params": {"order": "abut"},
         "outputs": ["results/rv/per_roi/00_A_1.geojson", "results/rv/rois_native.json"]}))
    assert E.provenance_for(f) == rv / "review.provenance.json"
    d = E.derived_from(f)
    assert d["kind"] == "roi review" and d["note"] and d["provenance"] == "../review.provenance.json"
    assert E.derived_from(other)["kind"] == "unknown"        # not among the outputs
