"""cartoagent.annotate.context: the spatial additions to the evidence of an Annotation (agent mode).

Offline: a synthetic Catalog (tests/helpers) with an LDA model t12-f6 and one cell model seg, and fake molecule
tables in place of the Catalog's genes PMTiles. The additions stay fenced: removing the block under EXT_HEADING, the
trailing "cartoagent" key of each factor line and the trailer gives cartloader's text exactly.
"""

import json
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml
from shapely.geometry import box

from cartoagent import roi as roimod, tools
from cartoagent.annotate import context as C, evidence as E, scheme as S
from cartoagent.dataset import open_dataset
from cartoagent import layers as laymod
from helpers.catalogs import make_single, model_genes, write_model_tables
from helpers.frames import fake_molecules, patch_loaders

GENES = model_genes(48)
BASE = ["--organism", "human", "--tissue", "kidney"]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    tools.configure()
    return tmp_path


@pytest.fixture
def cat(env):
    """make_single (bbox 0..100 x 0..50 um, 30 molecules in metainfo) with t12-f6 and the cell model seg (4 clusters,
    its cluster pseudobulk and DE): seg is the Sample's only cell model."""
    folder = make_single(env / "data" / "single")
    write_model_tables(folder, "t12-f6", K=6, genes=GENES, seed=1)
    write_model_tables(folder, "seg", K=4, genes=GENES, seed=2)
    return folder


@pytest.fixture
def mols():
    return fake_molecules(n=6000, genes=GENES, layers={"t12-f6": 6, "seg-cell": 4}, cell_id=300,
                          bbox=(0, 0, 100, 50), seed=3)


def _write_roi(path, name, x0, y0, x1, y1):
    roimod.write_roi(path, box(x0, y0, x1, y1), name)
    return path


def _user(path):
    return Path(path).read_text().split("\n\n# USER\n", 1)[1]


def _strip_extensions(user):
    """cartloader's text back: drop the block under EXT_HEADING, the trailing cartoagent key of each factor line and
    the trailer under EXT_RULES_HEADING."""
    i0 = user.index(f"\n\n{S.EXT_HEADING}")
    i1 = user.index("\nCandidate labels")
    user = user[:i0] + user[i1:]
    user = user[:user.index(f"\n\n{S.EXT_RULES_HEADING}")] + "\n"
    lines = []
    for ln in user.split("\n"):
        if ln.startswith("{"):
            d = json.loads(ln)
            d.pop(S.EXT_KEY, None)
            ln = json.dumps(d, ensure_ascii=False)
        lines.append(ln)
    return "\n".join(lines)


# ---------------------------------------------------------------- separable from cartloader's text (ported)

def test_extensions_are_separable(cat, mols, run_json, monkeypatch, tmp_path):
    """With every spatial addition on, removing the fenced parts gives cartloader's text back (batched too); the
    additions never touch cartloader's lines. --no-extensions writes cartloader's text and reads no molecules."""
    roi = _write_roi(tmp_path / "left.geojson", "left", 0, 0, 50, 50)
    calls = patch_loaders(monkeypatch, molecules=mols)
    out = tmp_path / "res" / "on"
    code, js = run_json("annotate", "evidence", str(cat), "-l", "t12-f6", *BASE, "--batch-size", "4",
                        "-r", f"left={roi}", "-o", str(out))
    assert code == 0, js
    assert set(js["result"]["ext_keys"]) >= {"roi", "cell_context", "neighbours"}
    assert len(calls["molecules"]) == 1                       # one extract shared by every addition
    plain = tmp_path / "res" / "off"
    code, js2 = run_json("annotate", "evidence", str(cat), "-l", "t12-f6", *BASE, "--batch-size", "4",
                         "-r", f"left={roi}", "--no-extensions", "-o", str(plain))
    assert code == 0, js2
    assert len(calls["molecules"]) == 1 and js2["result"]["context"] is None
    on, off = js["result"]["batches"], js2["result"]["batches"]
    assert len(on) == len(off) == 2
    for a, b in zip(on, off):
        ua, ub = _user(a["prompt"]), _user(b["prompt"])
        assert ua != ub and _strip_extensions(ua) == ub
        assert Path(a["prompt"]).read_text().split("\n\n# USER\n")[0] == Path(b["prompt"]).read_text().split(
            "\n\n# USER\n")[0]
        assert ua.index(S.EXT_HEADING) > ua.index("- marker_genes:") and ua.index(S.EXT_HEADING) < ua.index(
            "Candidate labels")
        assert '"cartoagent": {"roi": {"left":' in ua
        for key in ("cartoagent.roi", "cartoagent.cell_context", "cartoagent.neighbours"):
            assert f"- {key}:" in ua
        rules = ua[ua.index(S.EXT_RULES_HEADING):]
        assert rules.index("14. Use only genes") < rules.index("16. The cartoagent evidence") < rules.index("Output:")
        assert S.EXT_HEADING not in ub and "cartoagent" not in ub


# ---------------------------------------------------------------- ROI shares

def test_roi_shares_sum_correctly(mols):
    """Two groups that tile the region: per label, the shares inside them sum to 1, the molecule shares too, and
    the enrichment is the share over the group's molecule share."""
    groups = {"left": [roimod.Roi("l", box(0, 0, 50, 50))],
              "right": [roimod.Roi("r1", box(50, 0, 80, 50)), roimod.Roi("r2", box(80, 0, 100, 50))]}
    df = mols.copy()
    df["x"] = np.where(np.isclose(df["x"], 50.0) | np.isclose(df["x"], 80.0), df["x"] + 1e-3, df["x"])
    r = C.roi_context(df, "t12-f6", 6, groups)
    total = r["left"]["share"] + r["right"]["share"]
    assert np.allclose(total, 1.0)
    assert r["left"]["mol_share"] + r["right"]["mol_share"] == pytest.approx(1.0)
    assert np.allclose(r["left"]["enrich"], r["left"]["share"] / r["left"]["mol_share"])
    assert r["right"]["n_rois"] == 2 and r["right"]["area_um2"] == pytest.approx(50 * 50)
    # direct: the left half's mass of label 0 over the label's mass
    sl, mass = C.layer_mass(df, "t12-f6", 6)
    left = df["x"].to_numpy() < 50
    m0 = sum(w[left & (k == 0)].sum() for k, w in sl)
    assert r["left"]["share"][0] == pytest.approx(m0 / mass[0])


def test_rois_region_counts_overlaps_once(cat, mols, run_json, monkeypatch, tmp_path):
    """--context-region rois: the union of the groups; a molecule in two ROIs is counted once."""
    a = _write_roi(tmp_path / "a.geojson", "a", 0, 0, 60, 50)
    b = _write_roi(tmp_path / "b.geojson", "b", 40, 0, 100, 50)

    def loader(ds, rois=None, layers=None, **kw):
        parts = []
        for r in rois:
            inside = roimod.contains_xy(r, mols["x"], mols["y"])
            parts.append(mols[inside].assign(roi=r.name))
        return pd.concat(parts, ignore_index=True)

    calls = patch_loaders(monkeypatch, molecules=loader)
    out = tmp_path / "res" / "rois"
    code, js = run_json("annotate", "evidence", str(cat), "-l", "t12-f6", *BASE, "-r", f"A={a}", "-r", f"B={b}",
                        "--context-region", "rois", "--context-layers", "none", "-o", str(out))
    assert code == 0, js
    assert [r.name for r in calls["molecules"][0]["rois"]] == ["A.a", "B.b"]
    ctx = js["result"]["context"]
    assert ctx["region"] == "rois" and ctx["n_molecules_read"] == len(mols) and ctx["context_layers"] == []
    evi = json.loads(Path(f"{out}.evidence.json").read_text())
    assert "cell_context" not in evi["ext_keys"]
    measured = evi["context"]["roi_groups_measured"]
    assert measured["A"]["molecule_share"] + measured["B"]["molecule_share"] > 1.0   # the groups overlap
    prompt = Path(f"{out}.prompt.md").read_text()
    assert "in the context region" in prompt and "the ROI groups A, B of Sample" in prompt


# ---------------------------------------------------------------- neighbours and attractors

def _hard(points, n_labels=2):
    """A molecule table with one label per molecule (P1 = 1): points = [(x, y, label, count)]."""
    x, y, k, c = map(np.array, zip(*points))
    df = pd.DataFrame({"x": x.astype(float), "y": y.astype(float), "gene": "G000", "count": c.astype(int),
                       "roi": "all", "L_K1": k.astype("int16"), "L_P1": np.ones(len(x), "float32")})
    for i in (2, 3):
        df[f"L_K{i}"] = np.full(len(x), -1, "int16")
        df[f"L_P{i}"] = np.zeros(len(x), "float32")
    return df


def test_neighbourhood_removes_self_pairing():
    # one molecule per square: no molecule has a neighbour, so nothing co-occurs
    alone = _hard([(5, 5, 0, 1), (35, 5, 1, 1), (65, 5, 0, 1)])
    self_share, obs, oe, Mx = C.neighbourhood(alone, "L", 2, 20.0)
    assert np.isnan(self_share).all() and not obs.any() and Mx.shape == (3, 2)
    # a count-3 molecule alone pairs only with its own other units (9 - 3)
    self_share, _, _, _ = C.neighbourhood(_hard([(5, 5, 0, 3), (35, 5, 1, 1)]), "L", 2, 20.0)
    assert self_share[0] == pytest.approx(1.0) and np.isnan(self_share[1])
    # two molecules of label 0 in one square, a count-3 molecule of label 1 alone in another
    df = _hard([(1, 1, 0, 1), (2, 2, 0, 1), (45, 45, 1, 3)])
    self_share, obs, oe, Mx = C.neighbourhood(df, "L", 2, 20.0)
    assert self_share[0] == pytest.approx(1.0)     # M^T M = 4, minus the two self pairs = 2, all with itself
    assert self_share[1] == pytest.approx(1.0)     # 9 - 3: the count's other units only
    # label 0 next to label 1 in one square
    mix = _hard([(1, 1, 0, 1), (2, 2, 1, 1), (3, 3, 0, 1)])
    self_share, obs, oe, _ = C.neighbourhood(mix, "L", 2, 20.0)
    # C = [[4-2, 2], [2, 1-1]]: label 0 pairs with itself twice and with label 1 twice
    assert self_share[0] == pytest.approx(0.5) and self_share[1] == pytest.approx(0.0)
    assert obs[0, 1] == pytest.approx(1.0) and obs[1, 0] == pytest.approx(1.0)


def test_hotspot_neighbours_and_attractor_counts():
    rng = np.random.default_rng(0)
    N = 1000
    P = np.zeros((N, 4))
    P[:, 3] = 0.4                                   # diffuse factor 3 everywhere
    a = rng.random(N) < 0.5
    u = rng.random(a.sum())
    P[a, 0] = 0.6 * u                               # 0 and 1 rise and fall together
    P[a, 1] = 0.5 * u
    P[~a, 2] = 0.6
    P = P / P.sum(axis=1, keepdims=True)
    hot = C.hotspot_neighbours(P, frac=0.05, n_nb=2)
    assert hot[0][0][0] == 1 and hot[1][0][0] == 0 and hot[0][0][1] > 1.5
    assert all(k not in [j for j, _ in nb] for k, nb in hot.items())
    assert hot[2] == []                              # 2 never meets 0 or 1 and dilutes 3: no enriched neighbour
    full = C.hotspot_neighbours(P, frac=0.05, n_nb=2, min_fold=None)   # the earlier analysis: the top n_nb whatever the fold
    assert [j for j, _ in full[2]][0] == 3 and len(full[2]) == 2 and full[2][1][1] == 0.0
    cit = C.attractor_counts(hot, 4)
    assert cit.sum() == sum(len(v) for v in hot.values())
    assert list(cit) == [1, 1, 0, 0]
    assert list(C.attractor_counts({0: [(2, 1.0), (1, 1.0)], 1: [(2, 1.0)], 2: [(0, 1.0)]}, 3)) == [1, 1, 2]
    # an attractor: factor 3 fills the tissue (groups 0/1 and 2) but not the background, so every tissue factor's
    # hotspots are enriched in it; it is cited by all three without forming a structure with any of them
    grp = rng.integers(0, 3, N)                     # 0: factors 0+1, 1: factor 2, 2: background (factor 4 only)
    Q = np.zeros((N, 5))
    v = 0.05 * rng.random(N)
    Q[grp == 0, 0], Q[grp == 0, 1] = 0.4 + v[grp == 0], 0.3
    Q[grp == 1, 2] = 0.7 + v[grp == 1]
    Q[grp < 2, 3] = 0.3
    Q[grp == 2, 4] = 1.0
    Q = Q / Q.sum(axis=1, keepdims=True)
    hq = C.hotspot_neighbours(Q, frac=0.05, n_nb=3)
    cq = C.attractor_counts(hq, 5)
    assert cq[3] == 3 and cq[3] == max(cq) and 3 in [j for j, _ in hq[2]]
    # an empty factor gets no list and is never cited
    P2 = np.c_[P, np.zeros(N)]
    hot2 = C.hotspot_neighbours(P2, 0.05, 3)
    assert 4 not in hot2 and all(4 not in [j for j, _ in nb] for nb in hot2.values())


def test_neighbours_in_the_evidence_and_attractors_tsv(cat, mols, run_json, monkeypatch, tmp_path):
    patch_loaders(monkeypatch, molecules=mols)
    out = tmp_path / "res" / "nb"
    code, js = run_json("annotate", "evidence", str(cat), "-l", "t12-f6", *BASE, "--neighbours", "3",
                        "--hotspot-frac", "0.05", "-o", str(out))
    assert code == 0, js
    assert f"{out}.attractors.tsv" in js["result"]["outputs"]
    att = pd.read_csv(f"{out}.attractors.tsv", sep="\t")
    assert list(att["factor"]) == list(range(6)) and 0 < att["n_cited_hotspots"].sum() <= 6 * 3
    assert att["mass_share"].sum() == pytest.approx(1.0)
    evi = json.loads(Path(f"{out}.evidence.json").read_text())
    nb = evi["ext"]["0"]["neighbours"]
    assert set(nb) == {"self", "squares", "hotspots", "cited_by"}
    assert nb["cited_by"] == f"{att['n_cited_hotspots'][0]} of 5"
    assert nb["hotspots"] == "none" or 1 <= len(re.findall(r"x\d+\.\d \(cited by \d+\)", nb["hotspots"])) <= 3
    lists = {k: len(re.findall(r"cited by", evi["ext"][str(k)]["neighbours"]["hotspots"])) for k in range(6)}
    assert sum(lists.values()) == att["n_cited_hotspots"].sum()
    tsv = pd.read_csv(f"{out}.evidence.tsv", sep="\t")
    assert {"neighbours_self", "neighbours_hotspots", "neighbours_cited_by"} <= set(tsv.columns)
    prov = json.loads(Path(f"{out}.evidence.provenance.json").read_text())
    assert prov["params"]["context"]["neighbours"] == 3 and prov["params"]["context"]["region"] == "sample"


# ---------------------------------------------------------------- cell context

def test_cell_context_tags_are_gene_lists(cat, mols, run_json, monkeypatch, tmp_path):
    """Context labels are shown by their top 3 marker genes (the cell model's own DE), never by their names."""
    patch_loaders(monkeypatch, molecules=mols)
    out = tmp_path / "res" / "cc"
    code, js = run_json("annotate", "evidence", str(cat), "-l", "t12-f6", *BASE, "-o", str(out))
    assert code == 0, js
    assert js["result"]["context"]["context_layers"] == ["seg-cell"]
    evi = json.loads(Path(f"{out}.evidence.json").read_text())
    ds = open_dataset(str(cat))
    names = set(ds.factor_names("seg-cell").values())
    de = S.read_de(cat / "seg-bulk-de.tsv")
    want = {int(k): g[:3] for k, g in S.marker_genes(de).items()}
    for f in map(str, range(6)):
        text = evi["ext"][f]["cell_context"]["seg-cell"]
        assert text.startswith("coverage ")
        tops = re.findall(r"(\d+) \[([^\]]*)\] (\d+)%", text)
        assert 1 <= len(tops) <= 3
        for k, genes, _ in tops:
            assert genes.split() == want[int(k)] and all(g in GENES for g in genes.split())
        assert not any(n in text for n in names if not n.isdigit())
    # the unit function: tags only
    ly, cl = laymod.resolve(ds, "t12-f6"), laymod.resolve(ds, "seg-cell")
    cc = C.cell_context(ds, mols, ly, [cl], 6)
    assert all(re.fullmatch(r"\[(G\d{3}( G\d{3}){0,2}|no marker genes)\]", t)
               for v in cc["seg-cell"].values() for _, t, _, _ in v["top"])


def test_cell_context_layer_without_profiles_uses_the_region(cat, mols, monkeypatch):
    """A context layer without published DE or profiles gets its markers from its pseudobulk in the region."""
    ds = open_dataset(str(cat))
    cl = laymod.resolve(ds, "seg-cell")
    monkeypatch.setattr(E, "profile_sources", lambda ds, ly: (None, None))
    mk = C.label_markers(ds, cl, mols)
    assert mk and all(1 <= len(g) <= 3 and set(g) <= set(GENES) for g in mk.values())


# ---------------------------------------------------------------- decoded markers

def test_decoded_markers(cat, mols, run_json, monkeypatch, tmp_path):
    from cartoagent.commands import markers as mk
    seen = {}

    def fake_dechisq(inputs, out_tsv, **kw):
        seen.update(kw, inputs=[str(i) for i in inputs])
        pb = mk.read_pseudobulk(inputs[0])
        rows = []
        for k in range(6):
            rows.append({"gene": f"G{k:03d}", "factor": k, "Chi2": 500.0, "pval": 0, "FoldChange": 9.0,
                         "gene_total": 10, "log10pval": 50})
            rows.append({"gene": f"XNEW{k}", "factor": k, "Chi2": 400.0, "pval": 0, "FoldChange": 8.0,
                         "gene_total": 10, "log10pval": 40})
            rows.append({"gene": f"XLOW{k}", "factor": k, "Chi2": 300.0, "pval": 0, "FoldChange": 1.2,
                         "gene_total": 10, "log10pval": 30})
        pd.DataFrame(rows).to_csv(out_tsv, sep="\t", index=False)
        assert len(pb.columns) == 6
        return {"main": Path(out_tsv)}

    monkeypatch.setattr(mk, "run_dechisq", fake_dechisq)
    patch_loaders(monkeypatch, molecules=mols)
    out = tmp_path / "res" / "dm"
    code, js = run_json("annotate", "evidence", str(cat), "-l", "t12-f6", *BASE, "--decoded-markers",
                        "--min-fc", "2", "--min-gene-total", "50", "-o", str(out))
    assert code == 0, js
    assert seen["min_fc"] == 2.0 and seen["min_gene_total"] == 50.0 and seen["inputs"] == [
        f"{out}.decoded.pseudobulk.tsv"]
    assert {f"{out}.decoded.pseudobulk.tsv", f"{out}.decoded.dechisq.tsv"} <= set(js["result"]["outputs"])
    evi = json.loads(Path(f"{out}.evidence.json").read_text())
    for k in range(6):
        assert evi["ext"][str(k)]["decoded_markers"] == [f"XNEW{k}"]   # G00k is already a marker; XLOW below --min-fc
    assert "- cartoagent.decoded_markers:" in Path(f"{out}.prompt.md").read_text()


def test_decoded_markers_need_a_region(cat, run_json, tmp_path):
    code, js = run_json("annotate", "evidence", str(cat), "-l", "t12-f6", *BASE, "--decoded-markers",
                        "--context-region", "none", "-o", str(tmp_path / "x"))
    assert code == 3 and js["choices"] == ["sample"]


# ---------------------------------------------------------------- exit-3 guards

def test_molecule_limit_guard(cat, mols, run_json, monkeypatch, tmp_path):
    """The default region extracts the whole Sample only below --molecule-limit; above it, exit 3 with the choices.
    An explicit --context-region is the user's answer."""
    calls = patch_loaders(monkeypatch, molecules=mols)
    roi = _write_roi(tmp_path / "left.geojson", "left", 0, 0, 50, 50)
    out = tmp_path / "res" / "g"
    code, js = run_json("annotate", "evidence", str(cat), "-l", "t12-f6", *BASE, "--molecule-limit", "10",
                        "-o", str(out))
    assert code == 3 and js["choices"] == ["sample", "none"] and "--molecule-limit 10" in js["message"]
    code, js = run_json("annotate", "evidence", str(cat), "-l", "t12-f6", *BASE, "--molecule-limit", "10",
                        "-r", str(roi), "-o", str(out))
    assert code == 3 and js["choices"] == ["sample", "rois", "none"]
    assert not calls["molecules"] and not Path(f"{out}.evidence.json").exists()
    code, js = run_json("annotate", "evidence", str(cat), "-l", "t12-f6", *BASE, "--molecule-limit", "10",
                        "--context-region", "sample", "-o", str(out))
    assert code == 0, js
    assert len(calls["molecules"]) == 1
    code, js = run_json("annotate", "evidence", str(cat), "-l", "t12-f6", *BASE, "--molecule-limit", "10",
                        "--context-region", "none", "-o", str(tmp_path / "res" / "none"))
    assert code == 0 and len(calls["molecules"]) == 1 and js["result"]["context"]["region"] == "none"
    assert S.EXT_HEADING in Path(f"{tmp_path / 'res' / 'none'}.prompt.md").read_text()   # other additions stay
    # a dry run checks the same plan
    code, js = run_json("--dry-run", "annotate", "evidence", str(cat), "-l", "t12-f6", *BASE, "--molecule-limit",
                        "10", "-o", str(out))
    assert code == 3


def test_several_cell_models_exit_3(cat, mols, run_json, monkeypatch, tmp_path):
    write_model_tables(cat, "seg2", K=3, genes=GENES, seed=4)
    p = cat / "catalog.yaml"
    c = yaml.safe_load(p.read_text())
    e = next(f for f in c["assets"]["factors"] if f["id"] == "seg2")
    e.update(decode_id="seg2", cells_id="seg2", pmtiles={"cells": "seg-cells.pmtiles"})
    p.write_text(yaml.safe_dump(c, sort_keys=False))
    patch_loaders(monkeypatch, molecules=mols)
    out = tmp_path / "res" / "two"
    code, js = run_json("annotate", "evidence", str(cat), "-l", "t12-f6", *BASE, "-o", str(out))
    assert code == 3 and js["choices"] == ["seg-cell", "seg2-cell", "none"]
    code, js = run_json("annotate", "evidence", str(cat), "-l", "t12-f6", *BASE, "--context-layers", "seg-cell",
                        "-o", str(out))
    assert code == 0, js
    assert js["result"]["context"]["context_layers"] == ["seg-cell"]


def test_cell_model_flag_picks_the_default_context(cat, mols, run_json, monkeypatch, tmp_path):
    """Several cell models: --cell-model chooses the default context layer (the repo's --cell-model convention)."""
    write_model_tables(cat, "seg2", K=3, genes=GENES, seed=4)
    p = cat / "catalog.yaml"
    c = yaml.safe_load(p.read_text())
    e = next(f for f in c["assets"]["factors"] if f["id"] == "seg2")
    e.update(decode_id="seg2", cells_id="seg2", pmtiles={"cells": "seg-cells.pmtiles"})
    p.write_text(yaml.safe_dump(c, sort_keys=False))
    ds = open_dataset(str(cat))
    with pytest.raises(Exception, match="--cell-model"):
        C.default_context_layers(ds, laymod.resolve(ds, "t12-f6"))
    ds.cell_model = "seg2"
    assert C.default_context_layers(ds, laymod.resolve(ds, "t12-f6")) == ["seg2-cell"]
    patch_loaders(monkeypatch, molecules=mols)
    code, js = run_json("annotate", "evidence", str(cat), "-l", "t12-f6", *BASE, "--cell-model", "seg",
                        "-o", str(tmp_path / "res" / "cm"))
    assert code == 0, js
    assert js["result"]["context"]["context_layers"] == ["seg-cell"]


def test_decoded_markers_follow_the_rank_options(cat, mols, monkeypatch, tmp_path):
    """--primary-rank / --secondary-rank order the decoded markers as they order marker_genes."""
    from cartoagent.commands import markers as mk

    def fake_dechisq(inputs, out_tsv, **kw):
        pd.DataFrame([{"gene": "A", "factor": 0, "Chi2": 9.0, "pval": 0, "FoldChange": 2.0, "log10pval": 1.0},
                      {"gene": "B", "factor": 0, "Chi2": 1.0, "pval": 0, "FoldChange": 9.0, "log10pval": 9.0}]
                     ).to_csv(out_tsv, sep="\t", index=False)
        return {"main": Path(out_tsv)}

    monkeypatch.setattr(mk, "run_dechisq", fake_dechisq)
    ds = open_dataset(str(cat))
    ly = laymod.resolve(ds, "t12-f6")
    out = tmp_path / "dm"
    dm, _ = C.decoded_markers(ds, ly, mols, out, top_n=1)
    assert dm["0"] == ["A", "B"]
    dm, _ = C.decoded_markers(ds, ly, mols, out, top_n=1, primary="log10pval", secondary="Chi2")
    assert dm["0"] == ["B", "A"]
    with pytest.raises(Exception, match="not in DE table"):
        C.decoded_markers(ds, ly, mols, out, primary="nope")


def test_dry_run_lists_the_molecule_extraction(cat, mols, run_json, monkeypatch, tmp_path):
    """A dry run plans the context region's extraction, so its commands are listed; nothing is written."""
    def loader(ds, rois=None, layers=None, **kw):
        tools.run(["echo", "extract-context", ds.sample])
        return mols.iloc[:0]

    patch_loaders(monkeypatch, molecules=loader)
    out = tmp_path / "res" / "dry"
    code, js = run_json("--dry-run", "annotate", "evidence", str(cat), "-l", "t12-f6", *BASE, "-o", str(out))
    assert code == 0, js
    assert any("extract-context" in c for c in js["result"]["commands"])
    assert js["result"]["context"]["region"] == "sample"
    assert not out.parent.exists() or not any(out.parent.iterdir())
    code, js = run_json("--dry-run", "annotate", "evidence", str(cat), "-l", "t12-f6", *BASE,
                        "--context-region", "none", "-o", str(out))
    assert code == 0 and not any("extract-context" in c for c in js["result"]["commands"])


def test_cell_layer_default_context_is_the_factor_model(cat, env):
    ds = open_dataset(str(cat), model="t12-f6")
    ly = laymod.resolve(ds, "seg-cell")
    assert C.default_context_layers(ds, ly) == ["t12-f6"]
    assert C.default_context_layers(ds, laymod.resolve(ds, "t12-f6")) == ["seg-cell"]


def test_library_calls_extract_nothing_unasked():
    assert C.option(None, "context_region") == "none" and C.option({}, "neighbor_um") == 20.0
    assert C.option({"context_region": "auto"}, "context_region") == "auto"
    assert C.ext_roi in E.EXTENSIONS and all(r in E.AGENT_RULES for r in C.AGENT_RULES)
