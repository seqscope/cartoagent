"""`cartoagent coloc`, `coloc calls` and `plot coloc` (cartoagent/coloc.py, commands/coloc.py, commands/_plot/coloc.py).

Offline, on synthetic molecule tables made here. The statistics are checked three ways: known answers (shared
clusters, independent placement, separated labels), an independent brute-force count and null fit that share no
code with the module (every pixel pair listed, the same check the earlier analysis ran), and the module the
command was ported from (tests/data/reference_coexp.py, a copy of miniagent/coexp.py): same tokens, observed
counts, expected counts, fold and interval with the same seed. The CLI tests use the synthetic Catalog of
test_dataset (toy-single; its layer t12-f3 is given 5 labels here) and a made-up molecule table in place of the extraction.
"""

import importlib.util
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cartoagent import coloc as CX, layers as laymod, molecules as M, tools
from test_dataset import _tsv, env, store  # noqa: F401  (fixtures)

needs_punkst = pytest.mark.skipif(not tools.find_binary("punkst"), reason="punkst not built")
LAYER = "t12-f3"


# ---------------------------------------------------------------------------------------------- synthetic data

def molecules(x, y, k, layer="L", p1=0.8, second=None, rng=None):
    """Molecule table: K1 = k with probability p1; half of the molecules carry `second` with the rest."""
    x, y, k = np.asarray(x, float), np.asarray(y, float), np.asarray(k, int)
    if second is None:
        k2, p2 = np.full(len(k), -1), np.zeros(len(k))
    else:
        rng = rng or np.random.default_rng(5)
        k2 = np.where((rng.random(len(k)) < 0.5) & (k != second), second, -1)
        p2 = np.where(k2 >= 0, 1 - p1, 0.0)
    return pd.DataFrame({"x": x, "y": y, "gene": "G", "count": 1, f"{layer}_K1": k,
                         f"{layer}_P1": np.where(k2 >= 0, p1, 1.0), f"{layer}_K2": k2, f"{layer}_P2": p2,
                         f"{layer}_K3": -1, f"{layer}_P3": 0.0})


BG = 4      # the background label; 2 and 3 are two more labels with clusters of their own


def clustered(seed=0, width=1000, height=750, n_clusters=90, background=30000, layer="L", x0=0.0, y0=0.0):
    """Labels 0 and 1 share clusters of 5 um spread; labels 2 and 3 have clusters of their own; label 4 is the
    background, everywhere. (Five labels: with three the qi null reproduces every count.)"""
    rng = np.random.default_rng(seed)
    xs, ys, ks = [], [], []

    def add(n, pick):
        for c in rng.uniform(0, 1, (n, 2)) * (width, height):
            p = c + rng.normal(0, 5, (50, 2))
            xs.append(p[:, 0])
            ys.append(p[:, 1])
            ks.append(pick())

    add(n_clusters, lambda: rng.integers(0, 2, 50))
    add(max(n_clusters // 2, 2), lambda: np.full(50, 2))
    add(max(n_clusters // 2, 2), lambda: np.full(50, 3))
    bg = rng.uniform(0, 1, (background, 2)) * (width, height)
    x = np.concatenate(xs + [bg[:, 0]])
    y = np.concatenate(ys + [bg[:, 1]])
    k = np.concatenate(ks + [np.full(background, BG)])
    ok = (x >= 0) & (x < width) & (y >= 0) & (y < height)
    return molecules(x[ok] + x0, y[ok] + y0, k[ok], layer=layer, second=BG, rng=rng)


def scattered(seed=1, width=1000, height=750, n=4000, background=30000):
    """Labels 0 to 3 each placed uniformly at random, independently, in a background of label 4."""
    rng = np.random.default_rng(seed)
    pts = rng.uniform(0, 1, (4 * n + background, 2)) * (width, height)
    k = np.concatenate([np.repeat(np.arange(4), n), np.full(background, BG)])
    return molecules(pts[:, 0], pts[:, 1], k)


def separated(seed=2, width=1000, height=750, n=4000, background=30000):
    """Label 0 only in the left 80 um of every 250 um column, label 1 only in the right 80 um: never within
    30 um of each other inside a window. Labels 2 and 3 are uniform, label 4 is the background."""
    rng = np.random.default_rng(seed)
    col = rng.integers(0, width // 250, 2 * n) * 250.0
    off = rng.uniform(0, 80, 2 * n)
    x = np.concatenate([col[:n] + off[:n], col[n:] + 170 + off[n:]])
    y = rng.uniform(0, height, 2 * n)
    rest = rng.uniform(0, 1, (2 * n + background, 2)) * (width, height)
    k = np.concatenate([np.zeros(n, int), np.ones(n, int), np.full(n, 2), np.full(n, 3), np.full(background, BG)])
    return molecules(np.concatenate([x, rest[:, 0]]), np.concatenate([y, rest[:, 1]]), k)


def pairs_of(df, soft=True, labels=None, roi="r", **kw):
    tok, labs, _ = CX.tokens_from_molecules(df, "L", labels, soft=soft)
    return CX.run_region(tok, labs, roi=roi, soft=soft, **kw)


def row(pairs, a, b, radius):
    r = pairs[(pairs["a"] == str(a)) & (pairs["b"] == str(b)) & (pairs["radius"] == str(radius))]
    assert len(r) == 1, (a, b, radius, len(r))
    return r.iloc[0]


# ---------------------------------------------------------------------------------------------- brute force

def brute_ipf(O, Q, tol=1e-12, it_max=20000):
    """The quasi-independence fit as the earlier analysis checked it (its verify script, not the module)."""
    R, C = O.sum(1), O.sum(0)
    u, v = np.ones(len(R)), np.ones(len(C))
    for _ in range(it_max):
        qv = Q @ v
        u = np.divide(R, qv, out=np.zeros_like(R), where=qv > 0)
        qu = Q.T @ u
        v = np.divide(C, qu, out=np.zeros_like(C), where=qu > 0)
        if np.max(np.abs(u * (Q @ v) - R) / np.where(R > 0, R, 1)) < tol:
            break
    return u[:, None] * v[None, :] * Q


def brute_window(tok, labels, r_in, r_out, pixel_um=2.0):
    """(O, E_qi, n) of one window's tokens for pixel pairs p != q with r_in <= |p - q| < r_out, by listing them."""
    li = {k: i for i, k in enumerate(labels)}
    key = tok["ix"].to_numpy() * 10_000_000 + tok["iy"].to_numpy()
    pid, uniq = pd.factorize(key)
    Mx = np.zeros((len(uniq), len(labels)))
    np.add.at(Mx, (pid, tok["token"].map(li).to_numpy()), tok["mass"].to_numpy())
    xy = np.stack([uniq // 10_000_000, uniq % 10_000_000], 1).astype(float) * pixel_um
    d2 = ((xy[:, None, :] - xy[None, :, :]) ** 2).sum(-1)
    A = ((d2 >= r_in ** 2) & (d2 < r_out ** 2)).astype(float)
    np.fill_diagonal(A, 0.0)
    O = Mx.T @ A @ Mx
    n = Mx.sum(0)
    Q = np.outer(n, n) - Mx.T @ Mx
    np.fill_diagonal(Q, 0.0)
    Oc = O.copy()
    np.fill_diagonal(Oc, 0.0)
    return O, brute_ipf(Oc, Q), n


# ---------------------------------------------------------------------------------------------- tokens

def test_tokens_soft_mass_hard_top_label_and_other():
    # pixel (0, 0): label 0 mass 0.6 + 0.6, label 1 mass 0.4 + 0.4 and one molecule of label 3; pixel (5, 0): a tie
    df = pd.DataFrame({"x": [0.5, 1.5, 1.0, 10.5, 10.6], "y": [0.5, 1.0, 1.9, 0.2, 0.3], "count": [1, 1, 2, 1, 1],
                       "L_K1": [0, 0, 3, 2, 1], "L_P1": [0.6, 0.6, 0.5, 1.0, 1.0],
                       "L_K2": [1, 1, -1, -1, -1], "L_P2": [0.4, 0.4, 0.0, 0.0, 0.0]})
    soft, labs, info = CX.tokens_from_molecules(df, "L", None, soft=True)
    assert labs == ["0", "1", "2", "3", "other"] and info["pixels"] == 2 and info["tokens"] == 5
    m = soft.set_index(["ix", "iy", "token"])["mass"]
    assert m[(0, 0, "0")] == pytest.approx(1.2) and m[(0, 0, "1")] == pytest.approx(0.8)
    assert m[(0, 0, "3")] == pytest.approx(1.0) and m[(5, 0, "2")] == 1.0 and m[(5, 0, "1")] == 1.0
    hard, _, hinfo = CX.tokens_from_molecules(df, "L", None, soft=False)
    h = hard.set_index(["ix", "iy"])
    assert len(hard) == 2 and hinfo["mode"] == "hard" and (hard["mass"] == 1.0).all()
    assert h.at[(0, 0), "token"] == "0" and h.at[(5, 0), "token"] == "1"      # a tie goes to the lowest id
    # a short list: the unlisted labels of a pixel become ONE 'other' token
    short, labs2, _ = CX.tokens_from_molecules(df, "L", [0], soft=True)
    s = short.set_index(["ix", "iy", "token"])["mass"]
    assert labs2 == ["0", "other"] and s[(0, 0, "other")] == pytest.approx(1.8) and s[(5, 0, "other")] == 2.0
    with pytest.raises(CX.ColocInputError, match="no label columns"):
        CX.tokens_from_molecules(df, "missing", None)
    assert CX.parse_labels("all") is None and CX.parse_labels("3, 1,3") == [3, 1]
    with pytest.raises(CX.ColocInputError):
        CX.parse_labels("3,x")


def test_bands_and_options():
    assert [b["label"] for b in CX.band_list([30, 7, 15])] == ["7", "15", "30", "ring:7-15", "ring:15-30"]
    assert CX.band_label("15.0") == "15" and CX.band_label("15-30") == "ring:15-30" == CX.band_label("ring:15-30")
    assert CX.parse_radii("7,15,30") == [7.0, 15.0, 30.0] == CX.parse_radii(["30", "7 15"])
    CX.validate_options([7, 15, 30])
    for kw in ({"radii": []}, {"radii": [1.5]}, {"radii": [200], "window_um": 250}, {"min_window_tokens": 1},
               {"min_window_area": 2}, {"n_boot": -1}, {"expect": "nbr", "soft": True}, {"expect": "x"}):
        with pytest.raises(CX.ColocInputError):
            CX.validate_options(**{"radii": [7, 15, 30], **kw})


# ---------------------------------------------------------------------------------------------- counts

def test_ring_excludes_the_pixels_of_the_disk():
    """One A pixel; B pixels 6, 20 and exactly 30 um away, and B mass inside the A pixel itself."""
    tok = pd.DataFrame({"ix": [50, 53, 60, 65, 50], "iy": [50, 50, 50, 50, 50],
                        "token": ["0", "1", "1", "1", "1"], "mass": [1.0, 2.0, 3.0, 5.0, 7.0]})
    li = tok["token"].astype(int).to_numpy()
    Od, n, S = CX.grid_counts(tok["ix"], tok["iy"], li, tok["mass"], 2, [7, 15, 30], integer=True)
    assert n.tolist() == [1.0, 17.0] and S[0, 1] == 7.0          # the same-pixel pair is only in S
    assert Od[:, 0, 1].tolist() == [2.0, 2.0, 5.0]               # 30 um exactly is outside the 30 um disk (strict)
    assert Od[:, 1, 0].tolist() == [2.0, 2.0, 5.0]
    bands = CX.to_bands(Od, [7, 15, 30], integer=True)
    labels = [b["label"] for b in CX.band_list([7, 15, 30])]
    got = dict(zip(labels, bands[:, 0, 1].tolist()))
    assert got == {"7": 2.0, "15": 2.0, "30": 5.0, "ring:7-15": 0.0, "ring:15-30": 3.0}
    # the ring holds no pixel pair of the disk it starts at: disk + ring = the larger disk, pair by pair
    assert np.allclose(bands[1] + bands[4], bands[2])


def test_counts_and_null_match_brute_force():
    """Soft and hard tokens of one window: every band's counts and expected counts against a pixel-pair listing."""
    df = clustered(seed=3, width=250, height=250, n_clusters=14, background=2500)
    for soft in (True, False):
        tok, labs, _ = CX.tokens_from_molecules(df, "L", None, soft=soft)
        ws = CX.window_stats(tok, labs, [7, 15, 30])
        assert len(ws["windows"]) == 1 and ws["converged"] == 1.0
        for bi, band in enumerate(ws["bands"]):
            O, E, n = brute_window(tok, labs, band["r_in"], band["r_out"])
            assert np.allclose(ws["O"][0, bi], O, rtol=1e-9, atol=1e-7), (soft, band)
            off = ~np.eye(len(labs), dtype=bool)
            assert np.allclose(ws["E"][0, bi][off], E[off], rtol=1e-6, atol=1e-6), (soft, band)
            assert np.allclose(ws["n"][0], n)
            # the null keeps every label's number of cross-label neighbours, and says nothing about a label
            # with itself
            Oc = np.where(off, ws["O"][0, bi], 0.0)
            assert np.allclose(ws["E"][0, bi].sum(1), Oc.sum(1), rtol=1e-6)
            assert np.all(np.diag(ws["E"][0, bi]) == 0)
        if not soft:
            assert ws["integer"] and np.all(ws["O"] == np.rint(ws["O"]))


def test_shared_clusters_independent_and_separated_labels():
    shared = pairs_of(clustered(seed=0))[0]
    for radius in ("7", "15", "30", "ring:7-15"):
        r = row(shared, 0, 1, radius)
        assert r["fold"] > 1.5 and r["ci_lo"] > 1 and r["supported"] == 1 and r["n_windows"] == 12, radius
        assert r["log2fold"] == pytest.approx(math.log2(r["fold"])) and r["obs"] / r["exp"] == pytest.approx(r["fold"])
    assert row(shared, 0, 1, "15")["fold"] > row(shared, 0, 1, "ring:15-30")["fold"]     # 5 um clusters: local
    assert row(shared, 0, 4, "15")["fold"] < 1 and set(shared["mode"]) == {"soft"} and set(shared["expect"]) == {"qi"}
    assert row(shared, 0, 1, "15")["share_a"] == pytest.approx(row(shared, 0, 2, "15")["share_a"])
    free = pairs_of(scattered())[0]
    for radius in ("15", "30", "ring:15-30"):
        r = row(free, 0, 1, radius)
        assert abs(r["log2fold"]) < 0.12 and r["ci_lo"] < 1.05 and r["ci_hi"] > 0.95, (radius, r["fold"])
    apart = pairs_of(separated())[0]
    for radius in ("7", "15", "30"):
        r = row(apart, 0, 1, radius)
        assert r["fold"] < 0.05 and (math.isnan(r["ci_hi"]) or r["ci_hi"] < 1), radius
    # the hard-label run tells the same three stories
    assert row(pairs_of(clustered(seed=0), soft=False)[0], 0, 1, "15")["fold"] > 1.5
    assert abs(row(pairs_of(scattered(), soft=False)[0], 0, 1, "15")["log2fold"]) < 0.15
    assert row(pairs_of(separated(), soft=False)[0], 0, 1, "15")["fold"] < 0.05


def test_all_labels_and_a_short_list_give_different_expected_counts():
    """The null is fitted over the FULL table: merging labels into 'other' changes exp of the same pair."""
    df = clustered(seed=4)
    full, _, info = pairs_of(df)
    short, _, _ = pairs_of(df, labels=[0, 1, 2])              # 3 (clustered) and 4 (background) become 'other'
    assert info["labels_with_mass"] == 5 and set(short["a"]) | set(short["b"]) == {"0", "1", "2", "other"}
    for radius in ("7", "15", "30", "ring:15-30"):
        a, b = row(full, 0, 1, radius), row(short, 0, 1, radius)
        assert a["obs"] == pytest.approx(b["obs"], rel=1e-9)          # the same pairs are counted
        assert abs(a["exp"] - b["exp"]) > 0.01 * a["exp"], radius    # against another null
    # the shares are of the whole region either way
    assert row(full, 0, 1, "15")["share_a"] == pytest.approx(row(short, 0, 1, "15")["share_a"])
    # --report-min-share leaves rare labels out of the table but not out of the null
    third = sorted(info["shares"].values())[2]                           # keeps the three largest labels
    cut = pairs_of(df, report_min_share=third)[0]
    kept = sorted(set(cut["a"]) | set(cut["b"]))
    assert len(kept) == 3 and "4" in kept and len(cut) == 3 * 5
    assert row(cut, kept[0], kept[1], "15")["exp"] == pytest.approx(row(full, kept[0], kept[1], "15")["exp"])
    # three labels or fewer: the null reproduces every count, so the command refuses instead of printing x1
    with pytest.raises(CX.ColocInputError, match="at least four labels"):
        pairs_of(df, labels=[0, 1])
    assert pairs_of(df, labels=[0, 1], soft=False, expect="nbr")[2]["windows_used"] == 12


def test_window_gate_uses_the_region_polygon():
    """A region with a wide body and a thin arm: the arm's windows hold molecules and lie inside the bbox, but
    less than 10% of each lies inside the polygon."""
    import shapely
    body = shapely.box(0, 0, 250, 500)
    arm = shapely.box(250, 240, 1000, 258)                # 18 um high: at most 2500 um2 per window, 4% of 62500
    poly = body.union(arm)
    rng = np.random.default_rng(6)
    n = 40000
    x, y = rng.uniform(0, 1000, n), rng.uniform(0, 500, n)
    inside = shapely.contains_xy(poly, x, y)
    df = molecules(x[inside], y[inside], rng.integers(0, 5, int(inside.sum())))
    tok, labs, _ = CX.tokens_from_molecules(df, "L", None)

    def area_poly(x0, y0, x1, y1):
        return float(poly.intersection(shapely.box(x0, y0, x1, y1)).area)

    bx0, by0, bx1, by1 = poly.bounds

    def area_bbox(x0, y0, x1, y1):
        return max(0.0, min(x1, bx1) - max(x0, bx0)) * max(0.0, min(y1, by1) - max(y0, by0))

    by_poly = CX.window_stats(tok, labs, [7, 15, 30], area_fn=area_poly)
    by_bbox = CX.window_stats(tok, labs, [7, 15, 30], area_fn=area_bbox)
    used_poly = {w["id"] for w in by_poly["windows"] if w["used"]}
    used_bbox = {w["id"] for w in by_bbox["windows"] if w["used"]}
    assert used_poly == {"w0_0", "w0_1"}
    assert used_bbox == {f"w{i}_{j}" for i in range(4) for j in range(2)} and used_poly < used_bbox
    dropped = [w for w in by_poly["windows"] if not w["used"]]
    assert len(dropped) == 6 and all(w["enough_tokens"] and not w["enough_area"] for w in dropped)
    assert sorted({round(w["area"]) for w in dropped}) == [2000, 2500]      # 8 and 10 um of the arm per window
    # the gate decides which windows are pooled, and so the result
    p_poly, _, i_poly = CX.run_region(tok, labs, area_fn=area_poly)
    p_bbox, _, i_bbox = CX.run_region(tok, labs, area_fn=area_bbox)
    assert (i_poly["windows_used"], i_poly["windows_outside_region"]) == (2, 6) and i_bbox["windows_used"] == 8
    assert row(p_poly, 0, 1, "15")["obs"] < row(p_bbox, 0, 1, "15")["obs"]
    assert row(p_poly, 0, 1, "15")["windows_used"] == 2 and row(p_poly, 0, 1, "15")["ci_reliable"] == 0
    # no polygon (the whole Sample): every window with enough tokens counts
    assert CX.run_region(tok, labs)[2]["windows_used"] == 8
    with pytest.raises(CX.ColocInputError, match="no window"):
        CX.window_stats(tok, labs, [7, 15, 30], area_fn=lambda *b: 0.0)


def test_windows_table_and_bootstrap_are_repeatable():
    df = clustered(seed=7)
    a, wa, _ = pairs_of(df, windows_table=True)
    b, _, _ = pairs_of(df)
    pd.testing.assert_frame_equal(a, b)                                   # same seed, same interval
    c, _, _ = pairs_of(df, seed=2)
    assert not np.allclose(a["ci_lo"], c["ci_lo"]) and np.allclose(a["fold"], c["fold"])
    none, _, _ = pairs_of(df, n_boot=0)
    assert none["ci_lo"].isna().all() and np.allclose(none["fold"], a["fold"])
    assert list(wa.columns) == CX.WINDOW_COLS and wa["window"].nunique() == 12
    w = wa[(wa["a"] == "0") & (wa["b"] == "1") & (wa["radius"] == "15")]
    r = row(a, 0, 1, "15")
    assert w["obs"].sum() == pytest.approx(r["obs"]) and w["exp"].sum() == pytest.approx(r["exp"])
    mult = CX.boot_multipliers(12, 50, 1)
    assert mult.shape == (50, 12) and (mult.sum(1) == 12).all() and np.array_equal(mult, CX.boot_multipliers(12, 50, 1))


def test_a_window_with_fewer_than_four_labels_adds_to_no_pair():
    """With three labels or fewer the null reproduces every count, so such a window would pull the pooled fold
    toward x1. It gets E = 0 and is left out of every pair (as the earlier analysis left such windows out)."""
    df = clustered(seed=8, width=1000, height=500, n_clusters=60, background=20000)
    plain = pairs_of(df)
    assert plain[2]["windows_used"] == 8 and plain[2]["windows_too_few_labels"] == 0
    # a ninth window to the right that holds labels 0, 1 and the background only, placed independently
    rng = np.random.default_rng(3)
    pts = rng.uniform(0, 1, (9000, 2)) * (250, 250) + (1000, 0)
    extra = molecules(pts[:, 0], pts[:, 1], np.concatenate([np.zeros(1500, int), np.ones(1500, int),
                                                             np.full(6000, BG)]))
    both = pd.concat([df, extra], ignore_index=True)
    pr, wt, info = pairs_of(both, windows_table=True)
    assert info["windows_used"] == 9 and info["windows_too_few_labels"] == 1
    a, b = row(plain[0], 0, 1, "15"), row(pr, 0, 1, "15")
    assert b["obs"] == pytest.approx(a["obs"]) and b["exp"] == pytest.approx(a["exp"])     # the window adds nothing
    assert b["n_windows"] == a["n_windows"] == 8
    w = wt[(wt["window"] == "w4_0") & (wt["a"] == "0") & (wt["b"] == "1") & (wt["radius"] == "15")]
    assert len(w) == 1 and w["exp"].iloc[0] == 0 and w["obs"].iloc[0] > 0                  # still listed, E = 0
    # hard labels and the earlier null are not touched by this rule
    assert pairs_of(both, soft=False, expect="nbr")[2]["windows_too_few_labels"] == 0


def test_the_null_fit_is_as_tight_as_the_earlier_check():
    assert CX.IPF_TOL == 1e-12 and CX.IPF_MAX_ITER == 20000


# ---------------------------------------------------------------------------------------------- the reference

def reference():
    path = Path(__file__).parent / "data" / "reference_coexp.py"
    spec = importlib.util.spec_from_file_location("reference_coexp", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _lg(v):
    return float("-inf") if v <= 0 else math.log2(v)


def _hard_table(seed=11):
    return clustered(seed=seed, width=750, height=500, n_clusters=45, background=9000)


def test_same_numbers_as_the_module_it_was_ported_from():
    """Hard pixel tokens, the nbr null, 250 um windows, 1000 resamples with seed 1: tokens, observed, expected,
    fold and interval equal those of miniagent/coexp.py (its own functions, fed with brute-force neighbour
    counts in place of the punkst run)."""
    ref = reference()
    df = _hard_table()
    radii, listed = [7.0, 15.0, 30.0], [0, 1, 2, 3]            # label 4 becomes 'other'
    kc, pc = CX.layer_columns(df, "L")
    rt = ref.factor_tokens(df["x"].to_numpy(), df["y"].to_numpy(), df["count"].to_numpy(), df[kc].to_numpy(),
                           df[pc].to_numpy(), listed, pixel_um=2.0, other="token")
    tok, labs, _ = CX.tokens_from_molecules(df, "L", listed, soft=False)
    assert labs == ["0", "1", "2", "3", "other"]
    mine = tok.assign(x=(tok["ix"] + 0.5) * 2.0, y=(tok["iy"] + 0.5) * 2.0).sort_values(["x", "y"])
    theirs = rt.sort_values(["x", "y"])
    assert np.array_equal(mine["x"].to_numpy(), theirs["x"].to_numpy())
    assert np.array_equal(mine["y"].to_numpy(), theirs["y"].to_numpy())
    assert mine["token"].tolist() == theirs["token"].tolist()
    # the reference's windows, counts (|d| < r, each point also with itself: punkst's rule up to v0.1.5; v0.1.6
    # also counts |d| = r) and statistics
    lab_idx = {lab: i for i, lab in enumerate(labs)}
    x, y = np.round(rt["x"].to_numpy(float), 2), np.round(rt["y"].to_numpy(float), 2)
    li = rt["token"].map(lab_idx).to_numpy()
    uniq, wi = np.unique(np.stack([np.floor(x / 250).astype(int), np.floor(y / 250).astype(int)], 1), axis=0,
                         return_inverse=True)
    wi = np.asarray(wi).reshape(-1)
    L, W = len(labs), len(uniq)
    nw = np.zeros((W, L), dtype=np.int64)
    np.add.at(nw, (wi, li), 1)
    assert (nw.sum(1) >= ref.MIN_WINDOW_TOKENS).all()
    Cw = np.zeros((W, len(radii), L, L), dtype=np.int64)
    for w in range(W):
        s = wi == w
        d2 = (x[s][:, None] - x[s][None, :]) ** 2 + (y[s][:, None] - y[s][None, :]) ** 2
        onehot = np.eye(L, dtype=np.int64)[li[s]]
        for ri, r in enumerate(radii):
            Cw[w, ri] = onehot.T @ (d2 < r * r).astype(np.int64) @ onehot
    O, E = ref.expected(Cw, nw[:, None, :], np.zeros(L, int))
    P = ref.pool(O, E, nw, min_points=ref.MIN_POINTS, n_boot=ref.N_BOOT, seed=ref.SEED)
    sup = ref.supported(P)
    # the port, with the earlier null
    ws = CX.window_stats(tok, labs, radii, expect="nbr")
    assert [w["id"] for w in ws["windows"]] == [f"w{a}_{b}" for a, b in uniq]      # the order of the draws
    assert np.array_equal(ws["O"][:, :3], O) and np.allclose(ws["E"][:, :3], E, rtol=1e-12, atol=0)
    assert np.array_equal(CX.boot_multipliers(W), ref.boot_multipliers(W, ref.N_BOOT, ref.SEED))
    pairs, _, info = CX.run_region(tok, labs, radii=radii, soft=False, expect="nbr")
    assert info["windows_used"] == W == 6
    checked = 0
    for ri, r in enumerate(radii):
        for a in range(L):
            for b in range(a + 1, L):
                m = row(pairs, labs[a], labs[b], f"{r:g}")
                assert 2 * m["obs"] == pytest.approx(P["Osym"][ri, a, b], rel=1e-12)
                assert 2 * m["exp"] == pytest.approx(P["Esym"][ri, a, b], rel=1e-12)
                assert m["log2fold"] == pytest.approx(P["log2oe_sym"][ri, a, b], rel=1e-10, abs=1e-12)
                assert _lg(m["ci_lo"]) == pytest.approx(P["ci_sym_lo"][ri, a, b], rel=1e-9, abs=1e-12)
                assert _lg(m["ci_hi"]) == pytest.approx(P["ci_sym_hi"][ri, a, b], rel=1e-9, abs=1e-12)
                assert m["n_windows"] == P["n_windows"][ri, a, b]
                # nbr is directed: the port's support uses the mean of the two directions
                if sup[ri, a, b] and sup[ri, b, a]:
                    assert m["supported"] == 1
                checked += 1
    assert checked == 30
    # the qi null on the same tokens gives the same observed counts and another expectation
    qi = CX.run_region(tok, labs, radii=radii, soft=False, expect="qi")[0]
    assert row(qi, 0, 1, "15")["obs"] == pytest.approx(row(pairs, 0, 1, "15")["obs"])
    assert row(qi, 0, 1, "15")["exp"] != pytest.approx(row(pairs, 0, 1, "15")["exp"], rel=1e-3)


def _pixel_pair_at(radius, pixel_um=2.0):
    """Is there a pair of pixel centres at exactly this distance? (a whole number n = i*i + j*j with
    pixel_um * sqrt(n) = radius)"""
    n = (radius / pixel_um) ** 2
    if abs(n - round(n)) > 1e-9:
        return False
    n = round(n)
    return any(math.isqrt(n - i * i) ** 2 == n - i * i for i in range(math.isqrt(n) + 1))


@needs_punkst
def test_same_numbers_as_a_run_of_the_reference_module(tmp_path):
    """The reference module run for real (its punkst pts2tiles + cooccurrence per window) against the port.

    The radii are 7, 15 and 31 um, not the default 7, 15, 30: on the 2 um pixel grid some pixel centres are
    exactly 30 um apart (15 pixels along a row, or 9 and 12), and punkst releases differ on such a pair. Up to
    v0.1.5 `cooccurrence` counts a pair when its distance is below the radius, as the port and the reference's
    text do; from v0.1.6 on it also counts a pair at exactly the radius. (Measured 2026-12-02 with v0.1.6 at
    30 um: the reference's counts are 0.4 to 3 % above the port's, log2 fold apart by up to 0.03.) No pixel pair
    lies at 7, 15 or 31 um, so there the two rules give the same counts and this test holds for every release;
    it still compares every pair of labels at three radii with a real punkst run."""
    ref = reference()
    df = _hard_table(seed=21)
    listed = [0, 1, 2, 3]
    radii = [7.0, 15.0, 31.0]
    assert not any(_pixel_pair_at(r) for r in radii) and _pixel_pair_at(30.0)
    rt, rlabs, classes, _ = ref.tokens_from_molecules(df, None, listed, "L", 2.0, "token", "drop")
    out = tmp_path / "ref"
    paths = ref.run_coexp(rt, rlabs, classes, str(out), tools.find_binary("punkst"), radii=radii,
                          window_um=250, threads=1, jobs=1, roi_run=False)
    assert paths
    rp = pd.read_csv(f"{out}.pairs.tsv", sep="\t", dtype={"a": str, "b": str})
    tok, labs, _ = CX.tokens_from_molecules(df, "L", listed, soft=False)
    assert labs == rlabs
    pairs = CX.run_region(tok, labs, radii=radii, soft=False, expect="nbr")[0]
    n, seen = 0, set()
    for r in rp[rp["a"] < rp["b"]].itertuples(index=False):
        if r.a == "other" or not np.isfinite(r.log2oe_sym):
            continue
        m = row(pairs, r.a, r.b, f"{r.radius:g}")
        assert m["log2fold"] == pytest.approx(r.log2oe_sym, rel=2e-5, abs=2e-5)      # the file has 6 digits
        assert _lg(m["ci_lo"]) == pytest.approx(r.ci_sym_lo, rel=2e-5, abs=2e-5)
        assert _lg(m["ci_hi"]) == pytest.approx(r.ci_sym_hi, rel=2e-5, abs=2e-5)
        assert m["n_windows"] == r.n_windows
        n += 1
        seen.add(float(r.radius))
    assert n >= 15 and seen == set(radii)


# ---------------------------------------------------------------------------------------------- calls

def pairs_row(roi, b, fold, lo, hi, n_windows=12, radius="15", a="7", supported=1, share_a=0.05, share_b=0.05,
              mode="soft"):
    return {"roi": roi, "a": a, "b": b, "name_a": "Focus", "name_b": f"P{b}", "radius": radius, "obs": 100.0,
            "exp": 100.0 / fold if fold else 50.0, "fold": fold, "log2fold": math.log2(fold) if fold else -np.inf,
            "ci_lo": lo, "ci_hi": hi, "n_windows": n_windows, "supported": supported, "share_a": share_a,
            "share_b": share_b, "mode": mode, "layer": "L"}


def hand_tables():
    """Focus 7 against partners in regions A B C (+ D for some), each row a case of the rules."""
    S, H = [], []

    def add(roi, b, fold, lo, hi, hard=None, ring=None, **kw):
        S.append(pairs_row(roi, b, fold, lo, hi, **kw))
        if hard is not None:
            H.append(pairs_row(roi, b, hard, hard * 0.8, hard * 1.2, mode="hard", a=kw.get("a", "7")))
        if ring is not None:
            S.append(pairs_row(roi, b, ring[0], ring[1], ring[2], radius="ring:15-30"))

    # 10: clear up in A, B, C (ring clear in A and B only)
    add("A", "10", 3.0, 2.0, 4.0, hard=2.5, ring=(1.5, 1.2, 1.9))
    add("B", "10", 2.0, 1.5, 2.6, hard=1.8, ring=(1.4, 1.1, 1.8))
    add("C", "10", 1.6, 1.42, 1.9, hard=1.2, ring=(1.1, 0.9, 1.3))
    # 11: clear down in A and B, testable but the interval includes x1 in C
    add("A", "11", 0.4, 0.3, 0.6, hard=0.5, ring=(0.7, 0.5, 0.9))
    add("B", "11", 0.5, 0.35, 0.7, hard=0.6, ring=(0.8, 0.6, 0.95))
    add("C", "11", 0.6, 0.3, 1.2, hard=0.7, ring=(0.9, 0.7, 0.99))
    # 12: every way of not being clear, one per region
    add("A", "12", 1.3, 1.1, 1.5, hard=1.2)                            # interval fine, fold too small
    add("B", "12", 2.0, 1.5, 2.6, hard=0.8)                            # the hard labels disagree in sign
    add("C", "12", 2.0, 1.5, 2.6, hard=1.8, n_windows=7)               # too few windows: estimate only
    add("D", "12", 2.0, 1.5, 2.6)                                      # no hard row: estimate only
    # 13: up in A and B, clear DOWN in C: never replicated
    add("A", "13", 2.0, 1.5, 2.6, hard=1.8)
    add("B", "13", 2.0, 1.5, 2.6, hard=1.8)
    add("C", "13", 0.4, 0.3, 0.6, hard=0.5)
    # 14: rare partner in A (not estimated), rare focus in B, not supported in C, clear in D
    add("A", "14", 2.0, 1.5, 2.6, hard=1.8, share_b=0.001)
    add("B", "14", 2.0, 1.5, 2.6, hard=1.8, share_a=0.001)
    add("C", "14", 2.0, 1.5, 2.6, hard=1.8, supported=0)
    add("D", "14", 2.0, 1.5, 2.6, hard=1.8)
    # a pair without the focus, and the focus as the second label of a row
    add("A", "11", 9.0, 8.0, 10.0, hard=9.0, a="10")
    S.append({**pairs_row("A", "7", 2.0, 1.5, 2.6, a="3"), "share_a": 0.05, "share_b": 0.05})
    H.append(pairs_row("A", "7", 1.5, 1.2, 1.8, a="3", mode="hard"))
    return pd.DataFrame(S), pd.DataFrame(H)


def test_calls_rules_on_hand_made_tables():
    soft, hard = hand_tables()
    calls, rep = CX.make_calls(soft, hard, "7", "15", "15-30")
    c = calls.set_index(["partner", "roi"])
    assert list(calls.columns) == CX.CALL_COLS and set(calls["roi"]) == {"A", "B", "C", "D"}
    assert set(calls["partner"]) == {"3", "10", "11", "12", "13", "14"}
    # clear: interval, fold, hard sign, windows, shares
    assert c.loc[("10", "A"), ["status", "call", "ring_call"]].tolist() == ["clear", "up", "up"]
    assert c.loc[("10", "C"), ["status", "call", "ring_call"]].tolist() == ["clear", "up", "ns"]
    assert c.at[("10", "A"), "hard_fold"] == 2.5 and c.at[("10", "A"), "ring_fold"] == 1.5
    assert c.loc[("11", "A"), ["status", "call", "ring_call"]].tolist() == ["clear", "down", "down"]
    assert c.loc[("11", "C"), ["status", "call", "reason"]].tolist() == ["testable", "ns", "ci_includes_1"]
    assert c.at[("11", "C"), "ring_call"] == "down"                    # the ring is called on its own interval
    assert c.loc[("12", "A"), ["status", "reason"]].tolist() == ["testable", "|log2|<0.5"]
    assert c.loc[("12", "B"), ["status", "reason"]].tolist() == ["testable", "hard_sign_differs"]
    assert c.loc[("12", "C"), ["status", "call", "reason"]].tolist() == ["estimate only", "untestable",
                                                                         "few_windows(7)"]
    assert c.loc[("12", "D"), ["status", "reason"]].tolist() == ["estimate only", "no_hard_row"]
    assert c.loc[("14", "A"), ["status", "call"]].tolist() == ["not estimated", "absent"]
    assert c.at[("14", "A"), "reason"].startswith("partner_rare") and c.at[("14", "A"), "fold"] == 2.0
    assert c.loc[("14", "B"), "status"] == "estimate only" and c.at[("14", "B"), "reason"].startswith("focus_rare")
    assert c.loc[("14", "C"), ["status", "reason"]].tolist() == ["estimate only", "unsupported"]
    assert c.at[("14", "D"), "status"] == "clear"
    assert c.loc[("10", "D"), ["status", "reason"]].tolist() == ["not estimated", "no_row"]
    assert c.at[("3", "A"), "status"] == "clear" and c.at[("3", "A"), "hard_fold"] == 1.5   # focus as label b
    assert not c.loc[("12", "C"), "testable"] and c.loc[("12", "A"), "testable"] and not c.loc[("12", "A"), "clear"]
    # replication: clear in >= ceil(2/3 T) of T >= 3 testable regions, none in the opposite direction
    r = rep.set_index("partner")
    assert r.loc["10", ["n_testable", "n_clear_up", "n_clear_down", "needed", "replicated", "verdict",
                        "disk_text"]].tolist() == [3, 3, 0, 2, True, "replicated_up", "3/3 ↑"]
    assert r.loc["10", ["ring_n_up", "ring_n_down", "ring_replicated", "ring_text"]].tolist() == [2, 0, True, "2/3 ↑"]
    assert r.at["10", "median_fold_testable"] == pytest.approx(2.0)
    assert r.loc["11", ["n_testable", "n_clear_down", "replicated", "direction", "disk_text"]].tolist() == [
        3, 2, True, "down", "2/3 ↓"]
    assert r.loc["11", ["ring_n_down", "ring_replicated", "ring_text"]].tolist() == [3, True, "3/3 ↓"]
    assert r.loc["12", ["n_testable", "n_clear_up", "replicated", "verdict", "disk_text"]].tolist() == [
        2, 0, False, "none", "0/2"]
    assert r.loc["13", ["n_testable", "n_clear_up", "n_clear_down", "replicated", "verdict", "disk_text"]].tolist() \
        == [3, 2, 1, False, "conflicting", "2↑1↓/3"]
    assert r.loc["14", ["n_testable", "n_clear_up", "replicated", "verdict"]].tolist() == [1, 1, False, "partial_up"]
    assert r.loc["3", ["n_testable", "replicated"]].tolist() == [1, False]            # one region is not enough
    assert "A:x3.00[2.00,4.00]+" in r.at["10", "per_roi"] and "D:-" in r.at["10", "per_roi"]
    # the numbers of the rules are options
    assert CX.make_calls(soft, hard, "7", "15", "15-30", min_log2=1.2)[0].set_index(
        ["partner", "roi"]).at[("10", "B"), "status"] == "testable"
    assert CX.make_calls(soft, hard, "7", "15", "15-30", min_windows=5)[0].set_index(
        ["partner", "roi"]).at[("12", "C"), "status"] == "clear"
    assert CX.make_calls(soft, hard, "7", "15", "15-30", min_share=0.0005)[0].set_index(
        ["partner", "roi"]).at[("14", "A"), "status"] == "clear"
    strict = CX.make_calls(soft, hard, "7", "15", "15-30", share=1.0)[1].set_index("partner")
    assert strict.at["11", "replicated"] == False and strict.at["10", "replicated"] == True       # noqa: E712
    assert CX.make_calls(soft, hard, "7", "15", "15-30", min_testable=4)[1]["replicated"].sum() == 0
    # without a hard table nothing is testable; without a ring there are no ring calls
    alone, rep0 = CX.make_calls(soft, None, "7", "15")
    assert set(alone["status"]) == {"estimate only", "not estimated"} and rep0["ring_text"].isna().all()
    assert not rep0["replicated"].any() and (alone["ring_call"] == "").all()
    for kw, msg in (({"focus": "99"}, "in no row"), ({"radius": "30"}, "--radius 30"), ({"ring": "30-60"}, "--ring")):
        with pytest.raises(CX.ColocInputError, match=msg):
            CX.make_calls(soft, hard, **{"focus": "7", "radius": "15", "ring": None, **kw})


def test_calls_edge_cases():
    """The boundaries of the rules: exactly 8 windows, an interval that touches x1, |log2 fold| exactly 0.5, T = 3
    and T = 2, one clear call in the opposite direction, a hard row without a fold, ring calls."""
    S, H = [], []

    def add(roi, b, fold, lo, hi, hard, ring=None, **kw):
        S.append(pairs_row(roi, b, fold, lo, hi, **kw))
        if hard is not None:
            H.append(pairs_row(roi, b, hard, hard * 0.8, hard * 1.2, mode="hard"))
        if ring is not None:
            S.append(pairs_row(roi, b, *ring, radius="ring:15-30"))

    add("A", "20", 2.0, 1.5, 2.6, 1.8, n_windows=8, ring=(1.2, 1.0, 1.4))    # exactly 8 windows: testable, clear
    add("B", "20", 2.0, 1.5, 2.6, 1.8, n_windows=7, ring=(1.5, 1.2, 1.8))    # 7: estimate only, no ring call
    add("C", "20", 2.0, 1.0, 2.6, 1.8, ring=(1.5, 1.01, 1.8))                # the interval touches x1: not clear
    add("D", "20", 2 ** 0.5, 1.2, 1.6, 1.8)                                  # |log2| = 0.5 exactly: clear
    add("E", "20", 0.5, 0.4, 1.0, 0.6, ring=(0.8, 0.6, 1.0))                 # upper end touches x1: not clear
    for roi, fold in (("A", 2.0), ("B", 2.0), ("C", 1.2)):                   # T = 3, clear in 2: replicated
        add(roi, "21", fold, fold * 0.8, fold * 1.2, 1.5)
    for roi in ("A", "B"):                                                   # T = 2, clear in both: not replicated
        add(roi, "22", 2.0, 1.5, 2.6, 1.5)
    for roi, fold, hard in (("A", 2.0, 1.5), ("B", 2.0, 1.5), ("C", 2.0, 1.5), ("D", 2.0, 1.5), ("E", 0.4, 0.5)):
        add(roi, "23", fold, fold * 0.8, fold * 1.2, hard)                   # 4 up, 1 clear down: not replicated
    add("A", "24", 2.0, 1.5, 2.6, float("nan"))                              # a hard row without a fold
    add("A", "25", 2.0, 1.5, 2.6, 1.0)                                       # the hard fold is exactly x1: no sign
    soft, hard = pd.DataFrame(S), pd.DataFrame(H)
    calls, rep = CX.make_calls(soft, hard, "7", "15", "15-30")
    c, r = calls.set_index(["partner", "roi"]), rep.set_index("partner")
    assert c.loc[("20", "A"), ["status", "call", "ring_call"]].tolist() == ["clear", "up", "ns"]   # ring lo = 1
    assert c.loc[("20", "B"), ["status", "reason", "ring_call"]].tolist() == ["estimate only", "few_windows(7)", ""]
    assert c.loc[("20", "C"), ["status", "reason", "ring_call"]].tolist() == ["testable", "ci_includes_1", "up"]
    assert c.loc[("20", "D"), ["status", "call"]].tolist() == ["clear", "up"]
    assert c.loc[("20", "E"), ["status", "reason", "ring_call"]].tolist() == ["testable", "ci_includes_1", "ns"]
    assert r.loc["20", ["n_testable", "n_clear_up", "needed", "replicated", "ring_n_up", "ring_replicated"]].tolist() \
        == [4, 2, 3, False, 1, False]
    assert r.loc["21", ["n_testable", "n_clear_up", "needed", "replicated", "disk_text"]].tolist() == [
        3, 2, 2, True, "2/3 ↑"]
    assert r.loc["22", ["n_testable", "n_clear_up", "replicated", "verdict"]].tolist() == [2, 2, False, "partial_up"]
    assert r.loc["23", ["n_testable", "n_clear_up", "n_clear_down", "needed", "replicated", "verdict"]].tolist() == [
        5, 4, 1, 4, False, "conflicting"]
    # as in the earlier analysis, a hard row that exists counts as a hard row: testable, and its sign never agrees
    assert c.loc[("24", "A"), ["status", "testable", "reason"]].tolist() == ["testable", True, "hard_sign_differs"]
    assert c.loc[("25", "A"), ["status", "reason"]].tolist() == ["testable", "hard_sign_differs"]
    # the same counts over a subset of regions (what `plot coloc --cols` shows)
    sub = CX.replication(calls, rois=["A", "B", "C", "D"]).set_index("partner")
    assert sub.loc["23", ["n_testable", "n_clear_up", "n_clear_down", "replicated"]].tolist() == [4, 4, 0, True]


def test_replication_count_rule():
    assert [CX.needed(t) for t in (0, 1, 3, 4, 7, 9, 10, 13)] == [0, 1, 2, 3, 5, 6, 7, 9]
    assert CX.is_replicated(9, 0, 9) and CX.is_replicated(6, 0, 9) and not CX.is_replicated(5, 0, 9)
    assert CX.is_replicated(0, 5, 7) and not CX.is_replicated(5, 1, 7) and not CX.is_replicated(2, 0, 2)
    assert [CX.count_text(*a) for a in ((9, 0, 9), (0, 5, 7), (2, 1, 8), (0, 0, 4))] == [
        "9/9 ↑", "5/7 ↓", "2↑1↓/8", "0/4"]


def test_grid_table_rows_columns_and_groups():
    soft, hard = hand_tables()
    calls, _ = CX.make_calls(soft, hard, "7", "15", "15-30")
    cells, summ, groups, cols, focus = CX.grid_table(calls)
    assert focus == "7" and cols == ["A", "B", "C", "D"] and groups == [(None, ["3", "10", "11", "12", "13", "14"])]
    assert len(cells) == 24 and summ.set_index("partner").at["10", "disk_text"] == "3/3 ↑"
    cells, summ, groups, cols, _ = CX.grid_table(calls, cols=["B", "A"], groups=CX.parse_groups(
        "replicated:10,11; not replicated:13"))
    assert cols == ["B", "A"] and [h for h, _ in groups] == ["replicated", "not replicated"]
    assert cells[["partner", "roi"]].agg("/".join, axis=1).tolist() == ["10/B", "10/A", "11/B", "11/A", "13/B", "13/A"]
    s = summ.set_index("partner")
    # the counts cover the regions shown: two testable regions cannot be 'replicated'
    assert s.loc["10", ["n_testable", "disk_text", "replicated"]].tolist() == [2, "2/2 ↑", False]
    assert s.at["13", "group"] == "not replicated" and summ["partner"].tolist() == ["10", "11", "13"]
    assert CX.grid_table(calls, rows=["13", "10"])[1]["partner"].tolist() == ["13", "10"]
    for kw in ({"rows": ["99"]}, {"cols": ["Z"]}, {"focus": "8"}, {"rows": ["10"], "groups": [("g", ["11"])]},
               {"rows": ["10", "10"]}):
        with pytest.raises(CX.ColocInputError):
            CX.grid_table(calls, **kw)
    with pytest.raises(CX.ColocInputError):
        CX.parse_groups("no header")


# ---------------------------------------------------------------------------------------------- the commands

BOXES = {"r1": (0, 0, 1000, 500), "r2": (1000, 0, 2000, 500), "r3": (0, 500, 1000, 1000),
         "thin": (2000, 0, 2500, 20)}


def _fake_load_molecules(ds, rois=None, layers=None, genes=None, bbox=None, source="auto", refresh=False):
    """Clustered molecules inside each requested ROI (labels 0 and 1 share clusters; 4 is the background)."""
    lays = laymod.resolve_many(ds, layers)
    parts = []
    for i, reg in enumerate(M.regions(rois)):
        x0, y0, x1, y1 = reg.roi.geom.bounds
        t = clustered(seed=30 + i, width=x1 - x0, height=y1 - y0, n_clusters=int((x1 - x0) * (y1 - y0) / 8000) + 1,
                      background=int((x1 - x0) * (y1 - y0) / 25), layer=lays[0].id, x0=x0, y0=y0)
        t["roi"] = reg.name
        parts.append(t)
    df = pd.concat(parts, ignore_index=True)
    route = M.choose_source(ds, lays, source)
    df.attrs.update({"layers": [ly.id for ly in lays], "route": route, "source": [route], "joins": [],
                     "coord_mode": "pmtiles"})
    return df


@pytest.fixture
def fake(store, monkeypatch, tmp_path):   # noqa: F811
    monkeypatch.setattr(M, "load_molecules", _fake_load_molecules)
    folder = store["single"]                                  # the toy model with five labels instead of three
    names = ["Alpha", "Beta", "Gamma", "Delta", "Ground"]
    _tsv(folder / f"{LAYER}-rgb.tsv", ["Name", "Color_index", "R", "G", "B"],
         [[k, k, *rgb] for k, rgb in enumerate([(1, .5, 0), (0, .8, 0), (.6, .3, .9), (0, .6, .6), (.5, .5, .5)])])
    _tsv(folder / f"{LAYER}-model.tsv", ["gene", "0", "1", "2", "3", "4"], [["NPHS1", 5, 1, 0, 1, 1],
                                                                          ["UMOD", 0, 9, 1, 1, 1]])
    _tsv(folder / f"{LAYER}-info.tsv", ["Factor", "RGB", "Weight", "PostUMI", "TopGene_pval"],
         [[k, "9,9,9", 0.2, 10, "NPHS1"] for k in range(5)])
    _tsv(folder / f"{LAYER}-alias-ai.tsv", ["index", "alias"], [[k, n] for k, n in enumerate(names)])

    def rois(*names):
        path = tmp_path / ("_".join(names) + ".geojson")
        feats = [{"type": "Feature", "properties": {"name": n}, "geometry": {"type": "Polygon", "coordinates": [[
            [BOXES[n][0], BOXES[n][1]], [BOXES[n][2], BOXES[n][1]], [BOXES[n][2], BOXES[n][3]],
            [BOXES[n][0], BOXES[n][3]], [BOXES[n][0], BOXES[n][1]]]]}} for n in names]
        path.write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
        return str(path)

    return {"rois": rois, "out": tmp_path / "out"}


def _read(path):
    return pd.read_csv(path, sep="\t", dtype={"a": str, "b": str, "partner": str, "focus": str, "radius": str})


def test_cli_run_calls_and_plot(run_json, fake):
    out = fake["out"]
    roi = fake["rois"]("r1", "r2", "r3")
    code, p = run_json("coloc", "-d", "toy-single", "-l", LAYER, "-r", roi, "-k", "all", "--soft", "--radii",
                       "7,15,30", "--window-um", "250", "--windows-table", "--report-min-share", "0.001",
                       "-o", str(out / "x.soft"))
    assert code == 0, p
    res = p["result"]
    assert res["mode"] == "soft" and res["expect"] == "qi" and res["layer"] == LAYER and res["radii"] == [7, 15, 30]
    assert [r["roi"] for r in res["regions"]] == ["r1", "r2", "r3"]            # one result block per ROI
    assert all(r["windows_used"] == 8 and r["ci_reliable"] for r in res["regions"])
    pt = _read(out / "x.soft.pairs.tsv")
    assert set(pt["roi"]) == {"r1", "r2", "r3"} and len(pt) == 3 * 10 * 5
    assert set(pt["radius"]) == {"7", "15", "30", "ring:7-15", "ring:15-30"}
    for c in ("roi", "a", "b", "radius", "obs", "exp", "fold", "log2fold", "ci_lo", "ci_hi", "n_windows", "share_a",
              "share_b", "mode", "name_a", "name_b", "layer", "sample", "dataset"):
        assert c in pt.columns, c
    r01 = pt[(pt.a == "0") & (pt.b == "1") & (pt.radius == "15")]
    assert len(r01) == 3 and (r01["fold"] > 1.5).all() and (r01["ci_lo"] > 1).all()
    wt = _read(out / "x.soft.windows.tsv")
    assert set(wt["roi"]) == {"r1", "r2", "r3"} and wt.groupby("roi")["window"].nunique().tolist() == [8, 8, 8]
    rec = json.loads((out / "x.soft.coloc.provenance.json").read_text())
    assert rec["params"]["labels"] == "all" and rec["params"]["gates"]["min_window_tokens"] == 20
    assert rec["params"]["bands"] == ["7", "15", "30", "ring:7-15", "ring:15-30"]
    assert [r["roi"] for r in rec["notes"]["regions"]] == ["r1", "r2", "r3"]
    assert len(rec["notes"]["regions"][0]["window_ids"]) == 8
    assert sorted(Path(o).name for o in rec["outputs"]) == ["x.soft.pairs.tsv", "x.soft.windows.tsv"]

    code, p = run_json("coloc", "-d", "toy-single", "-l", LAYER, "-r", roi, "--hard", "--engine", "grid",
                       "-o", str(out / "x.hard"))
    assert code == 0, p
    ph = _read(out / "x.hard.pairs.tsv")
    assert set(ph["mode"]) == {"hard"} and not (out / "x.hard.windows.tsv").exists()
    assert (ph[(ph.a == "0") & (ph.b == "1") & (ph.radius == "15")]["fold"] > 1.5).all()

    code, p = run_json("coloc", "calls", str(out / "x.soft.pairs.tsv"), str(out / "x.hard.pairs.tsv"), "--focus",
                       "0", "--radius", "15", "--ring", "15-30", "-o", str(out / "x"))
    assert code == 0, p
    assert "1" in p["result"]["replicated"] and p["result"]["ring"] == "ring:15-30"
    calls = _read(out / "x.calls.tsv")
    assert len(calls) == 12 and calls["layer"].iloc[0] == LAYER and set(calls["partner"]) == {"1", "2", "3", "4"}
    assert calls[calls.partner == "1"]["call"].tolist() == ["up"] * 3
    assert calls[calls.partner == "1"]["partner_name"].iloc[0] == "Beta" and calls["focus_name"].iloc[0] == "Alpha"
    assert calls[calls.partner == "4"]["call"].tolist() == ["ns"] * 3         # below x1, but by less than x0.71
    assert calls[calls.partner == "4"]["reason"].tolist() == ["|log2|<0.5"] * 3
    assert (calls[calls.partner == "2"]["fold"] < 1).all() and set(calls["status"]) <= set(CX.STATUS)
    rep = _read(out / "x.replication.tsv").set_index("partner")
    assert rep.at["1", "disk_text"] == "3/3 ↑" and bool(rep.at["1", "replicated"]) and rep.at["4", "disk_text"] == "0/3"
    assert not bool(rep.at["4", "replicated"]) and rep.at["1", "ring"] == "ring:15-30"
    assert json.loads((out / "x.coloc-calls.provenance.json").read_text())["params"]["rules"]["min_windows"] == 8
    # the default radius needs saying when the table has several; the default ring starts at the radius
    code, p = run_json("coloc", "calls", str(out / "x.soft.pairs.tsv"), str(out / "x.hard.pairs.tsv"), "--focus",
                       "0", "-o", str(out / "y"))
    assert code == 4 and "--radius" in p["message"]
    code, p = run_json("coloc", "calls", str(out / "x.soft.pairs.tsv"), str(out / "x.hard.pairs.tsv"), "--focus",
                       "0", "--radius", "7", "-o", str(out / "y"))
    assert code == 0 and p["result"]["ring"] == "ring:7-15"
    code, p = run_json("coloc", "calls", str(out / "x.hard.pairs.tsv"), "--focus", "0", "--radius", "15", "-o",
                       str(out / "y"))
    assert code == 4 and "--soft" in p["message"]

    code, p = run_json("plot", "coloc", str(out / "x.calls.tsv"), "-d", "toy-single", "--groups", "up:1;other:4,2",
                       "--cols", "r3,r1,r2", "--print-width-mm", "89", "--title", "Neighbours of label 0", "-o",
                       str(out / "fig"))
    assert code == 0, p
    res = p["result"]
    assert res["rows"] == ["1", "4", "2"] and res["cols"] == ["r3", "r1", "r2"]
    assert sum(res["status_counts"].values()) == 9 and res["status_counts"]["clear"] >= 3
    assert res["size_mm"][0] == pytest.approx(89.0) and res["replicated"][0] == "1" and "4" not in res["replicated"]
    for suf in ("pdf", "png", "tsv", "caption.md", "plot.provenance.json"):
        assert (out / f"fig.coloc.{suf}").stat().st_size > 0, suf
    from PIL import Image
    with Image.open(out / "fig.coloc.png") as im:
        assert im.size[0] == pytest.approx(89 / 25.4 * 300, abs=2)        # the print width, at 300 dpi
    drawn = pd.read_csv(out / "fig.coloc.tsv", sep="\t", dtype={"partner": str})
    assert drawn["part"].value_counts().to_dict() == {"cell": 9, "counts": 3}
    assert drawn[drawn.part == "cell"]["roi"].tolist() == ["r3", "r1", "r2"] * 3
    assert drawn[drawn.part == "counts"]["disk_text"].tolist()[:2] == ["3/3 ↑", "0/3"]
    assert drawn[drawn.part == "cell"]["group"].tolist() == ["up"] * 3 + ["other"] * 6
    shown = drawn[drawn.part == "counts"]["label"].tolist()
    assert shown[0] == "1:Beta" and shown[2] == "2:Gamma" and shown[1].startswith("4")        # names from -d
    assert "Black frame: clear call" in (out / "fig.coloc.caption.md").read_text()
    # default output prefix and rows; a table that is not a calls table
    code, p = run_json("plot", "coloc", str(out / "x.calls.tsv"))
    assert code == 0 and (out / "x.coloc.png").exists() and p["result"]["rows"] == ["1", "2", "3", "4"]
    code, p = run_json("plot", "coloc", str(out / "x.soft.pairs.tsv"), "-o", str(out / "bad"))
    assert code == 4 and "coloc calls" in p["message"]
    code, p = run_json("plot", "coloc", str(out / "x.calls.tsv"), "--rows", "9", "-o", str(out / "bad"))
    assert code == 4 and "no partner 9" in p["message"]
    code, p = run_json("plot", "coloc", str(out / "x.calls.tsv"), "--print-width-mm", "20", "-o", str(out / "bad"))
    assert code == 4 and "wider" in p["message"]


def test_cli_short_list_changes_the_null_and_bad_options(run_json, fake):
    out = fake["out"]
    roi = fake["rois"]("r1")
    code, p = run_json("coloc", "-d", "toy-single", "-l", LAYER, "-r", roi, "-o", str(out / "all"))
    assert code == 0, p
    code, p = run_json("coloc", "-d", "toy-single", "-l", LAYER, "-r", roi, "-k", "0,1,2", "-o", str(out / "short"))
    assert code == 0, p
    a, b = _read(out / "all.pairs.tsv"), _read(out / "short.pairs.tsv")
    assert set(b["a"]) | set(b["b"]) == {"0", "1", "2", "other"}
    ra, rb = row(a, 0, 1, "15"), row(b, 0, 1, "15")
    assert ra["obs"] == pytest.approx(rb["obs"]) and ra["name_a"] == "Alpha"
    assert abs(ra["exp"] - rb["exp"]) > 0.01 * ra["exp"]              # -k all and a short list: another null
    assert json.loads((out / "short.coloc.provenance.json").read_text())["params"]["labels"] == [0, 1, 2]
    for extra, msg in ((["-k", "7"], "outside 0.."), (["-k", "0,1"], "at least four labels"), (["--radii", "1"], "larger than the pixel"),
                       (["--radii", "a"], "not a number"), (["--expect", "nbr"], "--hard"),
                       (["--report-min-share", "2"], "share"), (["-k", "x"], "not a label id")):
        code, p = run_json("coloc", "-d", "toy-single", "-l", LAYER, "-r", roi, *extra, "-o", str(out / "bad"))
        assert code == 4 and msg in p["message"], (extra, p)
    code, p = run_json("coloc", "-o", str(out / "bad"))
    assert code == 4 and "-d DATASET" in p["message"]
    # a region too small for any window: exit 4 alone, left out (and recorded) next to a usable one
    code, p = run_json("coloc", "-d", "toy-single", "-l", LAYER, "-r", fake["rois"]("thin"), "-o", str(out / "thin"))
    assert code == 4 and "no window" in p["message"]
    code, p = run_json("coloc", "-d", "toy-single", "-l", LAYER, "-r", fake["rois"]("r1", "thin"), "-o",
                       str(out / "two"))
    assert code == 0 and list(p["result"]["regions_left_out"]) == ["thin"]
    assert set(_read(out / "two.pairs.tsv")["roi"]) == {"r1"}
    # the old null on hard labels
    code, p = run_json("coloc", "-d", "toy-single", "-l", LAYER, "-r", roi, "--hard", "--expect", "nbr", "-o",
                       str(out / "nbr"))
    assert code == 0 and set(_read(out / "nbr.pairs.tsv")["expect"]) == {"nbr"}


def test_cli_radii_as_separate_numbers_and_a_fraction_for_the_share(run_json, fake):
    """`--radii 7 15 30` (as the earlier command took them) equals `--radii 7,15,30`; `--replication-share 2/3`."""
    out = fake["out"]
    roi = fake["rois"]("r1")
    for name, radii in (("comma", ["7,15,30"]), ("spaces", ["7", "15", "30"])):
        code, p = run_json("coloc", "-d", "toy-single", "-l", LAYER, "-r", roi, "--boot", "50", "--radii", *radii,
                           "-o", str(out / f"{name}.soft"))
        assert code == 0 and p["result"]["radii"] == [7, 15, 30], p
    a, b = _read(out / "comma.soft.pairs.tsv"), _read(out / "spaces.soft.pairs.tsv")
    pd.testing.assert_frame_equal(a, b)
    code, p = run_json("coloc", "-d", "toy-single", "-l", LAYER, "-r", roi, "--hard", "--boot", "50", "-o",
                       str(out / "comma.hard"))
    assert code == 0, p
    args = ["coloc", "calls", str(out / "comma.soft.pairs.tsv"), str(out / "comma.hard.pairs.tsv"), "--focus", "0",
            "--radius", "15", "-o", str(out / "c")]
    code, p = run_json(*args, "--replication-share", "2/3")
    assert code == 0 and p["result"]["rules"]["replication_share"] == "2/3"          # stored exactly
    code, p = run_json(*args, "--replication-share", "1.5")
    assert code == 4 and "--replication-share" in p["message"]


def test_plot_key_fits_at_any_font_size_and_the_record_names_every_file(run_json, tmp_path):
    from cartoagent.commands._plot import coloc as PC
    for fs in (4.0, 6.0, 9.0, 12.0):
        x, w = PC.key_bar(fs)
        ticks = [PC.text_mm(t, fs) for t in PC.FOLD_LABELS]
        step = w / (len(ticks) - 1)
        assert x >= ticks[0] / 2                                       # the first tick label stays in the figure
        assert all(step > (a + b) / 2 for a, b in zip(ticks, ticks[1:]))        # neighbouring labels do not touch
    soft, hard = hand_tables()
    calls, _ = CX.make_calls(soft, hard, "7", "15", "15-30")
    calls.to_csv(tmp_path / "h.calls.tsv", sep="\t", index=False)
    code, p = run_json("plot", "coloc", str(tmp_path / "h.calls.tsv"), "--font-size", "10", "-o", str(tmp_path / "f"))
    assert code == 0, p
    rec = json.loads((tmp_path / "f.coloc.plot.provenance.json").read_text())
    assert [Path(f).name for f in rec["params"]["also_written"]] == ["f.coloc.tsv", "f.coloc.caption.md"]
    assert all(Path(f).exists() for f in rec["params"]["also_written"])


def test_cli_dry_run_writes_nothing(fake, capsys):
    from cartoagent import cli
    out = fake["out"]
    with pytest.raises(SystemExit) as e:
        cli.main(["--dry-run", "--json", "coloc", "-d", "toy-single", "-l", LAYER, "-r", fake["rois"]("r1"), "-o",
                  str(out / "dry")])
    assert e.value.code == 0 and json.loads(capsys.readouterr().out.strip().splitlines()[-1])["result"]["dry_run"]
    assert not list(out.glob("dry*")) if out.exists() else True


def test_help_ends_with_an_example_and_names_the_null(capsys):
    from cartoagent import cli
    for words, want in ((["coloc"], ["example:", "-k all", "different pixels", "region polygon", "calls"]),
                        (["coloc", "calls"], ["example:", "--focus", "replicated", "estimate only"]),
                        (["plot", "coloc"], ["example:", "Black frame", "--groups", "--print-width-mm"])):
        with pytest.raises(SystemExit) as e:
            cli.main([*words, "--help"])
        text = " ".join(capsys.readouterr().out.split())
        assert e.value.code == 0
        for w in want:
            assert w in text, (words, w)
