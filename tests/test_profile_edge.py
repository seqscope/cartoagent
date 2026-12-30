"""`cartoagent profile edge` on synthetic Catalogs, offline: the three units, the structures (a file, labels, genes), the
regions, the absolute and the relative shares, every stop, the Record, and where the transcripts of a hexagon come from.
The distance and the sums themselves are tested in lite/tests/test_edge_profile.py."""

import gzip
import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cartoagent import dataset as D, molecules as M, profile_edge as PE, roi as roimod
from cartoagent.commands._profile import edge
from cartoagent.errors import UserFixableError
from cartoagent.tsv import read_tsv
from helpers.catalogs import make_multi, make_single
from helpers.frames import fake_molecules, patch_loaders

RUN = Path(__file__).parent / "data" / "run"
RULE = ["--structure-sigma", "3", "--structure-min-fraction", "0.5", "--tissue-min-density", "0.05",
        "--structure-min-area", "50"]
FILE_BINS = ["--bins", "-20:40:10", "--zones", "in=-20:0,out=10:40", "--compare", "in/out"]


def _molecules(n=20000, seed=1, width=200.0, height=100.0):
    """Molecules over 200 x 100 µm. Left of x = 100 lies the structure: label 0 has probability 0.7 there and 0.1 to the
    right, labels 1 and 2 share the rest 1 : 2. The cells: cluster 1 left, 0 right."""
    rng = np.random.default_rng(seed)
    df = fake_molecules(n, genes=("NPHS1", "UMOD"), layers={"t12-f3": 3, "seg-cell": 2}, cell_id=50,
                        bbox=(0, 0, width, height), seed=seed)
    left = df["x"].to_numpy() < 100
    p0 = np.where(left, 0.7, 0.1)
    for i, (k, p) in enumerate(((0, p0), (1, (1 - p0) / 3), (2, 2 * (1 - p0) / 3)), start=1):
        df[f"t12-f3_K{i}"], df[f"t12-f3_P{i}"] = np.int16(k), p.astype("float32")
    df["seg-cell_K1"], df["seg-cell_P1"] = np.where(left, 1, 0).astype("int16"), np.float32(1)
    df["gene"] = pd.Categorical(np.where(left & (rng.random(n) < 0.9), "NPHS1", "UMOD"), categories=["NPHS1", "UMOD"])
    df.attrs["route"] = "pmtiles"
    return df


def _cut(frame):
    """A loader that returns the rows of `frame` inside the regions asked for, as the real loaders do."""
    def load(ds, rois=None, **kw):
        out = []
        for r in rois or [None]:
            m = np.ones(len(frame), bool) if r is None else roimod.contains_xy(r, frame["x"], frame["y"])
            out.append(frame[m].assign(roi=r.name if r is not None else "all"))
        res = pd.concat(out, ignore_index=True)
        res.attrs = dict(frame.attrs)
        return res
    return load


def _hexes(pitch=5.0):
    x, y = (v.ravel() for v in np.meshgrid(np.arange(2.5, 200, pitch), np.arange(2.5, 100, pitch)))
    p0 = np.where(x < 100, 0.7, 0.1)
    df = pd.DataFrame({"roi": "all", "x": x, "y": y, "topK": np.where(x < 100, 0, 2), "topP": 0.7, 0: p0,
                       1: (1 - p0) / 3, 2: 2 * (1 - p0) / 3})
    df.attrs.update(model="t12-f3", route="fic", source="fake")
    return df


def _cells():
    x, y = (v.ravel() for v in np.meshgrid(np.arange(1, 200, 2.0), np.arange(1, 100, 2.0)))
    k = np.where(x < 100, 1, 0)
    df = pd.DataFrame({"roi": "all", "cell_id": [f"c{i}" for i in range(len(x))], "x": x, "y": y, "K": k, "name": "n"})
    df.attrs.update(cell_model="seg", route="fic", source="fake")
    return df


@pytest.fixture
def toy(tmp_path, monkeypatch, run_json):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    cat = make_single(tmp_path / "toy")
    calls = patch_loaders(monkeypatch, molecules=_cut(_molecules()), hexes=_cut(_hexes()), cells=_cut(_cells()))
    half = tmp_path / "half.geojson"
    roimod.write_roi(half, roimod.rect(-50, -50, 100, 150), "half")

    def roi(name, *box):
        p = tmp_path / f"{name}.geojson"
        roimod.write_roi(p, roimod.rect(*box), name)
        return str(p)

    def run(*args, code=0, out="o", cat=cat, pre=()):
        got, p = run_json(*pre, "profile", "edge", str(cat), "-o", str(tmp_path / out), *args)
        assert got == code, p
        return p["result"] if code == 0 else p["message"]
    said = []
    monkeypatch.setattr(edge.log, "warning", lambda text, *a: said.append(text % a if a else text))
    return {"run": run, "calls": calls, "half": str(half), "roi": roi, "dir": tmp_path, "cat": cat, "said": said}


def _tab(toy, name, out="o"):
    return read_tsv(toy["dir"] / f"{out}.edge.{name}tsv")


def _ratio(t, k, col="log2_ratio"):
    r = t[t["K"] == k]
    assert len(r) == 1
    return float(r[col].iloc[0])


def test_region_file_absolute_and_relative(toy):
    res = toy["run"]("--structure-file", toy["half"], "-l", "t12-f3", "-r", toy["roi"]("A", 60, 0, 160, 50), "-r",
                     toy["roi"]("B", 60, 50, 160, 100), "--exclude-labels", "t12-f3:0", *FILE_BINS)
    c = _tab(toy, "compare.")
    assert set(c["region"]) == {"A", "B"} and set(c["sample"]) == {res["samples"][0]}
    a = c[c["region"] == "A"]
    assert abs(_ratio(a, 0) - np.log2(7)) < 0.02 and np.isnan(_ratio(a, 0, "log2_ratio_rel"))
    assert abs(_ratio(a, 1) - np.log2(0.3 / 0.9)) < 0.02 and abs(_ratio(a, 1, "log2_ratio_rel")) < 0.02
    assert abs(_ratio(a, 1, "log2_ratio_rel") - _ratio(a, 1) + _ratio(a, 1, "log2_ratio_kept")) < 1e-4
    b = _tab(toy, "")
    assert (b["share_of"] == "labelled transcripts").all()
    assert (b["share_of_rel"] == "transcripts without label 0").all()
    assert np.allclose(b.groupby(["region", "bin"])["fraction"].sum(), 1, atol=1e-4)
    g = _tab(toy, "regions.")
    assert np.allclose(g["region_mm2"], 0.005, rtol=0.02) and np.allclose(g["structure_mm2"], 0.002, rtol=0.05)
    assert g["structures"].tolist() == [1, 1] and (g["grid_um"] == 1.25).all()   # 10 / 8
    names = {Path(o).name for o in res["outputs"]}
    assert names == {"o.edge.tsv", "o.edge.labels.tsv", "o.edge.zones.tsv", "o.edge.compare.tsv", "o.edge.regions.tsv",
                     "o.edge.map.A.png", "o.edge.map.B.png", "o.edge.notes.md"}
    assert all(Path(o).exists() for o in res["outputs"])
    rec = json.loads((toy["dir"] / "o.edge.provenance.json").read_text())["params"]
    assert rec["share_of"]["t12-f3"] == {"absolute": "labelled transcripts", "relative": "transcripts without label 0",
                                         "relative_K": [1, 2]}
    assert rec["units"] == "molecules" and rec["compare"] == ["in/out"] and rec["blocks_um"] is None
    note = (toy["dir"] / "o.edge.notes.md").read_text()
    assert "Regions of one section are not independent" in note and "draft names" in note
    # the region itself is read for outlines of a file
    assert toy["calls"]["molecules"][0]["rois"][0].bounds == (60, 0, 160, 50)


def test_structure_made_by_labels_reads_around_the_region(toy):
    res = toy["run"]("--structure-labels", "seg-cell:1", "-l", "t12-f3,seg-cell", "-r", toy["roi"]("A", 60, 20, 140, 80),
                     *RULE, *FILE_BINS)
    # reach 40 + 4 x sigma 3 = 52 µm around the region
    assert np.allclose(toy["calls"]["molecules"][0]["rois"][0].bounds, (8, -32, 192, 132))
    g = _tab(toy, "regions.").iloc[0]
    df = _molecules()
    inside = df["x"].between(60, 140) & df["y"].between(20, 80)
    assert g["units_read"] == int(inside.sum()), "only the units of the region are profiled"
    assert g["signal_inside"] > 0.95 and g["other_inside"] < 0.05
    c = _tab(toy, "compare.")
    assert abs(_ratio(c[c["layer"] == "t12-f3"], 0) - np.log2(7)) < 0.1
    # the structure's own labels are profiled: no stop, a note that names the option, in the Record too
    assert res["structure_labels_profiled"] is True and "--exclude-labels structure" in res["notes"]
    assert any("by construction" in s for s in toy["said"])
    rec = json.loads((toy["dir"] / "o.edge.provenance.json").read_text())
    assert rec["notes"]["structure_labels_profiled"] is True and rec["inputs"]["structure"] == {"labels": ["seg-cell", [1]]}
    gates = {r["key"] for r in rec["params"]["gates"]}
    assert gates == {"structure_sigma_um", "structure_min_fraction", "tissue_min_density", "structure_min_area_um2"}
    assert "log2_ratio_rel" not in c.columns, "relative columns only when asked"


def test_exclude_structure_word_and_params_file(toy):
    f = toy["dir"] / "p.yaml"
    f.write_text("profile_edge:\n  structure_sigma_um: 3\n  structure_min_fraction: 0.5\n  tissue_min_density: 0.05\n"
                 "  structure_min_area_um2: 50\n")
    res = toy["run"]("--structure-factors", "t12-f3:0", "-l", "t12-f3", "--exclude-labels", "structure", "--params", str(f),
                     *FILE_BINS)
    assert res["structure_labels_profiled"] is False and res["share_of"]["t12-f3"]["relative_K"] == [1, 2]
    assert res["regions"][0]["region"] == "all" and Path(toy["dir"] / "o.edge.map.png").exists()


def test_structure_genes(toy):
    res = toy["run"]("--structure-genes", "NPHS1", "-l", "t12-f3", *RULE, *FILE_BINS)
    assert abs(_ratio(_tab(toy, "compare."), 0) - np.log2(7)) < 0.15 and res["regions"][0]["structures"] >= 1


def test_hexagons_weigh_their_transcripts(toy, monkeypatch):
    seen = {}

    def counts(ds, hexes):
        # ten times as many transcripts in the lower half, where label 1 has nothing at all outside
        seen["n"] = len(hexes)
        return np.where(hexes["y"] < 50, 100.0, 10.0), "counts.tsv"
    monkeypatch.setattr(PE, "hexagon_counts", counts)
    res = toy["run"]("--structure-labels", "seg-cell:1", "-l", "t12-f3", "--units", "hexagons", "--structure-sigma", "3",
                     "--structure-min-fraction", "0.5", "--tissue-min-density", "0.05", "--structure-min-area", "50",
                     *FILE_BINS)
    b = _tab(toy, "")
    one = b[b["K"] == 0].iloc[0]
    n_col = 2 * 20                                   # two columns of 20 hexagons in a 10 µm bin
    assert one["bin_molecules"] == n_col and one["bin_count"] == n_col / 2 * 110
    assert np.isclose(one["mass"], 0.7 * one["bin_count"], rtol=1e-4) and (b["units"] == "hexagons").all()
    assert (b["share_of"] == "labelled transcripts").all()
    assert abs(_ratio(_tab(toy, "compare."), 0) - np.log2(7)) < 1e-4 and seen["n"] == 800
    assert toy["calls"]["cells"], "a -cell layer makes the structure from its cells"
    assert "Each hexagon counts its transcripts" in res["notes"]
    # a model as the structure: its own hexagons
    toy["run"]("--structure-labels", "t12-f3:0", "-l", "t12-f3", "--units", "hexagons", "--weight", "top", *RULE,
               *FILE_BINS, out="h")
    t = _tab(toy, "", "h")
    assert np.allclose(t.loc[(t["K"] == 0) & (t["s_mid"] < 0), "fraction"], 1)


def test_cells_are_shares_of_cells(toy):
    res = toy["run"]("--structure-file", toy["half"], "-l", "seg-cell", "--units", "cells", *FILE_BINS)
    b = _tab(toy, "")
    assert (b["share_of"] == "cells").all() and set(b.loc[b["K"] == 1, "fraction"]) == {0.0, 1.0}
    assert (b["bin_count"] == b["bin_molecules"]).all() and "shares are shares of cells" in res["notes"]
    c = _tab(toy, "compare.").set_index("K")
    assert np.isnan(c.loc[1, "log2_ratio"]) and c.loc[1, "note"] == "no cells in out"
    # 1 µm² per cell / 4: amounts per mm2
    assert np.isclose(b.groupby("bin")["per_mm2"].sum().iloc[2], 1e6 / 4, rtol=0.1)


def _holed(n=60000, seed=2):
    """Molecules over 400 x 300 µm; label 0 and cluster 1 in a disc with a hole and in a second piece."""
    df = _molecules(n, seed, 400.0, 300.0)
    x, y = df["x"].to_numpy(), df["y"].to_numpy()
    r = np.hypot(x - 150, y - 150)
    sig = ((r < 80) & (r > 30)) | (np.hypot(x - 320, y - 200) < 40)
    df["t12-f3_K1"], df["seg-cell_K1"] = np.where(sig, 0, 1).astype("int16"), np.where(sig, 1, 0).astype("int16")
    df["t12-f3_K2"] = np.where(sig, 1, 0).astype("int16")
    df["t12-f3_P1"], df["t12-f3_P2"], df["t12-f3_P3"] = (np.float32(v) for v in (0.7, 0.2, 0.1))
    return df


def test_the_structure_file_gives_the_same_distances_back(toy, monkeypatch):
    """A disc with a hole and a second piece, cut by the borders of two regions; holes and all tables come back."""
    patch_loaders(monkeypatch, molecules=_cut(_holed()))
    rois = ["-r", toy["roi"]("A", 60, 60, 240, 230), "-r", toy["roi"]("B", 240, 100, 400, 300)]
    bins = ["--bins", "-40:60:5", "--zones", "in=-40:0,out=0:60", "--compare", "in/out"]
    res = toy["run"]("--structure-labels", "seg-cell:1", "-l", "t12-f3", *rois, *RULE, *bins)
    f = toy["dir"] / "o.edge.structure.geojson"
    assert str(f) in res["outputs"]
    doc = json.loads(f.read_text())
    sample = res["samples"][0]
    assert [x["properties"]["title"] for x in doc["features"]] == [f"structure of {sample}/{r}" for r in "AB"]
    p = doc["features"][0]["properties"]
    assert (p["sample"], p["region"], p["grid_um"]) == (sample, "A", res["grid_um"]) and "catalogId" in p
    rings = [len(q) for q in doc["features"][0]["geometry"]["coordinates"]]
    assert max(rings) == 2 and len(rings) == 2, "the hole is kept, and the second piece within reach is there"
    got = {}
    monkeypatch.setattr(edge.EP, "edge_tables", _spy(got, edge.EP.edge_tables))
    toy["said"].clear()
    back = toy["run"]("--structure-file", str(f), "-l", "t12-f3", *rois, "--grid", str(res["grid_um"]), *bins, out="b")
    assert not any(s.startswith("region") for s in toy["said"]) and "on the tissue that the outline file holds" in back["notes"]
    toy["run"]("--structure-labels", "seg-cell:1", "-l", "t12-f3", *rois, *RULE, *bins, out="o2")
    for r in "AB":
        d, e = got[r]
        near = np.abs(e) <= 60
        assert near.sum() > 5000 and np.abs(d - e)[near].max() < 1e-6
    for t in ("", "zones.", "compare."):
        pd.testing.assert_frame_equal(_tab(toy, t), _tab(toy, t, "b"))
    assert not (toy["dir"] / "b.edge.structure.geojson").exists()
    a, b = _tab(toy, "regions."), _tab(toy, "regions.", "b")
    for col in ("structures", "structure_mm2", "region_mm2", "units_read", "units_kept", "units_used", "units_inside"):
        assert np.allclose(a[col], b[col]), col


def _spy(got, fn):
    def wrapped(pts, d, *a, **k):
        got.setdefault(a[-1]["region"], []).append(d)
        return fn(pts, d, *a, **k)
    return wrapped


def test_outlines_of_another_sample_are_left_out(toy, tmp_path):
    cat = make_multi(tmp_path / "multi")
    sq = {"type": "Polygon", "coordinates": [[[-50, -50], [100, -50], [100, 150], [-50, 150], [-50, -50]]]}
    f = tmp_path / "two.geojson"

    def write(*samples):
        f.write_text(json.dumps({"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": {"title": f"t{i}", "sample": s}, "geometry": sq} for i, s in enumerate(samples)]}))
    write("a", "b", "b")
    res = toy["run"]("--structure-file", str(f), "-l", "t12-f3", "--sample", "all", *FILE_BINS, cat=cat)
    assert [r["structures"] for r in res["regions"]] == [1, 2]
    write("a")
    res = toy["run"]("--structure-file", str(f), "-l", "t12-f3", "--sample", "all", *FILE_BINS, cat=cat)
    assert [r["sample"] for r in res["regions"]] == ["a"] and "belong to other Samples (a)" in res["skipped"][0]["reason"]


def test_a_ratio_needs_one_transcript_in_both_zones(toy, monkeypatch, run_json, capsys):
    """The labels without one stay in the table, with a note, and the figures of the table accept the empty values."""
    df = _molecules()
    df["count"] = np.int32(1)
    left = df["x"].to_numpy() < 100
    df["t12-f3_P3"] = np.where(left, 0, df["t12-f3_P3"]).astype("float32")
    df.loc[np.flatnonzero(left)[:2], "t12-f3_P3"] = np.float32(0.3)          # 0.6 transcripts of label 2 inside
    patch_loaders(monkeypatch, molecules=_cut(df))
    toy["run"]("--structure-file", toy["half"], "-l", "t12-f3", "--bins=-100:100:50", "--zones", "in=-100:0,out=0:100",
               "--compare", "in/out", "--within", "t12-f3:1,2", "--blocks", "25", "--draws", "50")
    c = _tab(toy, "compare.").set_index("K")
    assert c.loc[2, "note"] == "less than one transcript in in" and 0.5 < c.loc[2, "mass_a"] < 0.7
    assert c.loc[2, ["log2_ratio", "log2_ratio_rel", "lo", "hi", "lo_rel", "hi_rel"]].isna().all()
    assert c.loc[[0, 1], "log2_ratio"].notna().all() and c.loc[1, "log2_ratio_rel"] == c.loc[1, "log2_ratio_rel"]
    assert abs(c.loc[1, "log2_ratio_rel"] - c.loc[1, "log2_ratio"] + c.loc[1, "log2_ratio_kept"]) < 1e-4
    assert "less than one transcript in at least one of the two zones has no ratio" in (toy["dir"] / "o.edge.notes.md").read_text()
    table = str(toy["dir"] / "o.edge.compare.tsv")
    for kind, args in (("points", ["--value", "log2_ratio", "--show-n"]),
                       ("forest", ["--estimate", "log2_ratio", "--low", "lo", "--high", "hi"])):
        code, p = run_json("plot", "table", kind, table, "--label", "K", *args, "-o", str(toy["dir"] / kind))
        assert code == 0, p
    code, p = run_json("plot", "profile", str(toy["dir"] / "o.edge.tsv"), "--value", "log2", "-o", str(toy["dir"] / "p"))
    assert code == 0, p


def test_mask_blocks_and_min_count(toy):
    res = toy["run"]("--structure-file", toy["half"], "-l", "t12-f3", "--mask", "seg-cell:1", "--bins=-40:0:10", "--zones",
                     "deep=-40:-20,near=-20:0", "--compare", "deep/near", "--blocks", "25", "--draws", "200", "--seed", "4")
    g = res["regions"][0]
    n = (_molecules()["x"] < 100).sum()
    assert (g["units_read"], g["units_kept"]) == (20000, n) and 0 < g["units_used"] < n
    assert _tab(toy, "regions.")["units_kept"].iloc[0] == n
    c = _tab(toy, "compare.")
    assert (c["n_blocks"] > 4).all() and (c["lo"] <= c["log2_ratio"] + 1e-9).all() and (c["hi"] >= c["log2_ratio"] - 1e-9).all()
    rec = json.loads((toy["dir"] / "o.edge.provenance.json").read_text())["params"]
    assert rec["masks"] == [["seg-cell", [1]]] and (rec["blocks_um"], rec["draws"], rec["seed"]) == (25, 200, 4)
    note = (toy["dir"] / "o.edge.notes.md").read_text()
    assert "It describes this section only, not other sections, animals or patients" in note
    toy["run"]("--structure-file", toy["half"], "-l", "t12-f3", "--min-count", "1e9", *FILE_BINS, out="m")
    c = _tab(toy, "compare.", "m")
    assert c["log2_ratio"].isna().all() and c["note"].str.startswith("fewer than 1e+09 transcripts").all()


def test_hole_and_bbox(toy, caplog, monkeypatch):
    """The molecules in a hole of a region are left out, also with --bbox."""
    from shapely.geometry import Polygon

    def filled(ds, rois=None, **kw):                       # as punkst reads an ROI: by its outer outline
        return _cut(_molecules())(ds, [roimod.Roi(r.name, roimod.exterior_only(r.geom)) for r in rois])
    patch_loaders(monkeypatch, molecules=filled)
    ring = Polygon([(60, 0), (160, 0), (160, 100), (60, 100)], [[(110, 40), (130, 40), (130, 60), (110, 60)]])
    p = toy["dir"] / "holed.geojson"
    p.write_text(json.dumps({"type": "Feature", "properties": {"title": "H"}, "geometry": ring.__geo_interface__}))
    df = _molecules()
    want = df["x"].between(60, 160) & ~(df["x"].between(110, 130) & df["y"].between(40, 60))
    with caplog.at_level("WARNING", logger="cartoagent"):
        res = toy["run"]("--structure-file", toy["half"], "-l", "t12-f3", "-r", str(p), *FILE_BINS)
    assert _tab(toy, "regions.")["units_read"].iloc[0] == int(want.sum())
    hole = int((df["x"].between(110, 130) & df["y"].between(40, 60)).sum())
    assert f"The molecules inside a hole of a region are left out (H: {hole:,})" in res["notes"]
    rec = json.loads((toy["dir"] / "o.edge.provenance.json").read_text())
    assert list(rec["notes"]["holes_left_out"].values()) == [hole]
    assert not any("has a hole" in s for s in toy["said"] + [r.getMessage() for r in caplog.records]), "not the contrary"
    toy["run"]("--structure-file", toy["half"], "-l", "t12-f3", "-r", str(p), "--bbox", "60,0,160,50", *FILE_BINS, out="b")
    assert _tab(toy, "regions.", "b")["units_read"].iloc[0] == int((want & (df["y"] <= 50)).sum())


def test_every_sample(toy, tmp_path):
    cat = make_multi(tmp_path / "multi")
    res = toy["run"]("--structure-file", toy["half"], "-l", "t12-f3", "--sample", "all", *FILE_BINS, cat=cat)
    b = _tab(toy, "")
    assert set(b["sample"]) == {"a", "b"} and set(b["region"]) == {"all"} and res["samples"] == ["a", "b"]
    assert (toy["dir"] / "o.edge.map.a.all.png").exists()
    rec = json.loads((toy["dir"] / "o.edge.provenance.json").read_text())
    assert len(rec["inputs"]["datasets"]) == 2 and "independent" not in res["notes"]


def test_a_region_without_an_edge_is_left_out(toy):
    far = toy["roi"]("far", 150, 0, 200, 100)
    near = toy["roi"]("near", 60, 0, 140, 100)
    common = ["--structure-file", toy["half"], "-l", "t12-f3", "--bins", "-20:20:10"]
    res = toy["run"](*common, "-r", near, "-r", far)
    assert [r["region"] for r in res["regions"]] == ["near"] and res["skipped"][0]["region"] == "far"
    assert "no outline of the structure file lies in it or within 20 µm" in toy["run"](*common, "-r", far, code=4)
    assert "every region was left out" in toy["run"](*common, "-r", far, "-r", toy["roi"]("far2", 160, 0, 200, 90), code=4)
    # an outline beside the region: a warning, and the distances to it are used
    toy["run"]("--structure-file", toy["half"], "-l", "t12-f3", "--bins", "0:80:10", "-r", toy["roi"]("by", 110, 0, 180, 90))
    assert any("region by: no outline of" in s for s in toy["said"])


def test_stops(toy):
    f = ["--structure-file", toy["half"], "-l", "t12-f3"]
    lab = ["--structure-labels", "seg-cell:1", "-l", "t12-f3"]
    run, ok = toy["run"], ["--bins", "-20:40:10"]
    for args, words in (
            (f + ["--bins", "5:1:1"], "--bins needs LO:HI:STEP"),
            (f + ok + ["--zones", "a=3"], "--zones needs NAME=A:B"),
            (f + ok + ["--zones", "a=0:50"], "zone a (0 to 50) reaches beyond --bins (-20 to 40)"),
            (f + ok + ["--zones", "a=0:9", "--compare", "a/b"], "no zone b (there are: a)"),
            (f + ok + ["--exclude-labels", "structure"], "--exclude-labels structure needs --structure-labels"),
            (lab + ok + ["--exclude-labels", "structure"] + RULE, "seg-cell is not a profiled layer"),
            (f + ok + ["--within", "t12-f3:0"], "only one label of t12-f3 is left"),
            (f + ok + ["--exclude-labels", "t12-f3:0,1,2"], "no label of t12-f3 is left"),
            (f + ok + ["--exclude-labels", "t12-f3:0", "--within", "t12-f3:1,2"], "one list per layer; t12-f3 has two"),
            (f + ok + ["--exclude-labels", "t12-f3:7"], "outside 0..2"),
            (lab + ok, "missing value profile_edge.structure_sigma_um: pass --structure-sigma VALUE"),
            (f + ok + ["--tissue-min-density", "1"], "--tissue-min-density belongs to structures made by labels"),
            (["--structure-labels", "seg-cell:9", "-l", "t12-f3"] + ok + RULE, "outside 0.."),
            (f + ok + ["--draws", "5"], "belong to --blocks"),
            (f + ok + ["--units", "cells"], "--units cells needs a -cell layer, and t12-f3"),
            (["--structure-file", toy["half"], "-l", "seg-cell", "--units", "hexagons"] + ok,
             "--units hexagons needs a model layer, and seg-cell is a layer of cells"),
            (f + ok + ["--units", "hexagons", "--mask", "seg-cell:1"], "--mask is a rule per molecule"),
            (["--structure-genes", "UMOD", "-l", "t12-f3", "--units", "hexagons"] + ok + RULE, "counts molecules"),
            (["--structure-labels", "seg-cell:0,1", "-l", "t12-f3"] + ok + RULE, "no edge found"),
            (f + ["--bins", "500:600:50"], "no unit lies within the bins")):
        got = run(*args, code=4)
        assert words in got, (words, got)
    line = toy["dir"] / "line.geojson"
    line.write_text(json.dumps({"type": "Feature", "properties": {}, "geometry": {
        "type": "LineString", "coordinates": [[0, 0], [5, 5]]}}))
    got = run("--structure-file", str(line), "-l", "t12-f3", *ok, code=4)
    assert "LineString" in got or "holds no polygon" in got


def test_dry_run_writes_nothing(toy):
    res = toy["run"]("--structure-file", toy["half"], "-l", "t12-f3", *FILE_BINS, pre=("--dry-run",))
    assert res["dry_run"] and not list(toy["dir"].glob("o.edge*"))


# ---------------------------------------------------------------- the transcripts of a hexagon

@pytest.fixture
def run_dir(tmp_path, monkeypatch):
    """The toy Run directory with a hexagon results table of three hexagons."""
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    shutil.copytree(RUN, tmp_path / "run")
    sd = tmp_path / "run" / "fic" / "samples" / "rep1"
    with gzip.open(sd / "rep1.t12_f3.results.tsv.gz", "wt") as fh:
        fh.write("x\ty\ttopK\ttopP\t0\t1\t2\n6.0000\t6.0000\t0\t0.8\t0.8\t0.2\t0\n18.0000\t6.0000\t1\t1\t0\t1\t0\n"
                 "12.0000\t16.3923\t2\t0.5\t0.25\t0.25\t0.5\n")
    return tmp_path / "run", sd


def test_hexagon_counts_from_the_run(run_dir):
    root, sd = run_dir
    ds = D.open_dataset(str(root))
    hx = M.load_hexes(ds, model="t12-f3", source="fic")
    # the units the model was fitted on: key x y features transcripts then the genes; other order, one more hexagon
    (sd / "rep1.hex_12.txt").write_text("b\t18.0000\t6.0000\t2\t70\t0 60\t1 10\nz\t30.0\t6.0\t1\t9\t0 9\n"
                                        "a\t6.0000\t6.0000\t1\t30\t0 30\nc\t12.0000\t16.3923\t1\t50\t1 50\n")
    (sd / "rep1.hex_12.json").write_text(json.dumps({"icol_x": 1, "icol_y": 2, "offset_data": 3, "n_modalities": 1}))
    n, src = PE.hexagon_counts(ds, hx)
    assert n.tolist() == [30, 70, 50] and src.endswith("rep1.hex_12.txt")
    pts, _ = PE.hexagon_points(ds, hx, "t12-f3")
    assert np.allclose(pts.weights["t12-f3"].mass(np.zeros(3, int), 1, 3), [[24 + 12.5, 6 + 70 + 12.5, 25]])
    # the statistics of the fit come first
    stats = sd / "rep1.t12_f3.unsorted.unit_stats.tsv"
    stats.write_text("#random_key\tx\ty\ttotal_count\tresidual\tentropy\nc\t12.0000\t16.3923\t5\t1\t1\n"
                     "a\t6.0000\t6.0000\t3\t1\t1\nb\t18.0000\t6.0000\t7\t1\t1\n")
    n, src = PE.hexagon_counts(ds, hx)
    assert n.tolist() == [3, 7, 5] and src.endswith("unit_stats.tsv")
    # a hexagon without a count, two at one place: a stop that names the way out
    stats.write_text("#random_key\tx\ty\ttotal_count\na\t6\t6\t3\nb\t18\t6\t7\n")
    with pytest.raises(UserFixableError, match="no count for 1 of 3 hexagons of t12-f3; use --units molecules"):
        PE.hexagon_counts(ds, hx)
    stats.write_text("#random_key\tx\ty\ttotal_count\na\t6\t6\t3\nb\t6\t6\t7\n")
    with pytest.raises(UserFixableError, match="two hexagons lie at one place"):
        PE.hexagon_counts(ds, hx)


def test_hexagons_without_a_count_stop(run_dir):
    root, sd = run_dir
    ds = D.open_dataset(str(root))
    hx = M.load_hexes(ds, model="t12-f3", source="fic")
    for f in ("rep1.hex_12.txt", "rep1.hex_12.json"):
        (sd / f).unlink()
    with pytest.raises(UserFixableError, match="no transcript count of the hexagons.*--units molecules"):
        PE.hexagon_counts(ds, hx)
    hx.attrs["route"] = "pmtiles"
    with pytest.raises(UserFixableError, match="does not store how many transcripts.*--units molecules"):
        PE.hexagon_counts(ds, hx)


def test_structure_polygons(tmp_path):
    """Outlines of one name stay apart, an invalid one is repaired, a hole stays a hole."""
    sq = [[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]
    bow = [[20, 0], [30, 10], [30, 0], [20, 10], [20, 0]]
    p = tmp_path / "s.geojson"
    p.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"title": "a"}, "geometry": {"type": "Polygon", "coordinates": [
            sq, [[4, 4], [6, 4], [6, 6], [4, 6], [4, 4]]]}},
        {"type": "Feature", "properties": {"title": "a"}, "geometry": {"type": "Polygon", "coordinates": [bow]}}]}))
    got = PE.structure_polygons(p)
    assert [len(q) for q in got] == [2, 1, 1] and all(np.array_equal(r[0], r[-1]) for q in got for r in q)
