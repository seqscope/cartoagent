"""Marker ceiling (cartoagent/ceiling.py, `cartoagent marker-ceiling`, `cartoagent plot ceiling`)."""

import json

import numpy as np
import pandas as pd
import pytest
from helpers.catalogs import make_single
from helpers.frames import fake_boundaries, fake_cells, fake_molecules, patch_loaders

from cartoagent import ceiling as CE, markershares as MS
from cartoagent.errors import UserFixableError

GENES = ["MS4A1", "CD79A", "CD3E", "LILRA4", "GNLY", "UMOD"]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_S3_REGION", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    return tmp_path


@pytest.fixture
def toy(env):
    folder = make_single(env / "single")
    (folder / "genes_bin_counts.json").write_text(json.dumps([{"gene": g, "count": 10, "bin": 1} for g in GENES]))
    return folder


def _classes():
    a = CE.MarkerClass("A", ["A"], ["ga"], {0})
    b = CE.MarkerClass("B", ["B"], ["gb"], {1})
    return [a, b]


# ---------------------------------------------------------------- oracle by hand

def test_one_cell_mixing_two_classes():
    # cell c1: 3 A + 1 B marker molecules (count), cell c2: 2 B, and 1 B molecule in no cell
    cls = np.array([0, 0, 0, 1, 1, 1, 1])
    cnt = np.array([1, 1, 1, 1, 1, 1, 1], dtype=float)
    ids = np.array(["c1", "c1", "c1", "c1", "c2", "c2", None], dtype=object)
    k1 = np.array([0, 0, 1, 1, 1, -1, 1])          # the layer's own labels
    tab = CE.ceiling_table(cls, cnt, _classes(), [{"unit": "cells", "codes": CE.id_codes(ids), "area": 50.0}],
                           "lay", k1)
    cells = tab[tab["kind"] == "oracle"].set_index("class")
    # c1 -> A (3 matched; its B molecule is lost), c2 -> B (2 matched); the B molecule in no cell is lost
    assert cells.loc["A", "share"] == 1.0
    assert np.isclose(cells.loc["B", "share"], 2 / 4)
    assert np.isclose(cells.loc[CE.ALL, "share"], 5 / 7) and cells.loc[CE.ALL, "n_molecules"] == 7
    assert np.isclose(cells.loc[CE.ALL, "outside_share"], 1 / 7) and cells.loc[CE.ALL, "n_units"] == 2
    act = tab[tab["kind"] == "actual"].set_index("class")
    assert np.isclose(act.loc["A", "share"], 2 / 3) and np.isclose(act.loc["B", "share"], 3 / 4)
    assert act.loc["A", "unit"] == "lay" and np.isclose(act.loc[CE.ALL, "outside_share"], 1 / 7)
    assert list(tab.columns[:5]) == ["class", "unit", "unit_area_um2", "share", "n_molecules"]


def test_oracle_bounds_any_labelling():
    rng = np.random.default_rng(1)
    cls, unit = rng.integers(0, 3, 200), rng.integers(0, 15, 200)
    cnt = rng.integers(1, 4, 200).astype(float)
    best, _, _ = CE.oracle(cls, cnt, unit, 3)
    for _ in range(50):
        lab = rng.integers(0, 3, 15)           # any one-label-per-unit labelling
        assert (cnt[lab[unit] == cls]).sum() <= best.sum() + 1e-9


def test_bins_on_the_coordinate_grid_are_exact():
    x = np.array([0.0, 1.999, 2.0, 3.5, -0.001, 5.9, 6.0])
    y = np.array([0.0, 1.0, 0.5, 1.999, 0.0, 0.0, 0.0])
    codes = CE.bin_codes(x, y, 2.0)
    assert codes[0] == codes[1]                      # [0, 2) x [0, 2)
    assert codes[2] == codes[3] != codes[0]          # x in [2, 4)
    assert codes[4] not in codes[[0, 2, 5, 6]]       # x < 0 is bin -1
    assert codes[5] != codes[6]                      # 5.9 in [4, 6), 6.0 in [6, 8)
    assert len(set(codes)) == 5
    # bins of side 2 on these molecules: classes A A | B B | A | A | B
    cls = np.array([0, 0, 1, 1, 0, 0, 1])
    tab = CE.ceiling_table(cls, np.ones(7), _classes(), [{"unit": CE.bin_unit(2), "codes": codes, "area": 4.0}],
                           "lay", np.full(7, -1))
    r = tab[(tab["kind"] == "oracle")].set_index("class")
    assert r.loc[CE.ALL, "share"] == 1.0 and r.loc[CE.ALL, "unit"] == "bin2" and r.loc[CE.ALL, "n_units"] == 5
    # side 4: [0,4) holds A A B B (tie -> first class A), [-4,0) A, [4,8) A B
    tab4 = CE.ceiling_table(cls, np.ones(7), _classes(), [{"unit": "bin4", "codes": CE.bin_codes(x, y, 4.0)}],
                            "lay", np.full(7, -1))
    r4 = tab4[tab4["kind"] == "oracle"].set_index("class")
    assert np.isclose(r4.loc["A", "share"], 1.0) and np.isclose(r4.loc["B", "share"], 0.0)
    assert np.isclose(r4.loc[CE.ALL, "share"], 4 / 7)


def test_build_classes_merges_shared_matches():
    sets = [MS.GeneSet("CD4+ T / Treg", ["CD3E"], MS.parse_match("lda:13"), "lda:13"),
            MS.GeneSet("pDC", ["LILRA4"], MS.parse_match("lda:13"), "lda:13"),
            MS.GeneSet("Myeloid", ["CD14"], MS.parse_match("lda:Macrophage,15"), "")]
    names = {13: "T", 15: "Mono", 10: "Macrophage", 37: "Macrophage"}
    cl = CE.build_classes(sets, "lda", names)
    assert [c.name for c in cl] == ["CD4+ T / Treg / pDC", "Myeloid"]
    assert cl[0].genes == ["CD3E", "LILRA4"] and cl[1].ks == {10, 15, 37}
    sets[1].klass = "pDC"                              # a class column keeps them apart
    sets[0].klass = "T"
    assert [c.name for c in CE.build_classes(sets, "lda", names)] == ["T", "pDC", "Myeloid"]
    with pytest.raises(UserFixableError, match="no matching labels"):
        CE.build_classes([MS.GeneSet("x", ["G"])], "lda", names)
    two = [MS.GeneSet("a", ["G"], MS.parse_match("lda:13")), MS.GeneSet("b", ["G"], MS.parse_match("lda:15"))]
    with pytest.raises(UserFixableError, match="two classes"):
        CE.build_classes(two, "lda", names)
    grp = CE.build_classes([MS.GeneSet("m", ["G"], MS.parse_match("Myeloid"))], "lda", names,
                           groups={"Myeloid": [10, 15]})
    assert grp[0].ks == {10, 15}


# ---------------------------------------------------------------- command

def _sets_file(path):
    path.write_text("set\tgene\tmatch\nB Cell\tMS4A1,CD79A\tt12-f3:0\nT Cell\tCD3E\tt12-f3:1\n"
                    "pDC\tLILRA4\tt12-f3:1\nNK Cell\tGNLY\tt12-f3:2\n")
    return path


def _roi(env):
    p = env / "roi.geojson"
    p.write_text(json.dumps({"type": "Feature", "properties": {"name": "infiltrate"}, "geometry": {
        "type": "Polygon", "coordinates": [[[0, 0], [100, 0], [100, 50], [0, 50], [0, 0]]]}}))
    return p


def test_marker_ceiling_command(toy, env, monkeypatch, run_json):
    mol = fake_molecules(900, genes=GENES, layers={"t12-f3": 3}, cell_id=60, seed=2, roi="infiltrate")
    cells = fake_cells(60, K=2, seed=2, roi="infiltrate")
    cells["cell_id"] = [f"cell{i}" for i in range(60)]
    patch_loaders(monkeypatch, molecules=mol, boundaries=fake_boundaries(cells=cells, side=6.0, roi="infiltrate"))
    out = env / "res" / "inf"
    code, payload = run_json("marker-ceiling", str(toy), "-r", str(_roi(env)), "--gene-sets",
                             str(_sets_file(env / "sets.tsv")), "--layer", "t12-f3", "--bins", "2,6", "-o", str(out))
    assert code == 0, payload
    res = payload["result"]
    assert res["units"] == ["cells", "bin2", "bin6"]
    assert res["classes"] == ["B Cell", "T Cell / pDC", "NK Cell"]
    tab = pd.read_csv(f"{out}.ceiling.tsv", sep="\t")
    assert set(tab["unit"]) == {"cells", "bin2", "bin6", "t12-f3"}
    cel = tab[(tab["unit"] == "cells") & (tab["class"] == CE.ALL)].iloc[0]
    assert cel["unit_area_um2"] == 36.0                # median area of the 6 µm square cells
    assert tab.loc[tab["unit"] == "bin6", "unit_area_um2"].iloc[0] == 36.0
    # actual share = marker count whose K1 is in the class's match, by hand
    mk = mol[mol["gene"].astype(str).isin(["MS4A1", "CD79A", "CD3E", "LILRA4", "GNLY"])]
    want = {"MS4A1": {0}, "CD79A": {0}, "CD3E": {1}, "LILRA4": {1}, "GNLY": {2}}
    hit = [k in want[g] for g, k in zip(mk["gene"].astype(str), mk["t12-f3_K1"])]
    act = tab[(tab["kind"] == "actual") & (tab["class"] == CE.ALL)].iloc[0]
    assert np.isclose(act["share"], mk.loc[hit, "count"].sum() / mk["count"].sum())
    # the cell oracle by hand
    has = ~mk["cell_id"].astype(str).isin(["UNASSIGNED"])
    cls = mk["gene"].astype(str).map({"MS4A1": 0, "CD79A": 0, "CD3E": 1, "LILRA4": 1, "GNLY": 2})
    t = pd.crosstab(mk.loc[has, "cell_id"].astype(str), cls[has], values=mk.loc[has, "count"], aggfunc="sum").fillna(0)
    assert np.isclose(cel["share"], t.max(axis=1).sum() / mk["count"].sum())
    wide = pd.read_csv(f"{out}.ceiling.by-class.tsv", sep="\t")
    assert list(wide.columns) == ["class", "sets", "genes", "match", "n_molecules", "cells", "bin2", "bin6", "actual"]
    assert wide["class"].iloc[0] == CE.ALL and wide.loc[2, "sets"] == "T Cell | pDC"
    assert (env / "res" / "inf.ceiling.provenance.json").exists()


def test_marker_ceiling_polygon_join_without_cell_ids(toy, env, monkeypatch, run_json):
    mol = fake_molecules(500, genes=GENES, layers={"t12-f3": 3}, cell_id=None, seed=4, roi="infiltrate")
    cells = fake_cells(30, K=2, seed=4, roi="infiltrate")
    patch_loaders(monkeypatch, molecules=mol, boundaries=fake_boundaries(cells=cells, side=10.0, roi="infiltrate"))
    out = env / "vhd"
    code, payload = run_json("marker-ceiling", str(toy), "-r", str(_roi(env)), "--gene-sets",
                             str(_sets_file(env / "sets.tsv")), "--layer", "t12-f3", "--bins", "4", "-o", str(out))
    assert code == 0, payload
    assert payload["result"]["units"] == ["cells", "bin4"]
    tab = pd.read_csv(f"{out}.ceiling.tsv", sep="\t")
    cel = tab[(tab["unit"] == "cells") & (tab["class"] == CE.ALL)].iloc[0]
    assert cel["unit_area_um2"] == 100.0 and 0 < cel["outside_share"] < 1
    code, payload = run_json("marker-ceiling", str(toy), "-r", str(_roi(env)), "--gene-sets",
                             str(_sets_file(env / "sets.tsv")), "--layer", "t12-f3", "--no-cells", "-o", str(out))
    assert code == 0 and payload["result"]["units"][0] == "bin2"


def test_marker_ceiling_help_and_errors(toy, env, monkeypatch, run_json, capsys):
    from cartoagent import cli
    with pytest.raises(SystemExit):
        cli.main(["marker-ceiling", "--help"])
    text = " ".join(capsys.readouterr().out.split())
    assert "upper bound for any one-label-per-unit annotation, given the marker classes" in text
    patch_loaders(monkeypatch, molecules=fake_molecules(50, genes=GENES, seed=1, roi="infiltrate"))
    sets = env / "nomatch.tsv"
    sets.write_text("set\tgene\nB\tMS4A1\n")
    code, payload = run_json("marker-ceiling", str(toy), "-r", str(_roi(env)), "--gene-sets", str(sets),
                             "--layer", "t12-f3", "-o", str(env / "x"))
    assert code == 4 and "no matching labels" in payload["message"]
    code, payload = run_json("marker-ceiling", str(toy), "--gene-sets", str(_sets_file(env / "s.tsv")),
                             "--layer", "t12-f3", "-o", str(env / "x"))
    assert code == 4 and "-r" in payload["message"]


# ---------------------------------------------------------------- plot

def test_plot_ceiling(toy, env, monkeypatch, run_json):
    mol = fake_molecules(900, genes=GENES, layers={"t12-f3": 3}, cell_id=60, seed=2, roi="infiltrate")
    cells = fake_cells(60, K=2, seed=2, roi="infiltrate")
    cells["cell_id"] = [f"cell{i}" for i in range(60)]
    patch_loaders(monkeypatch, molecules=mol, boundaries=fake_boundaries(cells=cells, side=7.0, roi="infiltrate"))
    out = env / "res" / "inf"
    code, payload = run_json("marker-ceiling", str(toy), "-r", str(_roi(env)), "--gene-sets",
                             str(_sets_file(env / "sets.tsv")), "--layer", "t12-f3", "-o", str(out))
    assert code == 0, payload
    code, payload = run_json("plot", "ceiling", f"{out}.ceiling.tsv", "--layer-label", "LDA")
    assert code == 0, payload
    res = payload["result"]
    assert res["units"] == ["cells", "bin6"] and res["figures"][0]["png"].endswith("inf.ceiling.png")
    code, payload = run_json("plot", "ceiling", f"{out}.ceiling.tsv", "--unit", "bin2", "-o", str(env / "b2"))
    assert code == 0 and payload["result"]["units"] == ["bin2"]
    code, payload = run_json("plot", "ceiling", f"{out}.ceiling.tsv", "--unit", "bin5", "-o", str(env / "b5"))
    assert code == 4
