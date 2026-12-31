"""`cartoagent composition | crosstab | pseudobulk | groups` through the CLI, and `--pool` of pseudobulk and sankey.

Offline: the synthetic Catalogs of test_dataset (toy-single: decode layer t12-f3 with 3 labels, cell layer
seg-cell with 2) and a fake molecule table in place of the punkst extraction (molecules.load_molecules is
monkeypatched). The punkst prob-dot p-values and the spatula cross-check run when the tools are built.
Network tests (marked) run the real extraction on a tiny box of a CartoStore Dataset."""

import json

import numpy as np
import pandas as pd
import pytest

from cartoagent import layers as laymod, molecules as M, summaries as S, tools
from cartoagent.commands import sankey as SK
from helpers import live
from test_dataset import _skip_network, env, store  # noqa: F401  (fixtures)

needs_punkst = pytest.mark.skipif(not tools.find_binary("punkst"), reason="punkst not built")
needs_spatula = pytest.mark.skipif(not tools.find_binary("spatula"), reason="spatula not built")

# per ROI: x y gene count | t12-f3 K1 P1 K2 P2 K3 P3 | seg-cell K1 P1
ROWS = {
    "r1": [(10, 10, "NPHS1", 1, 0, .8, 1, .2, -1, 0, 0, 1.0),
           (20, 10, "NPHS1", 2, 0, 1.0, -1, 0, -1, 0, 0, 1.0),
           (30, 10, "UMOD", 1, 1, .6, 2, .4, -1, 0, 1, 1.0),
           (40, 10, "UMOD", 1, -1, 0, -1, 0, -1, 0, -1, 0.0)],     # unlabeled in both layers
    "r2": [(60, 30, "UMOD", 3, 1, 1.0, -1, 0, -1, 0, 1, 1.0),
           (70, 30, "NPHS1", 1, 0, .5, 2, .5, -1, 0, 0, 1.0)],
}
COLS = ["x", "y", "gene", "count", "t12-f3_K1", "t12-f3_P1", "t12-f3_K2", "t12-f3_P2", "t12-f3_K3", "t12-f3_P3",
        "seg-cell_K1", "seg-cell_P1"]


def _fake_load_molecules(ds, rois=None, layers=None, genes=None, bbox=None, source="auto", refresh=False):
    """The molecule table of the requested ROIs (by name; unknown names are empty), like load_molecules."""
    lays = laymod.resolve_many(ds, layers)
    names = [r.name for r in M.regions(rois)]
    parts = []
    for n in names:
        t = pd.DataFrame(ROWS.get(n, []), columns=COLS)
        t["cell_id"] = "c"
        t["roi"] = n
        parts.append(t)
    df = pd.concat(parts, ignore_index=True)
    for c in COLS[4:]:
        df[c] = df[c].astype(int if "_K" in c else float)
    df["count"] = df["count"].astype(int)
    route = M.choose_source(ds, lays, source)   # as load_molecules: the concrete Route (pmtiles on a Catalog)
    df.attrs.update({"layers": [ly.id for ly in lays], "route": route, "source": [route], "joins": [],
                     "coord_mode": "pmtiles"})
    return df


@pytest.fixture
def fake(store, monkeypatch, tmp_path):
    """toy-single + fake molecule table; returns {roi: ROI file (r1, r2), out: output folder}."""
    monkeypatch.setattr(M, "load_molecules", _fake_load_molecules)
    # 2026-12-02: decode Layers inside ROIs are summed by punkst itself (tiles2rois, prob-dot) when punkst v0.1.6 is
    # there. These tests check the sums of the molecule table, which this fixture stands in for, so that route is
    # switched off here (tests/test_roi_sums_route.py checks when it is taken).
    monkeypatch.setattr(S, "roi_sums_unavailable", lambda *a, **k: "the fixture's molecule table stands in")
    roi = tmp_path / "rois.geojson"
    feats = [{"type": "Feature", "properties": {"name": n},
              "geometry": {"type": "Polygon", "coordinates": [[[x0, 0], [x0 + 50, 0], [x0 + 50, 50], [x0, 50],
                                                               [x0, 0]]]}} for n, x0 in (("r1", 0), ("r2", 50))]
    roi.write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    empty = tmp_path / "empty.geojson"
    empty.write_text(json.dumps({"type": "Feature", "properties": {"name": "nowhere"}, "geometry": {
        "type": "Polygon", "coordinates": [[[500, 500], [600, 500], [600, 600], [500, 600], [500, 500]]]}}))
    return {"roi": str(roi), "empty": str(empty), "out": tmp_path / "out"}


def _read(path):
    return pd.read_csv(path, sep="\t")


GROUPS = ("group\tcolor\torder\tbackground\nPodo\t#ff0000\t1\tfalse\nOther\t#bdbdbd\t2\ttrue\n\n"
          "layer\tlabel\tgroup\nt12-f3\t0\tPodo\nseg-cell\t0\tPodo\n*\t*\tOther\n")


# ---------------------------------------------------------------- composition

def test_composition(run_json, fake):
    out = fake["out"] / "c"
    code, p = run_json("composition", "-d", "toy-single", "-r", fake["roi"], "-l", "t12-f3,seg-cell", "-o", str(out))
    assert code == 0, p
    r = p["result"]
    assert r["layers"] == ["t12-f3", "seg-cell"] and r["outputs"] == [f"{out}.composition.tsv"]
    prov = json.loads((fake["out"] / "c.composition.provenance.json").read_text())
    assert prov["params"]["layers"] == ["t12-f3", "seg-cell"] and prov["inputs"]["dataset"]["name"] == "toy-single"
    assert prov["inputs"]["route"] == "pmtiles" and prov["inputs"]["dataset"]["route"] == "pmtiles"
    assert prov["inputs"]["dataset"]["input_kind"] == "local-catalog" and r["route"] == "pmtiles"
    assert prov["params"]["method"] == "molecule table"
    c = _read(f"{out}.composition.tsv")
    a = c[(c.roi == "r1") & (c.layer == "t12-f3")].set_index("K")
    assert a["mass"].tolist() == pytest.approx([2.8, 0.8, 0.4])          # posterior-weighted over K1..K3
    assert a["fraction"].tolist() == pytest.approx([0.7, 0.2, 0.1]) and a["coverage"].iloc[0] == pytest.approx(0.8)
    assert a["name"].tolist() == ["Podocyte", "ThickAscendingLimb", "2"] and a["n_molecules"].tolist() == [2, 1, 0]
    s = c[(c.roi == "r1") & (c.layer == "seg-cell")]
    assert s["mass"].tolist() == pytest.approx([3.0, 1.0]) and s["coverage"].iloc[0] == pytest.approx(0.8)
    assert set(c["sample"]) == {"toy-single"} and set(c["dataset"]) == {"toy-single"}
    summ = {(x["roi"], x["layer"]): x for x in r["summary"]}
    assert summ[("r1", "t12-f3")]["top"][0] == {"K": 0, "name": "Podocyte", "fraction": 0.7}
    assert summ[("r2", "seg-cell")]["coverage"] == pytest.approx(1.0)


def test_composition_hard_and_groups(run_json, fake, tmp_path):
    out = fake["out"] / "h"
    code, p = run_json("composition", "-d", "toy-single", "-r", fake["roi"], "-l", "t12-f3", "--hard", "-o", str(out))
    assert code == 0, p
    c = _read(f"{out}.composition.tsv")
    assert c[c.roi == "r1"]["mass"].tolist() == pytest.approx([3.0, 1.0, 0.0])   # count by K1
    gfile = tmp_path / "g.groups.tsv"
    gfile.write_text(GROUPS)
    out = fake["out"] / "g"
    code, p = run_json("composition", "-d", "toy-single", "-r", fake["roi"], "-l", "t12-f3,seg-cell",
                       "--groups", str(gfile), "-o", str(out))
    assert code == 0, p
    c = _read(f"{out}.composition.tsv")
    g = c[(c.roi == "r1") & (c.layer == "t12-f3")].set_index("name")
    assert g.at["Podo", "mass"] == pytest.approx(2.8) and g.at["Other", "mass"] == pytest.approx(1.2)
    assert g.at["Podo", "members"] == "0" and g.at["Other", "members"] == "1,2" and bool(g.at["Other", "background"])
    assert set(c["groups"]) == {str(gfile)}


def test_composition_errors(run_json, fake):
    code, p = run_json("composition", "-d", "toy-single", "-r", fake["empty"], "-l", "t12-f3",
                       "-o", str(fake["out"] / "e"))
    assert code == 4 and "no molecules" in p["message"] and "Sample bbox" in p["message"]
    assert not (fake["out"] / "e.composition.tsv").exists()
    code, p = run_json("composition", "-d", "toy-multi", "-l", "t12-f3", "-o", str(fake["out"] / "m"))
    assert code == 3 and p["choices"] == ["a", "b"]                          # Multi-sample dataset: ask
    code, p = run_json("composition", "-d", "toy-single", "-l", "t12-f9", "-o", str(fake["out"] / "u"))
    assert code == 4 and "unknown layer" in p["message"]
    code, p = run_json("composition", "-d", "toy-single", "-r", fake["roi"], "--bbox", "1,2,3", "-o",
                       str(fake["out"] / "b"))
    assert code == 4 and "--bbox" in p["message"]


def test_composition_dry_run(run_json, fake):
    code, p = run_json("--dry-run", "composition", "-d", "toy-single", "-r", fake["roi"], "-l", "t12-f3",
                       "-o", str(fake["out"] / "d"))
    assert code == 0 and p["result"]["dry_run"] is True
    assert not list(fake["out"].glob("d.*"))


# ---------------------------------------------------------------- crosstab

def test_crosstab(run_json, fake):
    out = fake["out"] / "x"
    code, p = run_json("crosstab", "-d", "toy-single", "-r", fake["roi"], "--a", "t12-f3", "--b", "seg-cell",
                       "--no-pvalue", "-o", str(out))
    assert code == 0, p
    ct = _read(f"{out}.crosstab.tsv")
    r1 = ct[ct.roi == "r1"].set_index(["K_a", "K_b"])
    assert r1.at[(0, 0), "joint"] == pytest.approx(2.8) and r1.at[(1, 1), "joint"] == pytest.approx(0.6)
    assert r1.at[(1, 0), "joint"] == pytest.approx(0.2) and r1.at[(2, 1), "joint"] == pytest.approx(0.4)
    assert r1["log10p"].isna().all() and r1["both_coverage"].iloc[0] == pytest.approx(0.8)
    assert r1.at[(0, 0), "color_a"].lower() == "#ff0000" and {"color_b", "sample", "dataset"} <= set(ct.columns)
    assert r1.at[(0, 0), "log2oe"] > 0 > r1.at[(0, 1), "log2oe"]
    top = p["result"]["summary"][0]["top"][0]
    assert (top["K_a"], top["K_b"], top["log10p"]) == (0, 0, None)
    code, p = run_json("crosstab", "-d", "toy-single", "--a", "t12-f3", "--b", "t12_f3", "-o", str(out))
    assert code == 4 and "different layers" in p["message"]


def test_crosstab_groups(run_json, fake, tmp_path):
    gfile = tmp_path / "g.groups.tsv"
    gfile.write_text(GROUPS)
    out = fake["out"] / "xg"
    code, p = run_json("crosstab", "-d", "toy-single", "-r", fake["roi"], "--a", "seg-cell", "--b", "t12-f3",
                       "--groups", str(gfile), "--no-pvalue", "-o", str(out))
    assert code == 0, p
    ct = _read(f"{out}.crosstab.tsv")
    r1 = ct[ct.roi == "r1"].set_index(["name_a", "name_b"])
    assert r1.at[("Podo", "Podo"), "joint"] == pytest.approx(2.8)
    assert r1.at[("Other", "Other"), "joint"] == pytest.approx(1.0)
    assert set(ct["groups"]) == {str(gfile)} and r1.at[("Podo", "Podo"), "color_a"].lower() == "#ff0000"
    # members of each group (the layer's own K) for `plot crosstab --label-mode members:name`
    assert str(r1.at[("Podo", "Podo"), "members_a"]) == "0" and str(r1.at[("Podo", "Podo"), "members_b"]) == "0"
    assert str(r1.at[("Other", "Other"), "members_b"]) == "1,2"
    assert bool(r1.at[("Other", "Other"), "background_b"]) and not bool(r1.at[("Podo", "Podo"), "background_a"])


@needs_punkst
def test_crosstab_punkst_pvalues(run_json, fake):
    out = fake["out"] / "xp"
    code, p = run_json("crosstab", "-d", "toy-single", "-r", fake["roi"], "--a", "t12-f3", "--b", "seg-cell",
                       "-o", str(out))
    assert code == 0, p
    assert all(v["max_rel_diff"] < 1e-4 for v in p["result"]["probdot_check"].values())
    assert _read(f"{out}.crosstab.tsv")["log10p"].notna().any()


# ---------------------------------------------------------------- pseudobulk

def test_pseudobulk(run_json, fake):
    out = fake["out"] / "pb"
    code, p = run_json("pseudobulk", "-d", "toy-single", "-r", fake["roi"], "-l", "t12-f3", "--write-punkst",
                       "-o", str(out))
    assert code == 0, p
    files = p["result"]["outputs"]
    assert [f.rsplit("/", 1)[1] for f in files] == ["pb.r1.pseudobulk.tsv", "pb.r1.pseudobulk.punkst.tsv",
                                                    "pb.r2.pseudobulk.tsv", "pb.r2.pseudobulk.punkst.tsv"]
    r1 = _read(files[0]).set_index("gene")
    assert list(r1.columns) == ["0", "1", "2"]
    assert r1.loc["NPHS1"].tolist() == pytest.approx([2.8, 0.2, 0.0])
    assert r1.loc["UMOD"].tolist() == pytest.approx([0.0, 0.6, 0.4])
    assert _read(files[1]).columns[0] == "Feature"
    code, p = run_json("pseudobulk", "-d", "toy-single", "-r", fake["roi"], "-l", "t12-f3", "--pool",
                       "--min-count", "2", "-o", str(out))
    assert code == 0, p
    assert p["result"]["outputs"] == [f"{out}.pseudobulk.tsv"]
    pooled = _read(f"{out}.pseudobulk.tsv").set_index("gene")
    assert pooled.loc["UMOD"].tolist() == pytest.approx([0.0, 3.6, 0.4])
    assert pooled.loc["NPHS1"].tolist() == pytest.approx([3.3, 0.2, 0.5])
    code, p = run_json("pseudobulk", "-d", "toy-single", "-l", "t12-f3,seg-cell", "-o", str(out))
    assert code == 4 and "one layer" in p["message"]


@needs_spatula
def test_pseudobulk_verify(run_json, fake):
    code, p = run_json("pseudobulk", "-d", "toy-single", "-r", fake["roi"], "-l", "seg-cell", "--verify",
                       "-o", str(fake["out"] / "pv"))
    assert code == 0, p
    chk = p["result"]["spatula_check"]
    assert set(chk) == {"r1", "r2"} and all(v["max_abs_diff"] < 1e-4 for v in chk.values())


# ---------------------------------------------------------------- groups

def test_groups_draft_and_show(run_json, store, tmp_path):
    out = tmp_path / "gr" / "toy"
    code, p = run_json("groups", "draft", "-d", "toy-single", "-l", "t12-f3,seg-cell", "--rule", "Podo=podocyte",
                       "--rule", "seg-cell:Podo=^0:", "--rule", "Tal=Ascending", "--fallback", "Other",
                       "--color", "Podo=#00ff00", "-o", str(out))
    assert code == 0, p
    r = p["result"]
    path = tmp_path / "gr" / "toy.groups.tsv"
    assert r["path"] == str(path) and path.exists() and (tmp_path / "gr" / "toy.groups.provenance.json").exists()
    assert r["groups"] == ["Podo", "Tal", "Other"]
    assert r["unmatched"] == {"t12-f3": [{"K": 2, "name": "2"}], "seg-cell": [{"K": 1, "name": "1"}]}
    code, p = run_json("groups", "show", "-d", "toy-single", str(path), "-l", "t12-f3,seg-cell", "-o", str(out))
    assert code == 0, p
    rows = {(x["layer"], x["K"]): x["group"] for x in p["result"]["rows"]}
    assert rows == {("t12-f3", 0): "Podo", ("t12-f3", 1): "Tal", ("t12-f3", 2): "Other",
                    ("seg-cell", 0): "Podo", ("seg-cell", 1): "Other"}
    assert p["result"]["ungrouped"] == [] and p["result"]["path"].endswith("toy.groups.resolved.tsv")
    assert _read(p["result"]["path"])["color"].iloc[0].lower() == "#00ff00"


def test_groups_errors(run_json, store, tmp_path):
    base = ("groups", "draft", "-d", "toy-single", "-l", "t12-f3", "-o", str(tmp_path / "x"))
    code, p = run_json(*base)
    assert code == 4 and "--rule" in p["message"]
    code, p = run_json(*base, "--rule", "A=x", "--color", "Z=#000000")
    assert code == 4 and "not in the rules" in p["message"]
    code, p = run_json(*base, "--rule", "A=(")
    assert code == 4 and "bad regex" in p["message"]
    code, p = run_json("--dry-run", *base, "--rule", "A=Podo")
    assert code == 0 and p["result"]["dry_run"] and not (tmp_path / "x.groups.tsv").exists()
    code, p = run_json("groups")
    assert code == 2
    gfile = tmp_path / "partial.tsv"                         # no fallback: unmatched labels are '(ungrouped)'
    gfile.write_text("layer\tlabel\tgroup\nt12-f3\t0\tPodo\n")
    code, p = run_json("groups", "show", "-d", "toy-single", str(gfile), "-l", "t12-f3")
    assert code == 0 and [u["K"] for u in p["result"]["ungrouped"]] == [1, 2] and p["result"]["path"] is None


# ---------------------------------------------------------------- --pool: overlapping ROIs (pseudobulk, sankey)
# ROI r1b repeats molecules of r1: a molecule is counted once.

def test_pool_rois_counts_each_molecule_once():
    base = pd.DataFrame({"x": [1.0, 2.0, 2.0, 3.0], "y": [0.0, 0.0, 0.0, 0.0], "gene": ["A", "B", "B", "C"],
                         "count": [1, 1, 1, 1]})
    df = pd.concat([base.assign(roi="glom"), base.iloc[1:].assign(roi="pad"),
                    pd.DataFrame({"x": [9.0], "y": [9.0], "gene": ["A"], "count": [1], "roi": ["pad"]})],
                   ignore_index=True)
    df["roi"] = df["roi"].astype("category")
    df.attrs["layers"] = ["t"]
    out, ndup = SK.pool_rois(df, "both")
    assert ndup == 3 and len(out) == 5                     # glom's 4 (incl. a repeat within glom) + pad's new one
    assert set(out["roi"]) == {"both"} and out.attrs["layers"] == ["t"]
    assert (out[["x", "gene"]].value_counts()[(2.0, "B")]) == 2   # the within-ROI repeat is kept
    single, n0 = SK.pool_rois(base.assign(roi="glom"), "p")
    assert n0 == 0 and len(single) == 4


def _overlap_roi(tmp_path, monkeypatch):
    monkeypatch.setitem(ROWS, "r1b", ROWS["r1"][:2])         # r1b holds two of r1's molecules
    roi = tmp_path / "overlap.geojson"
    feats = [{"type": "Feature", "properties": {"name": n},
              "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [w, 0], [w, 50], [0, 50], [0, 0]]]}}
             for n, w in (("r1", 50), ("r1b", 25))]
    roi.write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    return str(roi)


def test_pseudobulk_pool_overlap(run_json, fake, tmp_path, monkeypatch):
    roi = _overlap_roi(tmp_path, monkeypatch)
    out = fake["out"] / "pool"
    code, p = run_json("pseudobulk", "-d", "toy-single", "-r", roi, "-l", "t12-f3", "--pool", "-o", str(out))
    assert code == 0, p
    pooled = _read(f"{out}.pseudobulk.tsv").set_index("gene")
    # r1 alone (see test_cmd_tables): NPHS1 2.8 0.2 0, UMOD 0 0.6 0.4; r1b adds nothing new
    assert pooled.loc["NPHS1"].tolist() == pytest.approx([2.8, 0.2, 0.0])
    assert pooled.loc["UMOD"].tolist() == pytest.approx([0.0, 0.6, 0.4])
    prov = json.loads(next(fake["out"].glob("pool*provenance.json")).read_text())
    assert prov["params"]["pool_duplicates_dropped"] == 2


def test_sankey_pool_overlap(run_json, fake, tmp_path, monkeypatch):
    roi = _overlap_roi(tmp_path, monkeypatch)
    code, p = run_json("sankey", "-d", "toy-single", "-r", roi, "-l", "t12-f3,seg-cell", "--pool", "both",
                       "--no-html", "-o", str(fake["out"] / "sk"))
    assert code == 0, p
    (r,) = p["result"]["rois"]
    assert r["roi"] == "both" and r["n_molecules"] == 4 and r["total"] == pytest.approx(5.0)


# ---------------------------------------------------------------- real data (tiny box)

BULL = live.BULL2024


@pytest.mark.network
def test_network_tables(run_json, env, tmp_path):
    roi = tmp_path / "tiny.geojson"
    roi.write_text(json.dumps({"type": "Feature", "properties": {"name": "tiny"}, "geometry": {
        "type": "Polygon", "coordinates": [[[900, 4000], [960, 4000], [960, 4060], [900, 4060], [900, 4000]]]}}))
    out = str(tmp_path / "t")
    code, p = run_json("composition", "-d", BULL, "-r", str(roi), "-l", "t12-f48,xeniumranger-cell", "-o", out)
    assert code == 0, p
    c = _read(f"{out}.composition.tsv")
    assert c.groupby("layer")["fraction"].sum().to_numpy() == pytest.approx([1.0, 1.0])
    assert (c["coverage"] > 0.5).all() and c["total_count"].iloc[0] > 100
    code, p = run_json("crosstab", "-d", BULL, "-r", str(roi), "--a", "xeniumranger-cell", "--b", "t12-f48",
                       *(() if tools.find_binary("punkst") else ("--no-pvalue",)), "-o", out)
    assert code == 0, p
    ct = _read(f"{out}.crosstab.tsv")
    assert ct["joint"].sum() == pytest.approx(ct["total"].iloc[0], rel=1e-4)   # TSV floats are %.6g
    if tools.find_binary("punkst"):
        assert all(v["max_rel_diff"] < 1e-4 for v in p["result"]["probdot_check"].values())
    code, p = run_json("pseudobulk", "-d", BULL, "-r", str(roi), "-l", "t12-f48", "-o", out)
    assert code == 0, p
    pb = _read(f"{out}.pseudobulk.tsv")
    mass = c[c.layer == "t12-f48"]["mass"].to_numpy()
    if p["result"]["provenance"] and json.loads(open(p["result"]["provenance"]).read())["params"]["method"] == \
            "punkst tiles2rois":
        # 2026-12-02: a decode Layer inside an ROI is summed by punkst itself (tiles2rois), which decides which
        # molecules are inside on a 0.01 um grid; the composition above has a '-cell' Layer and is summed from the
        # molecule table (export-pmtiles, a 0.1 um grid). The two differ by a few molecules on the outline, so the
        # pseudobulk is compared with the composition of the same Layer alone (the same punkst sums), and with the
        # molecule table loosely.
        code, p2 = run_json("composition", "-d", BULL, "-r", str(roi), "-l", "t12-f48", "-o", out + "2")
        assert code == 0, p2
        assert p2["result"]["method"] == "punkst tiles2rois"
        own = _read(f"{out}2.composition.tsv")["mass"].to_numpy()
        assert np.allclose(pb.iloc[:, 1:].sum().to_numpy(), own, rtol=1e-4, atol=1e-3)
        assert abs(own.sum() - mass.sum()) <= 0.02 * mass.sum()
    else:
        assert np.allclose(pb.iloc[:, 1:].sum().to_numpy(), mass, rtol=1e-4, atol=1e-3)


def test_pseudobulk_is_the_same_on_the_first_run_and_from_the_cache(store, monkeypatch):
    """The cache file holds 4 decimals; the first run must give those values too, not the unrounded ones."""
    from cartoagent.commands import markers as MK
    from cartoagent.dataset import open_dataset

    def load(ds, rois=None, layers=None, **kw):
        df = _fake_load_molecules(ds, rois=rois, layers=layers, **kw)
        for c in df.columns:
            if "_P" in c:
                df[c] = df[c] / 3.0                     # values with more than 4 decimals
        return df
    monkeypatch.setattr(M, "load_molecules", load)
    monkeypatch.setitem(ROWS, M.regions(None)[0].name, ROWS["r1"] + ROWS["r2"])     # the whole Sample
    ds = open_dataset("toy-single")
    ly = laymod.resolve(ds, "t12-f3")
    first = MK.pseudobulk(ds, ly)
    again = MK.pseudobulk(ds, ly)
    assert "cache" in again.attrs and first.shape == again.shape
    assert (first.to_numpy() == again.to_numpy()).all()
    assert first.attrs["coverage"] == again.attrs["coverage"] and first.attrs["n_molecules"] == again.attrs["n_molecules"]
