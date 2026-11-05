"""cartoagent/stats.py: the Python statistical tests (offline, synthetic inputs).

Ported cases: carto-ops tests/test_catalog.py (hyper_tail), tests/test_home_check.py (poisson_upper, the exact_rare
boundaries, bh), miniagent tests/test_de_cells.py (wilcox, lognorm, seurat_log2fc, eligibility, specificity) and
carto-ops-custom tests/test_roi_story.py (quasi-Poisson dispersion, pooled test). New: cross-checks against scipy,
extreme tails, BH properties, bh_from_log10p = de.bh_fdr, DerSimonian-Laird by hand, ICC on a donor design and
permutation reproducibility.
"""

import itertools
import math
from decimal import Decimal, localcontext

import numpy as np
import pandas as pd
import pytest
from scipy import sparse
from scipy import stats as sps

from cartoagent import stats as S
from cartoagent.errors import UserFixableError


# ---------------------------------------------------------------- multiple testing

def test_bh_known_values_and_nan_refused():
    p = np.array([0.001, 0.01, 0.03, 0.5, 1.0])
    assert np.allclose(S.bh(p), [0.005, 0.025, 0.05, 0.625, 1.0])
    with pytest.raises(ValueError, match="NaN p"):
        S.bh(np.array([0.001, 0.5, np.nan]))
    assert S.bh(np.array([])).shape == (0,)
    assert S.bh(np.array([[0.01, 0.02], [0.5, 0.04]])).shape == (2, 2)


def test_bh_monotone_and_bounded():
    rng = np.random.default_rng(0)
    p = np.r_[rng.uniform(size=300), rng.uniform(0, 1e-4, size=30)]
    q = S.bh(p)
    o = np.argsort(p)
    assert (np.diff(q[o]) >= -1e-15).all()             # q is monotone in p
    assert (q >= p - 1e-15).all() and (q <= 1).all()
    # matches statsmodels-style BH computed independently
    m = len(p)
    want = np.minimum(1, np.minimum.accumulate((np.sort(p) * m / np.arange(1, m + 1))[::-1])[::-1])
    assert np.allclose(np.sort(q), want)


def test_bh_from_log10p_equals_de_bh_fdr():
    from cartoagent.commands.de import bh_fdr
    rng = np.random.default_rng(1)
    for _ in range(20):
        lp = rng.exponential(2.0, size=rng.integers(1, 200))
        lp[rng.uniform(size=len(lp)) < 0.05] = np.nan
        lp[rng.uniform(size=len(lp)) < 0.03] = np.inf
        lp[rng.uniform(size=len(lp)) < 0.02] = -np.inf
        got, want = S.bh_from_log10p(lp), bh_fdr(lp)
        assert np.array_equal(got, want, equal_nan=True)
    assert np.isnan(S.bh_from_log10p(np.array([np.nan, -np.inf]))).all()
    # agrees with bh() on the p scale where p is representable
    lp = rng.exponential(2.0, size=50)
    assert np.allclose(S.bh_from_log10p(lp), S.bh(10.0 ** -lp))
    q = S.bh_from_log10p(np.array([np.inf, 3.0, 1.0]))
    assert q[0] == 0.0 and 0 < q[1] < q[2] <= 1


# ---------------------------------------------------------------- count tails

def test_hypergeom_tail_brute_force():
    for N, K, n in ((8, 3, 4), (9, 4, 5), (7, 0, 3), (6, 6, 2)):          # exact tail = brute force over every draw
        succ = set(range(K))
        draws = list(itertools.combinations(range(N), n))
        for h in range(0, min(K, n) + 1):
            want = sum(len(succ & set(s)) >= h for s in draws) / len(draws)
            p, lp = S.hypergeom_tail(h, N, K, n)
            assert abs(p - want) < 1e-12 and abs(lp - (-math.log10(want))) < 1e-9, (N, K, n, h, p, want)


def test_hypergeom_tail_extreme_and_errors():
    p, lp = S.hypergeom_tail(200, 20000, 200, 200)                    # far below double range: -log10 p stays finite
    want = sum(math.log10(v) for v in range(19801, 20001)) - sum(math.log10(v) for v in range(1, 201))
    assert p == 0.0 and abs(lp - want) < 1e-6 and lp > 400
    assert S.hypergeom_tail(0, 10, 3, 4) == (1.0, 0.0)
    assert S.hypergeom_tail(5, 10, 3, 4) == (0.0, math.inf)
    with pytest.raises(ValueError, match="need"):
        S.hypergeom_tail(1, 5, 6, 2)


def test_hypergeom_tail_matches_scipy():
    for h, N, K, n in ((3, 500, 40, 30), (10, 18000, 120, 300), (1, 100, 1, 1), (7, 2000, 50, 60)):
        p, lp = S.hypergeom_tail(h, N, K, n)
        ref = sps.hypergeom.sf(h - 1, N, K, n)
        assert abs(p / ref - 1) < 1e-9, (h, N, K, n, p, ref)
        assert abs(lp + math.log10(ref)) < 1e-8


def _poisson_upper_ref(n, mu):
    """P(X >= n | Poisson(mu)) in 60-digit decimal arithmetic (an independent check of the scipy-based tail)."""
    with localcontext() as ctx:
        ctx.prec = 60
        m = Decimal(repr(float(mu)))
        t = Decimal(1)
        for k in range(1, n + 1):
            t = t * m / k
        tot, k = Decimal(0), n
        while True:
            tot += t
            k += 1
            t = t * m / k
            if t < tot * Decimal("1e-70"):
                break
        return float(tot / m.exp())


def test_poisson_tail_known_and_decimal():
    known = {(10, 1.0): 1.1142547833872071e-07, (1, 0.5): 1 - np.exp(-0.5), (5, 5.0): 0.5595067149347875,
             (3, 10.0): 0.9972306042844884}
    for (n, mu), want in known.items():
        assert abs(S.poisson_tail(n, mu) / want - 1) < 1e-12, (n, mu)
    for n, mu in [(10, 0.5), (12, 0.27), (20, 3.0), (67, 2.16), (100, 40.0), (50, 49.5), (200, 150.0), (10, 1e-3),
                  (1, 1e-9)]:
        got, ref = S.poisson_tail(n, mu), _poisson_upper_ref(n, mu)
        assert abs(got / ref - 1) < 1e-12, (n, mu, got, ref)
    assert S.poisson_tail(0, 3.0) == 1.0 and S.poisson_tail(-2, 3.0) == 1.0 and S.poisson_tail(4, 0.0) == 0.0
    assert S.poisson_tail(4, -1.0) == 0.0


def test_poisson_tail_exact_rare_boundaries():
    """The exact rare-gene rule (carto-ops exact_rare) at its boundaries: count n, section-rate expectation n / fold,
    admitted when P(X >= n) < 1e-6."""
    assert S.poisson_tail(30, 30 / 4.0) < 1e-6                 # 30 at fold 4: mu 7.5, p 4.9e-10
    assert abs(S.poisson_tail(30, 7.5) / 4.9e-10 - 1) < 0.02
    assert S.poisson_tail(10, 10 / 4.0) > 1e-6                 # 10 at fold 4: mu 2.5, p 2.8e-4
    assert abs(S.poisson_tail(10, 2.5) / 2.8e-4 - 1) < 0.02
    assert S.poisson_tail(12, 12 / 4.5) > 1e-6                 # 12 at fold 4.5: p 2.3e-5
    assert S.poisson_tail(12, 12 / 100.0) < 1e-6
    lo, hi = 0.01, 5.0                                         # mu* with P(X >= 10 | mu*) = 1e-6, by bisection
    for _ in range(200):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if S.poisson_tail(10, mid) < 1e-6 else (lo, mid)
    assert S.poisson_tail(10, lo * (1 - 1e-6)) < 1e-6 < S.poisson_tail(10, hi * (1 + 1e-6))


def test_poisson_tail_vectorised_and_scipy():
    n = np.array([0, 1, 5, 30, 80])
    mu = np.array([2.0, 0.1, 5.0, 3.0, 4.0])
    v = S.poisson_tail(n, mu)
    assert v.shape == (5,) and v[0] == 1.0
    assert all(abs(v[i] - S.poisson_tail(int(n[i]), float(mu[i]))) == 0 for i in range(5))
    for i in range(1, 4):                                      # scipy's sf is accurate here
        assert abs(v[i] / sps.poisson.sf(n[i] - 1, mu[i]) - 1) < 1e-10
    assert 0 < v[4] < 1e-60                                     # extreme tail keeps a positive value
    assert abs(S.poisson_tail(150, 2.0) / _poisson_upper_ref(150, 2.0) - 1) < 1e-10      # p ~ 3e-219


# ---------------------------------------------------------------- single cells

def test_wilcox_matches_scipy_and_ties():
    rng = np.random.default_rng(3)
    A = rng.poisson(0.6, size=(80, 6)).astype(float)
    B = rng.poisson(1.0, size=(50, 6)).astype(float)
    A[:, 5] = 0
    B[:, 5] = 0                                                   # all tied: NaN
    w = S.wilcox_sparse(sparse.csc_matrix(A), sparse.csc_matrix(B))
    for j in range(5):
        r = sps.mannwhitneyu(B[:, j], A[:, j], alternative="two-sided", method="asymptotic", use_continuity=True)
        assert np.isclose(w["p"][j], r.pvalue, rtol=1e-8)
        assert np.isclose(w["auc"][j], r.statistic / (len(A) * len(B)))
        assert np.isclose(w["log10p"][j], -np.log10(r.pvalue), rtol=1e-6)
    assert np.isnan(w["p"][5]) and np.isnan(w["log10p"][5])


def test_wilcox_continuous_nonzero_ties_match_scipy():
    rng = np.random.default_rng(4)
    A = np.round(rng.gamma(1.0, 1.0, size=(60, 3)), 1) * (rng.uniform(size=(60, 3)) < 0.6)
    B = np.round(rng.gamma(1.5, 1.0, size=(40, 3)), 1) * (rng.uniform(size=(40, 3)) < 0.7)
    w = S.wilcox_sparse(sparse.csc_matrix(A), sparse.csc_matrix(B))
    for j in range(3):
        r = sps.mannwhitneyu(B[:, j], A[:, j], alternative="two-sided", method="asymptotic", use_continuity=True)
        assert np.isclose(w["p"][j], r.pvalue, rtol=1e-8)
        assert np.sign(w["z"][j]) == np.sign(np.mean(sps.rankdata(np.r_[A[:, j], B[:, j]])[60:]) - 50.5) or \
            w["z"][j] == 0


def test_wilcox_extreme_log10p_finite():
    A = sparse.csc_matrix(np.zeros((3000, 1)))
    B = sparse.csc_matrix(np.ones((3000, 1)) * 2.0)
    w = S.wilcox_sparse(A, B)
    assert np.isfinite(w["log10p"][0]) and w["log10p"][0] > 300 and w["z"][0] > 0


def test_seurat_log2fc_and_lognorm():
    X = sparse.csr_matrix(np.array([[1, 0], [3, 1], [0, 4]], dtype=float))
    nc = np.array([10.0, 20.0, 40.0])
    L = S.lognorm(X, nc)
    assert np.isclose(L[0, 0], np.log1p(1 / 10 * 1e4))
    a, b = L[:1], L[1:]
    want4 = np.log2(np.mean([3 / 20 * 1e4, 0]) + 1) - np.log2(1 / 10 * 1e4 + 1)
    assert np.isclose(S.seurat_log2fc(a, b, version=4)[0], want4)
    want5 = np.log2((3 / 20 * 1e4 + 0 + 1) / 2) - np.log2((1 / 10 * 1e4 + 1) / 1)
    assert np.isclose(S.seurat_log2fc(a, b)[0], want5)
    want5_1 = np.log2((1 / 20 * 1e4 + 4 / 40 * 1e4 + 1) / 2) - np.log2(1 / 1)
    assert np.isclose(S.seurat_log2fc(a, b)[1], want5_1)
    A = sparse.csr_matrix(np.r_[np.ones((5, 1)), np.zeros((995, 1))])
    Bm = sparse.csr_matrix(np.r_[np.ones((50, 1)), np.zeros((950, 1))])
    assert S.seurat_log2fc(A, Bm)[0] > 2 * S.seurat_log2fc(A, Bm, version=4)[0] > 0
    with pytest.raises(UserFixableError, match="use 5 or 4"):
        S.seurat_log2fc(a, b, version=3)


def test_lognorm_float_order_matches_seurat():
    rng = np.random.default_rng(5)
    C = rng.poisson(1.5, size=(400, 3)).astype(float)
    nc = rng.integers(50, 400, size=400).astype(float)
    L = S.lognorm(sparse.csr_matrix(C), nc).toarray()
    assert np.array_equal(L, np.log1p(C / nc[:, None] * 1e4))           # bitwise


def test_eligibility_and_specificity():
    st = {("A", 0): (10, np.array([20.0, 1.0]), np.array([8.0, 1.0])),
          ("B", 0): (10, np.array([40.0, 2.0]), np.array([9.0, 2.0])),
          ("A", 1): (100, np.array([100.0, 500.0]), np.array([50.0, 90.0])),
          ("B", 1): (100, np.array([100.0, 500.0]), np.array([50.0, 90.0]))}
    t = S.eligibility_table(st, 0, ["g1", "g2"], ["A", "B"], [0, 1], min_pct=0.1, min_count=5, low_spec=0.2)
    assert list(t["pass_primary"]) == [True, False]               # g2: pct 0.2 but count 3 < 5
    assert bool(t["pass_count20"].iat[0]) and not bool(t["pass_count100"].iat[0])
    assert np.isclose(t["spec_A"].iat[0], (20 / 10) / (100 / 100))
    assert np.isclose(t["spec_B"].iat[1], (2 / 10) / (500 / 100))
    assert t["spec_flags"].iat[1] == "low_spec_A,low_spec_B"
    st[("A", 2)] = (0, np.zeros(2), np.zeros(2))
    assert np.isnan(S.specificity(st, "A", 2, [0, 1, 2])).all()


def test_label_stats_add_stats_and_ranks():
    X = sparse.csr_matrix(np.array([[1, 0], [2, 3], [0, 1], [5, 0]], dtype=float))
    labels = np.array([0, 0, 1, 0])
    grp = np.array(["A", "B", "A", "A"])
    st = S.label_stats(X, labels, grp, ["A", "B"], [0, 1])
    n, s, nz = st[("A", 0)]
    assert n == 2 and list(s) == [6, 0] and list(nz) == [2, 0]
    assert st[("B", 1)][0] == 0
    acc = S.add_stats({}, st)
    S.add_stats(acc, st)
    assert acc[("A", 0)][0] == 4 and list(acc[("A", 0)][1]) == [12, 0] and list(st[("A", 0)][1]) == [6, 0]
    t = pd.DataFrame({"factor": [1, 1, 1, 2], "gene": list("abcd"), "log10p": [2.0, 9.0, 5.0, 1.0],
                      "fc": [0.5, -1.0, 2.0, 1.0]})
    r = S.ranks(t, fc_col="fc").set_index("gene")
    assert list(r["rank_p"]) == [3, 1, 2, 1]
    assert r.loc["c", "rank_up"] == 1 and r.loc["a", "rank_up"] == 2 and pd.isna(r.loc["b", "rank_up"])


# ---------------------------------------------------------------- region DE without labels

def test_quasi_poisson_matches_dense():
    """The sparse Pearson X2 used for the block dispersion equals the dense definition."""
    rng = np.random.default_rng(1)
    G = 40
    YA = rng.poisson(rng.gamma(2, 2, size=(30, G)))
    YB = rng.poisson(rng.gamma(2, 2, size=(25, G)))
    t = S.quasi_poisson_block(sparse.csr_matrix(YA.astype(float)), YB.astype(float))
    X2 = np.zeros(G)
    for Y in (YA, YB):
        tot = Y.sum(0)
        E = np.outer(Y.sum(1), tot / tot.sum())
        X2 += np.where(E > 0, (Y - E) ** 2 / np.where(E > 0, E, 1), 0).sum(0)
    phi = np.maximum(1, X2 / (YA.shape[0] + YB.shape[0] - 2))
    assert np.allclose(t["dispersion"].to_numpy(), phi, rtol=1e-6)
    assert t.attrs["n_blocks"] == 55 and t.attrs["total_a"] == YA.sum()
    # quasi_poisson_scale: the same Pearson X2 for one region, n - 1 degrees of freedom
    tot = YA.sum(0)
    E = np.outer(YA.sum(1), tot / tot.sum())
    want = np.maximum(1, ((YA - E) ** 2 / E).sum(0) / (YA.shape[0] - 1))
    assert np.allclose(S.quasi_poisson_scale(YA, YA.sum(1)), want)


def test_pooled_test_null_and_signal():
    """A gene at 4x the raw count while the library is 2x larger: relative fold 2 (log2fc of B over A = -1) with a
    tiny p; the unchanged genes read as relatively higher in B."""
    YA = np.array([[100, 100, 400]] * 10, float)
    YB = np.array([[100, 100, 100]] * 10, float)
    d = S.pooled_binomial(YA.sum(0), YA.sum(), YB.sum(0), YB.sum())
    assert d.loc[2, "p"] < 1e-50 and abs(d.loc[2, "log2fc"] + 1.0) < 0.01
    assert d.loc[0, "log2fc"] > 0
    blk = S.quasi_poisson_block(YA, YB)
    assert np.allclose(blk["log2fc"], d["log2fc"]) and (blk["dispersion"] == 1).all()
    assert blk.loc[2, "z"] < 0 and blk.loc[2, "p"] < 1e-50


def test_pooled_binomial_matches_scipy_binomtest_and_extreme_tail():
    a = np.array([30, 5, 0, 12])
    b = np.array([10, 9, 3, 12])
    NA, NB = 1000.0, 1500.0
    d = S.pooled_binomial(a, NA, b, NB)
    for i in range(4):
        r = sps.binomtest(int(a[i]), int(a[i] + b[i]), NA / (NA + NB))
        # scipy's binomtest sums both tails by likelihood; ours doubles the smaller tail (CartoScope style)
        lo = sps.binom.cdf(a[i], a[i] + b[i], NA / (NA + NB))
        hi = sps.binom.sf(a[i] - 1, a[i] + b[i], NA / (NA + NB))
        assert np.isclose(d.loc[i, "p"], min(1, 2 * min(lo, hi)))
        if r.pvalue < 0.5:                                     # same order of evidence as scipy's test
            assert 0.5 < d.loc[i, "p"] / r.pvalue < 2
        assert np.isclose(d.loc[i, "log10p"], -np.log10(d.loc[i, "p"]), atol=1e-9)
    # extreme tails: p underflows, -log10 p stays finite and matches a log-space sum
    e = S.pooled_binomial(np.array([40000.0, 0.0]), 1e6, np.array([0.0, 40000.0]), 1e6)
    assert (e["p"] == 0).all() and np.isfinite(e["log10p"]).all() and (e["log10p"] > 300).all()
    want = -(np.log(2) + 40000 * np.log(0.5)) / np.log(10)                 # P(X >= n) = 0.5^n
    assert np.allclose(e["log10p"], want, rtol=1e-9)


def test_quasi_poisson_block_null_is_calibrated():
    """Clustered null counts: the pooled test is inflated, the block test is not."""
    rng = np.random.default_rng(7)
    G, nb = 300, 40
    rate = rng.gamma(2.0, 5.0, size=G)
    def region():
        lam = rate[None, :] * rng.gamma(0.5, 2.0, size=(nb, G))           # over-dispersed blocks, same mean
        return rng.poisson(lam).astype(float)
    A, B = region(), region()
    blk = S.quasi_poisson_block(A, B)
    pool = S.pooled_binomial(A.sum(0), A.sum(), B.sum(0), B.sum())
    assert (blk["p"] < 0.05).mean() < 0.12
    assert (pool["p"] < 0.05).mean() > 0.5
    assert np.isfinite(S.quasi_poisson_block(np.array([[5000.0, 1]] * 30), np.array([[1.0, 5000]] * 30))
                       ["log10p"]).all()


# ---------------------------------------------------------------- sample-level abundance

def test_perm_ranksum_reproducible_and_separation():
    rng = np.random.default_rng(0)
    v = np.r_[rng.normal(0, 1, 6), rng.normal(3, 1, 6)]
    g = ["ctrl"] * 6 + ["dis"] * 6
    p1 = S.perm_ranksum(v, g, n_perm=4000, seed=3)
    assert p1 == S.perm_ranksum(v, g, n_perm=4000, seed=3)
    assert p1 < 0.01
    exact = sps.mannwhitneyu(v[:6], v[6:], alternative="two-sided", method="exact").pvalue
    assert abs(p1 - exact) < 0.01
    # a shared generator advances: two draws in a row give the same p as two seeded Generators in sequence
    gen = np.random.default_rng(9)
    pa, pb = S.perm_ranksum(v, g, 500, gen), S.perm_ranksum(v, g, 500, gen)
    gen2 = np.random.default_rng(9)
    assert (pa, pb) == (S.perm_ranksum(v, g, 500, gen2), S.perm_ranksum(v, g, 500, gen2))
    assert S.perm_ranksum([1.0, 2.0], ["a", "b"], n_perm=200) == 1.0          # 1 vs 1: never significant
    assert S.perm_ranksum(np.zeros(8), [0] * 4 + [1] * 4, n_perm=100) == 1.0
    assert abs(S.perm_ranksum(v, g, 2000, seed=1) - S.perm_ranksum(v, g, 2000, seed=1, order=["dis", "ctrl"])) < 0.01
    with pytest.raises(ValueError, match="two groups"):
        S.perm_ranksum([1, 2, 3], ["a", "b", "c"])


def test_perm_ranksum_same_draws_as_source():
    """The source's ranksum_p: permute the ranks, sum the first n_a; the same seed gives the same p."""
    v = np.array([0.1, 0.4, 0.4, 0.2, 0.9, 0.7, 0.4, 0.8])
    g = np.array([0, 0, 0, 0, 1, 1, 1, 1])
    rng = np.random.default_rng(20260929)
    x = np.r_[v[g == 0], v[g == 1]]
    r = sps.rankdata(x)
    obs, mu = r[:4].sum(), 4 * 9 / 2
    perm = np.array([rng.permutation(r)[:4].sum() for _ in range(3000)])
    want = ((np.abs(perm - mu) >= abs(obs - mu) - 1e-9).sum() + 1) / 3001
    assert S.perm_ranksum(v, g, n_perm=3000, seed=20260929) == want


def _icc_source(y, g):
    """ms_replicates.py icc, verbatim logic."""
    groups = sorted(set(g))
    k, n, m = len(groups), len(y), np.mean(y)
    ns = np.array([sum(1 for x in g if x == u) for u in groups])
    means = np.array([np.mean([v for v, x in zip(y, g) if x == u]) for u in groups])
    ssb = float(np.sum(ns * (means - m) ** 2))
    ssw = float(sum((v - means[groups.index(x)]) ** 2 for v, x in zip(y, g)))
    msb, msw = ssb / (k - 1), ssw / (n - k)
    n0 = (n - np.sum(ns ** 2) / n) / (k - 1)
    den = msb + (n0 - 1) * msw
    return (msb - msw) / den if den > 0 else 0.0


def test_icc_synthetic_donor_design():
    rng = np.random.default_rng(2)
    donors = np.repeat(["d1", "d2", "d3", "d4", "d5"], [3, 2, 4, 3, 2])
    effect = dict(zip(["d1", "d2", "d3", "d4", "d5"], [-2.0, -1.0, 0.0, 1.0, 2.0]))
    y = np.array([effect[d] for d in donors]) + rng.normal(0, 0.3, len(donors))
    r = S.icc_oneway(y, donors, n_perm=2000, seed=0)
    assert np.isclose(r.icc, _icc_source(list(y), list(donors)), rtol=1e-12)
    assert r.icc > 0.9 and r.p < 0.01 and np.isnan(r.r_covariate)
    assert r[:2] == S.icc_oneway(y, donors, n_perm=2000, seed=0)[:2]         # reproducible under a seed
    noise = rng.normal(0, 1, len(donors))
    rn = S.icc_oneway(noise, donors, n_perm=2000, seed=0)
    assert np.isclose(rn.icc, _icc_source(list(noise), list(donors)), rtol=1e-12) and rn.p > 0.05
    # the source's p: the same permutations (rng.permutation(n) per draw, one stream from the seed)
    rng0 = np.random.default_rng(0)
    perms = [rng0.permutation(len(donors)) for _ in range(300)]
    null = [_icc_source(list(noise), [donors[j] for j in pm]) for pm in perms]
    want = (1 + sum(1 for x in null if x >= rn.icc - 1e-12)) / 301
    assert S.icc_oneway(noise, donors, n_perm=300, seed=0).p == want
    assert np.isnan(S.icc_oneway([1.0, 2.0, 3.0], ["a", "b", "c"]).icc)        # no replicate


def test_icc_covariate_residuals():
    rng = np.random.default_rng(4)
    donors = np.repeat(list("abcdef"), 3)
    cov = rng.normal(0, 1, len(donors))
    y = 2.0 * cov + rng.normal(0, 0.05, len(donors))                        # composition-driven, no donor effect
    r = S.icc_oneway(y, donors, n_perm=500, seed=0, covariate=cov)
    assert r.r_covariate > 0.95
    resid = y - np.polyval(np.polyfit(cov, y, 1), cov)
    assert np.isclose(r.icc, _icc_source(list(resid), list(donors)), rtol=1e-10)


# ---------------------------------------------------------------- gradients

def test_poisson_trend_score_recovers_slope_and_null():
    rng = np.random.default_rng(11)
    n = 4000
    x = rng.uniform(0, 3, n)
    t = rng.integers(50, 150, n).astype(float)
    base = 0.01
    up = rng.poisson(base * t * np.exp(0.4 * (x - 1.5)))
    flat = rng.poisson(base * t)
    od = rng.poisson(base * t * rng.gamma(0.5, 2.0, n))                       # over-dispersed null
    r = S.poisson_trend_score(np.c_[up, flat, od], t, x)
    assert abs(r.loc[0, "beta"] - 0.4) < 0.08 and r.loc[0, "log10p"] > 10
    assert abs(r.loc[1, "z"]) < 3.5 and r.loc[1, "phi"] < 1.2
    assert r.loc[2, "phi"] > 1.5
    plain = S.poisson_trend_score(np.c_[up, flat, od], t, x, quasi_poisson_scale=False)
    assert (plain["phi"] == 1).all() and plain.loc[2, "se"] < r.loc[2, "se"]
    assert np.allclose(r["phi"], S.quasi_poisson_scale(np.c_[up, flat, od], t))
    s = S.poisson_trend_score(sparse.csr_matrix(np.c_[up, flat, od].astype(float)), t, x)
    assert np.allclose(s.to_numpy(), r.to_numpy(), equal_nan=True)
    few = S.poisson_trend_score(np.r_[1, 0, 2, 0], np.ones(4), np.arange(4.0), min_count=20)
    assert np.isnan(few.loc[0, "z"]) and few.loc[0, "total"] == 3


def test_poisson_trend_score_matches_glm_score():
    """beta = U / V: U and V of the Poisson log-linear model with offset, evaluated at beta = 0."""
    rng = np.random.default_rng(12)
    x = rng.normal(size=200)
    t = rng.uniform(10, 50, 200)
    y = rng.poisson(0.2 * t * np.exp(0.3 * x))
    r = S.poisson_trend_score(y, t, x, quasi_poisson_scale=False, min_count=0)
    rate = y.sum() / t.sum()
    mu = rate * t
    U = (x * (y - mu)).sum()
    xbar = (x * mu).sum() / mu.sum()
    V = (mu * (x - xbar) ** 2).sum()
    assert np.isclose(r.loc[0, "beta"], U / V) and np.isclose(r.loc[0, "se"], 1 / np.sqrt(V))
    assert np.isclose(r.loc[0, "p"], 2 * sps.norm.sf(abs(U / np.sqrt(V))))


def test_dersimonian_laird_hand_computation():
    b = np.array([0.30, 0.10, 0.55, -0.05])
    se = np.array([0.10, 0.15, 0.12, 0.20])
    w = 1 / se ** 2
    bf = (w * b).sum() / w.sum()
    Q = (w * (b - bf) ** 2).sum()
    C = w.sum() - (w ** 2).sum() / w.sum()
    tau2 = max(0.0, (Q - 3) / C)
    wr = 1 / (se ** 2 + tau2)
    est, sr = (wr * b).sum() / wr.sum(), np.sqrt(1 / wr.sum())
    r = S.dersimonian_laird(b, se)
    assert tau2 > 0
    assert np.allclose([r.estimate, r.se, r.tau2], [est, sr, tau2], rtol=1e-12)
    assert np.isclose(r.p, 2 * sps.norm.sf(abs(est / sr)))
    e, s_, t2, p = r                                                       # unpacks as (estimate, se, tau2, p)
    assert e == r.estimate and p == r.p
    assert np.allclose(S.fixed_effect(b, se), (bf, np.sqrt(1 / w.sum())))
    Qh, I2 = S.heterogeneity(b, se)
    assert np.isclose(Qh, Q) and np.isclose(I2, (Q - 3) / Q)
    # homogeneous estimates: tau2 = 0 and DL = fixed effect
    h = S.dersimonian_laird([0.2, 0.2, 0.2], [0.1, 0.2, 0.3])
    assert h.tau2 == 0 and np.isclose(h.estimate, 0.2) and np.isclose(h.se, S.fixed_effect([0.2] * 3,
                                                                                            [0.1, 0.2, 0.3])[1])
    one = S.dersimonian_laird([0.5], [0.25])
    assert one.estimate == 0.5 and one.se == 0.25 and one.tau2 == 0 and np.isclose(one.p, 2 * sps.norm.sf(2.0))
    with pytest.raises(ValueError):
        S.dersimonian_laird([0.1, 0.2], [0.1, 0.0])
    with pytest.raises(ValueError):
        S.dersimonian_laird([], [])


def test_every_function_documents_source_and_upstream():
    import inspect
    for name, fn in inspect.getmembers(S, inspect.isfunction):
        if name.startswith("_") or fn.__module__ != S.__name__:
            continue
        doc = fn.__doc__ or ""
        assert "Source:" in doc and "Upstream:" in doc, name
        assert name in S.__doc__, name
