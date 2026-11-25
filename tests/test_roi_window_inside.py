"""`roi detect --shape window` inside a region (--roi, --erode, --min-inside) and scored on molecules
(--score molecules, --grid, --step-um, --report-factors). Offline: a synthetic Catalog and a patched molecule
loader that cuts the table to the ROI or the box asked for, as the extraction does. The picks are also compared
with the earlier rule (the miniagent zoom-window pick), written out again in _reference_pick."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import shapely

from cartoagent import roi as roimod
from cartoagent.errors import UserFixableError
from cartoagent.tsv import read_tsv
from helpers.frames import patch_loaders

from test_cmd_regions import ca, fake_draw, synth  # noqa: F401  (fixtures)
from test_molecules import cache  # noqa: F401  (fixture)
from test_roi_ext import _hex_frame, _planted

LAYER = "t12-f6"
REGION = (50.0, 50.0, 550.0, 550.0)     # the region (a square); eroded by 25 µm: 75..525
EDGE = (460.0, 250.0, 600.0, 350.0)     # factor 5 at 0.9 across the region's right edge (the denser window)
INNER = (200.0, 200.0, 300.0, 300.0)    # factor 5 at 0.65, well inside


def _molecules(n=120000, seed=1):
    """Uniform molecules over 0..700 x 0..600 (layer t12-f6): background K1 0 (P 0.9) / K2 1 (P 0.1); the EDGE
    patch K1 5 (P 0.9) / K2 1 (0.1); the INNER patch K1 5 (P 0.65) / K2 1 (0.35)."""
    rng = np.random.default_rng(seed)
    x, y = rng.uniform(0, 700, n), rng.uniform(0, 600, n)
    k1, p1 = np.zeros(n, dtype=np.int16), np.full(n, 0.9, dtype=np.float32)
    for box, p in ((EDGE, 0.9), (INNER, 0.65)):
        m = (x >= box[0]) & (x < box[2]) & (y >= box[1]) & (y < box[3])
        k1[m], p1[m] = 5, p
    df = pd.DataFrame({"x": x, "y": y, "gene": pd.Categorical(np.where(k1 == 5, "G5", "G0")),
                       "count": np.ones(n, dtype=np.int32), "cell_id": "UNASSIGNED", "roi": "all",
                       f"{LAYER}_K1": k1, f"{LAYER}_P1": p1, f"{LAYER}_K2": np.ones(n, dtype=np.int16),
                       f"{LAYER}_P2": (1 - p1).astype(np.float32), f"{LAYER}_K3": np.full(n, -1, dtype=np.int16),
                       f"{LAYER}_P3": np.zeros(n, dtype=np.float32)})
    return df


MOL = _molecules()


def _fake_loader(ds, rois=None, layers=None, genes=None, bbox=None, source="auto", refresh=False):
    """load_molecules on the synthetic table: one block per ROI, cut to its polygon (the per-ROI extract)."""
    frames = []
    for r in (rois or [None]):
        df = MOL
        if r is not None:
            df = df[roimod.contains_xy(r, df["x"].to_numpy(), df["y"].to_numpy())].copy()
            df["roi"] = r.name
        elif bbox is not None:
            df = df[(df["x"] >= bbox[0]) & (df["x"] <= bbox[2]) & (df["y"] >= bbox[1]) & (df["y"] <= bbox[3])]
        frames.append(df)
    out = pd.concat(frames, ignore_index=True)
    out.attrs.update({"layers": [LAYER], "route": "pmtiles", "source": ["pmtiles"], "joins": [],
                      "coord_mode": "pmtiles"})
    return out


def _region():
    return roimod.Roi("muscle", roimod.rect(*REGION))


def _detect(top=1, erode=25.0, min_inside=0.99, report=(1,)):
    area = roimod.buffer(_region(), -erode).geom if erode else _region().geom
    df = MOL                                      # every molecule, also those outside the region (as the command)
    return roimod.detect_windows((100, 100), top, 0.0, 8.0, area.bounds, prefix="w", molecules=df, factors=[5],
                                 layer=LAYER, cell=4.0, area=area, min_inside=min_inside, region="muscle",
                                 report=list(report)), area


# ---------------------------------------------------------------- the pure function

def test_window_stays_inside_the_eroded_region_although_a_denser_one_straddles_the_edge():
    (table, rois, info), area = _detect()
    win = rois[0].geom
    assert win.difference(area).area <= 1e-6                          # wholly inside the eroded square
    assert abs(table.loc[0, "cx"] - 250) <= 8 and abs(table.loc[0, "cy"] - 250) <= 8   # the INNER patch
    assert table.loc[0, "score"] == pytest.approx(0.65, abs=0.03) and table.loc[0, "inside"] == 1.0
    # with the containment relaxed, the denser window across the edge wins: the gate is what kept it out
    (loose, lrois, _), _ = _detect(min_inside=0.3)
    assert loose.loc[0, "score"] > table.loc[0, "score"] + 0.15
    assert lrois[0].geom.difference(area).area > 0.3 * lrois[0].geom.area
    assert shapely.box(*EDGE).intersection(lrois[0].geom).area > 0.5 * lrois[0].geom.area
    # without the erosion the window may reach the region's edge and its dense patch
    (raw, rrois, _), _ = _detect(erode=0.0)
    assert rrois[0].geom.difference(_region().geom).area <= 1e-6
    assert raw.loc[0, "score"] > table.loc[0, "score"]
    assert info["region"] == "muscle" and info["min_inside"] == 0.99 and info["stride_cells"] == 2


def test_windows_lie_on_the_step_lattice_and_top_n_do_not_overlap():
    (table, rois, info), area = _detect(top=4)
    assert len(rois) == 4 and list(table["roi_id"]) == ["w_01", "w_02", "w_03", "w_04"]
    for i in range(4):
        xmin, ymin = rois[i].bounds[:2]
        assert xmin / 8 == pytest.approx(round(xmin / 8)) and ymin / 8 == pytest.approx(round(ymin / 8))
        assert rois[i].geom.difference(area).area <= 1e-6
        for j in range(i + 1, 4):
            assert rois[i].geom.intersection(rois[j].geom).area == 0
    assert list(table["score"]) == sorted(table["score"], reverse=True)


def test_scores_shares_and_molecule_counts_match_the_molecules():
    (table, rois, info), area = _detect(top=3)
    df = MOL
    x, y = df["x"].to_numpy(), df["y"].to_numpy()
    assert list(table.columns) == roimod.window_columns(region=True, molecules=True, labels=[5, 1])
    for r, row in zip(rois, table.to_dict("records")):
        b = r.bounds
        m = (x >= b[0]) & (x < b[2]) & (y >= b[1]) & (y < b[3])
        assert row["molecules"] == int(m.sum())
        k5 = (df[f"{LAYER}_K1"].to_numpy() == 5)[m]
        share5 = float(np.where(k5, df[f"{LAYER}_P1"].to_numpy()[m], 0.0).sum() / m.sum())
        assert row["share_5"] == pytest.approx(share5, abs=1e-3) and row["score"] == pytest.approx(share5, abs=1e-3)
        share1 = float(df[f"{LAYER}_P2"].to_numpy()[m].sum() / m.sum())        # K2 is 1 everywhere
        assert row["share_1"] == pytest.approx(share1, abs=1e-3)
    inner = roimod.contains_xy(area, x, y)
    assert info["section_mean"] == pytest.approx(
        np.where(df[f"{LAYER}_K1"].to_numpy() == 5, df[f"{LAYER}_P1"].to_numpy(), 0)[inner].sum() / inner.sum(),
        abs=0.01)
    assert info["report_factors"] == [1] and info["score"] == "molecules"


def test_min_inside_counts_grid_cells_whose_centre_is_inside():
    tri = shapely.Polygon([(0, 0), (400, 0), (0, 400)])                # a window fits only near the corner
    df = MOL[(MOL["x"] < 400) & (MOL["y"] < 400)]
    t, rois, info = roimod.detect_windows((100, 100), 1, 0.0, 4.0, tri.bounds, molecules=df, factors=[5],
                                          layer=LAYER, cell=4.0, area=tri, min_inside=1.0, region="tri")
    assert len(t) == 1 and rois[0].geom.difference(tri).area < 0.02 * 1e4
    assert info["n_windows_inside"] > 0
    t2, _, _ = roimod.detect_windows((100, 100), 1, 0.0, 4.0, tri.bounds, molecules=df, factors=[5],
                                     layer=LAYER, cell=4.0, area=tri, min_inside=0.5, region="tri")
    assert t2.loc[0, "inside"] >= 0.5
    with pytest.raises(UserFixableError, match="whole multiple"):
        roimod.detect_windows((100, 100), 1, 0.0, 6.0, tri.bounds, molecules=df, factors=[5], layer=LAYER,
                              cell=4.0, area=tri, min_inside=0.99)


def test_hexagon_scoring_is_unchanged_without_the_new_options():
    hexes = _hex_frame(6, probs=_planted)
    t, r, info = roimod.detect_windows((100, 80), 3, 0.8, 10.0, (0, 0, 1000, 600), hexes=hexes, factors=[5])
    assert list(t.columns) == roimod.WINDOW_COLS
    assert "step" not in info and "stride_cells" not in info and info["grid"] == 10.0
    # the same picks as an explicit call with every new argument left at its default
    t2, _, _ = roimod.detect_windows((100, 80), 3, 0.8, 10.0, (0, 0, 1000, 600), hexes=hexes, factors=[5],
                                     layer=None, cell=None, area=None, min_inside=None, region=None, report=None)
    pd.testing.assert_frame_equal(t, t2)
    # hexagon scoring inside a region: the region gate applies, the columns gain region and inside
    area = shapely.box(0, 0, 500, 600)
    t3, r3, _ = roimod.detect_windows((100, 80), 1, 0.0, 10.0, area.bounds, hexes=hexes, factors=[5], area=area,
                                      min_inside=0.99, region="left")
    assert list(t3.columns) == roimod.window_columns(region=True) and t3.loc[0, "region"] == "left"
    assert r3[0].geom.difference(area).area <= 1e-6 and t3.loc[0, "cx"] < 300        # B_BOX, not A_BOX


# ---------------------------------------------------------------- the command

def _write_region(tmp_path, name="muscle"):
    path = tmp_path / f"{name}.geojson"
    roimod.write_roi(path, roimod.rect(*REGION), name)
    return path


def test_roi_detect_window_inside_roi_on_molecules(ca, synth, tmp_path, monkeypatch, fake_draw):  # noqa: F811
    calls = patch_loaders(monkeypatch, molecules=_fake_loader)
    roi = _write_region(tmp_path)
    out = tmp_path / "zoom"
    code, p = ca("roi", "detect", "-d", synth, "-m", LAYER, "-k", "5", "--shape", "window", "--size", "100,100",
                 "--roi", roi, "--erode", "25", "--score", "molecules", "--grid", "4", "--step-um", "8",
                 "--top", "2", "--report-factors", "1", "--name", "z", "-o", out)
    assert code == 0, p.get("message")
    res = p["result"]
    rows = res["rois"]
    assert [r["roi_id"] for r in rows] == ["z_01", "z_02"] and res["regions"] == ["muscle"]
    assert abs(rows[0]["cx"] - 250) <= 8 and abs(rows[0]["cy"] - 250) <= 8
    eroded = shapely.box(75, 75, 525, 525)
    a, b = roimod.load_roi(f"{out}.z_01.geojson"), roimod.load_roi(f"{out}.z_02.geojson")
    assert a.geom.difference(eroded).area < 1e-3 and b.geom.difference(eroded).area < 1e-3
    assert a.geom.intersection(b.geom).area == 0
    tab = read_tsv(f"{out}.rois.tsv")
    assert list(tab.columns) == roimod.window_columns(region=True, molecules=True, labels=[5, 1])
    assert (tab["region"] == "muscle").all() and (tab["molecules"] > 0).all() and (tab["inside"] >= 0.99).all()
    props = json.loads(Path(f"{out}.z_01.geojson").read_text())["geometry"]["properties"]
    assert props["region"] == "muscle" and props["molecules"] == rows[0]["molecules"]
    assert Path(f"{out}.overview.png").exists()
    rec = json.loads(Path(f"{out}.rois.provenance.json").read_text())
    par = rec["params"]
    assert par["score"] == "molecules" and par["erode"] == 25 and par["min_inside"] == 0.99
    assert par["grid"] == 4 and par["step"] == 8 and par["stride_cells"] == 2 and par["report_factors"] == [1]
    assert "-k factors alone, inside the region" in par["rule"]
    assert rec["inputs"]["regions"] == ["muscle"] and rec["inputs"]["source"] == "molecules"
    gates = {g["key"]: g for g in res["gates"]}
    assert gates["window_min_inside"]["origin"] == "default" and gates["window_min_tissue"]["value"] == 0.0
    assert gates["window_grid_um"]["value"] == 4 and gates["window_step_um"]["origin"] == "flag"
    # the molecules are read for the box a window can reach (the shrunk region's box and a little more), not
    # cut to the region: every molecule of a window counts
    call = calls["molecules"][-1]
    assert call.get("rois") is None and call["bbox"] == pytest.approx((66, 66, 534, 534))   # 75 - (1 % + 2 cells)
    assert par["molecules_read_in"] == pytest.approx([66, 66, 534, 534])

    # defaults: --grid 4, --step-um two cells; --min-inside relaxed lets the straddling window win
    code, p = ca("roi", "detect", "-d", synth, "-m", LAYER, "-k", "5", "--shape", "window", "--size", "100,100",
                 "--roi", roi, "--erode", "25", "--score", "molecules", "--min-inside", "0.3", "--no-overview",
                 "-o", tmp_path / "loose")
    assert code == 0, p.get("message")
    r = p["result"]["rois"][0]
    assert r["cx"] > 500 and r["score"] > rows[0]["score"] and p["result"]["params"]["step"] == 8
    # the window reaches out of the region (x > 550): the molecules out there are counted too
    assert r["cx"] + 50 > REGION[2] + 10 and r["inside"] < 0.8
    x, y = MOL["x"].to_numpy(), MOL["y"].to_numpy()
    m = (x >= r["cx"] - 50) & (x < r["cx"] + 50) & (y >= r["cy"] - 50) & (y < r["cy"] + 50)
    assert r["molecules"] == int(m.sum())
    k5 = MOL[f"{LAYER}_K1"].to_numpy()[m] == 5
    assert r["score"] == pytest.approx(float(MOL[f"{LAYER}_P1"].to_numpy()[m][k5].sum() / m.sum()), abs=1e-3)


def test_several_regions_get_their_own_windows(ca, synth, tmp_path, monkeypatch):  # noqa: F811
    patch_loaders(monkeypatch, molecules=_fake_loader)
    left, right = roimod.Roi("left", roimod.rect(0, 0, 350, 600)), roimod.Roi("right", roimod.rect(350, 0, 700, 600))
    path = roimod.write_roi_collection(tmp_path / "two.rois.geojson", [left, right])
    code, p = ca("roi", "detect", "-d", synth, "-m", LAYER, "-k", "5", "--shape", "window", "--size", "100,100",
                 "--roi", path, "--score", "molecules", "--no-overview", "--name", "z", "-o", tmp_path / "two")
    assert code == 0, p.get("message")
    rows = p["result"]["rois"]
    assert [r["roi_id"] for r in rows] == ["left_z_01", "right_z_01"]
    assert [r["region"] for r in rows] == ["left", "right"]
    assert set(p["result"]["params"]["per_region"]) == {"left", "right"}


def test_hexagon_windows_inside_roi(ca, synth, tmp_path, monkeypatch):  # noqa: F811
    patch_loaders(monkeypatch, hexes=_hex_frame(6, probs=_planted))
    roi = tmp_path / "left.geojson"
    roimod.write_roi(roi, roimod.rect(0, 0, 500, 600), "left")
    code, p = ca("roi", "detect", "-d", synth, "-m", LAYER, "-k", "5", "--shape", "window", "--size", "100,80",
                 "--roi", roi, "--no-overview", "-o", tmp_path / "hx")
    assert code == 0, p.get("message")
    r = p["result"]["rois"][0]
    assert r["cx"] < 300 and r["region"] == "left" and p["result"]["params"]["score"] == "hexagons"
    assert list(read_tsv(f"{tmp_path / 'hx'}.rois.tsv").columns) == roimod.window_columns(region=True)


def test_window_without_new_options_writes_the_old_table(ca, synth, tmp_path, monkeypatch):  # noqa: F811
    hexes = _hex_frame(6, probs=_planted)
    patch_loaders(monkeypatch, hexes=hexes)
    code, p = ca("roi", "detect", "-d", synth, "-m", LAYER, "-k", "5", "--shape", "window", "--size", "100,80",
                 "--top", "2", "--no-overview", "-o", tmp_path / "old")
    assert code == 0, p.get("message")
    tab = read_tsv(f"{tmp_path / 'old'}.rois.tsv")
    want, _, _ = roimod.detect_windows((100, 80), 2, 0.8, 12.0, (0, 0, 1000, 600), prefix="roi", hexes=hexes,
                                       factors=[5])
    assert list(tab.columns) == roimod.WINDOW_COLS
    assert list(tab["cx"]) == list(want["cx"]) and list(tab["score"]) == list(want["score"])
    assert "regions" not in p["result"] and "score" not in p["result"]["params"]


def test_window_option_errors(ca, synth, tmp_path, monkeypatch):  # noqa: F811
    patch_loaders(monkeypatch, molecules=_fake_loader)
    roi = _write_region(tmp_path)
    base = ("roi", "detect", "-d", synth, "-m", LAYER, "--shape", "window", "--size", "100,100", "--no-overview",
            "-o", tmp_path / "x")
    bad = [
        ("-k", "5", "--erode", "25"),                                              # --erode without --roi
        ("-k", "5", "--min-inside", "0.9"),                                        # --min-inside without --roi
        ("-k", "5", "--grid", "4"),                                                # --grid needs --score molecules
        ("-k", "5", "--report-factors", "1"),                                      # needs --score molecules
        ("--target", "genes", "-g", "G5", "--score", "molecules"),
        ("-k", "5", "--score", "molecules", "--within-factors", "2", "--min-host", "0.3"),
        ("-k", "5", "--score", "molecules", "--grid", "4", "--step-um", "6"),      # not a whole number of cells
        ("-k", "5", "--roi", roi, "--bbox", "0,0,500,500"),
        ("-k", "5", "--roi", roi, "--erode", "300"),                               # nothing left
        ("-k", "5", "--roi", roi, "--min-inside", "1.5"),
        ("-k", "5", "--roi", roi, "--erode", "-5"),
        ("-k", "5", "--roi", roi, "--score", "molecules", "--size", "90,100"),     # 90 µm is not whole 4 µm cells
    ]
    for extra in bad:
        code, p = ca(*base, *extra)
        assert code == 4, (extra, p)
    assert ca("roi", "detect", "-d", synth, "-m", LAYER, "-k", "5", "--roi", roi, "-o", tmp_path / "c")[0] == 4


# ---------------------------------------------------------------- the earlier rule, written out again

def _gradient_molecules(n=200000, seed=3):
    """Molecules over 0..700 x 0..640 with three label slots: factor 5 grows towards the right edge, so the best
    windows press against the region's border; one molecule sits at (0, 0), the earlier grid's origin."""
    rng = np.random.default_rng(seed)
    x, y = rng.uniform(0, 700, n), rng.uniform(0, 640, n)
    x[0] = y[0] = 0.0
    k1, p1 = rng.integers(0, 4, n).astype(np.int16), rng.uniform(0.5, 0.9, n).astype(np.float32)
    k1[rng.uniform(0, 1, n) < 0.05 + 0.5 * (x / 700) ** 3] = 5
    k2 = rng.integers(0, 6, n).astype(np.int16)
    k2[k2 == k1] = -1
    p2 = np.where(k2 >= 0, (1 - p1) * 0.7, 0).astype(np.float32)
    k3 = np.ones(n, dtype=np.int16)
    k3[(k1 == 1) | (k2 == 1)] = -1
    p3 = np.where(k3 >= 0, (1 - p1) * 0.3, 0).astype(np.float32)
    return pd.DataFrame({"x": x, "y": y, "gene": pd.Categorical(["G"] * n), "count": np.ones(n, dtype=np.int32),
                         "cell_id": "UNASSIGNED", "roi": "all", f"{LAYER}_K1": k1, f"{LAYER}_P1": p1,
                         f"{LAYER}_K2": k2, f"{LAYER}_P2": p2, f"{LAYER}_K3": k3, f"{LAYER}_P3": p3})


def _reference_pick(df, geom, labels, focus, win=200.0, st=4.0, step_um=8.0, min_inside=0.99, top=5, nk=6):
    """The earlier rule, step by step as it was written (miniagent r5_grid.py, then nmj_zoom_pick.py): the whole
    table binned on a `st` µm grid from its minimum x / y (molecule count and soft mass of every label), cells
    tested by centre with matplotlib, integral images, candidates sorted by the focus share, greedy picks.
    Returns the rows (xmin ymin score molecules share_<K>)."""
    from matplotlib.path import Path as MPath
    x, y = df["x"].to_numpy(float), df["y"].to_numpy(float)
    g = roimod.Grid((x.min(), y.min(), x.max(), y.max()), st)
    j, i = g.index(x, y)
    cell, n = j * g.nx + i, g.nx * g.ny
    tot = np.bincount(cell, minlength=n).reshape(g.shape)
    mass = np.zeros(nk * n)
    for slot in (1, 2, 3):
        K, P = df[f"{LAYER}_K{slot}"].to_numpy(np.int64), df[f"{LAYER}_P{slot}"].to_numpy(float)
        ok = (K >= 0) & (K < nk)
        mass += np.bincount(K[ok] * n + cell[ok], weights=P[ok], minlength=nk * n)
    mass = mass.reshape(nk, g.ny, g.nx)
    w, s = int(round(win / st)), int(round(step_um / st))
    bx0, by0, bx1, by1 = geom.bounds
    i0, i1 = max(int((bx0 - g.x0) // st) - 1, 0), min(int((bx1 - g.x0) // st) + 2, g.nx)
    j0, j1 = max(int((by0 - g.y0) // st) - 1, 0), min(int((by1 - g.y0) // st) + 2, g.ny)
    XX, YY = np.meshgrid(g.x0 + (np.arange(i0, i1) + 0.5) * st, g.y0 + (np.arange(j0, j1) + 0.5) * st)
    pts = np.c_[XX.ravel(), YY.ravel()]
    inside = np.zeros(len(pts), bool)
    for poly in roimod._polygons(geom):
        m = MPath(np.asarray(poly.exterior.coords)).contains_points(pts)
        for hole in poly.interiors:
            m &= ~MPath(np.asarray(hole.coords)).contains_points(pts)
        inside |= m
    inside = inside.reshape(XX.shape)

    def ii(a):
        return np.pad(a.cumsum(0).cumsum(1), ((1, 0), (1, 0)))

    I_in, I_t = ii(inside.astype(float)), ii(tot[j0:j1, i0:i1].astype(float))
    I_k = {k: ii(mass[k, j0:j1, i0:i1]) for k in labels}
    cand = []
    for r in range(0, inside.shape[0] - w + 1, s):
        for c in range(0, inside.shape[1] - w + 1, s):
            def box(I):
                return I[r + w, c + w] - I[r, c + w] - I[r + w, c] + I[r, c]
            t = box(I_t)
            if box(I_in) < min_inside * w * w or t <= 0:
                continue
            sh = {k: box(I_k[k]) / t for k in labels}
            cand.append((sh[focus], r, c, sh, t))
    cand.sort(key=lambda z: -z[0])
    kept = []
    for sc, r, c, sh, t in cand:
        if any(abs(r - r2) < w and abs(c - c2) < w for _, r2, c2, _, _ in kept):
            continue
        kept.append((sc, r, c, sh, t))
        if len(kept) == top:
            break
    return [dict(xmin=g.x0 + (i0 + c) * st, ymin=g.y0 + (j0 + r) * st, score=sc, molecules=int(t),
                 **{f"share_{k}": sh[k] for k in labels}) for sc, r, c, sh, t in kept]


# regions whose earlier lattice (the grid cell left of the region's box, from the table's minimum) falls on
# multiples of the 8 µm step, where the command puts its windows: the picks can then be compared one to one
SQUARE = shapely.box(60, 60, 660, 600)
WEDGE = shapely.Polygon([(60, 60), (660, 60), (660, 600), (400, 330)])     # slanted sides on the sparse side
ARROW = shapely.Polygon([(60, 60), (60, 600), (660, 330)])                 # points at the dense side: windows cross


def _same_as_reference(rows, ref):
    assert len(rows) == len(ref) and len(ref) >= 1
    for got, want in zip(rows, ref):
        assert got["cx"] - 100 == pytest.approx(want["xmin"]) and got["cy"] - 100 == pytest.approx(want["ymin"])
        assert got["molecules"] == want["molecules"]
        for k in ("score", "share_5", "share_1", "share_2"):
            assert got[k] == pytest.approx(want[k], abs=1e-4), k


@pytest.mark.parametrize("region,erode", [(SQUARE, 24.0), (SQUARE, 0.0), (WEDGE, 0.0)])
def test_picks_equal_the_earlier_rule(region, erode):
    df = _gradient_molecules()
    area = region.buffer(-erode) if erode else region
    ref = _reference_pick(df, area, (5, 1, 2), 5)
    table, rois, info = roimod.detect_windows((200, 200), 5, 0.0, 8.0, area.bounds, molecules=df, factors=[5],
                                              layer=LAYER, cell=4.0, area=area, min_inside=0.99, region="r",
                                              report=[1, 2])
    _same_as_reference(table.to_dict("records"), ref)
    for a in range(len(rois)):
        assert rois[a].geom.intersection(area).area >= 0.98 * rois[a].geom.area
        for b in range(a + 1, len(rois)):
            assert rois[a].geom.intersection(rois[b].geom).area == 0


def test_command_picks_equal_the_earlier_rule_also_where_a_window_crosses_the_border(
        ca, synth, tmp_path, monkeypatch):  # noqa: F811
    """End to end on the arrow: a window may hold up to 5 % of its cells outside the region here, and the molecules
    out there count (the earlier rule counted every molecule of the window)."""
    import sys
    df = _gradient_molecules()
    monkeypatch.setattr(sys.modules[__name__], "MOL", df)
    patch_loaders(monkeypatch, molecules=_fake_loader)
    path = tmp_path / "arrow.geojson"
    roimod.write_roi(path, ARROW, "arrow")
    code, p = ca("roi", "detect", "-d", synth, "-m", LAYER, "-k", "5", "--shape", "window", "--size", "200,200",
                 "--roi", path, "--score", "molecules", "--min-inside", "0.95", "--top", "5", "--report-factors",
                 "1,2", "--no-overview", "-o", tmp_path / "w")
    assert code == 0, p.get("message")
    rows = p["result"]["rois"]
    _same_as_reference(rows, _reference_pick(df, roimod.load_roi(path).geom, (5, 1, 2), 5, min_inside=0.95))
    assert 0.95 <= rows[0]["inside"] < 1               # the best window does cross the border


def test_window_reach_is_the_part_allowed_outside_plus_a_cell():
    assert roimod.window_reach((100, 100, 500, 400), (200, 100), 0.99, 4.0) == pytest.approx((90, 91, 510, 409))
    assert roimod.window_reach((0, 0, 10, 10), (200, 200), 0.01, 4.0) == pytest.approx((-200, -200, 210, 210))


def test_molecule_scoring_needs_a_window_of_whole_grid_cells():
    with pytest.raises(UserFixableError, match="whole number of --grid cells"):
        roimod.detect_windows((90, 100), 1, 0.0, 8.0, (0, 0, 700, 600), molecules=MOL, factors=[5], layer=LAYER,
                              cell=4.0)
