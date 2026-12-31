"""The options of `composition`, `crosstab` and `pseudobulk` that choose, split, pool and stack: --mask, --mask-not, --by,
--pool, --samples, --pool-samples, --sample-fields, and --exclude-labels, --within and --list-min of `composition`;
and `plot composition` on a crosstab table and on relative shares.

Offline: the synthetic Catalogs of test_dataset with made-up molecule tables in place of the punkst extraction
(helpers.frames.patch_loaders). The steps themselves are cartoagent-lite's (lite/tests/test_parts.py)."""

import json

import numpy as np
import pandas as pd
import pytest
import yaml

from cartoagent import layers as laymod, molecules as M, summaries as S
from cartoagent.commands import pseudobulk as PB
from cartoagent.dataset import Dataset, open_dataset
from helpers.catalogs import sample_folders, write_table
from helpers.frames import patch_loaders
from test_dataset import env, store  # noqa: F401  (fixtures)

# per ROI: x y gene count cell_id | t12-f3 K1 P1 K2 P2 K3 P3 | seg-cell K1 P1 | dist
ROWS = {
    "r1": [(10, 10, "NPHS1", 1, "c1", 0, .8, 1, .2, -1, 0, 0, 1.0, -1.0),
           (20, 10, "NPHS1", 2, "c1", 0, 1.0, -1, 0, -1, 0, 0, 1.0, 0.0),
           (30, 10, "UMOD", 1, "c2", 1, .6, 2, .4, -1, 0, 1, 1.0, 3.0),
           (40, 10, "UMOD", 1, "UNASSIGNED", -1, 0, -1, 0, -1, 0, -1, 0.0, np.nan)],
    "r2": [(60, 30, "UMOD", 3, "c3", 1, 1.0, -1, 0, -1, 0, 1, 1.0, 5.0),
           (70, 30, "NPHS1", 1, "c4", 0, .5, 2, .5, -1, 0, 0, 1.0, 9.0)],
}
COLS = ["x", "y", "gene", "count", "cell_id", "t12-f3_K1", "t12-f3_P1", "t12-f3_K2", "t12-f3_P2", "t12-f3_K3", "t12-f3_P3",
        "seg-cell_K1", "seg-cell_P1", "dist"]


def _frame(rows, roi):
    t = pd.DataFrame(rows, columns=COLS)
    t["roi"] = roi
    for c in COLS[5:13]:
        t[c] = t[c].astype(int if "_K" in c else float)
    return t


def _read(path):
    return pd.read_csv(path, sep="\t")


def _square(name, x0, x1, *holes, y1=50):
    ring = [[x0, 0], [x1, 0], [x1, y1], [x0, y1], [x0, 0]]
    return {"type": "Feature", "properties": {"name": name}, "geometry": {"type": "Polygon", "coordinates": [ring, *holes]}}


def _rois(path, *feats):
    path.write_text(json.dumps({"type": "FeatureCollection", "features": list(feats)}))
    return str(path)


@pytest.fixture
def toy(store, monkeypatch, tmp_path):
    """toy-single: the ROIs by name; r12 is r1 and r2 together (so it overlaps both), the whole Sample is 'all'."""
    seen = []

    def loader(ds, rois=None, layers=None, genes=None, extra_columns=None, **kw):
        lays = laymod.resolve_many(ds, layers)
        parts = []
        for reg in M.regions(rois):
            rows = ROWS.get(reg.name) if reg.name in ROWS else ROWS["r1"] + ROWS["r2"] if reg.name in ("all", "r12") else []
            parts.append(_frame(rows, reg.name))
        df = pd.concat(parts, ignore_index=True)
        if genes:
            df = df[df["gene"].isin(genes)].reset_index(drop=True)
        seen.append({"layers": [ly.id for ly in lays], "extra": extra_columns})
        if extra_columns and "dist" not in extra_columns:
            from cartoagent.errors import UserFixableError
            raise UserFixableError(f"no column {extra_columns}")
        if not extra_columns:
            df = df.drop(columns="dist")
        df.attrs.update(layers=[ly.id for ly in lays], route="pmtiles", source=["pmtiles"], joins=[], coord_mode="pmtiles")
        return df

    patch_loaders(monkeypatch, molecules=loader)
    return {"roi": _rois(tmp_path / "rois.geojson", _square("r1", 0, 50), _square("r2", 50, 100)),
            "both": _rois(tmp_path / "both.geojson", _square("r12", 0, 100)),
            "empty": _rois(tmp_path / "empty.geojson", _square("nowhere", 500, 600)),
            "out": tmp_path / "out", "seen": seen}


def _comp(run_json, toy, name, *more, layers="t12-f3"):
    out = toy["out"] / name
    code, p = run_json("composition", "-d", "toy-single", "-l", layers, "-o", str(out), *more)
    assert code == 0, p
    prov = json.loads((toy["out"] / f"{name}.composition.provenance.json").read_text())
    return _read(f"{out}.composition.tsv"), p["result"], prov


# ---------------------------------------------------------------- masks

def test_masks(run_json, toy):
    c, r, prov = _comp(run_json, toy, "m", "-r", toy["roi"], "--mask", "seg-cell:0")
    a = c[c.roi == "r1"]
    assert a["mass"].tolist() == pytest.approx([2.8, 0.2, 0]) and a["fraction"].tolist() == pytest.approx([14 / 15, 1 / 15, 0])
    assert set(a["total_count"]) == {3} and set(a["coverage"]) == {1} and set(c["layer"]) == {"t12-f3"}
    assert toy["seen"][-1]["layers"] == ["t12-f3", "seg-cell"], "the layer of the mask is read, not reported"
    assert prov["params"]["mask"] == ["seg-cell:0"] and prov["params"]["method"] == "molecule table"
    assert prov["params"]["punkst_skipped"] == "--mask given" and "by" not in prov["params"]
    assert prov["notes"]["selection"] == {"read": 9.0, "mask seg-cell:0": 4.0} == r["selection"]
    n, _, _ = _comp(run_json, toy, "n", "-r", toy["roi"], "--mask-not", "seg_cell:0")
    a = n[n.roi == "r1"]
    assert a["mass"].tolist() == pytest.approx([0, 0.6, 0.4]) and set(a["total_count"]) == {2}
    assert set(a["coverage"]) == {0.5}, "a molecule without a label passes --mask-not"
    # the masked composition is the row of the crosstab of the two layers
    out = toy["out"] / "x"
    code, p = run_json("crosstab", "-d", "toy-single", "-r", toy["roi"], "-a", "seg-cell", "-b", "t12-f3", "--no-pvalue",
                       "-o", str(out))
    assert code == 0, p
    row = _read(f"{out}.crosstab.tsv").query("roi == 'r1' and K_a == 0").set_index("K_b")
    a = c[c.roi == "r1"].set_index("K")
    assert row["joint"].tolist() == pytest.approx(a.loc[row.index, "mass"].tolist())
    assert row["frac_of_a"].tolist() == pytest.approx(a.loc[row.index, "fraction"].tolist())
    assert "mask" not in p["result"] and "selection" not in p["result"]


def test_mask_leaves_a_region_empty(run_json, toy):
    c, r, _ = _comp(run_json, toy, "e", "-r", toy["roi"], "-r", toy["empty"], "--mask", "t12-f3:2,0", "--mask-not",
                    "seg-cell:1")
    assert list(dict.fromkeys(c["roi"])) == ["r1", "r2"] and r["empty_rois"] == ["nowhere"]


def test_holes_are_left_out(run_json, toy, tmp_path):
    hole = [[15, 5], [25, 5], [25, 15], [15, 15], [15, 5]]
    holed = _rois(tmp_path / "holed.geojson", _square("r1", 0, 50, hole))
    c, r, prov = _comp(run_json, toy, "h", "-r", holed, "--mask", "seg-cell:0")
    assert c["total_count"].iloc[0] == 1 and prov["notes"]["holes_left_out"] == 2 == r["holes_left_out"]
    c, _, prov = _comp(run_json, toy, "hb", "-r", holed, "--bbox", "0,0,45,45", "--mask", "seg-cell:0")
    assert c["total_count"].iloc[0] == 3 and "holes_left_out" not in prov["notes"], "--bbox keeps no hole"
    c, _, prov = _comp(run_json, toy, "h0", "-r", holed)
    assert c["total_count"].iloc[0] == 5 and "holes_left_out" not in prov["notes"], "without the options: as before"


# ---------------------------------------------------------------- parts

def test_parts_add_up(run_json, toy):
    whole, _, _ = _comp(run_json, toy, "w", "-r", toy["roi"])
    c, r, prov = _comp(run_json, toy, "d", "-r", toy["roi"], "--by", "dist:0,5")
    assert toy["seen"][-1]["extra"] == ["dist"] and list(c.columns)[-3:] == ["region", "by", "part"]
    assert list(dict.fromkeys(c["roi"])) == ["r1 dist<0", "r1 dist 0..5", "r1 dist=NA", "r2 dist>=5"]
    assert prov["params"]["by"] == "dist" and prov["params"]["cuts"] == [0, 5]
    assert prov["notes"]["empty_parts"] == ["r1 dist>=5", "r2 dist<0", "r2 dist 0..5"]
    for by in ("dist:0,5", "in_cell"):
        c, _, _ = _comp(run_json, toy, "p", "-r", toy["roi"], "--by", by)
        got = c.groupby(["region", "K"])["mass"].sum().to_numpy()
        assert got == pytest.approx(whole.groupby(["roi", "K"])["mass"].sum().to_numpy()), by
    assert c["part"].fillna("NA").drop_duplicates().tolist() == ["yes", "no"]
    out = toy["out"] / "xg"
    code, p = run_json("crosstab", "-d", "toy-single", "-r", toy["roi"], "-a", "seg-cell", "-b", "t12-f3", "--genes",
                       "UMOD,NPHS1", "--by", "gene", "--no-pvalue", "-o", str(out))
    assert code == 0, p
    ct = _read(f"{out}.crosstab.tsv")
    assert list(dict.fromkeys(ct["roi"])) == ["r1 gene=UMOD", "r1 gene=NPHS1", "r2 gene=UMOD", "r2 gene=NPHS1"]
    assert list(ct.columns)[-3:] == ["region", "by", "part"]
    assert ct[ct.region == "r1"]["joint"].sum() == pytest.approx(4.0)
    pb = toy["out"] / "pb"
    code, p = run_json("pseudobulk", "-d", "toy-single", "-r", toy["roi"], "-l", "t12-f3", "--by", "in_cell", "--long",
                       "--hard", "-o", str(pb))
    assert code == 0, p
    names = [f.rsplit("/", 1)[1] for f in p["result"]["outputs"]]
    assert names == ["pb.r1_in_cell_yes.pseudobulk.tsv", "pb.r1_in_cell_no.pseudobulk.tsv",
                     "pb.r2_in_cell_yes.pseudobulk.tsv", "pb.pseudobulk.long.tsv"]
    long = _read(f"{pb}.pseudobulk.long.tsv")
    assert list(long.columns) == ["roi", "K", "gene", "count", "p1_sum", "region", "by", "part"]
    # the figure commands read the split tables
    for kind, table in (("composition", f"{toy['out'] / 'p'}.composition.tsv"), ("crosstab", f"{out}.crosstab.tsv")):
        code, p = run_json("plot", kind, table, "-o", str(toy["out"] / f"fig-{kind}"))
        assert code == 0, p


# ---------------------------------------------------------------- pooled regions

def test_pool(run_json, toy):
    c, _, prov = _comp(run_json, toy, "pool", "-r", toy["roi"], "--pool", "both")
    assert c["mass"].tolist() == pytest.approx([3.3, 3.8, 0.9]) and set(c["roi"]) == {"both"}
    assert set(c["total_count"]) == {9} and c["coverage"].iloc[0] == pytest.approx(8 / 9, rel=1e-5)
    assert [r["name"] for r in prov["inputs"]["rois"]] == ["r1", "r2"] and prov["params"]["pool"] == "both"
    d, _, prov = _comp(run_json, toy, "pool2", "-r", toy["roi"], "-r", toy["both"], "--pool", "both")
    assert d["mass"].tolist() == pytest.approx(c["mass"].tolist()), "a molecule in several ROIs counts once"
    assert prov["notes"]["pool_duplicates_dropped"] == 6
    m, _, _ = _comp(run_json, toy, "pool3", "-r", toy["roi"], "-r", toy["both"], "--pool", "both", "--by", "in_cell")
    assert list(dict.fromkeys(m["roi"])) == ["both in_cell=yes", "both in_cell=no"]
    assert m.drop_duplicates("roi")["total_count"].sum() == 9
    a, b = toy["out"] / "pa", toy["out"] / "pb"
    for out, more in ((a, ("--pool",)), (b, ("--pool", "--mask-not", "seg-cell:7"))):
        code, p = run_json("pseudobulk", "-d", "toy-single", "-r", toy["roi"], "-r", toy["both"], "-l", "t12-f3", *more,
                           "-o", str(out))
        assert (code == 0) == (out == a), p
    assert "not a label of seg-cell (0..1)" in p["message"]
    code, p = run_json("pseudobulk", "-d", "toy-single", "-r", toy["roi"], "-r", toy["both"], "-l", "t12-f3", "--pool",
                       "--by", "in_cell", "-o", str(b))
    assert code == 0, p
    both = [_read(f).set_index("gene") for f in p["result"]["outputs"]]
    assert both[0].add(both[1], fill_value=0).sort_index().to_numpy() == \
        pytest.approx(_read(f"{a}.pseudobulk.tsv").set_index("gene").sort_index().to_numpy())


def test_pool_on_the_pmtiles_route_is_one_call(run_json, toy, monkeypatch):
    calls = []

    def sums(ds, layers, regs, refresh=False):
        calls.append(regs)
        fac = pd.DataFrame([(r.name, "t12-f3", k, h, float(h), float(h), 6.0, 1.0) for r in regs
                            for k, h in ((0, 3), (1, 2), (-1, 1))], columns=S._rs.FACTOR_COLS)
        return S._rs.Sums([r.name for r in regs], {r.name: {"UMOD": 6.0} for r in regs}, fac, pd.DataFrame(), "tiles2rois", {})
    monkeypatch.setattr(S, "roi_sums_unavailable", lambda *a: None)
    monkeypatch.setattr(S, "roi_sums", sums)
    toy["seen"].clear()
    c, r, prov = _comp(run_json, toy, "u", "-r", toy["roi"], "-r", toy["both"], "--pool", "both")
    assert len(calls) == 1 and [x.name for x in calls[0]] == ["both"] and calls[0][0].roi.area == pytest.approx(5000)
    assert [p.name for p in calls[0][0].pieces] == ["r1", "r2", "r12"], "punkst gets the ROIs and one pool id"
    assert set(c["roi"]) == {"both"} and r["method"] == S.TILES2ROIS and not toy["seen"] and r["empty_rois"] == []
    assert [x["name"] for x in prov["inputs"]["rois"]] == ["r1", "r2", "r12"]
    _comp(run_json, toy, "u2", "-r", toy["roi"], "--mask", "t12-f3:0")
    assert len(calls) == 1 and toy["seen"], "a mask reads the molecule table"


def test_overlap_on_the_pmtiles_route(run_json, toy, monkeypatch):
    """punkst's sums do not say how many molecules lie in several ROIs: the area does; --count-overlaps adds the ROIs."""
    asked = []

    def sums(ds, layers, regs, refresh=False):
        asked.append([r.name for r in regs])
        n = {"r1": 6.0, "r12": 10.0}
        fac = pd.DataFrame([(r.name, "t12-f3", k, h, h, h, n.get(r.name, 11.0), 1.0) for r in regs
                            for k, h in ((0, 3.0), (1, n.get(r.name, 11.0) - 4), (-1, 1.0))], columns=S._rs.FACTOR_COLS)
        return S._rs.Sums([r.name for r in regs], {r.name: {"UMOD": n.get(r.name, 11.0)} for r in regs}, fac,
                          pd.DataFrame(), "tiles2rois", {})
    monkeypatch.setattr(S, "roi_sums_unavailable", lambda *a: None)
    monkeypatch.setattr(S, "roi_sums", sums)
    r1 = toy["both"].replace("both.geojson", "r1.geojson")
    with open(r1, "w") as fh:
        json.dump({"type": "FeatureCollection", "features": [_square("r1", 0, 50)]}, fh)
    out = str(toy["out"] / "a")
    base = ("composition", "-d", "toy-single", "-l", "t12-f3", "--pool", "P", "-o", out)
    for more, regs, total, how in (((), ["P"], 11, "once"), (("--count-overlaps",), ["r1", "r12"], 16, "once per region")):
        code, p = run_json(*base, "-r", r1, "-r", toy["both"], *more)
        assert code == 0 and asked[-1] == regs, p
        t = _read(f"{out}.composition.tsv")
        assert set(t["roi"]) == {"P"} and set(t["total_count"]) == {total} and t["mass"].sum() == total - len(regs)
        assert p["result"]["overlap"] == {"shared_area_um2": 2500, "counted": how}
        said = [w for w in p["warnings"] if "2,500 µm² lies in more than one region" in w]
        assert len(said) == 1 and said[0].startswith("--pool: an area of") and ("(--count-overlaps)" in said[0]) == bool(more)
    # r1 and r2 only touch: nothing is said
    code, p = run_json(*base, "-r", toy["roi"])
    assert code == 0 and "overlap" not in p["result"] and not any("more than one" in w for w in p["warnings"])


def test_no_word_that_a_hole_is_counted_where_it_is_left_out(run_json, toy, tmp_path):
    holed = _rois(tmp_path / "holed.geojson", _square("r1", 0, 50, [[15, 5], [25, 5], [25, 15], [15, 15], [15, 5]]))
    out = ("-o", str(toy["out"] / "h"))
    comp = ("composition", "-d", "toy-single", "-l", "t12-f3", "-r", holed, *out)
    xt = ("crosstab", "-d", "toy-single", "-a", "seg-cell", "-b", "t12-f3", "--no-pvalue", "-r", holed, *out)
    pb = ("pseudobulk", "-d", "toy-single", "-l", "t12-f3", "-r", holed, *out)
    left = [(*comp, "--pool", "P")] + [(*c, *o) for c in (comp, xt, pb) for o in (("--mask", "seg-cell:0"), ("--by", "in_cell"))]
    for call in left:
        code, p = run_json(*call)
        assert code == 0 and not any("has a hole" in w for w in p["warnings"]), (call, p["warnings"])
    for call in (comp, xt, pb):               # as before: the table counts them, and a warning says so
        code, p = run_json(*call)
        assert code == 0 and any("also includes the molecules inside the hole" in w for w in p["warnings"]), call
    code, p = run_json(*comp, "--pool", "P", "--bbox", "0,0,45,45")
    assert code == 0 and [w for w in p["warnings"] if "hole" in w] == [
        "r1: with --bbox the holes of a region are not kept, so the molecules inside them are counted"]


# ---------------------------------------------------------------- relative shares, label lists

def test_relative_shares(run_json, toy, tmp_path):
    c, _, prov = _comp(run_json, toy, "r", "-r", toy["roi"], "--exclude-labels", "t12_f3:0", "--within", "seg-cell:1",
                       layers="t12-f3,seg-cell")
    assert list(c.columns)[-2:] == ["fraction_rel", "fraction_rel_of"]
    a = c[(c.roi == "r1") & (c.layer == "t12-f3")]
    assert a["fraction"].tolist() == pytest.approx([0.7, 0.2, 0.1]), "the absolute share stays"
    assert np.isnan(a["fraction_rel"].iloc[0]) and a["fraction_rel"].tolist()[1:] == pytest.approx([2 / 3, 1 / 3], rel=1e-5)
    assert set(a["fraction_rel_of"]) == {"labelled mass without label 0"}
    assert set(c[c.layer == "seg-cell"]["fraction_rel_of"]) == {"labelled mass of label 1"}
    assert prov["params"]["exclude_labels"] == ["t12_f3:0"] and prov["params"]["within"] == ["seg-cell:1"]
    table = f"{toy['out'] / 'r'}.composition.tsv"
    code, p = run_json("plot", "composition", table, "--relative", "-l", "t12-f3", "-o", str(toy["out"] / "rel"))
    assert code == 0, p
    assert p["result"]["coverage"]["r1|t12-f3"] == pytest.approx(0.8 * 0.3) and 0 not in p["result"]["shown"]["t12-f3"]
    rec = json.loads((toy["out"] / "rel.composition.plot.provenance.json").read_text())
    assert rec["params"]["relative"] == "% of labelled mass without label 0"
    _comp(run_json, toy, "plain", "-r", toy["roi"])
    code, p = run_json("plot", "composition", f"{toy['out'] / 'plain'}.composition.tsv", "--relative", "-o",
                       str(toy["out"] / "z"))
    assert code == 4 and "--exclude-labels" in p["message"]
    gfile = tmp_path / "g.tsv"
    gfile.write_text("group\tcolor\torder\tbackground\nA\t#ff0000\t1\tfalse\nB\t#00ff00\t2\tfalse\n\n"
                     "layer\tlabel\tgroup\n*\t0\tA\n*\t*\tB\n")
    g, _, _ = _comp(run_json, toy, "g", "-r", toy["roi"], "--groups", str(gfile), "--exclude-labels", "t12-f3:0")
    assert g[g.name == "B"]["fraction_rel"].tolist() == [1, 1] and g[g.name == "A"]["fraction_rel"].isna().all()
    code, p = run_json("composition", "-d", "toy-single", "-l", "t12-f3", "--groups", str(gfile), "--exclude-labels",
                       "t12-f3:1", "-o", str(toy["out"] / "z"))
    assert code == 4 and "stays or goes whole" in p["message"]


def test_label_lists(run_json, toy):
    from cartoagent.commands.plot import k_list
    c, r, _ = _comp(run_json, toy, "l", "-r", toy["roi"], "--pool", "both", "--list-min", "0.2", layers="t12-f3,seg-cell")
    path = f"{toy['out'] / 'l'}.lists.tsv"
    assert path in r["outputs"] and _read(path)["ks"].astype(str).tolist() == ["1,0", "0,1"]
    assert k_list(f"@{path}:t12-f3", "--rows")[0] == [1, 0]


# ---------------------------------------------------------------- several Samples

@pytest.fixture
def multi(store, monkeypatch, tmp_path):
    """toy-multi: t12-f3 fitted jointly, Sample b with a fourth label that a does not state; a cell model xr per Sample."""
    for s, sd in sample_folders(store["multi"]).items():
        cat = yaml.safe_load((sd / "catalog.yaml").read_text())
        cat["assets"]["factors"].append({"id": "xr", "cells_id": "xr", "rgb": "xr-rgb.tsv",
                                         "pmtiles": {"cells": "xr-cells.pmtiles"}})
        (sd / "catalog.yaml").write_text(yaml.safe_dump(cat, sort_keys=False))
        write_table(sd / "xr-rgb.tsv", ["Name", "Color_index", "R", "G", "B"], [[0, 0, 1, 0, 0], [1, 1, 0, 1, 0]])
    b = sample_folders(store["multi"])["b"]
    with open(b / "t12-f3-rgb.tsv", "a") as fh:
        fh.write("3\t3\t0.5\t0.5\t0.0\n")
    stated, count = {"a": 3, "b": 4}, Dataset.n_factors       # the numbers of labels the two Samples state
    monkeypatch.setattr(Dataset, "n_factors", lambda self, layer=None: stated[self.sample]
                        if str(layer).startswith("t12-f3") and self.sample in stated else count(self, layer))
    rng = np.random.default_rng(3)
    tabs = {}
    for s, n, k in (("a", 200, 3), ("b", 300, 4)):
        k1 = rng.integers(-1, k, n)
        p1 = np.where(k1 >= 0, rng.uniform(.5, 1, n), 0)
        x1 = rng.integers(-1, 2, n)
        tabs[s] = pd.DataFrame({
            "x": rng.uniform(0, 100, n), "y": rng.uniform(0, 50, n), "gene": rng.choice(["NPHS1", "UMOD"], n),
            "count": rng.integers(1, 4, n), "cell_id": np.where(x1 >= 0, "c", "UNASSIGNED"), "roi": "all",
            "t12-f3_K1": k1, "t12-f3_P1": p1, "t12-f3_K2": np.where(k1 >= 0, (k1 + 1) % k, -1),
            "t12-f3_P2": np.where(k1 >= 0, 1 - p1, 0), "t12-f3_K3": -1, "t12-f3_P3": 0.0,
            "xr-cell_K1": x1, "xr-cell_P1": (x1 >= 0).astype(float)})

    def loader(ds, rois=None, layers=None, genes=None, **kw):
        lays = [ly.id for ly in laymod.resolve_many(ds, layers)]
        parts = []
        for reg in M.regions(rois):
            t = tabs[ds.sample]
            parts.append(t[reg.contains(t["x"].to_numpy(), t["y"].to_numpy())].assign(roi=reg.name))
        df = pd.concat(parts, ignore_index=True)
        df.attrs.update(layers=lays, route="pmtiles", source=["pmtiles"], joins=[], coord_mode="pmtiles")
        return df
    patch_loaders(monkeypatch, molecules=loader)
    sheet = tmp_path / "sheet.tsv"
    sheet.write_text("sample\tcondition\tage\tbasis\na\tctrl\t60\tmade up\nb\tcase\t\tmade up\n")
    return {"tabs": tabs, "sheet": str(sheet), "out": tmp_path / "out", "stated": stated}


COMMANDS = {"composition": (("-l", "t12-f3"), ".composition.tsv"),
            "crosstab": (("-a", "t12-f3", "-b", "xr-cell", "--no-pvalue"), ".crosstab.tsv")}


@pytest.mark.parametrize("cmd", list(COMMANDS))
def test_samples_stacked(run_json, multi, cmd):
    more, ext = COMMANDS[cmd]
    out = multi["out"] / "s"
    code, p = run_json(cmd, "-d", "toy-multi", "--samples", "a,b", *more, "--sample-fields", "condition",
                       "--sample-sheet", multi["sheet"], "-o", str(out))
    assert code == 0, p
    t = _read(f"{out}{ext}")
    assert list(t.columns)[-1] == "condition" and dict(zip(t["sample"], t["condition"])) == {"a": "ctrl", "b": "case"}
    ones = []
    for s in "ab":
        code, q = run_json(cmd, "-d", "toy-multi", "-s", s, *more, "-o", str(multi["out"] / s))
        assert code == 0, q
        ones.append(_read(f"{multi['out'] / s}{ext}"))
    single = pd.concat(ones, ignore_index=True)
    t = t.drop(columns="condition")
    if cmd == "composition":            # Sample a gets the row of the label only b states
        extra = t[(t["sample"] == "a") & (t.K == 3)]
        assert len(extra) == 1 and extra["mass"].iloc[0] == 0 and extra["fraction"].iloc[0] == 0
        assert extra["color"].iloc[0] == single[single.K == 3]["color"].iloc[0]
        t = t.drop(index=extra.index).reset_index(drop=True)
    pd.testing.assert_frame_equal(t, single)
    prov = json.loads((multi["out"] / f"s.{cmd}.provenance.json").read_text())
    assert prov["params"]["samples"] == ["a", "b"] and prov["params"]["layer_scope"]["t12-f3"] == "joint"
    assert set(prov["inputs"]["per_sample"]) == {"a", "b"} and prov["params"]["sample_fields"] == "condition"
    if cmd == "crosstab":
        assert prov["params"]["layer_scope"]["xr-cell"] is None


def test_composition_samples_pooled(run_json, multi):
    out = multi["out"] / "p"
    code, p = run_json("composition", "-d", "toy-multi", "--samples", "all", "--pool-samples", "both", "-l", "t12-f3",
                       "--list-min", "0.1", "--top-factors", "2", "--exclude-labels", "t12-f3:3", "-o", str(out))
    assert code == 0, p
    t = _read(f"{out}.composition.tsv")
    ds = open_dataset("toy-multi", sample="b")
    ref = S.composition(ds, pd.concat(multi["tabs"].values(), ignore_index=True), laymod.resolve_many(ds, ["t12-f3"]))
    assert set(t["sample"]) == {"both"} and set(t["roi"]) == {"all"} and t["K"].tolist() == [0, 1, 2, 3]
    for c in ("mass", "n_molecules", "fraction", "coverage", "total_count", "labeled_mass"):
        assert t[c].to_numpy(float) == pytest.approx(ref[c].to_numpy(float), rel=1e-5), c
    assert t["fraction_rel"].sum() == pytest.approx(1, abs=1e-5) and np.isnan(t["fraction_rel"].iloc[3])
    assert {f"{out}.lists.tsv", f"{out}.summary.tsv"} <= set(p["result"]["outputs"])


def test_samples_with_a_mask(run_json, multi, tmp_path):
    out = multi["out"] / "x"
    args = ("crosstab", "-d", "toy-multi", "--samples", "a,b", "--pool-samples", "both", "-a", "t12-f3", "-b", "xr-cell")
    multi["stated"]["a"] = 4
    code, p = run_json(*args, "-o", str(out))
    assert code == 3 and p["choices"] == ["a", "b"]
    multi["stated"]["a"] = 3
    # a mask layer fitted on each Sample alone cannot pool either; label 3, which only b states, may be named
    code, p = run_json("composition", "-d", "toy-multi", "--samples", "a,b", "--pool-samples", "x", "-l", "t12-f3", "--mask",
                       "xr-cell:0", "-o", str(out))
    assert code == 3
    code, p = run_json("composition", "-d", "toy-multi", "--samples", "a,b", "-l", "t12-f3", "--mask", "t12-f3:3", "-o",
                       str(out))
    assert code == 0 and p["result"]["samples_without_rows"] == ["a"], p
    assert set(_read(f"{out}.composition.tsv")["sample"]) == {"b"}
    # parts of pooled Samples add up to the pooled table, with the ROIs of all Samples as one region
    left = _rois(tmp_path / "left.geojson", _square("left", 0, 60), _square("mid", 40, 80))
    base = ("composition", "-d", "toy-multi", "--samples", "a,b", "--pool-samples", "x", "-l", "t12-f3", "-r", left)
    code, p = run_json(*base, "-o", str(multi["out"] / "w"))
    assert code == 0, p
    code, p = run_json(*base, "--by", "in_cell", "-o", str(out))
    assert code == 0, p
    whole, parts = _read(f"{multi['out'] / 'w'}.composition.tsv"), _read(f"{out}.composition.tsv")
    assert set(whole["roi"]) == {"left+mid"} and list(dict.fromkeys(parts["part"])) == ["yes", "no"]
    assert parts.groupby("K")["mass"].sum().to_numpy() == pytest.approx(whole["mass"].to_numpy(), rel=1e-4)
    inside = sum(int(t[t["x"] <= 80]["count"].sum()) for t in multi["tabs"].values())
    assert whole["total_count"].iloc[0] == inside, "a molecule in two ROIs of a Sample counts once"


def _second_model(store, tabs, step=-1):
    """A second jointly fitted model t12-f3b in both Samples of toy-multi; its labels are those of t12-f3 in the order
    of `step` (1: the same molecule by molecule, -1: reversed)."""
    for sd in sample_folders(store["multi"]).values():
        cat = yaml.safe_load((sd / "catalog.yaml").read_text())
        cat["assets"]["factors"].append({"id": "t12-f3b", "decode_id": "t12-f3b-pixel", "rgb": "t12-f3-rgb.tsv",
                                         "analysis_type": "multi-sample"})
        (sd / "catalog.yaml").write_text(yaml.safe_dump(cat, sort_keys=False))
    for t in tabs.values():
        for c in ("K1", "P1", "K2", "P2", "K3", "P3"):
            t[f"t12-f3b_{c}"] = t[f"t12-f3_{c}"].to_numpy()[::step]


def test_crosstab_pooled_parts(run_json, store, multi):
    tabs = multi["tabs"]             # crosstab --pool-samples stops when the Samples state different numbers of labels
    out = multi["out"] / "c"
    args = ("crosstab", "-d", "toy-multi", "--samples", "a,b", "--pool-samples", "both", "-a", "t12-f3", "-b", "t12-f3b",
            "--no-pvalue", "--by", "in_cell", "-o", str(out))
    _second_model(store, tabs)
    code, p = run_json(*args)
    assert code == 4 and "disagree on the number of labels" in p["message"], p
    multi["stated"]["a"] = 4
    code, p = run_json(*args)
    assert code == 0 and p["result"]["pool_check"]["max_abs_joint_diff"] < 1e-9, p
    ct = _read(f"{out}.crosstab.tsv")
    ds = open_dataset("toy-multi", sample="b")
    la, lb = laymod.resolve_many(ds, ["t12-f3", "t12-f3b"])
    cat = pd.concat(tabs.values(), ignore_index=True)
    ref = S.crosstab(ds, cat[cat["cell_id"] == "c"], la, lb)
    yes = ct[ct.part == "yes"]
    assert yes["joint"].to_numpy() == pytest.approx(ref["joint"].to_numpy(), rel=1e-4)
    assert list(dict.fromkeys(ct["roi"])) == ["all in_cell=yes", "all in_cell=no"] and set(ct["sample"]) == {"both"}


POOLED = {"composition": (("-l", "t12-f3"), ".composition.tsv", lambda t: t["mass"].sum()),
          "pseudobulk": (("-l", "t12-f3"), ".pseudobulk.tsv", lambda t: t.iloc[:, 1:].to_numpy().sum()),
          "crosstab": (("-a", "t12-f3", "-b", "t12-f3b", "--no-pvalue"), ".crosstab.tsv", lambda t: t["joint"].sum())}


@pytest.mark.parametrize("cmd", list(POOLED))
def test_a_molecule_in_overlapping_regions(run_json, store, multi, tmp_path, cmd):
    """Once by default, once per region with --count-overlaps: over Samples and in one Sample; the parts of --by add up;
    without an overlap both ways write the same files and nothing is said."""
    more, ext, total = POOLED[cmd]
    multi["stated"]["a"] = 4
    _second_model(store, multi["tabs"], step=1)
    two = _rois(tmp_path / "two.geojson", _square("left", 0, 60), _square("mid", 40, 80))
    apart = _rois(tmp_path / "apart.geojson", _square("left", 0, 40), _square("mid", 45, 80))
    lab = {s: t[t["t12-f3_K1"] >= 0] for s, t in multi["tabs"].items()}

    def count(t, a, b):
        return int(t["count"][(t["x"] > a) & (t["x"] < b)].sum())
    shared = {s: count(t, 40, 60) for s, t in multi["tabs"].items()}
    once = {s: count(t, 0, 80) for s, t in lab.items()}
    twice = {s: once[s] + count(t, 40, 60) for s, t in lab.items()}
    assert (sum(once.values()), sum(twice.values())) == (633, 752)

    def go(name, *opts, roi=two):
        out = multi["out"] / name
        code, p = run_json(cmd, "-d", "toy-multi", "--hard", *more, "-r", roi, *opts, "-o", str(out))
        assert code == 0, p
        files = sorted(multi["out"].glob(f"{name}.*.tsv")) if cmd == "pseudobulk" else [f"{out}{ext}"]
        prov = json.loads((multi["out"] / f"{name}.{cmd}.provenance.json").read_text())
        return sum(total(_read(f)) for f in files), p, prov

    pool = ("--pool",) if cmd == "pseudobulk" else ("--pool", "P")
    for way, how, want in (((), "once", once), (("--count-overlaps",), "once per region", twice)):
        tag = "n" if way else "o"
        n, p, prov = go(f"{tag}s", "--samples", "a,b", "--pool-samples", "both", *way)
        assert n == sum(want.values())
        said = [w for w in p["warnings"] if "more than one region" in w]
        assert [w.split(";")[0] for w in said] == [
            f"Sample {s}, --pool-samples: {shared[s]} molecules lie in more than one region" for s in "ab"]
        assert all(("in every region that holds it (--count-overlaps)" in w) == bool(way) for w in said)
        notes = prov["notes"]["molecules" if cmd == "crosstab" else "per_sample"]
        assert {s: notes[s]["overlap"] for s in "ab"} == {
            s: {"molecules_in_several_regions": shared[s], "counted": how} for s in "ab"}
        assert prov["params"].get("count_overlaps", False) == bool(way)
        n, _, _ = go(f"{tag}p", "--samples", "a,b", "--pool-samples", "both", "--by", "in_cell", *way)
        assert n == sum(want.values()), "the parts add up to the whole"
        n, p, prov = go(f"{tag}1", "-s", "b", *pool, *way)
        assert n == want["b"] and [w for w in p["warnings"] if w.startswith(f"--pool: {shared['b']} molecules lie in more")]
        assert prov["notes"]["overlap"] == p["result"]["overlap"] == {"molecules_in_several_regions": shared["b"],
                                                                     "counted": how}
        assert go(f"{tag}2", "-s", "b", *pool, "--by", "in_cell", *way)[0] == want["b"]
    for name, opts in (("s", ("--samples", "a,b", "--pool-samples", "both")), ("1", ("-s", "b", *pool))):
        files = []
        for way in ((), ("--count-overlaps",)):
            _, p, prov = go(f"apart{len(way)}{name}", *opts, *way, roi=apart)
            assert not any("more than one" in w for w in p["warnings"]) and "overlap" not in json.dumps(prov["notes"])
            files.append((multi["out"] / f"apart{len(way)}{name}{ext}").read_bytes())
        assert files[0] == files[1], "no overlap: the option changes nothing"


def test_pseudobulk_pool_samples_leaves_holes_out(run_json, multi, tmp_path):
    """The molecules inside a hole are left out, as by composition, however many ROIs a Sample has: a small ROI inside
    the band of the holed one changes nothing."""
    x = pd.concat(multi["tabs"].values(), ignore_index=True)
    hole = [[15, 5], [45, 5], [45, 45], [15, 45], [15, 5]]
    ring, dot = _square("ring", 0, 60, hole), _square("dot", 50, 58)
    lab = x[(x["t12-f3_K1"] >= 0) & (x["x"] < 60)]
    inside = lab["x"].between(15, 45) & lab["y"].between(5, 45)
    want = int(lab["count"][~inside].sum())
    assert 0 < want < lab["count"].sum()
    for name, feats in (("one", [ring]), ("two", [ring, dot])):
        rois = _rois(tmp_path / f"{name}.geojson", *feats)
        for cmd, total in (("composition", lambda t: t["mass"].sum()),
                           ("pseudobulk", lambda t: t.iloc[:, 1:].to_numpy().sum())):
            out = multi["out"] / f"hole_{name}"
            code, p = run_json(cmd, "-d", "toy-multi", "--samples", "a,b", "--pool-samples", "both", "-l", "t12-f3",
                               "--hard", "-r", rois, "-o", str(out))
            assert code == 0 and total(_read(f"{out}.{cmd}.tsv")) == want, (name, cmd, p)
            assert not any("hole" in w for w in p["warnings"]), p["warnings"]


def test_pseudobulk_samples(run_json, multi, tmp_path):
    out = multi["out"] / "pb"
    code, p = run_json("pseudobulk", "-d", "toy-multi", "--samples", "a,b", "-l", "t12-f3", "--hard", "--long",
                       "--sample-fields", "condition", "--sample-sheet", multi["sheet"], "-o", str(out))
    assert code == 0, p
    assert p["result"]["outputs"] == [f"{out}.a.pseudobulk.tsv", f"{out}.b.pseudobulk.tsv", f"{out}.pseudobulk.long.tsv"]
    a, b = (_read(f"{out}.{s}.pseudobulk.tsv").set_index("gene") for s in "ab")
    assert list(a.columns) == list(b.columns) == ["0", "1", "2", "3"] and (a["3"] == 0).all()
    long = _read(f"{out}.pseudobulk.long.tsv")
    assert list(long.columns) == ["roi", "K", "gene", "count", "p1_sum", "sample", "dataset", "condition"]
    code, p = run_json("pseudobulk", "-d", "toy-multi", "--samples", "a,b", "-l", "t12-f3", "--hard", "--long",
                       "--pool-samples", "both", "-o", str(out))
    assert code == 0 and p["result"]["outputs"] == [f"{out}.pseudobulk.tsv", f"{out}.pseudobulk.long.tsv"], p
    both = _read(f"{out}.pseudobulk.tsv").set_index("gene")
    assert (both == a.add(b, fill_value=0)).all().all() and all(d.kind == "i" for d in both.dtypes)
    tot = long.groupby(["K", "gene"])[["count", "p1_sum"]].sum()
    pooled = _read(f"{out}.pseudobulk.long.tsv").set_index(["K", "gene"])[["count", "p1_sum"]].sort_index()
    assert tot.loc[pooled.index].to_numpy() == pytest.approx(pooled.to_numpy(), rel=1e-4)
    # several ROIs: the region is in the file name
    two = _rois(tmp_path / "two.geojson", _square("left", 0, 60), _square("mid", 40, 80))
    code, p = run_json("pseudobulk", "-d", "toy-multi", "--samples", "a,b", "-l", "t12-f3", "-r", two, "-o", str(out))
    assert code == 0 and [f.rsplit("/", 1)[1] for f in p["result"]["outputs"]] == [
        f"pb.{s}.{r}.pseudobulk.tsv" for s in "ab" for r in ("left", "mid")], p
    code, p = run_json("pseudobulk", "-d", "toy-multi", "--samples", "a,b", "-l", "t12-f3", "--sample-fields", "condition",
                       "-o", str(out))
    assert code == 4 and "--long" in p["message"]


def test_pseudobulk_samples_feed_explained(run_json, multi):
    """The files of one call are the {sample} tables `explained` reads."""
    from cartoagent import cli
    parser = cli.build_parser()
    choices = next(a for a in parser._actions if a.dest == "command").choices
    if "explained" not in choices or "--layer" not in choices["explained"]._option_string_actions:
        pytest.skip("cartoagent explained is not here")
    out = multi["out"] / "e"
    code, p = run_json("pseudobulk", "-d", "toy-multi", "--samples", "a,b", "-l", "t12-f3", "--hard", "-o", str(out))
    assert code == 0, p
    code, p = run_json("explained", "--layer", f"programs={out}.{{sample}}.pseudobulk.tsv", "--sample-sheet", multi["sheet"],
                       "--group-by", "condition", "--contrast", "ctrl,case", "--min-molecules", "1", "--profiles", "own", "-o",
                       str(multi["out"] / "ex"))
    assert code == 0, p["message"]


def test_pool_of_tables_with_other_labels():
    a = pd.DataFrame({"gene": ["A", "B"], "0": [1.0, 2.0], "1": [3.0, 1500000.0]})
    b = pd.DataFrame({"gene": ["B", "C"], "0": [1.0, 1.0], "1": [0.0, 1.0], "2": [4.0, 5.0], "10": [1.0, 0.0]})
    t = PB.pool({"a": a, "b": b})["pooled"]
    assert list(t.columns) == ["gene", "0", "1", "2", "10"] and t.notna().all().all()
    assert t.set_index("gene").loc["B"].tolist() == [3, 1500000, 4, 1]
    w = PB.whole_counts(t.assign(**{"1": t["1"] + [0, 1, 0], "2": t["2"] + 0.5}))
    assert w["1"].tolist() == [3, 1500001, 1] and w["1"].dtype.kind == "i" and w["2"].dtype.kind == "f"
    assert PB._stems(["a<b", "a>b"]) == {"a<b": "a_b", "a>b": "a_b_2"}


# ---------------------------------------------------------------- stops, and nothing new without an option

def test_stops(run_json, toy, multi, tmp_path):
    comp = ("composition", "-d", "toy-single", "-l", "t12-f3", "-o", str(tmp_path / "s"))
    many = ("composition", "-d", "toy-multi", "-l", "t12-f3", "-o", str(tmp_path / "s"))
    sheet = ("--sample-sheet", multi["sheet"])
    cases = [
        (comp, ("--mask", "seg-cell"), "--mask needs LAYER:K,K with integer K, got 'seg-cell'"),
        (comp, ("--mask-not", "seg-cell:x"), "--mask-not needs LAYER:K,K"),
        (comp, ("--by", "seg-cell"), "that is a layer"),
        (comp, ("--by", "t12_f3"), "that is a layer"),
        (comp, ("--by", "gene"), "name the genes with --genes"),
        (comp, ("--by", "dist:5,0"), "cut points are increasing numbers separated by commas, got '5,0'"),
        (comp, ("--pool-samples", "x"), "give --samples A,B or all"),
        (comp, ("--sample-fields", "condition"), "--sample-fields needs --samples"),
        (comp, sheet, "--sample-sheet is read for --sample-fields"),
        (comp, ("--list-min", "3"), "--list-min is a share between 0 and 1"),
        (comp, ("--seg-metrics", "--mask", "seg-cell:0"), "--seg-metrics cannot be combined with --mask"),
        (comp, ("--gene-set", "a=UMOD", "--pool", "x"), "--pool cannot be combined with --gene-sets"),
        (comp, ("--within", "zz:1"), "unknown layer"),
        (comp, ("--within", "seg-cell:1"), "is not one of the layers of the table"),
        (many, ("--samples", "a,b", "-s", "a"), "--sample picks one"),
        (many, ("--samples", "a,b", "--bbox", "0,0,1,1"), "--bbox is not used with --samples"),
        (many, ("--samples", "a,b", "--top-factors", "2"), "add --pool-samples"),
        (many, ("--samples", "a,b", "--pool", "x", "--pool-samples", "y"), "drop --pool"),
        (many, ("--samples", "a,b", "--pool-samples", "y", "--sample-fields", "age"), "belongs to no single Sample"),
        (many, ("--samples", "a,b", "--sample-fields", "age", *sheet), "Sample(s) b have no value of age"),
        (many, ("--samples", "a,b", "--sample-fields", "condition"), "no Sample sheet"),
        (("pseudobulk", *comp[1:]), ("--verify", "--by", "in_cell"), "--verify cannot be combined with --by"),
        (comp, ("--gene-set", "a=UMOD", "--count-overlaps"), "--count-overlaps cannot be combined with --gene-sets"),
        (comp, ("--count-overlaps",), "--count-overlaps says how a molecule in several regions is counted when regions are "
                                      "put together: add --pool"),
        (("pseudobulk", *comp[1:]), ("--count-overlaps",), "add --pool"),
        (("crosstab", "-d", "toy-multi", "-a", "t12-f3", "-b", "xr-cell", "-o", str(tmp_path / "s")),
         ("--samples", "a,b", "--count-overlaps"), "add --pool"),
    ]
    for base, more, words in cases:
        code, p = run_json(*base, *more)
        assert code == 4 and words in p["message"], (more, p)
    toy_like = tmp_path / "sheet2.tsv"
    toy_like.write_text("sample\tcoverage\tbasis\na\t1\tx\nb\t2\tx\n")
    code, p = run_json(*many, "--samples", "a,b", "--sample-fields", "coverage", "--sample-sheet", str(toy_like))
    assert code == 4 and "the table already has a column of that name" in p["message"]


def test_stops_that_need_the_molecules(run_json, toy):
    base = ("composition", "-d", "toy-single", "-l", "t12-f3", "-r", toy["roi"], "-o", str(toy["out"] / "s"))
    for more, words in ((("--mask", "seg-cell:5"), "--mask seg-cell:5: not a label of seg-cell (0..1)"),
                        (("--mask", "t12-f3:2"), "no molecule of ROI(s) r1, r2 passes --mask t12-f3:2: nothing to sum"),
                        (("--by", "zz"), "no column")):
        code, p = run_json(*base, *more)
        assert code == 4 and words in p["message"], (more, p)


def test_dry_run(run_json, toy, multi):
    for cmd, (more, _) in COMMANDS.items():
        code, p = run_json("--dry-run", cmd, "-d", "toy-multi", "--samples", "a,b", *more, "-o", str(toy["out"] / "d"))
        assert code == 0 and p["result"]["dry_run"] is True and p["result"]["samples"] == ["a", "b"], p


def test_records_of_old_calls_have_no_new_key(run_json, toy):
    new = {"mask", "mask_not", "by", "cuts", "samples", "sample_fields", "sample_sheet", "layer_scope", "list_min",
           "exclude_labels", "within", "selection", "holes_left_out", "parts", "empty_parts", "count_overlaps", "overlap"}
    _, r, prov = _comp(run_json, toy, "o", "-r", toy["roi"])
    assert not new & (set(prov["params"]) | set(prov["notes"]) | set(r)) and "pool" not in prov["params"]
    for cmd, more in (("crosstab", ("-a", "seg-cell", "-b", "t12-f3", "--no-pvalue")), ("pseudobulk", ("-l", "t12-f3"))):
        code, p = run_json(cmd, "-d", "toy-single", "-r", toy["roi"], *more, "-o", str(toy["out"] / "o"))
        assert code == 0, p
        prov = json.loads((toy["out"] / f"o.{cmd}.provenance.json").read_text())
        assert not new & (set(prov["params"]) | set(prov["notes"]) | set(p["result"]))


# ---------------------------------------------------------------- plot composition on a crosstab

def test_plot_composition_of_a_crosstab(run_json, toy):
    out = toy["out"] / "x"
    code, p = run_json("crosstab", "-d", "toy-single", "-a", "seg-cell", "-b", "t12-f3", "--no-pvalue", "-o", str(out))
    assert code == 0, p
    table = f"{out}.crosstab.tsv"
    code, p = run_json("plot", "composition", table)
    assert code == 0 and (toy["out"] / "x.crosstab.composition.pdf").exists(), p
    assert p["result"]["rois"] == ["0", "1"] and p["result"]["layers"] == ["t12-f3"]
    code, p = run_json("plot", "composition", table, "--missing")
    assert code == 4 and "--missing needs a composition table" in p["message"]
    _comp(run_json, toy, "c")
    code, p = run_json("plot", "composition", table, f"{toy['out'] / 'c'}.composition.tsv", "-o", str(out))
    assert code == 4 and "not both" in p["message"]
