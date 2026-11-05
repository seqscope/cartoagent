"""Tests for cartoagent.profile, `cartoagent profile axis` and `cartoagent plot profile` on synthetic molecules
with known geometry (ported from miniagent tests/test_profile.py; its end-to-end run on a local dataset is
replaced by an offline run on a synthetic Catalog with an in-memory molecule table)."""

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from cartoagent import colors as colmod, profile as PR, roi as roimod
from cartoagent.cli import build_parser
from cartoagent.errors import AmbiguousError, UserFixableError
from cartoagent.tsv import read_tsv
from helpers.catalogs import make_single
from helpers.frames import fake_molecules, patch_loaders


# ---------------------------------------------------------------- fakes

class FakeLayer:
    def __init__(self, lid, n, hard=False):
        self.id, self.n_labels, self.hard = lid, n, hard
        self.names = {k: f"L{k}" for k in range(n)}
        self.colors = colmod.make_table(range(n), colmod.palette(n), [f"L{k}" for k in range(n)])


DS = SimpleNamespace(name="synthetic", sample="s1")


def _table(x, y, k1, p1=None, k2=None, p2=None, count=None, cell=None, gene=None):
    n = len(x)
    df = pd.DataFrame({"x": np.asarray(x, float), "y": np.asarray(y, float),
                       "gene": gene if gene is not None else ["g"] * n,
                       "count": count if count is not None else np.ones(n), "cell_id": "c"})
    df["A_K1"] = np.asarray(k1)
    df["A_P1"] = np.ones(n) if p1 is None else np.asarray(p1, float)
    df["A_K2"] = -1 if k2 is None else np.asarray(k2)
    df["A_P2"] = 0.0 if p2 is None else np.asarray(p2, float)
    df["A_K3"], df["A_P3"] = -1, 0.0
    df["B_K1"] = cell if cell is not None else np.zeros(n, dtype=int)
    df["B_P1"] = 1.0
    df["roi"] = "profile"
    return df


# ---------------------------------------------------------------- geometry

def test_project_straight_line_sign_and_ends():
    ax = PR.Axis([[0, 0], [100, 0]])
    s, d, inside = ax.project([50, 50, -5, 105, 0, 100], [10, -5, 0, 0, 3, -3])
    assert s.tolist() == pytest.approx([50, 50, 0, 100, 0, 100])
    assert d.tolist() == pytest.approx([10, -5, 5, 5, 3, -3])   # > 0 left of +x travel in y-up = +y side
    assert inside.tolist() == [True, True, False, False, True, True]


def test_project_polyline_corners():
    ax = PR.Axis([[0, 0], [100, 0], [100, 100]])          # east, then north (left turn)
    assert ax.length == pytest.approx(200)
    s, d, inside = ax.project([50, 90, 110, 120, 100], [10, 50, -10, 50, 100])
    assert s.tolist() == pytest.approx([50, 150, 100, 150, 200])
    # (90, 50): left of the northward segment (west) -> +10; (110,-10): outer corner, right side -> -sqrt(200)
    assert d.tolist() == pytest.approx([10, 10, -np.sqrt(200), -20, 0])
    assert inside.all()
    # beyond the last vertex is dropped, beyond the first too
    _, _, ins = ax.project([100, -1], [101, 0])
    assert ins.tolist() == [False, False]


def test_axis_parsing_and_files(tmp_path):
    ax = PR.parse_axis_coords("0,0,10,0,10,10")
    assert ax.coords.shape == (3, 2) and ax.length == pytest.approx(20)
    for bad in ("0,0,1", "a,b,c,d", "1,2"):
        with pytest.raises(UserFixableError):
            PR.parse_axis_coords(bad)
    line = {"type": "LineString", "coordinates": [[0, 0], [5, 0], [5, 5]]}
    docs = {"bare": line, "feature": {"type": "Feature", "properties": {}, "geometry": line},
            "fc": {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}, "geometry": line}]},
            "wrapper": {"title": "ax", "geometry": {"type": "Feature", "properties": {}, "geometry": line}}}
    for k, doc in docs.items():
        p = tmp_path / f"{k}.geojson"
        p.write_text(json.dumps(doc))
        assert PR.load_axis(p).length == pytest.approx(10), k
    two = tmp_path / "two.geojson"
    two.write_text(json.dumps({"type": "MultiLineString", "coordinates": [[[0, 0], [1, 0]], [[0, 1], [1, 1]]]}))
    with pytest.raises(UserFixableError, match="exactly one LineString"):
        PR.load_axis(two)
    with pytest.raises(UserFixableError, match="not found"):
        PR.load_axis(tmp_path / "missing.geojson")
    # round trip through to_geojson
    p = tmp_path / "rt.geojson"
    p.write_text(json.dumps(ax.to_geojson()))
    assert np.allclose(PR.load_axis(p).coords, ax.coords)
    with pytest.raises(UserFixableError):
        PR.Axis([[1, 1], [1, 1]])


def test_band_polygon_matches_projection():
    ax = PR.Axis([[0, 0], [100, 0], [100, 100]])
    poly = ax.band_polygon(-20, 30, 50, 150)
    rng = np.random.default_rng(0)
    x, y = rng.uniform(-50, 200, 20000), rng.uniform(-60, 160, 20000)
    s, d, inside = ax.project(x, y)
    sel = inside & (s >= 50) & (s <= 150) & (d >= -20) & (d <= 30)
    inpoly = roimod.contains_xy(poly, x, y)
    # agree except for the polygonal approximation of the round wedge at the corner
    assert (sel != inpoly).mean() < 0.002
    straight = PR.Axis([[0, 0], [100, 0]]).band_polygon(-10, 25, 20, 70)
    assert straight.area == pytest.approx(50 * 35)


# ---------------------------------------------------------------- selection and aggregation

def _synthetic():
    # molecules along y = d around the x axis; label A by position: K0 for s < 50, K1 after; B = hard
    x = np.array([10, 20, 30, 40, 60, 70, 80, 90, 95, 50, 50, -5])
    y = np.array([0, 5, -5, 40, 0, 2, -2, 1, 0, 80, -80, 0])
    k1 = np.array([0, 0, 0, 0, 1, 1, 1, 1, 2, 0, 0, 0])
    p1 = np.array([1, 0.6, 1, 1, 1, 1, 1, 0.5, 1, 1, 1, 1])
    k2 = np.array([-1, 1, -1, -1, -1, -1, -1, 0, -1, -1, -1, -1])
    p2 = np.array([0, 0.4, 0, 0, 0, 0, 0, 0.5, 0, 0, 0, 0])
    cnt = np.array([1, 1, 1, 1, 2, 1, 1, 1, 1, 1, 1, 1], float)
    cell = np.array([0, 0, 1, 1, 1, 1, -1, 1, 1, 0, 0, 0])
    return _table(x, y, k1, p1, k2, p2, cnt, cell, gene=["a", "b"] * 6), PR.Axis([[0, 0], [100, 0]])


def test_select_band_roi_mask():
    df, ax = _synthetic()
    g, counts = PR.select(df, ax, -50, 50)
    assert counts == {"extracted": 12, "in_band": 9}                 # |y| 80 x2 and x = -5 dropped
    assert sorted(g["s"].round(3)) == sorted([10, 20, 30, 40, 60, 70, 80, 90, 95])
    g, _ = PR.select(df, ax, 0, 50)                                  # depth window: d >= 0 only
    assert len(g) == 7
    box = roimod.Roi("left", roimod.rect(0, -100, 50, 100))
    g, counts = PR.select(df, ax, -50, 50, rois=[box])
    assert counts["in_roi"] == 4
    g, counts = PR.select(df, ax, -50, 50, masks=[("A", {1, 2})])
    assert len(g) == 5 and set(g["A_K1"]) == {1, 2}
    with pytest.raises(UserFixableError):
        PR.select(df, ax, -50, 50, masks=[("Z", {1})])


def test_profile_fractions_and_coverage():
    df, ax = _synthetic()
    g, _ = PR.select(df, ax, -50, 50)
    edges = PR.bin_edges(ax.length, 50)
    assert edges.tolist() == [0, 50, 100]
    A, B = FakeLayer("A", 3), FakeLayer("B", 2, hard=True)
    p = PR.profile_table(DS, g, [A, B], edges)
    assert list(p.columns[:len(PR.PROFILE_COLS)]) == PR.PROFILE_COLS
    assert len(p) == 2 * 3 + 2 * 2                                    # dense: bins x labels
    a = p[p.layer == "A"].set_index(["bin", "K"])
    # bin 0: K0 = 1 + 0.6 + 1 + 1 = 3.6, K1 = 0.4; bin 1: K1 = 2 + 1 + 1 + 0.5 = 4.5, K0 = 0.5, K2 = 1
    assert a.loc[(0, 0), "mass"] == pytest.approx(3.6) and a.loc[(0, 1), "mass"] == pytest.approx(0.4)
    assert a.loc[(1, 1), "mass"] == pytest.approx(4.5) and a.loc[(1, 0), "mass"] == pytest.approx(0.5)
    assert a.loc[(1, 2), "mass"] == pytest.approx(1.0)
    assert a.loc[(0, 0), "fraction"] == pytest.approx(0.9)
    assert a.loc[(1, 1), "per1k"] == pytest.approx(1000 * 4.5 / 6)
    assert a.loc[(0, 0), "n_molecules"] == 4 and a.loc[(1, 1), "n_molecules"] == 4
    assert a.loc[(1, 0), "bin_count"] == 6 and a.loc[(1, 0), "bin_molecules"] == 5
    assert a.loc[(0, 0), "s_mid"] == 25 and a.loc[(1, 0), "s_end"] == 100
    for _, gb in p.groupby(["layer", "bin"]):
        assert gb["fraction"].sum() == pytest.approx(1.0)
    b = p[p.layer == "B"].set_index(["bin", "K"])
    # one molecule (count 1) of bin 1 has no cell label: coverage 5/6, missing never a label
    assert b.loc[(1, 0), "coverage"] == pytest.approx(5 / 6)
    assert b.loc[(1, 1), "mass"] == pytest.approx(5.0) and b.loc[(1, 0), "mass"] == 0
    # top-label weights
    h = PR.profile_table(DS, g, [A], edges, hard=True).set_index(["bin", "K"])
    assert h.loc[(0, 0), "mass"] == 4 and h.loc[(0, 1), "mass"] == 0
    assert h.loc[(1, 1), "mass"] == 5 and (h["weight"] == "top").all()
    assert (p["sample"] == "s1").all() and (p["dataset"] == "synthetic").all()


def test_profile2d_and_genes_add_up():
    df, ax = _synthetic()
    g, _ = PR.select(df, ax, -50, 50)
    edges, dedges = PR.bin_edges(ax.length, 50), PR.depth_edges(-50, 50, 20)
    assert dedges.tolist() == [-50, -30, -10, 10, 30, 50]
    A = FakeLayer("A", 3)
    p1 = PR.profile_table(DS, g, [A], edges)
    p2 = PR.profile2d_table(DS, g, [A], edges, dedges)
    assert list(p2.columns[:len(PR.PROFILE2D_COLS)]) == PR.PROFILE2D_COLS
    s1 = p1.groupby(["bin", "K"])["mass"].sum()
    s2 = p2.groupby(["bin", "K"])["mass"].sum()
    assert np.allclose(s1.values, s2.reindex(s1.index).values)
    # the molecule at y = 40 lands in the d bin 30..50
    assert p2[(p2.bin == 0) & (p2.dbin == 4) & (p2.K == 0)]["mass"].iloc[0] == pytest.approx(1.0)
    gt = PR.genes_table(g, ["a", "b"], edges)
    assert list(gt.columns) == PR.GENES_COLS
    assert gt.groupby("bin")["count"].sum().tolist() == pytest.approx([4, 6])
    assert gt.set_index(["bin", "gene"]).loc[(1, "a"), "per1k"] == pytest.approx(1000 * 4 / 6)   # a: counts 2 + 1 + 1


def test_summary_quantiles():
    assert PR.weighted_quantiles([1, 2, 3, 4], [1, 1, 1, 1], (0.1, 0.5, 0.9)) == [1, 2, 4]
    assert PR.weighted_quantiles([5, 1], [0, 3], (0.5,)) == [1]
    df, ax = _synthetic()
    g, _ = PR.select(df, ax, -50, 50)
    A = FakeLayer("A", 3)
    p = PR.profile_table(DS, g, [A], PR.bin_edges(ax.length, 50))
    sm = PR.summary_table(g, [A], p)
    assert list(sm.columns) == PR.SUMMARY_COLS
    sm = sm.set_index("K")
    assert sm.loc[0, "mass"] == pytest.approx(4.1) and sm.loc[1, "mass"] == pytest.approx(4.9)
    assert sm["share"].sum() == pytest.approx(1)
    assert sm.loc[0, "mean_s"] == pytest.approx((10 + 0.6 * 20 + 30 + 40 + 0.5 * 90) / 4.1)
    assert sm.loc[2, "s_q50"] == pytest.approx(95) and sm.loc[2, "peak_mass_s"] == 75
    assert sm.loc[1, "peak_fraction_s"] == 75
    # the fraction peak ignores bins below peak_min_count (bin 1 holds 6 molecules, bin 0 holds 4)
    sm2 = PR.summary_table(g, [A], p, peak_min_count=5).set_index("K")
    assert sm2.loc[0, "peak_fraction_s"] == 75 and sm2.loc[0, "peak_fraction"] == pytest.approx(0.5 / 6)
    assert sm2.loc[0, "peak_mass_s"] == 25


def test_zones(tmp_path):
    ax = PR.Axis([[0, 0], [100, 0], [100, 100]])
    with pytest.raises(UserFixableError):
        PR.parse_breaks("10,5")
    with pytest.raises(UserFixableError):
        PR.parse_breaks("0,500", ax.length)
    assert PR.parse_breaks("0,50,end", ax.length) == [0, 50, 200]
    zs = PR.zone_rois(ax, [0, 50, 200], -10, 10)
    assert [z.name for z in zs] == ["zone01", "zone02"]
    assert zs[0].geom.area == pytest.approx(50 * 20)
    assert zs[1].geom.area == pytest.approx(150 * 20, rel=0.01)       # corner: wedge in, notch out
    clip = roimod.Roi("c", roimod.rect(-1, -50, 60, 50))
    zc = PR.zone_rois(ax, [0, 50, 200], -10, 10, rois=[clip])
    assert zc[1].geom.area == pytest.approx(10 * 20)
    f = roimod.write_roi_collection(tmp_path / "z.rois.geojson", zs)
    back = roimod.load_rois(f)
    assert [r.name for r in back] == ["zone01", "zone02"]
    assert roimod.punkst_ok(back[1].geom)


def test_masks_parse():
    assert PR.parse_masks(["t12-f48:1,2", "xeniumranger-cell:3"]) == [("t12-f48", {1, 2}), ("xeniumranger-cell", {3})]
    for bad in ("t12-f48", "x:a", ":1"):
        with pytest.raises(UserFixableError):
            PR.parse_masks([bad])
    assert PR.parse_range("-10,40") == (-10, 40)
    with pytest.raises(UserFixableError):
        PR.parse_range("5,1")


# ---------------------------------------------------------------- plot

def _run(argv):
    args = build_parser().parse_args(argv)
    return args.func(args)


@pytest.fixture()
def tables(tmp_path):
    df, ax = _synthetic()
    g, _ = PR.select(df, ax, -50, 50)
    A, B = FakeLayer("A", 3), FakeLayer("B", 2, hard=True)
    edges = PR.bin_edges(ax.length, 10)
    out = tmp_path / "syn"
    PR.profile_table(DS, g, [A, B], edges).to_csv(f"{out}.profile.tsv", sep="\t", index=False)
    PR.profile2d_table(DS, g, [A, B], edges, PR.depth_edges(-50, 50, 25)).to_csv(
        f"{out}.profile2d.tsv", sep="\t", index=False)
    PR.genes_table(g, ["a", "b"], edges).to_csv(f"{out}.profile.genes.tsv", sep="\t", index=False)
    return out


def test_plot_profile_outputs(tables, tmp_path):
    out = tables
    res = _run(["plot", "profile", f"{out}.profile.tsv", "-k", "A:0,1", "--min-count", "0", "--smooth", "2",
                "--breaks", "50"])
    assert res["kind"] == "profile" and res["table_kind"] == "profile"
    assert Path(f"{out}.profile.png").exists() and Path(f"{out}.profile.pdf").exists()
    prov = json.loads(Path(f"{out}.profile.plot.provenance.json").read_text())
    assert prov["params"]["shown"] == {"A": [0, 1], "B": [1, 0]}     # B: -k for A only -> heaviest first
    cols = tmp_path / "c.tsv"
    cols.write_text("K\tname\thex\n0\tfirst\t#ff0000\n")
    _run(["plot", "profile", f"{out}.profile.tsv", "--stacked", "--others", "drop", "--value", "mass",
          "--colors", f"A:{cols}", "--min-count", "0", "-o", str(tmp_path / "st")])
    assert Path(tmp_path / "st.profile.png").exists()
    _run(["plot", "profile", f"{out}.profile2d.tsv", "--heatmap", "A:1", "--min-count", "0"])
    assert Path(f"{out}.profile2d.A_K1.png").exists()
    with pytest.raises(AmbiguousError):
        _run(["plot", "profile", f"{out}.profile2d.tsv", "--heatmap", "1", "--min-count", "0"])
    with pytest.raises(UserFixableError):
        _run(["plot", "profile", f"{out}.profile.tsv", "--heatmap", "A:1"])
    _run(["plot", "profile", f"{out}.profile.genes.tsv", "--min-count", "0"])
    assert Path(f"{out}.profile.genes.png").exists()
    bad = tmp_path / "bad.tsv"
    bad.write_text("a\tb\n1\t2\n")
    with pytest.raises(UserFixableError):
        _run(["plot", "profile", str(bad)])


def test_plot_profile_groups(tables, tmp_path, monkeypatch):
    """--groups: curves per label group (mass summed, fraction from the bin's labelled mass), labelled with the
    member K under --label-mode members:name; every group shown in group order."""
    from cartoagent import groups as G
    from cartoagent.commands._plot import profile as PP
    out = tables
    gfile = tmp_path / "groups.tsv"
    gfile.write_text("group\tcolor\torder\tbackground\nEarly\t#1f77b4\t1\tfalse\nLate\t#d62728\t2\tfalse\n\n"
                     "layer\tlabel\tgroup\nA\t0\tEarly\nA\t1\tLate\nA\t2\tLate\nB\t*\tEarly\n")
    prof = read_tsv(f"{out}.profile.tsv")
    agg = PP.aggregate_profile(prof, G.load_groups(gfile))
    a = agg[agg.layer == "A"]
    late = a[a.name == "Late"].set_index("bin")
    raw = prof[(prof.layer == "A") & prof.K.isin([1, 2])].groupby("bin")["mass"].sum()
    assert np.allclose(late["mass"].to_numpy(), raw.reindex(late.index).to_numpy())
    assert (late["members"] == "1,2").all() and set(a["K"]) == {0, 1}
    for _, gb in a[a.labeled_mass > 0].groupby("bin"):
        assert gb["fraction"].sum() == pytest.approx(1.0)
    labels = []
    monkeypatch.setattr(PP.P, "place_legends", lambda fig, specs, *a, **k: labels.append(
        [lab for spec in specs for lab, _ in spec["entries"]]))
    res = _run(["plot", "profile", f"{out}.profile.tsv", "--groups", str(gfile), "--label-mode", "members:name",
                "--min-count", "0", "-o", str(tmp_path / "grp")])
    assert res["grouped"] and res["shown"] == {"A": [0, 1], "B": [0]}
    assert labels[0] == ["0 Early", "1, 2 Late"]
    assert Path(tmp_path / "grp.profile.png").exists()
    p2 = PP.aggregate_profile(read_tsv(f"{out}.profile2d.tsv"), G.load_groups(gfile))
    assert {"dbin", "d_start", "members"} <= set(p2.columns)
    _run(["plot", "profile", f"{out}.profile2d.tsv", "--groups", str(gfile), "--heatmap", "A:1",
          "--min-count", "0", "-o", str(tmp_path / "grp2d")])
    assert Path(tmp_path / "grp2d.profile.A_K1.png").exists()
    with pytest.raises(UserFixableError):
        _run(["plot", "profile", f"{out}.profile.genes.tsv", "--groups", str(gfile)])


# ---------------------------------------------------------------- end to end (synthetic Catalog, offline)

@pytest.fixture()
def toy(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    cat = make_single(tmp_path / "toy")
    mol = fake_molecules(n=4000, genes=("NPHS1", "UMOD"), layers={"t12-f3": 3, "seg-cell": 2}, cell_id=200,
                         bbox=(0, 0, 100, 50), seed=3)
    calls = patch_loaders(monkeypatch, molecules=mol)
    return {"catalog": str(cat), "mol": mol, "calls": calls, "out": tmp_path / "res" / "p"}


def test_profile_axis_cli_synthetic(toy, run_json):
    out = toy["out"]
    code, p = run_json("profile", "axis", toy["catalog"], "--axis", "10,25,90,25", "--band", "15",
                       "-l", "t12-f3,seg-cell", "--bin", "20", "--depth-bin", "10", "-g", "NPHS1",
                       "--write-zones", "0,40,end", "-o", str(out))
    assert code == 0, p
    res = p["result"]
    for suf in (".profile.tsv", ".profile.summary.tsv", ".profile2d.tsv", ".profile.genes.tsv",
                ".profile.axis.geojson", ".profile.band.geojson", ".zones.rois.geojson", ".zone01.geojson",
                ".zone02.geojson", ".zones.tsv"):
        assert f"{out}{suf}" in res["outputs"], suf
    assert res["provenance"] == f"{out}.profile.provenance.json"
    # only the band's bounding box (+ pad, rounded outward) is extracted
    ext = toy["calls"]["molecules"][0]["rois"][0]
    assert ext.bounds == pytest.approx((9, 9, 91, 41))
    prof = read_tsv(f"{out}.profile.tsv")
    assert set(prof.layer) == {"t12-f3", "seg-cell"} and sorted(set(prof["bin"])) == [0, 1, 2, 3]
    assert np.allclose(prof.groupby(["layer", "bin"])["fraction"].sum(), 1, atol=1e-4)   # TSV keeps 6 digits
    # the band molecules, counted directly
    mol = toy["mol"]
    inband = (mol.x >= 10) & (mol.x <= 90) & ((mol.y - 25).abs() <= 15)
    t12 = prof[prof.layer == "t12-f3"]
    assert t12.groupby("bin")["bin_molecules"].first().sum() == int(inband.sum())
    assert t12.groupby("bin")["bin_count"].first().sum() == pytest.approx(float(mol.loc[inband, "count"].sum()))
    z = read_tsv(f"{out}.zones.tsv")
    assert z["n_molecules"].sum() == int(inband.sum()) and z["s_end"].tolist() == [40, 80]
    assert z["area_um2"].tolist() == pytest.approx([40 * 30, 40 * 30])
    # zone and band files carry the Dataset's catalogId (never '') and load as ROIs
    for f in (f"{out}.zone01.geojson", f"{out}.profile.band.geojson"):
        assert json.loads(Path(f).read_text())["catalogId"] == "toy-single"
    assert [r.name for r in roimod.load_rois(f"{out}.zones.rois.geojson")] == ["zone01", "zone02"]
    gt = read_tsv(f"{out}.profile.genes.tsv")
    assert gt["count"].sum() == pytest.approx(float(mol.loc[inband & (mol.gene == "NPHS1"), "count"].sum()))
    p2 = read_tsv(f"{out}.profile2d.tsv")
    assert set(p2["dbin"]) == {0, 1, 2}
    summ = read_tsv(f"{out}.profile.summary.tsv")
    assert list(summ.columns) == PR.SUMMARY_COLS
    assert np.allclose(summ.groupby("layer")["share"].sum(), 1)
    prov = json.loads(Path(f"{out}.profile.provenance.json").read_text())
    assert prov["params"]["d_min"] == -15 and prov["notes"]["counts"]["in_band"] == int(inband.sum())
    assert prov["params"]["catalog_id"] == "toy-single"
    # the result names the top labels per layer with their coverage
    assert {r["layer"] for r in res["summary"]} == {"t12-f3", "seg-cell"}
    # a mask on the cell layer, a depth window and the top-label weight
    code, p = run_json("profile", "axis", toy["catalog"], "--axis", "10,25,90,25", "--depth-range", "-5,15",
                       "--mask", "seg-cell:1", "--weight", "top", "-o", str(out) + "m")
    assert code == 0, p
    keep = (mol.x >= 10) & (mol.x <= 90) & (mol.y - 25 >= -5) & (mol.y - 25 <= 15) & (mol["seg-cell_K1"] == 1)
    assert p["result"]["counts"]["mask seg-cell:1"] == int(keep.sum()) and p["result"]["weight"] == "top"
    # errors: an axis far from the molecules, an unknown gene, --hard with --weight posterior
    code, p = run_json("profile", "axis", toy["catalog"], "--axis", "500,500,600,500", "-o", str(out) + "x")
    assert code == 4 and "no molecules in the band" in p["message"]
    code, p = run_json("profile", "axis", toy["catalog"], "--axis", "10,25,90,25", "-g", "NOPE", "-o", str(out) + "x")
    assert code == 4
    code, p = run_json("profile", "axis", toy["catalog"], "--axis", "10,25,90,25", "--hard", "--weight", "posterior",
                       "-o", str(out) + "x")
    assert code == 4


# ---------------------------------------------------------------- review fixes

def test_zone_at_bent_vertex_matches_projection():
    # a break on a vertex with a strong bend: the zone must follow the projection (bisector cut on the
    # inner side, the vertex wedge on the outer side), not a flat cap
    ax = PR.Axis([[0, 0], [100, 0], [150, 80], [150, 200], [60, 260]])
    rng = np.random.default_rng(2)
    x, y = rng.uniform(-60, 220, 100000), rng.uniform(-60, 320, 100000)
    s, d, inside = ax.project(x, y)
    zs = PR.zone_rois(ax, [0, 100, 120, ax.cum[2], ax.length], -30, 30)
    polys = [z.geom for z in zs]
    for z in zs:
        a, b = z.props["s_start"], z.props["s_end"]
        sel = inside & (s >= a) & ((s < b) | (b >= ax.length)) & (np.abs(d) <= 30)
        inpoly = roimod.contains_xy(z.geom, x, y)
        assert (sel != inpoly).sum() <= 0.003 * max(sel.sum(), 1), z.name
    # the zones tile the band: no overlap, same total area
    full = ax.band_polygon(-30, 30)
    assert sum(p.area for p in polys) == pytest.approx(full.area, rel=1e-4)
    for i in range(len(polys)):
        for j in range(i + 1, len(polys)):
            assert polys[i].intersection(polys[j]).area < 1e-3
    # a one-sided window at a corner (wedge only on the outer side)
    one = ax.band_polygon(5, 40, 50, 250)
    sel = inside & (s >= 50) & (s < 250) & (d >= 5) & (d <= 40)
    assert (sel != roimod.contains_xy(one, x, y)).sum() <= 0.003 * sel.sum()


def test_depth_range_negative_value_parses():
    base = ["profile", "axis", "x", "--axis", "-10,-5,20,3", "-o", "o"]
    assert build_parser().parse_args(base + ["--depth-range", "-50,100"]).depth_range == "-50,100"
    assert build_parser().parse_args(base + ["--depth-range=-50,-1e1"]).depth_range == "-50,-1e1"
    args = build_parser().parse_args(base)
    assert args.axis == "-10,-5,20,3" and args.dataset_pos == "x"


def test_smoothing_keeps_blanked_bins():
    from cartoagent.commands._plot import profile as CP
    v = np.array([0.5, 0.52, 0.9, 0.9, 0.9, 0.24, 0.2])
    ok = np.array([True, True, False, False, False, True, True])
    out = CP.display_values(v, ok, 3)
    assert np.isnan(out[2:5]).all()
    assert out[1] == pytest.approx(0.51) and out[5] == pytest.approx(0.22)
    assert np.array_equal(np.isnan(CP.display_values(v, ok, 1)), ~ok)
    M = np.array([[1.0, np.nan, 3.0], [np.nan, 2.0, 2.0]])
    S2 = CP.smooth2d(M, 3)
    assert np.array_equal(np.isnan(S2), np.isnan(M))
    assert S2[0, 0] == pytest.approx(1.0) and S2[1, 1] == pytest.approx(2.0)


def test_plot_blanks_edges_and_empty(tables, tmp_path, monkeypatch):
    import matplotlib.axes
    out = tables
    drawn, stacked = [], []
    orig_plot, orig_stack = matplotlib.axes.Axes.plot, matplotlib.axes.Axes.stackplot
    monkeypatch.setattr(matplotlib.axes.Axes, "plot",
                        lambda self, x, y, *a, **k: (drawn.append((np.asarray(x), np.asarray(y, float))),
                                                     orig_plot(self, x, y, *a, **k))[1])
    monkeypatch.setattr(matplotlib.axes.Axes, "stackplot",
                        lambda self, x, *ys, **k: (stacked.append(np.asarray(x)), orig_stack(self, x, *ys, **k))[1])
    # bins of 10 um; bin 5 (s 50-60) holds no molecule in the band, bins 4 and 6 do
    _run(["plot", "profile", f"{out}.profile.tsv", "-l", "A", "-k", "A:0,1", "--min-count", "1",
          "--smooth", "3", "-o", str(tmp_path / "sm")])
    assert drawn
    for x, y in drawn:
        assert np.isnan(y[5]) and np.isnan(y[0])        # blanked bins stay blank after smoothing
        assert np.isfinite(y[4]) and np.isfinite(y[6])
    _run(["plot", "profile", f"{out}.profile.tsv", "--stacked", "--min-count", "0", "-o", str(tmp_path / "st2")])
    assert stacked and stacked[0][0] == 0 and stacked[0][-1] == pytest.approx(100)   # bin edges, not centres
    for extra in ([], ["--stacked"]):
        with pytest.raises(UserFixableError):
            _run(["plot", "profile", f"{out}.profile.tsv", "-k", "A:99", "-l", "A", "--others", "drop",
                  "-o", str(tmp_path / "empty")] + extra)
