"""Tests for cartoagent.points (jittered molecule points, majority pixel rule, discs) and cartoagent.orient
(image orientation and the µm <-> pixel affine). Synthetic arrays only."""

import json
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from PIL import Image

from cartoagent import points as P
from cartoagent.errors import UserFixableError
from cartoagent.orient import Orient, Placement, add_args, write_sidecar

EXACT = ["raw", "yup", "rot90", "rot180", "rot270", "yup+rot90", "yup+rot180", "yup+rot270"]


def frame(xmin, ymin, xmax, ymax, scale):
    """Stand-in for the draw command's Frame: xmin, ymin, scale, width, height."""
    return SimpleNamespace(xmin=xmin, ymin=ymin, scale=scale, width=int(round((xmax - xmin) / scale)),
                           height=int(round((ymax - ymin) / scale)))


# ---------------------------------------------------------------- points: jitter

def test_jitter_bounds_and_determinism():
    rng = np.random.default_rng(1)
    x, y = rng.uniform(0, 1000, 5000), rng.uniform(0, 1000, 5000)
    keys = P.record_keys(x, y, P.gene_hashes(rng.choice(["A", "B", "C"], 5000)))
    occ = np.zeros(5000, dtype=np.int64)
    dx, dy = P.jitter_offsets(keys, occ, 0, 0.8)
    assert dx.min() >= -0.8 and dx.max() < 0.8 and dy.min() >= -0.8 and dy.max() < 0.8
    assert abs(dx.mean()) < 0.03 and abs(np.corrcoef(dx, dy)[0, 1]) < 0.05   # uniform, x and y independent
    dx2, dy2 = P.jitter_offsets(keys, occ, 0, 0.8)
    assert np.array_equal(dx, dx2) and np.array_equal(dy, dy2)
    assert not np.allclose(dx, P.jitter_offsets(keys, occ, 1, 0.8)[0])      # another seed
    assert not np.allclose(dx, P.jitter_offsets(keys, occ + 1, 0, 0.8)[0])  # another occurrence
    assert np.array_equal(P.gene_hashes(["Col2a1", "Myh3"])[::-1], P.gene_hashes(["Myh3", "Col2a1"]))


def test_expand_counts_and_occurrences():
    fr = frame(0, 0, 10, 10, 0.5)
    x, y = np.array([2.0, 2.0, 7.0]), np.array([3.0, 3.0, 7.0])
    g = P.gene_hashes(["A", "A", "B"])           # rows 0 and 1: same key (a record split across tiles)
    rec, pix = P.expand_points(x, y, g, np.array([3, 2, 1]), fr, amp=0.8, seed=0)
    assert np.bincount(rec, minlength=3).tolist() == [3, 2, 1]
    assert P.record_offsets(P.record_keys(x, y, g), np.array([3, 2, 1])).tolist() == [0, 3, 0]
    keys = P.record_keys(x[:1], y[:1], g[:1])
    dx, dy = P.jitter_offsets(np.repeat(keys, 5), np.arange(5), 0, 0.8)
    assert len(set(zip(dx.round(9), dy.round(9)))) == 5
    rec0, pix0 = P.expand_points(x, y, g, np.ones(3, dtype=int), fr, amp=0)   # floor rule, row 0 = ymin
    assert pix0.tolist() == [6 * 20 + 4, 6 * 20 + 4, 14 * 20 + 14]
    r, p, fx, fy, h = P.expand_points(x, y, g, np.ones(3, dtype=int), fr, amp=0, exact=True)
    assert fx.tolist() == [4.0, 4.0, 14.0] and p.tolist() == pix0.tolist() and h.dtype == np.uint64


def test_jitter_independent_of_frame_and_order():
    """A molecule lands at the same µm position in any frame and any table order."""
    rng = np.random.default_rng(2)
    x, y = rng.uniform(10, 90, 300).round(2), rng.uniform(10, 90, 300).round(2)
    g = P.gene_hashes(rng.choice(["A", "B"], 300))
    n = rng.integers(1, 4, 300)
    big, small = frame(0, 0, 100, 100, 0.5), frame(40, 40, 60, 60, 0.5)
    rec_b, pix_b = P.expand_points(x, y, g, n, big, amp=0.8, seed=3)
    o = rng.permutation(300)
    rec_s, pix_s = P.expand_points(x[o], y[o], g[o], n[o], small, amp=0.8, seed=3, chunk=17)

    def placed(rec, pix, fr):     # (original record, x µm, y µm of the pixel corner) per point
        return sorted(zip(rec.tolist(), (pix % fr.width * fr.scale + fr.xmin).tolist(),
                          (pix // fr.width * fr.scale + fr.ymin).tolist()))
    in_small = [t for t in placed(rec_b, pix_b, big) if 40 <= t[1] < 60 and 40 <= t[2] < 60]
    assert len(in_small) > 10 and in_small == placed(o[rec_s], pix_s, small)


# ---------------------------------------------------------------- points: pixel rule and discs

def test_majority_rule_ties_and_unlabelled():
    pix = np.array([0, 0, 0, 1, 1, 2, 2, 3, 3])
    k = np.array([3, 1, 3, 2, 5, 4, 1, -1, -1])
    p = np.array([.1, .9, .1, .4, .9, .5, .5, 0, 0])
    lab, cnt, unl = P.rasterise_labels(pix, k, p, 5)
    assert lab.tolist() == [3, 5, 1, -1, -1] and cnt.tolist() == [2, 1, 1, 0, 0]
    assert unl.tolist() == [False, False, False, True, False]
    assert P.density(pix, 5).tolist() == [3, 2, 2, 2, 0]


def test_majority_matches_bruteforce():
    rng = np.random.default_rng(4)
    pix, k, p = rng.integers(0, 50, 2000), rng.integers(-1, 6, 2000), rng.choice([0.25, 0.5, 1.0], 2000)
    lab, _, _ = P.rasterise_labels(pix, k, p, 50)
    for i in range(50):
        sel = (pix == i) & (k >= 0)
        df = pd.DataFrame({"k": k[sel], "p": p[sel]}).groupby("k").agg(n=("p", "size"), s=("p", "sum")).reset_index()
        best = df.sort_values(["n", "s", "k"], ascending=[False, False, True]).iloc[0]["k"] if len(df) else -1
        assert lab[i] == best


def _brute_disc(fx, fy, d, w, h):
    jj, ii = np.mgrid[0:h, 0:w]
    on = (ii + 0.5 - fx) ** 2 + (jj + 0.5 - fy) ** 2 <= (d / 2) ** 2
    if 0 <= int(np.floor(fx)) < w and 0 <= int(np.floor(fy)) < h:
        on[int(np.floor(fy)), int(np.floor(fx))] = True
    return on


def test_disc_placement_and_painter_order():
    for fx, fy, d in ((5.3, 4.7, 4.0), (5.0, 5.0, 3.0), (5.99, 2.01, 5.5), (3.4, 3.6, 0.3)):
        img, st = P.paint_discs([fx], [fy], np.array([[255, 0, 0]], dtype=np.uint8), np.array([0]), 12, 10, d)
        on = img[..., 0] == 255
        assert np.array_equal(on, _brute_disc(fx, fy, d, 12, 10)) and st["n_pixels_painted"] == on.sum()
    img, _ = P.paint_discs([6.0], [6.0], np.array([[200, 100, 0]], dtype=np.uint8), np.array([0]), 12, 12, 8.0,
                           background=(1, 2, 3), edge_px=1.0)
    assert tuple(img[6, 6]) == (200, 100, 0) and tuple(img[6, 2]) == (110, 55, 0) and tuple(img[0, 0]) == (1, 2, 3)
    rng = np.random.default_rng(7)
    n = 400
    fx, fy = rng.uniform(0, 40, n), rng.uniform(0, 30, n)
    h = rng.integers(0, 2**63, n, dtype=np.int64).astype(np.uint64)
    rgb = rng.integers(0, 256, (n, 3), dtype=np.uint8)
    img, _ = P.paint_discs(fx, fy, rgb, P.painter_order(h, fx, fy), 40, 30, 3.5, chunk=50)
    o = rng.permutation(n)
    img2, _ = P.paint_discs(fx[o], fy[o], rgb[o], P.painter_order(h[o], fx[o], fy[o]), 40, 30, 3.5)
    assert np.array_equal(img, img2)
    ref = np.zeros((30, 40, 3), dtype=np.uint8)
    for i in P.painter_order(h, fx, fy):
        ref[_brute_disc(fx[i], fy[i], 3.5, 40, 30)] = rgb[i]
    assert np.array_equal(img, ref)
    with pytest.raises(ValueError):
        P.paint_discs(fx, fy, rgb, np.arange(n), 40, 30, 3.5, max_stamps=1000)


# ---------------------------------------------------------------- orient

def rand_img(h=5, w=7, c=3, seed=0):
    return np.random.default_rng(seed).integers(0, 255, (h, w, c), dtype=np.uint8)


def test_parse_names_and_aliases():
    assert Orient.parse("raw").identity and Orient.parse(None).identity
    assert Orient.parse("transpose") == Orient.parse("yup+rot90") and Orient.parse("transpose").name == "yup+rot90"
    assert Orient.parse("raw+rot90").name == "rot90" and Orient.parse("YUP + ROT270").name == "yup+rot270"
    assert Orient.parse("rot90", -90).identity and Orient.parse("raw", 450) == Orient.parse("rot90")
    o = Orient.parse("yup", 30)
    assert not o.exact and o.angle == 30 and o.name == "yup+rot30"
    for bad in ("rot90+yup", "yup+yup", "rot90+rot90", "transpose+rot90", "rot45", "flip", "yup+raw"):
        with pytest.raises(UserFixableError):
            Orient.parse(bad)
    with pytest.raises(UserFixableError):
        Orient.parse("raw", "abc")
    import argparse
    args = add_args(argparse.ArgumentParser()).parse_args(["--orient", "yup", "--rotate-deg", "90"])
    assert Orient.from_args(args) == Orient.parse("yup+rot90")


@pytest.mark.parametrize("spec", EXACT)
def test_exact_is_permutation_consistent_with_affine(spec):
    a = rand_img()
    o = Orient.parse(spec)
    out = o.apply(a)
    assert out.shape[:2][::-1] == o.out_size(7, 5) and np.array_equal(out, o.resample(a))
    assert sorted(out.reshape(-1, 3).tolist()) == sorted(a.reshape(-1, 3).tolist())
    xmin, ymin, s = 100.0, 200.0, 0.5
    pl = o.place(xmin, ymin, s, 7, 5)
    for r in range(5):
        for c in range(7):
            x, y = xmin + (c + 0.5) * s, ymin + (r + 0.5) * s
            u, v = pl.to_px(x, y)
            assert np.array_equal(out[int(np.floor(v)), int(np.floor(u))], a[r, c])
            assert pl.to_um(u, v) == (pytest.approx(x), pytest.approx(y))


def test_known_orientations_and_meta(tmp_path):
    a = rand_img()
    assert np.array_equal(Orient.parse("yup").apply(a), a[::-1])
    assert np.array_equal(Orient.parse("yup+rot90").apply(a), a.transpose(1, 0, 2))
    assert np.array_equal(Orient.parse("rot180").apply(a), a[::-1, ::-1])
    assert np.array_equal(Orient.parse("yup+rot180").apply(a), a[:, ::-1])
    assert np.array_equal(Orient.parse("rot90").apply(a)[0, -1], a[0, 0])
    pl = Orient.parse("yup+rot90").place(0, 0, 1, 7, 5)
    assert pl.axes() == {"right": "+y", "down": "+x"}
    assert Orient.parse("yup").place(0, 0, 1, 7, 5).axes() == {"right": "+x", "down": "-y"}
    d = pl.describe()
    assert d["um_to_px"] == [[0.0, 1.0, 0.0], [1.0, 0.0, 0.0]] and d["size"] == [5, 7] and d["raw_size"] == [7, 5]
    assert Placement.from_meta(d).matrix().tolist() == pl.matrix().tolist()
    png = tmp_path / "m.png"
    Image.fromarray(a).save(png)
    assert pl.apply_png(png) == (5, 7)
    side = json.loads(open(write_sidecar(png, pl, {"layer": "x"})).read())
    assert side["size"] == [5, 7] and side["orient"]["name"] == "yup+rot90" and side["layer"] == "x"


def test_arbitrary_angle_expands_frame_and_scatter():
    a = rand_img(40, 60, 4)
    o = Orient.parse("raw", 30)
    W2, H2 = o.out_size(60, 40)
    c, s = np.cos(np.radians(30)), np.sin(np.radians(30))
    assert W2 == int(np.ceil(60 * c + 40 * s)) and H2 == int(np.ceil(60 * s + 40 * c))
    out = o.apply(a)
    assert out.shape == (H2, W2, 4) and tuple(out[0, 0]) == (0, 0, 0, 255)
    src = {tuple(p) for p in a.reshape(-1, 4).tolist()} | {(0, 0, 0, 255)}
    assert {tuple(p) for p in out.reshape(-1, 4).tolist()} <= src
    pl = o.place(10, 20, 2.0, 60, 40)
    assert pl.to_px(10 + 30 * 2.0, 20 + 20 * 2.0) == (pytest.approx(W2 / 2), pytest.approx(H2 / 2))
    assert pl.axes() is None and not pl.describe()["exact"]
    sparse = np.zeros((40, 60, 3), dtype=np.uint8)
    sparse[[5, 20, 33], [7, 30, 50]] = 255
    sc, inside = o.scatter(sparse)
    assert int(sc[..., 0].astype(bool).sum()) == 3 and inside.shape == (H2, W2) and inside.any()
