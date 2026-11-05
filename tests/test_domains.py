"""cartoagent.domains and `cartoagent domains partition|tree|compose|subfloor`, offline.

Ported from carto-ops tests/test_domains.py (11 tests; the catalogs_alpha.json registry is replaced by a toy local
Catalog and a patched molecules.load_hexes) and tests/test_a2.py (minus the upload payload checks), plus: the --json
contract, the GeoJSON read back through cartoagent.roi, exit 4 when a tuned value is missing, and the sub-floor sweep
ranking a synthetic 150-hexagon domain under a 200-hexagon floor first for its factor. Synthetic lattices only: no
network, no external tools.
"""

import gzip
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from shapely.geometry import Point, Polygon

from cartoagent import domains as dm, hexgrid, roi as roimod
from helpers.catalogs import make_single
from helpers.frames import patch_loaders

PITCH = 18.0


def grid(nx, ny, pitch=PITCH):
    xs, ys = np.meshgrid(np.arange(nx) * pitch, np.arange(ny) * pitch)
    return np.column_stack([xs.ravel(), ys.ravel()]).astype(np.float64)


def hex_lattice(nx, ny, pitch=PITCH):
    """Pointy-top hexagon centres (rows pitch*sqrt(3)/2 apart, odd rows shifted pitch/2)."""
    r, c = np.meshgrid(np.arange(ny), np.arange(nx), indexing="ij")
    x = c * pitch + (r % 2) * pitch / 2.0
    y = r * pitch * np.sqrt(3) / 2.0
    return np.column_stack([x.ravel(), y.ravel()]).astype(np.float64)


def hex_frame(xy, P, roi="all", model="t12-f3", extra=None):
    """A load_hexes frame: roi x y topK topP 0..K-1."""
    P = np.asarray(P, float)
    df = pd.DataFrame({"roi": roi, "x": xy[:, 0], "y": xy[:, 1], "topK": P.argmax(1).astype(int),
                       "topP": P.max(1)})
    for k in range(P.shape[1]):
        df[k] = P[:, k]
    for k, v in (extra or {}).items():
        df[k] = v
    df.attrs.update({"model": model, "source": "fake"})
    return df


def two_halves(nx=30, ny=14, blob=None):
    """Left half factor 0, right half factor 1 (K = 3); `blob` (cx, cy, r) in µm: factor 2 inside that disc."""
    xy = hex_lattice(nx, ny)
    left = xy[:, 0] < nx * PITCH / 2
    P = np.where(left[:, None], [0.8, 0.15, 0.05], [0.3, 0.65, 0.05])
    if blob is not None:
        cx, cy, r = blob
        inb = np.hypot(xy[:, 0] - cx, xy[:, 1] - cy) <= r
        P[inb] = [0.1, 0.1, 0.8]
    return xy, P


@pytest.fixture
def toy(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    cat = make_single(tmp_path / "toy")
    out = tmp_path / "out"
    out.mkdir()
    return {"cat": str(cat), "out": out, "tmp": tmp_path}


GATES = ["--smooth", "1", "--min-hex", "20", "--alpha", "90", "--link-factor", "1.6", "--cos-cut", "0.9"]


def partition(run_json, toy, monkeypatch, df, name="part", extra=(), gates=GATES):
    calls = patch_loaders(monkeypatch, hexes=df)
    prefix = toy["out"] / name
    code, p = run_json("domains", "partition", toy["cat"], "-m", "t12-f3", *gates, *extra, "-o", str(prefix))
    return code, p, prefix, calls


# ======================================================================== library (ported test_domains.py)

def test_hex_arrays():
    """Port of test_load_hex_table: factor columns map back to ids; a rounding tie resolves to topK; a topK
    inconsistent with the posteriors is refused (exit 4)."""
    df = pd.DataFrame({"x": [5.0, 6.0], "y": [6.0, 7.0], "topK": [1, 10], "topP": [0.7, 0.7],
                       0: [0.1, 0.2], 1: [0.7, 0.1], 10: [0.2, 0.7]})
    xy, P, fids, lab = dm.hex_arrays(df)
    assert xy.shape == (2, 2) and P.shape == (2, 3)
    assert list(fids) == [0, 1, 10]
    assert fids[lab].tolist() == [1, 10]
    tie = pd.DataFrame({"x": [5.0], "y": [6.0], "topK": [10], "topP": [0.7], 0: [0.1], 1: [0.7], 10: [0.7]})
    assert dm.hex_arrays(tie)[2][dm.hex_arrays(tie)[3]].tolist() == [10], "tie must resolve to topK"
    bad = df.copy()
    bad.loc[1, "topK"] = 1
    with pytest.raises(dm.DomainsError, match="misparse"):
        dm.hex_arrays(bad)
    assert dm.DomainsError.exit_code == 4


def test_smooth_and_domains():
    xy = grid(40, 20)
    lab = np.where(xy[:, 0] < 20 * PITCH, 0, 1).astype(np.int32)
    rng = np.random.default_rng(7)
    noise = rng.choice(len(lab), 30, replace=False)
    lab_noisy = lab.copy()
    lab_noisy[noise] = 1 - lab_noisy[noise]
    tree, nbr = dm.knn(xy)
    assert abs(dm.median_pitch(xy, tree) - PITCH) < 1e-6
    sm = dm.smooth_majority(lab_noisy, nbr, 3, nlab=2)
    assert (sm != lab).mean() < 0.02, "salt-and-pepper survived smoothing"
    dom, n = dm.connected_domains(sm, xy, tree, min_size=50, link_factor=1.6)
    assert n == 2, f"expected 2 domains, got {n}"
    assert (dom >= 0).mean() > 0.98
    lab_fleck = lab.copy()
    lab_fleck[:5] = 9
    dom2, n2 = dm.connected_domains(lab_fleck, xy, tree, min_size=50, link_factor=1.6)
    assert n2 == 2 and (dom2[:5] == -1).all()
    met = dm.partition_metrics(sm, dom, nbr)
    assert met["n_domains"] == 2 and 0 < met["boundary_density"] < 0.1
    comp, sizes = dm.components(lab_fleck, xy, tree, 1.6)
    assert list(sizes) == sorted(sizes, reverse=True) and (comp[:5] == comp[0]).all() and sizes[comp[0]] == 5


def test_alpha_shape_concave():
    xy = grid(30, 30)
    mouth = (xy[:, 0] > 15 * PITCH) & (xy[:, 1] > 10 * PITCH) & (xy[:, 1] < 20 * PITCH)
    rings = dm.alpha_shape_polys(xy[~mouth], alpha=90.0)
    assert rings, "no rings returned"
    for r in rings:
        assert r[0] == r[-1], "ring not closed"
    outer = Polygon(max(rings, key=len))
    assert outer.contains(Point(5 * PITCH, 15 * PITCH))
    assert not outer.contains(Point(25 * PITCH, 15 * PITCH)), "concavity lost: alpha shape became the convex hull"
    assert dm.alpha_shape_polys(np.column_stack([np.arange(10.0), np.zeros(10)]), 90.0) == []   # flat: no ring


def _three_domains():
    xy = grid(40, 10)
    third = 40 * PITCH / 3
    lab = np.where(xy[:, 0] < third, 0, np.where(xy[:, 0] < 2 * third, 1, 2)).astype(np.int32)
    tree, _ = dm.knn(xy)
    dom, n = dm.connected_domains(lab, xy, tree, min_size=20, link_factor=1.6)
    return xy, lab, dom, n


def test_upgma_and_geojson(tmp_path):
    xy, lab, dom, n = _three_domains()
    assert n == 3
    P = np.zeros((len(xy), 4), np.float32)
    P[lab < 2, 0] = 0.9
    P[lab < 2, 1] = 0.1
    P[lab == 2, 2] = 0.8
    P[lab == 2, 3] = 0.2
    R = dm.domain_profiles(P, dom, n)
    cls_of = dm.upgma_classes(R, cos_cut=0.90)
    assert len(set(cls_of.tolist())) == 2
    fids = np.array([0, 1, 2, 3])
    path = tmp_path / "p.geojson"
    gj = dm.build_partition_geojson(xy, P, fids, dom, cls_of, n, alpha=90.0, alias_map={0: "MUS.core"},
                                    source_note="test", path=path)
    levels = [f["properties"]["level"] for f in gj["features"]]
    assert levels.count("domain") == 3 and levels.count("class") == 2
    titles = [f["properties"]["title"] for f in gj["features"]]
    assert all(t.startswith("DOM.C") and "/D" in t for t in titles if "/" in t), titles
    assert len(set(titles)) == len(titles), "duplicate titles"
    big = next(f for f in gj["features"] if f["properties"]["level"] == "class" and f["properties"]["n_domains"] == 2)
    assert len(big["geometry"]["coordinates"]) >= 2, "a class must cover its member domains"
    d1 = next(f for f in gj["features"] if f["properties"]["title"].endswith("/D001"))
    assert "MUS.core" in d1["properties"]["top_factors"], "factor names not woven into the evidence"
    rois = roimod.load_rois(path)                     # written through roi.py: reads back as CartoScope ROIs
    assert [r.name for r in rois] == titles and all(r.props["label_status"] == "unlabelled" for r in rois)
    gj2 = dm.build_partition_geojson(xy, P, fids, dom, cls_of, n, alpha=90.0, labels={"C01": "MUSCLE"})
    titles2 = [f["properties"]["title"] for f in gj2["features"]]
    assert "DOM.MUSCLE" in titles2 and any(t.startswith("DOM.MUSCLE/D") for t in titles2)
    assert all(f["properties"]["label_status"] == "draft" for f in gj2["features"])
    gj3 = dm.build_partition_geojson(xy, P, fids, dom, cls_of, n, alpha=90.0, labels={"C01": "ALL", "C02": "ALL"})
    titles3 = [f["properties"]["title"] for f in gj3["features"]]
    assert len(set(titles3)) == len(titles3), "duplicate titles after a merge"
    merged = [f for f in gj3["features"] if f["properties"]["level"] == "class"]
    assert len(merged) == 1 and merged[0]["properties"]["n_domains"] == 3
    assert merged[0]["properties"]["raw_tokens"] == "C01,C02"


def test_upgma_merges_replay():
    rng = np.random.default_rng(7)
    R = rng.random((40, 6))
    R /= np.linalg.norm(R, axis=1, keepdims=True)
    merges = dm.upgma_merges(R)
    assert len(merges) == 39 and merges[0][2] >= merges[-1][2] - 1e-9
    for cut in (0.999, 0.99, 0.95, 0.90, 0.80, 0.60, 0.0):
        direct = dm.upgma_classes(R, cut)
        replay = dm.classes_at(len(R), merges, cut)
        assert np.array_equal(direct, replay), f"replay diverges at cut {cut}"
    assert isinstance(direct, np.ndarray) and direct.dtype == np.int32
    assert isinstance(replay, list) and all(type(c) is int for c in replay)


def test_union_cohesion():
    R = np.array([[1., .1, 0., 0.], [1., -.1, 0., 0.], [0., 0., 1., .1], [0., 0., 1., -.1]])
    R /= np.linalg.norm(R, axis=1, keepdims=True)
    merges = dm.upgma_merges(R)
    assert dm.union_cohesion(4, merges, [0, 1]) > 0.97
    assert dm.union_cohesion(4, merges, [0, 1, 2, 3]) == merges[-1][2] < 0.1
    assert dm.union_cohesion(4, merges, [2]) == 1.0
    assert dm.union_cohesion(4, merges[:1], [0, 1, 2, 3]) is None


def test_geojson_drops_are_fatal():
    xy, lab, dom, n = _three_domains()
    P = np.zeros((len(xy), 2), np.float32)
    P[:, 0] = 1.0
    cls_of = dm.upgma_classes(dm.domain_profiles(P, dom, n), cos_cut=0.90)
    with pytest.raises(dm.DomainsError, match="--alpha"):
        dm.build_partition_geojson(xy, P, np.array([0, 1]), dom, cls_of, n, alpha=1.0)


def test_coarse_families():
    P = np.zeros((12, 2))
    P[:2, 0] = 0.5
    P[:, 1] = 0.6
    cd = np.array([0, 0] + [1] * 10)
    fam, nb = dm.coarse_families(P, cd, np.zeros(12, int), 0.15)
    assert fam.tolist() == [0, 0] + [-1] * 10 and nb == 0
    fam, _ = dm.coarse_families(P[:6], cd[:6], np.zeros(6, int), 0.15)
    assert fam.tolist() == [-1] * 6
    for unmapped in (2, 11):
        b = np.zeros(12, int)
        b[unmapped] = -1
        assert dm.coarse_families(P, cd, b, 0.15)[0].tolist() == [0, 0] + [-1] * 10
    b = np.zeros(12, int)
    b[11] = 7
    with pytest.raises(ValueError):
        dm.coarse_families(P, cd, b, 0.15)
    fam, nb = dm.coarse_families(P, cd, np.full(12, -1), 0.15)
    assert (fam == -1).all() and nb == 2
    S = dm.domain_mean_share(P, cd, 2)
    assert np.allclose(S[0], [0.5, 0.6]) and np.allclose(S[1], [0.0, 0.6])


def test_min_hex_from_area():
    a = np.sqrt(3) / 2 * PITCH ** 2
    assert dm.min_hex_from_area(20 * a, PITCH) == 20
    assert dm.min_hex_from_area(20.5 * a, PITCH) == 21


# ======================================================================== partition command

def test_partition_cli_contract(run_json, toy, monkeypatch):
    """Port of test_main_catalog_branch: the Catalog route end to end on a toy Catalog (load_hexes patched), the
    --json contract, factor names woven in, every output written, and the GeoJSON read back by roi.py."""
    xy, P = two_halves()
    code, p, prefix, calls = partition(run_json, toy, monkeypatch, hex_frame(xy, P))
    assert code == 0, p
    assert p["ok"] and p["command"] == "domains partition" and p["exit_code"] == 0
    assert calls["hexes"][0]["model"] == "t12-f3" and calls["hexes"][0]["rois"] is None
    res = p["result"]
    assert res["metrics"]["n_domains"] == 2 and res["metrics"]["n_hex"] == len(xy)
    assert abs(res["metrics"]["hex_pitch"] - PITCH) < 1e-6
    assert {g["key"] for g in res["gates"]} == {"smooth", "min_hex", "alpha", "link_factor", "cos_cut"}
    assert all(g["origin"] == "flag" for g in res["gates"])
    fp = dm.paths(prefix)
    for k in ("geojson", "assignments", "classes", "metrics", "map"):
        assert fp[k].exists(), k
    assert Path(f"{prefix}.partition.provenance.json").exists()
    rois = roimod.load_rois(fp["geojson"])
    levels = [r.props["level"] for r in rois]
    assert levels.count("domain") == 2 and levels.count("class") == len(res["classes"])
    assert any(":Podocyte:" in r.props.get("top_factors", "") for r in rois), "Catalog factor names not used"
    assert all(r.props["catalogId"] == "toy-single" for r in rois)
    asg = pd.read_csv(fp["assignments"], sep="\t")
    assert list(asg.columns[:7]) == ["x", "y", "topK", "factor", "domain", "component", "class"]
    assert len(asg) == len(xy) and {"p0", "p1", "p2"} <= set(asg.columns)
    met = json.loads(fp["metrics"].read_text())
    assert met["model"] == "t12-f3" and met["cos_cut"] == 0.9 and met["factor_names"]["0"] == "Podocyte"


def test_partition_all_filtered_and_roi(run_json, toy, monkeypatch):
    """Every domain under the floor: an empty GeoJSON and no map, no crash; -r passes the ROI to load_hexes."""
    xy, P = two_halves()
    gates = [g if g != "20" else "10000" for g in GATES]
    code, p, prefix, _ = partition(run_json, toy, monkeypatch, hex_frame(xy, P), "empty", gates=gates)
    assert code == 0, p
    assert json.loads(dm.paths(prefix)["geojson"].read_text())["features"] == []
    assert p["result"]["outputs"]["map"] is None and not dm.paths(prefix)["map"].exists()
    box = toy["tmp"] / "box.geojson"
    roimod.write_roi(box, roimod.rect(0, 0, 300, 300), "box")
    code, p, _, calls = partition(run_json, toy, monkeypatch, hex_frame(xy, P), "roi", extra=["-r", str(box)])
    assert code == 0, p
    assert [r.name for r in calls["hexes"][0]["rois"]] == ["box"]


def test_partition_unknown_model_and_bad_table(run_json, toy, monkeypatch):
    xy, P = two_halves()
    patch_loaders(monkeypatch, hexes=hex_frame(xy, P))
    code, p = run_json("domains", "partition", toy["cat"], "-m", "t99-f9", *GATES, "-o", str(toy["out"] / "x"))
    assert code in (3, 4) and not p["ok"], p
    bad = hex_frame(xy, P)
    bad["topK"] = (bad["topK"] + 1) % 3
    code, p, _, _ = partition(run_json, toy, monkeypatch, bad, "bad")
    assert code == 4 and "misparse" in p["message"]


def test_partition_missing_value_exits_4(run_json, toy, monkeypatch):
    """Port of test_no_profile_refuses: no flag and no Parameter file -> exit 4 naming domains.<key>, before any
    export; a Parameter file (or a carto-ops profile directory, read unchanged) supplies the values; a flag wins."""
    xy, P = two_halves()
    calls = patch_loaders(monkeypatch, hexes=hex_frame(xy, P))
    code, p = run_json("domains", "partition", toy["cat"], "-m", "t12-f3", "-o", str(toy["out"] / "x"))
    assert code == 4 and "domains.smooth" in p["message"] and "--smooth" in p["message"]
    assert not calls["hexes"], "the hexagons were exported before the values were checked"
    code, p = run_json("domains", "partition", toy["cat"], "-m", "t12-f3", "--smooth", "1", "--alpha", "90",
                       "--link-factor", "1.6", "--cos-cut", "0.9", "-o", str(toy["out"] / "x"))
    assert code == 4 and "domains.min_hex" in p["message"]
    prof = toy["tmp"] / "profile"
    prof.mkdir()
    (prof / "domains.json").write_text(json.dumps({k: {"value": v, "provenance": "INHERITED: test", "source": "t"}
                                                   for k, v in dict(smooth=1, min_hex=20, alpha=90.0,
                                                                    link_factor=1.6, cos_cut=0.9).items()}))
    code, p = run_json("domains", "partition", toy["cat"], "-m", "t12-f3", "--params", str(prof),
                       "--min-area-um2", str(30 * np.sqrt(3) / 2 * PITCH ** 2), "-o", str(toy["out"] / "y"))
    assert code == 0, p
    origins = {g["key"]: (g["origin"], g["class"]) for g in p["result"]["gates"]}
    assert origins["smooth"] == ("params-file", "INHERITED") and origins["min_area_um2"][0] == "flag"
    assert json.loads(dm.paths(toy["out"] / "y")["metrics"].read_text())["min_hex"] == 30


def test_partition_labels_draft(run_json, toy, monkeypatch):
    xy, P = two_halves()
    lab = toy["tmp"] / "labels.tsv"
    lab.write_text("C01\tLEFT\nC02\tRIGHT\nC03\n")
    code, p, prefix, _ = partition(run_json, toy, monkeypatch, hex_frame(xy, P), "lab", extra=["--labels", str(lab)])
    assert code == 0, p
    assert any("skipped 1 line(s)" in w for w in p["warnings"]), p["warnings"]
    titles = {r.name for r in roimod.load_rois(dm.paths(prefix)["geojson"])}
    assert {"DOM.LEFT", "DOM.RIGHT"} <= titles
    assert p["result"]["label_status"] == "draft"
    cls = pd.read_csv(dm.paths(prefix)["classes"], sep="\t")
    assert set(cls["label_status"]) == {"draft"}


# ======================================================================== tree and compose (ported test_a2.py)

SQUARE = [[0.0, 0.0], [100.0, 0.0], [100.0, 100.0], [0.0, 100.0], [0.0, 0.0]]
FAR_SQUARE = [[500.0, 500.0], [600.0, 500.0], [600.0, 600.0], [500.0, 600.0], [500.0, 500.0]]
COLLINEAR = [[0.0, 0.0], [25.0, 0.0], [50.0, 0.0], [75.0, 0.0], [100.0, 0.0], [0.0, 0.0]]
PROFILES = [(0.99, 0.01, 0.0, 0.0), (0.91, 0.09, 0.0, 0.0), (0.0, 0.0, 0.99, 0.01), (0.0, 0.0, 0.91, 0.09)]


def dom_feature(did, label, *rings):
    return {"type": "Feature", "geometry": {"type": "MultiPolygon", "coordinates": [[r] for r in rings]},
            "properties": {"title": f"DOM.{label}/D{did:03d}", "level": "domain", "domain_id": did,
                           "class_token": label, "n_hex": 9, "top_factors": "0:0.990|1:0.010", "source": "synthetic"}}


def write_json(path, obj):
    Path(path).write_text(json.dumps(obj))
    return Path(path)


def stage_partition(tmp, feats, profiles=PROFILES, labels="C01\tSTRADDLE\nC02\tSTRADDLE\nC03\n", nan=False):
    """PREFIX.{assignments.tsv.gz, geojson, metrics.json} + a labels TSV for 4 synthetic domains of 9 hexagons whose
    profiles are two cos~0.98 pairs with zero similarity across the pairs: one label over both pairs straddles the
    two supergroups."""
    prefix = Path(tmp) / "part"
    rows = []
    for d, p in enumerate(profiles):
        top = max(range(4), key=lambda k: p[k])
        for i in range(9):
            x = (d % 2) * 200.0 + (i % 3) * 18.0
            y = (d // 2) * 200.0 + (i // 3) * 18.0
            rows.append({"x": float("nan") if (nan and d == 0 and i == 0) else x, "y": y, "topK": top,
                         "factor": top, "domain": d + 1, "component": d + 1, "class": "STRADDLE",
                         **{f"p{k}": v for k, v in enumerate(p)}})
    with gzip.open(dm.paths(prefix)["assignments"], "wt") as fh:
        pd.DataFrame(rows).to_csv(fh, sep="\t", index=False)
    write_json(dm.paths(prefix)["geojson"], {"type": "FeatureCollection", "features": feats})
    labp = Path(tmp) / "labels.tsv"
    labp.write_text(labels)
    write_json(dm.paths(prefix)["metrics"], {"model": "synth-f4", "cos_cut": 0.9, "hex_pitch": 18.0, "min_hex": 20,
                                             "labels": str(labp), "orient": "raw", "catalog_id": "cat-x", "zoom": 18,
                                             "factor_names": {"0": "MUS.core", "1": "MUS.edge", "2": "LIV.core",
                                                              "3": "LIV.edge"}, "source_note": "synthetic"})
    return prefix


def test_tree_anchor_and_cohesion(run_json, tmp_path):
    base = [dom_feature(d + 1, "STRADDLE", SQUARE) for d in range(4)]
    prefix = stage_partition(tmp_path, base)
    out = tmp_path / "tree"
    code, p = run_json("domains", "tree", str(prefix), "-o", str(out))
    assert code == 4 and "domains.tree_supergroups" in p["message"] and "--supergroups" in p["message"]
    assert not (out / "tree.json").exists()
    stage_partition(tmp_path, base + [dom_feature(1, "STRADDLE", SQUARE)])
    code, p = run_json("domains", "tree", str(prefix), "--supergroups", "12", "-o", str(out))
    assert code == 4 and "distinct domain_ids" in p["message"]
    stage_partition(tmp_path, base[:3])
    code, p = run_json("domains", "tree", str(prefix), "--supergroups", "12", "-o", str(out))
    assert code == 4 and "ANCHOR INCOMPLETE" in p["message"]
    stage_partition(tmp_path, base, nan=True)
    code, p = run_json("domains", "tree", str(prefix), "--supergroups", "12", "-o", str(out))
    assert code == 4 and "non-finite" in p["message"]
    stage_partition(tmp_path, [dom_feature(d + 1, "OTHER", SQUARE) for d in range(4)])
    code, p = run_json("domains", "tree", str(prefix), "--supergroups", "12", "-o", str(out))
    assert code == 4 and "ANCHOR FAIL" in p["message"]
    stage_partition(tmp_path, base)
    code, p = run_json("domains", "tree", str(prefix), "--supergroups", "12", "-o", str(out))
    assert code == 0, p
    warns = " ".join(p["warnings"])
    assert "straddles 2 supergroups" in warns and "skipped 1 line(s)" in warns
    assert p["result"]["anchor"] == "ok" and p["result"]["straddling_classes"] == ["STRADDLE"]
    doc = (out / "tree.html").read_text()
    sup = doc.split('class="sup"', 1)[1].split("</summary>", 1)[0]
    assert "coh 0.00 (components join below cut)" in sup
    assert "coh 0.98" not in doc, "the supergroup still reports the per-component minimum"
    assert "1 straddling class" in sup
    assert "data:image/png;base64," in doc and "thumbs/" not in doc, "tree.html must be self-contained"
    tree = json.loads((out / "tree.json").read_text())
    assert tree["n_domains"] == 4 and len(tree["merges"]) == 3 and tree["t1_cut"] == 0.9
    assert all(d["label"] == "STRADDLE" for d in tree["domains"])


def stage_compose(tmp, feats, name="c"):
    """A partition GeoJSON of domain features (one label each), metrics, and a tree.json joining everything at 0.5."""
    d = Path(tmp) / name
    d.mkdir()
    prefix = d / "part"
    write_json(dm.paths(prefix)["geojson"], {"type": "FeatureCollection", "features": feats})
    write_json(dm.paths(prefix)["metrics"], {"catalog_id": "cat-x", "zoom": 18})
    labels = [f["properties"]["class_token"] for f in feats]
    tree = {"n_domains": len(feats), "t0_cut": 0.9, "t1_cut": 0.9,
            "merges": [[0, i, 0.5] for i in range(1, len(feats))],
            "domains": [{"id": f["properties"]["domain_id"], "label": lab, "n_hex": 9}
                        for f, lab in zip(feats, labels)]}
    return prefix, write_json(d / "tree.json", tree), d / "frontier.geojson"


def test_compose_full_drop_aborts(run_json, tmp_path):
    prefix, tree, out = stage_compose(tmp_path, [dom_feature(1, "AAA", SQUARE), dom_feature(2, "BBB", COLLINEAR)])
    code, p = run_json("domains", "compose", str(prefix), "--tree", str(tree), "-o", str(out))
    assert code == 4 and "DOM.BBB (1/1 parts)" in p["message"] and not out.exists()


def test_compose_partial_drop_aborts(run_json, tmp_path):
    prefix, tree, out = stage_compose(tmp_path, [dom_feature(1, "AAA", SQUARE, COLLINEAR),
                                                 dom_feature(2, "BBB", FAR_SQUARE)])
    code, p = run_json("domains", "compose", str(prefix), "--tree", str(tree), "-o", str(out))
    assert code == 4 and "DOM.AAA (1/2 parts)" in p["message"] and not out.exists()


def test_compose_max_kb_refused(run_json, tmp_path):
    prefix, tree, out = stage_compose(tmp_path, [dom_feature(1, "AAA", SQUARE)])
    code, p = run_json("domains", "compose", str(prefix), "--tree", str(tree), "--max-kb", "400", "-o", str(out))
    assert code == 4 and "400 KB item limit" in p["message"] and not out.exists()


def test_compose_unknown_expand(run_json, tmp_path):
    prefix, tree, out = stage_compose(tmp_path, [dom_feature(1, "AAA", SQUARE), dom_feature(2, "BBB", FAR_SQUARE)])
    code, p = run_json("domains", "compose", str(prefix), "--tree", str(tree), "--expand", "DOM.ZZZ", "-o", str(out))
    assert code == 4 and "ZZZ" in p["message"] and not out.exists()


def test_title_groups():
    tree = {"t1_cut": 0.9, "domains": [{"id": 1, "label": "A", "n_hex": 10}, {"id": 2, "label": "A", "n_hex": 5},
                                       {"id": 3, "label": "B", "n_hex": 3}]}
    titled, _ = dm.title_groups({0: [0, 1, 2]}, tree, 0.5)
    assert titled == [("SUP.A+B", [0, 1, 2])]
    titled, _ = dm.title_groups({0: [0], 1: [1], 2: [2]}, tree, 0.95)
    assert [t for t, _ in titled] == ["DOM.A.G1", "DOM.A.G2", "DOM.B"]


# ======================================================================== end to end and sub-floor

def test_end_to_end_tree_compose_subfloor(run_json, toy, monkeypatch):
    """partition -> tree -> compose (base cut, one SUP group expanded, budget) -> subfloor, on one lattice with a
    factor-2 disc of about 150 hexagons under a 200-hexagon floor: the sweep ranks it first for factor 2."""
    xy, P = two_halves(nx=60, ny=40, blob=(200.0, 250.0, 120.0))
    df = hex_frame(xy, P)
    gates = ["--smooth", "1", "--min-hex", "200", "--alpha", "90", "--link-factor", "1.6", "--cos-cut", "0.95"]
    code, p, prefix, _ = partition(run_json, toy, monkeypatch, df, "e2e", gates=gates)
    assert code == 0, p
    asg = pd.read_csv(dm.paths(prefix)["assignments"], sep="\t")
    blob_n = int((asg["factor"] == 2).sum())
    assert 100 < blob_n < 200 and (asg.loc[asg["factor"] == 2, "domain"] == 0).all(), blob_n
    assert p["result"]["metrics"]["n_domains"] == 2

    out = toy["out"] / "tree"
    code, p = run_json("domains", "tree", str(prefix), "--group-cut", "0.5", "-o", str(out))
    assert code == 0, p
    assert p["result"]["n_supergroups"] == 1 and (out / "tree.html").exists()

    fr = toy["out"] / "frontier.geojson"
    code, p = run_json("domains", "compose", str(prefix), "--tree", str(out / "tree.json"), "--expand-all",
                       "--max-kb", "300", "-o", str(fr))
    assert code == 0, p
    rois = roimod.load_rois(fr)
    names = [r.name for r in rois]
    assert names[0].startswith("DOM.C") and sum("/D" in n for n in names) == 2, names
    assert p["result"]["kb"] <= 300 and all(r.props["catalogId"] == "toy-single" for r in rois)
    code, p = run_json("domains", "compose", str(prefix), "--tree", str(out / "tree.json"), "-o", str(fr))
    assert code == 0 and [r["title"] for r in p["result"]["rois"]][0].startswith("SUP.")
    box = toy["tmp"] / "left.geojson"
    roimod.write_roi(box, roimod.rect(0, 0, 100, 100), "left")
    code, p = run_json("domains", "compose", str(prefix), "--tree", str(out / "tree.json"), "--expand-all",
                       "-r", str(box), "-o", str(fr))
    assert code == 0, p
    assert sum("/D" in r["title"] for r in p["result"]["rois"]) == 1, "-r must keep only the left member domain"

    sub = toy["out"] / "sf"
    code, p = run_json("domains", "subfloor", str(prefix), "--factors", "2", "-o", str(sub))
    assert code == 0, p
    res = p["result"]
    assert res["n_mol"] == "not measured" and res["weight"] == "hexagons" and res["floor"] == 200
    first = res["top_by_factor"]["2"]["domains"][0]
    assert first["n_hex"] == blob_n and first["top_factor"] == 2 and first["top_share"] > 0.9
    tsv = pd.read_csv(f"{sub}.subfloor_domains.tsv", sep="\t")
    assert list(tsv.columns[:6]) == ["component", "n_hex", "n_mol", "top_factor", "top_factor_name", "top_share"]
    assert tsv["n_mol"].isna().all() and "f2_mass" in tsv.columns
    assert tsv.sort_values("f2_mass", ascending=False).iloc[0]["n_hex"] == blob_n
    assert res["census"][0]["factor"] == 2


def test_subfloor_molecules(run_json, toy, monkeypatch):
    """n_mol from a count column of the hexagon export, else from a fit prep directory."""
    xy, P = two_halves(nx=40, ny=24, blob=(150.0, 150.0, 60.0))
    counts = np.full(len(xy), 3)
    code, p, prefix, _ = partition(run_json, toy, monkeypatch, hex_frame(xy, P, extra={"n_mol": counts}), "cnt",
                                   gates=["--smooth", "1", "--min-hex", "100", "--alpha", "90", "--link-factor",
                                          "1.6", "--cos-cut", "0.95"])
    assert code == 0, p
    code, p = run_json("domains", "subfloor", str(prefix), "-k", "2", "-o", str(toy["out"] / "c"))
    assert code == 0, p
    blob = p["result"]["top_by_factor"]["2"]["domains"][0]
    assert p["result"]["weight"] == "molecules" and "count column" in p["result"]["n_mol"]
    tsv = pd.read_csv(toy["out"] / "c.subfloor_domains.tsv", sep="\t")
    assert tsv.loc[tsv["component"] == blob["component"], "n_mol"].iloc[0] == 3 * blob["n_hex"]

    code, p, prefix, _ = partition(run_json, toy, monkeypatch, hex_frame(xy, P), "prep",
                                   gates=["--smooth", "1", "--min-hex", "100", "--alpha", "90", "--link-factor",
                                          "1.6", "--cos-cut", "0.95"])
    assert code == 0, p
    prep = toy["tmp"] / "prep"
    hexgrid.write_hex(hexgrid.prep_paths(prep)["hex"], xy[:, 0] + 0.5, xy[:, 1], np.full((len(xy), 1), 2),
                      ["G0"], PITCH)
    code, p = run_json("domains", "subfloor", str(prefix), "-k", "2", "--prep", str(prep), "-o", str(toy["out"] / "p"))
    assert code == 0, p
    assert "fit prep" in p["result"]["n_mol"] and p["result"]["prep_molecules_joined"] == 1.0
    tsv = pd.read_csv(toy["out"] / "p.subfloor_domains.tsv", sep="\t")
    assert (tsv["n_mol"] == 2 * tsv["n_hex"]).all()
    code, p = run_json("domains", "subfloor", str(prefix), "-k", "7", "-o", str(toy["out"] / "q"))
    assert code == 4 and "not factors" in p["message"]


def test_assignments_keep_large_coordinates(tmp_path):
    """x / y keep 0.001 µm on Samples whose coordinates reach 1e5 µm (the posteriors stay at 5 significant digits)."""
    xy = np.array([[123456.789, 98765.4321], [5.5, 0.25]])
    P = np.array([[0.123456789, 0.876543211], [1.0, 0.0]])
    path = dm.write_assignments(tmp_path / "a.assignments.tsv.gz", xy, np.array([0, 1]), np.array([0, 1]),
                                np.array([0, -1]), np.array([0, 1]), np.array(["A", "-"]), P, [0, 1])
    df, Pr, ids = dm.read_assignments(path)
    assert df["x"].tolist() == [123456.789, 5.5] and df["y"].tolist() == [98765.432, 0.25]
    assert Pr[0, 0] == pytest.approx(0.12346, abs=1e-6) and list(ids) == [0, 1]
