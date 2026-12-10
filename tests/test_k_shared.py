"""The K rules that cartoagent takes from cartoagent-lite (docs/adr/0022): cartoagent/modelqc.py keeps no copy of
ksuggest's rules, the hexagons every Model has and the nearest neighbours are lite's, and `models qc` reports the
numbers lite's k_report.py reports for the same Models and values. Offline: no network."""
import numpy as np
import pandas as pd
import pytest
from scipy.optimize import linear_sum_assignment
from scipy.spatial import cKDTree

from cartoagent import lite, modelqc as MQ, params
from cartoagent.errors import UserFixableError
from test_models_qc import EXAMPLE, PQ, _patch, lattice, planted, toy_catalog

KS = lite.load("ksuggest")
KR = lite.load("k_report")
NN = lite.load("nearest")
S = MQ.settings(params.load([EXAMPLE]))


def test_one_copy_of_the_rules():
    assert MQ.twin_pairs is KS.twin_pairs and MQ.agreement is KS.agreement and MQ.rule_text is KS.rule_text
    assert MQ.REGION_RULE is KS.REGION_RULE and MQ.PROGRAMS_RULE is KS.PROGRAMS_RULE
    src = open(MQ.__file__).read()
    for gone in ("def unit_cols", "def cosine_matrix", "def check_share", "cKDTree", "linear_sum_assignment",
                 "def agreement", "def rule_text"):
        assert gone not in src, gone
    T = pd.DataFrame({"model": list("abc"), "k": [4, 8, 16], "coherence": [0.9, 0.86, 0.6], "twins": [0, 1, 4],
                      "noise": [0, 0, 9]})
    assert MQ.k_rules(T, S) == KS.k_rules(T, S)
    assert MQ.suggest(T, None, 0.05, 0.05, 0.25, 0.1) == KS.suggest(T, None, 0.05, 0.05, 0.25, 0.1)
    with pytest.raises(UserFixableError, match="noise_max_share"):      # lite's stop is exit 4 here
        MQ.k_rules(T, dict(S, noise_max_share=float("nan")))


def old_twin_pairs(B, distinct_max):
    """modelqc.twin_pairs before the move (345257e): the cosine of the raw beta columns."""
    U = np.asarray(B, np.float64)
    U = U / np.maximum(np.linalg.norm(U, axis=0, keepdims=True), 1e-300)
    C = U.T @ U
    np.fill_diagonal(C, -1.0)
    a, b = np.nonzero(np.triu(C >= distinct_max, 1))
    return float(C.max()) if C.size > 1 else float("nan"), len(a), [(int(i), int(j), float(C[i, j]))
                                                                    for i, j in zip(a, b)]


def old_hungarian_matched(Ba, Bb, cos_min):
    """modelqc.hungarian_matched before the move (345257e)."""
    def unit(B):
        B = np.asarray(B, np.float64)
        return B / np.maximum(np.linalg.norm(B, axis=0, keepdims=True), 1e-300)
    C = unit(Ba).T @ unit(Bb)
    r, c = linear_sum_assignment(-C)
    pairs = [(int(i), int(j), float(C[i, j])) for i, j in zip(r, c)]
    return int(sum(p[2] >= cos_min for p in pairs)), pairs


def test_numbers_are_what_they_were():
    rng = np.random.default_rng(0)
    B = rng.gamma(0.3, 1.0, (60, 9))
    B[:, 5] = B[:, 2] * rng.normal(1, 0.05, 60).clip(0.5)             # a near-duplicate pair
    got, want = MQ.twin_pairs(B, 0.8), old_twin_pairs(B, 0.8)
    assert got[1] == want[1] == 1 and got[0] == pytest.approx(want[0], abs=1e-12)
    assert [p[:2] for p in got[2]] == [p[:2] for p in want[2]]
    assert np.isnan(MQ.twin_pairs(B[:, :1], 0.8)[0]) and np.isnan(old_twin_pairs(B[:, :1], 0.8)[0])
    B2 = B[:, rng.permutation(9)] * rng.lognormal(0, 0.05, B.shape)
    g, w = MQ.hungarian_matched(B, B2, 0.8), old_hungarian_matched(B, B2, 0.8)
    assert g[0] == w[0] and [p[:2] for p in g[1]] == [p[:2] for p in w[1]]
    assert np.allclose([p[2] for p in g[1]], [p[2] for p in w[1]], atol=1e-12)
    a, b = rng.integers(0, 5, 400), rng.integers(0, 4, 400)
    assert MQ.adjusted_rand(a, b) == lite.load("kit").adjusted_rand(a, b)
    # nearest neighbours: the distances scipy finds; where no two hexagons are equally far, the same rows
    xy = rng.random((600, 2)) * 100
    d, i = cKDTree(xy).query(xy, k=7)
    assert (MQ.neighbours(xy, 6) == i[:, 1:]).all() and np.allclose(NN.knn(xy, 6)[1], d[:, 1:])
    with pytest.raises(UserFixableError, match="neighbourhood needs more"):
        MQ.neighbours(xy[:6], 6)
    # no artefact genes: the check did not run, and cartoagent's rows say None
    lab = rng.integers(0, 9, len(xy))
    rows = MQ.fit_stats(lab, MQ.neighbours(xy, 6), B, np.zeros(0, np.int64), 0.001, 0.2, None, 0.8)[0]
    assert all(r["artefact"] is None and r["artefact_share"] is None for r in rows)
    rows = MQ.fit_stats(lab, MQ.neighbours(xy, 6), B, np.array([0, 1]), 0.001, 0.2, 0.5, 0.8)[0]
    assert all(isinstance(r["artefact"], bool) for r in rows)


def test_align_hexes_is_lites():
    xy, _i, _j = lattice(10, 10, 10.0)
    order = np.random.default_rng(1).permutation(len(xy))
    f = {"a": (xy, np.arange(len(xy) * 2.0).reshape(-1, 2), np.arange(len(xy))),
         "b": (xy[order], np.arange(len(xy) * 3.0).reshape(-1, 3)[order], np.arange(len(xy))[order])}
    got, P, lab = MQ.align_hexes(f)
    want, idx = KR.common_hexagons({"a": xy, "b": xy[order]})
    assert np.array_equal(got, want) and np.array_equal(lab["b"], np.arange(len(xy)))
    assert np.array_equal(P["b"], f["b"][1][idx["b"]]) and np.array_equal(P["a"], f["a"][1])


def test_models_qc_reports_what_lite_reports(tmp_path, run_json, monkeypatch):
    """`models qc` on a toy Catalog against lite's report on the same model tables and hexagon labels."""
    from cartoagent.commands import models as CM
    from cartoagent.dataset import open_dataset
    cat = toy_catalog(tmp_path / "cat")
    xy, _P, frames, mol = planted()
    _patch(monkeypatch, frames, mol)
    out = tmp_path / "qc" / "toy"
    code, res = run_json("models", "qc", *PQ, str(cat), "-o", str(out))
    assert code == 0, res.get("message")
    ds = open_dataset(str(cat))
    models = [{"model": m, "B": CM._matrix(ds, m)[1], "lab": frames[m]["topK"].to_numpy()} for m in frames]
    T, F, rules, _s = KR.report(models, xy, {
        "near_empty_share": S["tiny_share"], "incoh": S["incoh"], "neighbours": S["coherence_neighbours"],
        "distinct_max": S["distinct_max"], "noise_max_share": S["noise_max_share"],
        "twin_max_share": S["twin_max_share"], "low_coh_tol": S["low_coh_tol"], "fine_coh_tol": S["fine_coh_tol"]})
    M = pd.read_csv(f"{out}.models.tsv", sep="\t").set_index("model").loc[T["model"]]
    for mine, lites in (("K", "k"), ("tiny", "near_empty"), ("incoherent", "scattered"), ("noise", "noise_layers"),
                        ("twins", "near_duplicate_pairs"), ("region_rule", "region_rule"),
                        ("programs_rule", "programs_rule")):
        assert M[mine].tolist() == T[lites].tolist(), (mine, M[mine].tolist(), T[lites].tolist())
    assert np.allclose(M["coherence_6nn"], T["coherence"], atol=1e-4)
    assert np.allclose(M["max_cos"], T["max_similarity"], atol=1e-4)
    for k in ("region", "programs"):
        assert res["result"]["k_rules"][k]["pick"] == rules[k]["pick"]
        assert res["result"]["k_rules"][k]["text"] == rules[k]["text"]
    Fq = pd.read_csv(f"{out}.factors.tsv", sep="\t")
    assert Fq["tiny"].tolist() == F["near_empty"].tolist() and Fq["incoherent"].tolist() == F["scattered"].tolist()
