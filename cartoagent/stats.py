"""The statistical tests cartoagent implements in Python itself: the one place for them.

Statistical tests come from punkst whenever punkst can do them (docs/adr/0002-four-tools-punkst-first.md). The tests
below are ones punkst does not offer today. They live here, in pure functions with no CLI, file or network access,
so each can be checked on its own and proposed to the punkst developers; a test moves upstream when punkst gains the
equivalent, and its callers then switch to punkst. Every function names its source and its upstream status.

Tests, sources and callers ("planned" = a command still being ported will call it):

  Multiple testing
    bh                    Benjamini-Hochberg q; refuses NaN p. carto-ops home_check.py bh.
                          Callers: da samples (samplestats.py), genesets ora (genestats.ora, commands/genesets.py),
                          tissue home check (tissue/home.py presence_v1), profile distance (<estimate>_q),
                          profile meta.
    bh_from_log10p        BH q from -log10 p, in log space (+inf = the smallest p). commands/de.py bh_fdr, copied
                          unchanged; de.py now calls it (bh_fdr is an alias). Callers: de region / de samples
                          (commands/de.py), de cells (commands/_de/cells.py).
  Count tails
    hypergeom_tail        exact P(X >= h), X ~ hypergeometric, from integer binomials; -log10 p stays finite far
                          below 1e-300. carto-ops catalog.py hyper_tail. Callers: genesets ora (genestats.ora);
                          annotate packets (annotate/markerref.overlap: Marker reference overlap per label and region).
    poisson_tail          P(X >= n), X ~ Poisson(mu), via the regularized incomplete gamma (relative accuracy kept
                          in the tail). carto-ops home_check.py poisson_upper. Callers: tissue home check
                          (tissue/home.py exact_rare: exact test for rare specific genes).
  Single cells (segmented cells as independent observations; Seurat 5.3 FindMarkers parity)
    lognorm, seurat_log2fc, wilcox_sparse (rank-sum with tie and continuity correction), label_stats, add_stats,
    specificity, eligibility_table, ranks. miniagent singlecell.py. Callers: de cells (commands/_de/cells.py).
  Region DE without labels (spatial blocks of molecules)
    pooled_binomial       conditional binomial (Poisson) test of a gene's count in A vs B at the library ratio.
    quasi_poisson_block   the same rate ratio with a quasi-Poisson dispersion from the spatial blocks (Pearson,
                          floored at 1), so neighbouring molecules do not count as independent evidence.
                          carto-ops-custom roi_story.py de_test. Callers: de genes (commands/_de/genes.py;
                          quasi_poisson_block primary, pooled_binomial beside it).
  Sample-level abundance (one Sample = one observation)
    perm_ranksum          two-sided rank-sum permutation p. carto-ops-custom ms_condition_shift.py ranksum_p.
    icc_oneway            one-way random-effects ICC(1) with unequal group sizes and a permutation p, optionally
                          on residuals of a covariate. carto-ops-custom ms_replicates.py icc.
                          Callers: da samples (samplestats.py abundance_shift, replicate_table).
  Gradients
    quasi_poisson_scale   Pearson dispersion of counts against exposure-proportional means, floored at 1.
    poisson_trend_score   Poisson score test of a log-linear trend along a covariate, quasi-Poisson scaled.
                          carto-ops-custom islet_distance.py score_test.
                          Callers: profile distance (profile_distance.trend_tests, shuffle_null).
    fixed_effect, dersimonian_laird, heterogeneity
                          inverse-variance and DerSimonian-Laird random-effects meta-analysis.
                          carto-ops-custom islet_meta.py fixed / dl.
                          Callers: profile meta (profile_distance.meta_estimate).
    empirical_p           two-sided empirical p against null draws. Callers: profile distance (--null).
  Agreement of two labelings (descriptive measures, no p-value)
    table_agreement       NMI and ARI of a contingency table of (weighted) counts. Callers: crosstab (the `nmi` and
                          `ari` of each ROI in its JSON result and log).

One exception lives outside this module: the home check's Monte Carlo random-core null (tissue/home.py v1_null and
small_core_chance) is drawn from the census arrays that only the home check builds, so it stays beside them; it is a
candidate to move here when another caller needs it.

Upstream status: punkst has none of these tests today (its DE commands are chi-square and conditional Poisson /
negative binomial models on pixels or hexagons). The count tails, the region tests and the gradient score test are
proposed to the punkst developers; bh / bh_from_log10p, the Seurat-parity single-cell code and the sample-level
permutation tests act on tables cartoagent assembles from several runs and stay here unless punkst grows
equivalent table-level tools.

Direction convention, as in punkst and commands/de.py: a contrast is A_vs_B and a log2 fold change > 0 means higher
in B.
"""

from __future__ import annotations

import math
from typing import NamedTuple

import numpy as np
import pandas as pd
from scipy import sparse
from scipy.special import gammainc, log_ndtr, ndtr
from scipy.stats import rankdata

from cartoagent.errors import UserFixableError

SCALE_FACTOR = 1e4
LN10 = np.log(10.0)


# ---------------------------------------------------------------- multiple testing

def bh(p):
    """Benjamini-Hochberg q-values over all values of `p` (same shape as `p`; q capped at 1).

    A NaN p raises ValueError: it would make every q NaN, so an untestable item must enter as p = 1 or be left out.
    Source: carto-ops cartoops/home_check.py bh (assert turned into ValueError; output keeps the input shape).
    Upstream: not proposed (table-level correction across runs)."""
    arr = np.asarray(p, np.float64)
    flat = arr.ravel()
    if np.isnan(flat).any():
        raise ValueError("bh: a NaN p value (an untestable item must enter as p = 1 or be left out)")
    o = np.argsort(flat)
    q = np.empty_like(flat)
    q[o] = np.minimum.accumulate((flat[o] * len(flat) / np.arange(1, len(flat) + 1))[::-1])[::-1]
    return np.minimum(q, 1).reshape(arr.shape)


def bh_from_log10p(log10p):
    """Benjamini-Hochberg q-values from -log10 p, computed in log space (no underflow).

    NaN and -inf are missing (q NaN); +inf (p underflowed to 0) counts as the smallest p (q = 0). Returns exactly what
    commands/de.py bh_fdr returns. Source: cartoagent commands/de.py bh_fdr (copied unchanged).
    Upstream: not proposed (table-level correction across runs)."""
    lp = np.asarray(log10p, dtype=float)
    out = np.full(len(lp), np.nan)
    ok = ~np.isnan(lp) & (lp != -np.inf)
    m = int(ok.sum())
    if m == 0:
        return out
    v = lp[ok]
    order = np.argsort(-v, kind="mergesort")            # ascending p
    with np.errstate(invalid="ignore"):
        lq = -v[order] + np.log10(m / np.arange(1, m + 1))      # -inf for log10p = inf
    lq = np.minimum.accumulate(lq[::-1])[::-1]
    q = np.empty(m)
    q[order] = 10.0 ** np.minimum(lq, 0.0)
    out[ok] = q
    return out


def _log10p_normal(z):
    """-log10 of the two-sided normal p for z, finite far in the tail; NaN where z is NaN."""
    z = np.asarray(z, float)
    with np.errstate(invalid="ignore"):
        lp = -(np.log(2.0) + log_ndtr(-np.abs(z))) / LN10
    return np.where(np.isnan(z), np.nan, np.maximum(lp, 0.0))


def _p_normal(z):
    z = np.asarray(z, float)
    return np.where(np.isnan(z), np.nan, np.minimum(1.0, 2.0 * ndtr(-np.abs(z))))


# ---------------------------------------------------------------- count tails

def hypergeom_tail(h, N, K, n):
    """P(X >= h) for X ~ hypergeometric (N population, K successes, n draws), as (p, -log10 p).

    Exact: a ratio of integer binomial sums (math.comb), so a tail far below 1e-300 keeps a finite -log10 p
    (p itself then reads 0.0). h <= 0 gives (1.0, 0.0); h above min(K, n) gives (0.0, inf). Raises ValueError unless
    0 <= K <= N and 0 <= n <= N. Source: carto-ops cartoops/catalog.py hyper_tail (unchanged).
    Upstream: candidate (gene-set over-representation)."""
    if not (0 <= K <= N and 0 <= n <= N):
        raise ValueError(f"hypergeometric N={N} K={K} n={n}: need 0 <= K, n <= N")
    if h <= 0:
        return 1.0, 0.0
    hi = min(K, n)
    if h > hi:
        return 0.0, math.inf
    num = sum(math.comb(K, i) * math.comb(N - K, n - i) for i in range(h, hi + 1))
    den = math.comb(N, n)
    return num / den, max(math.log10(den) - math.log10(num), 0.0)


def poisson_tail(n, mu):
    """P(X >= n) for X ~ Poisson(mu): the regularized lower incomplete gamma P(n, mu) (scipy.special.gammainc),
    evaluated directly (not as 1 - cdf), so tails far below 1e-16 keep their relative accuracy. n <= 0 gives 1;
    a negative mu counts as 0. Scalars give a float; arrays broadcast and give an array.
    Source: carto-ops cartoops/home_check.py poisson_upper (vectorised). Upstream: candidate (exact rare-gene test)."""
    if np.ndim(n) == 0 and np.ndim(mu) == 0:
        n = int(n)
        if n <= 0:
            return 1.0
        return float(gammainc(n, max(float(mu), 0.0)))
    n = np.asarray(n)
    n = np.rint(n).astype(np.int64) if n.dtype.kind == "f" else n.astype(np.int64)
    mu = np.maximum(np.asarray(mu, float), 0.0)
    n, mu = np.broadcast_arrays(n, mu)
    out = np.ones(n.shape)
    pos = n > 0
    out[pos] = gammainc(n[pos], mu[pos])
    return out


# ---------------------------------------------------------------- single cells

def lognorm(X, n_counts, scale=SCALE_FACTOR):
    """Seurat LogNormalize: log1p(count / n_counts * scale) per cell (rows), sparse in, sparse CSC out.

    Computed in Seurat's order (count / n * scale): the floats, and so the ties among nonzero values that the
    Wilcoxon test sees, then match Seurat's C++ LogNorm bit for bit. Cells with n_counts 0 give 0.
    Source: miniagent miniagent/singlecell.py lognorm (unchanged). Upstream: not proposed (Seurat parity)."""
    X = sparse.csr_matrix(X, dtype=np.float64, copy=True)
    X.sum_duplicates()
    nc = np.asarray(n_counts, dtype=float)
    rows = np.repeat(np.arange(X.shape[0]), np.diff(X.indptr))
    with np.errstate(divide="ignore", invalid="ignore"):
        v = X.data / nc[rows] * scale            # Seurat's order of operations (count / n * scale)
    X.data = np.log1p(np.where(nc[rows] > 0, v, 0.0))
    X.eliminate_zeros()
    return X.tocsc()


def seurat_log2fc(L_a, L_b, version=5, pseudocount=1.0):
    """avg_log2FC of B vs A per gene (columns), as Seurat FindMarkers computes it on log-normalised data.

    version 5 (Seurat >= 5.0, the default): log2((sum(expm1(b)) + pc) / n_b) - log2((sum(expm1(a)) + pc) / n_a).
    version 4: log2(mean(expm1(b)) + pc) - log2(mean(expm1(a)) + pc); it shrinks genes with a low mean in many cells
    towards 0. Another version raises UserFixableError (exit 4).
    Source: miniagent miniagent/singlecell.py seurat_log2fc (unchanged). Upstream: not proposed (Seurat parity)."""
    def s(L):
        E = sparse.csc_matrix(L, copy=True)
        E.data = np.expm1(E.data)
        return np.asarray(E.sum(axis=0)).ravel(), L.shape[0]
    (sa, na), (sb, nb) = s(L_a), s(L_b)
    if int(version) == 5:
        with np.errstate(divide="ignore"):
            return np.log2((sb + pseudocount) / nb) - np.log2((sa + pseudocount) / na)
    if int(version) == 4:
        return np.log2(sb / nb + pseudocount) - np.log2(sa / na + pseudocount)
    raise UserFixableError(f"Seurat fold-change version {version}: use 5 or 4")


def wilcox_sparse(L_a, L_b):
    """Two-sided Wilcoxon rank-sum per column of two sparse cell x gene matrices (values >= 0, zeros tied).

    Normal approximation with tie and continuity correction, as R wilcox.test(exact = FALSE, correct = TRUE) and
    presto::wilcoxauc (which Seurat 5 uses). Returns a dict of arrays: auc (P(B > A) + 0.5 P(tie) = U_B / (n_a n_b)),
    z (> 0: higher in B), log10p (-log10 p, finite far in the tail) and p. A column with every value tied gives NaN.
    Cells are treated as independent observations, so p-values for cells pooled from several Samples are inflated.
    Source: miniagent miniagent/singlecell.py wilcox_sparse (unchanged).
    Upstream: candidate (cell-level DE on segmented cells)."""
    A, B = sparse.csc_matrix(L_a), sparse.csc_matrix(L_b)
    na, nb = A.shape[0], B.shape[0]
    n = na + nb
    G = A.shape[1]
    z = np.full(G, np.nan)
    auc = np.full(G, np.nan)
    for j in range(G):
        va = A.data[A.indptr[j]:A.indptr[j + 1]]
        vb = B.data[B.indptr[j]:B.indptr[j + 1]]
        va = va[va != 0]
        vb = vb[vb != 0]
        nz0 = n - len(va) - len(vb)                       # tied zeros
        vals = np.concatenate([va, vb])
        r = rankdata(vals) + nz0 if len(vals) else np.zeros(0)
        rank_zero = (nz0 + 1) / 2.0
        rb = r[len(va):].sum() + (nb - len(vb)) * rank_zero
        u = rb - nb * (nb + 1) / 2.0
        # tie term: zeros plus ties among nonzeros
        _, cnt = np.unique(vals, return_counts=True) if len(vals) else (None, np.zeros(0))
        ties = (nz0 ** 3 - nz0) + float(((cnt.astype(float) ** 3) - cnt).sum())
        var = na * nb / 12.0 * ((n + 1) - ties / (n * (n - 1))) if n > 1 else 0.0
        auc[j] = u / (na * nb) if na and nb else np.nan
        if var <= 0:
            continue
        d = u - na * nb / 2.0
        z[j] = (d - np.sign(d) * 0.5) / np.sqrt(var)
    return {"auc": auc, "z": z, "log10p": _log10p_normal(z), "p": _p_normal(z)}


def label_stats(X, labels, groups_of_cells, group_order, label_ids):
    """Per (group, label): number of cells, per-gene count sums and number of cells with count >= 1.

    X: cells x genes counts (sparse); labels and groups_of_cells: one value per cell. Returns
    {(group, label): (n_cells, sum[G], nnz[G])}, the input of eligibility_table and specificity.
    Source: miniagent miniagent/singlecell.py label_stats (unchanged). Upstream: not proposed (bookkeeping for the
    eligibility filter)."""
    out = {}
    Xb = X.copy()
    Xb.data = (Xb.data > 0).astype(np.float64)
    for g in group_order:
        for k in label_ids:
            m = (groups_of_cells == g) & (labels == k)
            idx = np.flatnonzero(m)
            s = np.asarray(X[idx].sum(axis=0)).ravel() if len(idx) else np.zeros(X.shape[1])
            nz = np.asarray(Xb[idx].sum(axis=0)).ravel() if len(idx) else np.zeros(X.shape[1])
            out[(g, k)] = (len(idx), s, nz)
    return out


def add_stats(acc, new):
    """Add the label_stats of one more Sample into `acc` (in place; also returned).
    Source: miniagent miniagent/singlecell.py add_stats (unchanged). Upstream: not proposed (bookkeeping)."""
    for key, (n, s, nz) in new.items():
        if key in acc:
            n0, s0, nz0 = acc[key]
            acc[key] = (n0 + n, s0 + s, nz0 + nz)
        else:
            acc[key] = (n, s.copy(), nz.copy())
    return acc


def specificity(stats, group, label, all_labels, min_cells=50):
    """Mean count per cell of each gene in `label` divided by the largest mean over the other labels (with at least
    `min_cells` cells) of the same group.

    Below 1 the gene is higher in another label of that group (a spillover candidate when much lower than 1); inf when
    no other label expresses it; NaN when the label has no cells.
    Source: miniagent miniagent/singlecell.py specificity (unchanged). Upstream: not proposed (descriptive flag)."""
    n, s, _ = stats[(group, label)]
    G = len(s)
    if n == 0:
        return np.full(G, np.nan)
    own = s / n
    other = np.zeros(G)
    for k in all_labels:
        if k == label:
            continue
        nk, sk, _ = stats[(group, k)]
        if nk >= min_cells:
            other = np.maximum(other, sk / nk)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(other > 0, own / np.where(other > 0, other, 1), np.where(own > 0, np.inf, np.nan))


def _fmt_thr(x):
    return f"{x:g}"


def eligibility_table(stats, label, genes, group_order, all_labels, names=None, min_pct=0.1, min_count=50,
                      sens_pct=(0.05, 0.2), sens_count=(20, 100), spec_min_cells=50, low_spec=0.2,
                      spec_stats=None):
    """Gene eligibility for one label (one row per gene), the filter that replaces Seurat's min.pct / logfc.threshold.

    pass_primary = max(pct_A, pct_B) >= min_pct AND count_A + count_B >= min_count; pass_pct<p> and pass_count<c> vary
    one threshold at a time (sensitivity). `stats` {(group, label): (n, sum, nnz)} gives n_cells_<g>, pct_<g> and
    count_<g> (the tested cells); `spec_stats` (default `stats`) gives spec_<g> = specificity; spec_flags lists
    low_spec_<g> where spec_<g> < low_spec (a flag, never a filter).
    Source: miniagent miniagent/singlecell.py eligibility_table (unchanged). Upstream: not proposed (filter)."""
    a, b = group_order
    spec_stats = stats if spec_stats is None else spec_stats
    t = pd.DataFrame({"factor": int(label), "name": (names or {}).get(int(label), str(label)), "gene": genes})
    for g in group_order:
        n, s, nz = stats[(g, label)]
        t[f"n_cells_{g}"] = n
        t[f"pct_{g}"] = nz / n if n else np.nan
        t[f"count_{g}"] = s
    for g in group_order:
        t[f"spec_{g}"] = specificity(spec_stats, g, label, all_labels, spec_min_cells)
    pmax = t[[f"pct_{a}", f"pct_{b}"]].max(axis=1).fillna(0)
    tot = t[f"count_{a}"] + t[f"count_{b}"]
    t["pass_primary"] = (pmax >= min_pct) & (tot >= min_count)
    for p in sens_pct:
        t[f"pass_pct{_fmt_thr(p)}"] = (pmax >= p) & (tot >= min_count)
    for c in sens_count:
        t[f"pass_count{_fmt_thr(c)}"] = (pmax >= min_pct) & (tot >= c)
    flags = []
    for i in range(len(t)):
        f = [f"low_spec_{g}" for g in group_order if t[f"spec_{g}"].iat[i] < low_spec]
        flags.append(",".join(f) if f else ".")
    t["spec_flags"] = flags
    return t


def ranks(t, p_col="log10p", fc_col=None):
    """Add rank_p (1 = smallest p within each `factor`) and rank_up (the same rank among genes with fc_col > 0).
    Ties keep the table order (method 'first'); sort the table first to break them otherwise.
    Source: miniagent miniagent/singlecell.py ranks (unchanged). Upstream: not proposed (table helper)."""
    t = t.copy()
    t["rank_p"] = t.groupby("factor")[p_col].rank(ascending=False, method="first").astype("Int64")
    up = t[fc_col] > 0
    t["rank_up"] = pd.array([pd.NA] * len(t), dtype="Int64")
    if up.any():
        t.loc[up, "rank_up"] = t[up].groupby("factor")[p_col].rank(ascending=False, method="first").astype("Int64")
    return t


# ---------------------------------------------------------------- region DE without labels

def _binom_log_tail(k, n, p, upper):
    """Natural log of P(X >= k) (upper) or P(X <= k) for X ~ Binomial(n, p), summed term by term from the pmf at k,
    for tails where scipy's log tail underflows to -inf. After 10,000 terms the rest is bounded by a geometric
    series (the term ratio only shrinks further out)."""
    from scipy.stats import binom
    lt = float(binom.logpmf(k, n, p))
    if not np.isfinite(lt):
        return lt
    odds = p / (1.0 - p)
    s, term, j = 1.0, 1.0, k
    for _ in range(10_000):
        if upper:
            if j >= n:
                return lt + math.log(s)
            r = (n - j) / (j + 1.0) * odds
            j += 1
        else:
            if j <= 0:
                return lt + math.log(s)
            r = j / (n - j + 1.0) / odds
            j -= 1
        term *= r
        s += term
        if term < 1e-17 * s:
            return lt + math.log(s)
    if r < 1:
        s += term * r / (1.0 - r)
    return lt + math.log(s)


def pooled_binomial(count_a, total_a, count_b, total_b):
    """Per gene, the pooled count test of A vs B: two-sided binomial test of a | a + b at the library ratio
    total_a / (total_a + total_b) (the conditional Poisson test; CartoScope's ROI comparison).

    count_a, count_b: per-gene counts in A and B (rounded to integers for the test); total_a, total_b: the library
    sizes (all molecules of each region). Returns a DataFrame (one row per gene, in input order): count_a, count_b,
    log2fc = log2((b + 0.5) / total_b) - log2((a + 0.5) / total_a) (> 0: higher in B), p = min(1, 2 min(P(X <= a),
    P(X >= a))) and log10p (-log10 p, kept finite where p underflows). Molecules count as independent, so p is
    anti-conservative for spatially clustered genes; quasi_poisson_block corrects for that.
    Source: carto-ops-custom scripts/roi_story.py de_test (pooled part; log2fc sign flipped to the B-over-A convention;
    log10p added). Upstream: candidate (label-free region DE)."""
    from scipy.stats import binom
    a = np.asarray(count_a, float)
    b = np.asarray(count_b, float)
    NA, NB = float(total_a), float(total_b)
    if NA <= 0 or NB <= 0:
        raise ValueError(f"pooled_binomial: library sizes must be > 0 (total_a={NA}, total_b={NB})")
    pA = NA / (NA + NB)
    ai = np.round(a).astype(np.int64)
    ni = np.round(a + b).astype(np.int64)
    lo = binom.cdf(ai, ni, pA)
    hi = binom.sf(ai - 1, ni, pA)
    p = np.clip(2 * np.minimum(lo, hi), 0, 1)
    with np.errstate(divide="ignore"):
        llo = binom.logcdf(ai, ni, pA)
        lhi = binom.logsf(ai - 1, ni, pA)
    for i in np.flatnonzero(~np.isfinite(llo) & (ni > 0)):
        llo[i] = _binom_log_tail(int(ai[i]), int(ni[i]), pA, upper=False)
    for i in np.flatnonzero(~np.isfinite(lhi) & (ni > 0)):
        lhi[i] = _binom_log_tail(int(ai[i]), int(ni[i]), pA, upper=True)
    log10p = np.maximum(-(np.log(2.0) + np.minimum(llo, lhi)) / LN10, 0.0)
    l2fc = np.log2((b + 0.5) / NB) - np.log2((a + 0.5) / NA)
    return pd.DataFrame({"count_a": a, "count_b": b, "log2fc": l2fc, "p": p, "log10p": log10p})


def _counts_matrix(M):
    """Units x genes counts as CSR (a 1-D array is one gene)."""
    if sparse.issparse(M):
        return sparse.csr_matrix(M, dtype=np.float64)
    M = np.asarray(M, float)
    if M.ndim == 1:
        M = M[:, None]
    return sparse.csr_matrix(M)


def _pearson_x2(M, exposure):
    """Per gene: Pearson X2 = sum_u (Y - E)^2 / E with E = exposure_u * total_g / sum(exposure), computed sparsely as
    (1 / rate_g) sum_u Y^2 / exposure_u - total_g (sum_u E = total_g). Returns (X2, totals, sum of exposure)."""
    tot = np.asarray(M.sum(axis=0)).ravel()
    lib = np.asarray(exposure, float).ravel()
    if len(lib) != M.shape[0]:
        raise ValueError(f"exposure has {len(lib)} values for {M.shape[0]} units")
    N = float(lib.sum())
    inv = np.where(lib > 0, 1.0 / np.maximum(lib, 1e-12), 0.0)
    s2 = np.asarray(M.multiply(M).T @ inv).ravel()
    rate = tot / N if N > 0 else np.zeros_like(tot)
    with np.errstate(divide="ignore", invalid="ignore"):
        X2 = np.where(rate > 0, s2 / np.where(rate > 0, rate, 1) - tot, 0.0)
    return X2, tot, N


def quasi_poisson_scale(counts, exposure, n_params=1):
    """Pearson dispersion of counts against exposure-proportional means, floored at 1: per gene
    phi = max(1, X2 / max(n_units - n_params, 1)), X2 = sum_u (y_u - mu_u)^2 / mu_u, mu_u = exposure_u x the gene's
    pooled rate (total / sum(exposure)). counts: units x genes (dense or sparse; 1-D = one gene); exposure: one value
    per unit. Multiply a Poisson variance by phi for quasi-Poisson inference.
    Source: carto-ops-custom scripts/islet_distance.py score_test (dispersion part). Upstream: candidate."""
    M = _counts_matrix(counts)
    X2, _, _ = _pearson_x2(M, exposure)
    return np.maximum(1.0, X2 / max(M.shape[0] - n_params, 1))


def quasi_poisson_block(blocks_a, blocks_b, exposure_a=None, exposure_b=None):
    """Per gene, the rate ratio of B over A as a quasi-Poisson model over spatial blocks.

    blocks_a, blocks_b: blocks x genes counts (dense or sparse; the molecules of each region binned into spatial
    blocks); exposure_a, exposure_b: one value per block (default: the block's total count over all genes, the
    library). Rates are count / sum(exposure); the Pearson dispersion X2 / (n_blocks_a + n_blocks_b - 2) is pooled
    over both regions and floored at 1, which stops neighbouring molecules counting as independent evidence.
    log rate ratio = log((b + 0.5) / total_b) - log((a + 0.5) / total_a), se = sqrt(phi (1 / (a + 0.5) + 1 / (b + 0.5))).
    Returns a DataFrame (one row per gene): count_a, count_b, log2fc (> 0: higher in B), dispersion, z, p and log10p
    (finite in the tail); attrs total_a, total_b and n_blocks.
    Source: carto-ops-custom scripts/roi_story.py de_test (block part; sign flipped to the B-over-A convention, any
    exposure accepted, log10p added). Upstream: candidate (label-free region DE)."""
    MA, MB = _counts_matrix(blocks_a), _counts_matrix(blocks_b)
    if MA.shape[1] != MB.shape[1]:
        raise ValueError(f"quasi_poisson_block: {MA.shape[1]} genes in A, {MB.shape[1]} in B")
    ea = np.asarray(MA.sum(axis=1)).ravel() if exposure_a is None else exposure_a
    eb = np.asarray(MB.sum(axis=1)).ravel() if exposure_b is None else exposure_b
    X2a, a, NA = _pearson_x2(MA, ea)
    X2b, b, NB = _pearson_x2(MB, eb)
    if NA <= 0 or NB <= 0:
        raise ValueError(f"quasi_poisson_block: total exposure must be > 0 (A {NA}, B {NB})")
    nb = MA.shape[0] + MB.shape[0]
    phi = np.maximum(1.0, (X2a + X2b) / max(nb - 2, 1))
    lr = np.log((b + 0.5) / NB) - np.log((a + 0.5) / NA)
    se = np.sqrt(phi * (1 / (a + 0.5) + 1 / (b + 0.5)))
    z = lr / se
    t = pd.DataFrame({"count_a": a, "count_b": b, "log2fc": lr / np.log(2.0), "dispersion": phi, "z": z,
                      "p": _p_normal(z), "log10p": _log10p_normal(z)})
    t.attrs.update(total_a=NA, total_b=NB, n_blocks=nb)
    return t


# ---------------------------------------------------------------- sample-level abundance

def _avg_ranks(x):
    """Ranks 1..n with ties averaged (mergesort order, as the source)."""
    o = np.argsort(x, kind="mergesort")
    r = np.empty(len(x))
    r[o] = np.arange(1, len(x) + 1)
    for v in np.unique(x):
        m = x == v
        if m.sum() > 1:
            r[m] = r[m].mean()
    return r


def _two_groups(groups, order):
    g = np.asarray(groups)
    labs = list(dict.fromkeys(g.tolist())) if order is None else list(order)
    if len(labs) != 2:
        raise ValueError(f"need exactly two groups, got {labs}")
    return g, labs


def perm_ranksum(values, groups, n_perm=20000, seed=0, order=None):
    """Two-sided rank-sum permutation p for the values of two groups (one observation per Sample or block).

    groups: one label per value, exactly two distinct labels; `order` (A, B) fixes which is A (default: order of first
    appearance). The statistic is the rank sum of A (ties averaged); the p is (1 + #{|perm - mu| >= |obs - mu|}) /
    (1 + n_perm) over n_perm label shuffles, so the smallest reachable p is 1 / (n_perm + 1) and a 1-vs-1 design always
    gives 1. seed: an int, or a numpy Generator to share one random stream across many tests (as the source did).
    Source: carto-ops-custom scripts/ms_condition_shift.py ranksum_p (same draws for the same seed).
    Upstream: not proposed (Sample-level table test)."""
    g, (ga, gb) = _two_groups(groups, order)
    v = np.asarray(values, float)
    if len(v) != len(g):
        raise ValueError(f"perm_ranksum: {len(v)} values, {len(g)} group labels")
    a, b = v[g == ga], v[g == gb]
    if len(a) == 0 or len(b) == 0:
        raise ValueError(f"perm_ranksum: group {ga if len(a) == 0 else gb} has no values")
    rng = seed if isinstance(seed, np.random.Generator) else np.random.default_rng(seed)
    x = np.concatenate([a, b])
    r = _avg_ranks(x)
    na = len(a)
    obs = r[:na].sum()
    mu = na * (len(x) + 1) / 2
    perm = np.array([rng.permutation(r)[:na].sum() for _ in range(int(n_perm))])
    return float(((np.abs(perm - mu) >= abs(obs - mu) - 1e-9).sum() + 1) / (int(n_perm) + 1))


class ICCResult(NamedTuple):
    icc: float
    p: float
    r_covariate: float


def _icc_many(y, codes_perm, ns, n0):
    """ICC(1) for each row of codes_perm (n_draws x n unit codes), vectorised."""
    n = len(y)
    k = len(ns)
    m = y.mean()
    d = codes_perm.shape[0]
    flat = (codes_perm + k * np.arange(d)[:, None]).ravel()
    sums = np.bincount(flat, weights=np.tile(y, d), minlength=d * k).reshape(d, k)
    means = sums / ns[None, :]
    ssb = (ns[None, :] * (means - m) ** 2).sum(axis=1)
    ssw = ((y[None, :] - np.take_along_axis(means, codes_perm, axis=1)) ** 2).sum(axis=1)
    msb, msw = ssb / (k - 1), ssw / (n - k)
    den = msb + (n0 - 1) * msw
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(den > 0, (msb - msw) / np.where(den > 0, den, 1.0), 0.0)


def icc_oneway(values, units, n_perm=5000, seed=0, covariate=None):
    """One-way random-effects ICC(1) of `values` grouped by `units` (e.g. Tissue sections grouped by donor), with
    unequal group sizes, and a permutation p.

    ICC = (MSB - MSW) / (MSB + (n0 - 1) MSW), n0 = (n - sum n_u^2 / n) / (k - 1); 0 when the denominator is not
    positive; NaN with fewer than two units or no replicate. With `covariate` (one value per observation, already on
    the scale to adjust for, e.g. the logit of a composition share), the values are replaced by the residuals of a
    straight-line fit on it and r_covariate is their Pearson correlation before the fit. p = (1 + #{null >= icc}) /
    (1 + n_perm), the null permuting unit labels across observations (the same permutations for every call with the
    same seed and n; a permutation that reproduces the observed grouping counts as >= despite rounding).
    Returns ICCResult(icc, p, r_covariate) (r_covariate NaN without a covariate).
    Source: carto-ops-custom scripts/ms_replicates.py icc and main (vectorised). Upstream: not proposed
    (Sample-level table test)."""
    y = np.asarray(values, float)
    u = np.asarray(units)
    if len(y) != len(u):
        raise ValueError(f"icc_oneway: {len(y)} values, {len(u)} unit labels")
    r_cov = float("nan")
    if covariate is not None:
        c = np.asarray(covariate, float)
        if len(c) != len(y):
            raise ValueError(f"icc_oneway: {len(c)} covariate values for {len(y)} values")
        r_cov = float(np.corrcoef(y, c)[0, 1])
        y = y - np.polyval(np.polyfit(c, y, 1), c)
    labs, codes = np.unique(u, return_inverse=True)
    codes = codes.ravel()
    k, n = len(labs), len(y)
    if k < 2 or n - k < 1:
        return ICCResult(float("nan"), float("nan"), r_cov)
    ns = np.bincount(codes, minlength=k).astype(float)
    n0 = (n - np.sum(ns ** 2) / n) / (k - 1)
    obs = float(_icc_many(y, codes[None, :], ns, n0)[0])
    rng = np.random.default_rng(seed)
    perms = np.array([rng.permutation(n) for _ in range(int(n_perm))], dtype=np.int64).reshape(-1, n)
    ge = 0
    for i in range(0, len(perms), 2000):                    # bounded memory
        null = _icc_many(y, codes[perms[i:i + 2000]], ns, n0)
        ge += int((null >= obs - 1e-12 * max(1.0, abs(obs))).sum())
    return ICCResult(obs, (1 + ge) / (1 + int(n_perm)), r_cov)


# ---------------------------------------------------------------- gradients

def poisson_trend_score(counts, exposure, x, quasi_poisson_scale=True, min_count=20):
    """Per gene, a Poisson score test of a log-linear trend of the rate along covariate x:
    log E[y_u] = log exposure_u + alpha + beta x_u, tested at beta = 0.

    counts: units x genes (dense or sparse; 1-D = one gene); exposure: per-unit totals; x: the covariate (e.g. log
    distance). Under H0 rate = total / sum(exposure); U = sum x (y - mu), V = rate (sum x^2 t - (sum x t)^2 / sum t);
    beta = U / V is the one-step slope, se = sqrt(phi / V) with phi the Pearson dispersion (quasi_poisson_scale;
    phi = 1 when quasi_poisson_scale is False). Returns a DataFrame (one row per gene): beta, se, z (NaN where the
    gene total < min_count), p, log10p, phi, total.
    Source: carto-ops-custom scripts/islet_distance.py score_test (quasi-Poisson switch, p and log10p added).
    Upstream: candidate (gradient tests along an axis)."""
    X = _counts_matrix(counts).tocsc()
    t = np.asarray(exposure, float).ravel()
    xcov = np.asarray(x, float).ravel()
    if not (len(t) == len(xcov) == X.shape[0]):
        raise ValueError(f"poisson_trend_score: {X.shape[0]} units, {len(t)} exposures, {len(xcov)} covariate values")
    T = np.asarray(X.sum(0)).ravel()
    tt = float(t.sum())
    rate = T / tt                                  # alpha-hat under H0
    xt = xcov * t
    sx = float(xt.sum())                           # sum x_i t_i
    sxx = float((xcov * xt).sum())
    U = np.asarray(X.T @ xcov).ravel() - rate * sx            # sum x (y - mu)
    V = rate * sxx - rate * sx ** 2 / tt           # score information under H0
    n = X.shape[0]
    if quasi_poisson_scale:
        Y2 = X.multiply(X).tocsc()
        s_y2_over_t = np.asarray(Y2.T @ (1.0 / np.maximum(t, 1e-9))).ravel()
        chi2 = s_y2_over_t / np.maximum(rate, 1e-300) - T       # sum y^2 / mu - T
        phi = np.maximum(chi2 / max(n - 1, 1), 1.0)
    else:
        phi = np.ones(len(T))
    beta = np.where(V > 0, U / np.maximum(V, 1e-300), 0.0)
    se = np.sqrt(phi / np.maximum(V, 1e-300))
    z = np.where(T >= min_count, beta / se, np.nan)
    return pd.DataFrame({"beta": beta, "se": se, "z": z, "p": _p_normal(z), "log10p": _log10p_normal(z),
                         "phi": phi, "total": T})


def _meta_inputs(estimates, ses):
    b, se = np.asarray(estimates, float).ravel(), np.asarray(ses, float).ravel()
    if len(b) == 0 or len(b) != len(se):
        raise ValueError(f"meta-analysis: {len(b)} estimates, {len(se)} standard errors")
    if not (np.isfinite(b).all() and np.isfinite(se).all() and (se > 0).all()):
        raise ValueError("meta-analysis: estimates and standard errors must be finite, with se > 0")
    return b, se


def fixed_effect(estimates, ses):
    """Inverse-variance fixed-effect estimate: (sum w b / sum w, sqrt(1 / sum w)), w = 1 / se^2. Use it to combine
    the sections of one donor before dersimonian_laird across donors.
    Source: carto-ops-custom scripts/islet_meta.py fixed. Upstream: not proposed (table-level meta-analysis)."""
    b, se = _meta_inputs(estimates, ses)
    w = 1 / se ** 2
    return float((w * b).sum() / w.sum()), float(np.sqrt(1 / w.sum()))


def heterogeneity(estimates, ses):
    """Cochran's Q and I^2 = max(0, (Q - (k - 1)) / Q) (0 when Q is 0) of estimates with standard errors.
    Source: carto-ops-custom scripts/islet_meta.py dl (I2 part). Upstream: not proposed (table-level meta-analysis)."""
    b, se = _meta_inputs(estimates, ses)
    if len(b) == 1:
        return 0.0, 0.0
    w = 1 / se ** 2
    bf = (w * b).sum() / w.sum()
    Q = float((w * (b - bf) ** 2).sum())
    return Q, (max(0.0, (Q - (len(b) - 1)) / Q) if Q > 0 else 0.0)


class DLResult(NamedTuple):
    estimate: float
    se: float
    tau2: float
    p: float


def dersimonian_laird(estimates, ses):
    """DerSimonian-Laird random-effects meta-analysis of estimates with standard errors (e.g. one slope per donor).

    tau2 = max(0, (Q - (k - 1)) / C), C = sum w - sum w^2 / sum w, w = 1 / se^2; the pooled estimate weights each
    study by 1 / (se^2 + tau2); p is two-sided normal. One estimate returns itself (tau2 0). Returns
    DLResult(estimate, se, tau2, p); I^2 comes from heterogeneity().
    Source: carto-ops-custom scripts/islet_meta.py dl and meta_column (p). Upstream: not proposed (table-level
    meta-analysis)."""
    b, se = _meta_inputs(estimates, ses)
    k = len(b)
    if k == 1:
        br, sr, tau2 = float(b[0]), float(se[0]), 0.0
    else:
        w = 1 / se ** 2
        bf = (w * b).sum() / w.sum()
        Q = (w * (b - bf) ** 2).sum()
        C = w.sum() - (w ** 2).sum() / w.sum()
        tau2 = float(max(0.0, (Q - (k - 1)) / C) if C > 0 else 0.0)
        wr = 1 / (se ** 2 + tau2)
        br = float((wr * b).sum() / wr.sum())
        sr = float(np.sqrt(1 / wr.sum()))
    return DLResult(br, sr, tau2, float(_p_normal(br / sr)))


def empirical_p(null_z, z):
    """Two-sided empirical p of z against null draws (draws x genes): (1 + #{|null| >= |z|}) / (1 + draws); NaN where
    z is NaN. Source: carto-ops-custom scripts/islet_distance.py run_stats (p_perm). Upstream: not proposed (a
    table-level permutation p over cartoagent's own null draws)."""
    Zn = np.asarray(null_z, float)
    z = np.asarray(z, float)
    with np.errstate(invalid="ignore"):
        ge = np.sum(np.abs(Zn) >= np.abs(z)[None, :], axis=0)
    p = (ge + 1) / (Zn.shape[0] + 1)
    return np.where(np.isnan(z), np.nan, p)


# ---------------------------------------------------------------- agreement of two labelings

def table_agreement(table):
    """{'nmi', 'ari', 'n'} of a contingency table (rows = labels of A, columns = labels of B, cells = counts or
    weighted counts of the items labelled in both; zero rows and columns are ignored).

    nmi: normalized mutual information, 2 I(A;B) / (H(A) + H(B)) (the arithmetic normalisation), 0 = independent,
    1 = one labeling determines the other. ari: adjusted Rand index from the table (Hubert and Arabie 1985), with
    x (x - 1) / 2 pairs for a cell of x; 0 = chance, 1 = the same partition. With fractional cells (posterior-
    weighted joints) the pair counts are the same formula on real numbers, so ARI is then an approximation; use
    hard labels for a strict ARI. Both are NaN when a side has a single label or the table is empty. Descriptive:
    no test, no p-value.
    Source: the usual definitions (as sklearn normalized_mutual_info_score and adjusted_rand_score on hard labels;
    modelqc.adjusted_rand is the same ARI from two label vectors). Upstream: not proposed (table-level summary)."""
    J = np.asarray(table, np.float64)
    J = J[J.sum(axis=1) > 0][:, J.sum(axis=0) > 0] if J.size else J
    n = float(J.sum()) if J.size else 0.0
    if n <= 0 or min(J.shape) < 2:
        return {"nmi": math.nan, "ari": math.nan, "n": n}
    pa, pb, pj = J.sum(axis=1) / n, J.sum(axis=0) / n, J / n
    nz = pj > 0
    mi = float((pj[nz] * np.log(pj[nz] / np.outer(pa, pb)[nz])).sum())
    ha, hb = float(-(pa * np.log(pa)).sum()), float(-(pb * np.log(pb)).sum())

    def c2(x):
        return float((x * (x - 1) / 2).sum())

    sij, sa, sb = c2(J), c2(J.sum(axis=1)), c2(J.sum(axis=0))
    exp = sa * sb / (n * (n - 1) / 2) if n > 1 else math.nan
    mx = (sa + sb) / 2
    return {"nmi": max(0.0, 2 * mi / (ha + hb)) if ha + hb > 0 else math.nan,
            "ari": (sij - exp) / (mx - exp) if n > 1 and mx != exp else math.nan, "n": n}
