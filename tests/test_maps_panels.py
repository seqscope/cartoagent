"""Maps and panels (offline): `plot panel --overview` and `--same-scale`, `draw hex --heat K` with a vmax shared
across Samples, `draw ... --rigid` (the moving Sample in the fixed frame) and `raster register` (offsets of a
raster against the transcripts). Loaders are patched with tests/helpers fakes; no tool, no network."""

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml
from PIL import Image
from scipy import ndimage

from helpers.catalogs import make_multi, make_single, sample_folders
from helpers.frames import fake_molecules, patch_loaders

from cartoagent import align as A, colors as colmod, raster as R, tools
from cartoagent.commands import draw as D, raster as RC
from cartoagent.orient import Orient, write_sidecar


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    tools.configure()
    return tmp_path / "cache"


def rgb(path):
    return np.asarray(Image.open(path).convert("RGB")).astype(int)


# ---------------------------------------------------------------- plot panel --overview / --same-scale

def _map(path, size, seed, bounds, upp, orient="raw"):
    """A synthetic draw image with a `cartoagent draw` sidecar (raw frame `bounds` at `upp` µm/px, oriented)."""
    w, h = size
    a = (np.random.default_rng(seed).random((h, w, 3)) * 255).astype("uint8")
    o = Orient.parse(orient)
    place = o.place(bounds[0], bounds[1], upp, w, h)
    Image.fromarray(o.apply(a)).save(path)
    write_sidecar(path, place, {"kind": "test"})
    return str(path)


def _overview(path, orient="raw"):
    """A 400 x 300 µm section at 2 µm/px (200 x 150 px): an elliptical tissue in blue on black."""
    yy, xx = np.mgrid[0:150, 0:200]
    tissue = ((xx - 100) / 90.0) ** 2 + ((yy - 75) / 60.0) ** 2 < 1
    a = np.zeros((150, 200, 3), "uint8")
    a[tissue] = (40, 70, 200)
    a[tissue & ((xx + yy) % 7 == 0)] = (120, 160, 255)
    o = Orient.parse(orient)
    Image.fromarray(o.apply(a)).save(path)
    write_sidecar(path, o.place(0, 0, 2.0, 200, 150), {"kind": "raster", "layer": "dapi"})
    return str(path)


def test_overview_box_pixels(tmp_path, run_json):
    zooms = [_map(tmp_path / f"glom_2.{n}.png", (80, 60), i, (100, 200, 140, 230), 0.5)
             for i, n in enumerate(("t12-f48", "xr-cells"))]
    ov = _overview(tmp_path / "sec.dapi-raster.png")
    code, res = run_json("plot", "panel", *zooms, "--overview", ov, "-o", str(tmp_path / "fig"))
    assert code == 0, res.get("message")
    o = res["result"]["overview"]
    # default box = union of the zoom bounds; raw overview: (x - 0) / 2, (y - 0) / 2
    assert o["box_um"] == [100, 200, 140, 230]
    assert o["box_px"] == [[50, 100], [70, 100], [70, 115], [50, 115]]
    assert o["mm"][0] == pytest.approx(2 * 40 + 2) and o["mm"][1] == pytest.approx(o["mm"][0] * 150 / 200)
    assert o["scale_bar_um"] > 0 and len(o["connectors_mm"]) == 2
    # the connectors leave from the box's lower edge (largest pixel row) and end at the row's outer corners
    (l0, l1), (r0, r1) = o["connectors_mm"]
    assert l1[0] == 0 and r1[0] == pytest.approx(82) and l0[0] < r0[0]
    assert Path(res["result"]["figures"][0]["png"]).exists()

    # an overview drawn with --orient yup: the box follows its µm -> pixel map (rows flipped)
    ov2 = _overview(tmp_path / "sec2.dapi-raster.png", orient="yup")
    code, res = run_json("plot", "panel", *zooms, "--overview", ov2, "--overview-box", "100,200,140,230",
                         "--overview-mm", "120", "--connectors", "none", "-o", str(tmp_path / "fig2"))
    assert code == 0, res.get("message")
    o = res["result"]["overview"]
    assert o["box_px"] == [[50, 50], [70, 50], [70, 35], [50, 35]]
    assert o["mm"][0] == 120 and not o.get("connectors_mm")

    # transpose (yup+rot90): compare with the Placement directly
    ov3 = _overview(tmp_path / "sec3.dapi-raster.png", orient="yup+rot90")
    code, res = run_json("plot", "panel", *zooms, "--overview", ov3, "-o", str(tmp_path / "fig3"))
    place = Orient.parse("yup+rot90").place(0, 0, 2.0, 200, 150)
    u, v = place.to_px([100, 140, 140, 100], [200, 200, 230, 230])
    assert code == 0 and np.allclose(res["result"]["overview"]["box_px"], np.c_[u, v])

    # an ROI file as the box
    roi = tmp_path / "glom.geojson"
    roi.write_text(json.dumps({"type": "Feature", "properties": {"name": "g"}, "geometry": {
        "type": "Polygon", "coordinates": [[[110, 210], [130, 210], [130, 226], [110, 226], [110, 210]]]}}))
    code, res = run_json("plot", "panel", *zooms, "--overview", ov, "--overview-box", str(roi),
                         "-o", str(tmp_path / "fig4"))
    assert code == 0 and res["result"]["overview"]["box_px"][0] == [55, 105]


def test_overview_needs_sidecar_and_same_sample(tmp_path, run_json):
    zoom = _map(tmp_path / "z.f.png", (80, 60), 0, (100, 200, 140, 230), 0.5)
    bare = tmp_path / "tiff_like.png"
    Image.new("RGB", (50, 40)).save(bare)
    code, res = run_json("plot", "panel", zoom, "--overview", str(bare), "-o", str(tmp_path / "x"))
    assert code == 4 and "draw raster" in res["message"]
    ov = _overview(tmp_path / "sec.dapi-raster.png")
    code, res = run_json("plot", "panel", zoom, "--overview", ov, "--overview-box", "5000,5000,5100,5100",
                         "-o", str(tmp_path / "y"))
    assert code == 4 and "outside" in res["message"]


def test_same_scale_geometry(tmp_path, run_json):
    a = _map(tmp_path / "a.m.png", (80, 60), 0, (0, 0, 40, 30), 0.5)        # 40 x 30 µm
    b = _map(tmp_path / "b.m.png", (40, 30), 1, (0, 0, 40, 30), 1.0)        # 40 x 30 µm
    c = _map(tmp_path / "c.m.png", (100, 50), 2, (0, 0, 200, 100), 2.0)     # 200 x 100 µm (widest)
    code, res = run_json("plot", "panel", a, b, c, "--same-scale", "--ncol", "2", "--panel-mm", "40",
                         "-o", str(tmp_path / "s"))
    assert code == 0, res.get("message")
    r = res["result"]
    assert r["same_scale"] and r["mm_per_um"] == pytest.approx(0.2)
    mm = [m["panel_mm"] for m in r["images"]]
    assert mm[0] == pytest.approx([8, 6]) and mm[1] == pytest.approx([8, 6]) and mm[2] == pytest.approx([40, 20])
    assert [m["extent_um"] for m in r["images"]] == [[40, 30], [40, 30], [200, 100]]
    bare = tmp_path / "bare.png"
    Image.new("RGB", (20, 20)).save(bare)
    code, res = run_json("plot", "panel", a, str(bare), "--same-scale", "-o", str(tmp_path / "t"))
    assert code == 4 and "bare.png" in res["message"]


# ---------------------------------------------------------------- draw hex --heat

def test_heat_ramp():
    """Ported from carto-ops-custom tests/test_ms_vetting.py: 0 -> first stop, >= vmax -> last stop, monotone
    brightness."""
    c = D.heat_rgb([0.0, 0.3, 0.9, -1.0], 0.3)
    first = colmod.hex_to_rgb(D.HEAT_STOPS[0][1])
    last = colmod.hex_to_rgb(D.HEAT_STOPS[-1][1])
    assert np.allclose(c[0], first) and np.allclose(c[3], first)
    assert np.allclose(c[1], last) and np.allclose(c[2], last)
    lum = D.heat_rgb(np.linspace(0, 0.3, 50), 0.3).sum(-1)
    assert (np.diff(lum) >= -1e-9).all()


def test_heat_vmax_rule():
    a, b = np.linspace(0, 0.31, 101), np.linspace(0, 0.12, 101)
    v, q = D.heat_vmax({"a": a, "b": b})
    assert q["a"] == pytest.approx(np.quantile(a, 0.99)) and v == 0.35          # 0.3069 -> 0.35
    assert D.heat_vmax({"a": np.full(5, 0.2)})[0] == 0.2                          # exact multiple stays
    assert D.heat_vmax({"a": np.zeros(5), "b": np.zeros(0)}) == (0.05, {"a": 0.0, "b": None})


def _hex_multi(tmp_path):
    """A two-Sample Catalog whose t12-f3 has a hexagon PMTiles and a 0..100 x 0..50 µm bbox per Sample."""
    root = make_multi(tmp_path / "multi")
    for s, d in sample_folders(root).items():
        cat = yaml.safe_load((d / "catalog.yaml").read_text())
        cat["assets"]["factors"][0]["pmtiles"] = {"hex": "t12-f3.pmtiles"}
        (d / "catalog.yaml").write_text(yaml.safe_dump(cat))
        (d / "t12-f3.pmtiles").write_bytes(b"")
        (d / "metainfo.yaml").write_text(yaml.safe_dump({"size": {"xmin": 0, "ymin": 0, "xmax": 100, "ymax": 50}}))
    return root


def _hexes(top):
    """Hexagons on a 12 µm lattice over 0..100 x 0..50; factor 1's posterior rises left to right up to `top`."""
    rows = []
    for j, y in enumerate(np.arange(6, 50, 12 * math.sqrt(3) / 2)):
        for x in np.arange(6 + (j % 2) * 6, 100, 12):
            p1 = top * x / 100
            rows.append({"roi": "all", "x": float(x), "y": float(y), "topK": 0, "topP": 1 - p1, 0: 1 - p1,
                         1: p1, 2: 0.0})
    df = pd.DataFrame(rows)
    df.attrs.update({"model": "t12-f3", "source": "fake"})
    return df


def test_draw_hex_heat_two_samples(tmp_path, cache, run_json, monkeypatch):
    root = _hex_multi(tmp_path)
    tables = {"a": _hexes(0.62), "b": _hexes(0.2)}
    patch_loaders(monkeypatch, hexes=lambda ds, *a, **kw: tables[ds.sample].copy())
    out = tmp_path / "o" / "heat"
    code, res = run_json("draw", "hex", "-d", str(root), "--sample", "all", "--heat", "1", "--scale", "1",
                         "--scalebar", "20", "-o", str(out))
    assert code == 0, res.get("message")
    r = res["result"]
    want, _ = D.heat_vmax({s: t.loc[(t.x < 100) & (t.y < 50), 1].to_numpy() for s, t in tables.items()})
    assert r["heat"]["vmax"] == want and r["samples"] == ["a", "b"]
    assert set(r["heat"]["quantiles"]) == {"a", "b"}
    imgs = [res_["images"][0] for res_ in r["results"]]
    assert [Path(i["path"]).name for i in imgs] == ["heat.a.t12-f3-hex-heat-1.png", "heat.b.t12-f3-hex-heat-1.png"]
    assert all(i["vmax"] == want and i["frame"]["scale"] == 1 for i in imgs)
    side = json.loads(Path(imgs[0]["path"] + ".json").read_text())
    assert side["vmax"] == want and side["factor"] == 1 and side["um_per_px"] == 1
    a, b = rgb(imgs[0]["path"]), rgb(imgs[1]["path"])
    # every hexagon opaque: the leftmost hexagons (posterior ~0.04) are drawn, not faded to the background
    assert a[6, 6].tolist() != [0, 0, 0] and b[6, 6].tolist() != [0, 0, 0]
    # the same posterior has the same colour in both Samples (one vmax); a's right edge saturates, b's does not
    col = lambda p: np.rint(D.heat_rgb([p], want)[0]).astype(int).tolist()   # noqa: E731
    assert a[6, 6].tolist() == col(tables["a"].iloc[0][1]) and b[6, 6].tolist() == col(tables["b"].iloc[0][1])
    last = tables["a"][(tables["a"].x == 90) & (tables["a"].y == 6)].iloc[0]
    assert a[6, 90].tolist() == col(last[1]) and b[6, 90].sum() < a[6, 90].sum()
    assert a[49, 99].tolist() == [0, 0, 0]                   # beyond the last hexagon's radius: background
    cap = Path(r["heat"]["caption"]).read_text()
    assert "CartoScope" in cap and "fades" in cap and f"{want:g}" in cap
    assert Path(r["heat"]["colorbar"]).exists()
    # a fixed --vmax is used as given; --heat with --soft is refused; --vmax needs --heat
    code, res = run_json("draw", "hex", "-d", str(root), "--sample", "a", "--heat", "1", "--vmax", "0.5",
                         "--scale", "1", "-o", str(tmp_path / "f"))
    assert code == 0 and res["result"]["heat"]["vmax"] == 0.5 and res["result"]["images"][0]["vmax"] == 0.5
    code, res = run_json("draw", "hex", "-d", str(root), "--sample", "a", "--heat", "1", "--soft", "-o",
                         str(tmp_path / "g"))
    assert code == 4
    code, res = run_json("draw", "hex", "-d", str(root), "--sample", "a", "--vmax", "0.5", "-o", str(tmp_path / "h"))
    assert code == 4 and "--heat" in res["message"]
    code, res = run_json("draw", "hex", "-d", str(root), "--sample", "a", "--heat", "7", "-o", str(tmp_path / "i"))
    assert code == 4 and "0..2" in res["message"]


# ---------------------------------------------------------------- draw --rigid

def test_rigid_argument_mapping():
    assert A.rigid_to_orient(A.Rigid(True, 90, 5, 6)) == {"orient": "yup", "rotate_deg": 90.0}
    assert A.rigid_to_orient(A.Rigid(False, 30.5)) == {"orient": "raw", "rotate_deg": 30.5}
    from cartoagent.cli import build_parser
    a = build_parser().parse_args(["draw", "factors", "-d", "x", "--rigid", "r.json", "-o", "o"])
    assert a.rigid == "r.json"


@pytest.mark.parametrize("mirror,angle,tol", [(True, 90, 0), (False, 180, 0), (False, 30, 1), (True, 247, 1)])
def test_rigid_to_fixed_places_points(tmp_path, mirror, angle, tol):
    """Marked pixels of a moving-frame image land on the fixed-frame pixel of rigid.apply(point)."""
    rig = A.Rigid(mirror, angle, 500, -20)
    fixed_box = rig.apply([0, 40, 0, 40], [0, 0, 30, 30])
    fx = D.make_frame((min(fixed_box[0]), min(fixed_box[1]), max(fixed_box[0]), max(fixed_box[1])), 1.0)
    mf = D.make_frame(A.moving_bounds(rig, fx.bounds, pad=2), 1.0)
    pts = {(10.5, 5.5): (255, 0, 0), (30.5, 20.5): (0, 255, 0), (3.5, 25.5): (0, 0, 255)}
    a = np.zeros((mf.height, mf.width, 3), "uint8")
    for (x, y), c in pts.items():
        a[int((y - mf.ymin) // 1), int((x - mf.xmin) // 1)] = c
    png = tmp_path / "m.png"
    Image.fromarray(a).save(png)
    rec = D.rigid_to_fixed(png, mf, fx, rig)
    assert rec["draw_args"] == A.rigid_to_orient(rig)
    out = rgb(png)
    assert out.shape[:2] == (fx.height, fx.width)
    for (x, y), c in pts.items():
        X, Y = rig.apply(x, y)
        col, row = int((X - fx.xmin) // 1), int((Y - fx.ymin) // 1)
        win = out[max(0, row - tol):row + tol + 1, max(0, col - tol):col + tol + 1].reshape(-1, 3)
        assert any(tuple(p) == c for p in win), (x, y, c)


def test_draw_rigid_matches_fixed_draw(tmp_path, cache, run_json, monkeypatch):
    """A moving-Sample map drawn with --rigid equals the map of the same molecules moved into the fixed frame."""
    cat = make_single(tmp_path / "cat")
    rig = A.Rigid(False, 180, 200, 100)                       # fixed = (200 - x, 100 - y)
    rfile = tmp_path / "p1.rigid.json"
    rfile.write_text(json.dumps({"rigid": rig.to_dict()}))
    mol = fake_molecules(n=4000, layers={"t12-f3": 3}, bbox=(0.2, 0.2, 99.8, 49.8), seed=3)
    moved = mol.copy()
    moved["x"], moved["y"] = rig.apply(mol["x"].to_numpy(), mol["y"].to_numpy())
    moved.attrs = dict(mol.attrs)
    common = ["draw", "molecules", "-d", str(cat), "-l", "t12-f3", "--bbox", "100", "50", "200", "100",
              "--scale", "1", "--jitter", "0"]
    patch_loaders(monkeypatch, molecules=mol)
    code, res = run_json(*common, "--rigid", str(rfile), "-o", str(tmp_path / "mv"))
    assert code == 0, res.get("message")
    img = res["result"]["images"][0]
    assert img["rigid"]["draw_args"] == {"orient": "raw", "rotate_deg": 180.0}
    assert img["frame"]["bounds"] == [100, 50, 200, 100] and img["rigid"]["residual_px"] == [0, 0]
    side = json.loads(Path(img["path"] + ".json").read_text())
    assert side["bounds"] == [100, 50, 200, 100] and side["rigid"]["draw_args"]["rotate_deg"] == 180
    patch_loaders(monkeypatch, molecules=moved)
    code, ref = run_json(*common, "-o", str(tmp_path / "fx"))
    assert code == 0
    a, b = rgb(img["path"]), rgb(ref["result"]["images"][0]["path"])
    assert a.shape == b.shape == (50, 100, 3) and (a == b).all() and a.any()


# ---------------------------------------------------------------- raster register

def _density(seed=1, shape=(260, 320)):
    rng = np.random.default_rng(seed)
    d = np.zeros(shape)
    for _ in range(500):
        d[rng.integers(0, shape[0]), rng.integers(0, shape[1])] += rng.integers(5, 40)
    return ndimage.gaussian_filter(d, 1.5)


@pytest.mark.parametrize("shift", [(3, -2), (2.4, -1.3), (-1.6, 0.7)])
def test_register_recovers_known_shift(shift):
    """A density image shifted by a known (dx, dy) in pixels is recovered within 0.5 px (here 2 µm/px)."""
    dens = _density()
    img = ndimage.shift(dens, (shift[1], shift[0]), order=1)        # rows = y, cols = x
    img = img / img.max() * 255
    rows, fit = R.register_offsets(dens, img, (1000.0, 2000.0), 2.0, window_um=160, search_um=24, smooth_um=3)
    used = rows[rows["used"]]
    assert fit["n_used"] == len(used) >= 6 and fit["model"] == "linear"
    assert (np.abs(used["dx_um"] / 2.0 - shift[0]) < 0.5).all() and (np.abs(used["dy_um"] / 2.0 - shift[1]) < 0.5).all()
    assert abs(fit["dx"]["a"] + fit["dx"]["b_x"] * 1300 + fit["dx"]["c_y"] * 2250 - 2 * shift[0]) < 1.0
    assert fit["affine"][0][0] == pytest.approx(1 + fit["dx"]["b_x"])
    assert ("warning" in fit) == (math.hypot(*shift) * 2 > R.REGISTER_WARN_UM)


def test_register_hne_inverted_and_flat():
    dens = _density(seed=2)
    img = 255 - ndimage.shift(dens, (0, 1), order=1) / dens.max() * 200      # H&E: dark where transcripts are
    rows, fit = R.register_offsets(dens, img, (0, 0), 1.0, window_um=80, search_um=10, invert=True, smooth_um=2)
    assert fit["median_dx_um"] == pytest.approx(1, abs=0.5) and fit["median_dy_um"] == pytest.approx(0, abs=0.5)
    assert "warning" not in fit
    rows, fit = R.register_offsets(np.zeros((100, 100)), np.ones((100, 100)), (0, 0), 1.0, window_um=40, search_um=5)
    assert fit["model"] == "none" and fit["n_used"] == 0 and "not measured" in fit["warning"]
    with pytest.raises(Exception, match="smaller than one --window"):
        R.register_offsets(np.zeros((50, 50)), np.zeros((50, 50)), (0, 0), 1.0, window_um=60, search_um=5)


def test_raster_register_cli(tmp_path, cache, run_json, monkeypatch):
    cat = make_single(tmp_path / "cat")                          # bbox 0..100 x 0..50, a dapi basemap
    rng = np.random.default_rng(4)
    centres = rng.uniform((2, 2), (98, 48), (120, 2))
    xy = np.concatenate([c + rng.normal(0, 1.2, (60, 2)) for c in centres])
    mol = fake_molecules(n=len(xy), layers=[], cell_id=50, seed=4)
    mol["x"], mol["y"] = xy[:, 0], xy[:, 1]
    patch_loaders(monkeypatch, molecules=mol)
    shift = (2, 1)                                               # image = transcripts + (2, 1) px at 1 µm/px

    def fake_resample(ref, bounds, size, out_png, **kw):
        origin = (bounds[0], bounds[1])
        d, _ = RC.molecule_density(mol, origin, (size[1], size[0]), 1.0, "all")
        im = ndimage.shift(ndimage.gaussian_filter(d, 1.0), (shift[1], shift[0]), order=1)
        Image.fromarray(np.clip(im / im.max() * 255, 0, 255).astype("uint8")).save(out_png)
        return {"zoom": 18, "um_per_px": 1.0}
    monkeypatch.setattr(RC.rastmod, "raster_resample", fake_resample)
    out = tmp_path / "reg" / "box"
    code, res = run_json("raster", "register", str(cat), "--raster", "dapi", "--window", "40", "--search", "8",
                         "--molecules", "all", "--smooth", "1", "-o", str(out))
    assert code == 0, res.get("message")
    fit = res["result"]["fit"]
    assert fit["n_used"] >= 2 and fit["median_dx_um"] == pytest.approx(2, abs=0.5)
    assert fit["median_dy_um"] == pytest.approx(1, abs=0.5)
    assert fit["median_abs_offset_um"] > R.REGISTER_WARN_UM and "exceeds" in res["result"]["warning"]
    t = pd.read_csv(f"{out}.register.tsv", sep="\t")
    assert list(t.columns) == R.REGISTER_COLUMNS and len(t) == fit["n_windows"]
    doc = json.loads(Path(f"{out}.register.json").read_text())
    assert doc["fit"]["affine"] and doc["molecules"] == "all" and doc["inverted"] is False
    for p in (f"{out}.register.overlay.png", f"{out}.register.dapi.png", f"{out}.register.provenance.json"):
        assert Path(p).exists()
    # in-cell molecules by default (the fake table carries cell ids)
    code, res = run_json("raster", "register", str(cat), "--raster", "dapi", "--window", "40", "--search", "8",
                         "-o", str(tmp_path / "reg2"))
    assert code == 0 and res["result"]["molecules"] == "in-cell"
    code, res = run_json("raster", "register", str(cat), "--raster", "nope", "-o", str(tmp_path / "reg3"))
    assert code == 4 and "dapi" in res["message"]
