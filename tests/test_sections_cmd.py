"""`cartoagent sections detect|pin|catalog` through the CLI, offline, on synthetic Catalog inputs.

Each source adapter of cartoagent.sections_io gets two separate tissue blobs and must find two sections: hexagon
centres (hex, the point-lattice path; load_hexes faked), a raster PMTiles (raster_resample faked: it writes the PNG
go-pmtiles would give), cell centroids (load_cells faked) and a user .npz (with an origin, and on the two-signal
path). The ROIs written must reload and lie in the Catalog frame. Then the exit codes: 3 on review flags, 4 on a
missing value, 4 on a pin disagreement, 4 on each catalog refusal.

The detection values in PARAMS are TEST CONSTANTS (the values carto-ops' profiles declared and tests/test_sections.py
uses), passed through a Parameter file as a Runbook would; the package has no defaults for them.

A network smoke test runs `sections detect` on a public Catalog named by CARTOAGENT_SECTIONS_SMOKE (DATASET[:SAMPLE]);
it is skipped when that is not set, since no multi-section Catalog is pinned here.
"""

import json
import os

import numpy as np
import pandas as pd
import pytest
import yaml
from PIL import Image

from cartoagent import raster as rastmod, roi as roimod, sections_io as sio
from cartoagent.commands import sections as cmd
from helpers.catalogs import make_single
from helpers.frames import patch_loaders

PARAMS = {"sections": {
    "detect_open_px": 0, "detect_close_px": 0, "detect_fill_holes": True, "detect_erode_px": 0,
    "detect_min_area_um2": 30000.0, "detect_row_gap_um": 400.0, "detect_extent_thresh": 0.25,
    "detect_core_ratio": 0.25, "detect_merge_gap_um": -1.0, "detect_merge_min_jump": 1.5,
    "detect_merge_diameter_um": 1200.0, "detect_merge_touch_um": 50.0, "detect_merge_size_frac": 0.0,
    "detect_merge_max_area_mult": 1.4, "detect_merge_frag_reach_um": 0.0, "detect_merge_absorb_frac": 0.0,
    "lattice_share": 0.8, "split_mult": 3.0, "split_disc_pitch": 5.5, "split_occ": 0.9, "split_core_ratio": 0.5,
    "flag_frag_frac": 0.25, "flag_pair_mult": 1.8, "flag_reach_um": 200.0,
    "count_valley_bins": 200, "count_valley_sigma": 2.0, "count_valley_min_peak": 0.05, "count_valley_depth": 0.5}}

BLOBS = ((700.0, 750.0), (2300.0, 750.0))      # two discs of radius 400 µm, 800 µm of glass between them
RADIUS = 400.0


@pytest.fixture
def pfile(tmp_path):
    p = tmp_path / "params" / "sections.yaml"
    p.parent.mkdir()
    p.write_text(yaml.safe_dump(PARAMS))
    return str(p)


@pytest.fixture
def cat(tmp_path, checkout):
    """make_single Catalog with a 3000 x 1500 µm bbox (hex model t12-f3, cell model seg, basemaps sge and dapi)."""
    folder = make_single(tmp_path / "cat")
    (folder / "metainfo.yaml").write_text(yaml.safe_dump({
        "size": {"xmin": "0", "ymin": "0", "xmax": "3000", "ymax": "1500"}, "N": {"n_genes": 2, "n_count": 30.0}}))
    return folder


def _in_blob(x, y):
    return np.zeros(len(x), bool) | np.any([np.hypot(x - cx, y - cy) <= RADIUS for cx, cy in BLOBS], axis=0)


def hex_frame(pitch=18.0):
    """Hexagon centres (pointy-top lattice) inside the two discs, in the layout of molecules.load_hexes."""
    rows = np.arange(0, 1600 / (pitch * np.sqrt(3) / 2))
    xs, ys = [], []
    for r in rows:
        x = np.arange(0, 3000, pitch) + (r % 2) * pitch / 2
        y = np.full(len(x), r * pitch * np.sqrt(3) / 2)
        xs.append(x)
        ys.append(y)
    x, y = np.concatenate(xs), np.concatenate(ys)
    keep = _in_blob(x, y)
    df = pd.DataFrame({"roi": "all", "x": x[keep], "y": y[keep], "topK": 0, "topP": 1.0, 0: 1.0, 1: 0.0, 2: 0.0})
    df.attrs.update(model="t12-f3", source="fake")
    return df


def _check_rois(out, n, catalog_frame=True):
    rois = roimod.load_rois(f"{out}.sections.rois.geojson")
    assert [r.name for r in rois] == [f"S{i:02d}" for i in range(1, n + 1)]
    for r, (cx, cy) in zip(rois, BLOBS):
        if catalog_frame:
            assert roimod.contains_xy(r, np.array([cx]), np.array([cy]))[0], (r.name, r.bounds)
            assert abs(r.area - np.pi * RADIUS ** 2) / (np.pi * RADIUS ** 2) < 0.15, r.area
        single = json.loads(open(f"{out}.{r.name}.geojson").read())
        assert single["title"] == r.name and single["geometry"]["geometry"]["type"] == "MultiPolygon"
    return rois


# ---------------------------------------------------------------- adapters

def test_parse_source():
    assert sio.parse_source("auto") == ("auto", None)
    assert sio.parse_source("hex:t12-f48") == ("hex", "t12-f48")
    assert sio.parse_source("raster") == ("raster", None)
    assert sio.parse_source("npz:a/b.npz") == ("npz", ("a/b.npz", None))
    assert sio.parse_source("npz:a/b.npz:mid") == ("npz", ("a/b.npz", "mid"))
    with pytest.raises(Exception):
        sio.parse_source("molecules")


def test_hex_source_two_sections_review_flags_exit_3(cat, pfile, tmp_path, monkeypatch, run_json):
    calls = patch_loaders(monkeypatch, hexes=hex_frame())
    out = tmp_path / "res" / "hex"
    code, js = run_json("sections", "detect", str(cat), "--params", pfile, "-o", str(out))
    assert calls["hexes"], "auto picks the hexagons of the hex model"
    assert code == 3, js
    assert js["choices"] == ["accept", "pin a grouping", "stop"]
    res = js["result"]
    assert res["status"] == "review-needed" and res["source"] == "hex:t12-f3" and res["path"] == "points"
    assert res["n_sections"] == 2
    assert {f["flag"] for f in res["flags"]} == {"split_check_not_run"}      # a slide of <= 2 sections
    for suffix in ("components.tsv", "sections.tsv", "sections.npz", "review.png", "sections_review.tsv",
                   "hexagons.tsv", "sections.provenance.json"):
        assert (tmp_path / "res" / f"hex.{suffix}").exists(), suffix
    _check_rois(out, 2)
    hx = pd.read_csv(f"{out}.hexagons.tsv", sep="\t")
    assert len(hx) == len(hex_frame()) and set(hx["section_id"]) == {"S01", "S02"}
    assert (hx.loc[hx["x"] < 1500, "section_id"] == "S01").all()
    prov = json.loads((tmp_path / "res" / "hex.sections.provenance.json").read_text())
    assert any(g["key"] == "split_mult" and g["origin"] == "params-file" for g in prov["params"]["gates"])

    code, js = run_json("sections", "detect", str(cat), "--source", "hex:t12-f3", "--params", pfile,
                        "--accept-flags", "-o", str(out))
    assert code == 0, js
    assert js["result"]["status"] == "flags-accepted"


def test_raster_source_two_blobs(cat, pfile, tmp_path, monkeypatch, run_json):
    seen = {}

    def fake_resample(ref, bounds, size, out_png, zoom=None, resample="nearest", background=(0, 0, 0)):
        seen.update(ref=str(ref), bounds=list(bounds), size=list(size), resample=resample)
        w, h = size
        px = (bounds[2] - bounds[0]) / w
        xc = bounds[0] + (np.arange(w) + 0.5) * px
        yc = bounds[1] + (np.arange(h) + 0.5) * px          # row 0 = ymin, as raster_resample writes it
        X, Y = np.meshgrid(xc, yc)
        img = np.zeros((h, w, 3), np.uint8)
        img[_in_blob(X.ravel(), Y.ravel()).reshape(h, w)] = (30, 200, 60)
        Image.fromarray(img).save(out_png)
        return {"path": str(out_png), "zoom": 9, "native_um_per_px": 20.0, "um_per_px": px}

    monkeypatch.setattr(rastmod, "raster_resample", fake_resample)
    out = tmp_path / "res" / "ras"
    code, js = run_json("sections", "detect", str(cat), "--source", "raster:dapi", "--min-count", "100",
                        "--params", pfile, "-o", str(out))
    assert code == 0, js
    res = js["result"]
    assert seen["ref"].endswith("dapi.pmtiles") and seen["resample"] == "box"
    assert res["status"] == "detected" and res["n_sections"] == 2 and res["path"] == "density"
    assert res["um_per_bin"] == 25.0
    assert res["signal_in_sections"] == pytest.approx(1.0)
    gate = {g["key"]: g for g in res["gates"]}
    assert gate["detect_min_count"]["origin"] == "flag" and gate["um_per_bin"]["origin"] == "default"
    s1 = res["sections"][0]
    assert s1["section_id"] == "S01"
    assert s1["centroid_x_um"] == pytest.approx(BLOBS[0][0], abs=30)
    assert s1["centroid_y_um"] == pytest.approx(BLOBS[0][1], abs=30)
    assert (tmp_path / "res" / "ras.mask.png").exists() and (tmp_path / "res" / "ras.raster.png").exists()
    with np.load(f"{out}.sections.npz") as f:
        assert list(f["origin_um"]) == res["origin_um"]
    _check_rois(out, 2)


def test_cells_source(cat, pfile, tmp_path, monkeypatch, run_json):
    rng = np.random.default_rng(0)
    x, y = rng.uniform(0, 3000, 120000), rng.uniform(0, 1500, 120000)
    keep = _in_blob(x, y)
    cells = pd.DataFrame({"roi": "all", "cell_id": [f"c{i}" for i in range(keep.sum())], "x": x[keep],
                          "y": y[keep], "K": 0, "name": "0"})
    cells.attrs.update(cell_model="seg", source="fake")
    patch_loaders(monkeypatch, cells=cells)
    out = tmp_path / "res" / "cells"
    code, js = run_json("sections", "detect", str(cat), "--source", "cells", "--min-count", "1", "--close-px", "3",
                        "--params", pfile, "-o", str(out))
    assert code == 0, js
    assert js["result"]["source"] == "cells:seg" and js["result"]["n_sections"] == 2
    _check_rois(out, 2)


def _npz(path, origin=None, um=25.0):
    d = np.zeros((70, 140), np.int32)
    yy, xx = np.mgrid[0:70, 0:140]
    for cx, cy in ((30, 35), (100, 35)):
        d[np.hypot(xx - cx, yy - cy) <= 16] = 40
    extra = {} if origin is None else {"origin_um": np.asarray(origin, float)}
    np.savez(path, density=d, um_per_bin=np.float64(um), **extra)
    return d


def test_npz_source_origin_and_no_dataset(pfile, tmp_path, run_json, checkout):
    f = tmp_path / "slide.npz"
    _npz(f, origin=(1000.0, 2000.0))
    out = tmp_path / "res" / "npz"
    code, js = run_json("sections", "detect", "--source", f"npz:{f}", "--min-count", "5", "--params", pfile,
                        "-o", str(out))
    assert code == 0, js
    res = js["result"]
    assert res["dataset"] is None and res["n_sections"] == 2 and res["origin_um"] == [1000.0, 2000.0]
    assert res["sections"][0]["centroid_x_um"] == pytest.approx(1000 + 30.5 * 25, abs=5)
    assert res["sections"][0]["centroid_y_um"] == pytest.approx(2000 + 35.5 * 25, abs=5)
    rois = roimod.load_rois(f"{out}.sections.rois.geojson")
    assert rois[0].bounds[0] >= 1000 and rois[0].bounds[1] >= 2000
    comp = pd.read_csv(f"{out}.components.tsv", sep="\t")
    assert comp["centroid_x_um"].min() > 1000


def test_npz_two_signal_path(pfile, tmp_path, run_json, checkout):
    ext = np.zeros((70, 140))
    cores = np.zeros((70, 140), np.int32)
    yy, xx = np.mgrid[0:70, 0:140]
    ext[(np.hypot(xx - 30, yy - 35) <= 16) | (np.hypot(xx - 100, yy - 35) <= 16)] = 1.0
    cores[(np.hypot(xx - 30, yy - 35) <= 8) | (np.hypot(xx - 100, yy - 35) <= 8)] = 3
    f = tmp_path / "two.npz"
    np.savez(f, extent=ext, cells=cores, um_per_bin=np.float64(25.0))
    code, js = run_json("sections", "detect", "--source", f"npz:{f}:extent", "--cores", "cells", "--params", pfile,
                        "-o", str(tmp_path / "res" / "two"))
    assert code == 0, js
    assert js["result"]["path"] == "extent" and js["result"]["n_sections"] == 2


def test_min_count_auto_reads_the_valley(pfile, tmp_path, run_json, checkout):
    rng = np.random.default_rng(1)
    d = rng.poisson(2, (70, 140)).astype(np.int32)              # a lawn of low counts over the whole chip
    yy, xx = np.mgrid[0:70, 0:140]
    for cx, cy in ((30, 35), (100, 35)):
        m = np.hypot(xx - cx, yy - cy) <= 16
        d[m] = rng.poisson(200, m.sum())
    f = tmp_path / "lawn.npz"
    np.savez(f, density=d, um_per_bin=np.float64(25.0))
    code, js = run_json("sections", "detect", "--source", f"npz:{f}", "--min-count-auto", "--params", pfile,
                        "-o", str(tmp_path / "res" / "lawn"))
    assert code == 0, js
    res = js["result"]
    assert res["n_sections"] == 2 and 5 < res["min_count_auto"] < 200


# ---------------------------------------------------------------- refusals

def test_missing_value_exits_4(cat, tmp_path, monkeypatch, run_json):
    f = tmp_path / "slide.npz"
    _npz(f)
    code, js = run_json("sections", "detect", "--source", f"npz:{f}", "--min-count", "5", "-o",
                        str(tmp_path / "res" / "x"))
    assert code == 4 and "sections.detect_" in js["message"], js
    calls = patch_loaders(monkeypatch, hexes=hex_frame())
    code, js = run_json("sections", "detect", str(cat), "--source", "hex", "--open-px", "0", "-o",
                        str(tmp_path / "res" / "y"))
    assert code == 4 and "sections." in js["message"], js
    assert not calls["hexes"], "values are checked before any data is read"


def test_hex_refuses_min_count_and_npz_needs_bin(cat, pfile, tmp_path, run_json):
    code, js = run_json("sections", "detect", str(cat), "--source", "hex", "--min-count", "3", "--params", pfile,
                        "-o", str(tmp_path / "res" / "x"))
    assert code == 4 and "every hexagon" in js["message"]
    f = tmp_path / "nobin.npz"
    np.savez(f, density=np.zeros((10, 10)))
    code, js = run_json("sections", "detect", "--source", f"npz:{f}", "--min-count", "5", "--params", pfile,
                        "-o", str(tmp_path / "res" / "z"))
    assert code == 4 and "um_per_bin" in js["message"]
    code, js = run_json("sections", "detect", "--source", "raster", "--params", pfile, "-o", str(tmp_path / "w"))
    assert code == 4 and "DATASET" in js["message"]


def test_min_count_flags_are_exclusive(tmp_path, run_json):
    code, _ = run_json("sections", "detect", "--source", "npz:x.npz", "--min-count", "3", "--min-count-auto",
                       "-o", str(tmp_path / "x"))
    assert code == 2


# ---------------------------------------------------------------- pin and catalog

@pytest.fixture
def detected(pfile, tmp_path, run_json, checkout):
    f = tmp_path / "slide.npz"
    _npz(f, origin=(0.0, 0.0))
    out = tmp_path / "res" / "det"
    code, js = run_json("sections", "detect", "--source", f"npz:{f}", "--min-count", "5", "--params", pfile,
                        "-o", str(out))
    assert code == 0, js
    return out


def test_pin_agrees_and_disagrees(detected, pfile, tmp_path, run_json):
    ok = tmp_path / "groups_ok.txt"
    ok.write_text("# every component is its own section\n")
    code, js = run_json("sections", "pin", "--fixture", f"{detected}.sections.npz", "--groups", str(ok),
                        "--params", pfile)
    assert code == 0, js
    assert js["result"]["status"] == "agree" and js["result"]["agree"] == js["result"]["pairs"] == 1
    bad = tmp_path / "groups_bad.txt"
    bad.write_text("1,2\n")
    code, js = run_json("sections", "pin", "--fixture", f"{detected}.sections.npz", "--groups", str(bad),
                        "--params", pfile)
    assert code == 4, js
    assert js["result"]["disagree"] == [{"i": 1, "j": 2, "reviewed": "same", "merged": "different"}]
    code, js = run_json("sections", "pin", "--fixture", f"{detected}.sections.npz", "--groups", str(ok))
    assert code == 4 and "sections.detect_merge_gap_um" in js["message"]
    garbage = tmp_path / "groups_garbage.txt"
    garbage.write_text("one,two\n")
    code, _ = run_json("sections", "pin", "--fixture", f"{detected}.sections.npz", "--groups", str(garbage),
                       "--params", pfile)
    assert code == 4


def _mapping(path, rows):
    pd.DataFrame(rows, columns=["detection", "ref_id", "status", "confidence", "notes"]).to_csv(
        path, sep="\t", index=False)
    return str(path)


def test_catalog_and_reference_rois(detected, tmp_path, run_json):
    m = _mapping(tmp_path / "map.tsv", [["S01", "7", "mapped", "high", ""], ["S02", "8", "mapped", "", "edge"]])
    out = tmp_path / "res" / "catalog.tsv"
    code, js = run_json("sections", "catalog", "--sections", f"{detected}.sections.tsv", "--mapping", m,
                        "--rois", f"{detected}.sections.rois.geojson", "-o", str(out))
    assert code == 0, js
    res = js["result"]
    assert res["n_reference"] == 2 and res["n_excluded"] == 0
    assert (tmp_path / "res" / "catalog.excluded.tsv").exists()
    rois = roimod.load_rois(res["rois_geojson"])
    assert [r.name for r in rois] == ["ref_7", "ref_8"]
    assert os.path.exists(res["rois"]["7"])


@pytest.mark.parametrize("rows, words", [
    ([["S01", "7", "mapped", "", ""]], "no mapping row"),
    ([["S01", "7", "mapped", "", ""], ["S01", "8", "mapped", "", ""], ["S02", "9", "mapped", "", ""]], "twice"),
    ([["S01", "7", "mapped", "", ""], ["S02", "7", "mapped", "", ""]], "over-split"),
    ([["S01", "7", "mapped", "", ""], ["S02", "3", "debris", "", ""]], "debris"),
    ([["S01", "7", "mapped", "", ""], ["S09", "8", "mapped", "", ""]], "unknown detection"),
])
def test_catalog_refusals(detected, tmp_path, run_json, rows, words):
    m = _mapping(tmp_path / "map.tsv", rows)
    code, js = run_json("sections", "catalog", "--sections", f"{detected}.sections.tsv", "--mapping", m,
                        "-o", str(tmp_path / "res" / "c.tsv"))
    assert code == 4 and words in js["message"], js


def test_no_dataset_values_in_the_command():
    """Every detection flag defaults to None (ADR 0006); the only code default is the CONVENTION bin."""
    import argparse
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers()
    cmd.register(sub)
    det = sub.choices["sections"]._subparsers._group_actions[0].choices["detect"]
    keys = set(cmd.FIELDS) | set(cmd.sc.POINT_KEYS) | {"count_valley_" + k for k in cmd.sc.VALLEY_KEYS}
    for a in det._actions:
        if a.dest in keys:
            assert a.default is None, a.dest


# ---------------------------------------------------------------- network

@pytest.mark.network
def test_network_smoke(tmp_path, run_json, checkout):
    spec = os.environ.get("CARTOAGENT_SECTIONS_SMOKE")
    params = os.environ.get("CARTOAGENT_SECTIONS_SMOKE_PARAMS")
    if not spec or not params:
        pytest.skip("set CARTOAGENT_SECTIONS_SMOKE=DATASET[:SAMPLE] (a public multi-section Catalog) and "
                    "CARTOAGENT_SECTIONS_SMOKE_PARAMS=<Parameter file> to run")
    ds, _, sample = spec.partition(":")
    args = ["sections", "detect", ds] + (["-s", sample] if sample else []) + ["--params", params, "--accept-flags",
                                                                             "-o", str(tmp_path / "smoke")]
    code, js = run_json(*args)
    assert code == 0, js
    assert js["result"]["n_sections"] >= 2
