"""cartoagent.tissue.tree on synthetic data (offline; numpy default_rng with fixed seeds).

Ported from carto-ops tests/test_tree_regions.py (13 tests) with the carto-ops `pup_xenium5k` profile replaced by a
Parameter file written here (the profile's tree_regions values plus the kit gap-rule keys and peel.dense_frac, marked
INHERITED); no dataset values ship in the package. The tree_route checks are rewritten against run_tree's output
contract (the pipeline does the config rewriting): files, chosen-lambda lookup, region files in hex-file order, one
seed, refusals before any output, NO-CLEAN-CUT as a result, exit 3 with choices, determinism.

  - ward_tree: with every pair linked its merge heights are scipy's Ward heights and the sum of d^2 / 2 is the total
    sum of squares; two strips 3 pitch apart give two fragments, every merge joins clusters sharing an edge, a 2-row
    fragment has no merges
  - prune_path: full coverage at every lambda, some lambda gives the two tissues, regions nest, small fragments are
    one region each
  - sym_match / rand_index; class_cut on serial near-copies; consensus alignment; harmonize statuses; choose_lambda
  - build on two offset copies of a 6 x 6-block slide (24 tissues, K = 25 seeds, factor 24 technical in copy 2 only)
"""
import json
import os

import numpy as np
import pytest

from cartoagent import hexgrid, params as PM
from cartoagent.errors import AmbiguousError, UserFixableError
from cartoagent.tissue import tree as TR

QUIET = lambda m: None  # noqa: E731
NB, BS, PITCH, KF, NT = 6, 9, 18.0, 25, 24       # blocks per side, hexagons per block side, pitch, factors, tissues
NG = 60                                          # tissue genes g0..g59; then the technical genes
TECH = ["Rpl1", "Rpl2", "Rpl3", "Rps1", "Rps2", "mt-Co1", "mt-Nd1", "Rplp9"]

SRC = "carto-ops data/profiles/pup_xenium5k (test fixture, not a cartoagent default)"
import copy  # noqa: E402

from helpers.tissue import TREE_PUP  # noqa: E402  (shared with the other tissue tests)

PUP_VALUES = {
    "tree_regions": copy.deepcopy(TREE_PUP),
    "kit": {"band": [0.50, 0.999], "band_min": 20, "gap_sides_frac": 0.05, "gap_ratio": 5.0},
    "peel": {"dense_frac": 0.0678},
}
GAP = dict(band=(0.50, 0.999), band_min=20, gap_sides_frac=0.05, gap_ratio=5.0)


def write_params(path, values=PUP_VALUES, drop=()):
    doc = {m: {k: {"value": v, "class": "INHERITED", "source": SRC} for k, v in keys.items() if f"{m}.{k}" not in drop
               and k not in drop}
           for m, keys in values.items()}
    with open(path, "w") as fh:
        json.dump(doc, fh)
    return str(path)


@pytest.fixture(scope="module")
def pup(tmp_path_factory):
    return PM.load(write_params(tmp_path_factory.mktemp("params") / "pup.json"))


@pytest.fixture(scope="module")
def PS(pup):
    return TR.settings(pup)


@pytest.fixture(scope="module")
def LAMS(PS):
    return PS["lams"]


@pytest.fixture(scope="module")
def TECHS(pup):
    return TR.tech_settings(pup)


def lattice(n, pitch=PITCH):
    ii, jj = (a.ravel() for a in np.meshgrid(np.arange(n), np.arange(n)))
    return (ii + 0.5 * (jj % 2)) * pitch, jj * pitch * np.sqrt(3) / 2, ii, jj


# ------------------------------------------------------------------ ward_tree --------------------------------------
def test_ward_matches_scipy():
    from scipy.cluster.hierarchy import ward
    rng = np.random.default_rng(0)
    X = np.r_[rng.normal(0, 0.3, (20, 4)), rng.normal(1, 0.3, (20, 4))]
    xy = rng.random((40, 2))
    frags = TR.ward_tree(X, xy, 10.0)
    assert len(frags) == 1
    rows, ch, d = frags[0]
    assert ch.shape == (39, 2) and d.shape == (39,)
    Z = ward(X[rows])
    assert np.allclose(np.sort(d), np.sort(Z[:, 2]), rtol=1e-9)
    sse = ((X - X.mean(0)) ** 2).sum()
    assert abs((d ** 2 / 2).sum() - sse) < 1e-9 * sse
    assert set(ch.ravel().tolist()) == set(range(2 * 40 - 2)), "every node but the root is merged exactly once"


def test_ward_connectivity():
    from scipy.spatial import cKDTree
    rng = np.random.default_rng(0)
    x, y, ii, jj = lattice(12)
    keep = (jj < 4) | (jj >= 7)                       # two strips ~3 pitch apart
    xy = np.column_stack([x, y])[keep]
    xy = np.r_[xy, [[1000.0, 1000.0], [1000.0 + PITCH, 1000.0]]]     # a 2-row fragment far away
    X = rng.random((len(xy), 3))
    frags = TR.ward_tree(X, xy, TR.LINK * PITCH)
    assert sorted(len(f[0]) for f in frags) == [2, 48, 60]
    edges = set(map(tuple, cKDTree(xy).query_pairs(r=TR.LINK * PITCH, output_type="ndarray").tolist()))
    for rows, ch, d in frags:
        if len(rows) == 2:
            assert ch.shape == (0, 2) and d.shape == (0,), "a 2-row fragment has no merges"
            continue
        m = len(rows)
        members = {i: {int(rows[i])} for i in range(m)}
        for s, (a, b) in enumerate(ch):
            A, B = members.pop(int(a)), members.pop(int(b))
            assert any((min(p, q), max(p, q)) in edges for p in A for q in B), f"merge {s} joins clusters with no edge"
            members[m + s] = A | B
        assert len(members) == 1


# ------------------------------------------------------------------ prune_path -------------------------------------
def test_prune_path(LAMS):
    rng = np.random.default_rng(0)
    n = 60
    X = np.r_[rng.normal(0, .05, (30, 3)), rng.normal(1, .05, (30, 3))]
    xy = np.column_stack([np.arange(n) * PITCH, np.zeros(n)])
    frags = TR.ward_tree(X, xy, TR.LINK * PITCH)
    assert len(frags) == 1 and len(frags[0][1]) == n - 1
    frags = frags + [(np.array([n]), np.zeros((0, 2), np.int64), np.zeros(0)),
                     (np.array([n + 1, n + 2]), np.zeros((0, 2), np.int64), np.zeros(0))]
    lab, rr = TR.prune_path(frags, 1.0, LAMS)
    L = len(LAMS)
    assert lab.shape == (L, n + 3) and (lab >= 0).all(), "coverage at every lambda"
    lab = lab[:, np.argsort(rr)]
    two = [li for li in range(L) if len(np.unique(lab[li, :n])) == 2]
    assert two, "some lambda gives exactly the two tissues"
    T = lab[two[0], :n]
    assert len(np.unique(T[:30])) == 1 and len(np.unique(T[30:])) == 1 and T[0] != T[-1]
    for li in range(1, L):
        fine, coarse = lab[li - 1], lab[li]
        for r in np.unique(fine):
            assert len(np.unique(coarse[fine == r])) == 1, f"lambda {li}: a finer region spans two coarser ones"
    for li in range(L):
        assert lab[li, n + 1] == lab[li, n + 2] and lab[li, n] != lab[li, n + 1]
        assert not np.isin(lab[li, n:], lab[li, :n]).any()
    R = TR.region_path({0: frags[:1], 1: frags[1:]}, n + 4, 1.0, LAMS)   # row n + 3 is in no tree
    assert R.shape == (L, n + 4) and (R[:, :n + 3] >= 0).all() and (R[:, n + 3] == -1).all()
    assert all(not np.isin(R[li, n:n + 3], R[li, :n]).any() for li in range(L)), "sections get disjoint region ids"


def test_section_trees_skip(PS):
    rng = np.random.default_rng(0)
    x, y, _, _ = lattice(10)
    xy = np.r_[np.column_stack([x, y]), np.column_stack([x[:10], y[:10]]) + 5000.0]
    sec = np.r_[np.zeros(100, int), np.ones(10, int)]
    C = rng.dirichlet(np.ones(5), len(xy))
    intis = np.ones(len(xy), bool)
    intis[5] = False
    trees, skipped = TR.section_trees(C, xy, sec, intis, PITCH, min_rows=PS["min_section_rows"])
    assert list(trees) == [0] and skipped == {1: 10}
    rows = np.concatenate([f[0] for f in trees[0]])
    assert sorted(rows.tolist()) == [i for i in range(100) if i != 5], "tree rows = the section's in-tissue rows"


# ------------------------------------------------------------------ sym_match / rand_index ---------------------------
def test_sym_match_rand():
    L = np.r_[np.zeros(30, int), np.ones(30, int)]
    assert TR.sym_match(L, L) == (1.0, 1.0)
    assert TR.sym_match(L, np.zeros(60, int))[0] < 1
    s, cov = TR.sym_match(np.array([0, 0, -1]), np.array([-1, 0, 0]))
    assert abs(s - 1 / 3) < 1e-9 and abs(cov - 1 / 3) < 1e-9
    big = np.r_[np.zeros(45, int), np.ones(15, int)]
    small = np.full(60, -1)
    small[:10] = 0
    s, cov = TR.sym_match(big, small)
    assert s < 0.3 and abs(cov - 10 / 60) < 1e-12
    assert np.isnan(TR.sym_match(np.full(4, -1), np.zeros(4, int))[0])
    rng = np.random.default_rng(0)
    a = rng.integers(0, 5, 200)
    perm = rng.permutation(5) + 10
    assert TR.rand_index(a, perm[a]) == 1.0
    assert TR.rand_index(a, rng.integers(0, 5, 200)) < 0.9
    a, b = np.array([0, 0, 1, 1, 2]), np.array([0, 0, 0, 1, 1])
    pairs = [(i, j) for i in range(5) for j in range(i + 1, 5)]
    want = sum((a[i] == a[j]) == (b[i] == b[j]) for i, j in pairs) / len(pairs)
    assert abs(TR.rand_index(a, b) - want) < 1e-12


# ------------------------------------------------------------------ class_cut ----------------------------------------
def serial_profiles():
    rng = np.random.default_rng(0)
    T, S, U = 30, 3, 10
    base = rng.gamma(0.3, 1.0, (T, 24))
    base = 0.3 * base.mean(0) + 0.7 * base
    P = np.vstack([np.vstack([base * np.exp(0.1 * rng.standard_normal(base.shape)), rng.gamma(0.3, 1.0, (U, 24))])
                   for _ in range(S)])
    return P, np.repeat(np.arange(S), T + U), T, S, U


def test_class_cut_serial_collapse():
    P, s, T, S, U = serial_profiles()
    w, C = TR.gap_cut(P, GAP, sections=s)
    c, _ = TR.class_cut(P, s, GAP)
    nw = len(np.unique(TR.kit_classes(C, w)))
    nc = len(np.unique(TR.kit_classes(C, c)))
    assert abs(nc - (T + S * U)) <= 2 and nw < nc - 10, (w, nw, c, nc)
    c2, _, info = TR.class_cut(P, s, GAP, detail=True)
    assert c2 == c and info["rule"] == "cross-section" and info["own_cut"] == w and info["cross_cut"] == c, info
    assert info["own_band"] > 0 and info["cross_band"] > 0
    # the own-section rule finds no cut (6 tissues x 3 copies + 9 one-section regions): the cross-section rule's cut
    rng = np.random.default_rng(0)
    b6 = rng.gamma(0.3, 1.0, (6, 24))
    b6 = 0.3 * b6.mean(0) + 0.7 * b6
    P6 = np.vstack([b6 * np.exp(0.1 * rng.standard_normal(b6.shape)) for _ in range(3)] + [rng.gamma(0.3, 1.0, (9, 24))])
    s6 = np.r_[np.repeat(np.arange(3), 6), np.zeros(9, int)]
    c6, _, i6 = TR.class_cut(P6, s6, GAP, detail=True)
    assert TR.gap_cut(P6, GAP, sections=s6)[0] is None and c6 is not None, (c6, i6)
    assert i6["rule"] == "cross-section" and i6["own_cut"] is None and i6["cross_cut"] == c6


def test_class_cut_single_section_unchanged():
    P, _, T, _, U = serial_profiles()
    P1 = P[:T + U]
    s1 = np.zeros(len(P1), int)
    assert TR.class_cut(P1, s1, GAP)[0] == TR.gap_cut(P1, GAP, sections=s1)[0]
    info = TR.class_cut(P1, s1, GAP, detail=True)[2]
    assert info["cross_cut"] is None and info["cross_band"] is None and info["rule"] in ("own-section", None)


def test_gap_rule_hand_case():
    """The kit gap rule on a hand-built nearest-neighbour list: a wide gap between 0.95 and 0.70 with even spacing
    elsewhere is the cut; fewer than band_min regions in the band is no cut."""
    pv = np.r_[np.linspace(0.99, 0.95, 20), np.linspace(0.70, 0.60, 20)]
    cut = TR.gap_rule(pv, GAP)
    assert cut is not None and abs(cut - (0.95 + 0.70) / 2) < 1e-12
    assert TR.gap_rule(pv[:10], GAP) is None
    assert TR.band_count(pv, GAP) == 40 and TR.band_count(np.r_[pv, 0.2, 1.0], GAP) == 40


# ------------------------------------------------------------------ consensus ----------------------------------------
def test_consensus_alignment():
    rng = np.random.default_rng(0)
    N, K, G = 500, 8, 40
    M1 = rng.gamma(0.5, 1.0, (K, G))
    M1 /= M1.sum(1, keepdims=True)
    P1 = rng.dirichlet(np.ones(K) * 0.5, N)
    P, M, perms = [P1], [M1], []
    for _ in range(2):
        pm = rng.permutation(K)
        Pk = np.zeros_like(P1)
        Pk[:, pm] = P1 + rng.normal(0, 0.01, P1.shape)
        Mk = np.zeros_like(M1)
        Mk[pm] = M1 * np.exp(rng.normal(0, 0.05, M1.shape))
        P.append(Pk)
        M.append(Mk)
        perms.append(pm)
    C, got = TR.consensus(P, M)
    assert np.array_equal(got[0], np.arange(K))
    for k in (1, 2):
        assert np.array_equal(got[k], perms[k - 1])
    assert np.abs(C - P1).max() < 0.05
    with pytest.raises(AssertionError):
        TR.consensus([P1, P1[:10]], [M1, M1])
    # one seed: the consensus is that seed and seed agreement is not measured
    C1, p1 = TR.consensus([P1], [M1])
    assert np.array_equal(C1, P1) and len(p1) == 1
    assert TR.seed_agreement([P1], [M1], p1, floor=0.8, refuse=0.6) == TR.NOT_MEASURED_ONE_SEED


# ------------------------------------------------------------------ harmonize ----------------------------------------
def region_fixture(rng, T=24, per=3, sections=2, rows=12):
    base = np.ones((T, T)) + 6 * np.eye(T)
    reg, sec, comp = [], [], []
    rid = 0
    for q in range(sections):
        for t in range(T):
            for _ in range(per if t < T // 2 else 1):
                p = base[t] * np.exp(rng.normal(0, 0.12, T))
                comp.append(np.tile(p / p.sum(), (rows, 1)))
                reg += [rid] * rows
                sec += [q] * rows
                rid += 1
    return np.array(reg), np.array(sec), np.vstack(comp)


def test_harmonize_status(PS):
    rng = np.random.default_rng(0)
    reg, sec, comp = region_fixture(rng)
    cls, st = TR.harmonize(reg, sec, comp, 10, maxreg=5, gap=GAP)
    assert st.startswith("too many regions (") and (cls == -1).all()
    m = reg < 15
    cls, st = TR.harmonize(reg[m], sec[m], comp[m], 10, maxreg=PS["maxreg"], gap=GAP)
    assert st == "no clean cut" and (cls == -1).all(), st
    cls, st = TR.harmonize(reg, sec, comp, 10, maxreg=PS["maxreg"], gap=GAP)
    assert st.startswith("cut 0.") and st.endswith(f"{len(np.unique(cls[cls >= 0]))} classes"), st
    cls2, st2 = TR.harmonize(reg, sec, comp, 13, maxreg=PS["maxreg"], gap=GAP)   # every region below min_hex
    assert st2 == "no clean cut" and (cls2 == -1).all()


def test_choose_lambda_refuses():
    rows = [dict(lam=10.0, regions=500, kept_regions=30, cut=0.9, classes=12, status="cut 0.900, 12 classes"),
            dict(lam=100.0, regions=40, kept_regions=30, cut=None, classes=0, status="no clean cut")]
    assert TR.choose_lambda(rows, 10) == 10.0
    with pytest.raises(TR.LambdaChoice) as ei:
        TR.choose_lambda(rows, 40)
    e = ei.value
    assert "lambda 10:" in str(e) and "lambda 100:" in str(e) and "no clean cut" in str(e)
    assert isinstance(e, AmbiguousError) and e.exit_code == 3 and e.choices == ["--lam 10 (12 classes)"]

    def r(lam, ncl, cut=0.5):
        return dict(lam=lam, regions=ncl * 3, kept_regions=ncl * 2, cut=cut, classes=ncl, status=f"{ncl} classes")
    rows = [r(10.0, 160), r(100.0, 80), r(1000.0, 40), r(10000.0, 20), r(100000.0, 60, cut=None)]
    assert TR.choose_lambda(rows, target_classes=60) == 100.0
    assert TR.choose_lambda(rows, target_classes=1000) == 10.0
    assert TR.choose_lambda(rows, 500, target_classes=20) == 10000.0
    assert TR.choose_lambda([r(10.0, 20), r(100.0, 80)], target_classes=40) == 100.0
    assert TR.choose_lambda([r(10.0, 9), r(100.0, 4)], target_classes=6) == 100.0      # an exact tie
    fine_side = [r(10.0, 75), r(100.0, 160), r(1000.0, 114), r(10000.0, 54), r(100000.0, 30)]
    assert TR.choose_lambda(fine_side, target_classes=80) == 1000.0, "picked the fine-side collapse"
    assert TR.choose_lambda(fine_side, target_classes=200) == 100.0
    coarse_up = [r(100.0, 160), r(1000.0, 78), r(10000.0, 33), r(100000.0, 15), r(1e6, 20), r(1e7, 34)]
    assert TR.choose_lambda(coarse_up, target_classes=40) == 10000.0, "picked the coarse-end uptick"
    wiggle = [r(100.0, 160), r(1000.0, 112), r(10000.0, 114), r(100000.0, 54), r(1e6, 30)]
    assert TR.choose_lambda(wiggle, target_classes=60) == 100000.0, "a wiggle cut the branch short"
    with pytest.raises(TR.TreeError, match="lambda 10:"):
        TR.choose_lambda([r(10.0, 0, cut=None)], target_classes=40)


# ------------------------------------------------------------------ the synthetic slide -----------------------------
def write_slide(d, seed=0, copies=2, drop_seed3=0.0, seeds=(1, 2, 3)):
    """Offset copies of a 6 x 6-block slide (BS x BS hexagons per block) as a `fit prep` directory (hex.txt, hex.json,
    hex.feature.stats.tsv through hexgrid.write_hex, hex-file order = lattice order) plus K = 25 seed fits
    k25_s<s>.results.tsv / .model.tsv. Tissue t: factor t (posteriors) and 8 marker genes (counts). Factor 24 is
    technical: its model's top genes are TECH, and only the second copy uses it. The hex rows sit 0.3 pitch off the
    result rows (the join tolerance). -> dict(tis, copy, markers, feats, x, y)."""
    os.makedirs(d, exist_ok=True)
    rng = np.random.default_rng(seed)
    n = NB * BS
    x, y, ii, jj = lattice(n)
    blk = (jj // BS) * NB + ii // BS
    bi, bj = np.arange(NB * NB) % NB, np.arange(NB * NB) // NB
    while True:                                                       # a two-block tissue's blocks never touch
        tis_of_blk = rng.permutation(np.r_[np.repeat(np.arange(12), 2), np.arange(12, NT)])
        same = (tis_of_blk[:, None] == tis_of_blk[None, :]) & ~np.eye(NB * NB, dtype=bool)
        touch = (np.abs(bi[:, None] - bi[None, :]) <= 1) & (np.abs(bj[:, None] - bj[None, :]) <= 1)
        if not (same & touch).any():
            break
    feats = [f"g{g}" for g in range(NG)] + TECH
    F = len(feats)
    markers = np.vstack([rng.choice(NG, 8, replace=False) for _ in range(NT)])
    gprof = np.full((NT, F), 1.0)
    gprof[:, NG:] = 0.2
    for t in range(NT):
        gprof[t, markers[t]] += 6.0
    gprof /= gprof.sum(1, keepdims=True)
    theta = np.ones((NT, KF)) + 20 * np.eye(NT, KF)
    theta[:, NT] = 1e-3
    X, Y, TIS, CP, POST, CNT = [], [], [], [], [], []
    jit = np.exp(rng.normal(0, 0.12, (NB * NB, KF)))
    for c in range(copies):
        th = theta[tis_of_blk[blk]] * jit[blk]
        if c == 1:
            th[:, NT] = 0.35 * th[:, :NT].sum(1) / (1 - 0.35)           # the technical factor: 35 % of copy-2 rows
        p = th * np.exp(rng.normal(0, 0.05, th.shape))
        POST.append(p / p.sum(1, keepdims=True))
        CNT.append(rng.poisson(gprof[tis_of_blk[blk]] * 60))
        X.append(x + c * (n * PITCH + 600.0))
        Y.append(y)
        TIS.append(tis_of_blk[blk])
        CP.append(np.full(len(x), c))
    x, y, tis, cp, post, cnt = (np.concatenate(v) for v in (X, Y, TIS, CP, POST, CNT))
    assert cnt.sum(1).min() > 0
    keys = np.array([f"{i:08x}" for i in range(len(x))], dtype=object)
    paths = hexgrid.prep_paths(d)
    order = hexgrid.write_hex(paths["hex"], x + 0.3 * PITCH, y, cnt, feats, PITCH, keys=keys, sort_keys=False)
    assert np.array_equal(order, np.arange(len(x)))
    beta = np.full((F, KF), 0.5)
    beta[:, :NT] = gprof.T * 1000
    beta[NG:, NT] = 1000.0
    dropped = np.arange(len(x)) % 199 == 5                             # punkst drops a few rows
    for s in seeds:
        pm = np.arange(KF) if s == 1 else rng.permutation(KF)         # seed-s column pm[j] holds seed-1 factor j
        Ps = np.zeros_like(post)
        Ps[:, pm] = post * np.exp(rng.normal(0, 0.02, post.shape))
        Ps /= Ps.sum(1, keepdims=True)
        Bs = np.zeros_like(beta)
        Bs[:, pm] = beta * np.exp(rng.normal(0, 0.02, beta.shape))
        drop = dropped | ((rng.random(len(x)) < drop_seed3) if s == 3 else False)
        keep = ~drop
        hexgrid.write_results(f"{d}/k25_s{s}.results.tsv", keys[keep], x[keep], y[keep], Ps[keep], prob_decimals=5)
        hexgrid.write_model(f"{d}/k25_s{s}.model.tsv", feats, Bs, digits=8)
    np.savez(f"{d}/sections.npz", x=x + 0.3 * PITCH, y=y, section=cp)
    return dict(tis=tis, copy=cp, markers=markers, feats=feats, x=x, y=y)


def seed_files(d, seeds=(1, 2, 3)):
    return [f"{d}/k25_s{s}.results.tsv" for s in seeds], [f"{d}/k25_s{s}.model.tsv" for s in seeds]


def build(d, out, params, **kw):
    kw.setdefault("min_classes", 20)
    res, mod = seed_files(d, kw.pop("seeds", (1, 2, 3)))
    return TR.build(f"{d}/hex.txt", f"{d}/hex.feature.stats.tsv", res, mod, kw.pop("sections", f"{d}/sections.npz"),
                    PITCH, out, params, k=KF, log=QUIET, **kw)


@pytest.fixture(scope="module")
def slide(tmp_path_factory):
    d = str(tmp_path_factory.mktemp("slide"))
    return d, write_slide(d)


@pytest.fixture(scope="module")
def built(slide, pup):
    d, S = slide
    return build(d, f"{d}/tree", pup)


def test_build_two_sections(slide, built, pup, PS, LAMS, TECHS):
    d, S = slide
    r = built
    n = len(S["x"])
    rep = json.load(open(r["report"]))
    assert r["outcome"] == rep["outcome"] == "chosen"
    assert r["excluded_factors"] == [NT] and rep["excluded_factors"] == [NT]
    assert rep["seed_alignment"].keys() == {"seed2", "seed3"} and rep["sections_skipped"] == {}
    rows = r["lambda_rows"]
    ok = [x["lam"] for x in rows if x["cut"] is not None and x["classes"] >= 20]
    assert r["lam"] == max(ok) and np.isclose(LAMS, r["lam"]).any()
    # target_classes: the lambda choose_lambda picks for that target, recorded in tree_report.json
    rt = build(d, f"{d}/tree_target", pup, target_classes=10)
    assert rt["lam"] == TR.choose_lambda(rt["lambda_rows"], target_classes=10)
    assert json.load(open(rt["report"]))["settings"]["target_classes"] == 10
    with pytest.raises(TR.TreeError, match="needs lam='auto'"):
        build(d, f"{d}/tree_bad", pup, lam=float(LAMS[5]), target_classes=10)
    lp = [ln.rstrip("\n").split("\t") for ln in open(f"{d}/tree/lambda_path.tsv")]
    assert lp[0] == list(TR.LAMBDA_COLS) and lp[0][:6] == ["lam", "regions", "kept_regions", "cut", "classes", "status"]
    assert len(lp) == len(LAMS) + 1 and all(len(ln) == len(TR.LAMBDA_COLS) for ln in lp)
    ch = [ln for ln in lp[1:] if np.isclose(float(ln[0]), r["lam"], rtol=1e-5)][0]
    assert ch[6] in ("own-section", "cross-section") and rep["cut_rule"]["rule"] == ch[6]
    # region files: every hex row in file order, the peel format
    z = np.load(r["rows"])
    assert set(z.files) == {"x", "y", "bed", "intissue", "round"} and len(z["bed"]) == n
    assert np.allclose(z["x"], S["x"] + 0.3 * PITCH, atol=1e-2) and z["bed"].dtype == np.int32
    assert (z["round"] == 0).all() and z["intissue"].mean() > 0.95
    beds = [ln.rstrip("\n").split("\t") for ln in open(r["beds"])]
    assert beds[0] == ["bed", "stable", "n_hex", "n_rows", "n_sections", "top_factors", "top_genes"]
    ids = [int(b[0]) for b in beds[1:]]
    assert ids == sorted(np.unique(z["bed"][z["bed"] >= 0]).tolist())
    assert all(b[1] == "1" and int(b[2]) > 0 for b in beds[1:])
    # 24 classes, one per tissue, each spanning both copies
    assert r["classes"] == NT and len(ids) == NT
    bed = z["bed"]
    for b in ids:
        m = bed == b
        t = np.bincount(S["tis"][m]).argmax()
        assert (S["tis"][m] == t).mean() > 0.95
        assert set(np.unique(S["copy"][m]).tolist()) == {0, 1}, f"class {b} in one copy only"
    assert len({np.bincount(S["tis"][bed == b]).argmax() for b in ids}) == NT
    assert (bed >= 0).mean() > 0.9
    # top genes include the tissue's markers
    for b in beds[1:]:
        m = bed == int(b[0])
        t = np.bincount(S["tis"][m]).argmax()
        top = b[6].split(", ")
        mk = {S["feats"][j] for j in S["markers"][t]}
        assert len(top) == 6 and len(mk & set(top)) >= 5, (top, mk)
        assert int(b[4]) == 2 and b[5].startswith("F")
    cl = [ln.rstrip("\n").split("\t") for ln in open(r["classes_tsv"])]
    assert cl[0] == ["class", "n_hex", "n_regions", "n_sections", "sections", "top_factors", "top_genes"]
    assert len(cl) == NT + 1 and all(c[4] == "0,1" for c in cl[1:])
    for j in rep["neighbour_lams"]:
        assert os.path.exists(f"{d}/tree/tree_{TR.lam_tag(j)}_rows.npz")
        assert os.path.exists(f"{d}/tree/classes_{TR.lam_tag(j)}.tsv")
    # the technical factor: found on two sections, nothing on one; a gene list without enough hits finds nothing
    _, hx, hy, _ = TR.read_hex_index(f"{d}/hex.txt")
    res, mod = seed_files(d)
    P, M, genes = TR.load_seeds(res, mod, hx, hy, TR.RESULTS_JOIN * PITCH, k=KF, missing_max=PS["missing_max"])
    C, _ = TR.consensus(P, M)
    assert genes == S["feats"]
    assert TR.technical_factors(C, S["copy"], genes, M[0], **TECHS) == [NT]
    assert TR.technical_factors(C, np.zeros(n, int), genes, M[0], **TECHS) == []
    assert TR.technical_factors(C, S["copy"], genes, M[0], **dict(TECHS, regex=r"^mt-", extra=())) == []
    Ce = C.copy()                                    # used evenly by both sections: not enriched -> kept
    Ce[:, NT] = C[S["copy"] == 1, NT].mean()
    tids, info = TR.technical_factors(Ce, S["copy"], genes, M[0], detail=True, **TECHS)
    assert tids == [] and not info[NT]["excluded"] and info[NT]["usage_shares"][0] >= 0.49
    assert abs(info[NT]["enrichment"] - 1) < 0.05 and info[NT]["hits"] >= TECHS["min_hits"]
    big = np.r_[np.flatnonzero(S["copy"] == 1), np.flatnonzero(S["copy"] == 0)[::4]]   # confined to ~80 % of rows
    tids, info = TR.technical_factors(C[big], S["copy"][big], genes, M[0], detail=True, **TECHS)
    assert tids == [NT] and info[NT]["row_shares"][1] > 0.75 and info[NT]["enrichment"] < TECHS["min_enrich"]
    assert rep["technical_candidates"][str(NT)]["excluded"] and rep["technical_candidates"][str(NT)]["section"] == 1
    # seed alignment recorded per matched factor; a seed whose model is another seed's refuses
    sa = rep["seed_alignment"]["seed2"]
    assert len(sa["perm"]) == len(sa["cos"]) == len(sa["r"]) == KF and min(sa["cos"]) > 0.9 and sa["below"] == []
    _, perms = TR.consensus(P, M)
    with pytest.raises(TR.TreeError, match="seed 2.*order of the results"):
        TR.seed_agreement([P[0], P[1]], [M[0], M[2]], [perms[0], perms[2]], floor=PS["align_min"],
                          refuse=PS["align_refuse"])
    D = TR.drop_factors(C, [NT])
    assert (D[:, NT] == 0).all() and np.allclose(D.sum(1)[C.sum(1) > 0], 1)
    # a lambda on the grid given by its tag (the finer neighbour): the same classes; a lambda off the grid refuses
    fine = TR.lam_tag(LAMS[np.flatnonzero(np.isclose(LAMS, r["lam"]))[0] - 1])
    rf = build(d, f"{d}/tree_fine", pup, lam=fine)
    assert rf["tag"] == fine and rf["classes"] == NT
    zc = np.load(f"{d}/tree_fine/tree_{fine}_rows.npz")
    assert TR.adjusted_rand(zc["bed"], z["bed"]) > 0.99
    with pytest.raises(TR.TreeError, match="not on the grid"):
        build(d, f"{d}/tree_bad", pup, lam=1234.0)


def test_load_seeds_missing(tmp_path, PS):
    d = str(tmp_path / "miss")
    write_slide(d, seed=1, copies=1, drop_seed3=0.03)
    _, hx, hy, _ = TR.read_hex_index(f"{d}/hex.txt")
    MM = PS["missing_max"]
    P, M, genes = TR.load_seeds(*seed_files(d, (1, 2)), hx, hy, TR.RESULTS_JOIN * PITCH, k=KF, missing_max=MM)
    assert len(P) == 2 and P[0].shape == (len(hx), KF) and M[0].shape == (KF, len(genes))
    assert (P[0].sum(1) == 0).sum() == (np.arange(len(hx)) % 199 == 5).sum()
    P1, _, _ = TR.load_seeds(*seed_files(d, (1,)), hx, hy, TR.RESULTS_JOIN * PITCH, missing_max=MM)
    assert P1[0].shape[1] == KF, "k None: seed 1's factor count"
    with pytest.raises(TR.TreeError, match="have no result row"):
        TR.load_seeds(*seed_files(d, (1, 3)), hx, hy, TR.RESULTS_JOIN * PITCH, k=KF, missing_max=MM)
    with pytest.raises(TR.TreeError, match="not a K=24 fit"):
        TR.load_seeds(*seed_files(d, (1,)), hx, hy, TR.RESULTS_JOIN * PITCH, k=24, missing_max=MM)
    rl = open(f"{d}/k25_s1.results.tsv").read().splitlines()           # one result row twice
    with open(f"{d}/dup.results.tsv", "w") as fh:
        fh.write("\n".join(rl + rl[1:2]) + "\n")
    with pytest.raises(TR.TreeError, match="dup.results.tsv.*one hex"):
        TR.load_seeds([f"{d}/dup.results.tsv"], [f"{d}/k25_s1.model.tsv"], hx, hy, TR.RESULTS_JOIN * PITCH, k=KF,
                      missing_max=MM)
    lines = open(f"{d}/k25_s1.model.tsv").read().splitlines()          # one factor too many
    with open(f"{d}/wide.model.tsv", "w") as fh:
        fh.write(lines[0] + f"\t{KF}\n" + "".join(ln + "\t0.5\n" for ln in lines[1:]))
    with pytest.raises(TR.TreeError, match=f"not a K={KF} model"):
        TR.load_seeds([f"{d}/k25_s1.results.tsv"], [f"{d}/wide.model.tsv"], hx, hy, TR.RESULTS_JOIN * PITCH, k=KF,
                      missing_max=MM)


def test_no_params(slide, tmp_path, pup, TECHS):
    """No Parameter file: build refuses (ParamsRequired, exit 4, naming tree_regions.<key>) before writing anything; a
    Parameter file with every required key but no technical gene names runs and says UNMEASURED."""
    d, _ = slide
    for prm in (None, PM.Params.none()):
        with pytest.raises(PM.ParamsRequired) as ei:
            build(d, str(tmp_path / "noprm"), prm)
        assert "tree_regions." in str(ei.value) and "--params" in str(ei.value) and ei.value.exit_code == 4
    assert not os.path.exists(tmp_path / "noprm"), "a refused build wrote its output directory"
    notech = PM.load(write_params(tmp_path / "notech.json", drop=("tech_genes", "tech_extra", "tech_top",
                                                                    "tech_min_hits", "tech_section_share",
                                                                    "tech_section_enrich")))
    r = build(d, str(tmp_path / "tree_notech"), notech)
    rep = json.load(open(r["report"]))
    assert r["excluded_factors"] == [] and rep["excluded_factors"] == []
    assert rep["technical_status"].startswith("UNMEASURED")
    assert rep["settings"]["tech_regex"] == "UNMEASURED" and rep["settings"]["tech_extra"] == "UNMEASURED"
    assert any(g["key"] == "tech_genes" and g["origin"] == "unmeasured" for g in rep["gates"])
    assert PM.is_unmeasured(TR.tech_settings(notech))
    assert PM.is_unmeasured(TR.tech_settings(notech, extra=[])), "an empty gene list is UNMEASURED, not 'none found'"
    assert PM.is_unmeasured(TR.tech_settings(None, extra=[]))
    with pytest.raises(TR.TreeError, match="list of gene names"):
        TR.tech_settings(pup, extra="Gm42418")
    with pytest.raises(PM.ParamsRequired, match="tree_regions.tech_top"):
        TR.tech_settings(notech, extra=["Rpl1"])
    assert TR.tech_settings(pup, extra=None)["extra"] == () and TR.tech_settings(pup)["extra"] == TECHS["extra"] != ()
    assert TR.tech_settings(pup, extra=None)["regex"] == TECHS["regex"]
    # declared technical names that match no gene of the model -> UNMEASURED, not "none"
    r8 = build(d, str(tmp_path / "tree_nomatch"), pup, tech_regex="^ZZZ_no_such_gene", tech_extra=["no_such_gene"])
    rep8 = json.load(open(r8["report"]))
    assert r8["excluded_factors"] == [] and rep8["technical_status"].startswith("UNMEASURED")
    assert "match none of the model" in rep8["technical_status"]
    assert rep8["settings"]["tech_regex"] == "^ZZZ_no_such_gene" and rep8["settings"]["tech_extra"] == ["no_such_gene"]


def test_unmeasured_still_renormalises(tmp_path, pup, monkeypatch):
    """UNMEASURED still renormalises the consensus rows (a row seed 3 lacks has 2/3 of the mass otherwise)."""
    d1 = str(tmp_path / "slide_miss3")
    write_slide(d1, seed=2, copies=1, drop_seed3=0.003)
    seen, orig = [], TR.section_trees
    monkeypatch.setattr(TR, "section_trees", lambda C, *a, **k: (seen.append(np.asarray(C)), orig(C, *a, **k))[1])
    build(d1, f"{d1}/tree_nomatch", pup, tech_regex="^ZZZ_no_such_gene", tech_extra=["no_such_gene"],
          sections=None, min_classes=1)
    s = seen[0].sum(1)
    bad = (s > 0) & (np.abs(s - 1) > 1e-3)
    assert not bad.any(), f"{int(bad.sum())} unnormalised consensus rows, e.g. {s[bad][:3]}"
    assert (np.abs(s - 1) <= 1e-3).sum() > 0.98 * len(s)


# ------------------------------------------------------------------ run_tree: the pipeline contract ----------------
def make_kit(kit_dir, results, relative=False):
    os.makedirs(kit_dir, exist_ok=True)
    with open(f"{kit_dir}/seeds.tsv", "w") as fh:
        fh.write("role\tpath\tbytes\tmd5\n")
        for i, r in enumerate(results):
            p = os.path.relpath(r, kit_dir) if relative else os.path.abspath(r)
            fh.write(f"{'reference' if i == 0 else 'other'}\t{p}\t{os.path.getsize(r)}\t-\n")
    return kit_dir


def chosen_files(d):
    """What the pipeline reads (tree_route._chosen_files): tree_report.json's chosen_lam, its region files and its one
    lambda_path.tsv row."""
    rep = json.load(open(os.path.join(d, "tree_report.json")))
    lam = float(rep["chosen_lam"])
    tag = TR.lam_tag(lam)
    rows, beds = (os.path.join(d, f"tree_{tag}_{s}") for s in ("rows.npz", "beds.tsv"))
    assert os.path.isfile(rows) and os.path.isfile(beds)
    lp = [ln.rstrip("\n").split("\t") for ln in open(os.path.join(d, "lambda_path.tsv"))]
    hit = [dict(zip(lp[0], ln)) for ln in lp[1:] if np.isclose(float(ln[0]), lam, rtol=1e-5, atol=0)]
    assert len(hit) == 1, f"the chosen lambda {lam:g} is on {len(hit)} rows of lambda_path.tsv"
    return lam, rows, beds, hit[0], rep


def test_run_tree_contract(slide, tmp_path, pup):
    d, S = slide
    res, _ = seed_files(d)
    kit = make_kit(str(tmp_path / "td" / "kit"), res, relative=True)
    r = TR.run_tree(d, kit, pup, sections=f"{d}/sections.npz", min_classes=20, k=KF, log=QUIET)
    out = str(tmp_path / "td" / "tree")
    assert r["out"] == out and r["outcome"] == "chosen" and r["seeds"][0][1].endswith("k25_s1.model.tsv")
    lam, rows, beds, row, rep = chosen_files(out)
    assert lam == r["lam"] and rows == r["rows"] and beds == r["beds"]
    assert rep["files"][rep["chosen_tag"]]["rows"] == rows and int(row["classes"]) == r["classes"] >= 20
    assert row["status"] == rep["chosen_status"] and row["rule"] == rep["cut_rule"]["rule"]
    assert abs(rep["settings"]["lattice_um"] - PITCH) < 1e-9, "the pitch comes from hex.json"
    # the regions contract: every hex row in hex-file order; every bed listed; every stable bed has rows
    _, hx, hy, _ = TR.read_hex_index(f"{d}/hex.txt")
    z = np.load(rows)
    assert len(z["bed"]) == len(hx) and np.allclose(z["x"], hx, atol=1e-2) and np.allclose(z["y"], hy, atol=1e-2)
    listed = [int(ln.split("\t", 1)[0]) for ln in open(beds).read().splitlines()[1:]]
    assert set(np.unique(z["bed"][z["bed"] >= 0]).tolist()) == set(listed)
    assert all((z["bed"] == b).sum() > 0 for b in listed)
    # same classes as build() on the same inputs; provenance with the gates
    b0 = np.load(TR.build(f"{d}/hex.txt", f"{d}/hex.feature.stats.tsv", *seed_files(d), f"{d}/sections.npz", PITCH,
                          str(tmp_path / "direct"), pup, k=KF, min_classes=20, log=QUIET)["rows"])["bed"]
    assert np.array_equal(b0, z["bed"])
    prov = json.load(open(r["provenance"]))
    assert prov["outputs"] and any(g["key"] == "min_classes" and g["origin"] == "flag" for g in prov["params"]["gates"])
    assert any(g["key"] == "lams_logspace" and g["origin"] == "params-file" for g in prov["params"]["gates"])
    # a second run into the same directory gives the same files (deterministic)
    r2 = TR.run_tree(d, kit, pup, sections=f"{d}/sections.npz", min_classes=20, k=KF, log=QUIET)
    assert r2["lam"] == r["lam"] and np.array_equal(np.load(r2["rows"])["bed"], z["bed"])


def test_run_tree_one_seed(slide, tmp_path, pup):
    d, _ = slide
    res, mod = seed_files(d, (1,))
    kit = make_kit(str(tmp_path / "kit1"), res)
    r = TR.run_tree(d, kit, pup, out=str(tmp_path / "tree1"), sections=f"{d}/sections.npz", min_classes=20, k=KF,
                    log=QUIET)
    rep = json.load(open(r["report"]))
    assert rep["seed_alignment"] == TR.NOT_MEASURED_ONE_SEED and rep["n_seeds"] == 1
    assert r["outcome"] == "chosen" and r["classes"] >= 20 and r["excluded_factors"] == [NT]
    # explicit seeds override the kit's list
    r2 = TR.run_tree(d, str(tmp_path / "no_kit_here"), pup, out=str(tmp_path / "tree1b"), seeds=list(zip(res, mod)),
                     sections=f"{d}/sections.npz", min_classes=20, k=KF, log=QUIET, provenance=False)
    assert r2["lam"] == r["lam"] and "provenance" not in r2


def test_run_tree_refusals(slide, tmp_path, pup):
    d, _ = slide
    res, _ = seed_files(d)
    kit = make_kit(str(tmp_path / "a" / "kit"), res)
    # a missing value exits 4 before any directory is written
    with pytest.raises(PM.ParamsRequired) as ei:
        TR.run_tree(d, kit, None, log=QUIET)
    assert ei.value.exit_code == 4
    nokit = PM.load(write_params(tmp_path / "nogap.json", drop=("kit.gap_ratio",)))
    with pytest.raises(PM.ParamsRequired, match="kit.gap_ratio"):
        TR.run_tree(d, kit, nokit, log=QUIET)
    nomc = PM.load(write_params(tmp_path / "nomc.json", drop=("min_classes",)))
    with pytest.raises(PM.ParamsRequired, match="tree_regions.min_classes.*--min-classes"):
        TR.run_tree(d, kit, nomc, sections=f"{d}/sections.npz", log=QUIET)
    assert not os.path.exists(tmp_path / "a" / "tree")
    # no seeds.tsv; a prep directory without hex.json; target_classes with a fixed lambda
    with pytest.raises(TR.TreeError, match="seeds.tsv") as ei:
        TR.run_tree(d, str(tmp_path / "empty_kit"), pup, log=QUIET)
    assert isinstance(ei.value, UserFixableError) and ei.value.exit_code == 4
    with pytest.raises(TR.TreeError, match="missing from the prep directory"):
        TR.run_tree(str(tmp_path), kit, pup, log=QUIET)
    with pytest.raises(TR.TreeError, match="needs lam='auto'"):
        TR.run_tree(d, kit, pup, lam=100, target_classes=10, log=QUIET)
    # a declared K (tree_regions.k) that is not the seeds' K refuses; without one, seed 1's K is used
    with pytest.raises(TR.TreeError, match="not a K=24 fit"):
        TR.run_tree(d, kit, pup, out=str(tmp_path / "k24"), sections=f"{d}/sections.npz", min_classes=20, log=QUIET)
    # clean cuts that never reach min_classes: exit 3 with the clean-cut lambdas, after both files are written
    out = str(tmp_path / "high")
    with pytest.raises(TR.LambdaChoice) as ei:
        TR.run_tree(d, kit, pup, out=out, sections=f"{d}/sections.npz", min_classes=500, k=KF, log=QUIET)
    assert ei.value.exit_code == 3 and ei.value.choices and all(c.startswith("--lam ") for c in ei.value.choices)
    rep = json.load(open(f"{out}/tree_report.json"))
    assert rep["outcome"] == "needs-choice" and rep["chosen_lam"] is None and os.path.isfile(f"{out}/lambda_path.tsv")
    # a fixed lambda without a clean cut (the coarsest grid lambda leaves too few regions) is a completed
    # NO-CLEAN-CUT result, not a question: no region files, the clean-cut lambdas listed in the report
    lams = TR.settings(pup)["lams"]
    out = str(tmp_path / "coarse")
    r = TR.run_tree(d, kit, pup, out=out, sections=f"{d}/sections.npz", lam=lams[-1], k=KF, log=QUIET)
    rep = json.load(open(r["report"]))
    assert r["outcome"] == rep["outcome"] == "NO-CLEAN-CUT" and r["rows"] is None and rep["files"] == {}
    assert rep["fixed_lam"] == pytest.approx(lams[-1]) and rep["chosen_lam"] is None
    assert rep["clean_cut_lams"] and TR.lam_tag(lams[-1]) not in rep["clean_cut_lams"]
    assert not [f for f in os.listdir(out) if f.startswith("tree_") and f.endswith("_rows.npz")]


def test_run_tree_no_clean_cut(slide, tmp_path):
    """No clean cut at any lambda is a completed result: lambda_path.tsv and tree_report.json, no region files."""
    d, _ = slide
    vals = json.loads(json.dumps(PUP_VALUES))
    vals["kit"]["band_min"] = 10 ** 6                  # no lambda can put that many regions in the band
    prm = PM.load(write_params(tmp_path / "nocut.json", values=vals))
    res, _ = seed_files(d)
    out = str(tmp_path / "nocut")
    r = TR.run_tree(d, make_kit(str(tmp_path / "kit"), res), prm, out=out, sections=f"{d}/sections.npz",
                    min_classes=20, k=KF, log=QUIET)
    rep = json.load(open(r["report"]))
    assert r["outcome"] == rep["outcome"] == "NO-CLEAN-CUT" and r["rows"] is None and rep["files"] == {}
    assert all(ln.rstrip("\n").split("\t")[5] != "" for ln in open(f"{out}/lambda_path.tsv"))
    assert not [f for f in os.listdir(out) if f.startswith("tree_") and f.endswith("_rows.npz")]
