"""Choosing among the published K of one Dataset (`cartoagent models qc`): per-Model quality, and what each step to
a larger K buys. Descriptive measures and stated rules; the user chooses K.

The ksuggest rules are cartoagent-lite's (lite/cartoagent_lite/ksuggest.py, ChangHee Lee's; docs/adr/0022): this
module calls them and keeps no copy. The rest is ported from the earlier analysis (PROVENANCE.tsv):

  ksuggest     cartoagent_lite.ksuggest: 6-NN coherence (agreement), noise layers (tiny = near-empty, incoherent,
               artefact), twins (near-duplicate factor pairs of one Model, beta cosine >= distinct_max), seed
               stability (kit.adjusted_rand, and qc_checks.program_match's matched share between seeds of one K)
               and its two K rules (suggest, k_rules), which also judge one published Model per K. The hexagons
               every Model has are k_report.common_hexagons'; nearest neighbours are numpy (nearest.knn). Both stop at
               the first K whose noise layers exceed max(1, noise_max_share * K) and pick the largest passing K.
               Region rule (K_low, tissue regions): coherence >= best - low_coh_tol, twin pairs <= max(1,
               twin_max_share * K) and, with seeds, seed ARI >= best - low_stab_tol. Programs rule (K_fine):
               coherence >= best - fine_coh_tol and, with seeds, matched share >= best - fine_stab_tol; no twin
               rule (sibling programs look alike by design). Coherence and twins get worse as K grows, so the
               region rule usually picks a smaller K than the programs rule.
  kcompare     the earlier code: block coherence (the share of a factor's hexagon variance that survives
               averaging in block_um blocks, corrected for block size), best r of each factor's block map with the
               best single factor of another Model on the SAME hexagons, recon r (greedy sum of a few factors), the
               core / marginal / unstable / ghost classes and, per step lo > hi, kept / split / lost / new.
  kcells       the earlier code: per step lo > hi, on segmented cells and per-molecule labels of every Model, each
               substantial lo factor is KEPT (one child >= kept_share), DISSOLVED (>= dissolved_share to
               non-substantial hi factors), SPLIT (>= 2 children >= split_share each) or SCATTERED; each extra child
               of a split is SEPARATE cells (mixing < mix_separate: a new population), SAME cells (mixing >=
               mix_same: the parent's molecules divided) or PARTLY separate.
  ksel         the earlier code: the screen (informative factors, worst-sample coverage, parsimony: choose), the
               presence controls (map_controls, calls) and the step rule (step_rule): walk up from the smallest K,
               each larger K judged against the last accepted one, accepted when real gain (new substantial hi
               factors + separate-cell children) >= min_gain and >= same-cell partitions, lost substantial mass <=
               max_lost and every Sample keeps >= 1 - max_ghost of its molecules on substantial factors. As in
               the earlier ksel script the K rules do not gate it; an optional gate (step_rule's screen) is the caller's choice.

What is never used: 'tissue owned' (the share of hexagons a factor dominates). Hexagon posteriors flatten as K grows,
so it penalises large K for a property of the decoder (the earlier kcompare script's note); no measure here reads it.

Every threshold is a value of the Parameter file module `models_qc` (MODULE): a flag or --params gives it. The
REQUIRED_KEYS have no code default (ADR 0006); their starting values are in the example Parameter file
EXAMPLE in the repository. CODE_DEFAULTS holds the generic values (a lattice convention, an inherited block size).
"""

import logging
import math
from itertools import combinations

import numpy as np
import pandas as pd

from cartoagent import lite as _lite
from cartoagent.errors import UserFixableError
from cartoagent.params import ParamsRequired

_KS = _lite.load("ksuggest", needs=("k_rules", "twin_pairs", "fit_stats", "suggest", "rule_text"))
_KR = _lite.load("k_report", needs=("common_hexagons",))

log = logging.getLogger("cartoagent")

MODULE = "models_qc"
NOT_MEASURED = "not measured"
SEED_NOT_MEASURED = "not measured (one fit per Model)"

_KSRC = "cartoagent-lite ksuggest.py"
_KC = "earlier kcompare script (not distributed)"
_KL = "earlier kcells script (not distributed)"
_KS2 = "earlier ksel script (not distributed)"

#: Gate values with no code default (ADR 0006): a flag or the Parameter file module `models_qc` gives each, else the
#: command exits 4 naming every missing key. key -> where the earlier starting value came from. The starting values
#: (set by the original authors, checked on one or two datasets) ship only as an example Parameter file in the
#: repository (EXAMPLE), never in the package.
REQUIRED_KEYS = {
    "distinct_max": f"{_KSRC} distinct_max (= qc_checks.COS_MIN); starting value, not derived from a slide",
    "twin_max_share": f"{_KSRC} twin_max_share; starting value",
    "noise_max_share": f"{_KSRC} noise_max_share; starting value",
    "tiny_share": f"{_KSRC} tiny_share (argmax share); starting value",
    "incoh": f"{_KSRC} incoh (own 6-NN coherence); starting value",
    "art_share": f"{_KSRC} art_share (beta share on the artefact genes); starting value",
    "low_coh_tol": f"{_KSRC} low_coh_tol (region rule, K_low); starting value, set it before reading the table",
    "low_stab_tol": f"{_KSRC} low_stab_tol (region rule, K_low: seed ARI); starting value",
    "fine_coh_tol": f"{_KSRC} fine_coh_tol (programs rule, K_fine); starting value, set it before reading the table",
    "fine_stab_tol": f"{_KSRC} fine_stab_tol (programs rule, K_fine: seed matched share); starting value",
    "match_cos_min": f"{_KSRC} match_cos_min (seed matching bar); starting value",
    "min_share": f"{_KC} --min-share (substantial: largest within-Sample mass share)",
    "min_coherence": f"{_KC} --min-coherence (spatially structured)",
    "min_r": f"{_KC} --min-r (one-to-one reproduction: block-map r)",
    "min_cos": f"{_KC} --min-cos (one-to-one reproduction: sqrt gene-profile cosine)",
    "min_recon": f"{_KC} --min-recon (reproduction as a split or merge)",
    "lost_recon": f"{_KC} recon r below which a factor's signal is lost (or a hi factor is new)",
    "min_genes": f"{_KS2} --min-genes (eff_genes floor; the earlier kcompare script uses the same floor)",
    "dup_cos": f"{_KS2} --dup-cos (duplicate of a larger factor)",
    "new_cos": f"{_KS2} --new-cos (no match in the neighbouring K = new / lost)",
    "min_coverage": f"{_KS2} --min-coverage (every Sample on informative factors)",
    "keep_frac": f"{_KS2} --keep-frac (parsimony)",
    "present": f"{_KS2} PRESENT (presence ratio over the negative-control floor)",
    "min_tx": f"{_KL} --min-tx (molecules per cell to judge it; counted on zoom-15 tiles there)",
    "min_cells": f"{_KL} --min-cells (dominated cells in one Sample = substantial; whole Samples of a six-Sample "
                 f"Xenium dataset there)",
    "kept_share": f"{_KL} KEPT (the share one hi factor must take)",
    "split_share": f"{_KL} SPLIT (the share each child must take)",
    "dissolved_share": f"{_KL} DISSOLVED (the share that goes to non-substantial hi factors)",
    "mix_separate": f"{_KL} mixing below this = SEPARATE cells",
    "mix_same": f"{_KL} mixing at or above this = SAME cells",
    "min_gain": f"{_KS2} --min-gain (real gain per step); checked on one Xenium NSCLC multi-sample dataset",
    "max_lost": f"{_KS2} --max-lost (lost substantial mass per step)",
    "max_ghost": f"{_KS2} --max-ghost (worst Sample's molecules off substantial factors)",
}

#: Generic values that stay code defaults: key -> (value, provenance).
CODE_DEFAULTS = {
    "coherence_neighbours": (6, "CONVENTION: the 6 nearest neighbours of a hexagonal lattice (the earlier kit 6-NN)"),
    "block_um": (36.0, f"INHERITED: {_KC} BLOCK_UM (36 um blocks of hexagon centres)"),
}

#: Every key of the module, in report order.
KEYS = (*REQUIRED_KEYS, *CODE_DEFAULTS)

#: The example Parameter file with the earlier starting values (repository path, not shipped in the package).
EXAMPLE = "docs/reference/params/models_qc.example.yaml"

#: INHERITED: the earlier ksel script's sensitivity grid of the step rule (min_gain x max_ghost x max_lost), reported beside the
#: choice. A report, not a gate: the step rule itself uses the values the user gives.
STEP_GRID = ((3, 5, 8), (0.08, 0.10, 0.15), (0.03, 0.05, 0.10))
DOMINANT = 0.5          # CONVENTION (the earlier kcells script): a factor dominates a cell when it holds >= 50% of its molecules
MIX_LO, MIX_HI = 0.2, 0.8   # CONVENTION (the earlier kcells script): a 'mixed' cell has each label at 20-80% of the pair's molecules
MIX_MIN_PAIR = 4        # CONVENTION (the earlier kcells script): cells with >= 4 molecules of the pair enter the mixing index
MIX_MIN_MOLS = 50       # CONVENTION (the earlier kcells script): fewer molecules of the pair -> untested
MIX_MIN_CELLS = 30      # CONVENTION (the earlier kcells script): fewer such cells -> untested
MIX_CAP = 30            # CONVENTION (the earlier kcells script): per-cell totals capped at 30 in the binomial expectation
RECON_MAX, RECON_GAIN, RECON_CAND = 6, 0.01, 40   # CONVENTION (the earlier kcompare script): greedy recon r limits
BLOCK_MIN_HEX = 4       # CONVENTION (the earlier kcompare script): blocks with >= 4 hexagons (tissue, not edge slivers)


def settings(P, flags=None):
    """{key: value} of every module key from a params.Params (flags: {key: option string} read from its args). The
    REQUIRED_KEYS have no default: when any is missing, exit 4 names all of them at once, with the example file."""
    flags = flags or {}
    out, missing = {}, []
    for key in REQUIRED_KEYS:
        try:
            out[key] = P.get(MODULE, key, flag=flags.get(key))
        except ParamsRequired:
            missing.append(f"{MODULE}.{key}" + (f" ({flags[key]})" if key in flags else ""))
    if missing:
        read = f" (read: {', '.join(P.files)})" if P.files else ""
        raise UserFixableError(
            f"models qc needs {len(missing)} value(s) that have no default{read}: {', '.join(missing)}. Give them in "
            f"a Parameter file with --params (flags override it). The earlier starting values, with where each came "
            f"from, are in the repository's {EXAMPLE}: copy it with `cartoagent params init --from {EXAMPLE} -o "
            f"<runbook>/params/models_qc.yaml` and review each value. They were set on one or two other datasets, "
            f"not on yours.")
    for key, (default, prov) in CODE_DEFAULTS.items():
        out[key] = P.get(MODULE, key, flag=flags.get(key), default=default, provenance=prov)
    _fixable(_KS.check_shares, out["noise_max_share"], out["twin_max_share"])
    return out


def _fixable(fn, *args, **kw):
    """Call a cartoagent-lite function; its one-sentence stop (a ValueError, or a TypeError on a value that is not a
    number) becomes exit 4."""
    try:
        return fn(*args, **kw)
    except (ValueError, TypeError) as e:
        raise UserFixableError(str(e)) from None


# =====================================================================================================
# model matrices
# =====================================================================================================

def sqrt_basis(M):
    """counts -> P(gene|factor) -> sqrt -> L2 columns (factor_xk.sqrt_basis)."""
    M = np.asarray(M, np.float64)
    P = M / np.maximum(M.sum(0, keepdims=True), 1e-12)
    V = np.sqrt(P)
    return V / np.maximum(np.linalg.norm(V, axis=0, keepdims=True), 1e-12)


def eff_genes(M):
    """exp(entropy of P(gene|factor)) per column (factor_xk.eff_genes)."""
    M = np.asarray(M, np.float64)
    P = M / np.maximum(M.sum(0, keepdims=True), 1e-12)
    return np.exp(-(P * np.log(np.maximum(P, 1e-300))).sum(0))


# =====================================================================================================
# ksuggest (cartoagent-lite): 6-NN coherence, noise layers, twins, seed stability, the two K rules
# =====================================================================================================

twin_pairs = _KS.twin_pairs      # (max_cos, n near-duplicate pairs, [(a, b, cos)]) of one Model
agreement = _KS.agreement        # (N,) bool: the row's label is a plurality label of its neighbours
rule_text = _KS.rule_text
REGION_RULE = _KS.REGION_RULE
PROGRAMS_RULE = _KS.PROGRAMS_RULE


def hungarian_matched(Ba, Bb, cos_min):
    """(matched pairs at cosine >= cos_min, [(a, b, cos)]) of a one-to-one matching of two Models over the same
    genes (qc_checks.program_match)."""
    g = list(range(len(Ba)))
    m = _lite.load("qc_checks", needs=("program_match",)).program_match(g, Ba, g, Bb, cos_min)
    return int(m["matched"]), m["pairs"]


def adjusted_rand(a, b):
    """ARI of two label vectors (kit.adjusted_rand; loaded when called: kit imports scipy)."""
    return _lite.load("kit", needs=("adjusted_rand",)).adjusted_rand(a, b)


def neighbours(xy, k):
    """(N, k) indices of each row's k nearest other rows (ksuggest.neighbours, numpy)."""
    if len(xy) <= int(k):
        raise UserFixableError(f"{len(xy)} hexagons: a {int(k)}-NN neighbourhood needs more")
    return _KS.neighbours(xy, int(k))


def fit_stats(lab, nbr, B, art_idx, tiny_share, incoh, art_share, distinct_max):
    """(factor rows, coherence, max_cos, twins) of one Model (ksuggest.fit_stats): argmax labels lab (N,) as column
    indices of B (G, K), neighbours nbr. art_idx: row indices of the artefact genes in B; empty = the artefact check
    did not run (artefact_share and artefact are None, noise = tiny or incoherent)."""
    rows, coh, max_cos, n_twins = _KS.fit_stats(lab, nbr, None, B, art_idx, tiny_share, incoh, art_share,
                                                distinct_max)
    if not len(art_idx):
        rows = [dict(r, artefact_share=None, artefact=None) for r in rows]
    return rows, coh, max_cos, n_twins


def suggest(T, stab, stab_tol, coh_tol, noise_max_share, twin_max_share=None):
    """(suggested K or None, [reason per row of T sorted by k]) (ksuggest.suggest). stab None, or a row whose stab
    value is NaN: no stability condition for that row."""
    return _fixable(_KS.suggest, T, stab, stab_tol, coh_tol, noise_max_share, twin_max_share)


def k_rules(T, s):
    """ksuggest's two K rules on T (one row per Model: model, k, coherence, twins, noise and optional seed_ari /
    seed_matched, NaN = not measured) with settings s -> {"region": r, "programs": r}, each r = {rule, pick (the
    largest passing Model, or None), reasons {model: "ok" | the failed conditions}, text} (ksuggest.k_rules)."""
    return _fixable(_KS.k_rules, T, s)


# =====================================================================================================
# kcompare: block coherence and correspondence on the same hexagons
# =====================================================================================================

def blocks(xy, block_um):
    """(sort order, block starts, sizes) of block_um x block_um blocks of hexagon centres."""
    xy = np.asarray(xy, np.float64)
    bx = np.floor(xy[:, 0] / block_um).astype(np.int64)
    by = np.floor(xy[:, 1] / block_um).astype(np.int64)
    b = (bx - bx.min()) * (int(by.max() - by.min()) + 1) + (by - by.min()) if len(xy) else bx
    o = np.argsort(b, kind="stable")
    bs = b[o]
    starts = np.r_[0, np.where(np.diff(bs))[0] + 1] if len(bs) else np.zeros(0, np.int64)
    n = np.diff(np.r_[starts, len(bs)]).astype(np.float64)
    return o, starts, n


def block_means(P, blk):
    o, starts, n = blk
    return np.add.reduceat(np.asarray(P, np.float64)[o], starts, axis=0) / n[:, None]


def block_coherence(xy, P, block_um, min_hex=BLOCK_MIN_HEX):
    """Per factor: (between-block variance share corrected for block size, total variance). 0 = salt-and-pepper
    noise, 1 = smooth territories (the earlier kcompare script's block_coherence)."""
    P = np.asarray(P, np.float64)
    blk = blocks(xy, block_um)
    _o, _s, n = blk
    keep = n >= min_hex
    K = P.shape[1]
    if not keep.any():
        return np.full(K, np.nan), P.var(0)
    means = block_means(P, blk)[keep]
    w = n[keep]
    mu = P.mean(0)
    tot = P.var(0)
    between = (w[:, None] * (means - mu) ** 2).sum(0) / w.sum()
    ratio = between / np.maximum(tot, 1e-18)
    inv_n = float(np.mean(1 / w))       # expected between-block share for spatial white noise
    return np.clip((ratio - inv_n) / (1 - inv_n), 0, 1) if inv_n < 1 else np.full(K, np.nan), tot


def corr_from(Sxy, Sx, Sy, Sxx, Syy, N):
    cov = Sxy / N - np.outer(Sx / N, Sy / N)
    sx = np.sqrt(np.maximum(Sxx / N - (Sx / N) ** 2, 1e-18))
    sy = np.sqrt(np.maximum(Syy / N - (Sy / N) ** 2, 1e-18))
    return cov / np.outer(sx, sy), cov


def recon(C_ab, cov_bb, var_a):
    """Greedy: start from the best-correlated factor of the other Model, add the one that most raises r(a, sum of
    chosen) while the gain is >= RECON_GAIN (at most RECON_MAX). -> (r, [factor indices])."""
    def r_of(kids):
        return C_ab[kids].sum() / np.sqrt(max(var_a * cov_bb[np.ix_(kids, kids)].sum(), 1e-24))
    sd = np.sqrt(np.maximum(np.diag(cov_bb), 1e-24))
    kids = [int(np.argmax(C_ab / sd))]
    best = r_of(kids)
    cand = [int(j) for j in np.argsort(-(C_ab / sd))[:RECON_CAND] if C_ab[j] > 0]
    while len(kids) < RECON_MAX:
        gains = [(r_of(kids + [j]), j) for j in cand if j not in kids]
        if not gains:
            break
        r, j = max(gains)
        if r - best < RECON_GAIN:
            break
        kids.append(j)
        best = r
    return float(best), kids


def reproduced(best_r, prof_cos, recon_r, K, s):
    """(K,) bool: reproduced in at least one other Model (the same test for every Model): best r >= min_r with the
    partner's sqrt gene-profile cosine >= min_cos (one-to-one), or recon r >= min_recon (a split or merge).
    best_r, prof_cos, recon_r: {other model: (K,)}."""
    repro = np.zeros(K, bool)
    for nb in best_r:
        repro |= (((np.asarray(best_r[nb]) >= s["min_r"]) & (np.asarray(prof_cos[nb]) >= s["min_cos"]))
                  | (np.asarray(recon_r[nb]) >= s["min_recon"]))
    return repro


def factor_classes(max_share, coherence, eg, mass, repro, s):
    """{core, marginal, unstable, ghost, substantial}: (K,) bool each (the earlier kcompare script classes).
    core: substantial (max_share >= min_share), coherent (>= min_coherence), eff_genes >= min_genes and reproduced;
    marginal: coherent with enough genes and some mass but not substantial; unstable: substantial and coherent but not
    reproduced; ghost: everything else. 'substantial' (used by the steps) = substantial, coherent, enough genes."""
    subst = np.asarray(max_share) >= s["min_share"]
    coher = np.asarray(coherence) >= s["min_coherence"]
    gen = np.asarray(eg) >= s["min_genes"]
    core = subst & coher & repro & gen
    marginal = ~subst & coher & gen & (np.asarray(mass) > 0)
    unstable = subst & coher & ~repro & gen
    return {"core": core, "marginal": marginal, "unstable": unstable, "ghost": ~(core | marginal | unstable),
            "substantial": subst & coher & gen}


class HexCompare:
    """Accumulates, Sample by Sample, the block maps of every Model on the same hexagons (the earlier kcompare script main loop), then
    gives per factor: mass, within-Sample share, block coherence, best r / prof cos / recon r / children against every
    other Model, and per step lo > hi the kept / split / lost / new counts."""

    def __init__(self, mids, Ks, matrices, block_um):
        self.mids = list(mids)
        self.block_um = float(block_um)
        self.st = {m: {"K": int(Ks[m]), "mass": [], "coh": [], "V": sqrt_basis(matrices[m]),
                       "eg": eff_genes(matrices[m]), "Sx": np.zeros(Ks[m]), "Sxx": np.zeros(Ks[m]),
                       "Sxx_full": np.zeros((Ks[m], Ks[m]))} for m in self.mids}
        self.pairs = list(combinations(self.mids, 2))
        self.X = {p: np.zeros((Ks[p[0]], Ks[p[1]])) for p in self.pairs}
        self.N = 0.0
        self.samples = []

    def add_sample(self, key, xy, P):
        """xy (N, 2) aligned hexagon centres of one Sample; P {model: (N, K)} posteriors on those hexagons."""
        blk = blocks(xy, self.block_um)
        keepb = blk[2] >= BLOCK_MIN_HEX
        if not keepb.any():
            log.warning("models qc: %s has no %g um block with >= %d hexagons; left out of the block maps", key,
                        self.block_um, BLOCK_MIN_HEX)
        w = blk[2][keepb][:, None]
        self.N += float(w.sum())
        Bm = {}
        for m in self.mids:
            x = self.st[m]
            x["mass"].append(np.asarray(P[m], np.float64).sum(0))
            x["coh"].append(block_coherence(xy, P[m], self.block_um)[0])
            if not keepb.any():
                Bm[m] = np.zeros((0, x["K"]))
                continue
            Bm[m] = block_means(P[m], blk)[keepb]
            Bm[m] -= (w * Bm[m]).sum(0) / w.sum()      # centred within the Sample
            x["Sx"] += (w * Bm[m]).sum(0)
            x["Sxx"] += (w * Bm[m] ** 2).sum(0)
            x["Sxx_full"] += (w * Bm[m]).T @ Bm[m]
        for lo, hi in self.pairs:
            if len(Bm[lo]):
                self.X[(lo, hi)] += (w * Bm[lo]).T @ Bm[hi]
        self.samples.append(key)

    def finish(self):
        if self.N <= 0:
            raise UserFixableError("no hexagon block with enough hexagons in any Sample: the block maps are empty "
                                   "(a larger region, or --quick)")
        for m in self.mids:
            x = self.st[m]
            x["mass"] = np.vstack(x["mass"])
            coh = np.vstack(x["coh"])
            x["share"] = x["mass"] / np.maximum(x["mass"].sum(1, keepdims=True), 1e-300)
            w = x["mass"] / np.maximum(x["mass"].sum(0, keepdims=True), 1e-12)
            x["coherence"] = np.nansum(w * np.nan_to_num(coh), 0)
            x["max_share"] = x["share"].max(0)
            x["corr_self"], x["cov_self"] = corr_from(x["Sxx_full"], x["Sx"], x["Sx"], x["Sxx"], x["Sxx"], self.N)
            x["best_r"], x["prof_cos"], x["recon_r"], x["children"] = {}, {}, {}, {}
        for lo, hi in self.pairs:
            L, H = self.st[lo], self.st[hi]
            R, C = corr_from(self.X[(lo, hi)], L["Sx"], H["Sx"], L["Sxx"], H["Sxx"], self.N)
            L["best_r"][hi], H["best_r"][lo] = R.max(1), R.max(0)
            G = L["V"].T @ H["V"]              # gene-profile cosine (sqrt basis)
            L["prof_cos"][hi] = G[np.arange(L["K"]), R.argmax(1)]
            H["prof_cos"][lo] = G[R.argmax(0), np.arange(H["K"])]
            varL, varH = np.diag(L["cov_self"]), np.diag(H["cov_self"])
            rl = [recon(C[i], H["cov_self"], varL[i]) for i in range(L["K"])]
            rh = [recon(C[:, j], L["cov_self"], varH[j]) for j in range(H["K"])]
            L["recon_r"][hi], L["children"][hi] = np.array([r for r, _ in rl]), [k for _, k in rl]
            H["recon_r"][lo], H["children"][lo] = np.array([r for r, _ in rh]), [k for _, k in rh]
        return self

    def classify(self, s):
        """core / marginal / unstable / ghost per factor of every Model (the earlier kcompare script), with settings s."""
        for m in self.mids:
            x = self.st[m]
            x.update(factor_classes(x["max_share"], x["coherence"], x["eg"], x["mass"].sum(0),
                                    reproduced(x["best_r"], x["prof_cos"], x["recon_r"], x["K"], s), s))
        return self

    def factor_class(self, m, k):
        x = self.st[m]
        return ("core" if x["core"][k] else "marginal" if x["marginal"][k] else "unstable" if x["unstable"][k]
                else "ghost")

    def summary(self, m):
        x = self.st[m]
        tot = x["mass"].sum()
        cov = x["share"][:, x["core"]].sum(1)
        out = {f"hex_{c}": int(x[c].sum()) for c in ("core", "marginal", "unstable", "ghost")}
        out["mass_core"] = float(x["mass"][:, x["core"]].sum() / tot) if tot > 0 else float("nan")
        out["worst_sample_core"] = float(cov.min()) if len(cov) else float("nan")
        has = x["mass"].sum(0) > 0
        w = x["mass"].sum(0)
        out["coherence_block"] = float((x["coherence"][has] * w[has]).sum() / w[has].sum()) if has.any() \
            else float("nan")
        return out

    def step(self, lo, hi, s):
        """Kept / split / lost / new of step lo > hi (lo has the smaller K), the earlier kcompare script's steps row."""
        L, H = self.st[lo], self.st[hi]
        sub_lo = L["substantial"]
        mass_lo = L["mass"].sum(0)
        rl, bl = L["recon_r"][hi], L["best_r"][hi]
        kept = sub_lo & (bl >= s["min_r"])
        split = sub_lo & (bl < s["min_r"]) & (rl >= s["min_recon"])
        weak = sub_lo & (bl < s["min_r"]) & (rl >= s["lost_recon"]) & (rl < s["min_recon"])
        lost = sub_lo & (rl < s["lost_recon"])
        newc = H["substantial"] & (H["recon_r"][lo] < s["lost_recon"])
        resplit = H["core"] & (H["best_r"][lo] < s["min_r"]) & (H["recon_r"][lo] >= s["lost_recon"])
        tot = mass_lo.sum()
        sl = mass_lo[sub_lo].sum()
        return {"substantial_lo": int(sub_lo.sum()), "kept_1to1": int(kept.sum()),
                "split_preserved": int(split.sum()), "partly_preserved": int(weak.sum()), "lost": int(lost.sum()),
                "lost_mass": float(mass_lo[lost].sum() / tot) if tot > 0 else 0.0,
                "recon_mass_weighted": float((rl[sub_lo] * mass_lo[sub_lo]).sum() / sl) if sl > 0 else float("nan"),
                "hi_new_substantial": int(newc.sum()), "hi_core_resplit": int(resplit.sum()),
                "hi_core": int(H["core"].sum()),
                "lost_factors": ",".join(str(int(k)) for k in np.where(lost)[0]),
                "new_factors": ",".join(str(int(k)) for k in np.where(newc)[0])}


# =====================================================================================================
# kcells: fates of each step on segmented cells, and the mixing index
# =====================================================================================================

def binom_mixed_prob(n, p, lo=MIX_LO, hi=MIX_HI):
    """P(lo <= X/n <= hi) for X ~ Bin(n, p), vectorised over integer n (small)."""
    n = np.asarray(n)
    out = np.zeros(len(n))
    for m in np.unique(n):
        k = np.arange(m + 1)
        lg = np.array([math.lgamma(m + 1) - math.lgamma(i + 1) - math.lgamma(m - i + 1) for i in k])
        pm = np.exp(lg + k * np.log(max(p, 1e-12)) + (m - k) * np.log(max(1 - p, 1e-12)))
        ok = (k / m >= lo) & (k / m <= hi)
        out[n == m] = pm[ok].sum()
    return out


def mixing(cell, la, a, b, min_pair=MIX_MIN_PAIR):
    """(mixing index, cells used) of labels a, b over cells carrying >= min_pair molecules of the pair: the observed
    share of 'mixed' cells over the share expected if the two labels were drawn at random within the same cells
    (binomial, per-cell totals kept). ~0 = separate populations, ~1 = one population split in two. NaN = untested."""
    cell, la = np.asarray(cell), np.asarray(la)
    sel = (la == a) | (la == b)
    if sel.sum() < MIX_MIN_MOLS:
        return float("nan"), 0
    c = cell[sel]
    isa = (la[sel] == a).astype(np.int64)
    _u, inv = np.unique(c, return_inverse=True)
    na = np.bincount(inv, weights=isa).astype(np.int64)
    ntot = np.bincount(inv).astype(np.int64)
    keep = ntot >= min_pair
    if keep.sum() < MIX_MIN_CELLS:
        return float("nan"), int(keep.sum())
    na, nt, nfull = na[keep], np.minimum(ntot[keep], MIX_CAP), ntot[keep]
    f = na / np.maximum(nfull, 1)
    obs = ((f >= MIX_LO) & (f <= MIX_HI)).mean()
    p = na.sum() / nfull.sum()
    exp = binom_mixed_prob(nt, p).mean()
    return float(obs / max(exp, 1e-9)), int(keep.sum())


def mix_class(mix, s):
    """'untested' (NaN), 'separate' (< mix_separate), 'same' (>= mix_same) or 'partly'."""
    if mix is None or not np.isfinite(mix):
        return "untested"
    return "separate" if mix < s["mix_separate"] else "same" if mix >= s["mix_same"] else "partly"


class CellLabels:
    """Per-molecule labels of every Model with each molecule's cell (the earlier cell-labels script's table), pooled over Samples.

    cell: (N,) int64 cell key, unique across Samples; sample: (N,) int Sample index; labels {model: (N,) int, -1 =
    none}; Ks {model: K}; keys: Sample keys."""

    def __init__(self, cell, sample, labels, Ks, keys):
        self.cell = np.asarray(cell, np.int64)
        self.sample = np.asarray(sample, np.int64)
        self.labels = {m: np.asarray(v, np.int64) for m, v in labels.items()}
        self.Ks = {m: int(k) for m, k in Ks.items()}
        self.keys = list(keys)
        uc, self.cinv = np.unique(self.cell, return_inverse=True)
        self.n_cells = len(uc)
        self.ntot = np.bincount(self.cinv)
        first = np.zeros(len(uc), np.int64)
        first[self.cinv[::-1]] = np.arange(len(self.cinv))[::-1]
        self.csmp = self.sample[first]

    def model_stats(self, s):
        """{model: {dom (S, K) dominated cells, tx (S, K) molecules, substantial (K,) bool}} (the earlier kcells script)."""
        okc = self.ntot >= s["min_tx"]
        S = len(self.keys)
        st = {}
        for m, L in self.labels.items():
            K = self.Ks[m]
            good = L >= 0
            pair = self.cinv[good] * K + L[good]
            u, cnt = np.unique(pair, return_counts=True)
            ci, fi = u // K, u % K
            dom = (cnt / self.ntot[ci] >= DOMINANT) & okc[ci]
            D = np.zeros((S, K), np.int64)
            np.add.at(D, (self.csmp[ci[dom]], fi[dom]), 1)
            tx = np.zeros((S, K), np.int64)
            np.add.at(tx, (self.sample[good], L[good]), 1)
            st[m] = {"dom": D, "tx": tx, "substantial": (D >= s["min_cells"]).any(0)}
        self.cells_judged = int(okc.sum())
        return st

    def summary(self, st, m):
        x = st[m]
        sub = x["substantial"]
        tot = x["tx"].sum(1)
        cov = np.where(tot > 0, x["tx"][:, sub].sum(1) / np.maximum(tot, 1), np.nan)
        i = int(np.nanargmin(cov)) if np.isfinite(cov).any() else 0
        return {"substantial_cells": int(sub.sum()),
                "tx_on_substantial": float(x["tx"][:, sub].sum() / max(x["tx"].sum(), 1)),
                "worst_sample_tx_on_substantial": float(cov[i]) if np.isfinite(cov).any() else float("nan"),
                "worst_sample": self.keys[i] if self.keys else None}

    def step(self, lo, hi, st, s):
        """(step dict, split rows) of step lo > hi: fates of every substantial lo factor and the mixing class of
        each extra child of a split (the earlier kcells script)."""
        Ll, Lh = self.labels[lo], self.labels[hi]
        Kl, Kh = self.Ks[lo], self.Ks[hi]
        good = (Ll >= 0) & (Lh >= 0)
        T = np.zeros((Kl, Kh), np.int64)
        np.add.at(T, (Ll[good], Lh[good]), 1)
        out = T / np.maximum(T.sum(1, keepdims=True), 1)
        inn = (T / np.maximum(T.sum(0, keepdims=True), 1)).T
        sl, sh = st[lo]["substantial"], st[hi]["substantial"]
        cnt = {"KEPT": 0, "SPLIT": 0, "DISSOLVED": 0, "SCATTERED": 0}
        gain = {"separate": 0, "partly": 0, "same": 0, "untested": 0}
        splits, fates = [], {}
        for a in np.where(sl)[0]:
            o = out[a]
            top = int(o.argmax())
            kids = [int(b) for b in np.argsort(-o, kind="stable")[:5] if o[b] >= s["split_share"]]
            ghost = float(o[~sh].sum())
            if o[top] >= s["kept_share"]:
                fate = "KEPT"
            elif ghost >= s["dissolved_share"]:
                fate = "DISSOLVED"
            elif len(kids) >= 2:
                fate = "SPLIT"
            else:
                fate = "SCATTERED"
            cnt[fate] += 1
            fates[int(a)] = fate
            if fate == "SPLIT":
                for b in kids[1:]:
                    mix, n = mixing(self.cinv, Lh, kids[0], b)
                    cls = mix_class(mix, s)
                    if sh[b]:
                        gain[cls] += 1
                    splits.append({"step": f"{lo}>{hi}", "parent": int(a), "main_child": kids[0], "child": b,
                                   "share_main": float(o[kids[0]]), "share_child": float(o[b]),
                                   "child_substantial": bool(sh[b]),
                                   "mixing": None if not np.isfinite(mix) else float(mix), "cells": n,
                                   "class": cls})
        newb = [int(b) for b in np.where(sh)[0] if (inn[b][sl].max() if sl.any() else 0) < 0.5]
        to_ghost = float(T[np.ix_(sl, ~sh)].sum() / max(T[sl].sum(), 1))
        return {"substantial_lo": int(sl.sum()), "fates": cnt, "split_children": gain,
                "new_substantial_hi": len(newb), "new_hi": newb, "fate_of": fates,
                "lo_substantial_tx_to_nonsubstantial_hi": to_ghost}, splits


# =====================================================================================================
# ksel: screen, presence controls, step rule
# =====================================================================================================

def map_controls(rows, genes, M, keys):
    """Each control row -> the factor of this Model carrying the largest mean share of its marker genes. rows carry
    control (negative / positive), samples (comma list of Sample keys) and the marker genes (lift_genes_checked, or
    genes). Returns [(factor, control, sample index, marker share, row)]."""
    gi = {g: i for i, g in enumerate(genes)}
    M = np.asarray(M, np.float64)
    out = []
    for r in rows:
        gl = r.get("lift_genes_checked") or r.get("genes") or ""
        ids = [gi[g.strip()] for g in str(gl).split(",") if g.strip() in gi]
        if not ids:
            raise UserFixableError(f"control {r.get('factor', r.get('control'))}: none of {gl} in the model matrix")
        sh = (M[ids] / np.maximum(M[ids].sum(1, keepdims=True), 1e-12)).mean(0)
        k = int(sh.argmax())
        for smp in str(r["samples"]).split(","):
            smp = smp.strip()
            if smp not in keys:
                raise UserFixableError(f"control samples: '{smp}' is not a Sample here ({', '.join(keys)})")
            out.append((k, r["control"], keys.index(smp), float(sh[k]), r))
    return out


def calls(W, ctrl):
    """Per-Sample floor = max share of that Sample's negatives (leave-one-out for the negatives themselves);
    R = share / floor. W: (S, K) per-Sample factor shares."""
    S = W.shape[0]
    neg = [(k, s) for k, c, s, _, _ in ctrl if c == "negative"]
    fl = np.array([max([W[s, k] for k, ss in neg if ss == s] or [np.nan]) for s in range(S)])
    if np.isnan(fl).any():
        raise UserFixableError("presence controls: a Sample has no negative control")
    R = W / np.maximum(fl[:, None], 1e-12)
    for k, s in neg:
        others = [W[s, kk] for kk, ss in neg if ss == s and kk != k]
        R[s, k] = W[s, k] / max(others) if others else 1.0
    return fl, R


def screen_calls(M, C, s, npres=None):
    """(informative, duplicate, row) of one Model for the screen (the earlier ksel script's evaluate): informative = eff_genes >=
    min_genes, mass > 0, present somewhere (only when npres, the per-factor count of Samples where it is PRESENT, is
    given) and not a duplicate of a larger informative factor (sqrt cosine >= dup_cos). C: (S, K) per-Sample counts
    on each factor (coverage)."""
    M = np.asarray(M, np.float64)
    K = M.shape[1]
    mass = M.sum(0) / max(M.sum(), 1e-300)
    eg = eff_genes(M)
    V = sqrt_basis(M)
    cos = V.T @ V
    np.fill_diagonal(cos, 0)
    ok = (eg >= s["min_genes"]) & (mass > 0)
    if npres is not None:
        ok &= np.asarray(npres) >= 1
    dup = np.zeros(K, bool)       # an ok factor >= dup_cos to a LARGER ok factor
    for k in np.argsort(-mass, kind="stable"):
        if ok[k] and not dup[k]:
            dup |= ok & (cos[k] >= s["dup_cos"]) & (mass < mass[k])
    inf = ok & ~dup
    C = np.asarray(C, np.float64)
    cov = C[:, inf].sum(1) / np.maximum(C.sum(1), 1e-300)
    row = {"informative": int(inf.sum()), "screen_ghost": int(K - inf.sum()),
           "few_genes": int(((eg < s["min_genes"]) | (mass == 0)).sum()),
           "never_present": None if npres is None
           else int(((eg >= s["min_genes"]) & (mass > 0) & (np.asarray(npres) == 0)).sum()),
           "duplicate": int(dup.sum()), "ghost_mass": float(mass[~inf].sum()),
           "coverage_pooled": float(C[:, inf].sum() / max(C.sum(), 1e-300)),
           "coverage_min_sample": float(cov.min()), "coverage_min_sample_index": int(cov.argmin())}
    return inf, dup, row


def choose(summ, min_cov, keep_frac):
    """Screen rule: coverage floor first, then the informative count, then parsimony. summ: rows with model, K,
    informative, coverage_min_sample. Returns (row, rule text)."""
    ok = [x for x in summ if x["coverage_min_sample"] >= min_cov]
    if not ok:                         # nothing meets the floor: best-covered K
        best = max(summ, key=lambda x: x["coverage_min_sample"])
        return best, f"no K keeps every Sample >= {min_cov:.0%} on informative factors; took the best-covered"
    top = max(x["informative"] for x in ok)
    pick = min((x for x in ok if x["informative"] >= keep_frac * top), key=lambda x: x["K"])
    return pick, (f"K with every Sample >= {min_cov:.0%} on informative factors: "
                  f"{', '.join(x['model'] for x in ok)}; most informative among them {top}; "
                  f"smallest with >= {keep_frac:g} x that")


def step_rule(mids, kcmp, kcells, min_gain, max_ghost, max_lost, screen=None, screen_name="K rule"):
    """(chosen model or None, per-comparison rows) (the earlier ksel script's step_rule). Walk up from the smallest K; each larger K is
    compared with the LAST ACCEPTED K (so a factor one K loses but the next recovers does not stop the walk) and
    accepted only if real gain (new substantial hi factors + separate-cell children) >= min_gain and >= same-cell
    partitions, lost substantial mass <= max_lost, and every Sample keeps >= 1 - max_ghost of its molecules on
    substantial factors.

    kcmp: {"steps": [{step "lo>hi", hi_new_substantial, lost, lost_mass}]}; kcells: {"summary": [{model,
    worst_sample_tx_on_substantial}], "steps": {"lo>hi": {split_children {separate, partly, same}, fates
    {DISSOLVED}}}}. screen: optional gate {model: "ok" | reason} (the earlier ksel script had none; None = no gate); a model whose
    screen is not "ok" is never accepted and the walk starts at the smallest model that passes it (None when none
    does). screen_name names the gate in the rejection reasons."""
    cst = {r["step"]: r for r in kcmp["steps"]}
    worst = {r["model"]: r["worst_sample_tx_on_substantial"] for r in kcells["summary"]}
    if screen is not None:
        passing = [m for m in mids if screen.get(m) == "ok"]
        if not passing:
            return None, []
        start = mids.index(passing[0])
    else:
        start = 0
    cur, rows = mids[start], []
    for hi in mids[start + 1:]:
        c, k = cst[f"{cur}>{hi}"], kcells["steps"][f"{cur}>{hi}"]
        sc = k["split_children"]
        real = int(c["hi_new_substantial"]) + sc["separate"]
        ghost = 1 - worst[hi]
        why = []
        if screen is not None and screen.get(hi) != "ok":
            why.append(f"{screen_name}: {screen.get(hi)}")
        if real < min_gain:
            why.append(f"real gain {real} < {min_gain}")
        if real < sc["same"]:
            why.append(f"same-cell partitions {sc['same']} > real gain {real}")
        if float(c["lost_mass"]) > max_lost:
            why.append(f"lost substantial mass {float(c['lost_mass']):.1%} > {max_lost:.0%}")
        if ghost > max_ghost:
            why.append(f"worst sample {ghost:.1%} of transcripts off substantial factors > {max_ghost:.0%}")
        rows.append({"step": f"{cur}>{hi}", "new_substantial": int(c["hi_new_substantial"]),
                     "separate_cell_children": sc["separate"], "partly_separate": sc["partly"],
                     "same_cell_children": sc["same"], "real_gain": real,
                     "lost_substantial": int(c["lost"]), "lost_mass": float(c["lost_mass"]),
                     "dissolved_cells": k["fates"]["DISSOLVED"],
                     "worst_sample_off_substantial_hi": round(ghost, 4),
                     "accepted": not why, "why_not": "; ".join(why)})
        if not why:
            cur = hi
    return cur, rows


def step_text(min_gain, max_ghost, max_lost, first):
    return (f"step rule: walk up from {first}, each K against the last accepted; accept when real gain (new "
            f"substantial + separate-cell children) >= {min_gain} and >= same-cell partitions, lost substantial "
            f"mass <= {max_lost:.0%}, every sample <= {max_ghost:.0%} off substantial factors")


def step_sensitivity(mids, kcmp, kcells, screen=None, grid=STEP_GRID, screen_name="K rule"):
    """The step rule's choice on the earlier ksel script's 27-setting grid: [{min_gain, max_ghost, max_lost, chosen}]."""
    out = []
    for mg in grid[0]:
        for gh in grid[1]:
            for lm in grid[2]:
                out.append({"min_gain": mg, "max_ghost": gh, "max_lost": lm,
                            "chosen": step_rule(mids, kcmp, kcells, mg, gh, lm, screen=screen,
                                                     screen_name=screen_name)[0]})
    return out


# =====================================================================================================
# reading hexagons and molecules
# =====================================================================================================

def _dedup_xy(xy, *arrays, digits=2):
    key = np.round(np.asarray(xy, np.float64), digits)
    _u, idx = np.unique(key, axis=0, return_index=True)
    idx = np.sort(idx)
    return (xy[idx],) + tuple(a[idx] for a in arrays)


def align_hexes(frames):
    """{model: (xy, P, lab)} of one Sample -> (xy, {model: P}, {model: lab}) on the hexagons every Model has
    (k_report.common_hexagons: the first Model's centres, each other Model's nearest centre within a quarter of the
    hexagon spacing). Raises when fewer than half of the first Model's hexagons are found in another Model."""
    xy, idx = _fixable(_KR.common_hexagons, {m: f[0] for m, f in frames.items()})
    return xy, {m: frames[m][1][idx[m]] for m in frames}, {m: frames[m][2][idx[m]] for m in frames}


def hex_frame(df, K):
    """(xy, P (N, K), lab (N,)) of a load_hexes frame: posteriors of factor columns 0..K-1, label = topK."""
    from cartoagent import domains as D
    if not len(df):
        return np.zeros((0, 2)), np.zeros((0, K)), np.zeros(0, np.int64)
    xy, P, ids, lab = D.hex_arrays(df)
    if len(ids) != K or list(ids) != list(range(K)):
        full = np.zeros((len(xy), K))
        full[:, ids] = P
        P = full
        lab = ids[lab]
    xy, P, lab = _dedup_xy(xy, np.asarray(P, np.float64), np.asarray(lab, np.int64))
    return xy, P, lab


def dedup_roi_molecules(df):
    """Drop the second and later copies of a molecule that several overlapping ROIs extracted (load_molecules gives
    one row per ROI): a row is kept only when its ROI is the first ROI that holds its (x, y, gene, cell_id). Rows
    repeated within one ROI are left alone."""
    if not len(df) or "roi" not in df.columns or df["roi"].nunique() < 2:
        return df
    key = [c for c in ("x", "y", "gene", "feature", "cell_id") if c in df.columns]
    roi = df["roi"].astype(str).to_numpy()
    first = df[key].assign(_roi=roi).groupby(key, sort=False, observed=True, dropna=False)["_roi"].transform("first")
    return df[roi == first.to_numpy()]


def molecule_labels(df, mids, sample_index, cell_offset):
    """(cell keys, Sample index, {model: labels}) of one Sample's molecule table: molecules in a cell only, each
    Model's top label <model>_K1 (-1 = none). A molecule extracted by several overlapping ROIs counts once."""
    from cartoagent.molecules import NO_CELL
    if "cell_id" not in df.columns:
        return np.zeros(0, np.int64), np.zeros(0, np.int64), {m: np.zeros(0, np.int64) for m in mids}
    df = dedup_roi_molecules(df)
    cid = df["cell_id"].astype(str)
    inc = ~cid.isin(NO_CELL).to_numpy()
    codes, _uniq = pd.factorize(cid[inc])
    cells = codes.astype(np.int64) + int(cell_offset)
    labels = {}
    for m in mids:
        col = f"{m}_K1"
        if col not in df.columns:
            raise UserFixableError(f"the molecule Extract has no {col}: {m} has no decode Layer in the genes PMTiles")
        labels[m] = pd.to_numeric(df[col], errors="coerce").fillna(-1).to_numpy(np.int64)[inc]
    return cells, np.full(len(cells), sample_index, np.int64), labels


def fmt(v, d=4):
    """A TSV cell: None / NaN -> 'not measured', floats rounded."""
    if v is None:
        return NOT_MEASURED
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, (float, np.floating)):
        return NOT_MEASURED if not np.isfinite(v) else round(float(v), d)
    return v
