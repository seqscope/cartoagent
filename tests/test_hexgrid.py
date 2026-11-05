"""Tests for cartoagent.hexgrid, offline and synthetic.

- outlines (ported from carto-ops tests/test_hex_outline.py): the lattice round-trips and refuses an off-lattice point;
  exact outlines own exactly their centres, areas equal hexagon count x hexagon area, a ring has one hole and two blobs
  two pieces; 1-pitch simplification cuts vertices and keeps >= 90 % of centres; Tissue sections on offset lattices are
  fitted one by one; titles are <prefix>_<label> and a mask drops hexagons (the old CLI test, now on the library)
- joins and tolerances (ported from carto-ops tests/test_punkst_io.py, minus the readers of raw fit outputs)
- a synthetic fit prep: molecules -> hexagons -> hex.txt / hex.json / feature stats / results / model, read back
- assign_to_centres on an edge point, a vertex and an out-of-range point
"""
import json

import numpy as np
import pytest

from cartoagent import hexgrid as H
from cartoagent.errors import UserFixableError

P = 18.0


# ---------------------------------------------------------------------------------------------------- outlines

def slide(n=40, x0=103.7, y0=-51.2):
    c, r = np.meshgrid(np.arange(2 * n), np.arange(n)); keep = (c + r) % 2 == 0; c, r = c[keep], r[keep]
    x, y = x0 + c * P / 2, y0 + r * P * np.sqrt(3) / 2
    lab = np.zeros(len(x), np.int32)                                    # 0 = background region
    cx, cy = x0 + 40 * P / 2, y0 + 20 * P * np.sqrt(3) / 2; d = np.hypot(x - cx, y - cy)
    lab[(d > 3 * P) & (d < 7 * P)] = 1                                  # ring around a hole of background
    lab[np.hypot(x - (x0 + 8 * P / 2), y - (y0 + 6 * P * np.sqrt(3) / 2)) < 2.5 * P] = 2
    lab[np.hypot(x - (x0 + 70 * P / 2), y - (y0 + 32 * P * np.sqrt(3) / 2)) < 2.5 * P] = 2   # second piece of region 2
    one = np.argmin(np.hypot(x - (x0 + 70 * P / 2), y - (y0 + 6 * P * np.sqrt(3) / 2))); lab[one] = 3   # single hexagon
    lab[(c < 4) & (r < 3)] = -1                                         # some hexagons in no region
    return x, y, lab


def owner(feats, px, py):
    return [f["properties"]["region"] for f in feats
            if H.inside((px, py), [g for pl in f["geometry"]["coordinates"] for g in pl])]


def shoelace(ring):
    a = np.asarray(ring, float)
    return 0.5 * abs(float(np.sum(a[:-1, 0] * a[1:, 1] - a[1:, 0] * a[:-1, 1])))


def test_lattice():
    x, y, _ = slide(); c, r, x0, y0 = H.lattice(x, y, P)
    assert np.allclose(x0 + c * P / 2, x, atol=1e-6) and np.allclose(y0 + r * P * np.sqrt(3) / 2, y, atol=1e-6)
    with pytest.raises(H.HexgridError):                       # 0.4 pitch off its row: > pitch / 4 from any centre
        H.lattice(np.r_[x, x[5]], np.r_[y, y[5] + 0.4 * P], P)


def test_exact():
    x, y, lab = slide(); feats = H.layer_outlines(x, y, lab, P, digits=6)
    by = {f["properties"]["region"]: f for f in feats}
    assert sorted(by) == [0, 1, 2, 3], sorted(by)
    hexarea = np.sqrt(3) / 2 * P * P
    for reg, f in by.items():
        polys = f["geometry"]["coordinates"]
        area = sum(shoelace(pl[0]) - sum(shoelace(h) for h in pl[1:]) for pl in polys)
        assert abs(area - (lab == reg).sum() * hexarea) < 1e-3 * hexarea, (reg, area / hexarea, (lab == reg).sum())
    assert len(by[1]["geometry"]["coordinates"]) == 1 and len(by[1]["geometry"]["coordinates"][0]) == 2, \
        "ring = 1 piece with 1 hole"
    assert len(by[2]["geometry"]["coordinates"]) == 2, "two blobs = 2 pieces"
    rng = np.random.default_rng(0); idx = np.r_[rng.choice(len(x), 400, replace=False), np.flatnonzero(lab >= 1)]
    for i in idx:
        assert owner(feats, x[i], y[i]) == ([lab[i]] if lab[i] >= 0 else []), (i, lab[i])


def test_simplify():
    x, y, lab = slide(); ex = H.layer_outlines(x, y, lab, P); s1 = H.layer_outlines(x, y, lab, P, tol_pitch=1.0)

    def nv(F):
        return sum(len(g) for f in F for pl in f["geometry"]["coordinates"] for g in pl)
    assert nv(s1) < 0.7 * nv(ex), (nv(s1), nv(ex))
    m = lab >= 0; hit = sum(owner(s1, x[i], y[i]) == [lab[i]] for i in np.flatnonzero(m))
    assert hit / m.sum() >= 0.9, hit / m.sum()


def test_sections():
    """Two sections, the second shifted off the first's lattice: one global fit refuses, a fit per section owns every
    centre."""
    x1, y1, l1 = slide(); x2, y2, l2 = slide(x0=103.7 + 40 * P + 600.0 + 0.37 * P, y0=-51.2 + 0.21 * P)
    x, y, lab = np.r_[x1, x2], np.r_[y1, y2], np.r_[l1, l2]
    sec = np.r_[np.zeros(len(x1), int), np.ones(len(x2), int)]
    with pytest.raises(H.HexgridError, match="section 0"):
        H.layer_outlines(x, y, lab, P)
    feats = H.layer_outlines(x, y, lab, P, digits=6, sections=sec)
    by = {f["properties"]["region"]: f for f in feats}
    assert len(by[2]["geometry"]["coordinates"]) == 4, "two blobs in each of two sections = 4 pieces"
    assert by[1]["properties"]["hexagons"] == int((lab == 1).sum())
    rng = np.random.default_rng(1)
    for i in np.r_[rng.choice(len(x), 400, replace=False), np.flatnonzero(lab >= 1)]:
        assert owner(feats, x[i], y[i]) == ([lab[i]] if lab[i] >= 0 else []), (i, sec[i], lab[i])


def test_titles_mask_and_no_cli():
    """The carto-ops CLI test on an annotview build, rewired: the library gives <prefix>_<label> titles for both the
    exact and the simplified outlines, a mask drops hexagons, and the module has no command line."""
    x, y, lab = slide()
    for tol in (0.0, 1.0):
        feats = H.layer_outlines(x, y, lab, P, tol_pitch=tol, prefix="tree")
        assert [f["properties"]["title"] for f in feats] == ["tree_0", "tree_1", "tree_2", "tree_3"]
        assert all(f["geometry"]["type"] == "MultiPolygon" for f in feats)
    feats = H.layer_outlines(x, y, lab, P, mask=lab != 3)
    assert [f["properties"]["region"] for f in feats] == [0, 1, 2]
    assert not hasattr(H, "main")
    assert "fic" in H.__doc__ and "0001" in H.__doc__ and "not in a Catalog" in H.__doc__
    assert issubclass(H.HexgridError, UserFixableError) and issubclass(H.HexgridError, ValueError)


# ---------------------------------------------------------------------------------------------------- joins

RES = ("#random_key\tx\ty\t0\t1\t2\n"
       "k0\t0.0000\t0.0000\t0.100\t0.700\t0.200\n"
       "k1\t18.0000\t0.0000\t0.600\t0.300\t0.100\n"
       "k3\t54.0000\t0.0000\t0.2\t0.2\t0.6\n")
HEX = ("k0\t0.0000\t0.0000\t2\t5\t3 4\t7 1\n"
       "k1\t18.0000\t0.0000\t1\t2\t3 2\n"
       "k2\t36.0000\t0.0000\t1\t1\t9 1\n"                  # dropped by the fit
       "k3\t54.0000\t0.0000\t2\t6\t0 5\t3 1\n")


def files(d):
    (d / "r.tsv").write_text(RES)
    (d / "h.txt").write_text(HEX)
    return d / "r.tsv", d / "h.txt"


def test_co_ordered(tmp_path):
    r, h = files(tmp_path)
    rows = list(H.co_ordered(h, r))
    assert [i for i, _, _ in rows] == [0, 1, 2, 3]
    assert rows[0][1].tolist() == [[3, 4], [7, 1]] and rows[3][1].tolist() == [[0, 5], [3, 1]]
    assert rows[0][2] == ["0.100", "0.700", "0.200"] and rows[2][2] is None and rows[3][2] == ["0.2", "0.2", "0.6"]
    assert sum(int(t[:, 1].sum()) for _, t, _ in rows) == 14
    assert len(list(H.co_ordered(h, r, max_rows=2))) == 2
    (tmp_path / "r2.tsv").write_text(RES + "k9\t99.0\t0.0\t1\t0\t0\n")   # a results row past the hex file's end
    with pytest.raises(H.HexgridError, match="left over"):
        list(H.co_ordered(h, tmp_path / "r2.tsv"))
    (tmp_path / "h0.txt").write_text("k0\t0.0\t0.0\t0\t0\n")             # a row with no tokens
    assert next(H.co_ordered(tmp_path / "h0.txt", r, 1))[1].shape == (0, 2)


def test_joins():
    mx = np.array([0.0, 1.0, 2.0, 3.0, 4.0]); my = np.zeros(5)
    assert H.to_master(None, np.array([1.004, 3.0]), np.array([0.0, 0.0]), None, mx, my).tolist() == [1, 3]
    assert H.to_master(["b", "e"], np.array([1.0, 4.0]), np.zeros(2), list("abcde"), mx, my).tolist() == [1, 4]
    with pytest.raises(ValueError):                                                   # out of order
        H.to_master(None, np.array([3.0, 1.0]), np.zeros(2), None, mx, my)
    with pytest.raises(ValueError):                                                   # beyond 0.01
        H.to_master(None, np.array([1.02]), np.zeros(1), None, mx, my)
    assert H.on_master(5, np.array([1, 3]), np.array([7, 8])).tolist() == [-1, 7, -1, 8, -1]
    xy = np.array([[1.004, 2.0], [5.0, 5.0], [1.0, 2.006]])
    d = H.kit_key_join(xy, np.array([1.0, 1.0]), np.array([2.0, 2.01]), np.array([3, 4]))
    assert d.tolist() == [3, -2, 4]                        # 1.004 -> 1.0; 2.006 -> 2.01
    hx, hy = np.array([0.0, 18.0, 36.0]), np.zeros(3)
    ii, ok, dd = H.kdtree_join(hx, hy, np.array([18.3, 36.0, 50.0]), np.zeros(3, np.float32), 4.5)
    assert ii[ok].tolist() == [1, 2] and ok.tolist() == [True, True, False]
    with pytest.raises(H.HexgridError, match="claim one hexagon"):                    # two rows claim one hexagon
        H.kdtree_join(hx, hy, np.array([18.0, 19.0]), np.zeros(2), 4.5)


def test_pitch_relative():
    """Tolerance and decimals follow the pitch, and keep 0.01 and 2 (or 3) decimals on lattices of 10+ units."""
    for p in (12.0, 18.0, 36.0, 10.0, 1e4):
        assert H.join_tol(p) == 0.01 and H.coord_decimals(p) == 2 and H.coord_decimals(p, 3) == 3, p
    assert H.coord_decimals(1.0) == 2 and H.coord_decimals(0.5) == 3 and H.coord_decimals(0.1) == 3
    assert H.coord_decimals(0.012) == 4 and H.coord_decimals(1.8e-5) == 7 and H.coord_decimals(1.8e-5, 3) == 8
    assert abs(H.join_tol(1.8e-5) - 1.8e-8) < 1e-20 and H.join_tol(1.2) == 1.2e-3
    for bad in (0.0, -1.0, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            H.join_tol(bad)
        with pytest.raises(ValueError):
            H.coord_decimals(bad)
    xy = np.array([(i + 0.5 * (j % 2), j * np.sqrt(3) / 2) for j in range(20) for i in range(20)]) * 18.0
    assert abs(H.sample_pitch(np.r_[xy, xy[:5]]) - 18.0) < 1e-9 and abs(H.sample_pitch(xy * 1e-6) - 1.8e-5) < 1e-15
    with pytest.raises(H.HexgridError):
        H.sample_pitch(np.zeros((3, 2)))


def test_metre_lattice(tmp_path):
    """An 18 um lattice stored in metres (pitch 1.8e-5): at a fixed 0.01 every row lies within tolerance of hundreds of
    others; the joins refuse there and are exact at join_tol(pitch)."""
    p = 1.8e-5; n = 30
    mx = np.arange(n) * p; my = np.zeros(n)
    keep = np.r_[0:7, 8:n]                                     # the fit dropped row 7
    with pytest.raises(ValueError, match="ambiguous"):
        H.to_master(None, mx[keep], my[keep], None, mx, my)
    tol = H.join_tol(p)
    assert H.to_master(None, mx[keep], my[keep], None, mx, my, tol).tolist() == keep.tolist()
    with pytest.raises(ValueError):                            # 0.4 pitch off: no master row
        H.to_master(None, mx[[8]] + 0.4 * p, my[[8]], None, mx, my, tol)
    ks = [f"k{i}" for i in range(n)]                           # keyed walks disambiguate on keys
    assert H.to_master([ks[i] for i in keep], mx[keep], my[keep], ks, mx, my, tol).tolist() == keep.tolist()
    (tmp_path / "h.txt").write_text("".join(f"k{i}\t{mx[i]:.9f}\t0.000000000\t1\t{i + 1}\t0 {i + 1}\n"
                                            for i in range(n)))
    (tmp_path / "r.tsv").write_text("#random_key\tx\ty\t0\t1\n"
                                    + "".join(f"k{i}\t{mx[i]:.9f}\t0.000000000\t0.5\t0.5\n" for i in keep))
    with pytest.raises(ValueError, match="ambiguous"):         # 0.01: results row 6 also fits hex row 7
        list(H.co_ordered(tmp_path / "h.txt", tmp_path / "r.tsv"))
    got = [th is not None for _, _, th in H.co_ordered(tmp_path / "h.txt", tmp_path / "r.tsv", tol=tol)]
    assert got == [i != 7 for i in range(n)], got
    kx = mx.copy(); ky = np.zeros(n); kd = np.arange(n) % 3      # every row rounds to (0.0, 0.0) at 2 decimals
    with pytest.raises(ValueError, match="ambiguous"):
        H.kit_key_join(np.column_stack([kx, ky]), kx, ky, kd)
    dec = H.coord_decimals(H.sample_pitch(np.column_stack([kx, ky])))
    assert dec == 7 and H.kit_key_join(np.column_stack([kx, ky]), kx, ky, kd, decimals=dec).tolist() == kd.tolist()
    same = H.kit_key_join(np.array([[1.0, 2.0]]), np.array([1.001, 1.004]), np.array([2.0, 2.0]), np.array([5, 5]))
    assert same.tolist() == [5]                                # one key, one label: not ambiguous


# ---------------------------------------------------------------------------------------------------- fit prep I/O

def synthetic_prep(d, seed=3):
    """A 12 x 10 lattice at pitch P, 4000 molecules of 6 genes scattered over it (some outside), plus a K=3 fit."""
    rng = np.random.default_rng(seed)
    c, r = np.meshgrid(np.arange(24), np.arange(10)); keep = (c + r) % 2 == 0
    cx, cy = 50.0 + c[keep] * P / 2, 20.0 + r[keep] * P * np.sqrt(3) / 2
    genes = ["Gapdh", "Actb", "Cd3e", "Ptprc", "Nphs1", "Umod"]
    n = 4000
    mx = rng.uniform(cx.min() - P, cx.max() + P, n); my = rng.uniform(cy.min() - P, cy.max() + P, n)
    g = rng.integers(0, len(genes), n)
    hid = H.assign_to_centres(mx, my, cx, cy, P)
    counts = H.count_matrix(hid, g, len(cx), len(genes))
    paths = H.prep_paths(d, "t18-f3")
    order = H.write_hex(paths["hex"], cx, cy, counts, genes, P, seed=7)
    theta = rng.dirichlet(np.ones(3), len(cx))
    keys = [line.split("\t")[0] for line in paths["hex"].read_text().splitlines()]
    H.write_results(paths["results"], keys, cx[order], cy[order], theta[order])
    beta = rng.gamma(2.0, 10.0, (len(genes), 3))
    H.write_model(paths["model"], genes, beta)
    return dict(cx=cx, cy=cy, genes=genes, counts=counts, order=order, theta=theta, beta=beta, hid=hid, g=g,
                paths=paths, keys=keys)


def test_prep_round_trip(tmp_path):
    s = synthetic_prep(tmp_path)
    paths, order, counts = s["paths"], s["order"], s["counts"]
    assert {k: v.name for k, v in paths.items()} == {
        "hex": "hex.txt", "meta": "hex.json", "features": "hex.feature.stats.tsv",
        "results": "t18-f3.results.tsv", "model": "t18-f3.model.tsv"}
    assert all(p.exists() for p in paths.values())
    nmol = np.asarray(counts.sum(1)).ravel()
    assert sorted(order.tolist()) == np.flatnonzero(nmol >= 1).tolist()      # empty hexagons left out
    keys = [s["keys"][i] for i in range(len(order))]
    assert keys == sorted(keys)                                               # lines shuffled by random key

    meta = H.read_hex_meta(paths["hex"])
    assert meta["offset_data"] == 3 and meta["n_units"] == len(order) and meta["n_features"] == 6
    assert abs(meta["hex_size"] - P / np.sqrt(3)) < 1e-12 and meta["header_info"] == ["random_key", "x", "y"]
    assert meta["dictionary"] == {g: i for i, g in enumerate(s["genes"])} and meta["seed"] == 7
    assert H.feature_names(paths["hex"]) == s["genes"] == H.read_features(paths["features"])

    hx = H.read_hex(paths["hex"])
    assert hx.keys == keys and hx.features == s["genes"]
    assert np.allclose(hx.x, s["cx"][order], atol=1e-4) and np.allclose(hx.y, s["cy"][order], atol=1e-4)
    assert (hx.counts != counts[order]).nnz == 0 and hx.nmol.tolist() == nmol[order].tolist()
    assert int(hx.counts.sum()) == int((s["hid"] >= 0).sum())                 # every assigned molecule counted once

    stats = np.loadtxt(paths["features"], dtype=str, delimiter="\t", skiprows=1)
    assert stats[:, 0].tolist() == s["genes"]
    assert stats[:, 1].astype(int).tolist() == np.asarray(counts.sum(0)).ravel().tolist()
    assert stats[:, 2].astype(int).tolist() == np.asarray((counts[order] > 0).sum(0)).ravel().tolist()
    assert stats[:, 3].astype(int).tolist() == np.asarray((counts[order] > 1).sum(0)).ravel().tolist()
    idf = stats[:, 6].astype(float)
    assert ((idf >= 0.1 - 1e-6) & (idf <= 1 + 1e-6)).all()
    assert paths["features"].read_text().splitlines()[0].startswith("#feature\ttotal_count\tn_units_present")

    res = H.read_results(paths["results"])
    assert res.keys == keys and res.factors.tolist() == [0, 1, 2] and res.theta.dtype == np.float32
    assert np.allclose(res.theta, s["theta"][order], atol=5e-5) and np.allclose(res.xy[:, 0], s["cx"][order], atol=1e-4)
    assert paths["results"].read_text().splitlines()[0] == "#random_key\tx\ty\t0\t1\t2"

    genes, B = H.read_model(paths["model"])
    assert genes == s["genes"] and B.shape == (6, 3) and np.allclose(B, s["beta"], rtol=1e-5)
    assert paths["model"].read_text().splitlines()[0] == "Feature\t0\t1\t2"

    rows = list(H.co_ordered(paths["hex"], paths["results"], tol=H.join_tol(P)))      # the prep is co-ordered
    assert len(rows) == len(order) and all(th is not None for _, _, th in rows)
    assert H.to_master(None, res.xy[:, 0], res.xy[:, 1], None, hx.x, hx.y, H.join_tol(P)).tolist() == \
        list(range(len(order)))
    assert H.sample_pitch(np.column_stack([hx.x, hx.y])) == pytest.approx(P, abs=1e-3)


def test_prep_options_and_refusals(tmp_path):
    x = np.array([0.0, P, 2 * P]); y = np.zeros(3)
    counts = np.array([[1, 0], [0, 0], [2, 3]])
    order = H.write_hex(tmp_path / "a.txt", x, y, counts, ["A", "B"], P, keys=["c", "b", "a"], min_count=0)
    assert order.tolist() == [2, 1, 0]
    lines = (tmp_path / "a.txt").read_text().splitlines()
    assert lines == ["a\t36.0000\t0.0000\t2\t5\t0 2\t1 3", "b\t18.0000\t0.0000\t0\t0", "c\t0.0000\t0.0000\t1\t1\t0 1"]
    assert json.loads((tmp_path / "a.json").read_text())["n_units"] == 3
    order = H.write_hex(tmp_path / "b.txt", x, y, counts, ["A", "B"], P, sort_keys=False, min_count=2)
    assert order.tolist() == [2]
    with pytest.raises(H.HexgridError, match="feature names"):
        H.write_hex(tmp_path / "c.txt", x, y, counts, ["A"], P)
    with pytest.raises(H.HexgridError, match="repeat"):
        H.write_hex(tmp_path / "c.txt", x, y, counts, ["A", "A"], P)
    with pytest.raises(H.HexgridError):
        H.write_hex(tmp_path / "c.txt", x, y, counts, ["A", "B"], 0.0)
    (tmp_path / "bad.txt").write_text("k\t0\t0\t2\t5\t0 2\n")           # nfeat says 2, one token
    with pytest.raises(H.HexgridError, match="do not match"):
        list(H.iter_hex(tmp_path / "bad.txt"))
    with pytest.raises(H.HexgridError, match="no hex metadata"):
        H.read_hex(tmp_path / "bad.txt")
    (tmp_path / "r.tsv").write_text("#random_key\tx\ty\tA\tB\nk\t0\t0\t0.5\t0.5\n")
    with pytest.raises(H.HexgridError, match="factor ids"):
        H.read_results(tmp_path / "r.tsv")
    (tmp_path / "m.tsv").write_text("Feature\tA\tB\tC\nGapdh\t1\t2\t3\n")   # unnamed factors: columns 1..k
    assert H.read_model(tmp_path / "m.tsv", 2)[1].tolist() == [[1.0, 2.0]]
    with pytest.raises(H.HexgridError, match="no factor columns"):
        H.read_model(tmp_path / "m.tsv")
    m = H.count_matrix([0, 0, -1, 1], [1, 1, 0, 0], 2, 2)
    assert m.toarray().tolist() == [[0, 2], [1, 0]]


# ---------------------------------------------------------------------------------------------------- assign_to_centres

def test_assign_to_centres():
    c, r = np.meshgrid(np.arange(8), np.arange(4)); keep = (c + r) % 2 == 0
    cx, cy = c[keep] * P / 2, r[keep] * P * np.sqrt(3) / 2
    R = P / np.sqrt(3)
    i, j = 0, int(np.flatnonzero((np.isclose(cx, P)) & (cy == 0))[0])          # two neighbours on row 0
    edge = ((cx[i] + cx[j]) / 2, 0.0)                                         # midpoint of their shared edge
    vertex = (cx[i] + P / 2, R / 2)                                           # a vertex of hexagon i, R from its centre
    inner = (cx[5] + 0.3 * R, cy[5] - 0.2 * R)
    far = (cx.min() - 2 * R, cy.min() - 2 * R)                                # beyond every hexagon
    just_out = (cx[i], cy[i] - 1.01 * R)                                      # past the bottom vertex of hexagon i
    got = H.assign_to_centres(*np.array([edge, vertex, inner, far, just_out]).T, cx, cy, P)
    assert got[0] in (i, j) and got[1] >= 0 and np.hypot(cx[got[1]] - vertex[0], cy[got[1]] - vertex[1]) <= R + 1e-9
    assert got[2] == 5 and got[3] == -1 and got[4] == -1
    assert got.dtype == np.int64
    assert H.assign_to_centres([1.0], [1.0], [], [], P).tolist() == [-1]
    with pytest.raises(H.HexgridError):
        H.assign_to_centres([0.0], [0.0], cx, cy, -1)
