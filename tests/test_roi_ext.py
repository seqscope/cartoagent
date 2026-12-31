"""ROI extensions: browser downloads and Playwright MCP spill files, the Catalog's zoom and id in written ROIs,
ring controls (`roi make --ring`), highlighted outlines (`roi show --highlight`) and window fields
(`roi detect --shape window`). Offline: synthetic Catalogs, cached extracts and patched loaders."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import shapely
import yaml

from cartoagent import roi as roimod
from cartoagent.commands import roi as R
from cartoagent.dataset import open_dataset
from cartoagent.errors import UserFixableError
from cartoagent.tsv import read_tsv
from helpers.catalogs import make_multi, make_single
from helpers.frames import patch_loaders

from test_cmd_regions import ca, fake_draw, synth  # noqa: F401  (fixtures)
from test_molecules import cache  # noqa: F401  (fixture)

FIX = Path(__file__).parent / "fixtures" / "roi_browser"
GLOM_A = (100.5, 200.25, 300.0, 400.75)
CORTEX = (1000.125, 50.0, 1600.0, 450.5)


# ---------------------------------------------------------------- browser downloads and spill files

@pytest.mark.parametrize("name", ["spill_plain.json", "spill_double.json"])
def test_spill_files_load_with_titles_and_um(name):
    rois = roimod.load_rois(FIX / name)
    assert [r.name for r in rois] == ["glom_A", "cortex"]
    by = {r.name: r for r in rois}
    assert by["glom_A"].bounds == GLOM_A and by["cortex"].bounds == CORTEX      # µm, unchanged
    assert by["glom_A"].color == "#ff0000" and by["cortex"].color == "#00ff00"
    for r in rois:
        assert "status" not in r.props and "_pad" not in r.props and not r.tool_ok


def test_download_feature_collection_strips_bookmark_prefix():
    rois = roimod.load_rois(FIX / "download.geojson")
    assert [r.name for r in rois] == ["ctrl_2", "glom_A"]                      # no title: the id, prefix removed
    assert rois[0].area == pytest.approx(50 * 20) and rois[0].color == "#123456"
    assert rois[1].bounds == GLOM_A and "status" not in rois[0].props


def test_unrecognised_wrappers_exit_4(ca, tmp_path):  # noqa: F811
    with pytest.raises(UserFixableError, match="unrecognised wrapper"):
        roimod.load_rois(FIX / "unknown_wrapper.json")
    with pytest.raises(UserFixableError, match="### Result"):
        roimod.load_rois(FIX / "spill_no_result.json")
    bad = tmp_path / "bad_spill.json"
    bad.write_text(json.dumps([{"type": "text", "text": "### Result\nnot json\n### Page state\n"}]))
    with pytest.raises(UserFixableError, match="not JSON"):
        roimod.load_rois(bad)
    for f in (FIX / "unknown_wrapper.json", FIX / "spill_no_result.json", bad):
        code, p = ca("roi", "make", "--from", f, "--name", "x", "-o", tmp_path / "x")
        assert code == 4 and p["message"]


def test_roi_make_from_spill_and_download(ca, tmp_path):  # noqa: F811
    code, p = ca("roi", "make", "--from", FIX / "spill_double.json", "--from-name", "cortex", "--name", "ctx",
                 "-o", tmp_path / "ctx")
    assert code == 0, p.get("message")
    doc = json.loads((tmp_path / "ctx.geojson").read_text())
    assert doc["title"] == "ctx" and doc["color"] == "#00ff00" and doc["zoomLevel"] == 18
    assert roimod.load_roi(tmp_path / "ctx.geojson").bounds == CORTEX
    code, p = ca("roi", "make", "--from", FIX / "download.geojson", "--from-name", "ctrl_2", "--name", "ctrl",
                 "-o", tmp_path / "ctrl")
    assert code == 0, p.get("message")
    assert roimod.load_roi(tmp_path / "ctrl.geojson").bounds == (10.0, 10.0, 60.0, 30.0)
    code, p = ca("roi", "make", "--from", FIX / "spill_plain.json", "--name", "x", "-o", tmp_path / "x")
    assert code == 4 and "pick one by name" in p["message"]                    # two ROIs, no --from-name


# ---------------------------------------------------------------- Catalog zoom and id

def test_zoom_and_catalog_id_from_the_catalog(ca, tmp_path):  # noqa: F811
    folder = make_single(tmp_path / "cat")
    ds = open_dataset(str(folder))
    assert roimod.catalog_zoom(ds) is None and roimod.roi_zoom(ds) == 18
    doc = roimod.roi_doc(roimod.circle(0, 0, 5), "c", dataset=ds)
    assert doc["zoomLevel"] == 18 and doc["catalogId"] == "toy-single"
    assert roimod.roi_doc(roimod.circle(0, 0, 5), "c", catalog_id="", dataset=ds)["catalogId"] == ""

    cat = yaml.safe_load((folder / "catalog.yaml").read_text())
    cat["zoom"] = 16
    (folder / "catalog.yaml").write_text(yaml.safe_dump(cat, sort_keys=False))
    ds = open_dataset(str(folder))
    assert roimod.catalog_zoom(ds) == 16
    path = roimod.write_roi(tmp_path / "z.geojson", roimod.circle(0, 0, 5), "c", dataset=ds)
    doc = json.loads(path.read_text())
    assert doc["zoomLevel"] == 16 and doc["catalogId"] == "toy-single"
    assert json.loads(roimod.write_roi(tmp_path / "y.geojson", roimod.circle(0, 0, 5), "c", dataset=ds,
                                       zoom=14).read_text())["zoomLevel"] == 14
    assert roimod.write_roi(tmp_path / "n.geojson", roimod.circle(0, 0, 5), "c").read_text().count('"zoomLevel": 18')

    code, p = ca("roi", "make", "--circle", 10, 10, 5, "-d", folder, "--name", "c", "-o", tmp_path / "cli")
    assert code == 0, p.get("message")
    doc = json.loads((tmp_path / "cli.geojson").read_text())
    assert doc["zoomLevel"] == 16 and doc["catalogId"] == "toy-single"
    code, p = ca("roi", "make", "--from", tmp_path / "cli.geojson", "--name", "copy", "-o", tmp_path / "copy")
    assert code == 0 and json.loads((tmp_path / "copy.geojson").read_text())["zoomLevel"] == 16   # source's zoom

    rois = [roimod.Roi("d_01", roimod.circle(10, 10, 5))]                       # roi detect circle/blob outputs
    table = pd.DataFrame([{"roi_id": "d_01", "kind": "circle", "score": 0.5, "radius": 5.0, "factors": "1",
                           "genes": ""}])
    outs = R.write_detect_outputs(tmp_path / "det", table, rois, "#ff0000", "toy-single", ds)
    doc = json.loads(Path(next(o for o in outs if o.endswith("d_01.geojson"))).read_text())
    assert doc["zoomLevel"] == 16 and doc["catalogId"] == "toy-single"
    assert R.catalog_id is roimod.catalog_id                                    # old import path still works


# ---------------------------------------------------------------- ring controls

def _hex_frame(K, pitch=10.0, bounds=(0, 0, 1000, 600), probs=None):
    """A load_hexes-shaped table on a hex lattice over bounds; probs(x, y) -> (n, K) posteriors."""
    xs, ys = [], []
    r = 0
    y = bounds[1]
    while y <= bounds[3]:
        x = np.arange(bounds[0] + (pitch / 2 if r % 2 else 0.0), bounds[2] + 1e-9, pitch)
        xs.append(x)
        ys.append(np.full(len(x), y))
        y += pitch * np.sqrt(3) / 2
        r += 1
    x, y = np.concatenate(xs), np.concatenate(ys)
    P = probs(x, y)
    df = pd.DataFrame({"roi": "all", "x": x, "y": y, "topK": P.argmax(1).astype(int), "topP": P.max(1)})
    for k in range(K):
        df[k] = P[:, k]
    df.attrs.update({"model": "t12-f6", "source": "fake"})
    return df


def test_ring_roi_area_gap_and_holes(tmp_path):
    hot = shapely.box(0, 0, 100, 100)
    ring = roimod.ring_roi(hot, 10, 50, name="ring")
    expect = (100 * 100 + 4 * 100 * 50 + np.pi * 50 ** 2) - (100 * 100 + 4 * 100 * 10 + np.pi * 10 ** 2)
    assert ring.area == pytest.approx(expect, rel=0.01)                       # polygonal arcs and a 0.5 µm slit
    assert not roimod.has_holes(ring.geom)
    assert ring.geom.intersection(hot).area == 0 and ring.geom.distance(hot) >= 10 - 1e-6
    path = roimod.write_roi(tmp_path / "ring.geojson", ring.geom, "ring")
    back = roimod.load_roi(path)
    assert back.area == pytest.approx(ring.area, rel=1e-3) and back.geom.distance(hot) >= 9.9
    assert not back.geom.contains(shapely.Point(50, 50))                      # the hole was not filled
    two = roimod.ring_roi([shapely.box(0, 0, 50, 50), shapely.box(300, 0, 350, 50)], 5, 20)
    assert two.geom.distance(shapely.box(0, 0, 50, 50)) >= 5 - 1e-6 and len(roimod._polygons(two.geom)) >= 2
    for gap, outer in ((0, 20), (20, 10), (-1, 5)):
        with pytest.raises(UserFixableError):
            roimod.ring_roi(hot, gap, outer)


def test_ring_roi_clipped_to_context():
    hot = shapely.box(450, 250, 550, 350)
    hexes = _hex_frame(2, probs=lambda x, y: np.where((x < 500)[:, None], [0.9, 0.1], [0.1, 0.9]))
    sel = hexes["topK"].to_numpy() == 0
    ctx = roimod.hex_union(hexes["x"].to_numpy()[sel], hexes["y"].to_numpy()[sel], 10.0)
    ring = roimod.ring_roi(hot, 10, 50, context=ctx, min_part=0.866 * 100)
    full = roimod.ring_roi(hot, 10, 50)
    assert ring.bounds[2] <= 500 + 10 and ring.area < 0.6 * full.area
    assert ring.geom.intersection(hot).area == 0 and ring.geom.distance(hot) >= 10 - 1e-6
    assert ring.geom.difference(ctx).area == pytest.approx(0, abs=1e-6)


def test_roi_make_ring_cli(ca, synth, tmp_path, monkeypatch):  # noqa: F811
    hexes = _hex_frame(6, probs=lambda x, y: np.where((x < 500)[:, None], [0.9, .02, .02, .02, .02, .02],
                                                      [.02, 0.9, .02, .02, .02, .02]))
    calls = patch_loaders(monkeypatch, hexes=hexes)
    hot = roimod.write_roi(tmp_path / "hot.geojson", shapely.box(450, 250, 550, 350), "hot", "#ff0000", "synth")
    code, p = ca("roi", "make", "--from", hot, "--ring", "10,50", "--name", "ring", "-o", tmp_path / "ring")
    assert code == 0, p.get("message")
    r = p["result"]["rois"][0]
    assert r["min_distance"] >= 10 - 0.3 and r["context"] is None and r["from"] == ["hot"]
    written = roimod.load_roi(tmp_path / "ring.geojson").geom.distance(roimod.load_roi(hot).geom)
    assert r["min_distance"] == pytest.approx(written, abs=1e-3)               # measured on the written file
    doc = json.loads((tmp_path / "ring.geojson").read_text())
    assert doc["catalogId"] == "synth" and doc["geometry"]["properties"]["kind"] == "ring"
    full_area = r["area"]

    code, p = ca("roi", "make", "--from", hot, "--ring", "10,50", "-d", synth, "--within-layer", "t12-f6",
                 "--within-factors", "0", "--name", "ring0", "-o", tmp_path / "ring0")
    assert code == 0, p.get("message")
    r = p["result"]["rois"][0]
    assert r["context"]["factors"] == [0] and r["context"]["pitch"] == pytest.approx(10, rel=0.05)
    assert r["area"] < 0.6 * full_area
    back = roimod.load_roi(tmp_path / "ring0.geojson")
    assert back.bounds[2] <= 510 and back.geom.intersection(shapely.box(450, 250, 550, 350)).area == 0
    assert calls["hexes"] and calls["hexes"][-1]["model"] == "t12-f6"
    prov = json.loads((tmp_path / "ring0.rois.provenance.json").read_text())
    assert prov["params"]["ring"] == [10.0, 50.0] and prov["notes"]["context"]["n_context_hexes"] > 0

    base = ("roi", "make", "--from", hot, "-o", tmp_path / "x")
    assert ca(*base, "--ring", "0,50")[0] == 4
    assert ca(*base, "--ring", "10")[0] == 4
    assert ca(*base, "--ring", "10,50", "--within-layer", "t12-f6", "--within-factors", "0")[0] == 4   # no -d
    assert ca(*base, "--ring", "10,50", "-d", synth, "--within-layer", "t12-f6")[0] == 4
    assert ca(*base, "--ring", "10,50", "--buffer", "5")[0] == 4
    assert ca("roi", "make", "--circle", 0, 0, 5, "--ring", "10,50", "-o", tmp_path / "x")[0] == 4
    assert ca("roi", "make", "--circle", 0, 0, 5, "--within-factors", "0", "-o", tmp_path / "x")[0] == 4


# ---------------------------------------------------------------- highlight

def test_outline_styles():
    rois = [roimod.Roi(n, roimod.circle(i * 10, 0, 3)) for i, n in enumerate(("a", "b", "c"))]
    assert R.outline_styles(rois) is None
    st = R.outline_styles(rois, "c,a")
    assert st["c"]["color"] == "#d62728" and st["a"]["color"] == R.HIGHLIGHT_COLORS[1]   # red first
    assert st["b"]["color"] == R.PALE and not st["b"]["highlight"] and st["c"]["lw"] > st["b"]["lw"]
    st = R.outline_styles(rois, "b", "00ff00")
    assert st["b"]["color"] == "#00ff00" and st["a"]["color"] == st["c"]["color"] == R.PALE
    for bad in (("zz", None), ("a", "#ff0000,#00ff00"), ("a", "nothex"), (None, "#ff0000")):
        with pytest.raises(UserFixableError):
            R.outline_styles(rois, *bad)


def test_roi_show_highlight(ca, synth, tmp_path, fake_draw):  # noqa: F811
    from PIL import Image
    roimod.write_roi(tmp_path / "a.geojson", roimod.circle(250, 300, 60), "disk_a")
    roimod.write_roi(tmp_path / "b.geojson", roimod.circle(700, 250, 45), "disk_b")
    rois = ["-r", tmp_path / "a.geojson", "-r", tmp_path / "b.geojson"]
    code, p = ca("roi", "show", "-d", synth, "-m", "t12-f6", *rois, "--highlight", "disk_b", "-o", tmp_path / "hl")
    assert code == 0, p.get("message")
    par = p["result"]["params"]
    assert par["highlight"] == {"disk_b": "#d62728"}
    assert par["outline_colors"] == {"disk_a": R.PALE, "disk_b": "#d62728"}
    px = np.asarray(Image.open(tmp_path / "hl.overview.png").convert("RGB")).reshape(-1, 3).astype(int)
    red = (np.abs(px - (214, 39, 40)).sum(1) < 40).sum()
    assert red > 50

    code, p = ca("roi", "show", "-d", synth, "-m", "t12-f6", *rois, "--highlight", "disk_a",
                 "--highlight-colors", "#00ff00", "-o", tmp_path / "hl2")
    assert code == 0 and p["result"]["params"]["outline_colors"] == {"disk_a": "#00ff00", "disk_b": R.PALE}
    px = np.asarray(Image.open(tmp_path / "hl2.overview.png").convert("RGB")).reshape(-1, 3).astype(int)
    assert (np.abs(px - (0, 255, 0)).sum(1) < 40).sum() > 50 and (np.abs(px - (214, 39, 40)).sum(1) < 40).sum() == 0

    code, p = ca("roi", "show", "-d", synth, "-m", "t12-f6", *rois, "-o", tmp_path / "plain")
    assert code == 0 and p["result"]["params"]["highlight"] is None
    code, p = ca("roi", "show", "-d", synth, "-m", "t12-f6", *rois, "--highlight", "nope", "-o", tmp_path / "x")
    assert code == 4 and "disk_a" in p["message"]


# ---------------------------------------------------------------- window fields

A_BOX = (600, 300, 700, 400)     # program factor 5 strong, host factor 0
B_BOX = (100, 100, 250, 200)     # program factor 5 weaker, host factor 2


def _planted(x, y):
    P = np.tile([0.9, .02, .02, .02, .02, .02], (len(x), 1))
    a = (x >= A_BOX[0]) & (x <= A_BOX[2]) & (y >= A_BOX[1]) & (y <= A_BOX[3])
    b = (x >= B_BOX[0]) & (x <= B_BOX[2]) & (y >= B_BOX[1]) & (y <= B_BOX[3])
    P[a] = [0.2, .025, .025, .025, .025, 0.7]
    P[b] = [0.04, .02, 0.55, .02, .02, 0.35]
    return P


def _inside(cx, cy, box, tol=15):
    return box[0] - tol <= cx <= box[2] + tol and box[1] - tol <= cy <= box[3] + tol


def test_window_scores_unit():
    hexes = _hex_frame(6, probs=_planted)
    table, rois, info = roimod.detect_windows((100, 80), 3, 0.8, 10.0, (0, 0, 1000, 600), hexes=hexes, factors=[5])
    assert len(rois) == 3 and _inside(table.loc[0, "cx"], table.loc[0, "cy"], A_BOX)
    assert _inside(table.loc[1, "cx"], table.loc[1, "cy"], B_BOX)
    for i in range(3):
        for j in range(i + 1, 3):
            assert rois[i].geom.intersection(rois[j].geom).area == 0
        assert rois[i].bounds[2] - rois[i].bounds[0] == pytest.approx(100)
    assert table.loc[0, "score"] > 0.6 and table.loc[0, "section_mean"] < 0.1
    assert info["section_mean"] == pytest.approx(_planted(hexes["x"].values, hexes["y"].values)[:, 5].mean())
    t, r, info = roimod.detect_windows((100, 80), 1, 0.8, 10.0, (0, 0, 1000, 600), hexes=hexes, factors=[5],
                                       within=[2], min_host=0.3)
    assert _inside(t.loc[0, "cx"], t.loc[0, "cy"], B_BOX) and t.loc[0, "kept_share"] > 0.9   # ties: most kept
    assert t.loc[0, "score"] == pytest.approx(0.35, abs=0.01) and info["section_kept_share"] < 0.05
    with pytest.raises(UserFixableError):
        roimod.detect_windows((2000, 80), 1, 0.8, 10.0, (0, 0, 1000, 600), hexes=hexes, factors=[5])
    with pytest.raises(UserFixableError):
        roimod.detect_windows((100, 80), 1, 0.8, 10.0, (0, 0, 1000, 600), hexes=hexes, factors=[5], within=[2])


def test_window_min_tissue_skips_section_edges():
    hexes = _hex_frame(6, probs=_planted)
    edge = hexes[~((hexes["x"] > 900) & (hexes["y"] > 500))].copy()     # a corner without tissue
    k = (edge["x"] > 880) & (edge["y"] > 440)                             # program next to the missing corner
    edge.loc[k, 5], edge.loc[k, 0] = 0.95, 0.0
    t0, _, _ = roimod.detect_windows((100, 100), 1, 0.0, 10.0, (0, 0, 1000, 600), hexes=edge, factors=[5])
    assert t0.loc[0, "cx"] > 880 and t0.loc[0, "cy"] > 440 and t0.loc[0, "tissue"] < 0.95   # no gate: the corner
    t, _, _ = roimod.detect_windows((100, 100), 1, 0.95, 10.0, (0, 0, 1000, 600), hexes=edge, factors=[5])
    assert t.loc[0, "tissue"] >= 0.95 and t.loc[0, "score"] < t0.loc[0, "score"]


def test_roi_detect_window_factors(ca, synth, tmp_path, monkeypatch, fake_draw):  # noqa: F811
    calls = patch_loaders(monkeypatch, hexes=_hex_frame(6, probs=_planted))
    out = tmp_path / "win"
    code, p = ca("roi", "detect", "-d", synth, "-m", "t12-f6", "-k", "5", "--shape", "window", "--size", "100,80",
                 "--top", "2", "--name", "win", "-o", out)
    assert code == 0, p.get("message")
    res = p["result"]
    rows = res["rois"]
    assert [r["roi_id"] for r in rows] == ["win_01", "win_02"]
    assert _inside(rows[0]["cx"], rows[0]["cy"], A_BOX) and _inside(rows[1]["cx"], rows[1]["cy"], B_BOX)
    a, b = roimod.load_roi(f"{out}.win_01.geojson"), roimod.load_roi(f"{out}.win_02.geojson")
    assert a.geom.intersection(b.geom).area == 0
    assert a.bounds[2] - a.bounds[0] == pytest.approx(100) and a.bounds[3] - a.bounds[1] == pytest.approx(80)
    doc = json.loads(Path(f"{out}.win_01.geojson").read_text())
    props = doc["geometry"]["properties"]
    assert doc["catalogId"] == "synth" and doc["zoomLevel"] == 18
    assert props["kind"] == "window" and {"score", "section_mean", "kept_share"} <= set(props)
    tab = read_tsv(f"{out}.rois.tsv")
    assert list(tab.columns) == roimod.WINDOW_COLS and len(tab) == 2
    assert Path(f"{out}.overview.png").exists() and fake_draw[-1]["route"] == "raster"
    gates = {g["key"]: g for g in res["gates"]}
    assert gates["window_min_tissue"]["value"] == 0.8 and gates["window_min_tissue"]["origin"] == "default"
    assert gates["window_step_um"]["class"] == "INHERITED"
    assert calls["hexes"][-1]["model"] == "t12-f6"

    code, p = ca("roi", "detect", "-d", synth, "-m", "t12-f6", "-k", "5", "--shape", "window", "--size", "100,80",
                 "--within-factors", "2", "--min-host", "0.3", "--no-overview", "-o", tmp_path / "within")
    assert code == 0, p.get("message")
    r = p["result"]["rois"][0]
    assert _inside(r["cx"], r["cy"], B_BOX) and r["kept_share"] > 0.9 and r["within_factors"] == "2"
    assert p["result"]["params"]["min_host_used"] == 0.3

    params_file = tmp_path / "p.yaml"
    params_file.write_text(yaml.safe_dump({"roi": {"window_min_host": {"value": 0.3, "class": "TUNED",
                                                                       "source": "tuned here"}}}))
    code, p = ca("roi", "detect", "-d", synth, "-m", "t12-f6", "-k", "5", "--shape", "window", "--size", "100,80",
                 "--within-factors", "2", "--params", params_file, "--no-overview", "-o", tmp_path / "within_p")
    assert code == 0 and {g["key"]: g for g in p["result"]["gates"]}["window_min_host"]["origin"] == "params-file"

    base = ("roi", "detect", "-d", synth, "-m", "t12-f6", "-k", "5", "--no-overview", "-o", tmp_path / "x")
    code, p = ca(*base, "--shape", "window", "--size", "100,80", "--within-factors", "2")
    assert code == 4 and "min_host" in p["message"]                           # tuned: no default
    code, p = ca(*base, "--shape", "window")
    assert code == 4 and "--size" in p["message"]
    assert ca(*base, "--shape", "window", "--size", "100")[0] == 4
    assert ca(*base, "--shape", "window", "--size", "100,80", "--sigma", "5")[0] == 4
    assert ca(*base, "--shape", "window", "--size", "100,80", "--grid", "8")[0] == 4
    assert ca(*base, "--shape", "window", "--size", "100,80", "--min-density", "0.1")[0] == 4
    assert ca(*base, "--shape", "window", "--size", "100,80", "--pick-min-share", "0.2")[0] == 4   # no -g
    assert ca(*base, "--pick-min-share", "0.2")[0] == 4                       # circle, no -g
    assert ca(*base, "--shape", "window", "--size", "100,80", "--min-host", "0.3")[0] == 4
    assert ca(*base, "--size", "100,80")[0] == 4                              # window flag with --shape circle
    assert ca(*base, "--sample", "all")[0] == 4


def test_roi_detect_window_genes(ca, synth, tmp_path, fake_draw):  # noqa: F811
    out = tmp_path / "gw"
    code, p = ca("roi", "detect", "-d", synth, "-m", "t12-f6", "--target", "genes", "-g", "G5,NOPE",
                 "--shape", "window", "--size", "100,100", "--top", "2", "--max-ratio", "100", "-o", out)
    assert code == 0, p.get("message")
    rows = p["result"]["rois"]
    assert len(rows) == 2 and rows[0]["genes"] == "G5" and rows[0]["counts"].startswith("G5:")
    assert np.hypot(rows[0]["cx"] - 250, rows[0]["cy"] - 300) < 20             # the larger planted disk
    assert np.hypot(rows[1]["cx"] - 700, rows[1]["cy"] - 250) < 20             # then the smaller one
    assert rows[0]["score"] > rows[1]["score"] > rows[0]["section_mean"]
    assert p["result"]["params"]["target"] == "genes" and p["result"]["params"]["log_cap"] == 100
    a, b = roimod.load_roi(f"{out}.roi_01.geojson"), roimod.load_roi(f"{out}.roi_02.geojson")
    assert a.geom.intersection(b.geom).area == 0
    props = json.loads(Path(f"{out}.roi_01.geojson").read_text())["geometry"]["properties"]
    assert props["target"] == "genes" and props["genes"] == "G5"
    step = {g["key"]: g for g in p["result"]["gates"]}["window_step_um"]
    assert step["class"] == "CONVENTION" and "50 µm" in step["provenance"]   # not the earlier field pick's own bins

    base = ("roi", "detect", "-d", synth, "-m", "t12-f6", "--shape", "window", "--size", "100,100",
            "--no-overview", "-o", tmp_path / "x")
    assert ca(*base, "--target", "genes", "-g", "G5", "--within-factors", "2")[0] == 4
    assert ca(*base, "--target", "genes", "-g", "G5,G0", "--gene-weights", "1")[0] == 4
    assert ca(*base, "-k", "5", "--gene-weights", "1")[0] == 4
    assert ca(*base, "--target", "genes", "-g", "NOPE")[0] == 4


def test_roi_detect_window_every_sample(ca, tmp_path, monkeypatch):  # noqa: F811
    folder = make_multi(tmp_path / "multi")

    def hexes(ds, *a, **kw):
        shift = 0.0 if ds.sample == "a" else 300.0
        box = (A_BOX[0] - shift, A_BOX[1] - 200, A_BOX[2] - shift, A_BOX[3] - 200)

        def probs(x, y):
            P = np.tile([0.9, 0.05, 0.05], (len(x), 1))
            m = (x >= box[0]) & (x <= box[2]) & (y >= box[1]) & (y <= box[3])
            P[m] = [0.2, 0.75, 0.05]
            return P
        return _hex_frame(3, probs=probs, bounds=(0, 0, 1000, 400))

    patch_loaders(monkeypatch, hexes=hexes)
    out = tmp_path / "ms"
    code, p = ca("roi", "detect", "-d", folder, "-s", "all", "-m", "t12-f3", "-k", "1", "--shape", "window",
                 "--size", "100,100", "--name", "w", "--no-overview", "-o", out)
    assert code == 0, p.get("message")
    res = p["result"]
    assert res["samples"] == ["a", "b"]
    for r, shift in zip(res["results"], (0, 300)):
        row = r["rois"][0]
        assert row["roi_id"] == f"{r['sample']}_w_01"
        assert _inside(row["cx"] + shift, row["cy"] + 200, A_BOX)
        assert Path(f"{out}.{r['sample']}.rois.tsv").exists()
        assert json.loads(Path(f"{out}.{r['sample']}.{row['roi_id']}.geojson").read_text())["catalogId"] == \
            f"toy-multi-{r['sample']}"


# ---------------------------------------------------------------- the fic Route of a Run directory (ADR 0010)

@pytest.fixture
def run_dir(tmp_path, monkeypatch):
    """The synthetic Run directory (tests/data/run: local-run, fic Route), offline, own cache."""
    from cartoagent import tools
    from helpers import run as RUN
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    (tmp_path / "noindex").mkdir()
    monkeypatch.setenv("CARTOAGENT_INDEX_URL", str(tmp_path / "noindex"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_LAMBDA", "AWS_LAMBDA_FUNCTION_NAME", "AWS_LAMBDA_RUNTIME_API"):
        monkeypatch.delenv(v, raising=False)
    tools.configure()
    return RUN.copy_run(tmp_path)


def test_roi_detect_and_show_fic_route(ca, fake_draw, run_dir, tmp_path):  # noqa: F811
    """detect reads the decode through load_decode on the fic Route (tile-op, no PMTiles export) unless --source
    pmtiles; the show overview's punkst map draws the decode's own .bin (--binary, no result set)."""
    base = ("roi", "detect", "-d", run_dir, "-l", "t12-f3", "-k", "0", "--bbox", "0,0,60,30")
    code, p = ca("--dry-run", *base, "-o", tmp_path / "dry")
    assert code == 0, p.get("message")
    cmds = p["result"]["commands"]
    assert cmds and all("tile-op" in c and "export-pmtiles" not in c for c in cmds)
    code, p = ca("--dry-run", *base, "--source", "pmtiles", "-o", tmp_path / "dry2")
    assert code == 0 and "export-pmtiles" in p["result"]["commands"][0]
    code, p = ca("--dry-run", "roi", "detect", "-d", run_dir, "-l", "t12-f3-res1", "-k", "0", "--source",
                 "pmtiles", "-o", tmp_path / "dry3")
    assert code == 4 and "only in the local FICTURE2 output" in p["message"]

    roimod.write_roi(tmp_path / "a.geojson", roimod.circle(20, 20, 5), "a")
    code, p = ca("roi", "show", "-d", run_dir, "-l", "t12-f3", "-r", tmp_path / "a.geojson", "-k", "1",
                 "--bbox", "0,0,60,30", "-o", tmp_path / "s")
    assert code == 0, p.get("message")
    assert p["result"]["params"]["map"] == "punkst" and p["result"]["params"]["route"] == "fic"
    assert fake_draw and all(c["result_set"] is None and c["prefix"].endswith("rep1.t12_f3_pixel") for c in fake_draw)
    rec = json.loads((tmp_path / "s.overview.provenance.json").read_text())["inputs"]["dataset"]
    assert rec["route"] == "fic" and rec["input_kind"] == "local-run" and "fic/samples/rep1/rep1.t12_f3_pixel" in \
        rec["fic_files"]
