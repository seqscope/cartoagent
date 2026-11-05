"""Marker shares: composition --gene-sets / --gene-set (cartoagent/markershares.py) and plot marker-shares."""

import json

import numpy as np
import pandas as pd
import pytest
from helpers.catalogs import make_single
from helpers.frames import fake_molecules, patch_loaders

from cartoagent import markershares as MS
from cartoagent.errors import UserFixableError

GENES = ["PECAM1", "CD34", "PDGFRB", "INMT", "NPHS1", "UMOD"]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_S3_REGION", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    return tmp_path


@pytest.fixture
def toy(env):
    folder = make_single(env / "single")
    (folder / "genes_bin_counts.json").write_text(json.dumps(
        [{"gene": g, "count": 10, "bin": 1} for g in GENES]))
    return folder


class _Lay:
    """A stand-in Layer: id, kind, names, colours."""

    def __init__(self, lid, n, kind="decode"):
        self.id, self.kind, self.model = lid, kind, lid.removesuffix("-cell")
        self.n_labels = n
        self.names = {k: f"L{k}" for k in range(n)}
        self.colors = pd.DataFrame({"K": range(n), "hex": ["#ff0000", "#00ff00", "#0000ff", "#999999"][:n]})


def _table():
    """Hand-made molecules: layer 'a' (hard, K1 only), two ROIs, two genes of one set."""
    rows = [  # gene, count, roi, a_K1
        ("PECAM1", 4, "r1", 0), ("PECAM1", 2, "r1", 1), ("PECAM1", 1, "r1", -1),
        ("CD34", 3, "r2", 0), ("CD34", 2, "r2", 2), ("PDGFRB", 5, "r1", 1)]
    df = pd.DataFrame(rows, columns=["gene", "count", "roi", "a_K1"])
    df["a_P1"] = np.where(df["a_K1"] >= 0, 1.0, 0.0)
    df["x"], df["y"] = 1.0, 1.0
    return df


def _sets(match_endo="a:0", match_mes="a:L1"):
    return [MS.GeneSet("Endothelial", ["PECAM1", "CD34"], MS.parse_match(match_endo), match_endo),
            MS.GeneSet("Mesangial", ["PDGFRB"], MS.parse_match(match_mes), match_mes)]


# ---------------------------------------------------------------- library

def test_fractions_sum_to_one_with_no_call():
    tab = MS.shares(_table(), [_Lay("a", 3)], _sets(), hard=True, per="roi")
    assert list(tab.columns[:10]) == ["set", "layer", "K", "name", "mass", "fraction", "coverage", "roi",
                                     "n_molecules", "matching"]
    sums = tab.groupby(["set", "layer", "roi"])["fraction"].sum()
    assert np.allclose(sums.to_numpy(), 1.0)
    pooled = tab[(tab["set"] == "Endothelial") & (tab["roi"] == MS.POOLED)].set_index("K")
    # Endothelial: 12 molecules' count; K0 7, K1 2, K2 2, No call 1
    assert pooled.loc[0, "mass"] == 7 and pooled.loc[1, "mass"] == 2 and pooled.loc[MS.NO_CALL_K, "mass"] == 1
    assert pooled.loc[MS.NO_CALL_K, "name"] == MS.NO_CALL
    assert np.isclose(pooled.loc[0, "coverage"], 11 / 12)
    assert pooled.loc[0, "n_molecules"] == 2 and pooled.loc[MS.NO_CALL_K, "n_molecules"] == 1
    r1 = tab[(tab["set"] == "Endothelial") & (tab["roi"] == "r1")].set_index("K")
    assert np.isclose(r1.loc[0, "fraction"], 4 / 7) and np.isclose(r1.loc[MS.NO_CALL_K, "fraction"], 1 / 7)


def test_match_share_and_share_of_labelled():
    tab = MS.shares(_table(), [_Lay("a", 3)], _sets(), hard=True, per="roi")
    assert list(tab.loc[(tab["set"] == "Endothelial") & (tab["roi"] == MS.POOLED), "matching"]) == \
        [True, False, False, False]
    s = MS.match_summary(tab).set_index(["set", "roi"])
    e = s.loc[("Endothelial", MS.POOLED)]
    assert np.isclose(e["match_share"], 7 / 12)
    assert np.isclose(e["match_share_of_labelled"], 7 / 11)          # coverage 11/12 < 1
    m = s.loc[("Mesangial", MS.POOLED)]                                # matched by name 'L1'
    assert np.isclose(m["match_share"], 1.0) and np.isnan(m["match_share_of_labelled"])   # coverage 1
    assert np.isclose(s.loc[("Endothelial", "r2"), "match_share"], 3 / 5)


def test_per_gene_and_soft_weights():
    df = _table()
    df["a_K2"], df["a_P2"] = np.where(df["a_K1"] == 0, 1, -1), np.where(df["a_K1"] == 0, 0.25, 0.0)
    df["a_P1"] = np.where(df["a_K1"] == 0, 0.75, df["a_P1"])
    df["a_K3"], df["a_P3"] = -1, 0.0
    hard = MS.shares(df, [_Lay("a", 3)], _sets(), hard=True, per="gene")
    soft = MS.shares(df, [_Lay("a", 3)], _sets(), hard=False, per="gene")
    assert "gene" in hard.columns and "roi" not in hard.columns
    assert set(hard.loc[hard["set"] == "Endothelial", "gene"]) == {MS.POOLED, "PECAM1", "CD34"}
    pe = soft[(soft["set"] == "Endothelial") & (soft["gene"] == "PECAM1")].set_index("K")
    assert np.isclose(pe.loc[0, "mass"], 3.0) and np.isclose(pe.loc[1, "mass"], 2 + 1.0)
    assert np.allclose(soft.groupby(["set", "layer", "gene"])["fraction"].sum(), 1.0)


def test_parse_match_and_layer_rules():
    m = MS.parse_match("xr:3;t12-f48:7,12;Mix")
    assert m == [("xr", ["3"]), ("t12-f48", ["7", "12"]), (None, ["Mix"])]
    assert MS.items_for(m, "xr-cell") == ["3"]          # a model's item covers its -cell layer
    assert MS.items_for(m, "topact") == ["Mix"]          # layer-free item for the rest
    gs = MS.GeneSet("x", ["G"], m, "")
    with pytest.raises(UserFixableError):               # an item naming the layer must resolve
        MS.matching_ks(gs, "xr", {0: "a", 1: "b"})
    assert MS.matching_ks(gs, "topact", {0: "Mix", 1: "b"}) == {0}


def test_read_gene_sets(tmp_path):
    p = tmp_path / "sets.tsv"
    p.write_text("# markers\nset\tgene\tmatch\nEndo\tPECAM1\ta:0\nEndo\tCD34,EGFL7\t\n\nMes\tPDGFRB\ta:1;b:2\n")
    sets = MS.read_gene_sets(p)
    assert [s.name for s in sets] == ["Endo", "Mes"]
    assert sets[0].genes == ["PECAM1", "CD34", "EGFL7"] and sets[1].match == [("a", ["1"]), ("b", ["2"])]
    assert [s.name for s in MS.parse_gene_set_args(["B=MS4A1,CD79A"])] == ["B"]
    with pytest.raises(UserFixableError):
        MS.combine(sets, MS.parse_gene_set_args(["Endo=X"]))


# ---------------------------------------------------------------- command

def _write_sets(path):
    path.write_text("set\tgene\tmatch\nEndothelial\tPECAM1\tt12-f3:0;seg:1\nEndothelial\tCD34\t\n"
                    "Mesangial\tPDGFRB\tt12-f3:1;seg:0\nMesangial\tINMT\t\n")
    return path


def test_composition_gene_sets_command(toy, env, monkeypatch, run_json):
    mol = fake_molecules(600, genes=GENES, layers={"t12-f3": 3, "seg-cell": 2}, cell_id=30, roi=("g1", "g2"),
                         seed=3, missing=0.1)
    calls = patch_loaders(monkeypatch, molecules=mol)
    sets = _write_sets(env / "sets.tsv")
    out = env / "out" / "glom"
    code, payload = run_json("composition", "-d", str(toy), "--layers", "t12-f3,seg-cell", "--gene-sets", str(sets),
                             "--gene-set", "Podocyte=NPHS1", "-o", str(out))
    assert code == 0, payload
    assert set(calls["molecules"][0]["genes"]) == {"PECAM1", "CD34", "PDGFRB", "INMT", "NPHS1"}
    tab = pd.read_csv(f"{out}.marker-shares.tsv", sep="\t")
    assert set(tab["roi"]) == {MS.POOLED, "g1", "g2"} and set(tab["set"]) == {"Endothelial", "Mesangial", "Podocyte"}
    assert np.allclose(tab.groupby(["set", "layer", "roi"])["fraction"].sum(), 1.0)
    pod = tab[tab["set"] == "Podocyte"]
    assert pod["matching"].isna().all()                  # no match given on the command line
    # hard by default: the pooled K mass is the count of molecules whose K1 is K
    sub = mol[mol["gene"].astype(str).isin(["PECAM1", "CD34"])]
    k0 = sub.loc[sub["t12-f3_K1"] == 0, "count"].sum()
    got = tab[(tab["set"] == "Endothelial") & (tab["layer"] == "t12-f3") & (tab["roi"] == MS.POOLED) & (tab["K"] == 0)]
    assert got["mass"].iloc[0] == k0 and bool(got["matching"].iloc[0])
    res = {(r["set"], r["layer"]): r for r in payload["result"]["marker_shares"]}
    assert np.isclose(res[("Endothelial", "t12-f3")]["match_share"], k0 / sub["count"].sum(), atol=1e-6)
    assert res[("Endothelial", "t12-f3")]["match_share_of_labelled"] is not None   # 10% unlabelled
    prov = json.loads((env / "out" / "glom.marker-shares.provenance.json").read_text())
    assert prov["params"]["hard"] is True


def test_composition_gene_sets_rejects_other_modes(toy, env, monkeypatch, run_json):
    patch_loaders(monkeypatch, molecules=fake_molecules(50, genes=GENES, seed=1))
    sets = _write_sets(env / "sets.tsv")
    code, payload = run_json("composition", "-d", str(toy), "--layers", "t12-f3", "--gene-sets", str(sets),
                             "--top-factors", "3", "-o", str(env / "o"))
    assert code == 4 and "--top-factors" in payload["message"]
    code, payload = run_json("composition", "-d", str(toy), "--layers", "t12-f3", "--gene-set", "X=NOTAGENE",
                             "-o", str(env / "o"))
    assert code == 4 and "unknown gene" in payload["message"]


def test_composition_gene_sets_with_groups_per_gene(toy, env, monkeypatch, run_json):
    mol = fake_molecules(400, genes=GENES, layers={"t12-f3": 3}, seed=5)
    patch_loaders(monkeypatch, molecules=mol)
    groups = env / "groups.tsv"
    groups.write_text("group\tcolor\torder\tbackground\nEndo\t#ff8c00\t1\tfalse\nOther\t#9e9e9e\t2\ttrue\n\n"
                      "layer\tlabel\tgroup\nt12-f3\t0\tEndo\nt12-f3\t*\tOther\n")
    sets = env / "sets.tsv"
    sets.write_text("set\tgene\tmatch\nEndothelial\tPECAM1,CD34\tEndo\n")
    out = env / "g"
    code, payload = run_json("composition", "-d", str(toy), "--layers", "t12-f3", "--gene-sets", str(sets),
                             "--groups", str(groups), "--per", "gene", "-o", str(out))
    assert code == 0, payload
    tab = pd.read_csv(f"{out}.marker-shares.tsv", sep="\t")
    assert set(tab["name"]) == {"Endo", "Other", MS.NO_CALL} and "members" in tab.columns
    pooled = tab[tab["gene"] == MS.POOLED].set_index("name")
    assert bool(pooled.loc["Endo", "matching"]) and not bool(pooled.loc["Other", "matching"])
    assert np.isclose(pooled["fraction"].sum(), 1.0)


def test_help_states_definitions(capsys):
    from cartoagent import cli
    for argv in (["composition", "--help"], ["plot", "marker-shares", "--help"], ["plot", "ceiling", "--help"]):
        with pytest.raises(SystemExit) as e:
            cli.main(argv)
        assert e.value.code == 0
    text = " ".join(capsys.readouterr().out.split())
    assert "'No call' = the count no label receives, so the fractions of a set and layer sum to 1" in text
    assert "share of the labelled molecules when coverage is below 1" in text
    assert "any annotation giving one label per unit (cell or square bin) can reach" in text


# ---------------------------------------------------------------- plot

@pytest.fixture
def shares_table(toy, env, monkeypatch, run_json):
    mol = fake_molecules(800, genes=GENES, layers={"t12-f3": 3, "seg-cell": 2}, cell_id=40,
                         roi=("glom_01", "glom_02", "glom_03"), seed=11, missing=0.15)
    patch_loaders(monkeypatch, molecules=mol)
    sets = _write_sets(env / "sets.tsv")
    out = env / "res" / "glom"
    code, payload = run_json("composition", "-d", str(toy), "--layers", "t12-f3,seg-cell", "--gene-sets", str(sets),
                             "-o", str(out))
    assert code == 0, payload
    return f"{out}.marker-shares.tsv", sets


def test_plot_marker_shares_layers(shares_table, env, run_json):
    tsv, _ = shares_table
    code, payload = run_json("plot", "marker-shares", tsv, "--highlight", "glom_02", "--highlight-label",
                             "ROI in the map")
    assert code == 0, payload
    figs = payload["result"]["figures"]
    assert figs and figs[0]["png"].endswith("glom.marker-shares.png")
    from PIL import Image
    w, h = Image.open(figs[0]["png"]).size
    assert w > 600 and h > 200
    rows = payload["result"]["rows"]
    assert {(r["set"], r["layer"]) for r in rows} == {(s, ly) for s in ("Endothelial", "Mesangial")
                                                     for ly in ("t12-f3", "seg-cell")}


def test_plot_marker_shares_one_layer_match_and_groups(shares_table, env, run_json):
    tsv, _ = shares_table
    other = env / "match.tsv"
    other.write_text("set\tgene\tmatch\nEndothelial\tPECAM1\tt12-f3:0,2\nMesangial\tPDGFRB\tt12-f3:1\n")
    code, payload = run_json("plot", "marker-shares", tsv, "--layers", "t12-f3", "--match", str(other),
                             "-o", str(env / "one"))
    assert code == 0, payload
    assert payload["result"]["rows"][0]["matching_K"] == [0, 2]
    groups = env / "groups.tsv"
    groups.write_text("group\tcolor\nEndo\t#ff8c00\nMes\t#ff4fd8\nOther\t#9e9e9e\n\n"
                      "layer\tlabel\tgroup\n*\t0\tEndo\n*\t1\tMes\n*\t*\tOther\n")
    code, payload = run_json("plot", "marker-shares", tsv, "--groups", str(groups), "--label-mode", "members:name",
                             "--dots", "roi", "-o", str(env / "grp"))
    assert code == 0, payload
    assert (env / "grp.marker-shares.png").exists()
    code, payload = run_json("plot", "marker-shares", tsv, "--dots", "gene", "-o", str(env / "bad"))
    assert code == 4
