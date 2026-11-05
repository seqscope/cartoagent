"""Tree regions: Tissue regions cut from a per-section Ward tree on a consensus of the domain-seed fits, grouped into
slide-wide classes by the kit's gap rule. The `--regions tree` route of the tissue-domain pipeline; library only.

Ported from carto-ops cartoops/tree_regions.py (see PROVENANCE.tsv). Every value tuned on one dataset comes from a
Parameter file or an explicit argument (docs/adr/0006-parameter-files.md, module ``tree_regions``; the in-tissue cut
is ``peel.dense_frac`` and the class cut reads the kit gap-rule keys ``kit.band``, ``kit.band_min``,
``kit.gap_sides_frac``, ``kit.gap_ratio``). A missing value raises params.ParamsRequired (exit 4) before any file is
read or written. Without technical gene names the technical-factor detector is UNMEASURED: nothing is excluded and the
report says so, never "none found".

Steps
  1 consensus   the seed fits (results.tsv + model.tsv per seed, K factors each) joined onto the hex-file rows; each
                seed's factors matched to seed 1's by Hungarian assignment on the cosine of their gene profiles (each
                factor's gene weights / their sum, L2-normalised); the consensus is the mean of the aligned posteriors.
                seed_agreement records each match's profile cosine and posterior r, and refuses a seed whose median
                is below tree_regions.align_refuse. One seed: the consensus is that seed and seed agreement is
                "not measured". Technical factors (at least tech_min_hits of the top tech_top model genes match the
                tech_genes regex or tech_extra, AND one Tissue section holds >= tech_section_share of their usage,
                concentrated there tech_section_enrich-fold) are dropped and the rows renormalised.
  2 in-tissue   molecules >= peel.dense_frac x the mean of the row's Tissue section.
  3 tree        per Tissue section, one connectivity-constrained Ward tree (written here; no scikit-learn) on the sqrt of
                the row-normalised consensus over its in-tissue rows; merges only between clusters linked within
                LINK x pitch, so each connected piece of tissue is one tree fragment. Sections with fewer than
                tree_regions.min_section_rows in-tissue rows get no tree and are reported.
  4 lambda path area-weighted cost-complexity pruning on the grid np.logspace(*tree_regions.lams_logspace)
                (um^2 x squared Hellinger per region): a node is kept when its own cost E + lambda is no worse than its
                children's best; E sums hexagon area x Ward merge cost. The regions of one lambda are kept subtrees
                (contiguous, disjoint, exhaustive over the tree rows) and nest across lambda.
  5 harmonize   at every lambda the regions of >= tree_regions.min_region_um2 are profiled by their mean consensus
                composition and grouped into classes by the kit's gap rule (own-section nearest neighbour) and its
                cross-section variant for serial sections (the higher cut wins; which rule set the cut, both cuts and
                both band counts are written per lambda). More than tree_regions.maxreg regions, or no clean cut: no
                classes at that lambda.
  6 choose      the LARGEST (coarsest) lambda with a clean cut and >= min_classes classes, or the clean-cut lambda whose
                class count is nearest a target (target_classes), or a lambda given on the grid.
  7 describe    per class: hexagons, regions, Tissue sections, top consensus factors, top background-subtracted genes.

Output contract of run_tree (what the pipeline reads; <out> defaults to <kit_dir>/../tree):
  <out>/lambda_path.tsv          one row per grid lambda, columns LAMBDA_COLS:
                                 lam regions kept_regions cut classes status rule own_cut own_band cross_cut cross_band
                                 (lam written %.6g; status "cut 0.xxx, N classes" | "no clean cut" | "too many regions (N)")
  <out>/tree_report.json         outcome ("chosen" | "NO-CLEAN-CUT" | "needs-choice"), chosen_lam (null unless chosen),
                                 chosen_tag, chosen_status, cut, classes, cut_rule, neighbour_lams, files {tag: {rows,
                                 beds, classes, status}}, excluded_factors, technical_status, technical_candidates,
                                 seed_alignment ("not measured (one seed)" with one seed), sections_skipped, n_rows,
                                 n_intissue, n_sections, settings, gates (every Parameter value with its origin)
  <out>/tree_<lam>_rows.npz      x, y float32, bed int32 (class id or -1), intissue bool, round int8 zeros: one row per
                                 hex-file row, in hex-file order (the peel's region-file format)
  <out>/tree_<lam>_beds.tsv      bed stable n_hex n_rows n_sections top_factors top_genes: one stable row per class
  <out>/classes_<lam>.tsv        class n_hex n_regions n_sections sections top_factors top_genes
  <out>/tree.provenance.json     inputs, outputs and gates (tools.write_provenance)
  Region files are written for the chosen lambda and its two grid neighbours (a neighbour without a clean cut has no
  classes; its status is in `files`). <lam> is lam_tag(lambda): the value with no decimals ("4642"). The pipeline uses
  the chosen pair (`rows`, `beds` of the returned dict, or files[chosen_tag] of the report) in place of the peel's draw
  of record. NO-CLEAN-CUT at every lambda is a completed result: lambda_path.tsv and tree_report.json are written,
  no region file is, and run_tree returns outcome "NO-CLEAN-CUT". A fixed lambda (lam=N) without a clean cut is the
  same completed result (the report adds fixed_lam and clean_cut_lams, the lambdas that do cut). Clean cuts that never
  reach min_classes under lam='auto' exit 3 (LambdaChoice, choices = the clean-cut lambdas) after both files are
  written.

Inputs of run_tree: a `fit prep` directory (hexgrid.prep_paths: hex.txt, hex.json, hex.feature.stats.tsv; coordinates
in Catalog units, the pitch from hex.json) and the kit directory, whose seeds.tsv (role, path, ...) lists the seed
results in order, the reference first; each seed's model is its results path with `.results.tsv` replaced by
`.model.tsv` (the names `fit lda` and `fit prep` write). `seeds=[(results, model), ...]` overrides the list.
"""
import json
import logging
import math
import os
import re
import time
from fractions import Fraction
from pathlib import Path

import numpy as np

from cartoagent import hexgrid, params as PM, tools
from cartoagent.errors import AmbiguousError, UserFixableError
from cartoagent.tissue import kit, peel

log_ = logging.getLogger("cartoagent")

# Lattice geometry, the same on every dataset (PHYSICAL), in units of the pitch p: on a hexagonal lattice the six nearest
# neighbours sit at 1 p and the next ring at sqrt(3) p = 1.73 p.
LINK = 1.6               # tree adjacency: rows within LINK x pitch = exactly the first ring (1 p < 1.6 p < 1.73 p)
RESULTS_JOIN = 0.6       # a results row joins its hex row within this x pitch (two hex centres are >= 1 p apart)
MOD = "tree_regions"     # the Parameter-file module this file reads
REQUIRED_KEYS = ("lams_logspace", "min_region_um2", "maxreg", "min_section_rows", "missing_max", "align_min",
                 "align_refuse")
TECH_NUM_KEYS = ("tech_top", "tech_min_hits", "tech_section_share", "tech_section_enrich")
GAP_KEYS = ("band", "band_min", "gap_sides_frac", "gap_ratio")      # module kit: the gap rule the class cut uses
CUT_INFO = ("rule", "own_cut", "own_band", "cross_cut", "cross_band")
LAMBDA_COLS = ("lam", "regions", "kept_regions", "cut", "classes", "status") + CUT_INFO
NOT_MEASURED_ONE_SEED = "not measured (one seed)"


class TreeError(UserFixableError, ValueError):
    """A tree input or setting the user can fix (exit 4)."""


class LambdaChoice(AmbiguousError, ValueError):
    """Clean cuts exist but none reaches min_classes: ask the user (exit 3; choices = the clean-cut lambdas)."""


class _NotGiven:
    """Sentinel: an argument the caller did not give (distinct from an explicit None)."""

    def __repr__(self):
        return "NOT_GIVEN"


NOT_GIVEN = _NotGiven()


# ------------------------------------------------------------------ settings ----------------------------------------
def _params(P):
    if P is None:
        return PM.Params.none()
    if isinstance(P, PM.Params):
        return P
    return PM.load(P)                                     # a path or a list of paths


def lams_from_spec(spec):
    """The lambda grid np.logspace(start, stop, num) from tree_regions.lams_logspace [start, stop, num]."""
    if not (isinstance(spec, (list, tuple)) and len(spec) == 3):
        raise TreeError(f"{MOD}.lams_logspace: [start, stop, num] for np.logspace, got {spec!r}")
    return np.logspace(float(spec[0]), float(spec[1]), int(spec[2]))


def settings(P):
    """Every required tree_regions value at once (ParamsRequired, exit 4, names the first missing one), plus `lams`."""
    P = _params(P)
    s = {k: P.get(MOD, k) for k in REQUIRED_KEYS}
    s["lams"] = lams_from_spec(s["lams_logspace"])
    return s


def gap_params(P):
    """The kit gap-rule values the class cut reads (module kit): {band (lo, hi), band_min, gap_sides_frac, gap_ratio}."""
    P = _params(P)
    g = {k: P.get("kit", k) for k in GAP_KEYS}
    band = g["band"]
    if not (isinstance(band, (list, tuple)) and len(band) == 2 and float(band[0]) < float(band[1])):
        raise TreeError(f"kit.band: [low, high] with low < high, got {band!r}")
    g["band"] = (float(band[0]), float(band[1]))
    return g


def dense_frac(P):
    """The in-tissue cut peel.dense_frac (a share of the Tissue section's mean molecules per row)."""
    return float(_params(P).get("peel", "dense_frac"))


def tech_matches(tech, genes):
    """The model genes the technical-factor detector's declared names hit: re.search(regex) or a member of extra."""
    rx = re.compile(tech["regex"]) if tech["regex"] is not None else None
    extra = set(tech["extra"])
    return [g for g in genes if g in extra or (rx is not None and rx.search(g))]


def tech_settings(P, regex=None, extra=NOT_GIVEN, need=True):
    """The technical-factor detector's settings: regex / extra given win, else tree_regions.tech_genes / tech_extra
    (extra NOT_GIVEN = the Parameter file's; an explicit None = no extra genes). Neither declared, or only an empty list:
    UNMEASURED (no gene names, the detector cannot run). need: the numeric keys TECH_NUM_KEYS are required
    (ParamsRequired); need False reads them as UNMEASURED when absent. -> dict(regex, extra, top, min_hits, max_share,
    min_enrich) or params.UNMEASURED."""
    P = _params(P)
    rx = P.get(MOD, "tech_genes", flag=("--tech-regex", regex), default=PM.UNMEASURED)
    if extra is NOT_GIVEN:
        ex = P.get(MOD, "tech_extra", default=PM.UNMEASURED)
    else:
        ex = P.get(MOD, "tech_extra", flag=("--tech-extra", [] if extra is None else extra), default=PM.UNMEASURED)
    if PM.is_unmeasured(rx) and PM.is_unmeasured(ex):
        return PM.UNMEASURED
    if not PM.is_unmeasured(ex) and (isinstance(ex, str) or not all(isinstance(g, str) for g in ex)):
        raise TreeError(f"tech_extra: a list of gene names, got {ex!r}")
    rx = None if PM.is_unmeasured(rx) else rx
    ex = () if PM.is_unmeasured(ex) else tuple(ex)
    if rx is None and not ex:
        return PM.UNMEASURED
    num = {k: (P.get(MOD, k) if need else P.get(MOD, k, default=PM.UNMEASURED)) for k in TECH_NUM_KEYS}
    if rx is not None:
        try:
            re.compile(rx)
        except re.error as e:
            raise TreeError(f"tech_genes: not a regular expression ({e}): {rx!r}") from None
    return dict(regex=rx, extra=ex, top=num["tech_top"], min_hits=num["tech_min_hits"],
                max_share=num["tech_section_share"], min_enrich=num["tech_section_enrich"])


def hex_area_um2(pitch_um):
    """Hexagon area (um^2) on a lattice of pitch pitch_um: sqrt(3)/2 x p^2."""
    return math.sqrt(3) / 2 * float(pitch_um) ** 2


def lam_tag(lam):
    """The lambda as written in file names: no decimals."""
    return f"{float(lam):.0f}"


def grid_index(lam, lams):
    """Index of lambda on the grid (its value or its file-name tag); None when off the grid."""
    lam = float(lam)
    hit = [i for i, v in enumerate(lams) if math.isclose(v, lam, rel_tol=1e-6) or lam_tag(v) == lam_tag(lam)]
    return hit[0] if hit else None


# ------------------------------------------------------------------ the kit gap rule --------------------------------
# The class cut is the kit's gap rule (tissue.kit.gap_rule / gap_cut / band_count / kit_classes). The tree passes only
# the four gap values it read (gap_params), as the kit-parameter dict the kit functions accept, so a tree run needs
# kit.band, band_min, gap_sides_frac and gap_ratio but not the kit's other keys.
sqrt_cosine = kit.sqrt_cosine
nn_cosines = kit.nn_cosines
kit_classes = kit.kit_classes
adjusted_rand = kit.adjusted_rand


def _kit_gap(gap):
    return {**gap, "_module": kit.MODULE}


def band_count(pv, gap):
    """Regions whose nearest-neighbour cosine is in the gap rule's search band kit.band."""
    return kit.band_count(np.asarray(pv, np.float64), params=_kit_gap(gap))


def gap_rule(pv, gap, log=None):
    """kit.gap_rule with the gap values gap (gap_params): cut or None from nearest-neighbour cosines sorted DESCENDING."""
    return kit.gap_rule(np.asarray(pv, np.float64), log, params=_kit_gap(gap))


def gap_cut(prof, gap, sections=None, log=None):
    """kit.gap_cut with the gap values gap: (cut or None, C = sqrt_cosine(prof)), each region's nearest neighbour within
    its own Tissue section when sections are given."""
    return kit.gap_cut(np.asarray(prof, np.float64), log, sections, params=_kit_gap(gap))


# ------------------------------------------------------------------ 1 consensus -------------------------------------
def _l2(A):
    return A / np.maximum(np.linalg.norm(A, axis=1, keepdims=True), 1e-300)


def consensus(P, M):
    """P: list of (N, K) seed posteriors on the same rows; M: list of (K, G) factor profiles. Seed k's columns are matched
    to seed 1's by Hungarian assignment on the cosine of the L2-normalised profiles. One seed: that seed.
    -> (C = mean of the aligned posteriors, perms: perms[k][j] = the seed-k column placed at seed-1 column j)."""
    from scipy.optimize import linear_sum_assignment
    assert len(P) == len(M) and len(P) >= 1, f"{len(P)} posteriors for {len(M)} models"
    N, K = P[0].shape
    for s, (p, m) in enumerate(zip(P, M)):
        assert p.shape == (N, K), f"seed {s + 1}: posteriors {p.shape}, seed 1 {(N, K)}"
        assert m.shape[0] == K and m.shape[1] == M[0].shape[1], f"seed {s + 1}: model {m.shape}, seed 1 {M[0].shape}"
    C = np.asarray(P[0], np.float64).copy()
    perms = [np.arange(K)]
    ref = _l2(M[0])
    for s in range(1, len(P)):
        i, j = linear_sum_assignment(-(ref @ _l2(M[s]).T))
        perm = np.empty(K, np.int64)
        perm[i] = j
        C += np.asarray(P[s], np.float64)[:, perm]
        perms.append(perm)
    return C / len(P), perms


def seed_agreement(P, M, perms, *, floor, refuse, log=None):
    """How well each seed's matched factors agree with seed 1's: cos = the cosine of the matched gene profiles, r = the
    Pearson r of the matched posterior columns over the rows (a seed whose results and model are not one fit matches
    well on profiles and badly here). Factors below `floor` (tree_regions.align_min) on either are logged; a seed whose
    median cos or median r is below `refuse` (tree_regions.align_refuse) is refused (TreeError).
    -> {"seed<k>": {perm, cos, r, below}} for k >= 2; NOT_MEASURED_ONE_SEED with one seed."""
    if len(P) < 2:
        return NOT_MEASURED_ONE_SEED
    out = {}
    ref = _l2(M[0])
    for s in range(1, len(P)):
        perm = np.asarray(perms[s])
        cos = (ref * _l2(M[s])[perm]).sum(1)
        a, b = np.asarray(P[0], np.float64), np.asarray(P[s], np.float64)[:, perm]
        a, b = a - a.mean(0), b - b.mean(0)
        r = (a * b).sum(0) / np.maximum(np.sqrt((a * a).sum(0) * (b * b).sum(0)), 1e-300)
        below = [int(j) for j in np.flatnonzero((cos < floor) | (r < floor))]
        out[f"seed{s + 1}"] = dict(perm=perm.tolist(), cos=[round(float(v), 4) for v in cos],
                                   r=[round(float(v), 4) for v in r], below=below)
        if log and below:
            log(f"seed {s + 1}: {len(below)} matched factor(s) below {floor} (profile cosine or posterior r): "
                f"seed-1 factors {below}")
        if np.median(cos) < refuse or np.median(r) < refuse:
            raise TreeError(f"seed {s + 1}: its factors do not match seed 1's (median profile cosine "
                            f"{np.median(cos):.2f}, median posterior r {np.median(r):.2f}; refused below {refuse}): "
                            f"another fit, or the models not in the order of the results")
    return out


read_hex_index = kit.read_hex_index      # (keys, x, y, molecules) per hex.txt row, in file order


def load_seeds(results, models, hx, hy, tol, *, k=None, missing_max, log=None):
    """Each seed's results.tsv joined onto the hex rows (hx, hy) within tol coordinate units (hexgrid.kdtree_join), and
    its model.tsv. Hex rows without a result row get zeros and are counted; more than missing_max
    (tree_regions.missing_max) of the hex rows missing, or of a seed's result rows off the hex rows, is refused. k None:
    seed 1's factor count. Model genes must be the same, in the same order, in every seed.
    -> (P list of (N, k), M list of (k, G) factor profiles, genes)."""
    if len(results) != len(models) or not results:
        raise TreeError(f"{len(results)} results files for {len(models)} models")
    n = len(hx)
    P, M, genes = [], [], None
    for s, (rpath, mpath) in enumerate(zip(results, models)):
        res = hexgrid.read_results(rpath)
        xy, R, fid = res.xy, np.asarray(res.theta, np.float64), res.factors
        if k is None:
            k = R.shape[1]
        if R.shape[1] != k or not np.array_equal(fid, np.arange(k)):
            raise TreeError(f"{rpath}: not a K={k} fit (factor columns {fid[:6].tolist()}..., {R.shape[1]} in all)")
        try:
            ii, ok, _ = hexgrid.kdtree_join(hx, hy, xy[:, 0], xy[:, 1], tol)
        except hexgrid.HexgridError as e:
            raise TreeError(f"{rpath}: {e} (two result rows within {tol} coordinate units of one hex row: "
                            f"another lattice?)") from None
        off = int((~ok).sum())
        if off > missing_max * len(ok):
            raise TreeError(f"{rpath}: {off} of {len(ok)} result rows are not on a hex row within {tol} coordinate "
                            f"units")
        p = np.zeros((n, k))
        p[ii[ok]] = R[ok]
        miss = n - int(ok.sum())
        if miss > missing_max * n:
            raise TreeError(f"{rpath}: {miss} of {n} hex rows ({miss / n:.1%}) have no result row "
                            f"(> {missing_max:.0%})")
        with open(mpath) as fh:                     # read_model falls back to columns 1..k: check the header first
            hdr = fh.readline().rstrip("\n").split("\t")
        fcols = [c for c in hdr[1:] if c.strip().lstrip("-").isdigit()]
        if fcols != [str(i) for i in range(k)]:
            raise TreeError(f"{mpath}: not a K={k} model (factor columns {fcols[:6]}..., {len(fcols)} in all)")
        g, B = hexgrid.read_model(mpath, k)
        if genes is None:
            genes = g
        elif g != genes:
            raise TreeError(f"{mpath}: model genes differ from seed 1's ({len(g)} vs {len(genes)} genes, or another "
                            f"order)")
        colsum = B.sum(0)
        if (colsum <= 0).any():
            raise TreeError(f"{mpath}: factor(s) {np.flatnonzero(colsum <= 0).tolist()} have no gene weight")
        P.append(p)
        M.append((B / colsum).T)
        if log:
            log(f"seed {s + 1}: {int(ok.sum()):,} result rows on {n:,} hex rows; {miss} hex rows without a result; "
                f"{off} result rows off the hex rows")
    return P, M, genes


def technical_factors(C, sec, genes, M1, *, regex, extra, top, min_hits, max_share, min_enrich, detail=False):
    """Consensus factors (seed-1 ids) that are technical: at least min_hits of the factor's top `top` genes (M1: seed 1's
    (K, G) profiles) match `regex` or are in `extra`, AND one Tissue section holds at least max_share of its usage AND
    the factor is concentrated there: that section's usage share >= min_enrich x its row share, or the usage outside it
    <= its row share outside / min_enrich (a factor confined to a section holding most rows). A factor used evenly by
    two sections is kept. One section -> [] (a section-specific factor cannot be told apart). detail -> (ids, {factor:
    hits, section, usage_shares, row_shares, enrichment, depletion, excluded}) for every factor reaching min_hits."""
    sec = np.asarray(sec)
    assert len(sec) == len(C), f"sections: one id per row ({len(C)}), got {len(sec)}"
    assert M1.shape == (C.shape[1], len(genes)), f"model {M1.shape} vs {C.shape[1]} factors x {len(genes)} genes"
    us = np.unique(sec)
    if len(us) < 2:
        return ([], {}) if detail else []
    rx = re.compile(regex) if regex is not None else None
    tech = np.array([(rx is not None and bool(rx.search(g))) or g in extra for g in genes])
    tot = C.sum(0)
    per = np.vstack([C[sec == q].sum(0) for q in us]) / np.maximum(tot, 1e-300)       # (S, K) usage share
    rows = np.array([(sec == q).sum() for q in us], np.float64) / len(sec)             # (S,) row share
    top_s = per.argmax(0)
    out, info = [], {}
    for f in range(C.shape[1]):
        hits = int(tech[np.argsort(-M1[f], kind="stable")[:top]].sum())
        if hits < min_hits or tot[f] <= 0:
            continue
        q = int(top_s[f])
        enrich = float(per[q, f] / rows[q])
        deplete = float((1 - rows[q]) / max(1 - per[q, f], 1e-300))
        ex = bool(per[q, f] >= max_share and max(enrich, deplete) >= min_enrich)
        if ex:
            out.append(int(f))
        info[int(f)] = dict(hits=hits, section=int(us[q]), usage_shares=[round(float(v), 4) for v in per[:, f]],
                            row_shares=[round(float(v), 4) for v in rows], enrichment=round(enrich, 3),
                            depletion=round(min(deplete, 1e6), 3), excluded=ex)
    return (out, info) if detail else out


def drop_factors(C, ex):
    """C with the columns ex zeroed and every row renormalised (floor 1e-12)."""
    C = np.array(C, np.float64, copy=True)
    if len(ex):
        C[:, list(ex)] = 0.0
    return C / np.maximum(C.sum(1, keepdims=True), 1e-12)


# ------------------------------------------------------------------ 2 in tissue -------------------------------------
def in_tissue(tot, sec, frac):
    """peel.in_tissue: rows with molecules >= frac (peel.dense_frac) x the mean molecules per row of their Tissue
    section; the cut per section."""
    return peel.in_tissue(np.asarray(tot, np.float64), np.asarray(sec, np.int64), frac)


# ------------------------------------------------------------------ 3 the tree --------------------------------------
def ward_tree(X, xy, link_radius):
    """Connectivity-constrained Ward tree. -> one fragment per connected component of the link_radius pair graph of xy:
    (rows (m,) int64 into X, children (m-1, 2) int64, dist (m-1,)). Only clusters joined by an edge are merged; the cost
    of a merge is na nb / (na + nb) ||mu_a - mu_b||^2 and dist = sqrt(2 cost) (scipy's Ward heights, so the sum of
    dist^2 / 2 is the fragment's total sum of squares). Children use scipy ids: leaves 0..m-1, merge s -> m + s.
    Fragments of 1-2 rows have no merges. Merges come off a heap of adjacent pairs (stale entries skipped)."""
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree
    X = np.asarray(X, np.float64)
    xy = np.asarray(xy, np.float64)
    n = len(X)
    assert xy.shape == (n, 2), f"xy {xy.shape} for {n} rows"
    if n == 0:
        return []
    pr = cKDTree(xy).query_pairs(r=float(link_radius), output_type="ndarray")
    A = csr_matrix((np.ones(2 * len(pr)), (np.r_[pr[:, 0], pr[:, 1]], np.r_[pr[:, 1], pr[:, 0]])), shape=(n, n))
    nf, fr = connected_components(A, directed=False)
    order = np.argsort(fr, kind="stable")
    bounds = np.r_[0, np.cumsum(np.bincount(fr, minlength=nf))]
    out = []
    for f in range(nf):
        rows = order[bounds[f]:bounds[f + 1]]
        m = len(rows)
        if m < 3:
            out.append((rows.astype(np.int64), np.zeros((0, 2), np.int64), np.zeros(0)))
            continue
        sub = A[rows][:, rows].tocsr()
        ch, d = _ward_component(X[rows], sub)
        out.append((rows.astype(np.int64), ch, d))
    return out


def _ward_component(X, adj):
    import heapq
    m, D = X.shape
    size = np.zeros(2 * m - 1)
    size[:m] = 1.0
    mu = np.zeros((2 * m - 1, D))
    mu[:m] = X
    alive = np.zeros(2 * m - 1, bool)
    alive[:m] = True
    nbr = [set(adj.indices[adj.indptr[i]:adj.indptr[i + 1]].tolist()) for i in range(m)]
    heap = []
    for i in range(m):
        js = np.array([j for j in nbr[i] if j > i], np.int64)
        if len(js):
            c = 0.5 * ((X[js] - X[i]) ** 2).sum(1)              # na = nb = 1
            heap += [(float(v), i, int(j)) for v, j in zip(c, js)]
    heapq.heapify(heap)
    ch = np.zeros((m - 1, 2), np.int64)
    dist = np.zeros(m - 1)
    for s in range(m - 1):
        while True:
            assert heap, f"Ward tree: no adjacent pair left after {s} of {m - 1} merges (the component is not connected)"
            cost, a, b = heapq.heappop(heap)
            if alive[a] and alive[b]:
                break
        v = m + s
        ch[s] = (a, b)
        dist[s] = math.sqrt(2.0 * max(cost, 0.0))
        size[v] = size[a] + size[b]
        mu[v] = (size[a] * mu[a] + size[b] * mu[b]) / size[v]
        alive[a] = alive[b] = False
        alive[v] = True
        nb = (nbr[a] | nbr[b]) - {a, b}
        nbr[a] = nbr[b] = None
        nbr.append(nb)
        for c in nb:
            nc = nbr[c]
            nc.discard(a)
            nc.discard(b)
            nc.add(v)
        if nb:
            cs = np.fromiter(nb, np.int64, len(nb))
            w = size[cs] * size[v] / (size[cs] + size[v])
            cost_c = w * ((mu[cs] - mu[v]) ** 2).sum(1)
            for cc, c in zip(cost_c, cs):
                heapq.heappush(heap, (float(cc), int(c), v))     # c < v always: the new id is the largest
    return ch, dist


def section_trees(C, xy, sec, intissue, pitch_raw, *, min_rows, link=LINK, log=None):
    """One Ward tree per Tissue section on X = sqrt of the row-normalised C over the section's in-tissue rows, linked
    within link x pitch_raw. Fragment rows are global row ids. Sections with fewer than min_rows
    (tree_regions.min_section_rows) in-tissue rows get no tree. -> ({section: fragments}, skipped {section: rows})."""
    C = np.asarray(C, np.float64)
    n = len(C)
    sec = np.asarray(sec)
    intissue = np.asarray(intissue, bool)
    assert xy.shape == (n, 2) and sec.shape == (n,) and intissue.shape == (n,), "C, xy, sec, intissue: one row each"
    X = np.sqrt(C / np.maximum(C.sum(1, keepdims=True), 1e-12))
    trees, skipped = {}, {}
    for q in np.unique(sec):
        ids = np.flatnonzero((sec == q) & intissue)
        if len(ids) < min_rows:
            skipped[int(q)] = int(len(ids))
            if log:
                log(f"section {int(q)}: {len(ids)} in-tissue rows (< {min_rows}): no tree")
            continue
        frags = ward_tree(X[ids], xy[ids], link * pitch_raw)
        trees[int(q)] = [(ids[r], c, d) for r, c, d in frags]
        if log:
            log(f"section {int(q)}: {len(ids):,} in-tissue rows, {len(frags)} tree fragment(s)")
    return trees, skipped


# ------------------------------------------------------------------ 4 the lambda path -------------------------------
def prune_path(frags, a_hex, lams):
    """Area-weighted cost-complexity pruning for every lambda in lams. -> labels (L, n_rows_total) over the
    concatenated fragment rows, and the row order (the fragments' row ids). E[v] = E[a] + E[b] + a_hex d^2 / 2; a node is
    kept when E + lambda is no worse than its children's best. Regions are kept subtrees: contiguous, disjoint,
    exhaustive, nested across lambda."""
    lams = np.asarray(lams, np.float64)
    L = len(lams)
    allrows = np.concatenate([f[0] for f in frags]) if frags else np.zeros(0, np.int64)
    lab = np.full((L, len(allrows)), -1, np.int64)
    off, rid = 0, 0
    for rows, ch, d in frags:
        m = len(rows)
        if not len(ch):                                  # 1-2 row fragment: one region at every lambda
            lab[:, off:off + m] = np.arange(rid, rid + L)[:, None]
            rid += L
            off += m
            continue
        nn = m + len(ch)
        E = np.zeros(nn)
        F = np.zeros((nn, L))
        keep = np.zeros((nn, L), bool)
        F[:m] = lams
        keep[:m] = True
        for s in range(len(ch)):
            a, b = ch[s]
            v = m + s
            E[v] = E[a] + E[b] + a_hex * d[s] ** 2 / 2
            own, split = E[v] + lams, F[a] + F[b]
            keep[v] = own <= split
            F[v] = np.where(keep[v], own, split)
        # leaf ranges in a DFS order so a kept node labels its rows in one slice
        order, start, end, st = [], np.zeros(nn, int), np.zeros(nn, int), [(nn - 1, 0)]
        while st:
            x, ph = st.pop()
            if x < m:
                start[x] = len(order)
                order.append(x)
                end[x] = len(order)
                continue
            if ph == 0:
                start[x] = len(order)
                st += [(x, 1), (ch[x - m, 1], 0), (ch[x - m, 0], 0)]
            else:
                end[x] = len(order)
        order = np.array(order)
        for li in range(L):
            st = [nn - 1]
            while st:
                x = st.pop()
                if keep[x, li]:
                    lab[li, off + order[start[x]:end[x]]] = rid
                    rid += 1
                else:
                    st += list(ch[x - m])
        off += m
    return lab, allrows


def region_path(trees, n, a_hex, lams):
    """Global region id per row (n rows) for every lambda: (L, n) int64, sections numbered in ascending order, -1
    outside the trees."""
    R = np.full((len(lams), n), -1, np.int64)
    nxt = np.zeros(len(lams), np.int64)
    for q in sorted(trees):
        lab, rr = prune_path(trees[q], a_hex, lams)
        for li in range(len(lams)):
            u, inv = np.unique(lab[li], return_inverse=True)
            R[li, rr] = nxt[li] + inv
            nxt[li] += len(u)
    return R


# ------------------------------------------------------------------ partition comparison ----------------------------
def sym_match(a, b):
    """Symmetric hexagon-weighted best Jaccard between two label vectors over the same rows. Labels < 0 are
    unassigned; every region keeps its FULL size. -> (score, coverage = share of rows assigned in both)."""
    a, b = np.asarray(a), np.asarray(b)
    assert a.shape == b.shape, f"{a.shape} vs {b.shape}"
    ma, mb = a >= 0, b >= 0
    if not ma.any() or not mb.any():
        return np.nan, 0.0
    ua, ia = np.unique(a[ma], return_inverse=True)
    ub, ib = np.unique(b[mb], return_inverse=True)
    sa, sb = np.bincount(ia), np.bincount(ib)
    IA = np.full(len(a), -1)
    IA[ma] = ia
    IB = np.full(len(b), -1)
    IB[mb] = ib
    ok = ma & mb
    code = IA[ok].astype(np.int64) * len(ub) + IB[ok]
    ba, bb = np.zeros(len(ua)), np.zeros(len(ub))
    if ok.any():
        pc, cnt = np.unique(code, return_counts=True)
        pa, pb = pc // len(ub), pc % len(ub)
        J = cnt / (sa[pa] + sb[pb] - cnt)
        np.maximum.at(ba, pa, J)
        np.maximum.at(bb, pb, J)
    return float(((ba * sa).sum() / sa.sum() + (bb * sb).sum() / sb.sum()) / 2), float(ok.mean())


def rand_index(a, b):
    """Plain Rand index: the share of row pairs on which the two labellings agree. Fewer than two rows -> 1.0."""
    a, b = np.asarray(a), np.asarray(b)
    assert a.shape == b.shape, f"{a.shape} vs {b.shape}"
    n = len(a)
    if n < 2:
        return 1.0
    _, ia = np.unique(a, return_inverse=True)
    _, ib = np.unique(b, return_inverse=True)
    T = np.zeros((ia.max() + 1, ib.max() + 1), np.int64)
    np.add.at(T, (ia, ib), 1)

    def c2(x):
        return (x.astype(np.float64) * (x - 1) / 2).sum()

    tot = n * (n - 1) / 2
    return float((tot + 2 * c2(T) - c2(T.sum(1)) - c2(T.sum(0))) / tot)


# ------------------------------------------------------------------ 5 harmonize -------------------------------------
def class_cut(P, s, gap, detail=False):
    """Class cut for region profiles P (regions x factors) in Tissue sections s. The kit's gap cut takes each region's
    nearest neighbour in its OWN section. On serial sections a region's closest match is its twin in another section,
    and its closest match in its own section is often a different tissue, so that cut alone can merge distinct
    tissues. The cut is therefore the higher of it and gap_rule on each region's nearest neighbour in ANOTHER section;
    when only one rule finds a cut, that one is the cut. One section: gap_cut exactly. gap: gap_params().
    -> (cut or None, C); detail -> (cut, C, info: rule, own_cut, own_band, cross_cut, cross_band)."""
    s = np.asarray(s)
    own, C = gap_cut(P, gap, sections=s)
    info = dict(rule="own-section" if own is not None else None, own_cut=own,
                own_band=band_count(nn_cosines(C, s), gap) if len(C) else 0, cross_cut=None, cross_band=None)
    cut = own
    if len(np.unique(s)) > 1:
        Cw = C.copy()
        np.fill_diagonal(Cw, -1)
        pv = np.sort(np.where(s[:, None] != s[None, :], Cw, -1).max(1))[::-1]
        x = gap_rule(pv, gap)
        info.update(cross_cut=x, cross_band=band_count(pv, gap))
        if x is not None and (cut is None or x > cut):
            cut = x
            info["rule"] = "cross-section"
    return (cut, C, info) if detail else (cut, C)


def harmonize(reg, sec, comp, min_hex, *, maxreg, gap, detail=False):
    """reg: region id per row (-1 none); sec: Tissue section per row; comp: (n, K) composition per row. Regions of
    >= min_hex rows are profiled by their mean composition and grouped by class_cut + kit_classes; smaller regions stay
    unassigned. maxreg: tree_regions.maxreg (above it the cut is not attempted).
    -> (class id per row, 0-based, -1 none; status "too many regions (N)" | "no clean cut" | "cut 0.xxx, N classes");
    detail adds class_cut's info ({} when the cut was not attempted)."""
    reg = np.asarray(reg)
    sec = np.asarray(sec)
    assert reg.shape == sec.shape == (len(comp),), "reg, sec, comp: one row each"
    ok = reg >= 0

    def ret(cls, st, info=None):
        return (cls, st, info or {}) if detail else (cls, st)

    if not ok.any():
        return ret(np.full(len(reg), -1), "no clean cut")
    u, inv = np.unique(reg[ok], return_inverse=True)
    size = np.bincount(inv)
    prof = np.zeros((len(u), comp.shape[1]))
    np.add.at(prof, inv, comp[ok])
    prof /= size[:, None]
    rs = np.zeros(len(u), np.int64)
    rs[inv] = sec[ok]
    keep = np.flatnonzero(size >= min_hex)
    if len(keep) > maxreg:
        return ret(np.full(len(reg), -1), f"too many regions ({len(keep)})")
    cut, C, info = class_cut(prof[keep], rs[keep], gap, detail=True)
    if cut is None:
        return ret(np.full(len(reg), -1), "no clean cut", info)
    cls = np.full(len(u), -1)
    cls[keep] = kit_classes(C, cut) - 1
    out = np.full(len(reg), -1)
    out[ok] = cls[inv]
    return ret(out, f"cut {cut:.3f}, {len(np.unique(cls[cls >= 0]))} classes", info)


def _status_cut(status):
    m = re.match(r"^cut (\S+), (\d+) classes$", status)
    return (float(m.group(1)), int(m.group(2))) if m else (None, 0)


def lambda_path(R, sec, comp, min_hex, lams, *, maxreg, gap, log=None):
    """harmonize at every lambda. -> (rows: one dict per lambda with LAMBDA_COLS; cls (L, n))."""
    assert len(R) == len(lams), f"{len(R)} region rows for {len(lams)} lambdas"
    rows, cls = [], np.full(R.shape, -1, np.int64)
    for li, lam in enumerate(lams):
        r = R[li]
        size = np.bincount(r[r >= 0]) if (r >= 0).any() else np.zeros(0, np.int64)
        size = size[size > 0]
        cls[li], status, info = harmonize(r, sec, comp, min_hex, maxreg=maxreg, gap=gap, detail=True)
        cut, ncl = _status_cut(status)
        rows.append(dict(lam=float(lam), regions=int(len(size)), kept_regions=int((size >= min_hex).sum()), cut=cut,
                         classes=ncl, status=status, **{k: info.get(k) for k in CUT_INFO}))
        if log:
            how = ""
            if info.get("rule") == "cross-section":
                own = "no clean cut" if info["own_cut"] is None else f"{info['own_cut']:.3f}"
                how = f" (cross-section cut; own-section rule: {own}, {info['own_band']} regions in its band)"
            log(f"lambda {lam:.0f}: {len(size):,} regions, {rows[-1]['kept_regions']:,} >= {min_hex} hexagons; "
                f"{status}{how}")
    return rows, cls


def _table(rows):
    return "\n".join(f"  lambda {r['lam']:.0f}: {r['regions']} regions, {r['kept_regions']} kept; {r['status']}"
                     for r in rows)


def choose_lambda(rows, min_classes=None, target_classes=None):
    """target_classes None: the LARGEST lambda with a clean cut and >= min_classes classes (min_classes then required).
    target_classes N: among the clean-cut lambdas on the coarse branch, the one whose class count is closest to N on a
    log scale (max/min of the two counts, compared as exact fractions), a tie going to the larger lambda; min_classes is
    not used. The coarse branch runs from the largest lambda reaching the most classes to the finest lambda reaching the
    fewest classes coarser than it: finer than the peak the class cut merges many small regions back into fewer
    classes, and far coarse the count can climb again as leftover pieces become classes; neither is chosen.
    No clean cut at all -> TreeError; clean cuts below min_classes -> LambdaChoice (exit 3) listing them."""
    table = _table(rows)
    clean = [r for r in rows if r["cut"] is not None and r["classes"] >= 1]
    if not clean:
        raise TreeError(f"no lambda gives a clean cut:\n{table}")
    if target_classes is not None:
        if int(target_classes) < 1:
            raise TreeError(f"target_classes must be >= 1, got {target_classes}")
        top = max(r["classes"] for r in clean)
        peak = max(r["lam"] for r in clean if r["classes"] == top)
        side = [r for r in clean if r["lam"] >= peak]
        low = min(r["classes"] for r in side)
        end = min(r["lam"] for r in side if r["classes"] == low)
        ok = [r for r in side if r["lam"] <= end]
        return float(min(ok, key=lambda r: (Fraction(max(r["classes"], target_classes),
                                                     min(r["classes"], target_classes)), -r["lam"]))["lam"])
    if min_classes is None:
        raise TreeError(f"choose_lambda: min_classes is required without target_classes ({MOD}.min_classes, or "
                        f"--min-classes)")
    ok = [r["lam"] for r in rows if r["cut"] is not None and r["classes"] >= min_classes]
    if not ok:
        raise LambdaChoice(f"no lambda gives a clean cut with >= {min_classes} classes:\n{table}\nPick a lambda "
                           f"(--lam), a lower --min-classes, or --target-classes.",
                           choices=[f"--lam {lam_tag(r['lam'])} ({r['classes']} classes)" for r in clean])
    return float(max(ok))


# ------------------------------------------------------------------ 7 describe --------------------------------------
def class_top_factors(cls, comp, intissue, n_top=3):
    """{class: [(factor, share)]}: the n_top largest mean composition shares over the class's in-tissue rows."""
    cls = np.asarray(cls)
    intissue = np.asarray(intissue, bool)
    out = {}
    for c in np.unique(cls[(cls >= 0) & intissue]):
        mean = comp[(cls == c) & intissue].mean(0)
        top = np.argsort(-mean, kind="stable")[:n_top]
        out[int(c)] = [(int(j), float(mean[j])) for j in top]
    return out


def class_top_genes(hexfile, cls, intissue, genes, n_top=6):
    """{class: [gene]}: one pass over the hex file. Genes ranked by sqrt share in the class minus sqrt share in all
    in-tissue rows; a gene is ranked only if it is detected in the class AND enriched."""
    cls = np.asarray(cls)
    intissue = np.asarray(intissue, bool)
    assert cls.shape == intissue.shape, "cls, intissue: one row each"
    ids = np.unique(cls[(cls >= 0) & intissue])
    ncls = int(ids.max()) + 1 if len(ids) else 0
    dom = np.where(intissue, np.where(cls >= 0, cls, ncls), -1)
    G = peel.profiles_from_file(hexfile, dom, ncls + 1, len(genes)).astype(np.float64)
    bg = G.sum(0)
    sbg = np.sqrt(bg / max(bg.sum(), 1))
    out = {}
    for c in ids:
        sh = np.sqrt(G[c] / max(G[c].sum(), 1))
        score = sh - sbg
        rank = np.argsort(-score, kind="stable")
        good = (G[c] > 0) & (score > 0)
        out[int(c)] = [genes[j] for j in rank if good[j]][:n_top]
    return out


def _fmt_factors(tf):
    return "; ".join(f"F{j} {100 * s:.0f}%" for j, s in tf)


def write_regions(prefix, x, y, cls, intissue, sec, tops=None):
    """Region files in the peel format: <prefix>_rows.npz (x, y float32, bed int32 = class or -1, intissue bool, round
    int8 zeros), one row per hex-file row in file order; <prefix>_beds.tsv (bed stable n_hex n_rows n_sections
    top_factors top_genes), one stable row per class, ascending. tops: {"factors": class_top_factors, "genes":
    class_top_genes} (report-only columns). -> (rows path, beds path)."""
    n = len(x)
    cls = np.asarray(cls)
    assert len(y) == n and cls.shape == (n,) and len(intissue) == n and len(sec) == n, \
        f"x, y, cls, intissue, sec must hold the {n} hex rows"
    tops = tops or {}
    tf, tg = tops.get("factors", {}), tops.get("genes", {})
    rows_path, beds_path = f"{prefix}_rows.npz", f"{prefix}_beds.tsv"
    bed = np.where(cls >= 0, cls, -1).astype(np.int32)
    np.savez_compressed(rows_path, x=np.asarray(x, np.float32), y=np.asarray(y, np.float32), bed=bed,
                        intissue=np.asarray(intissue, bool), round=np.zeros(n, np.int8))
    ids = np.unique(bed[bed >= 0])
    sec = np.asarray(sec)
    with open(beds_path, "w") as fh:
        fh.write("bed\tstable\tn_hex\tn_rows\tn_sections\ttop_factors\ttop_genes\n")
        for b in ids:
            m = bed == b
            fh.write(f"{int(b)}\t1\t{int(m.sum())}\t{int(m.sum())}\t{len(np.unique(sec[m]))}\t"
                     f"{_fmt_factors(tf.get(int(b), []))}\t{', '.join(tg.get(int(b), []))}\n")
    return rows_path, beds_path


def write_classes(path, cls, reg, sec, tops=None):
    """classes_<lam>.tsv: class n_hex n_regions n_sections sections top_factors top_genes."""
    tops = tops or {}
    tf, tg = tops.get("factors", {}), tops.get("genes", {})
    cls, reg, sec = np.asarray(cls), np.asarray(reg), np.asarray(sec)
    with open(path, "w") as fh:
        fh.write("class\tn_hex\tn_regions\tn_sections\tsections\ttop_factors\ttop_genes\n")
        for c in np.unique(cls[cls >= 0]):
            m = cls == c
            ss = np.unique(sec[m])
            fh.write(f"{int(c)}\t{int(m.sum())}\t{len(np.unique(reg[m]))}\t{len(ss)}\t"
                     f"{','.join(str(int(q)) for q in ss)}\t{_fmt_factors(tf.get(int(c), []))}\t"
                     f"{', '.join(tg.get(int(c), []))}\n")
    return path


def write_lambda_path(path, rows):
    """lambda_path.tsv: LAMBDA_COLS, one row per lambda (lam %.6g, floats %.3f, None empty)."""
    def cell(v):
        return "" if v is None else f"{v:.3f}" if isinstance(v, float) else str(v)
    with open(path, "w") as fh:
        fh.write("\t".join(LAMBDA_COLS) + "\n")
        for r in rows:
            fh.write(f"{r['lam']:.6g}\t" + "\t".join(cell(r[c]) for c in LAMBDA_COLS[1:]) + "\n")
    return path


# ------------------------------------------------------------------ build -------------------------------------------
def _sections(sections, n, hx, hy, tol):
    if sections is None:
        return np.zeros(n, np.int64)
    if isinstance(sections, (str, os.PathLike)):
        z = np.load(sections)
        if "section" not in z.files:
            raise TreeError(f"{sections}: no `section` array (one Tissue section id per hex row)")
        sec = np.asarray(z["section"], np.int64)
        if len(sec) != n:
            raise TreeError(f"{sections}: {len(sec)} section ids for {n} hex rows")
        if "x" in z.files and not (np.allclose(z["x"], hx, atol=tol) and np.allclose(z["y"], hy, atol=tol)):
            raise TreeError(f"{sections}: its x, y are not the hex file's rows (another hex build?)")
    else:
        sec = np.asarray(sections, np.int64)
    if sec.shape != (n,) or sec.min() < 0 or len(np.unique(sec)) != sec.max() + 1:
        raise TreeError(f"sections: one id per hex row ({n}), ids 0..S-1 with no empty id")
    return sec


def _rep(v):
    return "UNMEASURED" if PM.is_unmeasured(v) else v


def build(hexfile, features, results, models, sections, lattice_um, out, params, *, units_per_um=1.0, lam="auto",
          min_classes=None, target_classes=None, exclude_technical=True, tech_regex=None, tech_extra=NOT_GIVEN, k=None,
          log=None):
    """Build the tree regions into `out` (module docstring steps 1-7). results / models: one results.tsv and model.tsv
    per seed, the first is the reference (one seed is allowed). sections: a .npz path (`section` per hex row, optional
    x, y checked against the hex rows), an (N,) id array or None (one Tissue section). lattice_um: the hexagon pitch in
    tissue micrometres; units_per_um: Catalog coordinate units per tissue micrometre (the Expansion factor; 1 for
    every non-expansion Dataset). lam: "auto" or a lambda on the grid (value or tag).
    params: a cartoagent.params.Params (or Parameter-file paths, or None). Every required value is read before any
    file is opened (ParamsRequired, exit 4). min_classes / k / tech_regex / tech_extra given here win over it.
    min_classes is needed only for lam "auto" without target_classes; k None: tree_regions.k when declared, else seed
    1's factor count. -> summary dict (outcome, lam, tag, classes, cut, rows, beds, classes_tsv, lambda_path, report,
    excluded_factors, sections_skipped, neighbour_lams, lambda_rows, gates)."""
    t0 = time.time()
    log = log or log_.info
    P = _params(params)
    S = settings(P)                                       # every required value first: refuse before any work
    gap = gap_params(P)
    frac = dense_frac(P)
    lams = S["lams"]
    if lam != "auto":
        try:
            lam = float(lam)
        except (TypeError, ValueError):
            raise TreeError(f"lam: 'auto' or a lambda on the grid, got {lam!r}") from None
    if target_classes is not None and lam != "auto":
        raise TreeError(f"target_classes {target_classes} needs lam='auto' (got lambda {lam})")
    need_mc = lam == "auto" and target_classes is None
    min_classes = P.get(MOD, "min_classes", flag=("--min-classes", min_classes),
                        default=PM.REQUIRED if need_mc else PM.UNMEASURED)
    min_classes = None if PM.is_unmeasured(min_classes) else int(min_classes)
    kd = P.get(MOD, "k", flag=("--k", k), default=PM.UNMEASURED)
    k = None if PM.is_unmeasured(kd) else int(kd)
    tech = tech_settings(P, tech_regex, tech_extra, need=bool(exclude_technical))
    tech_declared = not PM.is_unmeasured(tech)
    tech_measured = tech_declared
    tech_status = (f"UNMEASURED: no {MOD}.tech_genes / tech_extra in the Parameter files and none given (or only an "
                   f"empty list), so technical factors cannot be identified; nothing was excluded (not 'none found')")
    lattice_um, units_per_um = float(lattice_um), float(units_per_um)
    if not (lattice_um > 0 and units_per_um > 0):
        raise TreeError(f"lattice_um and units_per_um must be > 0, got {lattice_um}, {units_per_um}")
    hit = None
    if lam != "auto":
        hit = grid_index(lam, lams)
        if hit is None:
            raise TreeError(f"lambda {lam:g} is not on the grid: {', '.join(lam_tag(v) for v in lams)}")
    for f in [hexfile, features] + list(results) + list(models):
        if not os.path.exists(f):
            raise TreeError(f"input file not found: {f}")
    os.makedirs(out, exist_ok=True)
    pitch = lattice_um * units_per_um                     # coordinate units
    _, hx, hy, tot = read_hex_index(hexfile)
    n = len(hx)
    feats = hexgrid.read_features(features)
    log(f"tree regions: {n:,} hex rows, lattice {lattice_um:g} um (pitch {pitch:g} coordinate units), "
        f"{len(results)} seed(s)")
    sec = _sections(sections, n, hx, hy, pitch / 4)
    intis, _ = in_tissue(tot, sec, frac)
    log(f"{len(np.unique(sec))} Tissue section(s); {int(intis.sum()):,} in-tissue rows")
    Ps, Ms, mgenes = load_seeds(results, models, hx, hy, RESULTS_JOIN * pitch, k=k, missing_max=S["missing_max"],
                                log=log)
    k = Ps[0].shape[1]
    C, perms = consensus(Ps, Ms)
    align = seed_agreement(Ps, Ms, perms, floor=S["align_min"], refuse=S["align_refuse"], log=log)
    excluded, tech_info = [], {}
    if exclude_technical and tech_declared and not tech_matches(tech, mgenes):
        tech_measured = False
        tech_status = (f"UNMEASURED: the technical gene names (tech_genes={tech['regex']}, tech_extra="
                       f"{list(tech['extra'])}) match none of the model's {len(mgenes)} genes, so technical factors "
                       f"cannot be identified; nothing was excluded (not 'none found')")
    if exclude_technical and tech_measured:
        excluded, tech_info = technical_factors(C[intis], sec[intis], mgenes, Ms[0], detail=True, **tech)
    if exclude_technical:                                 # also renormalises each row (a row one seed lacks)
        C = drop_factors(C, excluded)
    if not exclude_technical:
        tech_status = "not run (technical factors kept on request)"
    elif tech_measured:
        tech_status = (f"measured: excluded {excluded}" if excluded else
                       "measured: no factor met the technical rule" + (" (one Tissue section: a section-specific "
                                                                       "factor cannot be told apart)"
                                                                       if len(np.unique(sec)) < 2 else ""))
    log(f"consensus of {len(Ps)} seed(s); technical factors: {tech_status}")
    trees, skipped = section_trees(C, np.column_stack([hx, hy]), sec, intis, pitch, min_rows=S["min_section_rows"],
                                   log=log)
    if not trees:
        raise TreeError(f"no Tissue section has >= {S['min_section_rows']} in-tissue rows: no tree (in-tissue rows "
                        f"per section {skipped})")
    a_hex = hex_area_um2(lattice_um)
    min_hex = int(math.ceil(S["min_region_um2"] / a_hex))
    R = region_path(trees, n, a_hex, lams)
    rows, cls = lambda_path(R, sec, C, min_hex, lams, maxreg=S["maxreg"], gap=gap, log=log)
    lp = write_lambda_path(os.path.join(out, "lambda_path.tsv"), rows)
    rpath = os.path.join(out, "tree_report.json")
    report = dict(
        outcome=None, chosen_lam=None, chosen_tag=None, chosen_status=None, cut=None, classes=None,
        cut_rule=None, neighbour_lams=[], files={}, excluded_factors=excluded, technical_status=tech_status,
        technical_candidates={str(f): v for f, v in tech_info.items()}, seed_alignment=align,
        sections_skipped={str(q): v for q, v in skipped.items()}, n_rows=n, n_intissue=int(intis.sum()),
        n_sections=int(len(np.unique(sec))), n_seeds=len(Ps),
        settings=dict(hexfile=os.path.abspath(hexfile), features=os.path.abspath(features),
                      sections=(os.path.abspath(sections) if isinstance(sections, (str, os.PathLike)) else
                                "one section" if sections is None else "id array"),
                      results=[os.path.abspath(p) for p in results], models=[os.path.abspath(p) for p in models],
                      lattice_um=lattice_um, units_per_um=units_per_um, k=k, lam=lam, lams=lams.tolist(),
                      min_classes=min_classes, target_classes=target_classes, min_region_um2=S["min_region_um2"],
                      min_region_hex=min_hex, maxreg=S["maxreg"], min_section_rows=S["min_section_rows"],
                      link=LINK, results_join=RESULTS_JOIN, missing_max=S["missing_max"], dense_frac=frac,
                      gap={k_: list(v) if isinstance(v, tuple) else v for k_, v in gap.items()},
                      exclude_technical=bool(exclude_technical),
                      tech_regex=tech["regex"] if tech_declared else _rep(tech),
                      tech_extra=list(tech["extra"]) if tech_declared else _rep(tech),
                      tech_top=_rep(tech["top"] if tech_declared else tech),
                      tech_min_hits=_rep(tech["min_hits"] if tech_declared else tech),
                      tech_section_share=_rep(tech["max_share"] if tech_declared else tech),
                      tech_section_enrich=_rep(tech["min_enrich"] if tech_declared else tech),
                      align_min=S["align_min"], align_refuse=S["align_refuse"]),
        gates=P.report())

    def dump():
        with open(rpath, "w") as fh:
            json.dump(tools.json_safe(report), fh, indent=1)

    summary = dict(lam=None, tag=None, classes=None, cut=None, rows=None, beds=None, classes_tsv=None,
                   lambda_path=str(lp), report=rpath, excluded_factors=excluded, sections_skipped=skipped,
                   neighbour_lams=[], lambda_rows=rows, gates=report["gates"], seed_alignment=align)
    if lam == "auto":
        if not any(r["cut"] is not None for r in rows):
            report["outcome"] = summary["outcome"] = "NO-CLEAN-CUT"
            dump()
            log(f"NO-CLEAN-CUT at every lambda: lambda_path.tsv and tree_report.json written, no region files "
                f"({time.time() - t0:.0f}s)")
            return summary
        try:
            chosen = choose_lambda(rows, min_classes, target_classes)
        except LambdaChoice:
            report["outcome"] = "needs-choice"
            dump()
            raise
    else:
        chosen = float(lams[hit])
    li = grid_index(chosen, lams)
    if rows[li]["cut"] is None:
        # A fixed lambda without a clean cut is a completed result, as at every lambda under 'auto': the user chose
        # this lambda, so its outcome is reported, not turned into a question. The clean-cut lambdas are listed.
        others = [lam_tag(r["lam"]) for r in rows if r["cut"] is not None]
        report.update(outcome="NO-CLEAN-CUT", chosen_status=rows[li]["status"], fixed_lam=chosen,
                      clean_cut_lams=others)
        summary.update(outcome="NO-CLEAN-CUT", fixed_lam=chosen, clean_cut_lams=others)
        dump()
        log(f"NO-CLEAN-CUT at the fixed lambda {lam_tag(chosen)} ({rows[li]['status']}): lambda_path.tsv and "
            f"tree_report.json written, no region files; clean cuts at: {', '.join(others) or 'no lambda'} "
            f"({time.time() - t0:.0f}s)")
        return summary
    if target_classes is not None:
        log(f"target {target_classes} classes -> lambda {lam_tag(chosen)} gives {rows[li]['classes']}")
    neigh = [j for j in (li - 1, li + 1) if 0 <= j < len(lams)]
    files = {}
    for j in [li] + neigh:
        tag = lam_tag(lams[j])
        tops = dict(factors=class_top_factors(cls[j], C, intis), genes=class_top_genes(hexfile, cls[j], intis, feats))
        rp, bp = write_regions(os.path.join(out, f"tree_{tag}"), hx, hy, cls[j], intis, sec, tops)
        cp = write_classes(os.path.join(out, f"classes_{tag}.tsv"), cls[j], R[j], sec, tops)
        files[tag] = dict(rows=rp, beds=bp, classes=cp, status=rows[j]["status"])
    tag = lam_tag(chosen)
    report.update(outcome="chosen", chosen_lam=chosen, chosen_tag=tag, chosen_status=rows[li]["status"],
                  cut=rows[li]["cut"], classes=rows[li]["classes"], cut_rule={c: rows[li][c] for c in CUT_INFO},
                  neighbour_lams=[float(lams[j]) for j in neigh], files=files)
    dump()
    log(f"chosen lambda {tag}: {rows[li]['status']} ({time.time() - t0:.0f}s)")
    summary.update(outcome="chosen", lam=chosen, tag=tag, classes=rows[li]["classes"], cut=rows[li]["cut"],
                   rows=files[tag]["rows"], beds=files[tag]["beds"], classes_tsv=files[tag]["classes"],
                   neighbour_lams=report["neighbour_lams"])
    return summary


# ------------------------------------------------------------------ run_tree: the pipeline entry --------------------
def kit_seeds(kit_dir):
    """[(results, model)] of the seeds a kit read, in order (reference first), from <kit_dir>/seeds.tsv (columns role,
    path, ...; a relative path is taken against kit_dir). Each model is its results path with `.results.tsv` replaced
    by `.model.tsv`."""
    p = Path(kit_dir) / "seeds.tsv"
    if not p.is_file():
        raise TreeError(f"{p}: no seeds.tsv in the kit directory (it lists the seed results the kit read); pass seeds "
                        f"explicitly")
    with open(p) as fh:
        hdr = fh.readline().rstrip("\n").split("\t")
        if "path" not in hdr:
            raise TreeError(f"{p}: no `path` column (header {hdr})")
        ip = hdr.index("path")
        out = []
        for line in fh:
            if not line.strip():
                continue
            r = Path(line.rstrip("\n").split("\t")[ip])
            r = r if r.is_absolute() else Path(kit_dir) / r
            if not r.name.endswith(".results.tsv"):
                raise TreeError(f"{p}: seed {r} is not a <name>.results.tsv file, so its model cannot be found")
            out.append((str(r), str(r.with_name(r.name[:-len(".results.tsv")] + ".model.tsv"))))
    if not out:
        raise TreeError(f"{p}: lists no seed")
    return out


def prep_pitch(hex_path):
    """The lattice pitch (coordinate units) of a prep hex file from its hex.json: hex_grid_dist, else
    sqrt(3) x hex_size (punkst's hex_size is the hexagon side)."""
    meta = hexgrid.read_hex_meta(hex_path)
    if meta.get("hex_grid_dist"):
        return float(meta["hex_grid_dist"])
    if meta.get("hex_size"):
        return float(meta["hex_size"]) * math.sqrt(3)
    raise TreeError(f"{hexgrid.meta_path(hex_path)}: neither hex_grid_dist nor hex_size: the lattice pitch is unknown")


def run_tree(prep_dir, kit_dir, params, *, out=None, seeds=None, sections=None, units_per_um=1.0, lattice_um=None,
             lam="auto", min_classes=None, target_classes=None, exclude_technical=True, tech_regex=None,
             tech_extra=NOT_GIVEN, k=None, log=None, provenance=True):
    """The tree stage of the tissue-domain pipeline (`run --regions tree`): build() on a `fit prep` directory and the
    kit's seeds, writing the output contract of the module docstring into `out` (default <kit_dir>/../tree).

    prep_dir: hex.txt, hex.json, hex.feature.stats.tsv (hexgrid.prep_paths). kit_dir: its seeds.tsv names the seed
    results (kit_seeds); seeds=[(results, model), ...] overrides it. sections: the pipeline's sections output (.npz with
    `section` per hex row, an array, or None = one Tissue section). units_per_um: the Expansion factor. lattice_um:
    default the hex.json pitch / units_per_um. params: cartoagent.params.Params (modules tree_regions, kit, peel).
    Raises ParamsRequired / TreeError (exit 4) and LambdaChoice (exit 3, after lambda_path.tsv and tree_report.json are
    written). -> build()'s summary plus out, prep_dir, kit_dir, seeds, provenance."""
    P = _params(params)
    settings(P)                                           # refuse a missing value before any directory is written
    gap_params(P)
    dense_frac(P)
    paths = hexgrid.prep_paths(prep_dir)
    for key in ("hex", "meta", "features"):
        if not paths[key].is_file():
            raise TreeError(f"{paths[key]}: missing from the prep directory (run `cartoagent fit prep`)")
    seeds = kit_seeds(kit_dir) if seeds is None else [(str(r), str(m)) for r, m in seeds]
    out = str(Path(out) if out is not None else Path(kit_dir).resolve().parent / "tree")
    if lattice_um is None:
        lattice_um = prep_pitch(paths["hex"]) / float(units_per_um)
    summ = build(str(paths["hex"]), str(paths["features"]), [r for r, _ in seeds], [m for _, m in seeds], sections,
                 lattice_um, out, P, units_per_um=units_per_um, lam=lam, min_classes=min_classes,
                 target_classes=target_classes, exclude_technical=exclude_technical, tech_regex=tech_regex,
                 tech_extra=tech_extra, k=k, log=log)
    summ.update(out=out, prep_dir=str(prep_dir), kit_dir=str(kit_dir), seeds=[list(s) for s in seeds])
    if provenance:
        outs = [summ["lambda_path"], summ["report"]]
        rep = json.loads(Path(summ["report"]).read_text())
        for f in rep.get("files", {}).values():
            outs += [f["rows"], f["beds"], f["classes"]]
        summ["provenance"] = str(tools.write_provenance(
            os.path.join(out, "tree"), inputs={"prep_dir": str(prep_dir), "kit_dir": str(kit_dir),
                                               "seeds": [list(s) for s in seeds],
                                               "sections": sections if isinstance(sections, (str, os.PathLike))
                                               else ("one section" if sections is None else "id array")},
            outputs=outs, params={"gates": summ["gates"], "lam": lam, "target_classes": target_classes,
                                  "exclude_technical": bool(exclude_technical), "units_per_um": float(units_per_um),
                                  "lattice_um": float(lattice_um)},
            notes=f"tree regions: outcome {summ.get('outcome')}"))
    return summ
