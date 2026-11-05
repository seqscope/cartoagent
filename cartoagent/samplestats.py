"""Sample-level analyses of a Multi-sample dataset: one Sample is one observation.

Used by `cartoagent da samples` (abundance shift of every Factor between groups of Samples, replicate-aware) and
`cartoagent samples profile` (whole-Sample marker profiles, similarity and a sex check). The functions here are
pure (tables in, tables out); the commands open the Catalogs. The statistical tests themselves (the rank-sum
permutation p, Benjamini-Hochberg q and the one-way ICC) live in cartoagent/stats.py
(docs/adr/0002-four-tools-punkst-first.md); this module only arranges the observations and reads the results.

Abundance shift (ported from carto-ops-custom scripts/ms_condition_shift.py and the descriptive
skills/compare-conditions/scripts/composition_shift.py of miniagent):

- a Sample's share of Factor K is its mass in K over its total mass (pixel pseudobulk `post`, or a composition
  table's fraction);
- per group: n Samples, mean and median share (in %);
- per contrast A_vs_B (every pair of groups in --order, and each group against the rest when there are three or
  more groups): log2 fold of the medians, log2((median_B + 1e-5) / (median_A + 1e-5)), so > 0 means higher in B
  (the direction convention of punkst and `de`); a two-sided rank-sum permutation p (stats.perm_ranksum) and a BH
  q over the Factors of that contrast (stats.bh);
- spatial blocks (block_shares): the same test over square blocks of hexagons of the Tissue sections instead of
  over Samples. Blocks are regions of the same sections, not replicates: the test then says a difference is
  consistent across the tissue, not that it generalises beyond these Samples ('within-section');
- the pattern of each Factor along the group order (pattern);
- paired Samples (paired_folds): the per-pair log2 fold for pairs that share a field value (a donor);
- replicates (replicate_table, from carto-ops-custom scripts/ms_replicates.py): the ICC of the log10 share by
  unit (donor), optionally on residuals of a composition covariate, and a class per Factor.

Profiles (ported from carto-ops-custom scripts/ms_bulk_markers.py): a Sample's bulk is its gene totals, either
the pixel pseudobulk summed over Factors or the raw panel counts (genes_bin_counts.json).
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from cartoagent import stats

PSEUDO = 1e-5          # share pseudocount of the log2 fold of medians (ms_condition_shift.py PSEUDO)
LOG_PSEUDO = 1e-5      # share pseudocount of the log10 share in the replicate ICC (ms_replicates.py)
FOLD_PSEUDO_PCT = 1e-3  # pseudocount, in %, of the replicate folds (ms_replicates.py)
COV_CLIP = 1e-4        # covariate share clipped to [1e-4, 1 - 1e-4] before the logit (ms_replicates.py)
REST = "rest"

# Pan-tissue lineage markers for `samples profile` (ms_bulk_markers.py DEFAULT); matched case-insensitively.
DEFAULT_MARKERS = ("EPCAM CDH1 KRT7 KRT8 KRT18 KRT19 KRT5 KRT14 TP63 SOX2 NKX2-1 NAPSA SFTPC SFTPB ABCA3 AGER "
                   "HOPX MUC5AC MUC5B MUC1 CDX2 HNF4A HNF1B PAX8 WT1 GATA3 ESR1 PGR AR KLK3 NKX3-1 MLANA PMEL "
                   "SOX10 TYR ALB CHGA SYP INSM1 ASCL1 MKI67 TOP2A PTPRC CD3E MS4A1 CD68 COL1A1 PECAM1 VIM "
                   "CDKN2A NQO1 AKR1C3 XIST RPS4Y1 DDX3Y").split()
SEX_F = ("XIST", "TSIX")
SEX_Y = ("RPS4Y1", "DDX3Y", "UTY", "KDM5D", "EIF1AY", "USP9Y", "ZFY", "EIF2S3Y")


# ================================================================ shares

def shares_from_profile(mat):
    """(share per Factor, total mass) of one Sample from its gene x Factor pseudobulk (columns are Factor ids)."""
    col = mat.sum(axis=0).astype(float)
    col.index = [int(c) for c in col.index]
    total = float(col.sum())
    return (col / total if total > 0 else col * 0.0), total


def share_matrix(profiles, n_factors):
    """Samples x Factors share DataFrame (columns 0..n-1, zero for a Factor a Sample lacks) and the total mass of
    each Sample, from {Sample: gene x Factor pseudobulk}."""
    rows, totals = {}, {}
    for s, mat in profiles.items():
        sh, tot = shares_from_profile(mat)
        rows[s] = sh.reindex(range(n_factors), fill_value=0.0)
        totals[s] = tot
    W = pd.DataFrame(rows).T.reindex(columns=range(n_factors), fill_value=0.0)
    return W.astype(float), pd.Series(totals, dtype=float)


def shares_from_composition(comp, layer, lut, roi=None):
    """(Samples x Factors share DataFrame, coverage per Sample, {K: name}) from `cartoagent composition` tables
    (columns sample roi layer K name fraction coverage). `lut` maps any spelling of a Sample (key, Dataset id,
    folder) to its key. Each Sample must have exactly one ROI for the layer (or `roi` names it)."""
    need = {"sample", "roi", "layer", "K", "fraction"}
    miss = need - set(comp.columns)
    if miss:
        raise ValueError(f"not a composition table: missing columns {sorted(miss)}")
    df = comp[(comp["layer"].astype(str) == str(layer)) & (pd.to_numeric(comp["K"]) >= 0)].copy()
    if roi is not None:
        df = df[df["roi"].astype(str) == str(roi)]
    if df.empty:
        raise ValueError(f"no composition rows for layer {layer}" + (f" and ROI {roi}" if roi else ""))
    df["K"] = df["K"].astype(int)
    unknown = sorted({str(s) for s in df["sample"]} - set(lut))
    if unknown:
        raise ValueError(f"composition rows of Samples not in the Dataset: {', '.join(unknown)}")
    df["key"] = [lut[str(s)] for s in df["sample"]]
    many = df.groupby("key")["roi"].nunique()
    many = many[many > 1]
    if len(many):
        raise ValueError(f"Sample(s) {', '.join(many.index)} have several ROIs for {layer} "
                         f"({', '.join(sorted(df['roi'].astype(str).unique()))}): name one")
    if df.duplicated(["key", "K"]).any():
        raise ValueError("a Sample appears more than once for one label (concatenated the same table twice?)")
    W = df.pivot(index="key", columns="K", values="fraction").fillna(0.0).astype(float)
    cov = (df.groupby("key")["coverage"].first().astype(float) if "coverage" in df.columns
           else pd.Series(np.nan, index=W.index))
    names = dict(zip(df["K"], df["name"].astype(str))) if "name" in df.columns else {}
    return W, cov, names


def block_shares(hexes, n_factors, um, min_hex):
    """Per-block mean hexagon posterior (n_blocks x n_factors) of one Sample's hexagon table (columns x, y and
    0..n-1, as molecules.load_hexes returns it; a missing posterior counts as 0). Blocks are um x um squares on the
    hexagon centres; blocks with fewer than min_hex hexagons are dropped.
    Source: carto-ops-custom ms_condition_shift.py block_shares (reads a table instead of a hex TSV file)."""
    if um <= 0:
        raise ValueError("block size must be positive")
    P = hexes[[k for k in range(n_factors)]].to_numpy(dtype=float) if len(hexes) else np.zeros((0, n_factors))
    P = np.nan_to_num(P, nan=0.0)
    XY = hexes[["x", "y"]].to_numpy(dtype=float) if len(hexes) else np.zeros((0, 2))
    if not len(XY):
        return np.zeros((0, n_factors))
    b = np.floor(XY / um).astype(np.int64)
    _, inv, cnt = np.unique(b, axis=0, return_inverse=True, return_counts=True)
    inv = inv.ravel()
    S = np.zeros((len(cnt), n_factors))
    np.add.at(S, inv, P)
    keep = cnt >= min_hex
    return S[keep] / cnt[keep, None]


# ================================================================ design

def contrasts(order):
    """[(A, B)]: every pair of groups in order (A before B), then each group against the rest (A = 'rest') when
    there are three or more groups (with two, 'rest' repeats the pair)."""
    out = [(order[i], order[j]) for i in range(len(order)) for j in range(i + 1, len(order))]
    if len(order) >= 3:
        out += [(REST, g) for g in order]
    return out


def contrast_name(a, b):
    return f"{a}_vs_{b}"


def contrast_mask(groups, a, b):
    """(mask A, mask B) over the observations for contrast (a, b)."""
    g = np.asarray(groups)
    mb = g == b
    ma = ~mb if a == REST else g == a
    return ma, mb


def min_design_p(n_a, n_b):
    """Smallest two-sided rank-sum p the design can give: 2 / C(n_a + n_b, n_a), capped at 1 (1 for 1 vs 1)."""
    if n_a < 1 or n_b < 1:
        return 1.0
    return min(1.0, 2.0 / math.comb(n_a + n_b, n_a))


def unreplicated(order, n):
    """Pairs of groups (A, B) with one Sample each: a between-Sample test of them always gives p = 1."""
    return [(a, b) for a, b in contrasts(order) if a != REST and n[a] == 1 and n[b] == 1]


def log2_fold(med_a, med_b):
    return float(np.log2((med_b + PSEUDO) / (med_a + PSEUDO)))


# ================================================================ abundance shift

def _medians(W, groups, mask):
    v = W[mask]
    return float(np.median(v)) if len(v) else float("nan")


def abundance_shift(W, groups, order, names=None, n_perm=20000, seed=0, blocks=None, descriptive=False,
                    q_max=0.05, min_log2fc=1.0, min_share=0.02, min_fold=2.0, coverage=None, test_label=None):
    """Tidy table: one row per Factor x contrast, plus a per-Factor pattern.

    W: Samples x Factors shares (fractions); groups: one group per Sample (same order as W's rows); order: the
    groups in order. blocks: optional (block shares array, block groups) to test over blocks instead of Samples.
    descriptive: fold changes and flags only (no test; p and q are NaN, pattern 'not tested').
    Each test uses its own seeded permutations (stats.perm_ranksum with the same seed), so one Factor's p does
    not depend on which other Factors were tested."""
    names = names or {}
    keys = list(W.index)
    Wv = W.to_numpy(dtype=float)
    G = np.asarray([str(g) for g in groups])
    K = W.shape[1]
    cons = contrasts(order)
    rows = []
    pvals = {c: [] for c in cons}
    for k in range(K):
        for a, b in cons:
            ma, mb = contrast_mask(G, a, b)
            x = Wv[:, k]
            med_a, med_b = _medians(x, G, ma), _medians(x, G, mb)
            lfc = log2_fold(med_a, med_b)
            r = {"K": int(W.columns[k]), "name": names.get(int(W.columns[k]), str(W.columns[k])),
                 "contrast": contrast_name(a, b), "group_a": a, "group_b": b,
                 "n_a": int(ma.sum()), "n_b": int(mb.sum()),
                 "mean_pct_a": 100 * float(x[ma].mean()), "mean_pct_b": 100 * float(x[mb].mean()),
                 "median_pct_a": 100 * med_a, "median_pct_b": 100 * med_b, "log2fc": lfc}
            if coverage is not None:
                cov = np.asarray(coverage, float)
                r["coverage_a"] = float(np.nanmean(cov[ma])) if np.isfinite(cov[ma]).any() else float("nan")
                r["coverage_b"] = float(np.nanmean(cov[mb])) if np.isfinite(cov[mb]).any() else float("nan")
            if descriptive:
                r["max_pct"] = 100 * max(med_a, med_b)
                r["flagged"] = bool(max(med_a, med_b) >= min_share and abs(lfc) >= math.log2(min_fold))
                r["p"] = float("nan")
            else:
                if blocks is not None:
                    BW, BG = blocks
                    ba, bb = contrast_mask(BG, a, b)
                    xa, xb = BW[ba, k], BW[bb, k]
                    bmed_a = float(np.median(xa)) if len(xa) else float("nan")
                    bmed_b = float(np.median(xb)) if len(xb) else float("nan")
                    r.update(n_blocks_a=int(ba.sum()), n_blocks_b=int(bb.sum()), block_median_pct_a=100 * bmed_a,
                             block_median_pct_b=100 * bmed_b, block_log2fc=log2_fold(bmed_a, bmed_b))
                    ta, tb = xa, xb
                else:
                    ta, tb = x[ma], x[mb]
                r["min_p_design"] = min_design_p(len(ta), len(tb))
                if len(ta) == 0 or len(tb) == 0 or not (ta.any() or tb.any()):
                    p = 1.0                                  # nothing to rank (as the source: p = 1)
                else:
                    vals = np.concatenate([ta, tb])
                    labs = np.array(["A"] * len(ta) + ["B"] * len(tb))
                    p = stats.perm_ranksum(vals, labs, n_perm=n_perm, seed=seed, order=("A", "B"))
                r["p"] = p
                pvals[(a, b)].append(p)
            rows.append(r)
    tab = pd.DataFrame(rows)
    if descriptive:
        tab["q"] = float("nan")
        tab["test"] = test_label or "descriptive (no test)"
    else:
        tab["q"] = float("nan")
        for a, b in cons:
            m = tab["contrast"] == contrast_name(a, b)
            tab.loc[m, "q"] = stats.bh(tab.loc[m, "p"].to_numpy())
        tab["test"] = test_label or "samples"
    pats = patterns(tab, order, descriptive=descriptive, q_max=q_max, min_log2fc=min_log2fc,
                    blocks=blocks is not None)
    tab["pattern"] = tab["K"].map(pats)
    return tab


def patterns(tab, order, descriptive=False, q_max=0.05, min_log2fc=1.0, blocks=False):
    """{K: pattern} along the group order, from the first-vs-last contrast (ms_condition_shift.py):
    'up' / 'down' when its q < q_max and |log2 fold| >= min_log2fc (with blocks, the block fold must agree in
    sign); with three or more groups, '-graded' when every middle group's median lies between the ends, else
    '-ends'; 'middle-shift' when only a first-vs-middle contrast passes; 'flat' otherwise; 'not tested' in a
    descriptive run or with a single group."""
    out = {}
    if len(order) < 2:
        return {int(k): "not tested" for k in tab["K"].unique()} if len(tab) else out
    first, last, mid = order[0], order[-1], list(order[1:-1])
    for k, g in tab.groupby("K", sort=False):
        k = int(k)
        if descriptive:
            out[k] = "not tested"
            continue
        by = {r["contrast"]: r for r in g.to_dict("records")}
        end = by[contrast_name(first, last)]
        agree = True
        if blocks and "block_log2fc" in end:
            agree = bool(np.sign(end["block_log2fc"]) == np.sign(end["log2fc"]))
        if end["q"] < q_max and abs(end["log2fc"]) >= min_log2fc and agree:
            d = "up" if end["log2fc"] > 0 else "down"
            if not mid:
                out[k] = d
                continue
            meds = {first: end["median_pct_a"], last: end["median_pct_b"]}
            for m in mid:
                meds[m] = by[contrast_name(first, m)]["median_pct_b"]
            lo, hi = min(meds[first], meds[last]), max(meds[first], meds[last])
            out[k] = f"{d}-graded" if all(lo <= meds[m] <= hi for m in mid) else f"{d}-ends"
        elif mid and any(by[contrast_name(first, m)]["q"] < q_max
                         and abs(by[contrast_name(first, m)]["log2fc"]) >= min_log2fc for m in mid):
            out[k] = "middle-shift"
        else:
            out[k] = "flat"
    return out


def find_pairs(keys, groups, pair_values, order):
    """{pair value: (Sample A, Sample B)} for values shared by exactly two Samples of two different groups, A in
    the earlier group of `order`. Empty values and values starting with 'unknown' are ignored (as the source)."""
    by = {}
    for s, g, v in zip(keys, groups, pair_values):
        v = "" if v is None else str(v).strip()
        if v and not v.lower().startswith("unknown") and g in order:
            by.setdefault(v, []).append((s, g))
    out = {}
    for v, ss in sorted(by.items()):
        if len(ss) == 2 and ss[0][1] != ss[1][1]:
            ss.sort(key=lambda t: order.index(t[1]))
            out[v] = (ss[0][0], ss[1][0])
    return out


def paired_folds(W, groups_by_sample, pairs, names=None):
    """Per pair and Factor: log2((share_B + 1e-5) / (share_A + 1e-5)), A the earlier group of the pair."""
    names = names or {}
    rows = []
    for v, (sa, sb) in pairs.items():
        for k in W.columns:
            a, b = float(W.loc[sa, k]), float(W.loc[sb, k])
            rows.append({"K": int(k), "name": names.get(int(k), str(k)), "pair": v, "sample_a": sa,
                         "group_a": groups_by_sample[sa], "sample_b": sb, "group_b": groups_by_sample[sb],
                         "pct_a": 100 * a, "pct_b": 100 * b, "log2fc": log2_fold(a, b)})
    return pd.DataFrame(rows, columns=["K", "name", "pair", "sample_a", "group_a", "sample_b", "group_b", "pct_a",
                                       "pct_b", "log2fc"])


def add_pair_summary(tab, pair_tab):
    """n_pairs and pair_log2fc_median columns on the contrast table, from the pairs spanning exactly A and B."""
    tab = tab.copy()
    tab["n_pairs"] = 0
    tab["pair_log2fc_median"] = float("nan")
    if pair_tab is None or pair_tab.empty:
        return tab
    for (k, ga, gb), g in pair_tab.groupby(["K", "group_a", "group_b"]):
        m = (tab["K"] == k) & (tab["group_a"] == ga) & (tab["group_b"] == gb)
        tab.loc[m, "n_pairs"] = len(g)
        tab.loc[m, "pair_log2fc_median"] = float(np.median(g["log2fc"]))
    return tab


# ================================================================ replicates

def covariate_logit(W, factors):
    """Logit of the summed share of `factors` per Sample (clipped to [1e-4, 1 - 1e-4]): the composition
    covariate of the replicate ICC (e.g. the white-matter Factors)."""
    c = W[[int(f) for f in factors]].sum(axis=1).to_numpy(dtype=float)
    c = np.clip(c, COV_CLIP, 1 - COV_CLIP)
    return np.log(c / (1 - c))


def replicate_table(W, units, names=None, covariate=None, min_share_pct=0.1, n_perm=5000, seed=0, icc_min=0.5,
                    p_max=0.05, section_fold=5.0, cov_r=0.8):
    """Per Factor: is its variation unit-level (donor) or Sample-specific? (ms_replicates.py)

    The log10 share (pseudocount 1e-5) of every Sample, optionally the residuals on `covariate` (one value per
    Sample), gives the one-way ICC by unit and its permutation p (stats.icc_oneway). The Sample with the largest
    share is compared with the median of the other Samples of its unit (log10_fold_vs_replicates) and of all other
    Samples (log10_fold_vs_all), in % with a 1e-3 pseudocount. Class: 'unit-consistent' (ICC >= icc_min and
    p < p_max), else 'section-specific' (the top Sample >= section_fold x every replicate of its unit and
    >= section_fold x the median of all others), else 'composition-driven' (|r_covariate| >= cov_r), else
    'flat / mixed'. Factors whose mean share is below min_share_pct (%) are kept with class 'too rare' and no ICC."""
    names = names or {}
    keys = list(W.index)
    u = [str(x) for x in units]
    rows = []
    for k in W.columns:
        v = 100 * W[k].to_numpy(dtype=float)                       # % of the Sample's mass
        base = {"K": int(k), "name": names.get(int(k), str(k)), "mean_pct": float(v.mean())}
        if v.mean() < min_share_pct:
            rows.append({**base, "r_covariate": float("nan"), "icc_unit": float("nan"), "p_icc": float("nan"),
                         "top_sample": "", "log10_fold_vs_replicates": float("nan"),
                         "log10_fold_vs_all": float("nan"), "replicate_pattern": "too rare",
                         **{f"pct_{s}": x for s, x in zip(keys, v)}})
            continue
        y = np.log10(v / 100 + LOG_PSEUDO)
        res = stats.icc_oneway(y, u, n_perm=n_perm, seed=seed, covariate=covariate)
        top = int(np.argmax(v))
        rep = [v[j] for j in range(len(keys)) if u[j] == u[top] and j != top]
        oth = [v[j] for j in range(len(keys)) if j != top]
        rep_fold = (math.log10((v[top] + FOLD_PSEUDO_PCT) / (float(np.median(rep)) + FOLD_PSEUDO_PCT))
                    if rep else float("nan"))
        all_fold = (math.log10((v[top] + FOLD_PSEUDO_PCT) / (float(np.median(oth)) + FOLD_PSEUDO_PCT))
                    if oth else float("nan"))
        sect = (bool(rep) and all(v[top] >= section_fold * (x + FOLD_PSEUDO_PCT) for x in rep)
                and all_fold >= math.log10(section_fold))
        if np.isfinite(res.icc) and res.icc >= icc_min and res.p < p_max:
            pat = "unit-consistent"
        elif sect:
            pat = "section-specific"
        elif np.isfinite(res.r_covariate) and abs(res.r_covariate) >= cov_r:
            pat = "composition-driven"
        else:
            pat = "flat / mixed"
        rows.append({**base, "r_covariate": res.r_covariate, "icc_unit": res.icc, "p_icc": res.p,
                     "top_sample": keys[top], "log10_fold_vs_replicates": rep_fold, "log10_fold_vs_all": all_fold,
                     "replicate_pattern": pat, **{f"pct_{s}": x for s, x in zip(keys, v)}})
    return pd.DataFrame(rows)


# ================================================================ profiles

def bulk_matrix(profiles):
    """(Samples x genes count DataFrame) from {Sample: gene totals Series}; genes are the union (0 where absent)."""
    df = pd.DataFrame({s: pd.Series(v, dtype=float) for s, v in profiles.items()}).T.fillna(0.0)
    return df.reindex(columns=sorted(df.columns))


def per10k(C):
    """Counts per 10,000 of each Sample's total."""
    tot = C.sum(axis=1).replace(0, np.nan)
    return (1e4 * C.div(tot, axis=0)).fillna(0.0)


def match_genes(panel, wanted):
    """([panel names of the wanted genes, in wanted order], [wanted genes not in the panel]); case-insensitive, so
    mouse symbols (Epcam, Xist) match human ones."""
    up = {}
    for g in panel:
        up.setdefault(str(g).upper(), str(g))
    hit, miss = [], []
    for w in wanted:
        g = up.get(str(w).upper())
        (hit if g is not None else miss).append(g if g is not None else w)
    return list(dict.fromkeys(hit)), miss


def markers_table(C, markers):
    """Wide table: gene, then one column per Sample of counts per 10k; the first row, gene 'total_M', holds each
    Sample's total count in millions."""
    F = per10k(C)
    rows = [{"gene": "total_M", **{s: C.loc[s].sum() / 1e6 for s in C.index}}]
    rows += [{"gene": g, **{s: F.loc[s, g] for s in C.index}} for g in markers]
    return pd.DataFrame(rows, columns=["gene"] + list(C.index))


def enriched_table(C, top=20, min_per10k=2.0):
    """Per Sample, the genes most enriched over the mean of the other Samples (fold of per-10k values, the other
    mean floored at 1e-3), among genes with at least min_per10k per 10k in that Sample (ms_bulk_markers.py).
    Tidy: sample rank gene per10k others_mean_per10k fold."""
    F = per10k(C)
    genes = np.asarray(F.columns)
    Fv = F.to_numpy()
    rows = []
    for i, s in enumerate(F.index):
        oth = np.delete(Fv, i, 0).mean(0)
        L = np.where(Fv[i] >= min_per10k, Fv[i] / np.maximum(oth, 1e-3), 0.0)
        for r, j in enumerate([j for j in np.argsort(-L, kind="mergesort")[:top] if L[j] > 0], 1):
            rows.append({"sample": s, "rank": r, "gene": genes[j], "per10k": Fv[i, j],
                         "others_mean_per10k": oth[j], "fold": L[j]})
    return pd.DataFrame(rows, columns=["sample", "rank", "gene", "per10k", "others_mean_per10k", "fold"])


def similarity(C):
    """Sample x Sample Pearson r of log1p(per-10k) profiles. With three or more Samples the shared gene baseline
    (each gene's mean over Samples) is removed first, as the source did; with two Samples that centring would
    force r = -1, so the plain profiles are correlated. Returns (DataFrame, centred)."""
    L = np.log1p(per10k(C).to_numpy())
    centred = L.shape[0] >= 3
    if centred:
        L = L - L.mean(0, keepdims=True)
    with np.errstate(invalid="ignore", divide="ignore"):
        R = np.corrcoef(L)
    R = np.atleast_2d(R)
    R = (R + R.T) / 2                                # exactly symmetric
    np.fill_diagonal(R, 1.0)
    return pd.DataFrame(R, index=C.index, columns=C.index), centred


def _sex_genes(names, wanted):
    """Genes of `names` matching `wanted` case-insensitively (mouse Xist, Ddx3y, Eif2s3y ... as well)."""
    w = {x.upper() for x in wanted}
    return [g for g in names if str(g).upper() in w]


def pooled_raw(raw):
    """True when every Sample's raw panel table is identical (one pooled genes_bin_counts.json published under
    every Sample), so it cannot separate Samples."""
    vals = [tuple(sorted((str(g), float(c)) for g, c in d.items())) for d in raw.values()]
    return len(vals) > 1 and len(set(vals)) == 1


def sex_table_raw(raw, male_cpm=5.0, female_cpm=0.5, y_relative=None):
    """Per Sample, XIST (and TSIX) and Y-gene counts per million of the raw panel ({Sample: {gene: count}}).

    Call: 'unknown (no Y gene in panel)' when no Y gene was probed; else 'male' when Y cpm >= male_cpm, 'female'
    when < female_cpm, 'ambiguous (low Y)' between. Imaging panels have a probe background, so with y_relative R a
    'male' whose Y cpm is below R x the median of the upper half of Samples becomes 'female (relative: Y at probe
    background)'. Without R that rule is not applied (the result says so)."""
    rows = []
    for s, d in raw.items():
        T = float(sum(d.values()))
        f = _sex_genes(d, SEX_F)
        y = _sex_genes(d, SEX_Y)
        ycpm = 1e6 * sum(d[g] for g in y) / T if T > 0 else float("nan")
        xcpm = 1e6 * sum(d[g] for g in f) / T if f and T > 0 else float("nan")
        if not y:
            call = "unknown (no Y gene in panel)"
        else:
            call = "male" if ycpm >= male_cpm else ("female" if ycpm < female_cpm else "ambiguous (low Y)")
        rows.append({"sample": s, "total_M": T / 1e6, "XIST_cpm": xcpm, "Y_cpm": ycpm,
                     "F_genes_in_panel": ",".join(f), "Y_genes_in_panel": ",".join(y), "sex_call": call,
                     "source": "raw panel (genes_bin_counts.json)"})
    tab = pd.DataFrame(rows)
    ref = _upper_half_median(tab["Y_cpm"]) if len(tab) else 0.0
    if y_relative is not None and ref > 0:
        m = (tab["sex_call"] == "male") & (tab["Y_cpm"] < y_relative * ref)
        tab.loc[m, "sex_call"] = f"female (relative: Y at probe background, < {y_relative:g}x the male Samples)"
    tab["y_reference_cpm"] = ref
    return tab


def _upper_half_median(v):
    v = sorted(float(x) for x in v if np.isfinite(x))
    return float(np.median(v[len(v) // 2:])) if v else 0.0


def sex_table_pseudobulk(C, y_relative=None):
    """Sex check from the per-Sample model pseudobulk (Samples x genes counts), used when the raw panel is pooled or
    missing. Only a RELATIVE call is possible: with y_relative R a Sample is 'female' when its Y cpm is below R x the
    median of the upper half of Samples and 'male' otherwise, and only when at least one Sample falls below the cut
    (else the cohort may be one sex and the call is unknown). Without R no call is made."""
    genes = list(C.columns)
    f = _sex_genes(genes, SEX_F)
    y = _sex_genes(genes, SEX_Y)
    T = C.sum(axis=1)
    yc = (1e6 * C[y].sum(axis=1) / T) if y else pd.Series(float("nan"), index=C.index)
    xc = (1e6 * C[f].sum(axis=1) / T) if f else pd.Series(float("nan"), index=C.index)
    ref = _upper_half_median(yc) if y else 0.0
    split = bool(y) and y_relative is not None and ref > 0 and bool((yc < y_relative * ref).any())
    rows = []
    for s in C.index:
        if not y:
            call = "unknown (no Y gene in the model)"
        elif y_relative is None:
            call = "not called (relative call needs --y-relative)"
        elif not split:
            call = "unknown (no relative Y split; one-sex cohort?)"
        else:
            call = "female" if yc[s] < y_relative * ref else "male"
        rows.append({"sample": s, "total_M": float(T[s]) / 1e6, "XIST_cpm": float(xc[s]), "Y_cpm": float(yc[s]),
                     "F_genes_in_panel": ",".join(f), "Y_genes_in_panel": ",".join(y), "sex_call": call,
                     "source": "model pseudobulk (raw panel pooled or missing): relative call",
                     "y_reference_cpm": ref})
    return pd.DataFrame(rows)
