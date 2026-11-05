"""cartoagent.axis_options and `cartoagent profile axis-options / axis-pick` on synthetic point sets (offline).

Ported from carto-ops tests/test_axis_options.py (10 tests). The carto-ops dataset profile is gone: values that had no
code default there (min_points, the link distances, the --sections auto glass rule) are explicit arguments here, and
the "no profile" test checks that each missing one refuses with its Parameter-file key. The CLI tests run the two
commands on an in-memory hexagon table and check that the picked axis is read by `cartoagent profile axis`."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cartoagent import axis_options as ao, profile as PR
from cartoagent.axis_options import chains
from cartoagent.sections import MissingParam
from cartoagent.tsv import read_tsv
from helpers.catalogs import make_single
from helpers.frames import fake_molecules, patch_loaders


# ---------------------------------------------------------------- ported (carto-ops tests/test_axis_options.py)

def test_separate_columns_are_separate_options_and_link_joins_them():
    # two straight "columns" of blobs 10 um apart inside, 300 um gap between the columns' ends
    col1 = np.c_[np.zeros(100), np.arange(100) * 10.0]            # 0..990 um
    col2 = np.c_[np.zeros(50), 1290 + np.arange(50) * 10.0]        # 1290..1780 um
    xy = np.r_[col1, col2]
    cs = chains(xy, 50, min_points=10)
    assert len(cs) == 2                                            # piecemeal: both kept, longest first
    assert abs(cs[0]["length_um"] - 990) < 1 and abs(cs[1]["length_um"] - 490) < 1
    one = chains(xy, 400, min_points=10)
    assert len(one) == 1 and abs(one[0]["length_um"] - 1780) < 400 / 16  # bridges the gap (ends move < one cell)
    P = one[0]["path"]
    assert np.all(np.hypot(*np.diff(P, axis=0).T) <= 20.0 + 1e-9)  # densified to the step
    assert len(chains(xy, 50, min_points=60)) == 1                 # small pieces below min_points are not options


def test_um_per_unit():
    xy = np.c_[np.zeros(100), np.arange(100) * 20.0]              # coordinate unit = 0.5 um -> 990 um long
    cs = chains(xy, 50, um_per_unit=0.5, min_points=10)
    assert len(cs) == 1 and abs(cs[0]["length_um"] - 990) < 1
    # 1.0 on these 0.5 um coordinates DOUBLES the length (length_um = raw length x um_per_unit)
    c1 = chains(xy, 100, um_per_unit=1.0, min_points=10)
    assert len(c1) == 1 and abs(c1[0]["length_um"] - 2 * 990) < 1, c1[0]["length_um"]


def test_cycle_and_row_order():
    # a ring (cycle) with a long tail: the diameter runs from the far side of the ring to the tail end, whatever the
    # row order (a single sweep from row 0 can stop short on cyclic graphs)
    t = np.linspace(0, 2 * np.pi, 120, endpoint=False)
    ring = np.c_[200 * np.cos(t), 200 * np.sin(t)]
    tail = np.c_[200 + np.arange(1, 101) * 10.0, np.zeros(100)]
    xy = np.r_[ring, tail]
    L = [chains(xy[np.random.default_rng(s).permutation(len(xy))], 15, min_points=10)[0]["length_um"]
         for s in range(5)]
    assert max(L) - min(L) < 1e-6, L                               # row order does not change the answer
    assert L[0] > 1000 + 400 * 0.95, L                             # tail 1000 + ~half the ring (pi * 200 = 628)


def test_options_table_keeps_its_header_when_nothing_qualifies(toy, run_json):
    # carto-ops test_cli_uppercase_columns_and_empty_schema: the table is written with its header even without a
    # chain (here through the command: no qualifying piece exits 4, an empty mask too)
    out = toy["out"]
    code, p = run_json("profile", "axis-options", toy["catalog"], "--model", "t12-f3", "--factors", "1",
                       "--links", "50", "--min-points", "1000", "-o", str(out))
    assert code == 4 and "no chain" in p["message"]
    assert Path(f"{out}.options.tsv").read_text().splitlines()[0].split("\t") == ao.FIELDS
    assert len(Path(f"{out}.options.tsv").read_text().splitlines()) == 1
    code, p = run_json("profile", "axis-options", toy["catalog"], "--model", "t12-f3", "--factors", "2",
                       "--links", "50", "--min-points", "5", "-o", str(out) + "e")
    assert code == 4 and p["result"]["n_mask_points"] == 0
    assert len(Path(f"{out}e.options.tsv").read_text().splitlines()) == 1


def test_pieces_decided_on_raw_points():
    # two columns whose closest raw points are 395 um apart: joined at link 400, separate at link 390, whatever the
    # cell snap does to their centroids
    col1 = np.c_[np.zeros(100), np.arange(100) * 10.0]            # ends at y 990
    col2 = np.c_[np.full(100, 7.0), 990 + 395 + np.arange(100) * 10.0]  # first point 395.06 um from (0, 990)
    xy = np.r_[col1, col2]
    assert len(chains(xy, 400, min_points=10)) == 1
    assert len(chains(xy, 390, min_points=10)) == 2


def test_sections_npz_traces_each_section_alone(tmp_path):
    # two sections side by side, each a 1 mm column; at link 3000 um they would join if traced as one slide
    a1 = np.c_[np.zeros(101), np.arange(101) * 10.0]
    a2 = np.c_[np.full(101, 2000.0), np.arange(101) * 10.0]
    xy = np.r_[a1, a2]
    np.savez(tmp_path / "sections.npz", x=xy[:, 0], y=xy[:, 1], section=np.r_[[0] * 101, [1] * 101])
    sec = ao.section_ids(xy, None, str(tmp_path / "sections.npz"), lattice_um=10)
    rows, _ = ao.options(xy, sec, [3000], min_points=10)
    assert [(r["section"], r["chain"]) for r in rows] == [(0, 1), (1, 1)]
    assert all(1000 - 2 * 3000 / 16 <= r["length_um"] <= 1000 for r in rows), rows  # ends move < 2 cells
    s_, sel = ao.pick(xy, sec, 3000, [1], section=1, min_points=10)
    assert s_ == 1 and np.allclose(sel[0]["path"][:, 0], 2000.0)
    with pytest.raises(ao.AxisOptionsError, match="several sections"):
        ao.pick(xy, sec, 3000, [1], min_points=10)
    one = chains(xy, 3000, min_points=10)                          # without sections: one chain across both
    assert len(one) == 1 and one[0]["length_um"] > 2000
    with pytest.raises(ao.AxisOptionsError, match="from any row"):
        ao.section_ids(xy + 50, None, str(tmp_path / "sections.npz"), lattice_um=10)


def test_small_and_duplicate_inputs():
    c, _ = ao._raw_pieces(np.array([[0, 0], [0, 0], [0, 0], [100, 100], [100, 100], [100, 100], [100, 100]], float),
                          200)
    assert len(set(c)) == 1, c                                     # duplicates kept in the one piece
    c, _ = ao._raw_pieces(np.array([[0, 0], [10, 0], [500, 0]], float), 50)
    assert c[0] == c[1] != c[2], c                                 # three points: no Qhull, exact
    assert chains(np.array([[0, 0], [10, 0], [20, 0]], float), 50, min_points=30) == []
    assert chains(np.zeros((0, 2)), 50, min_points=1) == []


def test_sections_auto_and_detect_fixture(tmp_path):
    # two tissue blocks (lattices) 1 mm apart; the mask is a column inside each
    g = np.arange(0, 1500, 18.0)
    blk = np.array(np.meshgrid(g, g)).reshape(2, -1).T
    bg = np.r_[blk, blk + [2500, 0]]
    col = np.c_[np.full(80, 720.0), np.arange(80) * 18.0]
    xy = np.r_[col, col + [2500, 0]]
    ids = ao.section_ids(xy, bg, "auto", lattice_um=18, gap_um=100.0, min_mm2=1.0)
    assert len(set(ids[:80])) == 1 and len(set(ids[80:])) == 1 and ids[0] != ids[80], set(ids)
    ras = np.zeros((10, 20), int)                                  # a raster fixture at 250 um/bin ([y, x])
    ras[:, :8] = 1
    ras[:, 12:] = 2
    np.savez(tmp_path / "s.npz", sections=ras, um_per_bin=250.0)
    got = ao.section_ids(np.array([[100.0, 100.0], [4000.0, 100.0]]), None, str(tmp_path / "s.npz"))
    assert got.tolist() == [0, 1], got


def test_missing_values_refuse(toy, run_json):
    """carto-ops test_no_profile: without a value, tracing, --sections auto and the command refuse naming the
    Parameter-file key; 'none' sections need nothing; the pieces min_points drops are logged."""
    xy = np.c_[np.zeros(40), np.arange(40) * 10.0]
    with pytest.raises(ao.MissingValue, match="axis_options.min_points"):
        chains(xy, 50)
    with pytest.raises(ao.MissingValue, match="axis_options.lattice_um"):
        ao.section_ids(xy, xy, "auto")
    with pytest.raises(MissingParam, match="sections.hexagon_gap_um"):
        ao.section_ids(xy, xy, "auto", lattice_um=18)
    assert ao.section_ids(xy, None, "none").tolist() == [0] * 40
    logs = []
    tail = np.r_[xy, [[500.0, 0.0], [510.0, 0.0]]]                    # a 2-point piece below min_points
    assert len(chains(tail, 50, min_points=10, log=logs.append)) == 1
    assert logs == ["GATE axis_options.min_points=10 at link 50 um: dropped 1 of 2 pieces (2 of 42 points)"], logs
    out = toy["out"]
    code, p = run_json("profile", "axis-options", toy["catalog"], "--model", "t12-f3", "--factors", "1",
                       "--links", "200", "-o", str(out))
    assert code == 4 and "axis_options.min_points" in p["message"] and "--min-points" in p["message"]
    code, p = run_json("profile", "axis-options", toy["catalog"], "--model", "t12-f3", "--factors", "1",
                       "--min-points", "5", "-o", str(out))
    assert code == 4 and "axis_options.links_um" in p["message"]
    code, p = run_json("profile", "axis-options", toy["catalog"], "--model", "t12-f3", "--factors", "1",
                       "--min-points", "5", "--links", "200", "--sections", "auto", "-o", str(out))
    assert code == 4 and "sections.hexagon_gap_um" in p["message"]
    assert not Path(f"{out}.options.tsv").exists()
    # the values from a Parameter file
    pf = toy["tmp"] / "params.yaml"
    pf.write_text("axis_options:\n  min_points: 5\n  links_um: [200, 400]\n")
    code, p = run_json("profile", "axis-options", toy["catalog"], "--model", "t12-f3", "--factors", "1",
                       "--params", str(pf), "-o", str(out))
    assert code == 3 and p["result"]["links_um"] == [200.0, 400.0] and p["result"]["min_points"] == 5


def test_dense_blob_is_bounded():
    # 40,000 points at 18 um spacing (a 3.6 mm square) at an 800 um link: the cell snap keeps the graph small
    g = np.arange(200) * 18.0
    xy = np.array(np.meshgrid(g, g)).reshape(2, -1).T
    cs = chains(xy, 800, min_points=10)
    assert len(cs) == 1 and cs[0]["n_points"] == 40000 and cs[0]["length_um"] > 3582 * 1.3, cs[0]["length_um"]


# ---------------------------------------------------------------- the commands (synthetic Catalog, offline)

def hex_frame(points_by_k, K=3, model="t12-f3"):
    """A hexagon table as molecules.load_hexes returns it: roi x y topK topP 0..K-1 (top factor posterior 0.8)."""
    rows = []
    for k, pts in points_by_k.items():
        for x, y in pts:
            post = np.full(K, 0.2 / (K - 1))
            post[k] = 0.8
            rows.append({"roi": "all", "x": float(x), "y": float(y), "topK": int(k), "topP": 0.8,
                         **{i: float(post[i]) for i in range(K)}})
    df = pd.DataFrame(rows, columns=["roi", "x", "y", "topK", "topP"] + list(range(K)))
    df.attrs.update({"model": model, "source": "fake"})
    return df


def _hexes():
    # factor 1: an L-shaped column (x = 20, y 10..500; then y = 500, x 20..300) and a short separate piece far away
    # (x = 700, y 10..150); factor 0 everywhere else on a 10 um grid
    col = [(20.0, y) for y in np.arange(10, 501, 10.0)] + [(x, 500.0) for x in np.arange(30, 301, 10.0)]
    piece = [(700.0, y) for y in np.arange(10, 151, 10.0)]
    taken = set(col + piece)
    bg = [(x, y) for x in np.arange(0, 801, 10.0) for y in np.arange(0, 601, 10.0) if (x, y) not in taken]
    return hex_frame({1: col + piece, 0: bg})


@pytest.fixture()
def toy(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    cat = make_single(tmp_path / "toy")
    mol = fake_molecules(n=6000, genes=("NPHS1", "UMOD"), layers={"t12-f3": 3}, bbox=(0, 0, 400, 600), seed=1)
    calls = patch_loaders(monkeypatch, hexes=_hexes(), molecules=mol)
    return {"catalog": str(cat), "calls": calls, "mol": mol, "out": tmp_path / "res" / "ax", "tmp": tmp_path}


def test_axis_pick_is_read_by_profile_axis(toy, run_json):
    out = toy["out"]
    code, p = run_json("profile", "axis-options", toy["catalog"], "--model", "t12-f3", "--factors", "1",
                       "--links", "15,600", "--min-points", "5", "-o", str(out))
    assert code == 3, p.get("message")                           # ask the user: the options are the choices
    assert "--link 15 --chains 1" in p["choices"] and "--link 15 --chains 2" in p["choices"]
    assert "axis-pick" in p["message"]
    res = p["result"]
    for suf in (".options.tsv", ".options.png", ".options.npz", ".options.json"):
        assert f"{out}{suf}" in res["outputs"], suf
    opts = read_tsv(f"{out}.options.tsv")
    at15 = opts[opts.link_um == 15].sort_values("chain")
    assert at15["length_um"].tolist()[0] == pytest.approx(490 + 280, abs=10) and len(at15) == 2
    assert len(opts[opts.link_um == 600]) == 1                       # the far piece joins at 600 um
    assert res["gate_log"] and res["gate_log"][0].startswith("GATE axis_options.min_points=5")
    # pick the L-shaped chain and use it as the axis of `profile axis`
    axis = toy["tmp"] / "res" / "axis.geojson"
    code, p = run_json("profile", "axis-pick", str(out), "--link", "15", "--chains", "1", "-o", str(axis))
    assert code == 0, p.get("message")
    ax = PR.load_axis(axis)
    assert ax.length == pytest.approx(p["result"]["length_um"]) == pytest.approx(770, abs=10)
    assert Path(axis.with_suffix(".png")).exists()
    feat = json.loads(axis.read_text())
    assert feat["geometry"]["type"] == "LineString" and feat["properties"]["chains"] == [1]
    code, p = run_json("profile", "axis", toy["catalog"], "--axis-file", str(axis), "--band", "30", "--bin", "100",
                       "-o", str(toy["tmp"] / "res" / "prof"))
    assert code == 0, p.get("message")
    assert p["result"]["axis_length_um"] == pytest.approx(ax.length)
    # two chains joined into one line (gap bridged), and --reverse runs it the other way
    code, p = run_json("profile", "axis-pick", str(out), "--link", "15", "--chains", "1,2", "-o", str(axis))
    assert code == 0 and len(p["result"]["bridged_gaps_um"]) == 1 and p["result"]["bridged_gaps_um"][0] > 300
    two = PR.load_axis(axis)
    code, p = run_json("profile", "axis-pick", str(out), "--link", "15", "--chains", "1,2", "--reverse",
                       "-o", str(axis))
    assert code == 0 and np.allclose(PR.load_axis(axis).coords, two.coords[::-1])
    # a chain that does not exist, and a missing options run
    code, p = run_json("profile", "axis-pick", str(out), "--link", "15", "--chains", "3", "-o", str(axis))
    assert code == 4 and "not among 1..2" in p["message"]
    code, p = run_json("profile", "axis-pick", str(out) + "nope", "--link", "15", "--chains", "1", "-o", str(axis))
    assert code == 4 and "axis-options" in p["message"]


def test_axis_options_min_posterior_and_roi(toy, run_json):
    out = toy["out"]
    roi = toy["tmp"] / "left.geojson"
    roi.write_text(json.dumps({"type": "Polygon", "coordinates": [[[0, 0], [400, 0], [400, 600], [0, 600], [0, 0]]]}))
    code, p = run_json("profile", "axis-options", toy["catalog"], "--model", "t12-f3", "--factors", "1",
                       "--min-posterior", "0.5", "--links", "15", "--min-points", "5", "-r", str(roi), "-o", str(out))
    assert code == 3
    assert toy["calls"]["hexes"][-1]["rois"][0].name                 # the ROI reached the hexagon loader
    assert p["result"]["n_mask_points"] == 50 + 28 + 15               # the fake loader does not clip; the rule does
    code, p = run_json("profile", "axis-options", toy["catalog"], "--model", "t12-f3", "--factors", "7",
                       "--links", "15", "--min-points", "5", "-o", str(out))
    assert code == 4 and "outside 0..2" in p["message"]
