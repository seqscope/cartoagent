"""Tests for `cartoagent draw` (cartoagent.commands.draw).

Offline: frames, overlays, the display fill, the jittered-point maps (load_molecules monkeypatched) and the whole
CLI on a tiny synthetic local Catalog whose extracts are pre-placed in the cache, with punkst / spatula replaced
by a fake that writes a PNG; `--stretch quantile`; and `profile distance --map-image`, an image with the sidecar
of `draw`. Network (marked): factors, the Catalog's own raster, cells and hexagons of a
100 x 100 µm box of the public bull2024 IgAN kidney Dataset, and the exit-3 questions on real Catalogs.
"""

import json
import os
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from PIL import Image

from cartoagent import colors as colmod, molecules as M, roi as R, tools
from cartoagent.cli import build_parser
from cartoagent.commands import draw as D
from cartoagent.errors import AmbiguousError, UserFixableError
from cartoagent.orient import Orient
from helpers import live
from helpers.catalogs import make_single
from helpers.frames import patch_loaders

BULL_ID = live.BULL2024
BULL = ("s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/"
        + live.BULL2024)
MULTI_ID = live.MULTISAMPLE
BOX = (900, 4000, 1000, 4100)


def rgb(path):
    return np.asarray(Image.open(path).convert("RGB")).astype(int)


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    tools.configure()
    return tmp_path / "cache"


# ---------------------------------------------------------------- frames and helpers (pure)

def test_frame_snapping():
    f = D.make_frame((1261.79, 1433.76, 1431.83, 1596.60), pad=30)
    assert f.bounds == (1231.5, 1403.5, 1462.0, 1627.0) and f.size == (461, 447)
    f = D.make_frame((0.2, 0.2, 10.1, 5.0), scale=2)
    assert f.bounds == (0.0, 0.0, 12.0, 6.0) and f.size == (6, 3)
    assert f.punkst_args()[:2] == ["--xmin", "0.000000"]
    assert D.make_frame((4.7, 6.3, 1835.1, 7951.8)).scale == 1.0           # a whole Xenium Sample: <= 16 Mpx
    assert D.make_frame((0, 0, 100, 100), scale=0.25).size == (400, 400)  # explicit scale wins
    with pytest.raises(UserFixableError):
        D.make_frame((0, 0, 0.4, 10), scale=0.5)


def test_density_scale():
    ds = SimpleNamespace(molecule_density=lambda: 0.225)                 # Xenium kidney
    assert D.density_scale(ds) == (1.0, 0.225)
    assert D.density_scale(SimpleNamespace(molecule_density=lambda: None))[0] == D.DEFAULT_SCALE
    assert D.density_scale(SimpleNamespace(molecule_density=lambda: 1e-6))[0] == D.MAX_DENSITY_SCALE


def test_fit_image(tmp_path):
    f = D.Frame(0, 0, 10, 5, 1)
    p = tmp_path / "x.png"
    Image.new("RGB", (12, 4), (255, 0, 0)).save(p)
    assert D.fit_image(p, f) == (12, 4)
    a = rgb(p)
    assert a.shape == (5, 10, 3)
    assert (a[:4, :, 0] == 255).all()         # cropped to 10 columns
    assert a[4].sum() == 0                    # padded row is black


def test_hex_side_bbox_and_lists():
    assert D.hex_side("t12-f48") == pytest.approx(6.928, abs=1e-3)
    assert D.hex_side("cartloader") is None
    assert D._bbox_arg(["1", "2", "3", "4"]) == [1, 2, 3, 4] == D._bbox_arg(["1,2,3,4"])
    with pytest.raises(UserFixableError):
        D._bbox_arg(["3", "2", "1", "4"])
    assert D._int_list("25,27") == [25, 27] and D._int_list(None) is None
    with pytest.raises(UserFixableError):
        D._int_list("a,b")
    assert D._color_list("#ff0000,00ff00", 2, []) == ["#ff0000", "#00ff00"]
    with pytest.raises(UserFixableError):
        D._color_list("#ff0000", 2, [])


def test_hex_model_choice():
    def ds(hexes, model=None):
        return SimpleNamespace(model=model, name="d", sample="s", entry=lambda m: {"id": m},
                               models=lambda: [{"id": m} for m in ("t12-f24", "t12-f48", "xr")],
                               hex_pmtiles=lambda m: f"{m}.pmtiles" if m in hexes else None)
    assert D.hex_model(ds({"t12-f48"})) == "t12-f48"
    assert D.hex_model(ds({"t12-f24", "t12-f48"}, model="t12-f24")) == "t12-f24"
    with pytest.raises(AmbiguousError) as e:
        D.hex_model(ds({"t12-f24", "t12-f48"}))
    assert e.value.choices == ["t12-f24", "t12-f48"]
    with pytest.raises(UserFixableError):
        D.hex_model(ds(set()))


# ---------------------------------------------------------------- overlays and display fill

def test_outline_and_scalebar(tmp_path):
    fr = D.make_frame((0, 0, 100, 60), scale=0.5)
    roi = R.Roi("b", R.rect(20, 10, 40, 30))
    p = tmp_path / "blank.png"
    Image.new("RGB", fr.size).save(p)
    D.add_outline(p, [roi], fr, "#ffffff", 2)
    a = rgb(p)
    assert a[20, 40:81].min() == 255 and a[30, 60].sum() == 0              # top edge drawn, inside empty
    D.add_scalebar(p, fr, 50)
    row = rgb(p)[fr.height - 1 - max(4, round(min(fr.size) * 0.04)) - 1]
    assert (row.sum(1) == 765).sum() >= 95                                  # 50 µm = 100 px at 0.5 µm/px


def test_add_edges_width(tmp_path):
    fr = SimpleNamespace(scale=1.0, to_px=lambda x, y: (np.asarray(x, float), np.asarray(y, float)))
    ring = [[10, 10], [50, 10], [50, 50], [10, 50]]
    widths = {}
    for w in (1, 4):
        p = tmp_path / f"e{w}.png"
        Image.new("RGB", (60, 60)).save(p)
        D.add_edges(p, [(3, ring)], fr, "fill", width=w, label_colors={3: "#ff0000"})
        a = rgb(p)
        assert {tuple(c) for c in a.reshape(-1, 3)} <= {(0, 0, 0), (255, 0, 0)}
        widths[w] = int((a[30, :, 0] == 255).sum())
    assert widths[1] == 2 and widths[4] >= 7


def test_fill_empty(tmp_path):
    a = np.zeros((20, 30, 3), np.uint8)
    a[5, 5] = (200, 100, 50)
    a[5, 20] = (10, 220, 30)
    p = tmp_path / "m.png"
    Image.fromarray(a).save(p)
    info = D.fill_empty(p, 2, 0.5)
    b = rgb(p)
    assert list(b[5, 5]) == [200, 100, 50] and list(b[5, 7]) == [100, 50, 25] and list(b[5, 18]) == [5, 110, 15]
    assert not b[5, 8].any() and not b[15, 15].any()
    assert info["n_drawn"] == 2 and info["n_filled"] == 24
    assert D.fill_empty(p, 0)["n_filled"] == 0
    with pytest.raises(UserFixableError):
        D.fill_empty(p, -1)
    with pytest.raises(UserFixableError):
        D.fill_empty(p, 2, 1.5)
    t = Orient.parse("raw", 30).apply(b.astype(np.uint8))
    assert not t[0, 0].any()                                                 # rotated corners stay black


def test_parser():
    ps = build_parser()
    a = ps.parse_args(["draw", "factors", "-d", "x", "-o", "o", "--fill-empty", "3", "-l", "t12-f48"])
    assert a.fill_empty == 3 and a.fill_dim == 0.5 and a.draw_command == "factors" and a.source == "auto"
    a = ps.parse_args(["draw", "cells", "-d", "x", "-o", "o", "--cell-model", "xeniumranger", "--edges", "fill"])
    assert a.cell_model == "xeniumranger" and a.edges == "fill"
    # ADR 0010: the local FICTURE2 Route is 'fic' (one --source auto|pmtiles|fic; draw factors adds 'table')
    for cmd, vals in ((["factors", "-l", "x"], ("fic", "pmtiles", "table")), (["genes", "-g", "A"], ("fic", "pmtiles")),
                      (["hex"], ("fic", "pmtiles")), (["molecules"], ("fic", "pmtiles"))):
        for v in vals:
            assert ps.parse_args(["draw", *cmd, "-d", "x", "-o", "o", "--source", v]).source == v
    for bad in (["draw", "cells", "-d", "x", "-o", "o", "--fill-empty", "2"],     # fill is for molecule maps
                ["draw", "factors", "-d", "x", "-o", "o", "--remote"],            # the input decides (ADR 0010)
                ["draw", "factors", "-d", "x", "-o", "o", "--source", "bin"],     # the earlier analysis's bin is now 'fic'
                ["draw", "genes", "-d", "x", "-o", "o", "-g", "A", "--source", "tiled"],   # ... and tiled too
                ["draw", "cells", "-d", "x", "-o", "o", "--source", "fic"]):      # cells: Catalog only
        with pytest.raises(SystemExit):
            ps.parse_args(bad)


def test_no_subcommand_exits_2(run_json):
    code, res = run_json("draw")
    assert code == 2 and res["error"] == "UsageError"


# ---------------------------------------------------------------- jittered points (load_molecules faked)

class _Lay:
    id = "fake"
    names = {0: "a", 1: "b", 2: "c"}
    colors = colmod.make_table([0, 1, 2], ["#ff0000", "#00ff00", "#0000ff"], ["a", "b", "c"])


def _fake_table():
    """Four 2 µm bins (centres x = 1, 3, 5, 7; y = 1), 4 UMIs each; the last one unlabelled."""
    return pd.DataFrame({"x": [1.0, 3.0, 5.0, 7.0], "y": [1.0] * 4,
                         "gene": pd.Categorical(["A", "B", "A", "B"]), "count": np.array([4] * 4, dtype=np.int32),
                         "fake_K1": np.array([0, 1, 2, -1], dtype=np.int16),
                         "fake_P1": np.array([1, 1, 1, 0], dtype=np.float32)})


def test_draw_molecules_majority(tmp_path, monkeypatch):
    monkeypatch.setattr(D.M, "load_molecules", lambda *a, **k: _fake_table())
    fr = D.Frame(0, 0, 8, 2, 0.5)
    pts = D.molecule_points(None, fr, [_Lay()], jitter=0)
    assert pts["info"]["n_points"] == 16 and pts["info"]["n_points_in_frame"] == 16
    info = D.draw_molecules(None, ("layer", _Lay()), fr, tmp_path / "a.png", pts)
    a = np.asarray(Image.open(tmp_path / "a.png"))
    assert a.shape == (4, 16, 3)
    assert tuple(a[2, 2]) == (255, 0, 0) and tuple(a[2, 6]) == (0, 255, 0) and tuple(a[2, 10]) == (0, 0, 255)
    assert tuple(a[2, 14]) == colmod.hex_to_rgb(D.UNLABELED)
    assert info["n_pixels_labeled"] == 3 and info["n_pixels_unlabeled"] == 1
    D.draw_molecules(None, ("layer", _Lay()), fr, tmp_path / "b.png", pts, channels=[1], others="#404040",
                     unlabeled=None)
    b = np.asarray(Image.open(tmp_path / "b.png"))
    assert tuple(b[2, 2]) == (64, 64, 64) and tuple(b[2, 6]) == (0, 255, 0) and tuple(b[2, 14]) == (0, 0, 0)
    D.draw_molecules(None, ("genes", ["B"]), fr, tmp_path / "g.png", pts, colors="#ffff00")
    g = np.asarray(Image.open(tmp_path / "g.png"))
    assert tuple(g[2, 2]) == (0, 0, 0) and tuple(g[2, 6]) == (255, 255, 0)
    D.draw_molecules(None, ("density", None), fr, tmp_path / "d.png", pts)
    d = np.asarray(Image.open(tmp_path / "d.png"))
    assert tuple(d[2, 2]) == (255, 255, 255) and tuple(d[0, 0]) == (0, 0, 0)
    with pytest.raises(UserFixableError):
        D.draw_molecules(None, ("layer", _Lay()), fr, tmp_path / "x.png", pts, others="#404040")
    pts = D.molecule_points(None, fr, [_Lay()], jitter=0.8, seed=5)
    D.draw_molecules(None, ("density", None), fr, tmp_path / "j.png", pts)
    assert (np.asarray(Image.open(tmp_path / "j.png")).any(axis=2)).sum() > 4


def test_draw_molecules_discs(tmp_path, monkeypatch):
    monkeypatch.setattr(D.M, "load_molecules", lambda *a, **k: _fake_table())
    fr = D.Frame(0, 0, 8, 2, 0.25)
    pts = D.molecule_points(None, fr, [_Lay()], jitter=0, point_um=0.5)
    info = D.draw_molecules(None, ("layer", _Lay()), fr, tmp_path / "a.png", pts, point_um=0.5)
    a = np.asarray(Image.open(tmp_path / "a.png"))
    assert a.shape == (8, 32, 3)
    assert tuple(a[4, 4]) == tuple(a[3, 3]) == (255, 0, 0) and tuple(a[4, 12]) == (0, 255, 0)
    assert tuple(a[4, 28]) == colmod.hex_to_rgb(D.UNLABELED) and tuple(a[0, 0]) == (0, 0, 0)
    assert info["disc"]["point_um"] == 0.5 and info["sidecar"]["point_um"] == 0.5
    with pytest.raises(UserFixableError):
        D.draw_molecules(None, ("density", None), fr, tmp_path / "d.png", pts, point_um=0.5)
    pts = D.molecule_points(None, fr, [_Lay()], jitter=0.8, seed=2, point_um=0.2)
    for o in "xy":
        D.draw_molecules(None, ("layer", _Lay()), fr, tmp_path / f"{o}.png", pts, point_um=0.2)
    assert (tmp_path / "x.png").read_bytes() == (tmp_path / "y.png").read_bytes()


# ---------------------------------------------------------------- synthetic Catalog, whole CLI

GENES_TSV = ("#x\ty\tgene\tcount\tcell_id\tt12-f4-pixel_K1\tt12-f4-pixel_P1\tt12-f4-pixel_K2\tt12-f4-pixel_P2"
             "\tt12-f4-pixel_K3\tt12-f4-pixel_P3\n"
             "910.5\t4010.5\tA\t1\tc1\t0\t0.9\t1\t0.1\t2\t0\n"
             "911.0\t4011.0\tB\t2\tc1\t1\t0.6\t0\t0.4\t2\t0\n"
             "950.0\t4050.0\tA\t1\tc2\t2\t1.0\t0\t0\t1\t0\n"
             "990.0\t4090.0\tB\t1\tUNASSIGNED\t3\t0.7\t2\t0.3\t1\t0\n")


@pytest.fixture
def synth(tmp_path, cache):
    """A local Catalog (LDA model t12-f4, cell model xr, square model sq; empty PMTiles stand-ins) with the
    extracts of BOX pre-placed in the cache, so no tool needs to read a PMTiles."""
    from cartoagent.dataset import open_dataset
    d = tmp_path / "synth"
    d.mkdir()
    for f in ("genes_all.pmtiles", "xr-cells.pmtiles", "xr-boundaries.pmtiles", "sq-boundaries.pmtiles"):
        (d / f).write_bytes(b"")
    (d / "xr-rgb.tsv").write_text("Name\tColor_index\tR\tG\tB\n" + "".join(f"{k}\t{k}\t0.1\t0.2\t0.3\n" for k in range(3)))
    (d / "sq-rgb.tsv").write_text("Name\tColor_index\tR\tG\tB\n0\t0\t1\t0\t0\n1\t1\t0\t0\t1\n")
    (d / "genes_bin_counts.json").write_text(json.dumps([{"gene": "A", "count": 2, "bin": 1},
                                                         {"gene": "B", "count": 3, "bin": 1}]))
    (d / "catalog.yaml").write_text(
        "id: synth\nassets:\n  sge:\n    all: genes_all.pmtiles\n    counts: genes_bin_counts.json\n  factors:\n"
        "  - id: t12-f4\n    decode_id: t12-f4-pixel\n"
        "  - id: xr\n    cells_id: xr\n    rgb: xr-rgb.tsv\n    pmtiles:\n      cells: xr-cells.pmtiles\n"
        "      boundaries: xr-boundaries.pmtiles\n"
        "  - id: sq\n    square_id: sq\n    rgb: sq-rgb.tsv\n    pmtiles:\n      boundaries: sq-boundaries.pmtiles\n")
    ds = open_dataset(str(d), model="t12-f4")
    (reg,) = M.regions(bbox=BOX)
    rdir = cache / "extracts" / M.dataset_key(ds) / M.safe_name(ds.sample) / reg.key
    rdir.mkdir(parents=True)
    (rdir / "genes_all.tsv").write_text(GENES_TSV)
    (rdir / "genes_all.index").write_bytes(b"")
    (rdir / "xr-cells.box60.tsv").write_text("#x\ty\tcell_id\ttopK\n910\t4010\tc1\t2\n950\t4050\tc2\tNA\n")
    (rdir / "xr-cells.box60.index").write_bytes(b"")
    sq = "".join(f"{x}\t{y}\t[[{x-20},{y-20}],[{x+20},{y-20}],[{x+20},{y+20}],[{x-20},{y+20}]]\ts{x}_{y}\t{k}\n"
                 for x, y, k in ((920, 4020, 1), (960, 4060, 0)))
    (rdir / "sq-outlines.tsv").write_text("X\tY\tVertices\tbarcode\ttopK\n" + sq)
    return d


@pytest.fixture
def fake_tools(monkeypatch):
    """punkst / spatula stand-in: records each command (and the --in-data table, read before its temp dir goes)
    and writes a 25 x 19 red PNG at --out (draw crops / pads it to the frame)."""
    calls = []

    def run(cmd, **kw):
        cmd = [str(c) for c in cmd]
        rec = {"cmd": cmd}
        if "--in-data" in cmd:
            rec["in_data"] = open(cmd[cmd.index("--in-data") + 1]).read()
        calls.append(rec)
        Image.new("RGB", (25, 19), (255, 0, 0)).save(cmd[cmd.index("--out") + 1])
    monkeypatch.setattr(D.tools, "run", run)
    return calls


def _box(*extra):
    return ["--bbox", *map(str, BOX), "--scale", "5", *extra]


def test_cli_factors_synthetic(synth, fake_tools, tmp_path, run_json):
    out = tmp_path / "o" / "box"
    code, res = run_json("draw", "factors", "-d", str(synth), *_box(), "-l", "t12-f4,xr-cell", "--top-only",
                         "--orient", "yup", "--scalebar", "20", "-o", str(out))
    assert code == 0, res.get("message")
    r = res["result"]
    assert [i["layer"] for i in r["images"]] == ["t12-f4", "xr-cell"]
    assert [i["route"] for i in r["images"]] == ["pmtiles", "table"]
    f48, cell = (c["cmd"] for c in fake_tools)
    assert f48[1] == "draw-pixel-factors" and f48[f48.index("--result-set") + 1] == "0" and "--top-only" in f48
    assert f48[f48.index("--xmin") + 1] == "900.000000" and f48[f48.index("--scale") + 1] == "5"
    # the '-cell' layer goes through the molecule table: labelled molecules only (c1's cluster 2)
    kp = fake_tools[1]["in_data"].splitlines()
    assert kp[0].split("\t") == ["#x", "y", "K1", "P1"] and len(kp) == 3 and all(ln.split("\t")[2] == "2" for ln in kp[1:])
    for i in r["images"]:
        assert Image.open(i["path"]).size == (20, 20) and i["tool_size"] == [25, 19]
        assert i["frame"]["orient"]["name"] == "yup"
        side = json.loads(open(i["path"] + ".json").read())
        assert side["um_per_px"] == 5 and side["bounds"] == [900, 4000, 1000, 4100]
    leg = pd.read_csv(r["legend"], sep="\t")
    assert list(leg.columns) == ["image", "layer", "K", "name", "color"]
    assert set(leg[leg["layer"] == "t12-f4"]["K"]) == {0, 1, 2, 3}
    prov = json.loads(open(r["provenance"]).read())
    assert r["provenance"].endswith("box.factors.provenance.json")
    rec = prov["inputs"]["dataset"]
    assert rec["id"] == "synth" and rec["input_kind"] == "local-catalog" and rec["route"] == "pmtiles"
    assert prov["inputs"]["routes"] == ["pmtiles"] and prov["notes"]["images"][0]["layer"] == "t12-f4"
    # highlight two channels with their own colours; --others needs --channels
    code, res = run_json("draw", "factors", "-d", str(synth), *_box(), "-l", "t12-f4", "--channels", "1,3",
                         "--colors", "#00e5ff,#ff4fa3", "-o", str(out))
    cmd = fake_tools[-1]["cmd"]
    assert code == 0 and cmd[cmd.index("--channel-list") + 1:cmd.index("--channel-list") + 3] == ["1", "3"]
    assert list(pd.read_csv(res["result"]["legend"], sep="\t")["K"]) == [1, 3]
    code, res = run_json("draw", "factors", "-d", str(synth), *_box(), "-l", "t12-f4", "--others", "#404040",
                         "-o", str(out))
    assert code == 4 and "--channels" in res["message"]
    # --source pmtiles = the Catalog Route: a '-cell' layer is the molecule table read from the PMTiles
    code, res = run_json("draw", "factors", "-d", str(synth), *_box(), "-l", "xr-cell", "--source", "pmtiles",
                         "-o", str(out))
    assert code == 0, res.get("message")
    (img,) = res["result"]["images"]
    assert img["route"] == "table" and img["molecule_route"] == "pmtiles"
    # a local Catalog has no fic Route: --source fic exits 4 and says why
    code, res = run_json("draw", "factors", "-d", str(synth), *_box(), "-l", "t12-f4", "--source", "fic",
                         "-o", str(out))
    assert code == 4 and "local-catalog" in res["message"]


@pytest.fixture
def run_dir(tmp_path, monkeypatch):
    """A private copy of the synthetic Run directory (tests/data/run: local-run, fic Route), offline, own cache."""
    from helpers import run as RUN
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    (tmp_path / "noindex").mkdir()
    monkeypatch.setenv("CARTOAGENT_INDEX_URL", str(tmp_path / "noindex"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_LAMBDA", "AWS_LAMBDA_FUNCTION_NAME", "AWS_LAMBDA_RUNTIME_API"):
        monkeypatch.delenv(v, raising=False)
    tools.configure()
    return RUN.copy_run(tmp_path)


RUN_BOX = ("--bbox", "0", "0", "60", "30", "--scale", "2")


def test_cli_fic_route(run_dir, fake_tools, tmp_path, run_json):
    """ADR 0010: on a Run directory, draw factors reads each decode's .bin (--binary, no export) and draw genes the
    tiled molecules (genes checked against tiled.features, not the Catalog's gene bins); provenance records it."""
    out = tmp_path / "o" / "f"
    code, res = run_json("draw", "factors", "-d", str(run_dir), *RUN_BOX, "-l", "t12-f3,t12-f3-res1", "-o", str(out))
    assert code == 0, res.get("message")
    imgs = res["result"]["images"]
    assert [i["route"] for i in imgs] == ["fic", "fic"] and [i["molecule_route"] for i in imgs] == ["fic", "fic"]
    assert [i["decode_records"] for i in imgs] == ["molecules", "pixels"]     # single-molecule vs pixel-mode .bin
    c = fake_tools[0]["cmd"]
    assert c[1] == "draw-pixel-factors" and c[c.index("--in") + 1].endswith("rep1.t12_f3_pixel")
    assert "--binary" in c and "--filter" in c and "--result-set" not in c
    assert fake_tools[1]["cmd"][fake_tools[1]["cmd"].index("--in") + 1].endswith("rep1.t12_f3_res1")
    rec = json.loads(open(res["result"]["provenance"]).read())["inputs"]["dataset"]
    assert rec["input_kind"] == "local-run" and rec["route"] == "fic" and rec["fic_sample"] == "rep1"
    assert "fic/samples/rep1/rep1.t12_f3_pixel" in rec["fic_files"]
    assert "fic/samples/rep1/rep1.t12_f3_pixel.bin" in rec["fingerprint"]
    # genes: the run's tiled molecules in place (headerless here: punkst column order)
    code, res = run_json("draw", "genes", "-d", str(run_dir), *RUN_BOX, "-g", "NPHS1,UMOD", "-o", str(out))
    assert code == 0, res.get("message")
    c = fake_tools[-1]["cmd"]
    assert c[1] == "draw-pixel-features" and c[c.index("--in-tsv") + 1].endswith("rep1.tiled.tsv")
    assert c[c.index("--in-index") + 1].endswith("rep1.tiled.index") and c[c.index("--icol-feature") + 1] == "2"
    assert res["result"]["images"][0]["route"] == "fic"
    code, res = run_json("draw", "genes", "-d", str(run_dir), *RUN_BOX, "-g", "NPHS2", "-o", str(out))
    assert code == 4 and "NPHS1" in res["message"]                           # suggestions from tiled.features
    # a further decode exists only in fic/: the Catalog Route refuses it
    code, res = run_json("draw", "factors", "-d", str(run_dir), *RUN_BOX, "-l", "t12-f3-res1", "--source",
                         "pmtiles", "-o", str(out))
    assert code == 4 and "only in the local FICTURE2 output" in res["message"]


def test_factor_route(run_dir):
    from cartoagent import layers as laymod
    from cartoagent.dataset import open_dataset
    ds = open_dataset(str(run_dir))
    f3, cell = laymod.resolve(ds, "t12-f3"), laymod.resolve(ds, "seg-cell")
    assert D.factor_route(ds, f3) == ("fic", "fic") and D.factor_route(ds, f3, "pmtiles") == ("pmtiles", "pmtiles")
    assert D.factor_route(ds, f3, "table") == ("table", "fic") and D.factor_route(ds, cell) == ("table", "fic")
    assert D.factor_route(ds, cell, "pmtiles") == ("table", "pmtiles")
    (run_dir / "fic" / "samples" / "rep1" / "rep1.t12_f3_pixel.bin").unlink()
    ds = open_dataset(str(run_dir))
    assert D.factor_route(ds, laymod.resolve(ds, "t12-f3")) == ("pmtiles", "pmtiles")   # auto falls back
    with pytest.raises(UserFixableError, match="no local .bin"):
        D.factor_route(ds, laymod.resolve(ds, "t12-f3"), "fic")
    with pytest.raises(UserFixableError, match="unknown source"):
        D.factor_route(ds, f3, "bin")


def test_cli_cells_square_model(synth, fake_tools, tmp_path, run_json):
    """--cell-model takes a square-bin model too; squares drawn by spatula with an unlabelled class."""
    code, res = run_json("draw", "cells", "-d", str(synth), *_box(), "--cell-model", "sq", "--edges", "#000000",
                         "-o", str(tmp_path / "c"))
    assert code == 0, res.get("message")
    (img,) = res["result"]["images"]
    assert img["layer"] == "sq-cell" and img["n_cells"] == 2 and img["n_unlabeled"] == 0
    cmd = fake_tools[0]["cmd"]
    assert cmd[1] == "draw-polygons" and cmd[cmd.index("--ullr") + 1] == "902.5,4002.5,1002.5,4102.5"
    assert Image.open(img["path"]).size == (20, 20)
    code, res = run_json("draw", "cells", "-d", str(synth), *_box(), "--cell-model", "t12-f4", "-o", str(tmp_path / "c"))
    assert code == 4 and "sq" in res["message"]


def test_cli_molecules_synthetic(synth, tmp_path, run_json):
    """No external tool: majority label per pixel from the cached molecule table, genes and density maps."""
    code, res = run_json("draw", "molecules", "-d", str(synth), *_box(), "-l", "t12-f4", "-g", "A", "--density",
                         "--jitter", "0", "-o", str(tmp_path / "m"))
    assert code == 0, res.get("message")
    lay, gen, den = res["result"]["images"]
    assert lay["n_points"] == 5 and lay["n_pixels_labeled"] == 3
    leg = pd.read_csv(res["result"]["legend"], sep="\t")
    col = {k: colmod.hex_to_rgb(h) for k, h in zip(leg[leg["layer"] == "t12-f4"]["K"], leg[leg["layer"] == "t12-f4"]["color"])}
    a = rgb(lay["path"])
    # pixel (2, 2): 1 UMI of K0 + 2 UMIs of K1 -> K1; (10, 10): K2; (18, 18): K3; rows are y (raw orientation)
    assert tuple(a[2, 2]) == col[1] and tuple(a[10, 10]) == col[2] and tuple(a[18, 18]) == col[3]
    g = rgb(gen["path"])
    assert tuple(g[2, 2]) == tuple(g[10, 10]) == colmod.hex_to_rgb(colmod.palette(1)[0]) and not g[18, 18].any()
    assert rgb(den["path"])[2, 2].sum() > 0 and gen["genes"] == ["A"]
    code, res = run_json("draw", "molecules", "-d", str(synth), *_box(), "-g", "NOPE", "-o", str(tmp_path / "m"))
    assert code == 4 and "NOPE" in res["message"]


def test_cli_dry_run_and_errors(synth, tmp_path, run_json):
    code, res = run_json("--dry-run", "draw", "factors", "-d", str(synth), "--bbox", "0", "0", "100", "100",
                         "--scale", "5", "-l", "t12-f4", "-o", str(tmp_path / "d"))
    assert code == 0 and res["result"]["dry_run"]
    assert any("export-pmtiles" in c and "genes_all.pmtiles" in c for c in res["result"]["commands"])
    assert not list(tmp_path.glob("d*"))                                    # nothing written
    code, res = run_json("draw", "raster", "-d", str(synth), *_box(), "--raster", "dapi", "-o", str(tmp_path / "r"))
    assert code == 4 and "no raster 'dapi'" in res["message"]
    code, res = run_json("draw", "factors", "-d", str(synth), "--bbox", "1", "2", "3", "-o", str(tmp_path / "b"))
    assert code == 4 and "--bbox" in res["message"]


VALUES = ["--structure-sigma", "6", "--structure-min-fraction", "0.2", "--structure-min-density", "0.02",
          "--structure-min-area", "1500", "--structure-min-count", "20", "--min-unit-count", "5",
          "--bands", "0,20,50,100,200"]
SMALL = (100.0, 340.0)            # centre of the small stroma piece (under --structure-min-area)


# ---------------------------------------------------------------- profile distance --map-image
# The masks as a plain image with the sidecar of `cartoagent draw` (µm bounds, µm/px, orientation), so that
# `plot panel` places it and gives it a scale bar. A synthetic stroma band with one small piece under the structure
# size threshold.

def _stroma_molecules(seed=0):
    """A 600 x 400 µm tissue: host genes everywhere, the stroma gene (named NPHS1, a gene of the toy Catalog) in a
    band y 150..250 and in one small disc (r 9 µm) at SMALL, a host gene (UMOD) denser near the band."""
    rng = np.random.default_rng(seed)
    n = 14000
    x, y = rng.uniform(0, 600, n), rng.uniform(0, 400, n)
    d = np.clip(np.maximum(150 - y, y - 250), 0, None)
    g = np.where(rng.random(n) < 0.2 * np.exp(-d / 40), "UMOD", rng.choice([f"B{i}" for i in range(6)], n))
    bx, by = rng.uniform(0, 600, 9000), rng.uniform(150, 250, 9000)
    r, a = 9 * np.sqrt(rng.random(120)), rng.uniform(0, 2 * np.pi, 120)
    sx, sy = SMALL[0] + r * np.cos(a), SMALL[1] + r * np.sin(a)
    X, Y = np.r_[x, bx, sx], np.r_[y, by, sy]
    G = np.r_[g, np.full(len(bx) + len(sx), "NPHS1")]
    m = len(X)
    df = pd.DataFrame({"x": X, "y": Y, "gene": pd.Categorical(G), "count": np.ones(m, dtype="int32")})
    df["cell_id"] = pd.Categorical.from_codes(np.full(m, -1, dtype=np.int8), ["UNASSIGNED"])
    df["roi"] = pd.Categorical(np.full(m, "all"))
    for i, p in ((1, 0.9), (2, 0.06), (3, 0.04)):
        df[f"t12-f3_K{i}"] = np.full(m, i - 1, dtype="int16")
        df[f"t12-f3_P{i}"] = np.float32(p)
    df.attrs.update({"layers": ["t12-f3"], "source": ["fake"], "joins": [], "coord_mode": "pmtiles"})
    return df


@pytest.fixture()
def stroma(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    cat = make_single(tmp_path / "toy")
    patch_loaders(monkeypatch, molecules=_stroma_molecules())
    return {"catalog": str(cat), "out": tmp_path / "res" / "d", "tmp": tmp_path}


def _distance(run_json, stroma, *extra, out=None):
    return run_json("profile", "distance", stroma["catalog"], "--structure-genes", "NPHS1", "--units", "bins:20",
                    "-g", "UMOD", *VALUES, *extra, "-o", str(out or stroma["out"]))


def test_distance_map_image_sidecar_and_panel(stroma, run_json):
    out = stroma["out"]
    code, p = _distance(run_json, stroma, "--map-image", "--map-scale", "2.5", "--orient", "yup")
    assert code == 0, p.get("message")
    png = Path(f"{out}.distance.map.image.png")
    side = json.loads(Path(f"{png}.json").read_text())
    assert str(png) in p["result"]["outputs"] and f"{png}.json" in p["result"]["outputs"]
    grid = np.load(f"{out}.distance.grid.npz")
    nx, ny, g = int(grid["nx"]), int(grid["ny"]), float(grid["grid_um"])
    x0, y0 = float(grid["x0"]), float(grid["y0"])
    # the draw sidecar: µm/px, µm bounds, orientation (y up), pixel size = grid cells x 2
    assert side["um_per_px"] == 2.5 and side["size"] == [2 * nx, 2 * ny]
    assert side["bounds"] == pytest.approx([x0, y0, x0 + nx * g, y0 + ny * g])
    assert side["orient"]["name"] == "yup" and side["kind"] == "distance-map"
    im = np.asarray(Image.open(png).convert("RGB"))
    assert im.shape == (2 * ny, 2 * nx, 3)

    def px(x, y):                    # µm -> pixel through the sidecar's own map
        (a, b, c), (d, e, f) = side["orient"]["um_to_px"]
        return im[int(d * x + e * y + f), int(a * x + b * y + c)]
    assert tuple(px(300, 200)) == (0xF2, 0x8C, 0x1A)          # the stroma band: structure (orange)
    assert tuple(px(*SMALL)) == (0x8C, 0x1A, 0x1A)           # the small piece: small component (dark red)
    assert tuple(px(300, 60)) == (0xD9, 0xD9, 0xD9)          # host tissue: light grey
    assert tuple(im[0, 0]) == (255, 255, 255)                # the margin outside the tissue: white
    # y up: the band's top (y 250) is above its bottom (y 150) in the image
    (a, b, c), (d, e, f) = side["orient"]["um_to_px"]
    assert e < 0
    smp = p["result"]["samples"][0]
    assert smp["qc"]["n_structures"] == 1
    prov = json.loads(Path(f"{out}.distance.provenance.json").read_text())
    mi = prov["params"]["map_image"]
    assert mi["um_per_px"] == 2.5 and mi["pixels_per_cell"] == 2 and mi["orient"] == "yup"
    # plot panel reads the sidecar: µm/px and bounds from it, and a scale bar is drawn
    code, q = run_json("plot", "panel", str(png), "--scale-bar", "100", "--scale-bar-color", "black",
                       "--titles", "distance to stroma", "--panel-mm", "60", "-o", str(stroma["tmp"] / "panel"))
    assert code == 0, q.get("message")
    pprov = json.loads(Path(stroma["tmp"] / "panel.panel.plot.provenance.json").read_text())
    blob = json.dumps(pprov)
    assert "distance.map.image.png.json" in blob                    # the scale came from the sidecar
    img = pprov["notes"]["images"][0] if "images" in pprov.get("notes", {}) else pprov["params"]["images"][0]
    assert img["um_per_px"] == 2.5
    assert "scale_bar" in blob


def test_distance_map_image_off_by_default_and_errors(stroma, run_json):
    out = stroma["out"]
    code, p = _distance(run_json, stroma)
    assert code == 0, p.get("message")
    assert not Path(f"{out}.distance.map.image.png").exists()
    assert not any("map.image" in o for o in p["result"]["outputs"])
    prov = json.loads(Path(f"{out}.distance.provenance.json").read_text())
    assert "map_image" not in prov["params"] and "orient" not in json.dumps(prov["params"])
    # the image's options without --map-image, and a scale that does not divide the grid: exit 4, plain words
    for bad, word in ((("--orient", "yup"), "--map-image"), (("--map-scale", "1"), "--map-image"),
                      (("--map-image", "--map-scale", "3"), "whole"), (("--map-image", "--map-scale", "0"), "> 0")):
        code, q = _distance(run_json, stroma, *bad, out=str(out) + "x")
        assert code == 4 and word in q["message"], (bad, q.get("message"))


# ---------------------------------------------------------------- draw factors / draw hex --stretch quantile
# A display-only brightness stretch of blended maps, recorded in the Record and the sidecar; without it nothing
# changes (no new Record key).

def _dark_blend(w=60, h=40):
    """A dark blended map: smooth mixes of three program colours at 20-45 % brightness, black outside."""
    yy, xx = np.mgrid[0:h, 0:w]
    a = np.exp(-((xx - 15) ** 2 + (yy - 20) ** 2) / 200.0)
    b = np.exp(-((xx - 45) ** 2 + (yy - 20) ** 2) / 200.0)
    c = 1 - np.maximum(a, b)
    cols = np.array([[230, 60, 60], [60, 200, 90], [70, 90, 230]], float)
    mix = (a[..., None] * cols[0] + b[..., None] * cols[1] + c[..., None] * cols[2]) / (a + b + c)[..., None]
    img = np.clip(mix * (0.25 + 0.25 * np.maximum(a, b))[..., None], 0, 255).astype(np.uint8)
    img[:, :4] = 0                                            # no molecules on the left edge
    return img


def test_apply_stretch_keeps_hue_and_black(tmp_path):
    p = tmp_path / "m.png"
    Image.fromarray(_dark_blend()).save(p)
    before = np.asarray(Image.open(p)).astype(float)
    spec = {"quantile": 0.995, "target": 0.9, "gamma": 1.0}
    rec = D.apply_stretch(p, spec)
    after = np.asarray(Image.open(p)).astype(float)
    on = before.max(axis=2) > 0
    assert (after[~on] == 0).all() and (after[on].max(axis=1) > 0).all()
    b2 = after[on].max(axis=1) / 255
    assert np.quantile(b2, 0.995) == pytest.approx(0.9, abs=0.01)
    assert rec["gain"] > 1.5 and rec["note"] == "brightness stretched to the 99.5th percentile; display only"
    # hue kept: channel ratios unchanged (within rounding)
    r0 = before[on] / before[on].max(axis=1, keepdims=True)
    r1 = after[on] / after[on].max(axis=1, keepdims=True)
    assert np.abs(r0 - r1).max() < 0.03
    # gamma > 1 lifts dim pixels more
    q = tmp_path / "g.png"
    Image.fromarray(_dark_blend()).save(q)
    D.apply_stretch(q, dict(spec, gamma=2.0))
    g2 = np.asarray(Image.open(q)).astype(float)
    assert (g2[on].max(axis=1) >= after[on].max(axis=1) - 1).all()
    assert D.stretch_note(dict(spec, quantile=0.99, gamma=2.0)) == \
        "brightness stretched to the 99th percentile, gamma 2; display only"


@pytest.fixture
def dark_tools(monkeypatch):
    """punkst stand-in that writes a dark blended 20 x 20 map at --out."""
    calls = []

    def run(cmd, **kw):
        cmd = [str(c) for c in cmd]
        calls.append(cmd)
        Image.fromarray(_dark_blend(20, 20)).save(cmd[cmd.index("--out") + 1])
    monkeypatch.setattr(D.tools, "run", run)
    return calls


def test_draw_factors_stretch(synth, dark_tools, tmp_path, run_json):  # noqa: F811
    out = tmp_path / "o" / "plain"
    code, res = run_json("draw", "factors", "-d", str(synth), *_box(), "-l", "t12-f4", "-o", str(out))
    assert code == 0, res.get("message")
    (plain,) = res["result"]["images"]
    prov = json.loads(Path(res["result"]["provenance"]).read_text())
    for k in D.STRETCH_DESTS:                   # not given: not in the Record, nor in the sidecar
        assert k not in prov["params"]
    assert "stretch" not in plain and "stretch" not in json.loads(Path(plain["path"] + ".json").read_text())
    out2 = tmp_path / "o" / "bright"
    code, res = run_json("draw", "factors", "-d", str(synth), *_box(), "-l", "t12-f4", "--stretch", "quantile",
                         "--orient", "yup", "-o", str(out2))
    assert code == 0, res.get("message")
    (img,) = res["result"]["images"]
    assert img["stretch"]["quantile"] == 0.995 and img["stretch"]["target"] == 0.9 and img["stretch"]["gain"] > 1
    side = json.loads(Path(img["path"] + ".json").read_text())
    assert side["stretch"]["note"].startswith("brightness stretched to the 99.5th percentile")
    prov = json.loads(Path(res["result"]["provenance"]).read_text())
    assert prov["params"]["stretch"] == "quantile" and "stretch_quantile" not in prov["params"]
    assert prov["notes"]["images"][0]["stretch"]["quantile"] == 0.995          # the value used, with its result
    a = np.asarray(Image.open(plain["path"]).convert("RGB")).astype(float)
    b = np.asarray(Image.open(img["path"]).convert("RGB")).astype(float)[::-1]      # undo yup
    assert b.max(axis=2).mean() > 1.5 * a.max(axis=2).mean()
    # wrong combinations: exit 4 naming what to do
    for extra, word in ((("--stretch", "quantile", "--top-only"), "--pixel-mode blend"),
                        (("--stretch", "quantile", "--pixel-mode", "majority"), "--pixel-mode blend"),
                        (("--stretch-quantile", "0.99"), "--stretch quantile"),
                        (("--gamma", "1.2"), "--stretch quantile"),
                        (("--stretch", "quantile", "--stretch-quantile", "1.5"), "(0, 1]"),
                        (("--stretch", "quantile", "--gamma", "0"), "> 0")):
        code, r = run_json("draw", "factors", "-d", str(synth), *_box(), "-l", "t12-f4", *extra,
                           "-o", str(tmp_path / "o" / "x"))
        assert code == 4 and word in r["message"], (extra, r.get("message"))
    code, r = run_json("draw", "factors", "-d", str(synth), *_box(), "-l", "t12-f4", "--stretch", "lin",
                       "-o", str(tmp_path / "o" / "x"))
    assert code == 2                                          # argparse names the choices


def test_draw_hex_stretch(synth, dark_tools, tmp_path, run_json, monkeypatch):  # noqa: F811
    hx = pd.DataFrame({"x": [920.0, 960.0], "y": [4020.0, 4060.0], "topK": [0, 1], "topP": [0.6, 0.7],
                       0: [0.6, 0.3], 1: [0.4, 0.7], 2: [0.0, 0.0], 3: [0.0, 0.0]})
    monkeypatch.setattr(D.M, "load_hexes", lambda *a, **k: hx)
    base = ["draw", "hex", "-d", str(synth), "-m", "t12-f4", *_box()]
    code, r = run_json(*base, "--stretch", "quantile", "-o", str(tmp_path / "h" / "x"))
    assert code == 4 and "--soft" in r["message"]
    code, r = run_json(*base, "--heat", "1", "--stretch", "quantile", "-o", str(tmp_path / "h" / "x"))
    assert code == 4 and "--vmax" in r["message"]
    code, r = run_json(*base, "--soft", "--stretch", "quantile", "--stretch-target", "0.8", "-o",
                       str(tmp_path / "h" / "soft"))
    assert code == 0, r.get("message")
    (img,) = r["result"]["images"]
    assert img["stretch"]["target"] == 0.8
    b = np.asarray(Image.open(img["path"]).convert("RGB")).max(axis=2) / 255
    assert np.quantile(b[b > 0], 0.995) == pytest.approx(0.8, abs=0.01)


# ---------------------------------------------------------------- real data (network)

@pytest.fixture
def online(cache):
    """Skip unless CartoStore answers over anonymous HTTPS (and CARTOAGENT_OFFLINE is unset)."""
    if os.environ.get("CARTOAGENT_OFFLINE", "") not in ("", "0"):
        pytest.skip("CARTOAGENT_OFFLINE is set")
    try:
        urllib.request.urlopen(M.https_src(f"{BULL}/catalog.yaml"), timeout=10).close()
    except OSError as e:
        pytest.skip(f"CartoStore not reachable: {e}")


def _mask_shift(a, b, k=4):
    """Best (dx, dy) and correlations of the blurred tissue masks of two images of one frame."""
    from PIL import ImageFilter

    def m(img):
        x = Image.fromarray(((img.sum(2) > 30) * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(2))
        return np.asarray(x, dtype=float)
    A, B = m(a), m(b)
    sc = {(dx, dy): np.corrcoef(A[k:-k, k:-k].ravel(), np.roll(np.roll(B, dy, 0), dx, 1)[k:-k, k:-k].ravel())[0, 1]
          for dx in range(-k, k + 1) for dy in range(-k, k + 1)}
    return max(sc, key=sc.get), sc[(0, 0)]


@pytest.mark.network
def test_bull2024_box_matches_catalog_raster(online, tmp_path, run_json):
    """draw factors of a 100 x 100 µm box is pixel aligned with the Catalog's own t12-f48 raster (what CartoScope
    shows); cells, hexagons and genes of the same frame come out the same size."""
    out = str(tmp_path / "b")
    box = ["--bbox", *map(str, BOX), "--scale", "1"]
    code, res = run_json("draw", "factors", "-d", BULL_ID, *box, "-l", "t12-f48,xeniumranger-cell", "-o", out)
    assert code == 0, res.get("message")
    f48 = res["result"]["images"][0]["path"]
    code, res = run_json("draw", "raster", "-d", BULL_ID, *box, "--raster", "t12-f48,dapi", "-o", out)
    assert code == 0, res.get("message")
    ras, dapi = (i["path"] for i in res["result"]["images"])
    assert res["result"]["images"][0]["resample"] == "nearest" and res["result"]["images"][1]["resample"] == "lanczos"
    a, b = rgb(f48), rgb(ras)
    assert a.shape == b.shape == (100, 100, 3) and (a.sum(2) > 0).mean() > 0.3
    shift, corr = _mask_shift(a, b)
    assert shift == (0, 0) and corr > 0.8
    code, res = run_json("draw", "cells", "-d", BULL_ID, *box, "-o", out)
    assert code == 0 and res["result"]["images"][0]["n_cells"] > 10
    code, res = run_json("draw", "hex", "-d", BULL_ID, "-m", "t12-f48", *box, "-o", out)
    assert code == 0 and res["result"]["images"][0]["n_hexagons"] > 20
    code, res = run_json("draw", "genes", "-d", BULL_ID, *box, "-g", "UMOD,PECAM1", "-o", out)
    assert code == 0, res.get("message")
    for p in ("b.xeniumranger-cells.png", "b.t12-f48-hex.png", "b.genes.png", "b.dapi-raster.png"):
        assert Image.open(tmp_path / p).size == (100, 100), p


@pytest.mark.network
def test_real_catalogs_ask(online, tmp_path, run_json):
    """Exit 3 with choices: several models and no --layers; a Multi-sample dataset without --sample."""
    code, res = run_json("draw", "factors", "-d", BULL_ID, "--bbox", *map(str, BOX), "-o", str(tmp_path / "x"))
    assert code == 3 and "t12-f48" in res["choices"]
    code, res = run_json("draw", "factors", "-d", MULTI_ID, "--bbox", *map(str, BOX), "-l", "t12-f48",
                         "-o", str(tmp_path / "x"))
    assert code == 3 and set(res["choices"]) == {"igan", "nondiseased"}
