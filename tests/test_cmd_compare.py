"""Tests for `cartoagent sankey`, `cartoagent colors` and `cartoagent compare-models`.

Offline tests use synthetic inputs: a molecule table for the Sankey bookkeeping, a tiny local Catalog whose
extracts are pre-placed in the cache (no tool runs) for the sankey / colors export CLI, synthetic crosstab and
compare-models tables for `colors match`, and synthetic model matrices (C.load_model monkeypatched) for
compare-models. Network tests read the public bull2024 IgAN kidney Catalog and the IgAN + non-diseased
Multi-sample dataset on CartoStore (tiny boxes) and skip without access.
"""

import json
import os
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from cartoagent import colors as colmod, compare as C, molecules as M, tools
from cartoagent.commands import colors as CC, compare_models as CMD, sankey as SK
from cartoagent.tsv import read_tsv, write_tsv

BULL = "xenium-human-kidney-igan-bull2024-20260516"
MULTI = "xenium-human-kidney-igan-healthy-multisample-20260717"
BOX = (900, 4000, 1000, 4100)
BBOX = ",".join(str(v) for v in BOX)


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    tools.configure()
    return tmp_path / "cache"


@pytest.fixture
def online(cache):
    if os.environ.get("CARTOAGENT_OFFLINE", "") not in ("", "0"):
        pytest.skip("CARTOAGENT_OFFLINE is set")
    try:
        urllib.request.urlopen("https://cartostore.s3.amazonaws.com/metadb/", timeout=10).close()
    except urllib.error.HTTPError:
        pass                                   # the bucket answers (listing may be refused)
    except OSError as e:
        pytest.skip(f"CartoStore not reachable: {e}")


# ---------------------------------------------------------------- sankey: bookkeeping

def _lay(lid, hard=False):
    return SimpleNamespace(id=lid, hard=hard)


@pytest.fixture()
def table():
    # 4 molecules: a = soft 2 slots, b = hard (molecule 3 missing), c = soft (molecule 2 missing)
    return pd.DataFrame({
        "count": [1.0, 2.0, 1.0, 1.0],
        "a_K1": [0, 1, 0, 1], "a_P1": [0.6, 1.0, 0.5, 0.9], "a_K2": [1, -1, 1, 0], "a_P2": [0.4, 0.0, 0.3, 0.1],
        "a_K3": [-1, -1, -1, -1], "a_P3": [0, 0, 0, 0],
        "b_K1": [0, 1, 1, -1], "b_P1": [1, 1, 1, 0],
        "c_K1": [2, 2, -1, 3], "c_P1": [1.0, 0.5, 0, 1.0], "c_K2": [-1, 3, -1, -1], "c_P2": [0, 0.5, 0, 0],
        "c_K3": [-1, -1, -1, -1], "c_P3": [0, 0, 0, 0]})


def test_sankey_soft_conserves_mass(table):
    res = SK.compute(table, [_lay("a"), _lay("b", hard=True), _lay("c")])
    assert res["total"] == 5.0
    for m in res["nodes"]:
        assert sum(m.values()) == pytest.approx(5.0)                 # one mass scale: every column holds all
    assert res["nodes"][0][0] == pytest.approx(0.6 + 0.625 + 0.1)    # molecule 3: 0.5/0.3 renormalised
    assert res["nodes"][1][SK.UNLABELED_K] == pytest.approx(1.0)
    assert res["coverage"] == pytest.approx([1.0, 0.8, 0.8])
    assert res["all_coverage"] == pytest.approx(0.6)
    for i, f in enumerate(res["flows"]):                              # flows add up to both sides' nodes
        out = pd.Series(f).groupby(level=0).sum()
        inn = pd.Series(f).groupby(level=1).sum()
        for k, v in res["nodes"][i].items():
            assert out.get(k, 0) == pytest.approx(v)
        for k, v in res["nodes"][i + 1].items():
            assert inn.get(k, 0) == pytest.approx(v)
    assert res["flows"][1][(1, 2)] == pytest.approx(1.0)              # molecule 1: count 2 x c P 0.5


def test_sankey_hard_drop_and_lump(table):
    lays = [_lay("a"), _lay("b", hard=True), _lay("c")]
    assert SK.compute(table, lays, hard=True)["nodes"][0] == {0: 2.0, 1: 3.0}
    res = SK.compute(table, lays, drop_unlabeled=True)
    assert res["column_total"] == pytest.approx(3.0) and res["total"] == 5.0
    assert all(SK.UNLABELED_K not in m and sum(m.values()) == pytest.approx(3.0) for m in res["nodes"])
    res = SK.compute(table, lays, min_node=0.45)
    assert SK.OTHER_K in res["nodes"][2] and res["members"][2][2] == SK.OTHER_K
    assert sum(res["nodes"][2].values()) == pytest.approx(5.0)


def test_sankey_order_nodes(table):
    res = SK.compute(table, [_lay("a"), _lay("b", hard=True), _lay("c")])
    o = SK.order_nodes(res, "mass")
    assert o[1][-1] == SK.UNLABELED_K and o[0][0] == 1
    assert SK.order_nodes(res, "groups")[2] == [2, 3, SK.UNLABELED_K]
    assert set(SK.order_nodes(res, "barycenter")[2]) == {2, 3, SK.UNLABELED_K}


# ---------------------------------------------------------------- sankey / colors export: synthetic Catalog

GENES_TSV = ("#x\ty\tgene\tcount\tcell_id\tt12-f4-pixel_K1\tt12-f4-pixel_P1\tt12-f4-pixel_K2\tt12-f4-pixel_P2"
             "\tt12-f4-pixel_K3\tt12-f4-pixel_P3\n"
             "910.5\t4010.5\tA\t1\tc1\t0\t0.9\t1\t0.1\t2\t0\n"
             "911.0\t4011.0\tB\t2\tc1\t1\t0.6\t0\t0.4\t2\t0\n"
             "950.0\t4050.0\tA\t1\tc2\t2\t1.0\t0\t0\t1\t0\n"
             "990.0\t4090.0\tB\t1\tUNASSIGNED\t3\t0.7\t2\t0.3\t1\t0\n")


@pytest.fixture
def synth(tmp_path, cache):
    """A local Catalog with an LDA model (t12-f4) and a cell model (xr); extracts for BOX pre-placed in the cache."""
    from cartoagent.dataset import open_dataset
    d = tmp_path / "synth"
    d.mkdir()
    for f in ("genes_all.pmtiles", "xr-cells.pmtiles", "xr-boundaries.pmtiles"):
        (d / f).write_bytes(b"")
    (d / "xr-rgb.tsv").write_text("Name\tColor_index\tR\tG\tB\n"
                                  + "".join(f"{k}\t{k}\t0.{k + 1}\t0.2\t0.3\n" for k in range(3)))
    (d / "catalog.yaml").write_text(
        "id: synth\nassets:\n  sge:\n    all: genes_all.pmtiles\n  factors:\n"
        "  - id: t12-f4\n    decode_id: t12-f4-pixel\n"
        "  - id: xr\n    cells_id: xr\n    rgb: xr-rgb.tsv\n    pmtiles:\n      cells: xr-cells.pmtiles\n"
        "      boundaries: xr-boundaries.pmtiles\n")
    ds = open_dataset(str(d))
    (reg,) = M.regions(bbox=BOX)
    rdir = cache / "extracts" / M.dataset_key(ds) / M.safe_name(ds.sample) / reg.key
    rdir.mkdir(parents=True)
    (rdir / "genes_all.tsv").write_text(GENES_TSV)
    (rdir / "xr-cells.box60.tsv").write_text("#x\ty\tcell_id\ttopK\n910\t4010\tc1\t2\n950\t4050\tc2\tNA\n")
    for name in ("genes_all", "xr-cells.box60"):
        (rdir / f"{name}.index").write_bytes(b"")
    return d


def test_sankey_cli_synthetic(synth, tmp_path, run_json):
    out = tmp_path / "res" / "s"
    code, js = run_json("sankey", str(synth), "-l", "xr-cell,t12-f4", "--bbox", BBOX, "--titles", "Cells,LDA",
                        "--min-node", "0", "-o", str(out))
    assert code == 0, js
    r = js["result"]
    assert r["layers"] == ["xr-cell", "t12-f4"] and r["mode"] == "soft"
    (roi,) = r["rois"]
    assert roi["roi"] == "bbox" and roi["total"] == 5.0
    assert roi["coverage"] == pytest.approx({"xr-cell": 0.6, "t12-f4": 1.0})
    for suf in ("tsv", "nodes.tsv", "pdf", "png", "html", "json", "provenance.json"):
        assert Path(f"{out}.sankey.{suf}").exists(), suf
    nodes = read_tsv(f"{out}.sankey.nodes.tsv")
    for _, g in nodes.groupby("layer"):                         # one mass scale for all columns
        assert g["mass"].sum() == pytest.approx(5.0) and g["pct"].sum() == pytest.approx(1.0)
    cells = nodes[nodes.layer == "xr-cell"].set_index("K")
    assert cells.at[-1, "label"] == SK.UNLABELED and cells.at[-1, "mass"] == pytest.approx(2.0)
    assert cells.at[2, "mass"] == pytest.approx(3.0)
    flows = read_tsv(f"{out}.sankey.tsv")
    assert list(flows.columns[:10]) == ["roi", "layer_from", "K_from", "label_from", "layer_to", "K_to", "label_to",
                                        "mass", "frac_of_from", "frac_of_to"]
    assert flows["mass"].sum() == pytest.approx(5.0)
    spec = json.loads(Path(f"{out}.sankey.json").read_text())
    assert spec["kind"] == "sankey" and spec["titles"] == ["Cells", "LDA"]
    assert spec["plotly"]["data"][0]["type"] == "sankey"
    html = Path(f"{out}.sankey.html").read_text()
    assert SK.PLOTLY_URL in html and "data:image/png;base64," in html
    prov = json.loads(Path(f"{out}.sankey.provenance.json").read_text())
    assert prov["params"]["layers"] == ["xr-cell", "t12-f4"] and prov["outputs"]

    # --hard --drop-unlabeled --no-html: columns hold only the molecules labeled in every layer
    code, js = run_json("sankey", str(synth), "-l", "t12-f4,xr-cell", "--bbox", BBOX, "--hard",
                        "--drop-unlabeled", "--no-html", "-o", str(tmp_path / "h"))
    assert code == 0, js
    n = read_tsv(tmp_path / "h.sankey.nodes.tsv")
    assert (n["K"] != -1).all() and n.groupby("layer")["mass"].sum().to_numpy() == pytest.approx(3.0)
    assert not (tmp_path / "h.sankey.html").exists()


def test_sankey_cli_colors_and_errors(synth, tmp_path, run_json):
    t = tmp_path / "xr.colors.tsv"
    write_tsv(pd.DataFrame({"K": [2], "hex": ["#ff0000"]}), t)
    code, js = run_json("sankey", str(synth), "-l", "xr-cell,t12-f4", "--bbox", BBOX, "--no-html",
                        "--colors", f"xr-cell:{t}", "-o", str(tmp_path / "c"))
    assert code == 0, js
    n = read_tsv(tmp_path / "c.sankey.nodes.tsv")
    assert n.loc[(n.layer == "xr-cell") & (n.K == 2), "color"].item() == "#ff0000"
    for argv in (["-l", "t12-f4"],                                       # one layer
                 ["-l", "xr-cell,t12-f4", "--titles", "only-one"],      # titles do not match
                 ["-l", "xr-cell,t12-f4", "--colors", f"nolayer:{t}"],  # --colors for a layer not drawn
                 ["-l", "xr-cell,t12-f4", "--order", "groups"]):        # groups order without --groups
        code, js = run_json("sankey", str(synth), "--bbox", BBOX, "-o", str(tmp_path / "x"), *argv)
        assert code == 4, (argv, js)


def test_colors_export_synthetic(synth, tmp_path, run_json):
    code, js = run_json("colors", "export", str(synth), "-l", "xr-cell", "-o", str(tmp_path / "e"))
    assert code == 0, js
    t = read_tsv(tmp_path / "e.colors.tsv")
    assert list(t.columns) == ["layer", "K", "name", "hex"] and set(t.layer) == {"xr-cell"} and len(t) == 3
    back = colmod.read_layer_colors(tmp_path / "e.colors.tsv", layer="xr-cell")   # a --colors LAYER:TSV table
    assert list(back.K) == [0, 1, 2]
    assert (tmp_path / "e.colors.provenance.json").exists()


# ---------------------------------------------------------------- colors match

def test_colors_assign_and_shade():
    S = pd.DataFrame([[0.9, 0.8, 0.1], [0.1, 0.1, 0.05]], index=[0, 1], columns=[10, 11, 12])
    rows = {r["K"]: r for r in CC.assign(S, {0: "#ff0000", 1: "#0000ff"}, min_score=0.3)}
    assert rows[10]["how"] == "matched" and rows[10]["hex"] == "#ff0000"
    assert rows[11]["how"] == "shade" and rows[11]["ref_K"] == 0 and rows[11]["hex"] != "#ff0000"
    assert rows[12]["how"] == "new" and rows[12]["hex"] not in ("#ff0000", "#0000ff", rows[11]["hex"])


def test_colors_new_avoid_reference_palette():
    ref = dict(enumerate(colmod.palette(30)))
    S = pd.DataFrame(0.0, index=list(ref), columns=[100, 101, 102])
    S.loc[0, 100] = 0.9
    rows = {r["K"]: r for r in CC.assign(S, ref, min_score=0.3)}
    assert rows[100]["how"] == "matched"
    for k in (101, 102):
        assert rows[k]["how"] == "new"
        assert min(colmod.distance(rows[k]["hex"], h) for h in ref.values()) >= 30


def _crosstab(tmp_path):
    """Two layer pairs: A (3 labels) x B (2 labels), and A x C."""
    rows = []
    joint_ab = {(0, 0): 90, (1, 0): 10, (1, 1): 50, (2, 1): 40}
    joint_ac = {(0, 0): 30, (2, 0): 70}
    for (lb, J) in (("B", joint_ab), ("C", joint_ac)):
        for (ka, kb), v in J.items():
            rows.append({"roi": "r1", "layer_a": "A", "K_a": ka, "name_a": f"a{ka}", "layer_b": lb, "K_b": kb,
                         "name_b": f"{lb.lower()}{kb}", "joint": float(v)})
    p = tmp_path / "x.crosstab.tsv"
    write_tsv(pd.DataFrame(rows), p)
    ref = tmp_path / "a.colors.tsv"
    write_tsv(pd.DataFrame({"K": [0, 1, 2], "name": ["a0", "a1", "a2"],
                            "hex": ["#e41a1c", "#377eb8", "#4daf4a"]}), ref)
    return p, ref


def test_colors_match_crosstab(tmp_path, run_json):
    ct, ref = _crosstab(tmp_path)
    code, js = run_json("colors", "match", str(ct), "--ref-colors", str(ref), "-o", str(tmp_path / "c"))
    assert code == 3 and set(js["choices"]) == {"A:B", "A:C"}          # two layer pairs: ask
    code, js = run_json("colors", "match", str(ct), "--layer-b", "B", "--ref-colors", str(ref),
                        "--include-ref", "-o", str(tmp_path / "c"))
    assert code == 0, js
    t = read_tsv(tmp_path / "c.colors.tsv")
    assert list(t.columns) == CC.TABLE_COLS and set(t.layer) == {"A", "B"}
    b = t[t.layer == "B"].set_index("K")
    assert b.at[0, "ref_K"] == 0 and b.at[0, "hex"] == "#e41a1c" and b.at[0, "how"] == "matched"
    assert b.at[1, "ref_K"] == 1 and b.at[1, "hex"] == "#377eb8"          # Hungarian: one colour per label
    assert js["result"]["how"] == {"matched": 2}
    assert set(colmod.read_layer_colors(tmp_path / "c.colors.tsv", layer="B").K) == {0, 1}
    # --reverse colours A by B (B colours from the table are absent: --ref-colors gives them)
    refb = tmp_path / "b.colors.tsv"
    write_tsv(pd.DataFrame({"K": [0, 1], "hex": ["#000000", "#ffffff"]}), refb)
    code, js = run_json("colors", "match", str(ct), "--layer-b", "B", "--reverse", "--ref-colors", str(refb),
                        "-o", str(tmp_path / "r"))
    assert code == 0, js
    r = read_tsv(tmp_path / "r.colors.tsv").set_index("K")
    assert set(r.layer) == {"A"} and r.at[0, "ref_K"] == 0 and r.at[2, "ref_K"] == 1
    code, js = run_json("colors", "match", str(ct), "--layer-b", "B", "-o", str(tmp_path / "n"))
    assert code == 4                                                     # no reference colours


# ---------------------------------------------------------------- compare-models

def synthetic(seed=0, n_genes=60):
    """Two models over the same genes: B = A's factors shuffled (+ noise) and one extra factor."""
    rng = np.random.default_rng(seed)
    genes = [f"g{i}" for i in range(n_genes)]
    a = rng.gamma(0.3, 1.0, size=(n_genes, 4))
    perm = [2, 0, 3, 1]
    b = np.column_stack([a[:, perm] + rng.gamma(0.05, 0.1, size=(n_genes, 4)), rng.gamma(0.3, 1.0, n_genes)])
    return pd.DataFrame(a, index=genes, columns=range(4)), pd.DataFrame(b, index=genes, columns=range(5)), perm


def fake_ref(mat, name="dsA", model="t1-f4"):
    ds = SimpleNamespace(name=name, sample=name, is_multi_sample=False, catalog_url=f"/x/{name}",
                         provenance_record=lambda route=None: {"id": name, "catalog": f"/x/{name}", "route": route})
    hexes = colmod.palette(mat.shape[1])
    return C.ModelRef(ds, model, mat, {k: f"{model}-{k}" for k in mat.columns},
                      {k: hexes[k] for k in mat.columns})


@pytest.fixture
def fake_models(monkeypatch):
    a_m, b_m, perm = synthetic()
    refs = {("dsA", "t1-f4"): fake_ref(a_m, "dsA", "t1-f4"), ("dsB", "t1-f5"): fake_ref(b_m, "dsB", "t1-f5")}
    seen = []

    def load_model(dataset, sample, model, need_sample=False, runbook=None, out=None):
        seen.append((dataset, sample, model, need_sample))
        return refs[(dataset, model)]
    monkeypatch.setattr(C, "load_model", load_model)
    return perm, seen


def test_compare_models_cli(fake_models, tmp_path, run_json):
    perm, seen = fake_models
    o = tmp_path / "cmp" / "ab"
    code, js = run_json("compare-models", "--a", "dsA:t1-f4", "--b", "dsB:t1-f5", "--no-plot", "-o", str(o))
    assert code == 0, js
    r = js["result"]
    assert r["n_a"] == 4 and r["n_b"] == 5 and r["n_matched"] == 4
    assert {(m["K_a"], m["K_b"]) for m in r["matched"]} == {(a, j) for j, a in enumerate(perm)}
    pairs = read_tsv(f"{o}.compare-models.tsv")
    assert len(pairs) == 20 and {"similarity", "mutual_best", "color_a", "model_b"} <= set(pairs.columns)
    m = read_tsv(f"{o}.compare-models.matched.tsv")
    assert m.status.tolist().count("unmatched_b") == 1
    prov = json.loads(Path(f"{o}.compare-models.provenance.json").read_text())
    assert prov["notes"]["descriptive"].startswith("similarities are descriptive")
    assert seen[0] == ("dsA", None, "t1-f4", False)
    # --models shorthand needs -d; bare model ids use -d/-s
    code, js = run_json("compare-models", "--models", "t1-f4,t1-f5", "-o", str(o))
    assert code == 4
    code, js = run_json("compare-models", "--a", "t1-f4", "--b", "dsB:t1-f5", "-d", "dsA", "--no-plot",
                        "-o", str(tmp_path / "bare"))
    assert code == 0, js
    # the result feeds `colors match` (similarity; colours from the table's color_a)
    code, js = run_json("colors", "match", f"{o}.compare-models.tsv", "-o", str(tmp_path / "m"))
    assert code == 0, js
    t = read_tsv(tmp_path / "m.colors.tsv")
    assert (t.how == "matched").sum() == 4 and set(t.layer) == {"t1-f5"}


def test_compare_models_heatmap(fake_models, tmp_path, run_json):
    pytest.importorskip("cartoagent.commands.plot")
    o = tmp_path / "hm"
    code, js = run_json("compare-models", "--a", "dsA:t1-f4", "--b", "dsB:t1-f5", "-o", str(o))
    assert code == 0, js
    png = tmp_path / "hm.similarity.png"
    assert png.exists() and png.stat().st_size > 1000 and str(png) in js["result"]["outputs"]


# ---------------------------------------------------------------- real data (network)

@pytest.mark.network
def test_sankey_bull2024(online, tmp_path, run_json):
    """t12-f48 vs the Xenium Ranger cell clusters in a 100 x 100 µm box of the public bull2024 Catalog."""
    out = tmp_path / "bull"
    code, js = run_json("sankey", BULL, "-l", "xeniumranger-cell,t12-f48", "--bbox", BBOX, "--no-html",
                        "-o", str(out))
    assert code == 0, js
    (roi,) = js["result"]["rois"]
    assert roi["n_molecules"] > 1000
    assert roi["coverage"]["t12-f48"] > 0.99 and 0 < roi["coverage"]["xeniumranger-cell"] < 1
    nodes = read_tsv(f"{out}.sankey.nodes.tsv")
    for _, g in nodes.groupby("layer"):
        assert g["mass"].sum() == pytest.approx(roi["total"], rel=1e-6)


@pytest.mark.network
def test_compare_models_bull_vs_multi(online, tmp_path, run_json):
    """The same model id fitted on bull2024 alone and jointly on the Multi-sample dataset (IgAN Sample)."""
    o = tmp_path / "bm"
    code, js = run_json("compare-models", "--a", f"{BULL}:t12-f10", "--b", f"{MULTI}:igan:t12-f10", "--no-plot",
                        "-o", str(o))
    assert code == 0, js
    r = js["result"]
    assert r["n_a"] == 10 and r["n_b"] == 10 and r["genes_used"] > 100
    assert r["median_matched_similarity"] > 0.5


def test_colors_from_lite():
    """The palette, shades, distance and the assignment are cartoagent-lite's match_colors; cartoagent passes scipy's
    one-to-one matching and gets the same rows as lite's numpy matching."""
    mc = colmod._mc
    assert colmod.palette is mc.palette and colmod._extend is mc.extend
    assert colmod.palette(40) == mc.palette(40)
    assert colmod.shade("#ff0000", 2, avoid=["#00ff00"]) == mc.shade("#ff0000", 2, avoid=["#00ff00"])
    from cartoagent.errors import UserFixableError
    with pytest.raises(UserFixableError):
        colmod.shade("nothex", 1)
    rng = np.random.default_rng(2)
    S = pd.DataFrame(rng.random((5, 7)), index=range(5), columns=range(10, 17))
    ref = dict(enumerate(colmod.palette(5)))
    assert CC.assign(S, ref, min_score=0.3) == mc.assign(S, ref, min_score=0.3)
