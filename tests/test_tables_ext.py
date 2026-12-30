"""Extensions of the per-ROI tables: `pseudobulk --long` (CartoScope Compare > Conditional), `--genes`,
`crosstab --samples --pool-samples`, `composition --seg-metrics` and `composition --top-factors`.

Offline: synthetic Catalogs (tests/helpers/catalogs via test_dataset's `store`) and in-memory molecule tables in
place of the punkst extraction (helpers.frames.patch_loaders). punkst prob-dot p-values run only when punkst is
built. The Conditional checks are ported from carto-ops tests/test_conditional.py with its fixtures copied
verbatim below (COND_TSV, COND_ROIS); they now run through summaries.pseudobulk(hard=True) /
summaries.pseudobulk_long on a molecule table built per ROI the way load_molecules builds it.
"""

import io
import json
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
import yaml

from cartoagent import cli, layers as laymod, molecules as M, summaries as S, tools
from cartoagent.dataset import open_dataset
from cartoagent.errors import UserFixableError
from helpers.catalogs import sample_folders, write_model_tables, write_table
from helpers.frames import fake_molecules, patch_loaders
from test_dataset import env, store  # noqa: F401  (fixtures)

needs_punkst = pytest.mark.skipif(not tools.find_binary("punkst"), reason="punkst not built")


def _read(path, empty_genes=False):
    """A written table; empty_genes keeps the '' gene of an explicit empty row as ''."""
    if empty_genes:
        return pd.read_csv(path, sep="\t", keep_default_na=False)
    return pd.read_csv(path, sep="\t")


# ---------------------------------------------------------------- Conditional (ported from carto-ops)

# carto-ops tests/fixtures/conditional_transcripts.tsv (verbatim)
COND_TSV = """X\tY\tother-f4-p18-a6_K1\tother-f4-p18-a6_P1\tdemo-f8-p18-a6_K1\tz_location\tcount\tdemo-f8-p18-a6_P1\tcell_id\tgene
2.0\t2.0\t1\t0.5\t3\t11.0\t1\t0.900000\tUNASSIGNED\tGapdh
3.0\t3.0\t1\t0.5\t3\t11.0\t1\t0.500000\tUNASSIGNED\tGapdh
4.0\t4.0\t2\t0.5\t3\t11.0\t1\t0.700000\tUNASSIGNED\tActb
5.0\t5.0\t2\t0.5\t7\t11.0\t1\t0.600000\tUNASSIGNED\tCol2a1
9.0\t5.0\t3\t0.5\t3\t11.0\t1\t0.800000\tUNASSIGNED\tSox9
15.0\t5.0\t3\t0.5\t3\t11.0\t1\t0.400000\tUNASSIGNED\tMmp13
2.0\t6.0\t1\t0.5\tNA\t11.0\t1\tNA\tUNASSIGNED\tRunx2
50.0\t50.0\t1\t0.5\t3\t11.0\t1\t1.000000\tUNASSIGNED\tIhh
10.0\t5.0\t2\t0.5\t7\t11.0\t1\t0.300000\tUNASSIGNED\tSpp1
"""

# carto-ops tests/fixtures/conditional_rois.geojson (verbatim)
COND_ROIS = {"type": "FeatureCollection", "features": [
    {"type": "Feature", "properties": {"title": "A", "color": "#FF4444"},
     "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]]}},
    {"type": "Feature", "properties": {"title": "B", "color": "#44FF44"},
     "geometry": {"type": "Polygon", "coordinates": [[[8, 0], [18, 0], [18, 10], [8, 10], [8, 0]]]}},
    {"type": "Feature", "properties": {"title": "C", "color": "#4444FF"},
     "geometry": {"type": "MultiPolygon",
                  "coordinates": [[[[100, 100], [110, 100], [110, 110], [100, 110], [100, 100]]]]}}]}

# Layout: ROI A = [0,10]x[0,10], B = [8,18]x[0,10] (overlap 8 <= x <= 10), C = [100,110]^2 (empty).
#   demo-f8 factor 3: Gapdh(2,2) Gapdh(3,3) Actb(4,4) [A]; Sox9(9,5) [A+B]; Mmp13(15,5) [B]; Ihh(50,50) [none]
#   demo-f8 factor 7: Col2a1(5,5) [A]; Spp1(10,5) [on A's right edge, inside B]
#   demo-f8 NA:       Runx2(2,6) [A, unassigned]
DEMO = SimpleNamespace(id="demo-f8", kind="decode", n_labels=8, hard=False, names={}, colors=None)
OTHER = SimpleNamespace(id="other-f4", kind="decode", n_labels=4, hard=False, names={}, colors=None)


@pytest.fixture
def cond(tmp_path):
    """Molecule table of ROIs A, B, C: one block of rows per ROI (a molecule in two ROIs is in both blocks), each
    ROI's membership decided on its own with the edge-inclusive test punkst's region export uses."""
    t = pd.read_csv(io.StringIO(COND_TSV), sep="\t", na_values=["NA"])
    path = tmp_path / "rois.geojson"
    path.write_text(json.dumps(COND_ROIS))
    frames = []
    for reg in M.regions(str(path)):
        g = t[reg.contains(t["X"].to_numpy(), t["Y"].to_numpy())]
        f = pd.DataFrame({"x": g["X"], "y": g["Y"], "gene": g["gene"], "count": g["count"], "cell_id": g["cell_id"],
                          "roi": reg.name})
        for src, lid in (("demo-f8-p18-a6", "demo-f8"), ("other-f4-p18-a6", "other-f4")):
            f[f"{lid}_K1"] = g[f"{src}_K1"].fillna(-1).astype(int).to_numpy()
            f[f"{lid}_P1"] = g[f"{src}_P1"].fillna(0.0).astype(float).to_numpy()
        frames.append(f)
    return pd.concat(frames, ignore_index=True)


def _counts(long, roi, k):
    g = long[(long["roi"] == roi) & (long["K"] == k)]
    return dict(zip(g["gene"], g["count"]))


def test_conditional_grouping(cond):
    """Counts group by (ROI, factor, gene); repeats of a gene accumulate; NA labels and outside molecules drop."""
    pb = S.pseudobulk(None, cond, DEMO, hard=True)
    a = pb["A"].set_index("gene")
    assert a.at["Gapdh", "3"] == 2 and a.at["Actb", "3"] == 1 and a.at["Sox9", "3"] == 1
    long = S.pseudobulk_long(None, cond, DEMO, hard=True)
    assert _counts(long, "A", 3) == {"Gapdh": 2, "Actb": 1, "Sox9": 1}
    assert _counts(long, "B", 3) == {"Sox9": 1, "Mmp13": 1}
    # p1_sum: sum of P1 over the same molecules (the posterior-weighted variant)
    p1 = long[(long.roi == "A") & (long.K == 3)].set_index("gene")["p1_sum"]
    assert p1["Gapdh"] == pytest.approx(1.4) and p1["Actb"] == pytest.approx(0.7)
    assert "Ihh" not in set(long["gene"])                                  # outside every ROI
    assert "Runx2" not in set(long["gene"]) and "Runx2" in set(cond["gene"])   # in A, no demo-f8 label
    assert list(long.columns) == ["roi", "K", "gene", "count", "p1_sum"]


def test_conditional_absent_factor_is_an_explicit_row(cond):
    """A requested factor with nothing attributed is one row (gene '', count 0), also in an ROI with no
    molecules; a factor not requested does not appear."""
    long = S.pseudobulk_long(None, cond, DEMO, hard=True, factors=[3, 5], rois=["A", "B", "C"])
    empty = long[long["gene"] == ""]
    assert {(r.roi, r.K) for r in empty.itertuples()} == {("A", 5), ("B", 5), ("C", 3), ("C", 5)}
    assert (empty["count"] == 0).all() and (empty["p1_sum"] == 0).all()
    assert 7 not in set(long["K"])
    with pytest.raises(UserFixableError, match="not a label"):
        S.pseudobulk_long(None, cond, DEMO, hard=True, factors=[99])
    # without factors, empty factors are not listed
    assert (S.pseudobulk_long(None, cond, DEMO, hard=True)["gene"] != "").all()


def test_conditional_boundary_membership(cond):
    """Overlapping ROIs both count a shared molecule; a molecule exactly on an ROI edge counts as inside
    (punkst's convention; CartoScope's own test can differ for points within ~0.01 um of the edge)."""
    long = S.pseudobulk_long(None, cond, DEMO, hard=True)
    assert _counts(long, "A", 3)["Sox9"] == 1 and _counts(long, "B", 3)["Sox9"] == 1
    assert _counts(long, "A", 7) == {"Col2a1": 1, "Spp1": 1}     # Spp1 (10,5) on A's right edge: inside A here
    assert _counts(long, "B", 7) == {"Spp1": 1}


def test_conditional_multi_factor_and_layer(cond):
    multi = S.pseudobulk_long(None, cond, DEMO, hard=True, factors=[3, 7])
    assert set(multi.loc[multi.roi == "A", "K"]) == {3, 7}
    for k in (3, 7):
        single = S.pseudobulk_long(None, cond, DEMO, hard=True, factors=[k])
        for roi in ("A", "B"):
            assert _counts(single, roi, k) == _counts(multi, roi, k)
    other = S.pseudobulk_long(None, cond, OTHER, hard=True)            # the layer is chosen by its columns
    assert _counts(other, "A", 1) == {"Gapdh": 2, "Runx2": 1}
    assert _counts(other, "A", 2) == {"Actb": 1, "Col2a1": 1, "Spp1": 1}
    assert _counts(other, "A", 3) == {"Sox9": 1}
    with pytest.raises(UserFixableError, match="no-such"):
        S.pseudobulk_long(None, cond, SimpleNamespace(id="no-such", kind="decode", n_labels=2), hard=True)


def test_conditional_row_order(cond):
    """roi, then K, then count descending, then gene: the Compare > Conditional grid's order."""
    long = S.pseudobulk_long(None, cond, DEMO, hard=True)
    a3 = long[(long.roi == "A") & (long.K == 3)]
    assert list(zip(a3["gene"], a3["count"])) == [("Gapdh", 2), ("Actb", 1), ("Sox9", 1)]
    key = list(zip(long["roi"], long["K"], -long["count"], long["gene"]))
    assert key == sorted(key)


# ---------------------------------------------------------------- command fixtures (toy-single)

# per ROI: x y gene count cell_id | t12-f3 K1 P1 K2 P2 K3 P3 | seg-cell K1 P1 | sq-cell K1 P1
ROWS = {
    "r1": [(10, 10, "NPHS1", 2, "c1", 0, 1.0, -1, 0, -1, 0, 0, 1.0, 0, 1.0),
           (12, 10, "NPHS1", 1, "c1", 0, .8, 1, .2, -1, 0, 0, 1.0, 0, 1.0),
           (20, 20, "UMOD", 1, "c2", 1, .6, 2, .4, -1, 0, 1, 1.0, 1, 1.0),
           (30, 30, "UMOD", 3, "UNASSIGNED", 1, 1.0, -1, 0, -1, 0, -1, 0.0, 1, 1.0),
           (40, 40, "NPHS1", 1, "UNASSIGNED", 0, .5, 2, .5, -1, 0, -1, 0.0, 0, 1.0),
           (45, 45, "UMOD", 1, "c3", -1, 0, -1, 0, -1, 0, -1, 0.0, -1, 0.0)],   # in a cell without a label
    "r2": [(60, 30, "UMOD", 2, "c9", 2, 1.0, -1, 0, -1, 0, 1, 1.0, 1, 1.0),
           (70, 30, "NPHS1", 1, "UNASSIGNED", 2, .7, 0, .3, -1, 0, -1, 0.0, 0, 1.0)],
}
COLS = ["x", "y", "gene", "count", "cell_id", "t12-f3_K1", "t12-f3_P1", "t12-f3_K2", "t12-f3_P2", "t12-f3_K3",
        "t12-f3_P3", "seg-cell_K1", "seg-cell_P1", "sq-cell_K1", "sq-cell_P1"]


def _table(names):
    parts = []
    for n in names:
        t = pd.DataFrame(ROWS.get(n, []), columns=COLS)
        t["roi"] = n
        parts.append(t)
    df = pd.concat(parts, ignore_index=True)
    for c in COLS[5:]:
        df[c] = df[c].astype(int if "_K" in c else float)
    df["count"] = df["count"].astype(int)
    return df


def _loader(ds, rois=None, layers=None, genes=None, **kw):
    """load_molecules on ROWS: the requested ROIs by name (the whole Sample = r1 + r2 as 'all'), genes filtered."""
    lays = laymod.resolve_many(ds, layers)
    regs = M.regions(rois)
    if regs[0].roi is None:
        df = _table(["r1", "r2"]).assign(roi="all")
    else:
        df = _table([r.name for r in regs])
    if genes:
        df = df[df["gene"].isin(genes)].reset_index(drop=True)
    df.attrs.update({"layers": [ly.id for ly in lays], "source": ["pmtiles"], "joins": [], "coord_mode": "pmtiles"})
    return df


@pytest.fixture
def toy(store, monkeypatch, tmp_path):
    """toy-single (+ a square-bin model 'sq') with the ROWS table; ROI files r1/r2 (50 x 50 um each) and 'nowhere'."""
    cat_path = store["single"] / "catalog.yaml"
    cat = yaml.safe_load(cat_path.read_text())
    cat["assets"]["factors"].append({"id": "sq", "square_id": "sq", "rgb": "sq-rgb.tsv",
                                     "pmtiles": {"boundaries": "sq-boundaries.pmtiles"}})
    cat_path.write_text(yaml.safe_dump(cat, sort_keys=False))
    write_table(store["single"] / "sq-rgb.tsv", ["Name", "Color_index", "R", "G", "B"], [[0, 0, 1, 0, 0], [1, 1, 0, 1, 0]])
    calls = patch_loaders(monkeypatch, molecules=_loader)
    roi = tmp_path / "rois.geojson"
    feats = [{"type": "Feature", "properties": {"name": n},
              "geometry": {"type": "Polygon", "coordinates": [[[x0, 0], [x0 + 50, 0], [x0 + 50, 50], [x0, 50],
                                                               [x0, 0]]]}} for n, x0 in (("r1", 0), ("r2", 50))]
    roi.write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    empty = tmp_path / "empty.geojson"
    empty.write_text(json.dumps({"type": "Feature", "properties": {"name": "nowhere"}, "geometry": {
        "type": "Polygon", "coordinates": [[[500, 500], [600, 500], [600, 600], [500, 600], [500, 500]]]}}))
    return {"roi": str(roi), "empty": str(empty), "out": tmp_path / "out", "calls": calls}


# ---------------------------------------------------------------- pseudobulk --long

def test_pseudobulk_long_command(run_json, toy):
    out = toy["out"] / "pb"
    code, p = run_json("pseudobulk", "-d", "toy-single", "-r", toy["roi"], "-r", toy["empty"], "-l", "t12-f3",
                       "--hard", "--long", "--factors", "0,2", "-o", str(out))
    assert code == 0, p
    assert f"{out}.pseudobulk.long.tsv" in p["result"]["outputs"]
    long = _read(f"{out}.pseudobulk.long.tsv", empty_genes=True)
    assert list(long.columns) == ["roi", "K", "gene", "count", "p1_sum"]
    rows = [(r.roi, r.K, r.gene, r.count) for r in long.itertuples()]
    assert rows == [("nowhere", 0, "", 0), ("nowhere", 2, "", 0), ("r1", 0, "NPHS1", 4), ("r1", 2, "", 0),
                    ("r2", 0, "", 0), ("r2", 2, "UMOD", 2), ("r2", 2, "NPHS1", 1)]
    assert long.loc[(long.roi == "r1") & (long.K == 0), "p1_sum"].iloc[0] == pytest.approx(3.3)
    assert {"roi": "r1", "K": 2} in p["result"]["empty_factors"]
    prov = json.loads((toy["out"] / "pb.pseudobulk.provenance.json").read_text())
    assert prov["params"]["long"] is True and prov["params"]["factors"] == [0, 2]
    # soft long: posterior-weighted masses, no p1_sum
    code, p = run_json("pseudobulk", "-d", "toy-single", "-r", toy["roi"], "-l", "t12-f3", "--long", "-o", str(out))
    assert code == 0, p
    soft = _read(f"{out}.pseudobulk.long.tsv")
    assert "p1_sum" not in soft.columns
    r1 = soft[(soft.roi == "r1") & (soft.K == 1)].set_index("gene")["count"]
    assert r1["UMOD"] == pytest.approx(3.6) and r1["NPHS1"] == pytest.approx(0.2)
    code, p = run_json("pseudobulk", "-d", "toy-single", "-l", "t12-f3", "--factors", "1", "-o", str(out))
    assert code == 4 and "--long" in p["message"]
    code, p = run_json("pseudobulk", "-d", "toy-single", "-l", "t12-f3", "--long", "--factors", "5", "-o", str(out))
    assert code == 4 and "not a label" in p["message"]


# ---------------------------------------------------------------- --genes

def test_genes_filter_reduces_totals_exactly(run_json, toy, tmp_path):
    full, sub, rest = (toy["out"] / n for n in ("full", "nphs1", "umod"))
    code, p = run_json("composition", "-d", "toy-single", "-r", toy["roi"], "-l", "t12-f3", "-o", str(full))
    assert code == 0, p
    code, p = run_json("composition", "-d", "toy-single", "-r", toy["roi"], "-l", "t12-f3", "--genes", "NPHS1",
                       "-o", str(sub))
    assert code == 0, p
    assert toy["calls"]["molecules"][-1]["genes"] == ["NPHS1"]
    gfile = tmp_path / "genes.txt"
    gfile.write_text("# other genes\nUMOD\n")
    code, p = run_json("composition", "-d", "toy-single", "-r", toy["roi"], "-l", "t12-f3", "--genes", f"@{gfile}",
                       "-o", str(rest))
    assert code == 0, p
    f, s, r = (_read(f"{x}.composition.tsv").set_index(["roi", "K"]) for x in (full, sub, rest))
    tab = _table(["r1", "r2"])
    for roi in ("r1", "r2"):
        assert s.loc[roi, "total_count"].iloc[0] == tab[(tab.roi == roi) & (tab.gene == "NPHS1")]["count"].sum()
    assert (s["mass"] + r["mass"]).to_numpy() == pytest.approx(f["mass"].to_numpy())
    assert (s["total_count"] + r["total_count"]).to_numpy() == pytest.approx(f["total_count"].to_numpy())
    assert s.loc[("r1", 0), "mass"] == pytest.approx(3.3) and s.loc[("r1", 1), "mass"] == pytest.approx(0.2)
    prov = json.loads((toy["out"] / "nphs1.composition.provenance.json").read_text())
    assert prov["inputs"]["genes"] == ["NPHS1"]
    # crosstab and pseudobulk read the same filter
    code, p = run_json("crosstab", "-d", "toy-single", "-r", toy["roi"], "--a", "t12-f3", "--b", "seg-cell",
                       "--genes", "NPHS1", "--no-pvalue", "-o", str(toy["out"] / "x"))
    assert code == 0, p
    ct = _read(f"{toy['out'] / 'x'}.crosstab.tsv")
    assert ct.loc[ct.roi == "r1", "joint"].sum() == pytest.approx(3.0)     # NPHS1 molecules in a labelled cell
    code, p = run_json("pseudobulk", "-d", "toy-single", "-r", toy["roi"], "-l", "t12-f3", "--genes", "NPHS1",
                       "--pool", "-o", str(toy["out"] / "pg"))
    assert code == 0, p
    assert set(_read(f"{toy['out'] / 'pg'}.pseudobulk.tsv")["gene"]) == {"NPHS1"}
    code, p = run_json("composition", "-d", "toy-single", "-l", "t12-f3", "--genes", "NPHS1,NOPE", "-o", str(sub))
    assert code == 4 and "unknown gene" in p["message"] and "NOPE" in p["message"]
    code, p = run_json("composition", "-d", "toy-single", "-l", "t12-f3", "--genes", "@missing.txt", "-o", str(sub))
    assert code == 4 and "no such file" in p["message"]


def test_genes_option_reaches_every_molecule_command():
    parser = cli.build_parser()
    for cmd in ("composition", "crosstab", "pseudobulk", "sankey"):
        sub = next(a for a in parser._actions if a.dest == "command").choices[cmd]
        assert "--genes" in sub._option_string_actions, cmd
    assert S.parse_genes(" A, B  A ") == ["A", "B"] and S.parse_genes("") is None


# ---------------------------------------------------------------- crosstab --samples --pool-samples

@pytest.fixture
def multi(store, monkeypatch):
    """toy-multi with a second jointly fitted model t12-f5 and a per-Sample cell model xr in both Samples; molecule
    tables differ per Sample."""
    for s, sd in sample_folders(store["multi"]).items():
        write_model_tables(sd, "t12-f5", K=5)
        cat = yaml.safe_load((sd / "catalog.yaml").read_text())
        for f in cat["assets"]["factors"]:
            if f["id"] == "t12-f5":
                f["analysis_type"] = "multi-sample"
        cat["assets"]["factors"].append({"id": "xr", "cells_id": "xr", "rgb": "xr-rgb.tsv",
                                         "pmtiles": {"cells": "xr-cells.pmtiles"}})
        (sd / "catalog.yaml").write_text(yaml.safe_dump(cat, sort_keys=False))
        write_table(sd / "xr-rgb.tsv", ["Name", "Color_index", "R", "G", "B"], [[0, 0, 1, 0, 0], [1, 1, 0, 1, 0]])
    tabs = {s: fake_molecules(n=300 + 100 * i, layers={"t12-f3": 3, "t12-f5": 5}, cell_id=30, seed=i, missing=0.1)
            for i, s in enumerate(("a", "b"))}

    def loader(ds, rois=None, layers=None, genes=None, **kw):
        df = tabs[ds.sample].copy()
        df.attrs = dict(tabs[ds.sample].attrs, layers=[ly.id for ly in laymod.resolve_many(ds, layers)])
        return df

    calls = patch_loaders(monkeypatch, molecules=loader)
    return {"tabs": tabs, "calls": calls}


def _reference(tabs):
    ds = open_dataset("toy-multi", sample="a")
    la, lb = laymod.resolve_many(ds, ["t12-f3", "t12-f5"])
    cat = pd.concat([tabs["a"], tabs["b"]], ignore_index=True).assign(roi="all")
    return ds, la, lb, S.crosstab(ds, cat, la, lb)


def test_pool_crosstab_equals_crosstab_of_concatenated_molecules(store, multi):
    ds, la, lb, ref = _reference(multi["tabs"])
    per = [S.crosstab(ds, t.assign(roi="all"), la, lb).assign(sample=s) for s, t in multi["tabs"].items()]
    pooled = S.pool_crosstab(per, sample="both")
    m = ref.merge(pooled, on=["K_a", "K_b"], suffixes=("", "_p"), validate="one_to_one")
    assert len(m) == len(ref) == len(pooled)
    for c in ("joint", "expected", "log2oe", "frac_of_a", "frac_of_b", "total"):
        assert m[f"{c}_p"].to_numpy() == pytest.approx(m[c].to_numpy()), c
    assert (pooled["sample"] == "both").all() and pooled["log10p"].isna().all()
    assert S.pool_crosstab(per)["sample"].iloc[0] == "pooled:a+b"


def test_crosstab_pool_samples_command(run_json, store, multi):
    out = store["multi"].parent / "out" / "pool"
    code, p = run_json("crosstab", "toy-multi", "--samples", "all", "--pool-samples", "both", "--a", "t12-f3",
                       "--b", "t12-f5", "--no-pvalue", "-o", str(out))
    assert code == 0, p
    r = p["result"]
    assert r["samples"] == ["a", "b"] and r["pool_check"]["max_abs_joint_diff"] < 1e-9
    assert [s["sample"] for s in r["per_sample"]] == ["a", "b"]
    ct = _read(f"{out}.crosstab.tsv")
    assert set(ct["sample"]) == {"both"} and set(ct["roi"]) == {"all"}
    _, _, _, ref = _reference(multi["tabs"])
    m = ref.merge(ct, on=["K_a", "K_b"], suffixes=("", "_c"), validate="one_to_one")
    assert len(m) == len(ref) == len(ct)
    for c in ("joint", "expected", "log2oe", "frac_of_a", "frac_of_b", "total", "both_coverage"):
        assert m[f"{c}_c"].to_numpy() == pytest.approx(m[c].to_numpy(), rel=1e-5, abs=1e-6), c   # %.6g on disk
    prov = json.loads((out.parent / "pool.crosstab.provenance.json").read_text())
    assert prov["params"]["layer_scope"] == {"t12-f3": "joint", "t12-f5": "joint"}
    assert set(prov["inputs"]["per_sample"]) == {"a", "b"}


def test_crosstab_pool_samples_refusals(run_json, store, multi):
    out = str(store["multi"].parent / "out" / "bad")
    code, p = run_json("crosstab", "-d", "toy-multi", "--samples", "a,b", "--pool-samples", "both", "--a", "t12-f3",
                       "--b", "xr-cell", "-o", out)
    assert code == 3 and p["choices"] == ["a", "b"] and "each Sample alone" in p["message"]
    assert "t12-f5" in p["message"] and not multi["calls"]["molecules"]
    # 2026-12-30: --samples alone now stacks the Samples (tests/test_parts.py); --pool-samples still needs --samples
    code, p = run_json("crosstab", "-d", "toy-multi", "--pool-samples", "x", "--a", "t12-f3", "--b", "t12-f5", "-o", out)
    assert code == 4 and "--samples" in p["message"]
    code, p = run_json("crosstab", "-d", "toy-multi", "-s", "a", "--samples", "a,b", "--pool-samples", "x",
                       "--a", "t12-f3", "--b", "t12-f5", "-o", out)
    assert code == 4 and "--sample" in p["message"]
    code, p = run_json("crosstab", "-d", "toy-multi", "--samples", "a", "--pool-samples", "x",
                       "--a", "t12-f3", "--b", "t12-f5", "-o", out)
    assert code == 4 and "two distinct" in p["message"]
    code, p = run_json("crosstab", "-d", "toy-single", "--samples", "all", "--pool-samples", "x",
                       "--a", "t12-f3", "--b", "seg-cell", "-o", out)
    assert code == 4


@needs_punkst
def test_crosstab_pool_samples_punkst_pvalues(run_json, store, multi):
    out = store["multi"].parent / "out" / "poolp"
    code, p = run_json("crosstab", "-d", "toy-multi", "--samples", "a,b", "--pool-samples", "both", "--a", "t12-f3",
                       "--b", "t12-f5", "-o", str(out))
    assert code == 0, p
    assert all(v["max_rel_diff"] < 1e-4 for v in p["result"]["probdot_check"].values())
    assert _read(f"{out}.crosstab.tsv")["log10p"].notna().any()


# ---------------------------------------------------------------- composition --seg-metrics

def _seg(path):
    t = pd.read_csv(path, sep="\t", dtype={"layer": str, "note": str})
    t[["layer", "note"]] = t[["layer", "note"]].fillna("")
    return {(r.roi, r.cell_layer, r.metric, r.layer, r.K): r.value for r in t.itertuples()}, t


def test_seg_metrics(run_json, toy):
    out = toy["out"] / "seg"
    code, p = run_json("composition", "-d", "toy-single", "-r", toy["roi"], "-l", "t12-f3,seg-cell",
                       "--seg-metrics", "-o", str(out))
    assert code == 0, p
    v, t = _seg(f"{out}.seg_metrics.tsv")
    assert list(t.columns[:10]) == S.SEG_COLS
    # r1: 9 counts, 4 in no cell (UNASSIGNED); cells c1 c2 c3 (c3 has no cluster but is a cell); area 2500 um2
    assert v[("r1", "seg-cell", "unsegmented_share", "", -1)] == pytest.approx(4 / 9)
    assert v[("r1", "seg-cell", "cells", "", -1)] == 3
    assert v[("r1", "seg-cell", "cells_per_mm2", "", -1)] == pytest.approx(1200)
    assert v[("r1", "seg-cell", "unsegmented_share_by_factor", "t12-f3", 0)] == pytest.approx(0.25)
    assert v[("r1", "seg-cell", "unsegmented_share_by_factor", "t12-f3", 1)] == pytest.approx(0.75)
    assert np.isnan(v[("r1", "seg-cell", "unsegmented_share_by_factor", "t12-f3", 2)])     # no molecules
    assert v[("r2", "seg-cell", "unsegmented_share", "", -1)] == pytest.approx(1 / 3)
    assert v[("r2", "seg-cell", "cells_per_mm2", "", -1)] == pytest.approx(400)
    assert {(m["roi"], m["metric"]) for m in p["result"]["seg_metrics"]} >= {("r1", "cells"), ("r2", "cells")}
    # whole Sample: area = the Sample's bbox (100 x 50 um)
    code, p = run_json("composition", "-d", "toy-single", "-l", "t12-f3,seg-cell", "--seg-metrics", "-o", str(out))
    assert code == 0, p
    v, _ = _seg(f"{out}.seg_metrics.tsv")
    assert v[("all", "seg-cell", "cells_per_mm2", "", -1)] == pytest.approx(4 / 5000 * 1e6)
    # square-bin model: NA with a note
    code, p = run_json("composition", "-d", "toy-single", "-r", toy["roi"], "-l", "t12-f3,sq-cell",
                       "--seg-metrics", "-o", str(out))
    assert code == 0, p
    v, t = _seg(f"{out}.seg_metrics.tsv")
    assert t["value"].isna().all() and t["note"].str.contains("square").all()
    code, p = run_json("composition", "-d", "toy-single", "-l", "t12-f3", "--seg-metrics", "-o", str(out))
    assert code == 4 and "-cell" in p["message"] and "seg-cell" in p["message"]


def test_seg_metrics_without_cell_ids():
    """No cell ids in the table (cells attached by position): in a cell = labelled by the cell layer; cells NA."""
    df = _table(["r1"])
    df["cell_id"] = "UNASSIGNED"
    lay = SimpleNamespace(id="seg-cell", kind="cell", model="seg", n_labels=2, names={}, colors=None)
    t = S.seg_metrics(None, df, lay, areas={"r1": 2500.0}, family="cell")
    v = dict(zip(t["metric"], t["value"]))
    assert v["unsegmented_share"] == pytest.approx(5 / 9)      # rows 4, 5 and the unlabelled-cell row 6
    assert np.isnan(v["cells"]) and np.isnan(v["cells_per_mm2"]) and "no cell ids" in t["note"].iloc[0]


# ---------------------------------------------------------------- composition --top-factors

def test_summary_percentages_equal_composition_fractions(run_json, toy):
    out = toy["out"] / "sum"
    code, p = run_json("composition", "-d", "toy-single", "-r", toy["roi"], "-l", "t12-f3,seg-cell",
                       "--top-factors", "2", "--with-genes", "2", "-o", str(out))
    assert code == 0, p
    comp = _read(f"{out}.composition.tsv")
    summ = _read(f"{out}.summary.tsv")
    assert list(summ.columns) == S.SUMMARY_COLS + ["top_genes"]
    for r in summ.itertuples():
        c = comp[(comp.roi == r.roi) & (comp.layer == r.layer)]
        assert r.classified_pct == pytest.approx(100 * c["coverage"].iloc[0], abs=1e-3)
        assert r.unassigned_pct == pytest.approx(100 - r.classified_pct, abs=1e-3)
        for item in r.top_factors.split(" | "):
            k, rest = item.split(":", 1)
            pct = float(rest.rsplit("=", 1)[1].rstrip("%"))
            frac = c.set_index("K").at[int(k), "fraction"]
            assert pct == pytest.approx(100 * frac, abs=0.051)
    r1 = summ[(summ.roi == "r1") & (summ.layer == "t12-f3")].iloc[0]
    assert r1.top_factors == "1:ThickAscendingLimb=47.5% | 0:Podocyte=41.2%"
    assert r1.classified_pct == pytest.approx(800 / 9, abs=1e-3) and r1.n_genes == 2 and r1.total_count == 9
    assert r1.top_genes == "1: UMOD | 0: NPHS1,PODXL"
    assert len(p["result"]["top_factors"]) == len(summ)
    code, p = run_json("composition", "-d", "toy-single", "-l", "t12-f3", "--with-genes", "-o", str(out))
    assert code == 4 and "--top-factors" in p["message"]
