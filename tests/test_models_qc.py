"""`cartoagent models qc` and cartoagent.modelqc, offline.

Ported tests (PROVENANCE.tsv):
  - carto-ops tests/test_ksuggest.py: agreement (coherence), the synthetic sweep (twins, noise flags, K_low / K_fine),
    suggest and the share rules (now without a profile: the shares are arguments); k_rules (both rules on a table
    of Models) is new
  - carto-ops-custom tests/test_ms_vetting.py: test_ksel_rule_and_calls, test_kcells_mixing_and_step_rule
  - carto-ops-custom data/ksel_validation as tests/fixtures/ksel/: the step rule's calls, its 27-setting sensitivity,
    the split classes and the factor classes of a real run
New: block coherence, HexCompare + CellLabels on a planted SEPARATE / SAME split, and the command end to end on a
toy Catalog with patched loaders.
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from cartoagent import modelqc as MQ, params
from cartoagent.errors import UserFixableError
from helpers.catalogs import write_model_tables
from helpers.frames import patch_loaders

FIX = Path(__file__).parent / "fixtures" / "ksel"
EXAMPLE = Path(__file__).resolve().parents[1] / MQ.EXAMPLE      # the carto-ops starting values (docs/, not the package)
PQ = ("--params", str(EXAMPLE))
S = MQ.settings(params.load([EXAMPLE]))
STEP = (S["min_gain"], S["max_ghost"], S["max_lost"])
P_LAT = 18.0
NX = NY = 48
GENES = [f"g{i:02d}" for i in range(78)] + ["artA", "artB"]


def lattice(nx, ny, p=P_LAT):
    j, i = np.divmod(np.arange(nx * ny), nx)
    return np.column_stack([(i + 0.5 * (j % 2)) * p, j * p * np.sqrt(3) / 2]), i, j


# ================================================================ ksuggest port

def test_agreement():
    xy, _i, _j = lattice(9, 9)
    lab = np.zeros(len(xy), int)
    c = 4 * 9 + 4
    lab[c] = 1                                               # a lone hexagon of another label
    ag = MQ.agreement(lab, MQ.neighbours(xy, 6))
    assert not ag[c] and ag[c - 2] and ag[0]
    nbr2 = np.tile(np.arange(1, 7), (7, 1))                  # row 0's neighbours: rows 1-6, labelled 1 1 1 2 2 2
    for own, agrees in ((2, True), (1, True), (0, False)):   # a 3 / 3 tie counts as agreement
        assert MQ.agreement(np.array([own, 1, 1, 1, 2, 2, 2]), nbr2)[0] == agrees, own


def _programs(rng):
    """(G, 8) betas of 8 programs: 10 region markers shared by two siblings, 4 own markers each."""
    T = np.full((len(GENES), 8), 0.05)
    for p in range(8):
        reg = p // 2
        T[reg * 10:(reg + 1) * 10, p] = 10 * rng.lognormal(0, 0.1, 10)
        T[40 + p * 4:44 + p * 4, p] = 6
    return T


def make_sweep(ks=(2, 4, 8, 16), seeds=(1, 2, 3)):
    """{K: [(lab, B)]} of test_ksuggest's synthetic sweep (in memory) and the factor roles of seed 1 at K = 16."""
    rng = np.random.default_rng(7)
    xy, i, j = lattice(NX, NY)
    region = (i >= NX // 2).astype(int) + 2 * (j >= NY // 2)
    half = ((i % (NX // 2)) >= NX // 4).astype(int)
    prog = region * 2 + half
    T = _programs(rng)
    art_beta = np.full(len(GENES), 0.05)
    art_beta[-2:] = 20.0
    tiny_beta = rng.gamma(0.5, 1.0, len(GENES))
    patch = (i >= 4) & (i < 10) & (j >= 4) & (j < 10)
    tiny_row = int(np.flatnonzero((i == 30) & (j == 30))[0])
    fits, roles16 = {}, None
    for K in ks:
        if K == 2:
            lab0, B0 = region // 2, np.column_stack([T[:, 0:4].sum(1), T[:, 4:8].sum(1)])
        elif K == 4:
            lab0, B0 = region, np.column_stack([T[:, 2 * r:2 * r + 2].sum(1) for r in range(4)])
        else:
            lab0, B0 = prog.copy(), T.copy()
        for s in seeds:
            lab, B, real = lab0.copy(), B0.copy(), B0.shape[1]
            flip = rng.random(len(lab)) < 0.03
            lab[flip] = rng.integers(0, real, int(flip.sum()))
            roles = ["real"] * real
            if K == 16:
                B = np.column_stack([B, art_beta, tiny_beta] + [rng.gamma(0.5, 1.0, len(GENES)) for _ in range(6)])
                lab[patch] = 8
                lab[tiny_row] = 9
                free = np.flatnonzero(~patch & (np.arange(len(lab)) != tiny_row))
                pick = rng.choice(free, 6 * 45, replace=False)
                lab[pick] = 10 + np.arange(len(pick)) % 6
                roles += ["artefact", "tiny"] + ["scattered"] * 6
            perm = rng.permutation(K)
            inv = np.argsort(perm)
            lab = inv[lab]
            B = B[:, perm] * rng.lognormal(0, 0.05, B.shape)
            if K == 16 and s == seeds[0]:
                roles16 = [roles[perm[c]] for c in range(K)]
            fits.setdefault(K, []).append((lab, B))
    return xy, fits, roles16


def sweep_table(xy, fits, art_idx, distinct_max=0.8):
    nbr = MQ.neighbours(xy, 6)
    rows, f16 = [], None
    for k, v in fits.items():
        stats = [MQ.fit_stats(lab, nbr, B, art_idx, S["tiny_share"], S["incoh"], S["art_share"], distinct_max)
                 for lab, B in v]
        if k == 16:
            f16 = stats[0][0]
        aris, fracs = [], []
        for a in range(len(v)):
            for b in range(a + 1, len(v)):
                aris.append(MQ.adjusted_rand(v[a][0], v[b][0]))
                fracs.append(MQ.hungarian_matched(v[a][1], v[b][1], 0.8)[0] / k)
        rows.append(dict(k=k, ari_mean=np.mean(aris), matched_frac=np.mean(fracs),
                         coherence=np.mean([s_[1] for s_ in stats]), max_cos=np.mean([s_[2] for s_ in stats]),
                         twins=np.mean([s_[3] for s_ in stats]),
                         noise=np.mean([sum(r["noise"] for r in s_[0]) for s_ in stats])))
    return pd.DataFrame(rows).set_index("k", drop=False), f16


def test_sweep_twins_noise_and_rules():
    xy, fits, roles = make_sweep()
    art = np.array([GENES.index("artA"), GENES.index("artB")])
    T, f16 = sweep_table(xy, fits, art)
    assert T.loc[[2, 4, 8], "twins"].tolist() == [0, 0, 4]              # the 4 sibling pairs at K = 8
    assert T.loc[8, "max_cos"] > 0.8 and T.loc[2, "max_cos"] < 0.3 and T.loc[4, "max_cos"] < 0.3
    assert T.loc[[2, 4, 8], "noise"].tolist() == [0, 0, 0] and T.loc[16, "noise"] == 8
    assert T.loc[8, "matched_frac"] == 1.0 and T.loc[16, "matched_frac"] < 0.7
    assert T.loc[16, "coherence"] < T.loc[8, "coherence"]
    assert all(T.loc[k, "ari_mean"] > 0.85 for k in (2, 4, 8))
    k_low, why = MQ.suggest(T.reset_index(drop=True), "ari_mean", 0.05, 0.05, 0.25, 0.1)
    k_fine, why_f = MQ.suggest(T.reset_index(drop=True), "matched_frac", 0.1, 0.1, 0.25)
    assert (k_low, k_fine) == (4, 8), (why, why_f)
    assert why[2].startswith("near-duplicate factor pairs 4 > max(1, 0.1 * K 8)") and "noise share > 0.25 from K=16" in why[3]
    # each planted noise layer carries exactly its own flag (seed 1, K = 16)
    want = {"real": (False, False, False), "artefact": (False, False, True), "tiny": (True, True, False),
            "scattered": (False, True, False)}
    for f, role in enumerate(roles):
        got = (f16[f]["tiny"], f16[f]["incoherent"], f16[f]["artefact"])
        assert got == want[role], (f, role, f16[f])
    assert f16[roles.index("artefact")]["artefact_share"] > 0.9
    # relaxed distinctness: the twins no longer block K_low
    T2, _ = sweep_table(xy, fits, art, distinct_max=0.95)
    assert MQ.suggest(T2.reset_index(drop=True), "ari_mean", 0.05, 0.05, 0.25, 0.1)[0] == 8
    # without artefact genes the check is not measured (None, never False) and the coherent patch is not noise
    T3, f3 = sweep_table(xy, fits, np.zeros(0, np.int64))
    assert T3.loc[16, "noise"] == 7
    assert all(r["artefact"] is None and r["artefact_share"] is None for r in f3)
    assert all(r["noise"] == (r["tiny"] or r["incoherent"]) for r in f3)
    assert "near-duplicate factor pairs (cosine >= 0.8) <= max(1, 0.1 * K)" in MQ.rule_text("ari_mean", 0.05, 0.05, 0.25, 0.8, 0.1)


def test_suggest():
    base = dict(ari_mean=0.9, matched_frac=0.9, coherence=0.9, max_cos=0.5, twins=0)
    T = pd.DataFrame([dict(base, k=k, noise=n) for k, n in ((4, 0), (8, 1), (16, 5), (32, 5))])
    k, why = MQ.suggest(T, "ari_mean", 0.05, 0.05, 0.25)
    assert k == 8 and why == ["ok", "ok", "noise share > 0.25 from K=16", "noise share > 0.25 from K=16"]
    T2 = T.assign(noise=0, coherence=[0.95, 0.92, 0.80, 0.70], ari_mean=[0.9, 0.7, 0.9, 0.9])
    k, why = MQ.suggest(T2, "ari_mean", 0.05, 0.05, 0.25)
    assert k == 4 and why[1].startswith("ari_mean 0.700 < 0.850") and why[2].startswith("coherence 0.800 < 0.900")
    T3 = T.assign(noise=0, twins=[2, 2, 4, 8])
    k, why = MQ.suggest(T3, "ari_mean", 0.05, 0.05, 0.25, twin_max_share=0.1)
    assert k is None and all(w.startswith("near-duplicate factor pairs") for w in why)
    T4 = pd.DataFrame([dict(base, k=k, noise=n) for k, n in ((3, 1), (6, 0), (12, 0), (24, 1))])
    k, why = MQ.suggest(T4, "ari_mean", 0.05, 0.05, 0.25)
    assert k == 24 and why == ["ok"] * 4                                # one noise layer never ends the walk
    k, why = MQ.suggest(T4.assign(noise=[1, 2, 0, 1]), "ari_mean", 0.05, 0.05, 0.25)
    assert k == 3 and why[1:] == ["noise share > 0.25 from K=6"] * 3
    T5 = pd.DataFrame([dict(base, k=k, noise=0, twins=1) for k in (4, 6, 8)])
    assert MQ.suggest(T5, "ari_mean", 0.05, 0.05, 0.25, twin_max_share=0.1) == (8, ["ok"] * 3)
    T6 = pd.DataFrame([dict(base, k=20, noise=5, twins=2), dict(base, k=40, noise=10, twins=4)])
    assert MQ.suggest(T6, "ari_mean", 0.05, 0.05, 0.25, 0.1) == (40, ["ok", "ok"])   # boundaries pass (strict >)
    k, why = MQ.suggest(T6.assign(noise=[5, 10.5], twins=[2.5, 4]), "ari_mean", 0.05, 0.05, 0.25, 0.1)
    assert k is None and why[0].startswith("near-duplicate factor pairs 2.5") and why[1] == "noise share > 0.25 from K=40"
    for bad in (float("nan"), float("inf"), -0.1, 1.5):
        with pytest.raises(UserFixableError, match="noise_max_share"):
            MQ.suggest(T, "ari_mean", 0.05, 0.05, bad)
        with pytest.raises(UserFixableError, match="twin_max_share"):
            MQ.suggest(T, "ari_mean", 0.05, 0.05, 0.25, twin_max_share=bad)
    assert MQ.suggest(T.iloc[::-1], "ari_mean", 0.05, 0.05, 0.25)[0] == 8   # judged in K order
    # no stability column (one fit per Model), or a row without a measured value: no stability condition
    assert MQ.suggest(T2.drop(columns="ari_mean"), None, 0.05, 0.05, 0.25)[0] == 8
    k, why = MQ.suggest(T2.assign(ari_mean=[0.9, np.nan, 0.9, 0.9]), "ari_mean", 0.05, 0.05, 0.25)
    assert why[1] == "ok"


def test_share_rules():
    base = dict(ari_mean=0.9, matched_frac=0.9, coherence=0.9, max_cos=0.97)
    T = pd.DataFrame([dict(base, k=k, noise=n, twins=0) for k, n in ((12, 1), (24, 3), (48, 8), (96, 60))])
    k, why = MQ.suggest(T, "ari_mean", 0.05, 0.05, 0.25, 0.1)
    assert k == 48 and why == ["ok", "ok", "ok", "noise share > 0.25 from K=96"]
    assert MQ.suggest(T, "matched_frac", 0.1, 0.1, 0.25)[0] == 48
    assert MQ.suggest(T.assign(noise=0, twins=1), "ari_mean", 0.05, 0.05, 0.25, 0.1) == (96, ["ok"] * 4)
    k, why = MQ.suggest(T.assign(noise=0, twins=[1, 2, 10, 30]), "ari_mean", 0.05, 0.05, 0.25, 0.1)
    assert k == 24 and why[2] == "near-duplicate factor pairs 10 > max(1, 0.1 * K 48)" and why[3].startswith("near-duplicate factor pairs 30")
    assert MQ.suggest(T.assign(noise=0, twins=[1, 2, 10, 30]), "matched_frac", 0.1, 0.1, 0.25)[0] == 96


def test_k_rules_region_and_programs():
    """The region rule (K_low) counts twins and keeps coherence within 0.05; the programs rule (K_fine) has no twin
    rule and a 0.10 tolerance, so it reaches the larger K. Seeds: ARI for the region rule, matched share for the
    programs rule; without seeds neither has a stability condition."""
    s = dict(S)
    T = pd.DataFrame({"model": ["m12", "m24", "m48", "m96"], "k": [12, 24, 48, 96],
                      "coherence": [0.90, 0.88, 0.83, 0.82], "twins": [0, 1, 3, 8], "noise": [0, 1, 2, 30]})
    r = MQ.k_rules(T, s)
    assert r["region"]["pick"] == "m24" and r["programs"]["pick"] == "m48", r
    assert r["region"]["rule"] == MQ.REGION_RULE and r["programs"]["rule"] == MQ.PROGRAMS_RULE
    assert r["region"]["reasons"]["m48"].startswith("coherence 0.830 < 0.850")
    assert r["programs"]["reasons"]["m48"] == "ok"
    assert r["programs"]["reasons"]["m96"] == "noise share > 0.25 from K=96"
    assert "near-duplicate factor pairs" in r["region"]["text"] and "near-duplicate" not in r["programs"]["text"]
    assert "seed" not in r["region"]["text"] and "seed" not in r["programs"]["text"]
    r2 = MQ.k_rules(T.assign(seed_ari=[0.9, 0.9, 0.9, 0.9], seed_matched=[1.0, 0.95, 0.8, 0.8]), s)
    assert r2["programs"]["pick"] == "m24" and r2["programs"]["reasons"]["m48"].startswith("seed_matched 0.800")
    assert r2["region"]["pick"] == "m24"
    r3 = MQ.k_rules(T, dict(s, fine_coh_tol=0.05))
    assert r3["programs"]["pick"] == "m24"


def test_dedup_roi_molecules():
    """Overlapping ROIs extract the same molecules twice; --cells counts each once."""
    _xy, _P, _frames, mol = planted()
    Ks = {"t12-f2": 2, "t12-f4": 4, "t12-f8": 8}
    one = MQ.molecule_labels(mol, list(Ks), 0, 0)
    both = pd.concat([mol.assign(roi="r1"), mol.iloc[: len(mol) // 2].assign(roi="r2")], ignore_index=True)
    two = MQ.molecule_labels(both, list(Ks), 0, 0)
    assert len(two[0]) == len(one[0])
    assert all((np.bincount(two[2][m] + 1) == np.bincount(one[2][m] + 1)).all() for m in Ks)
    same_roi = pd.concat([mol, mol.iloc[:10]], ignore_index=True)      # repeats within one ROI are left alone
    assert len(MQ.dedup_roi_molecules(same_roi)) == len(same_roi)


def test_flag_help_keeps_provenance():
    from cartoagent.commands.models import _h
    assert "checked on one Xenium NSCLC multi-sample dataset" in _h("min_gain", "x")
    assert "six-Sample Xenium dataset" in _h("min_cells", "x")
    assert "No default" in _h("fine_coh_tol", "x") and MQ.EXAMPLE in _h("fine_coh_tol", "x")


# ================================================================ ksel / kcells port

def test_ksel_rule_and_calls():
    """Screen: coverage floor first, then count, then parsimony; control mapping by marker genes; leave-one-out
    floors."""
    summ = [{"model": "a", "K": 96, "informative": 70, "coverage_min_sample": 0.99},
            {"model": "b", "K": 192, "informative": 108, "coverage_min_sample": 0.96},
            {"model": "c", "K": 384, "informative": 134, "coverage_min_sample": 0.90}]
    assert MQ.choose(summ, 0.95, 0.9)[0]["model"] == "b"      # c fails the floor
    assert MQ.choose(summ, 0.85, 0.9)[0]["model"] == "c"      # all pass: most informative
    assert MQ.choose(summ, 0.85, 0.75)[0]["model"] == "b"     # parsimony: 108 >= 0.75 x 134
    assert MQ.choose(summ, 0.995, 0.9)[0]["model"] == "a"     # none pass: best covered
    genes = ["MLANA", "SOX10", "CD3E", "X"]
    M = np.array([[1, 50, 1], [1, 40, 1], [60, 1, 1], [5, 5, 5]], float)
    rows = [{"factor": "9", "control": "negative", "samples": "s1,s2", "lift_genes_checked": "MLANA,SOX10"},
            {"factor": "8", "control": "negative", "samples": "s1", "genes": "CD3E"}]
    ctrl = MQ.map_controls(rows, genes, M, ["s1", "s2"])
    assert [(k, s) for k, _, s, _, _ in ctrl] == [(1, 0), (1, 1), (0, 0)]
    W = np.array([[0.02, 0.01, 0.97], [0.5, 0.004, 0.496]])
    fl, R = MQ.calls(W, ctrl)
    assert np.allclose(fl, [0.02, 0.004])
    assert np.isclose(R[0, 1], 0.01 / 0.02) and np.isclose(R[0, 0], 0.02 / 0.01)   # leave-one-out
    assert R[1, 1] == 1.0                                       # sole negative: unscored
    with pytest.raises(UserFixableError, match="no negative control"):
        MQ.calls(W, [c for c in ctrl if c[2] == 0])
    with pytest.raises(UserFixableError, match="in the model matrix"):
        MQ.map_controls([{"control": "negative", "samples": "s1", "genes": "NOPE"}], genes, M, ["s1"])


def test_screen_calls_duplicates_and_coverage():
    rng = np.random.default_rng(1)
    M = rng.gamma(1, 1, (60, 4))
    for k in range(3):
        M[k * 10:(k + 1) * 10, k] += 50
    M[:, 3] = M[:, 0] * 0.5 + 0.001                             # a smaller copy of factor 0: a duplicate
    C = np.array([[100, 50, 50, 5], [10, 80, 10, 1]], float)
    inf, dup, row = MQ.screen_calls(M, C, S)
    assert dup.tolist() == [False, False, False, True] and inf.tolist() == [True, True, True, False]
    assert row["never_present"] is None                          # presence not measured without controls
    assert np.isclose(row["coverage_min_sample"], min(200 / 205, 100 / 101))
    _inf, _dup, row2 = MQ.screen_calls(M, C, S, npres=np.array([1, 0, 1, 1]))
    assert row2["informative"] == 2 and row2["never_present"] == 1


def test_kcells_mixing_and_step_rule():
    """Per-cell mixing: separate populations ~0, one population split in two ~1. Step rule: each K is judged against
    the last accepted one."""
    rng = np.random.default_rng(0)
    n_cells, per = 400, 8
    cell = np.repeat(np.arange(n_cells), per)
    sep = np.where(cell < 200, 1, 2)
    same = rng.choice([1, 2], size=len(cell))
    m_sep, _ = MQ.mixing(cell, sep, 1, 2)
    m_same, _ = MQ.mixing(cell, same, 1, 2)
    assert m_sep < 0.1 and 0.8 < m_same < 1.2, (m_sep, m_same)
    assert np.isnan(MQ.mixing(cell[:40], same[:40], 1, 2)[0])  # too few molecules: untested
    kcmp = {"steps": [{"step": "a>b", "hi_new_substantial": 4, "lost": 0, "lost_mass": 0.0},
                      {"step": "a>c", "hi_new_substantial": 6, "lost": 0, "lost_mass": 0.0},
                      {"step": "b>c", "hi_new_substantial": 1, "lost": 0, "lost_mass": 0.0}]}

    def sc(s_, p_, m_):
        return {"split_children": {"separate": s_, "partly": p_, "same": m_}, "fates": {"DISSOLVED": 0}}

    kcells = {"summary": [{"model": "a", "worst_sample_tx_on_substantial": 0.99},
                          {"model": "b", "worst_sample_tx_on_substantial": 0.97},
                          {"model": "c", "worst_sample_tx_on_substantial": 0.95}],
              "steps": {"a>b": sc(0, 0, 0), "a>c": sc(4, 1, 3), "b>c": sc(0, 0, 9)}}
    pick, rows = MQ.step_rule(["a", "b", "c"], kcmp, kcells, *STEP)
    assert pick == "c" and [r["step"] for r in rows] == ["a>b", "a>c"]   # b rejected, c judged vs a
    kcells["summary"][2]["worst_sample_tx_on_substantial"] = 0.85         # too many ghosts at c
    assert MQ.step_rule(["a", "b", "c"], kcmp, kcells, *STEP)[0] == "a"
    # the optional gate (off by default, as in ms_ksel): a model that fails it is never accepted; the walk starts at
    # the first that passes
    kcells["summary"][2]["worst_sample_tx_on_substantial"] = 0.95
    pick, rows = MQ.step_rule(["a", "b", "c"], kcmp, kcells, *STEP, screen={"a": "ok", "b": "ok", "c": "noise share"})
    assert pick == "a" and rows[-1]["why_not"].startswith("K rule: noise share")
    pick, rows = MQ.step_rule(["a", "b", "c"], kcmp, kcells, *STEP, screen={"a": "ok", "b": "ok", "c": "x"},
                              screen_name=MQ.PROGRAMS_RULE)
    assert rows[-1]["why_not"].startswith("programs (K_fine) rule: x")
    pick, rows = MQ.step_rule(["a", "b", "c"], kcmp, kcells, *STEP, screen={"a": "coherence", "b": "ok", "c": "ok"})
    assert pick == "b" and [r["step"] for r in rows] == ["b>c"]
    assert MQ.step_rule(["a", "b", "c"], kcmp, kcells, *STEP, screen={"a": "x", "b": "x", "c": "x"}) == (None, [])


# ================================================================ regression: data/ksel_validation

def test_ksel_validation_calls():
    fx = json.loads((FIX / "ksel_calls.json").read_text())
    p = fx["params"]
    pick, rows = MQ.step_rule(fx["models"], fx["kcmp"], fx["kcells"], p["min_gain"], p["max_ghost"], p["max_lost"])
    assert pick == fx["expected"]["chosen"] and rows == fx["expected"]["steps"]
    assert MQ.step_sensitivity(fx["models"], fx["kcmp"], fx["kcells"]) == fx["expected"]["step_sensitivity"]
    sp = pd.read_csv(FIX / "kcells_splits.tsv", sep="\t")
    assert [MQ.mix_class(m, S) for m in sp["mixing"]] == sp["class"].tolist()


def test_ksel_validation_factor_classes():
    """The kcompare classes of a real run, from its rounded table: every disagreement is a value printed on a
    threshold (rounding), none is a logic difference."""
    f = pd.read_csv(FIX / "kcmp_factors.tsv", sep="\t")
    n_bad = 0
    for _m, g in f.groupby("model"):
        others = [c[len("best_r_"):] for c in g.columns if c.startswith("best_r_") and g[c].notna().all()]
        rep = MQ.reproduced({o: g[f"best_r_{o}"].values for o in others},
                            {o: g[f"prof_cos_{o}"].values for o in others},
                            {o: g[f"recon_r_{o}"].values for o in others}, len(g), S)
        c = MQ.factor_classes(g.max_share.values, g.coherence.values, g.eff_genes.values, g.mass.values, rep, S)
        cls = np.where(c["core"], "core", np.where(c["marginal"], "marginal",
                                                   np.where(c["unstable"], "unstable", "ghost")))
        for i in np.flatnonzero(cls != g["class"].values):
            r = g.iloc[i]
            on_bar = (np.isclose(r["coherence"], S["min_coherence"])
                      or any(np.isclose(r[f"best_r_{o}"], S["min_r"]) or np.isclose(r[f"recon_r_{o}"], S["min_recon"])
                             for o in others))
            assert on_bar, r.to_dict()
            n_bad += 1
    assert n_bad <= 5 and len(f) == 168


# ================================================================ hexagons and cells, planted

def test_block_coherence():
    xy, i, j = lattice(40, 40, 10.0)
    smooth = np.column_stack([(i < 20).astype(float), (i >= 20).astype(float)])
    rng = np.random.default_rng(3)
    noise = rng.dirichlet([1, 1], len(xy))
    cs, _ = MQ.block_coherence(xy, smooth, 36.0)
    cn, _ = MQ.block_coherence(xy, noise, 36.0)
    assert (cs > 0.8).all() and (cn < 0.1).all(), (cs, cn)


def planted(n=30, pitch=10.0, seed=0):
    """Hexagons and per-cell molecules of three Models on one lattice. K=2: left (A) / right (B). K=4: A splits into
    top / bottom (SEPARATE cells: A1 / A2), B into B1 / B2 within the same cells (SAME cells; B1 leads in the
    hexagons). K=8: K=4 plus four scattered factors."""
    rng = np.random.default_rng(seed)
    xy, i, j = lattice(n, n, pitch)
    left, top = i < n // 2, j >= n // 2
    N = len(xy)
    P = {}
    p2 = np.where(left[:, None], [0.9, 0.1], [0.1, 0.9]) + rng.uniform(0, 0.02, (N, 2))
    P["t12-f2"] = p2 / p2.sum(1, keepdims=True)
    p4 = np.zeros((N, 4)) + 0.02
    p4[left & top, 0] = 0.9
    p4[left & ~top, 1] = 0.9
    p4[~left, 2], p4[~left, 3] = 0.55, 0.4
    p4 += rng.uniform(0, 0.02, (N, 4))
    P["t12-f4"] = p4 / p4.sum(1, keepdims=True)
    p8 = np.hstack([p4, np.full((N, 4), 0.01)])
    scat = rng.choice(N, 80, replace=False)
    p8[scat, 4 + np.arange(80) % 4] = 2.0
    P["t12-f8"] = p8 / p8.sum(1, keepdims=True)
    frames = {}
    for m, pm in P.items():
        df = pd.DataFrame({"roi": "all", "x": xy[:, 0], "y": xy[:, 1], "topK": pm.argmax(1), "topP": pm.max(1)})
        for k in range(pm.shape[1]):
            df[k] = pm[:, k]
        frames[m] = df
    # cells: one per hexagon, 12 molecules each
    per = 12
    cell = np.repeat(np.arange(N), per)
    lab2 = np.where(left[cell], 0, 1)
    lab4 = np.where(left[cell], np.where(top[cell], 0, 1), rng.choice([2, 3], len(cell)))
    lab8 = lab4.copy()
    noisy = rng.random(len(cell)) < 0.02
    lab8[noisy] = rng.integers(4, 8, int(noisy.sum()))
    mol = pd.DataFrame({"x": xy[cell, 0], "y": xy[cell, 1], "gene": "G000", "count": 1,
                        "cell_id": [f"c{c}" for c in cell], "roi": "all",
                        "t12-f2_K1": lab2, "t12-f4_K1": lab4, "t12-f8_K1": lab8})
    unassigned = mol.iloc[:30].assign(cell_id="UNASSIGNED")
    return xy, P, frames, pd.concat([mol, unassigned], ignore_index=True)


def test_hexcompare_and_cells_planted():
    xy, P, _frames, mol = planted()
    Ks = {"t12-f2": 2, "t12-f4": 4, "t12-f8": 8}
    rng = np.random.default_rng(0)
    B = {m: rng.gamma(1, 1, (40, k)) for m, k in Ks.items()}
    s = dict(S, min_cells=5)
    hc = MQ.HexCompare(list(Ks), Ks, B, 36.0)
    hc.add_sample("all", xy, P)
    hc.finish().classify(s)
    x2 = hc.st["t12-f2"]
    assert (x2["coherence"] > 0.8).all()
    assert (hc.st["t12-f4"]["best_r"]["t12-f2"][:2] > 0.5).all()     # A1, A2 map onto A
    st = hc.step("t12-f2", "t12-f4", s)
    assert st["substantial_lo"] == 2 and st["lost"] == 0
    c, sm, lb = MQ.molecule_labels(mol, list(Ks), 0, 0)
    assert len(c) == len(mol) - 30                                   # UNASSIGNED molecules are not in a cell
    cl = MQ.CellLabels(c, sm, lb, Ks, ["all"])
    cst = cl.model_stats(s)
    step, splits = cl.step("t12-f2", "t12-f4", cst, s)
    assert step["fates"]["SPLIT"] == 2, step
    cls = {(r["parent"], r["child"]): r["class"] for r in splits}
    assert cls[(0, 1)] == "separate" or cls.get((0, 0)) == "separate"
    assert cls.get((1, 3)) == "same" or cls.get((1, 2)) == "same", splits
    assert step["split_children"]["separate"] == 1 and step["split_children"]["same"] == 1
    summ = cl.summary(cst, "t12-f8")
    assert summ["substantial_cells"] == 4 and summ["worst_sample_tx_on_substantial"] > 0.95


def test_align_hexes_refuses_other_grid():
    xy, _i, _j = lattice(10, 10, 10.0)
    f = {"a": (xy, np.ones((len(xy), 2)), np.zeros(len(xy), int)),
         "b": (xy + 5.0, np.ones((len(xy), 2)), np.zeros(len(xy), int))}
    with pytest.raises(UserFixableError, match="same hexagons"):
        MQ.align_hexes(f)
    xyb = np.vstack([xy[::-1], [[999.0, 999.0]]])                    # order and an extra hexagon do not matter
    f["b"] = (xyb, np.arange(len(xyb) * 2).reshape(-1, 2).astype(float), np.arange(len(xyb)))
    xa, Pa, la = MQ.align_hexes(f)
    assert len(xa) == len(xy) and np.allclose(Pa["b"][0], f["b"][1][len(xy) - 1])


# ================================================================ the command

def toy_catalog(folder, models=(("t12-f2", 2), ("t12-f4", 4), ("t12-f8", 8)), extra=()):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    cat = {"id": "toy-kqc", "assets": {"sge": {"all": "genes_all.pmtiles"}, "factors": []}}
    (folder / "catalog.yaml").write_text(yaml.safe_dump(cat, sort_keys=False))
    genes = [f"G{i:03d}" for i in range(40)]
    for m, k in list(models) + list(extra):
        write_model_tables(folder, m, K=k, genes=genes, seed=k)
    return folder


def _patch(monkeypatch, frames, mol):
    def hexes(ds, *args, **kw):
        out = frames[kw["model"]].copy()
        return out
    return patch_loaders(monkeypatch, hexes=hexes, molecules=mol)


def test_models_qc_command(tmp_path, run_json, monkeypatch):
    cat = toy_catalog(tmp_path / "cat")
    _xy, _P, frames, mol = planted()
    calls = _patch(monkeypatch, frames, mol)
    out = tmp_path / "qc" / "toy"
    code, res = run_json("models", "qc", *PQ, str(cat), "-o", str(out))
    assert code == 0, res.get("message")
    r = res["result"]
    assert r["models"] == ["t12-f2", "t12-f4", "t12-f8"] and not calls["molecules"]
    assert r["accepted"]["rule"] == MQ.PROGRAMS_RULE and r["accepted"]["model"] == "t12-f4", r["accepted"]
    assert r["accepted"]["k_rule_picks"] == {MQ.PROGRAMS_RULE: "t12-f4", MQ.REGION_RULE: "t12-f4"}
    for k in ("region", "programs"):
        assert "noise share > 0.25 from K=8" in r["k_rules"][k]["reasons"]["t12-f8"]
    assert MQ.REGION_RULE in r["accepted"]["rule_text"]
    nm = " | ".join(r["not_measured"])
    assert "seed stability: not measured (one fit per Model)" in nm and "artefact check" in nm and "--cells" in nm
    assert r["seed_stability"]["t12-f4"] == MQ.SEED_NOT_MEASURED
    assert r["never_used"] == ["tissue owned (share of hexagons a factor dominates)"]
    gates = {g["key"]: g for g in r["gates"]}
    assert gates["min_gain"]["value"] == 5 and gates["min_gain"]["class"] == "DRAFT"
    assert gates["coherence_neighbours"]["class"] == "CONVENTION"
    M = pd.read_csv(f"{out}.models.tsv", sep="\t")
    assert M["seed_stability"].eq(MQ.SEED_NOT_MEASURED).all()
    assert M["step"].eq("not measured (needs --cells)").all() and M["artefact"].eq("not measured").all()
    assert {"region_rule", "programs_rule"} <= set(M.columns)
    # K=8: four scattered factors plus B2, which never leads a hexagon (tiny); K=4: B2 only, which one layer allows
    assert M.set_index("model").loc["t12-f8", "noise"] == 5 and M.set_index("model").loc["t12-f4", "noise"] == 1
    St = pd.read_csv(f"{out}.steps.tsv", sep="\t")
    assert St["step"].tolist() == ["t12-f2>t12-f4", "t12-f2>t12-f8", "t12-f4>t12-f8"]
    assert St["cells"].eq("not measured (needs --cells)").all()
    F = pd.read_csv(f"{out}.factors.tsv", sep="\t")
    assert len(F) == 14 and {"xk_t12-f4", "best_r_t12-f4", "hex_class", "coherence_6nn"} <= set(F.columns)
    prov = json.loads(Path(f"{out}.models-qc.provenance.json").read_text())
    assert prov["notes"]["suggestion_only"] and prov["notes"]["accepted"]["model"] == "t12-f4"


def test_models_qc_cells_and_seeds(tmp_path, run_json, monkeypatch):
    cat = toy_catalog(tmp_path / "cat", extra=(("t12-f4b", 4),))
    _xy, _P, frames, mol = planted()
    frames["t12-f4b"] = frames["t12-f4"]
    calls = _patch(monkeypatch, frames, mol)
    out = tmp_path / "qc" / "cells"
    code, res = run_json("models", "qc", *PQ, str(cat), "--cells", "--min-cells", "5", "--min-gain", "1",
                         "--seed-groups", "4:t12-f4,t12-f4b", "-o", str(out))
    assert code == 0, res.get("message")
    r = res["result"]
    assert calls["molecules"] and set(calls["molecules"][0]["layers"]) == {"t12-f2", "t12-f4", "t12-f8"}
    assert r["models"] == ["t12-f2", "t12-f4", "t12-f8"] and r["seed_groups"] == {"t12-f4": ["t12-f4", "t12-f4b"]}
    assert r["seed_stability"]["t12-f4"]["ari_mean"] == 1.0
    assert r["accepted"]["rule"] == "step rule" and r["accepted"]["model"] == "t12-f4", r["accepted"]
    steps = {s_["step"]: s_ for s_ in r["step_rule"]["steps"]}
    assert steps["t12-f2>t12-f4"]["accepted"] and steps["t12-f2>t12-f4"]["separate_cell_children"] == 1
    assert steps["t12-f2>t12-f4"]["same_cell_children"] == 1
    # no K-rule gate by default (as in ms_ksel): t12-f8 fails on its own gain; the K rules' verdicts sit beside it
    assert steps["t12-f4>t12-f8"]["why_not"] == "real gain 0 < 1" and r["step_rule"]["gate"] is None
    assert any(x.startswith("t12-f4>t12-f8: rejected") and "programs (K_fine) rule: noise share" in x
               for x in r["accepted"]["reasons"])
    assert len(r["step_rule"]["sensitivity"]) == 27
    M = pd.read_csv(f"{out}.models.tsv", sep="\t").set_index("model")
    assert M.loc["t12-f4b", "role"] == "seed of t12-f4" and M.loc["t12-f4", "step"] == "accepted"
    assert M.loc["t12-f2", "step"].startswith("start") and M.loc["t12-f8", "step"].startswith("rejected: real gain")
    assert M.loc["t12-f8", "programs_rule"].startswith("noise share")
    # --gate-k-rule (opt-in): the programs rule gates the walk
    code, res = run_json("models", "qc", *PQ, str(cat), "--cells", "--min-cells", "5", "--min-gain", "0",
                         "--gate-k-rule", "-o", str(tmp_path / "qc" / "gated"))
    assert code == 0, res.get("message")
    g = {s_["step"]: s_ for s_ in res["result"]["step_rule"]["steps"]}
    assert g["t12-f4>t12-f8"]["why_not"].startswith("programs (K_fine) rule: noise share")
    assert res["result"]["step_rule"]["gate"] == MQ.PROGRAMS_RULE and res["result"]["accepted"]["model"] == "t12-f4"
    sp = pd.read_csv(f"{out}.splits.tsv", sep="\t")
    assert set(sp["class"]) >= {"separate", "same"}
    assert Path(f"{out}.sensitivity.tsv").exists()


def test_models_qc_quick_and_refusals(tmp_path, run_json, monkeypatch):
    cat = toy_catalog(tmp_path / "cat")
    _xy, _P, frames, mol = planted()
    calls = _patch(monkeypatch, frames, mol)
    code, res = run_json("models", "qc", *PQ, str(cat), "--quick", "-o", str(tmp_path / "q" / "toy"))
    assert code == 0, res.get("message")
    r = res["result"]
    assert not calls["hexes"] and r["accepted"]["rule"] == "screen" and r["k_rules"] is None
    assert any("--quick" in n for n in r["not_measured"])
    M = pd.read_csv(tmp_path / "q" / "toy.models.tsv", sep="\t")
    assert M["coherence_6nn"].eq("not measured").all() and M["region_rule"].eq("not measured (--quick)").all()
    assert M["programs_rule"].eq("not measured (--quick)").all()
    code, res = run_json("models", "qc", *PQ, str(cat), "--gate-k-rule", "-o", str(tmp_path / "x"))
    assert code == 4 and "--cells" in res["message"]
    code, res = run_json("models", "qc", *PQ, str(cat), "--quick", "--cells", "-o", str(tmp_path / "x"))
    assert code == 4
    code, res = run_json("models", "qc", *PQ, str(cat), "--artefact", "NOPE", "-o", str(tmp_path / "x"))
    assert code == 4 and "NOPE" in res["message"]
    code, res = run_json("models", "qc", *PQ, str(cat), "--noise-max-share", "1.5", "-o", str(tmp_path / "x"))
    assert code == 4 and "noise_max_share" in res["message"]
    code, res = run_json("models", "qc", *PQ, str(cat), "--seed-groups", "4:t12-f4", "-o", str(tmp_path / "x"))
    assert code == 4
    code, res = run_json("models", "qc", *PQ, str(cat), "--models", "t12-f2", "-o", str(tmp_path / "x"))
    assert code == 4 and "at least two" in res["message"]
    nocell = mol.assign(cell_id="UNASSIGNED")
    patch_loaders(monkeypatch, molecules=nocell)
    code, res = run_json("models", "qc", *PQ, str(cat), "--cells", "-o", str(tmp_path / "x"))
    assert code == 4 and "cell ids" in res["message"]


def test_models_qc_needs_its_thresholds(tmp_path, run_json, monkeypatch):
    """No code defaults for the carto-ops starting values (ADR 0006): exit 4 names every missing key and the example
    file; the example file gives every one, and its values are not in the package."""
    cat = toy_catalog(tmp_path / "cat")
    _xy, _P, frames, mol = planted()
    _patch(monkeypatch, frames, mol)
    code, res = run_json("models", "qc", str(cat), "--quick", "--min-gain", "5", "-o", str(tmp_path / "x"))
    assert code == 4, res
    msg = res["message"]
    assert MQ.EXAMPLE in msg and "models_qc.min_cells (--min-cells)" in msg and "models_qc.mix_same" in msg
    assert "models_qc.min_gain" not in msg
    assert f"{len(MQ.REQUIRED_KEYS) - 1} value(s)" in msg
    ex = yaml.safe_load(EXAMPLE.read_text())["models_qc"]
    assert set(ex) == set(MQ.REQUIRED_KEYS) and all(e["class"] == "DRAFT" for e in ex.values())
    import inspect
    assert inspect.signature(MQ.step_rule).parameters["min_gain"].default is inspect.Parameter.empty


def test_models_qc_params_file_and_widths(tmp_path, run_json, monkeypatch):
    cat = toy_catalog(tmp_path / "cat", extra=(("t18-f4", 4),))
    _xy, _P, frames, mol = planted()
    _patch(monkeypatch, frames, mol)
    code, res = run_json("models", "qc", *PQ, str(cat), "--quick", "-o", str(tmp_path / "x"))
    assert code == 3 and len(res["choices"]) == 2 and "t12-f2,t12-f4,t12-f8" in res["choices"]
    pf = tmp_path / "params.yaml"
    pf.write_text(yaml.safe_dump({"models_qc": {"min_coverage": {"value": 0.5, "class": "TUNED",
                                                                 "source": "a test"}}}))
    code, res = run_json("models", "qc", *PQ, str(cat), "--quick", "--models", "t12-f2,t12-f4,t12-f8", "--params",
                         str(pf), "--min-gain", "7", "-o", str(tmp_path / "y"))
    assert code == 0, res.get("message")
    g = {x["key"]: x for x in res["result"]["gates"]}
    assert g["min_coverage"]["origin"] == "params-file" and g["min_coverage"]["value"] == 0.5
    assert g["min_gain"]["origin"] == "flag" and g["min_gain"]["value"] == 7


def test_models_qc_sample_all_pools(tmp_path, run_json, monkeypatch):
    from helpers.catalogs import make_multi, sample_folders
    root = make_multi(tmp_path / "multi")
    genes = [f"G{i:03d}" for i in range(40)]
    for folder in sample_folders(root).values():
        for m, k in (("t12-f2", 2), ("t12-f4", 4)):
            write_model_tables(folder, m, K=k, genes=genes, seed=k)
    _xy, _P, frames, mol = planted()
    seen = []

    def hexes(ds, *args, **kw):
        seen.append(ds.sample)
        return frames[kw["model"]].copy()
    patch_loaders(monkeypatch, hexes=hexes, molecules=mol)
    out = tmp_path / "qc" / "ms"
    code, res = run_json("models", "qc", *PQ, str(root), "--sample", "all", "--models", "t12-f2,t12-f4", "--cells",
                         "--min-cells", "5", "--min-gain", "1", "-o", str(out))
    assert code == 0, res.get("message")
    r = res["result"]
    assert r["samples"] == ["a", "b"] and r["pooled"] and set(seen) == {"a", "b"}
    assert r["screen"]["coverage_source"] == "pixel pseudobulk per Sample"
    M = pd.read_csv(f"{out}.models.tsv", sep="\t").set_index("model")
    assert set(M["coverage_min_sample_key"]) <= {"a", "b"} and set(M["worst_sample"]) <= {"a", "b"}
    assert r["accepted"]["model"] == "t12-f4"
    # without --sample, a Multi-sample dataset asks which Sample (exit 3)
    code, res = run_json("models", "qc", *PQ, str(root), "--quick", "-o", str(tmp_path / "x"))
    assert code == 3 and res["choices"] == ["a", "b"]
