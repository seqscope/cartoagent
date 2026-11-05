"""`cartoagent da samples` and `plot da` (cartoagent/samplestats.py, commands/da.py, commands/_plot/da.py).

Offline: synthetic Multi-sample Catalogs (tests/helpers) whose per-Sample pixel pseudobulk (`post`) is written with
known Factor shares, and a Sample sheet TSV. The tests of the statistics themselves are those of cartoagent.stats
(perm_ranksum, bh, icc_oneway); here they are only called.
"""

import gzip
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cartoagent import samplestats as SS, stats, tools
from helpers.catalogs import make_multi, model_genes, sample_folders, write_model_tables
from helpers.frames import patch_loaders

GENES = model_genes(12)
MODEL = "t12-f3"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    tools.configure()
    return tmp_path


def write_post(folder, masses, model=MODEL):
    """Overwrite a Sample's pixel pseudobulk so that Factor k holds masses[k] (spread over the genes)."""
    rows = ["Feature\t" + "\t".join(str(k) for k in range(len(masses)))]
    for i, g in enumerate(GENES):
        w = (i + 1) / sum(range(1, len(GENES) + 1))
        rows.append(g + "\t" + "\t".join(f"{m * w:.6f}" for m in masses))
    with gzip.open(Path(folder) / f"{model}-pixel-pseudobulk.tsv.gz", "wt") as fh:
        fh.write("\n".join(rows) + "\n")


def build(env, shares, sheet_rows, name="ms"):
    """A Multi-sample Catalog with one Sample per key of `shares` ({key: [share of K0, K1, K2]}) and a Sample sheet
    (rows: {sample, field...}); returns (catalog folder, sheet path)."""
    keys = tuple(shares)
    folder = make_multi(env / name, samples=keys)
    for k, sd in sample_folders(folder, samples=keys).items():
        write_model_tables(sd, MODEL, K=3, genes=GENES, seed=1)
        write_post(sd, [1e6 * s for s in shares[k]])
    sheet = env / f"{name}.sheet.tsv"
    df = pd.DataFrame(sheet_rows)
    df["basis"] = "test design"
    df.to_csv(sheet, sep="\t", index=False)
    return folder, sheet


def ten_samples(env, name="ms"):
    """5 control + 5 disease Samples, one of each per donor: Factor 0 rises about 3x with disease, Factor 2 is set
    by the donor (unit-consistent), Factor 1 takes the rest."""
    rng = np.random.default_rng(7)
    shares, rows = {}, []
    donor_level = [0.02, 0.05, 0.10, 0.20, 0.30]
    for i in range(5):
        for cond in ("ctrl", "dis"):
            key = f"{cond}{i}"
            f0 = (0.05 if cond == "ctrl" else 0.15) * rng.uniform(0.9, 1.1)
            f2 = donor_level[i] * rng.uniform(0.95, 1.05)
            shares[key] = [f0, 1 - f0 - f2, f2]
            rows.append({"sample": key, "condition": cond, "donor": f"d{i}"})
    return build(env, shares, rows, name)


# ---------------------------------------------------------------- blocks (ported from carto-ops-custom)

def test_condition_shift_blocks():
    """Port of carto-ops-custom tests/test_ms_vetting.py test_condition_shift_blocks: hexagons at x = 0, 10
    (block 0) and 150, 160, 170 (block 1) in 100 µm blocks; a missing posterior counts as 0."""
    pts = [(0, 1.0), (10, 1.0), (150, 0.0), (160, 0.0), (170, 0.5)]
    hx = pd.DataFrame({"x": [float(x) for x, _ in pts], "y": 5.0,
                       0: [p if p else np.nan for _, p in pts], 1: [1 - p if p < 1 else np.nan for _, p in pts]})
    B = SS.block_shares(hx, 2, 100, 1)
    B = B[np.argsort(-B[:, 0])]
    assert B.shape == (2, 2) and abs(B[0, 0] - 1) < 1e-6 and abs(B[1, 0] - 0.5 / 3) < 1e-4
    assert np.allclose(B.sum(1), 1)
    assert SS.block_shares(hx, 2, 100, 3).shape == (1, 2)          # min-hex drops the 2-hex block
    assert SS.block_shares(hx.iloc[:0], 2, 100, 1).shape == (0, 2)


# ---------------------------------------------------------------- library

def test_permutation_reproducible_and_direction():
    W = pd.DataFrame([[0.05, 0.95], [0.06, 0.94], [0.04, 0.96], [0.2, 0.8], [0.25, 0.75], [0.22, 0.78]])
    g = ["A", "A", "A", "B", "B", "B"]
    t1 = SS.abundance_shift(W, g, ["A", "B"], n_perm=500, seed=0)
    t2 = SS.abundance_shift(W, g, ["A", "B"], n_perm=500, seed=0)
    assert t1["p"].tolist() == t2["p"].tolist()                   # same seed, same p
    r0 = t1[t1["K"] == 0].iloc[0]
    assert r0["contrast"] == "A_vs_B" and r0["n_a"] == 3 and r0["n_b"] == 3
    assert r0["log2fc"] > 1 and t1[t1["K"] == 1].iloc[0]["log2fc"] < 0   # > 0 = higher in B
    direct = stats.perm_ranksum([0.05, 0.06, 0.04, 0.2, 0.25, 0.22], ["A"] * 3 + ["B"] * 3, n_perm=500, seed=0,
                                order=("A", "B"))
    assert r0["p"] == direct
    assert np.allclose(t1["q"], stats.bh(t1["p"].to_numpy()))
    assert r0["min_p_design"] == pytest.approx(2 / 20)
    assert set(t1["pattern"]) == {"flat"}                         # 3 vs 3 cannot reach q < 0.05


def test_patterns_three_groups_and_rest():
    W = pd.DataFrame({0: [0.01] * 5 + [0.05] * 5 + [0.20] * 5, 1: [0.30] * 5 + [0.01] * 5 + [0.30] * 5})
    W[2] = 1 - W[0] - W[1]
    g = ["c"] * 5 + ["m"] * 5 + ["s"] * 5
    rng = np.random.default_rng(0)
    W = W * rng.uniform(0.97, 1.03, W.shape)
    t = SS.abundance_shift(W, g, ["c", "m", "s"], n_perm=2000, seed=0)
    assert {"c_vs_m", "c_vs_s", "m_vs_s", "rest_vs_c", "rest_vs_m", "rest_vs_s"} == set(t["contrast"])
    pat = t.drop_duplicates("K").set_index("K")["pattern"]
    assert pat[0] == "up-graded"
    assert pat[1] == "middle-shift"


def test_descriptive_flags_port():
    """miniagent composition_shift.py: flagged = larger share >= min_share and fold >= min_fold (or <= 1/fold)."""
    W = pd.DataFrame([[0.10, 0.01, 0.89], [0.30, 0.012, 0.688]], index=["a", "b"])
    t = SS.abundance_shift(W, ["A", "B"], ["A", "B"], descriptive=True, min_share=0.02, min_fold=2.0)
    f = t.set_index("K")
    assert bool(f.loc[0, "flagged"]) and not bool(f.loc[1, "flagged"]) and not bool(f.loc[2, "flagged"])
    assert f["p"].isna().all() and (f["test"] == "descriptive (no test)").all()
    assert f.loc[0, "log2fc"] == pytest.approx(np.log2((0.30 + 1e-5) / (0.10 + 1e-5)))


def test_icc_on_synthetic_donor_design():
    """4 donors x 2 sections: Factor 0 set by the donor, Factor 1 high in one section only, Factor 2 following a
    composition covariate."""
    units = ["d1", "d1", "d2", "d2", "d3", "d3", "d4", "d4"]
    keys = [f"s{i}" for i in range(8)]
    f0 = np.array([0.01, 0.011, 0.04, 0.042, 0.10, 0.098, 0.25, 0.26])
    f1 = np.array([0.02, 0.021, 0.019, 0.20, 0.022, 0.018, 0.02, 0.021])
    cov = np.array([0.05, 0.25, 0.1, 0.3, 0.08, 0.35, 0.15, 0.2])          # e.g. a white-matter fraction
    f2 = 0.3 * cov * np.array([1.0, 1.02, 0.98, 1.01, 1.0, 0.99, 1.03, 0.97])
    W = pd.DataFrame({0: f0, 1: f1, 2: f2, 3: cov}, index=keys)
    W[4] = 1 - W.sum(axis=1)                    # the rest of the Sample's mass
    assert (W[4] > 0).all()
    cv = SS.covariate_logit(W, [3])
    rep = SS.replicate_table(W, units, covariate=None, n_perm=999, seed=0).set_index("K")
    assert rep.loc[0, "replicate_pattern"] == "unit-consistent" and rep.loc[0, "icc_unit"] > 0.9
    direct = stats.icc_oneway(np.log10(f0 + 1e-5), units, n_perm=999, seed=0)
    assert rep.loc[0, "icc_unit"] == pytest.approx(direct.icc) and rep.loc[0, "p_icc"] == pytest.approx(direct.p)
    assert rep.loc[1, "replicate_pattern"] == "section-specific" and rep.loc[1, "top_sample"] == "s3"
    rc = SS.replicate_table(W, units, covariate=cv, n_perm=999, seed=0).set_index("K")
    assert rc.loc[2, "r_covariate"] > 0.8 and rc.loc[2, "replicate_pattern"] == "composition-driven"
    tiny = W.copy()
    tiny[1] = 1e-5
    assert SS.replicate_table(tiny, units, n_perm=99).set_index("K").loc[1, "replicate_pattern"] == "too rare"


def test_pairs():
    W = pd.DataFrame({0: [0.1, 0.2, 0.1, 0.4]}, index=["a1", "b1", "a2", "b2"])
    pairs = SS.find_pairs(list(W.index), ["A", "B", "A", "B"], ["d1", "d1", "d2", "unknown-x"], ["A", "B"])
    assert pairs == {"d1": ("a1", "b1")}
    pt = SS.paired_folds(W, {"a1": "A", "b1": "B"}, pairs)
    assert pt.iloc[0]["log2fc"] == pytest.approx(np.log2(0.2 / 0.1), abs=1e-3)


# ---------------------------------------------------------------- command

def test_da_samples_end_to_end(env, run_json):
    folder, sheet = ten_samples(env)
    out = env / "res" / "cond"
    code, js = run_json("da", "samples", str(folder), "-l", MODEL, "--group-by", "condition", "--order",
                        "ctrl,dis", "--sample-sheet", str(sheet), "--pair-by", "donor", "--replicates-by", "donor",
                        "--n-perm", "999", "--icc-perm", "499", "-o", str(out))
    assert code == 0, js
    r = js["result"]
    assert r["n_per_group"] == {"ctrl": 5, "dis": 5} and r["layer"] == MODEL
    tab = pd.read_csv(f"{out}.da.tsv", sep="\t")
    f0 = tab[tab["K"] == 0].iloc[0]
    assert f0["contrast"] == "ctrl_vs_dis" and f0["n_a"] == 5 and f0["n_b"] == 5
    assert f0["log2fc"] > 1 and f0["q"] < 0.05 and f0["pattern"] == "up" and f0["name"] == "Manual0"
    assert f0["n_pairs"] == 5 and f0["pair_log2fc_median"] > 1
    assert tab[tab["K"] == 2].iloc[0]["replicate_pattern"] == "unit-consistent"
    sh = pd.read_csv(f"{out}.da.shares.tsv", sep="\t")
    assert len(sh) == 30 and set(sh["group"]) == {"ctrl", "dis"}
    assert np.allclose(sh.groupby("sample")["share_pct"].sum(), 100)
    assert Path(f"{out}.da.pairs.tsv").exists() and Path(f"{out}.da.replicates.tsv").exists()
    prov = json.loads(Path(f"{out}.da.provenance.json").read_text())
    assert prov["params"]["seed"] == 0 and prov["notes"]["direction"].startswith("contrast A_vs_B")
    assert any(g["key"] == "q_max" and g["class"] == "CONVENTION" for g in prov["params"]["gates"])
    # same command, same p (seeded permutations)
    code, _ = run_json("da", "samples", str(folder), "-l", MODEL, "--group-by", "condition", "--sample-sheet",
                       str(sheet), "--n-perm", "999", "-o", str(env / "res" / "again"))
    again = pd.read_csv(env / "res" / "again.da.tsv", sep="\t")
    assert code == 0 and again["p"].tolist() == tab["p"].tolist()
    # the figure
    code, js = run_json("plot", "da", f"{out}.da.tsv", "--top", "2", "--pairs")
    assert code == 0, js
    assert js["result"]["factors"][0] == 0 and js["result"]["contrast"] == "ctrl_vs_dis"
    assert Path(f"{out}.da.png").stat().st_size > 0
    cap = Path(f"{out}.da.caption.md").read_text()
    assert "ctrl (n = 5)" in cap and "higher in dis" in cap


def test_unreplicated_design_refused(env, run_json, monkeypatch):
    folder, sheet = build(env, {"x": [0.1, 0.8, 0.1], "y": [0.3, 0.6, 0.1]},
                          [{"sample": "x", "condition": "ctrl"}, {"sample": "y", "condition": "dis"}], "one")
    base = ["da", "samples", str(folder), "-l", MODEL, "--group-by", "condition", "--sample-sheet", str(sheet),
            "--n-perm", "199"]
    code, js = run_json(*base, "-o", str(env / "r" / "u"))
    assert code == 4 and "unreplicated design" in js["message"] and "--blocks" in js["message"]
    assert not Path(env / "r" / "u.da.tsv").exists()
    code, js = run_json(*base, "--descriptive", "-o", str(env / "r" / "d"))
    assert code == 0 and js["result"]["n_per_group"] == {"ctrl": 1, "dis": 1}
    d = pd.read_csv(env / "r" / "d.da.tsv", sep="\t")
    assert d["test"].iloc[0] == "descriptive (no test)" and d["flagged"].dtype == bool
    # --blocks: a within-section test over hexagon blocks of each Sample
    from helpers.frames import fake_hexes

    def hexes(ds, *a, **kw):
        h = fake_hexes(n=400, K=3, pitch=10.0, seed=1 if ds.sample == "x" else 2)
        if ds.sample == "y":            # Factor 0 doubled in y
            h[0] = h[0] * 2
        return h
    patch_loaders(monkeypatch, hexes=hexes)
    code, js = run_json(*base, "--blocks", "50", "--block-min-hex", "5", "-o", str(env / "r" / "b"))
    assert code == 0, js
    b = pd.read_csv(env / "r" / "b.da.tsv", sep="\t")
    assert b["test"].iloc[0] == "within-section blocks 50um"
    r0 = b[b["K"] == 0].iloc[0]
    assert r0["n_a"] == 1 and r0["n_b"] == 1 and r0["n_blocks_a"] > 5 and r0["block_log2fc"] > 0.5
    assert r0["q"] < 0.05


def test_composition_input_and_errors(env, run_json):
    folder, sheet = ten_samples(env, "c")
    rows = []
    for i in range(5):
        for cond, f0 in (("ctrl", 0.05), ("dis", 0.2)):
            for k, f in enumerate([f0, 0.9 - f0, 0.1]):
                rows.append({"roi": "all", "layer": MODEL, "K": k, "name": str(k), "fraction": f,
                             "coverage": 0.9, "sample": f"{cond}{i}"})
    comp = env / "comp.composition.tsv"
    pd.DataFrame(rows).to_csv(comp, sep="\t", index=False)
    code, js = run_json("da", "samples", str(folder), "-l", MODEL, "--group-by", "condition", "--sample-sheet",
                        str(sheet), "--composition", str(comp), "--n-perm", "499", "-o", str(env / "o" / "c"))
    assert code == 0, js
    sh = pd.read_csv(env / "o" / "c.da.shares.tsv", sep="\t")
    assert sh["coverage"].eq(0.9).all()
    t = pd.read_csv(env / "o" / "c.da.tsv", sep="\t")
    assert t[t["K"] == 0].iloc[0]["log2fc"] == pytest.approx(2.0, abs=1e-3)
    # a field the sheet lacks: exit 3 with the fields every Sample has
    code, js = run_json("da", "samples", str(folder), "-l", MODEL, "--group-by", "tissue", "--sample-sheet",
                        str(sheet), "-o", str(env / "o" / "x"))
    assert code == 3 and set(js["choices"]) == {"condition", "donor"}
    # --order naming an unknown group
    code, js = run_json("da", "samples", str(folder), "-l", MODEL, "--group-by", "condition", "--order",
                        "ctrl,sick", "--sample-sheet", str(sheet), "-o", str(env / "o" / "y"))
    assert code == 4 and "sick" in js["message"]


@pytest.mark.parametrize("argv", [["da", "samples", "--help"], ["plot", "da", "--help"]])
def test_help_renders(argv, capsys):
    from cartoagent import cli
    assert cli.invoke(argv)[0] == 0
    assert "usage" in capsys.readouterr().out


def test_replicates_only_and_single_sample_refused(env, run_json):
    folder, sheet = ten_samples(env, "rep")
    code, js = run_json("da", "samples", str(folder), "-l", MODEL, "--replicates-by", "donor", "--covariate", "1",
                        "--sample-sheet", str(sheet), "--icc-perm", "199", "-o", str(env / "o" / "rep"))
    assert code == 0, js
    assert not Path(env / "o" / "rep.da.tsv").exists()              # no groups: no contrasts
    rep = pd.read_csv(env / "o" / "rep.da.replicates.tsv", sep="\t")
    assert rep["r_covariate"].notna().any() and "pct_ctrl0" in rep.columns
    from helpers.catalogs import make_single
    single = make_single(env / "single")
    code, js = run_json("da", "samples", str(single), "-l", "t12-f3", "--group-by", "x", "-o", str(env / "o" / "s"))
    assert code == 4 and "one Sample" in js["message"]
