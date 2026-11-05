"""cartoagent.tissue.figures and `cartoagent tissue-domains figures` on the synthetic end-to-end run of
test_tissue_pipeline (offline: mocked residue fits, no punkst).

  - the CLI on a finished run: overview.{pdf,png} with four panels, its caption and message, provenance; the synthetic
    programs have no core genes, so nothing is program supported and no zooms figure is written
  - a copy of the home stage with every program marked program supported and one program rescued: zooms where the
    most programs meet (no overlap, each with >= min_programs), ids numbered by area, the rescued program, names with
    their status (DRAFT unless approved); the same run under yup+rot90 is the exact transpose and its zoom centres map
    back to Catalog coordinates; a free rotation draws too
  - names come from the config's Dataset (a fake Dataset here), --no-names and a missing Dataset draw ids only
  - figures refuse a run whose home stage has not run (exit 4)
"""
import json
import os
import shutil

import numpy as np
import pandas as pd
import pytest
from PIL import Image

import test_tissue_pipeline as TP
from cartoagent.commands import tissue_domains as TDC
from cartoagent.orient import Orient
from cartoagent.tissue import figures as TF
from cartoagent.tissue import pipeline as TD


@pytest.fixture(scope="module")
def syn(tmp_path_factory):
    """One synthetic Sample run through home (sections "none": no review gate)."""
    d = tmp_path_factory.mktemp("figs")
    cfg, _, fit = TP.write_slide(d, 1)
    p = TP.write_cfg(d, dict(cfg, sections="none"))
    r = TP.run(p, fit)
    assert r["outcome"] == "complete", r
    return dict(d=str(d), p=p, cfg=TD.load_config(p))


@pytest.fixture(autouse=True)
def _restore_logging():
    import logging
    root = logging.getLogger()
    keep = (list(root.handlers), root.level)
    yield
    root.handlers[:] = keep[0]
    root.setLevel(keep[1])


def supported_home(syn, dest, rescued=3):
    """A copy of the home stage with every program program supported and program `rescued`'s large domains rescued."""
    home = os.path.join(dest, "home")
    shutil.copytree(TD.stage_dir(syn["cfg"], "home"), home)
    hv = pd.read_csv(os.path.join(home, "home_verdicts.tsv"), sep="\t")
    hv["kept"] = True
    hv.to_csv(os.path.join(home, "home_verdicts.tsv"), sep="\t", index=False)
    z = dict(np.load(os.path.join(home, "thin_beds.npz")))
    z["lres"] = (z["lfam"] == rescued).astype(z["lres"].dtype)
    np.savez_compressed(os.path.join(home, "thin_beds.npz"), **z)
    return home


def png_size(path):
    with Image.open(path) as im:
        return im.size


# ================================================================ the CLI on the finished run

def test_cli_figures_on_finished_run(syn, run_json):
    code, js = run_json("tissue-domains", "figures", syn["p"])
    assert code == 0, js
    res = js["result"]
    out = os.path.join(syn["d"], "out", "figures")
    assert res["out_dir"] == out
    for f in ("overview.pdf", "overview.png", "overview.caption.md", "overview.message.md", "figures.provenance.json"):
        assert os.path.getsize(os.path.join(out, f)) > 0, f
    assert set(res["panels"]) == {"A", "B", "C", "D"}
    w, h = png_size(os.path.join(out, "overview.png"))
    assert w > 1500 and h > 1000, (w, h)
    assert res["panels"]["A"]["regions"] == 24 and res["panels"]["A"]["coverage"] == 1.0, res["panels"]["A"]
    # no core genes in the synthetic programs: nothing is program supported, so no zoom qualifies
    assert res["panels"]["B"]["programs"] == 0 and res["panels"]["C"]["programs"] == 0
    assert res["zooms"] == [] and not os.path.exists(os.path.join(out, "zooms.png"))
    assert res["names"] == "none" and "no `dataset` entry" in res["names_from"]
    msg = open(os.path.join(out, "overview.message.md")).read()
    assert msg.startswith("24 Tissue regions cover 100% of the tissue"), msg
    prov = json.load(open(os.path.join(out, "figures.provenance.json")))
    assert prov["params"]["orient"] == "raw" and prov["inputs"]["home"].endswith("home")
    assert "v1" not in open(os.path.join(out, "overview.caption.md")).read()
    code, js = run_json("--dry-run", "tissue-domains", "figures", syn["p"])     # the dry run lists every output
    assert code == 0 and os.path.join(out, "figures.provenance.json") in js["result"]["outputs"], js


def test_cli_refuses_a_run_without_home(syn, run_json):
    p = TP.write_cfg(syn["d"], dict(json.load(open(syn["p"])), out="never_run"), "never.json")
    code, js = run_json("tissue-domains", "figures", p)
    assert code == 4 and "has not run" in js["message"], js


# ================================================================ program-supported copy: zooms, ids, names

@pytest.fixture(scope="module")
def drawn(syn, tmp_path_factory):
    d = str(tmp_path_factory.mktemp("supported"))
    home = supported_home(syn, d)
    rows, beds = TD._record_draw(syn["cfg"])
    names = {k: (f"Name{k}", "approved" if k % 3 == 0 else "draft") for k in range(26)}
    kw = dict(names=names, zoom_mm=0.6, min_programs=3, log=lambda m: None)
    raw = TF.run_files(rows, beds, home, os.path.join(d, "raw"), "syn", TP.PITCH, 1.0, **kw)
    tr = TF.run_files(rows, beds, home, os.path.join(d, "tr"), "syn", TP.PITCH, 1.0,
                      orient=Orient.parse("yup+rot90"), **kw)
    return dict(d=d, home=home, rows=rows, beds=beds, raw=raw, tr=tr, names=names)


def test_zooms_ids_and_rescued(drawn):
    res, d = drawn["raw"], drawn["d"]
    for f in ("overview", "zooms"):
        for ext in ("pdf", "png", "caption.md", "message.md"):
            assert os.path.getsize(os.path.join(d, "raw", f"{f}.{ext}")) > 0, (f, ext)
    zs = res["zooms"]
    assert 1 <= len(zs) <= 4 and all(z["programs"] >= 3 for z in zs), zs
    assert [z["programs"] for z in zs] == sorted((z["programs"] for z in zs), reverse=True)
    wy, wx = res["window_px"]
    for a in zs:                                    # greedy windows never overlap
        for b in zs:
            if a is not b:
                assert abs(a["row0"] - b["row0"]) >= wy or abs(a["col0"] - b["col0"]) >= wx, (a, b)
    pa = res["panels"]
    assert pa["B"]["programs"] == 24 and pa["C"]["programs"] == 2 and pa["D"]["zoom_windows"] == len(zs)
    assert pa["B"]["rescued_programs"] == [3]
    # ids are numbered by area: L1 is the program with the most rows
    z = np.load(os.path.join(drawn["home"], "thin_beds.npz"))
    counts = pd.Series(z["lfam"][z["lfam"] >= 0]).value_counts()
    assert pa["B"]["ids"]["L1"] == int(counts.index[0])
    assert set(pa["C"]["ids"].values()) == {24, 25}
    cap = open(os.path.join(d, "raw", "overview.caption.md")).read()
    assert "marked (draft) are draft names" in cap and "Orientation: raw" in cap
    assert "v1" not in cap
    assert res["names"] == "mixed"
    w, h = png_size(os.path.join(d, "raw", "zooms.png"))
    assert w > 1000 and h > 500


def test_orientation_is_exact_and_centres_map_back(drawn):
    rows = np.load(drawn["rows"])
    tb = np.load(os.path.join(drawn["home"], "thin_beds.npz"))
    for res in (drawn["raw"], drawn["tr"]):
        for z in res["zooms"]:                       # each window centre lies on the lattice, in one of its programs
            cx, cy = z["centre"]
            i = int(np.argmin((rows["x"] - cx) ** 2 + (rows["y"] - cy) ** 2))
            assert np.hypot(rows["x"][i] - cx, rows["y"][i] - cy) < TP.PITCH, z
            ids = {v: k for k, v in res["panels"]["B"]["ids"].items()}
            assert ids[int(tb["lfam"][i])] in z["large"], (z, int(tb["lfam"][i]))
    assert drawn["tr"]["pixel_um"] == drawn["raw"]["pixel_um"][::-1]
    assert drawn["tr"]["orient"] == "yup+rot90"
    # the same rows on the same lattice: yup+rot90 is the transpose of the raw raster
    d = TF.load(drawn["rows"], drawn["beds"], drawn["home"])
    pitch = TP.PITCH
    raw = TF.hex_raster(d["x"], d["y"], [d["region"]], pitch, 1.0)
    tr = TF.hex_raster(d["x"], d["y"], [d["region"]], pitch, 1.0, Orient.parse("yup+rot90"))
    assert np.array_equal(np.nan_to_num(raw.grids[0], nan=-9), np.nan_to_num(tr.grids[0].T, nan=-9))
    # a free rotation resamples to square pixels first
    rot = TF.hex_raster(d["x"], d["y"], [d["region"]], pitch, 1.0, Orient.parse("raw", 30))
    assert rot.pw == rot.ph == pitch / 2
    assert set(np.unique(rot.grids[0][np.isfinite(rot.grids[0])])) == set(np.unique(d["region"]))


def test_to_catalog_has_no_half_pixel_offset():
    """A hexagon's two pixels map back to its exact centre (zoom centres are reported in Catalog coordinates), raw,
    under an exact orientation and after the square-pixel resampling of a free rotation."""
    pitch = 10.0
    dy = pitch * np.sqrt(3) / 2
    xs, ys = [], []
    for r in range(6):
        for c in range(8):
            xs.append(100.0 + c * pitch + (pitch / 2 if r % 2 else 0.0))
            ys.append(50.0 + r * dy)
    x, y = np.array(xs), np.array(ys)
    lab = np.arange(len(x), dtype=float)
    for o in (None, Orient.parse("yup+rot90"), Orient.parse("raw", 30)):
        R = TF.hex_raster(x, y, [lab], pitch, 1.0, o)
        g = R.grids[0]
        for h in (0, 9, 23, len(x) - 1):
            ii, jj = np.where(g == h)
            assert len(ii), (o, h)
            u, v = jj.mean() + 0.5, ii.mean() + 0.5             # the centre of the hexagon's pixels
            cx, cy = R.to_catalog(u, v)
            tol = 1e-6 if o is None or o.exact else pitch / 2   # resampling: nearest neighbour, within a pixel
            assert abs(cx - x[h]) <= tol and abs(cy - y[h]) <= tol, (o and o.name, h, cx - x[h], cy - y[h])


def test_free_rotation_draws(drawn, tmp_path):
    res = TF.run_files(drawn["rows"], drawn["beds"], drawn["home"], str(tmp_path), "syn", TP.PITCH, 1.0,
                       orient=Orient.parse("yup", 30), max_zooms=0, log=lambda m: None)
    assert res["orient"] == "yup+rot30" and res["zooms"] == []
    assert os.path.exists(tmp_path / "overview.png") and not os.path.exists(tmp_path / "zooms.png")
    # colours and legends follow the ids (area in rows), not pixel counts after the resampling
    for panel, pre in (("B", "L"), ("C", "S")):
        assert list(res["panels"][panel]["ids"]) == [f"{pre}{i + 1}" for i in range(len(res["panels"][panel]["ids"]))]


def test_helpers():
    G = np.array([[0, 0, 1, 1], [0, 0, 1, 1], [2, 2, 2, np.nan]], float)
    col = TF.region_colours(G)
    assert col[0] != col[1] and col[0] != col[2] and col[1] != col[2]
    assert TF.ids_by_area(np.array([5, 5, 5, 2, 2, 7, -1.0]), "R") == {5: "R1", 2: "R2", 7: "R3"}
    assert TF.names_mode({}) == "none" and TF.names_mode({1: ("a", "draft")}) == "draft"
    assert TF.names_mode({1: ("a", "approved"), 2: ("b", "published")}) == "named"
    N = TF._norm_names({1: ("a", "approved"), 2: "b", 3: "3"})
    assert N == {1: ("a", "approved"), 2: ("b", None)}
    assert TF.lab(1, N) == "1 · a" and TF.lab(2, N) == "2 · b (draft)" and TF.lab(9, N) == "9"
    assert TF.names_from_sources({0: ("0", "K", None), 1: ("T cell", "alias_ai", "draft")}) == {1: ("T cell", "draft")}
    m = np.zeros((6, 6), bool)
    m[1:5, 1:5] = True
    o = TF.outline(m)
    assert o.sum() == 12 and not o[2:4, 2:4].any()
    # a label goes only where its whole box fits: a 3-pixel sliver holds no 'L23' at 2 px per mm
    S = np.full((20, 40), -1.0)
    S[:, :3], S[:, 3:] = 1, 2
    rows, cols = TF.label_box("L23", (2.0, 2.0))
    assert rows >= 2 and cols > 3
    assert TF.anchor(S, 1, (0, 40, 0, 20), box=(rows, cols)) is None
    assert TF.anchor(S, 1, (0, 40, 0, 20)) is not None
    x, y = TF.anchor(S, 2, (0, 40, 0, 20), box=(rows, cols))
    assert 3 + cols / 2 <= x <= 40 - cols / 2
    assert TF.by_id([7, 5, 9], {5: "L2", 7: "L10", 9: "L1"}) == [9, 5, 7]
    GD = np.full((30, 30), -1.0)
    GD[:15, :15], GD[:15, 15:], GD[15:, :15] = 0, 1, 2
    zs = TF.pick_zooms(GD, np.full_like(GD, -1.0), (10, 10), 3, 2)
    assert zs and zs[0][2] == 3 and all(n >= 2 for *_, n in zs)


# ================================================================ names from the Dataset

class FakeDataset:
    name = "toy"

    def __init__(self, layer):
        self.layer = layer

    def name_sources(self, layer):
        assert layer == self.layer
        return {k: (f"Prog{k}", "alias_ai", "draft") for k in range(26)}


def test_names_from_the_config_dataset(syn, tmp_path, run_json, monkeypatch):
    raw = json.load(open(syn["p"]))
    p = TP.write_cfg(syn["d"], dict(raw, dataset={"dataset": "toy", "dataset_id": "toy-id", "sample": None,
                                                  "model": TP.FINE}), "named.json")
    seen = []

    def fake_open(ref, sample=None, runbook=None, out=None, **kw):
        seen.append(ref)
        return FakeDataset(TP.FINE)

    monkeypatch.setattr(TDC, "open_dataset", fake_open)
    # the named config reads the same stages: a copy keeps its keys (paths relative to the config's directory)
    out = tmp_path / "figs"
    code, js = run_json("tissue-domains", "figures", p, "-o", str(out))
    assert code == 0, js
    assert seen == ["toy"] and js["result"]["names"] == "draft" and js["result"]["names_from"] == f"toy {TP.FINE}"
    cap = (out / "overview.caption.md").read_text()
    assert "Program names are draft names" in cap and "v1" not in cap
    code, js = run_json("tissue-domains", "figures", p, "-o", str(out), "--no-names")
    assert code == 0 and js["result"]["names"] == "none" and js["result"]["names_from"].startswith("off")

    def broken(ref, **kw):
        from cartoagent.errors import UserFixableError
        raise UserFixableError(f"unknown dataset {ref}")

    monkeypatch.setattr(TDC, "open_dataset", broken)
    code, js = run_json("tissue-domains", "figures", p, "-o", str(out))     # the config's Dataset: warn, ids only
    assert code == 0 and js["result"]["names"] == "none" and "unknown dataset" in js["result"]["names_from"]
    code, js = run_json("tissue-domains", "figures", p, "-o", str(out), "--dataset", "nope")   # explicit: exit 4
    assert code == 4 and "unknown dataset nope" in js["message"], js
