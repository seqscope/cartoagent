"""Rigid alignment (cartoagent/align.py) and `cartoagent align search|apply`, offline on synthetic data.

Library tests are ported from the earlier analysis code. The command tests build two local Catalogs whose
whole-Sample molecule Extracts are pre-placed in the extract cache (no punkst run): the moving Sample is the fixed
one seen through a known rigid transform (mirrored, rotated 37 degrees, shifted).
"""

import json

import numpy as np
import pandas as pd
import pytest
import yaml

from cartoagent import align as A, molecules as M, tools
from cartoagent.align import Rigid, dice, rotate_stack, search_rigid, warp_to_fixed
from cartoagent.orient import Orient


def _blobs(H=60, W=50, seed=0):
    """Three channels of smooth asymmetric blobs (no rotational or mirror symmetry)."""
    from scipy.ndimage import gaussian_filter
    rng = np.random.default_rng(seed)
    st = np.zeros((3, H, W))
    for c in range(3):
        for _ in range(4):
            st[c, rng.integers(5, H - 5), rng.integers(5, W - 5)] = 1.0
        st[c] = gaussian_filter(st[c], 2.5)
    st[0, 5:20, 5:12] += 0.05          # an L-shaped tissue edge breaks symmetry
    st[0, 5:9, 5:30] += 0.05
    return st


def _inv_params(r):
    """Rigid parameters of the inverse map (fixed -> moving) for a scale-1 rigid."""
    M_ = np.linalg.inv(r.matrix())
    # inverse of R F is F R^-1 = R(a') F with a' = a when mirrored, -a otherwise
    a = r.angle_deg if r.mirror else -r.angle_deg
    inv = Rigid(r.mirror, a, M_[0, 2], M_[1, 2])
    assert np.allclose(inv.matrix(), M_)
    return inv.mirror, inv.angle_deg, inv.tx, inv.ty


# ---------------------------------------------------------------- library (ported)

def test_rigid_inverse_and_orient_convention():
    r = Rigid(True, 30, 100, -50)
    x, y = np.array([0.0, 10, 3]), np.array([0.0, 5, -7])
    bx, by = r.invert(*r.apply(x, y))
    assert np.allclose(bx, x) and np.allclose(by, y)
    # same linear map as cartoagent draw --orient yup --rotate-deg 30 (flip, then clockwise rotation)
    spec, deg = r.orient_args()
    assert np.allclose(Orient.parse(spec, deg).linear(), r.linear())
    assert np.allclose(Orient.parse("raw", 90).linear(), Rigid(False, 90).linear())


def test_rigid_to_orient_matches_orient():
    for mirror, angle in ((False, 0), (True, 37), (False, 270), (True, 200.5)):
        r = Rigid(mirror, angle, 5, 6)
        d = A.rigid_to_orient(r)
        assert set(d) == {"orient", "rotate_deg"}
        assert np.allclose(Orient.parse(d["orient"], d["rotate_deg"]).linear(), r.linear())
        assert A.rigid_to_orient(r.to_dict()) == d
        assert A.rigid_to_orient({"rigid": r.to_dict()}) == d


def test_moving_bounds_cover_the_fixed_box():
    r = Rigid(True, 37, 100, -40)
    box = (0.0, 0.0, 200.0, 100.0)
    mb = A.moving_bounds(r, box)
    xs, ys = np.meshgrid(np.linspace(0, 200, 5), np.linspace(0, 100, 5))
    mx, my = r.invert(xs.ravel(), ys.ravel())
    assert (mx >= mb[0] - 1e-9).all() and (mx <= mb[2] + 1e-9).all()
    assert (my >= mb[1] - 1e-9).all() and (my <= mb[3] + 1e-9).all()


def test_rotate_stack_quarter_turn_is_permutation():
    st = _blobs()
    out, q0 = rotate_stack(st, (0.0, 0.0), 1.0, False, 90, order=0)
    # clockwise quarter turn on screen (y down) = np.rot90(k=-1)
    assert out.shape == (3, 50, 60)
    assert np.allclose(out, np.rot90(st, k=-1, axes=(1, 2)))


def test_search_recovers_known_transform():
    mirror, angle = True, 37            # mirror and angle are checked together
    p = 4.0
    fixed = _blobs(80, 70, seed=1)
    truth = Rigid(mirror, angle, 0, 0)
    # make the moving image: fixed content seen through truth^-1, on its own frame offset by (1000, 2000) µm
    mo = (1000.0, 2000.0)
    # choose t so that the moving frame's centre lands on the fixed frame's centre (plus a shift)
    cx, cy = mo[0] + 35 * p, mo[1] + 40 * p
    fx, fy = truth.apply(cx, cy)
    truth = Rigid(mirror, angle, 35 * p - fx + 6.0, 40 * p - fy - 10.0)
    moving = warp_to_fixed(fixed, (0.0, 0.0), Rigid(*_inv_params(truth)), (80, 70), mo, p)
    best, score, rows = search_rigid(fixed, (0.0, 0.0), moving, mo, p, angles=range(0, 360, 1))
    assert best.mirror == mirror
    assert abs(((best.angle_deg - angle) + 180) % 360 - 180) <= 1
    # a moving point maps to within 1 px of where the truth maps it
    bx, by = best.apply(cx, cy)
    tx, ty = truth.apply(cx, cy)
    assert np.hypot(bx - tx, by - ty) < 1.0 * p
    assert score > 0.6           # rotated frames cut off corners of the content
    assert len(rows) == 720


def test_geom_and_dice():
    from shapely.geometry import box
    r = Rigid(True, 90, 10, 20)
    g = box(0, 0, 10, 5)
    back = r.apply_geom(r.apply_geom(g), inverse=True)
    assert back.symmetric_difference(g).area < 1e-9
    assert dice(np.ones((2, 2)), np.ones((2, 2))) == 1.0


# ---------------------------------------------------------------- parsing and density helpers

def test_parsers():
    assert A.parse_angles("0:360:1")[:3] == [0.0, 1.0, 2.0] and len(A.parse_angles("0:360:1")) == 360
    assert A.parse_angles("0,90,180") == [0.0, 90.0, 180.0]
    assert A.parse_angles("10:12:0.5") == [10.0, 10.5, 11.0, 11.5]
    assert A.mirrors_for("auto") == (False, True) and A.mirrors_for("yes") == (True,)
    assert A.parse_sample_ref("vhd:p1") == ("vhd", "p1")
    assert A.parse_sample_ref("vhd") == ("vhd", None)
    assert A.parse_sample_ref("s3://bucket/x/catalog.yaml") == ("s3://bucket/x/catalog.yaml", None)
    assert A.parse_sample_ref("https://h/x:igan") == ("https://h/x", "igan")
    with pytest.raises(Exception):
        A.parse_angles("10:5:1")


def test_sums_and_channels():
    origin, shape = A.base_grid((3.0, 5.0, 61.0, 29.0), 4.0, 8.0)
    assert origin == (0.0, 0.0) and shape[0] % 2 == 0 and shape[1] % 2 == 0
    x = np.array([1.0, 1.5, 20.0, 20.0, 50.0])
    y = np.array([1.0, 1.0, 10.0, 10.0, 20.0])
    K = np.array([[0, 1, -1], [1, -1, -1], [2, -1, -1], [0, -1, -1], [1, 0, -1]])
    P = np.array([[0.6, 0.4, 0], [1, 0, 0], [1, 0, 0], [1, 0, 0], [0.5, 0.5, 0]])
    lut = np.array([0, 1, 2])     # label 2 -> group index 2 = not a channel (only 2 groups)
    s = A.sums_from_points(x, y, np.ones(5), K, P, lut, 2, origin, 4.0, shape, ["a", "b"])
    assert s.total.sum() == 5 and np.isclose(s.labelled.sum(), 5.0)
    assert np.isclose(s.groups[0].sum(), 0.6 + 1 + 0.5) and np.isclose(s.groups[1].sum(), 0.4 + 1 + 0.5)
    st, o = A.channels(s, 2, 0, 0.1, [A.TISSUE, "a", "b"])
    assert st.shape == (3, shape[0] // 2, shape[1] // 2)
    assert np.allclose((st[1] + st[2])[st[0] > 0][[0]], 1.0)   # first tissue pixel: all mass in a or b


# ---------------------------------------------------------------- commands on synthetic Catalogs

TRUTH = Rigid(True, 37, 1800.0, 300.0)      # moving µm -> fixed µm


def _tissue(n, rng):
    """Asymmetric tissue in 0..2000 x 0..1400 µm: an L-shaped body, a side lobe and three label domains."""
    pts = []
    while sum(len(p) for p in pts) < n:
        x, y = rng.uniform(0, 2000, n), rng.uniform(0, 1400, n)
        body = ((x > 200) & (x < 1700) & (y > 200) & (y < 700)) | ((x > 200) & (x < 700) & (y >= 700) & (y < 1250))
        lobe = np.hypot(x - 1450, y - 1000) < 220
        keep = body | lobe
        pts.append(np.c_[x[keep], y[keep]])
    xy = np.concatenate(pts)[:n]
    x, y = xy[:, 0], xy[:, 1]
    k = np.zeros(n, dtype=int)                                  # 0: stroma
    k[(x < 700) & (y > 800)] = 1                                # 1: epithelium in the L's foot
    k[np.hypot(x - 1450, y - 1000) < 220] = 2                   # 2: immune lobe
    k[(x > 1200) & (x < 1600) & (y < 450)] = 3                  # 3: muscle band
    return x, y, k


def _molecules(x, y, k, decode):
    n = len(x)
    return pd.DataFrame({"#x": np.round(x, 3), "y": np.round(y, 3), "gene": "G" + pd.Series(k).astype(str),
                         "count": 1, "cell_id": "UNASSIGNED",
                         f"{decode}_K1": k, f"{decode}_P1": 0.9, f"{decode}_K2": (k + 1) % 4,
                         f"{decode}_P2": 0.1, f"{decode}_K3": -1, f"{decode}_P3": 0.0,
                         })[: n]


def _catalog(root, name, model, bounds):
    d = root / name
    d.mkdir()
    cat = {"id": name, "assets": {"sge": {"all": "genes_all.pmtiles"},
                                  "factors": [{"id": model, "decode_id": f"{model}-pixel"}]}}
    (d / "catalog.yaml").write_text(yaml.safe_dump(cat, sort_keys=False))
    b = dict(zip(("xmin", "ymin", "xmax", "ymax"), [float(v) for v in bounds]))
    (d / "metainfo.yaml").write_text(yaml.safe_dump({"size": b}))
    (d / "genes_all.pmtiles").write_bytes(b"")
    return d


def _place(ds, df, cache_dir):
    (whole,) = M.regions()
    d = cache_dir / "extracts" / M.dataset_key(ds) / M.safe_name(ds.sample) / whole.key
    d.mkdir(parents=True, exist_ok=True)
    df.to_csv(d / "genes_all.tsv", sep="\t", index=False)
    (d / "genes_all.index").write_bytes(b"")


@pytest.fixture
def pair(tmp_path, monkeypatch):
    """Local Catalogs 'fix' (model t12-f4) and 'mov' (model t12-f5, a different platform's labels): mov's
    molecules are fix's seen through TRUTH^-1. Plus a groups file mapping both layers to shared groups."""
    from cartoagent.dataset import open_dataset
    cache = tmp_path / "cache"
    monkeypatch.setenv("CARTOAGENT_CACHE", str(cache))
    tools.configure()
    rng = np.random.default_rng(3)
    x, y, k = _tissue(60000, rng)
    fdir = _catalog(tmp_path, "fix", "t12-f4", (0, 0, 2000, 1400))
    _place(open_dataset(str(fdir)), _molecules(x, y, k, "t12-f4-pixel"), cache)
    x2, y2, k2 = _tissue(60000, np.random.default_rng(4))   # an independent draw of the same tissue
    mx, my = TRUTH.invert(x2, y2)
    k2 = np.array([0, 4, 2, 1])[k2]                          # moving platform numbers its labels differently
    mdir = _catalog(tmp_path, "mov", "t12-f5", (mx.min(), my.min(), mx.max(), my.max()))
    _place(open_dataset(str(mdir)), _molecules(mx, my, k2, "t12-f5-pixel"), cache)
    groups = tmp_path / "shared.groups.tsv"
    groups.write_text("group\tcolor\torder\tbackground\n"
                      "Epithelium\t#ff0000\t1\tfalse\nImmune\t#00ff00\t2\tfalse\nMuscle\t#0000ff\t3\tfalse\n"
                      "Other\t#bdbdbd\t9\ttrue\n\n"
                      "layer\tlabel\tgroup\n"
                      "t12-f4\t1\tEpithelium\nt12-f4\t2\tImmune\nt12-f4\t3\tMuscle\nt12-f4\t*\tOther\n"
                      "t12-f5\t4\tEpithelium\nt12-f5\t2\tImmune\nt12-f5\t1\tMuscle\nt12-f5\t*\tOther\n")
    return {"fixed": str(fdir), "moving": str(mdir), "groups": str(groups)}


@pytest.fixture
def ca(run_json):
    return lambda *a: run_json(*map(str, a))


def _check_truth(rig, tol_px):
    assert rig.mirror is True
    assert abs(((rig.angle_deg - 37) + 180) % 360 - 180) <= 1.0
    for px, py in ((300.0, 300.0), (1500.0, 1000.0), (500.0, 1100.0)):
        mx, my = TRUTH.invert(px, py)
        bx, by = rig.apply(mx, my)
        assert np.hypot(bx - px, by - py) <= tol_px, (rig, px, py, bx, by)


def test_align_search_with_groups(ca, pair, tmp_path):
    out = tmp_path / "res" / "p1"
    code, p = ca("align", "search", "--fixed", pair["fixed"], "--moving", pair["moving"], "-l", "t12-f4",
                 "--moving-layer", "t12-f5", "--groups", pair["groups"], "--um-per-px", 32, "--refine", 16,
                 "--angles", "20:60:1", "-o", out)
    assert code == 0, p.get("message")
    r = p["result"]
    assert r["channels"] == ["tissue", "Epithelium", "Immune", "Muscle"]
    rig, doc = A.load_rigid(f"{out}.rigid.json")
    _check_truth(rig, 16.0)                     # within 1 refine pixel
    assert doc["draw"] == A.rigid_to_orient(rig) and doc["draw"]["orient"] == "yup"
    assert doc["fixed"]["dataset"] == "fix" and doc["moving"]["dataset"] == "mov"
    assert doc["fixed"]["grid"]["um_per_px"] == 16.0 and len(doc["moving"]["bounds"]) == 4
    assert doc["diagnostics"]["tissue_dice"] > 0.8
    assert doc["diagnostics"]["margin_other_mirror"] > 0
    assert doc["diagnostics"]["scale_check"]["applied"] is False
    cand = pd.read_csv(f"{out}.candidates.tsv", sep="\t")
    assert set(cand["stage"]) == {"search", "refine", "scale"}
    assert (cand["stage"] == "search").sum() == 2 * 40          # both mirrors, angles 20 to 59
    for suffix in (".score.png", ".overlay.png", ".overlay.png.json", ".align.provenance.json"):
        assert (tmp_path / "res" / f"p1{suffix}").exists(), suffix


def test_align_search_tissue_only_warns(ca, pair, tmp_path):
    out = tmp_path / "t"
    code, p = ca("align", "search", "--fixed", pair["fixed"], "--moving", pair["moving"], "--um-per-px", 32,
                 "--refine", 0, "--mirror", "yes", "--angles", "20:60:1", "--no-scale-check", "-o", out)
    assert code == 0, p.get("message")
    assert p["result"]["channels"] == ["tissue"]
    assert any("no --groups" in w for w in p["warnings"])
    rig, _ = A.load_rigid(f"{out}.rigid.json")
    _check_truth(rig, 32.0)


def test_align_search_errors(ca, pair, tmp_path):
    code, p = ca("align", "search", "--fixed", pair["fixed"], "--moving", pair["moving"], "--groups",
                 pair["groups"], "-o", tmp_path / "x")
    assert code == 4 and "--layer" in p["message"]
    code, p = ca("align", "search", "--fixed", pair["fixed"], "--moving", pair["moving"], "-l", "t12-f4",
                 "--moving-layer", "t12-f5", "--groups", pair["groups"], "--channels", "tissue,Nope",
                 "-o", tmp_path / "x")
    assert code == 4 and "Nope" in p["message"]
    code, p = ca("align", "search", "--fixed", pair["fixed"], "--moving", pair["moving"], "--um-per-px", 20,
                 "--refine", 8, "-o", tmp_path / "x")
    assert code == 4 and "multiple" in p["message"]


def test_align_apply_round_trip(ca, tmp_path):
    from shapely.geometry import box

    from cartoagent import roi as roimod
    rig = TRUTH
    doc = {"rigid": rig.to_dict(), "fixed": {"catalog_id": "fix"}, "moving": {"catalog_id": "mov"}}
    rp = tmp_path / "a.rigid.json"
    rp.write_text(json.dumps(doc))
    src = roimod.write_roi(tmp_path / "region.geojson", box(100, 200, 400, 350), "region", catalog_id="mov")
    code, p = ca("align", "apply", rp, "--roi", src, "-o", tmp_path / "region.moved.geojson")
    assert code == 0, p.get("message")
    moved = roimod.load_roi(tmp_path / "region.moved.geojson")
    want = rig.apply_geom(box(100, 200, 400, 350))
    assert moved.geom.symmetric_difference(want).area < 1e-3 * want.area
    assert json.loads((tmp_path / "region.moved.geojson").read_text())["catalogId"] == "fix"
    code, p = ca("align", "apply", rp, "--roi", tmp_path / "region.moved.geojson", "--inverse",
                 "-o", tmp_path / "region.back.geojson")
    assert code == 0, p.get("message")
    back = roimod.load_roi(tmp_path / "region.back.geojson")
    assert back.geom.symmetric_difference(box(100, 200, 400, 350)).area < 1e-3 * 300 * 150
    assert json.loads((tmp_path / "region.back.geojson").read_text())["catalogId"] == "mov"


def test_align_apply_several_rois(ca, tmp_path):
    from shapely.geometry import box

    from cartoagent import roi as roimod
    from cartoagent.roi import Roi
    rp = tmp_path / "a.rigid.json"
    rp.write_text(json.dumps({"rigid": Rigid(False, 90, 10, 0).to_dict()}))
    src = roimod.write_roi_collection(tmp_path / "two.geojson", [Roi("a", box(0, 0, 10, 10)),
                                                                 Roi("b", box(20, 0, 30, 10))])
    code, p = ca("align", "apply", rp, "--roi", src, "-o", tmp_path / "two.moved.geojson")
    assert code == 0, p.get("message")
    got = {r.name: r for r in roimod.load_rois(tmp_path / "two.moved.geojson")}
    assert set(got) == {"a", "b"}
    assert np.allclose(got["b"].geom.bounds, (0, 20, 10, 30))   # (x, y) -> (-y + 10, x)


def test_align_apply_bad_rigid(ca, tmp_path):
    (tmp_path / "bad.json").write_text("{}")
    code, p = ca("align", "apply", tmp_path / "bad.json", "--roi", tmp_path / "none.geojson", "-o", tmp_path / "o")
    assert code == 4
