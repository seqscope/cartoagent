"""Tests for `draw --mask-roi`, `draw factors --pixel-mode majority`, `--others-as-background` and the
print-sized scale-bar label (`--scalebar-pt` with `--print-width-mm`).

Offline, on small synthetic molecule tables: a tiny local Catalog whose punkst export is pre-placed in the cache
(the chunked majority count reads it; punkst itself is never called), and saved molecule tables (--molecules).
"""

import json

import numpy as np
import pandas as pd
import pytest
import shapely
from PIL import Image
from shapely.geometry import MultiPolygon, Polygon

from cartoagent import colors as colmod, molecules as M, raster as RA, tools
from cartoagent.commands import draw as D
from cartoagent.errors import UserFixableError
from cartoagent.orient import Orient

BOX = (0, 0, 40, 20)
COLORS = {0: (255, 0, 0), 1: (0, 255, 0), 2: (0, 0, 255), 3: (255, 255, 0)}
# x, y, K1, P1 on a 1 µm grid. Pixel (column, row):
#   (2, 3)   3 molecules of label 1 and 1 of label 2            -> label 1
#   (10, 5)  2 of label 1 (P 0.3 + 0.3) and 2 of label 2 (0.9 + 0.8): a tie in the count -> label 2 (higher P)
#   (12, 5)  2 of label 2 (P 0.2 + 0.2) and 2 of label 1 (0.5 + 0.6): the same tie, the other way -> label 1
#   (20, 10) 2 of label 0 and 1 of label 3                      -> label 0, although label 3 is highlighted below
#   (30, 15) 1 of label 3                                       -> label 3
#   (35, 2)  1 molecule without a label                         -> background
MOLS = [(2.2, 3.1, 1, 0.9), (2.5, 3.5, 1, 0.8), (2.9, 3.9, 1, 0.7), (2.4, 3.3, 2, 1.0),
        (10.1, 5.1, 1, 0.3), (10.2, 5.2, 1, 0.3), (10.3, 5.3, 2, 0.9), (10.4, 5.4, 2, 0.8),
        (12.1, 5.1, 2, 0.2), (12.2, 5.2, 2, 0.2), (12.3, 5.3, 1, 0.5), (12.4, 5.4, 1, 0.6),
        (20.5, 10.5, 0, 0.9), (20.6, 10.6, 0, 0.9), (20.7, 10.7, 3, 1.0),
        (30.5, 15.5, 3, 0.6), (35.5, 2.5, -1, 0.0)]


def rgb(path):
    return np.asarray(Image.open(path).convert("RGB")).astype(int)


def px(a, c, r):
    return tuple(int(v) for v in a[r, c])


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    tools.configure()
    return tmp_path / "cache"


def _export_text(mols):
    rows = ["#x\ty\tgene\tcount\tcell_id\tm4-pixel_K1\tm4-pixel_P1"]
    rows += [f"{x}\t{y}\tA\t1\tc1\t{'' if k < 0 else k}\t{'' if k < 0 else p}" for x, y, k, p in mols]
    return "\n".join(rows) + "\n"


@pytest.fixture
def synth(tmp_path, cache):
    """A local Catalog with one decode model (m4, colours red / green / blue / yellow) whose export of BOX is in
    the cache, a saved molecule table of the same molecules, and no tool to run."""
    from cartoagent.dataset import open_dataset
    d = tmp_path / "synth"
    d.mkdir()
    (d / "genes_all.pmtiles").write_bytes(b"")
    (d / "m4-rgb.tsv").write_text("Name\tColor_index\tR\tG\tB\n" + "".join(
        f"{k}\t{k}\t{r / 255}\t{g / 255}\t{b / 255}\n" for k, (r, g, b) in COLORS.items()))
    (d / "genes_bin_counts.json").write_text(json.dumps([{"gene": "A", "count": len(MOLS), "bin": 1}]))
    (d / "catalog.yaml").write_text(
        "id: synth\nassets:\n  sge:\n    all: genes_all.pmtiles\n    counts: genes_bin_counts.json\n  factors:\n"
        "  - id: m4\n    decode_id: m4-pixel\n    rgb: m4-rgb.tsv\n")
    ds = open_dataset(str(d), model="m4")
    (reg,) = M.regions(bbox=BOX)
    rdir = cache / "extracts" / M.dataset_key(ds) / M.safe_name(ds.sample) / reg.key
    rdir.mkdir(parents=True)
    (rdir / "genes_all.tsv").write_text(_export_text(MOLS))
    (rdir / "genes_all.index").write_bytes(b"")
    saved = tmp_path / "mol.tsv"
    pd.DataFrame([{"x": x, "y": y, "gene": "A", "count": 1, "m4_K1": k, "m4_P1": p} for x, y, k, p in MOLS]
                 ).to_csv(saved, sep="\t", index=False)
    return d, saved


@pytest.fixture
def no_tools(monkeypatch):
    """The per-pixel majority and the mask never run an external tool."""
    def run(cmd, **kw):
        raise AssertionError(f"unexpected tool call: {cmd}")
    monkeypatch.setattr(D.tools, "run", run)


def _args(d, *extra):
    return ["draw", "factors", "-d", str(d), "-m", "m4", "--bbox", *map(str, BOX), "--scale", "1", *extra]


# ---------------------------------------------------------------- the per-pixel majority count (pure)

def test_majority_raster_rule_and_chunks(monkeypatch):
    x, y, k, p = (np.array(v) for v in zip(*MOLS))
    whole = RA.MajorityRaster(0, 0, 1, 40, 20)
    whole.add(x, y, k, p)
    lab, stats = whole.labels()
    assert lab.shape == (20, 40)
    assert lab[3, 2] == 1 and lab[5, 10] == 2 and lab[5, 12] == 1 and lab[10, 20] == 0 and lab[15, 30] == 3
    assert lab[2, 35] == -1 and (lab >= 0).sum() == 5
    assert stats == {"n_pixels_labeled": 5, "n_pixels_mixed": 4, "n_pixels_tied": 2}
    assert whole.n_seen == len(MOLS) and whole.n_counted == len(MOLS) - 1
    # the same answer whatever the chunking and the order of the molecules, also when parts are merged early
    monkeypatch.setattr(RA, "MAJORITY_CHUNK", 2)
    order = np.random.default_rng(0).permutation(len(MOLS))
    parts = RA.MajorityRaster(0, 0, 1, 40, 20)
    for i in range(0, len(order), 3):
        j = order[i:i + 3]
        parts.add(x[j], y[j], k[j], p[j])
    assert np.array_equal(parts.labels()[0], lab)
    # a full tie (count and summed probability) goes to the smaller label; out-of-grid molecules are not counted
    t = RA.MajorityRaster(0, 0, 1, 4, 4)
    t.add([0.5, 0.5, 9.0, -0.5], [0.5, 0.5, 0.5, 0.5], [3, 2, 1, 1], [0.5, 0.5, 1, 1])
    assert t.labels()[0][0, 0] == 2 and t.n_counted == 2
    with pytest.raises(UserFixableError):
        t.add([0.5], [0.5], [RA.LABEL_SPAN], [1.0])


def test_majority_raster_against_a_plain_count():
    rng = np.random.default_rng(3)
    n = 20000
    x, y = rng.uniform(0, 30, n), rng.uniform(0, 20, n)
    k = rng.integers(-1, 5, n)
    p = np.round(rng.uniform(0.1, 1, n), 2)
    mr = RA.MajorityRaster(0, 0, 2, 15, 10)
    for i in range(0, n, 3000):
        mr.add(x[i:i + 3000], y[i:i + 3000], k[i:i + 3000], p[i:i + 3000])
    lab = mr.labels()[0]
    t = pd.DataFrame({"c": (x // 2).astype(int), "r": (y // 2).astype(int), "k": k, "p": p})
    g = t[t.k >= 0].groupby(["r", "c", "k"]).agg(n=("p", "size"), ps=("p", "sum")).reset_index()
    g["ps"] = g["ps"].round(6)
    best = g.sort_values(["r", "c", "n", "ps", "k"], ascending=[True, True, False, False, True]).groupby(["r", "c"]).head(1)
    want = np.full((10, 15), -1)
    want[best.r, best.c] = best.k
    assert np.array_equal(lab, want)


# ---------------------------------------------------------------- polygon mask (pure)

@pytest.mark.parametrize("spec,deg", [("raw", None), ("yup", None), ("yup+rot90", None), ("raw", 30.0),
                                      ("yup", 211.0)])
def test_polygon_mask_matches_point_in_polygon(spec, deg):
    poly = Polygon([(3.3, 2.1), (33.7, 4.2), (36.2, 16.9), (20.1, 9.3), (6.4, 18.2)],
                   holes=[[(10.2, 6.1), (14.9, 6.3), (12.5, 10.7)]])
    geom = MultiPolygon([poly, Polygon([(37.2, 0.4), (39.6, 0.4), (39.6, 3.1)])])
    place = Orient.parse(spec, deg).place(0, 0, 0.5, 80, 40)
    W, H = place.size
    mask = RA.polygon_mask(geom, place.to_px, W, H)
    cc, rr = np.meshgrid(np.arange(W) + 0.5, np.arange(H) + 0.5)
    ux, uy = place.to_um(cc, rr)
    want = shapely.contains_xy(geom, ux, uy)
    clear = shapely.distance(geom.boundary, shapely.points(ux, uy)) > 1e-6     # a centre on the outline: either
    assert mask.shape == (H, W) and mask.sum() > 500 and (~clear).sum() < 5
    assert np.array_equal(mask[clear], want[clear])


# ---------------------------------------------------------------- CLI: --pixel-mode majority

def test_cli_majority_pixel_is_exactly_the_winning_colour(synth, no_tools, tmp_path, run_json):
    d, saved = synth
    for name, extra in (("export", []), ("saved", ["--molecules", str(saved)]), ("table", ["--source", "table"])):
        code, res = run_json(*_args(d, "--pixel-mode", "majority", *extra, "-o", str(tmp_path / name)))
        assert code == 0, res.get("message")
        (img,) = res["result"]["images"]
        a = rgb(img["path"])
        assert a.shape == (20, 40, 3)
        assert px(a, 2, 3) == COLORS[1]                      # 3 molecules of label 1, 1 of label 2
        assert px(a, 10, 5) == COLORS[2] and px(a, 12, 5) == COLORS[1]      # ties: the higher summed probability
        assert px(a, 20, 10) == COLORS[0] and px(a, 30, 15) == COLORS[3]
        assert px(a, 35, 2) == (0, 0, 0) and a.any(axis=2).sum() == 5
        assert img["pixel_mode"] == "majority" and "most frequent" in img["pixel_rule"]
        assert img["n_pixels_mixed"] == 4 and img["n_pixels_tied"] == 2 and img["n_labeled"] == 16
        assert img["route"] == ("pmtiles" if name == "export" else "table")
        assert json.loads(open(img["path"] + ".json").read())["pixel_mode"] == "majority"
        prov = json.loads(open(res["result"]["provenance"]).read())
        assert prov["params"]["pixel_mode"] == "majority"
        assert prov["notes"]["images"][0]["pixel_mode"] == "majority"


def test_cli_majority_reads_the_export_in_chunks(synth, no_tools, tmp_path, run_json, monkeypatch):
    d, _ = synth
    code, res = run_json(*_args(d, "--pixel-mode", "majority", "-o", str(tmp_path / "one")))
    monkeypatch.setattr(RA, "MAJORITY_CHUNK", 3)
    seen = []
    real = D._export_chunks

    def spy(*a, **k):
        for part in real(*a, **k):
            seen.append(len(part[0]))
            yield part
    monkeypatch.setattr(D, "_export_chunks", spy)
    code2, res2 = run_json(*_args(d, "--pixel-mode", "majority", "-o", str(tmp_path / "many")))
    assert code == code2 == 0 and max(seen) == 3 and sum(seen) == len(MOLS)
    assert np.array_equal(rgb(res["result"]["images"][0]["path"]), rgb(res2["result"]["images"][0]["path"]))


def test_pixel_mode_choice_and_errors(synth, tmp_path, run_json):
    d, _ = synth
    assert D.pixel_mode_for() == "blend" and D.pixel_mode_for(top_only=True) == "top"
    assert D.pixel_mode_for("majority", top_only=True) == "majority"
    assert D.pixel_mode_for(island_smooth=2) == "island-smooth"
    assert D.pixel_mode_for(others_as_background=True) == "majority"
    assert D.pixel_mode_for(island_smooth=1, others_as_background=True) == "island-smooth"
    for kw in ({"pixel_mode": "majority", "island_smooth": 1}, {"pixel_mode": "blend", "top_only": True},
               {"pixel_mode": "top", "others_as_background": True}, {"pixel_mode": "nope"}):
        with pytest.raises(UserFixableError):
            D.pixel_mode_for(**kw)
    code, res = run_json(*_args(d, "--pixel-mode", "majority", "--island-smooth", "2", "-o", str(tmp_path / "x")))
    assert code == 4 and "--island-smooth" in res["message"]
    code, res = run_json(*_args(d, "--others-as-background", "-o", str(tmp_path / "x")))
    assert code == 4 and "--channels" in res["message"]
    code, res = run_json(*_args(d, "--channels", "3", "--others", "#404040", "--others-as-background",
                                "-o", str(tmp_path / "x")))
    assert code == 4 and "one of them" in res["message"]


def test_help_says_what_top_only_does(capsys):
    from cartoagent.cli import build_parser
    with pytest.raises(SystemExit):
        build_parser().parse_args(["draw", "factors", "--help"])
    text = " ".join(capsys.readouterr().out.split())
    assert "not the majority label of the pixel" in text and "--pixel-mode" in text
    assert "--others-as-background" in text and "--mask-roi" in text and "--scalebar-pt" in text
    assert "shorter image side / 22" in text and "example:" in text


# ---------------------------------------------------------------- CLI: highlight panels

def test_cli_others_as_background_keeps_pixel_ownership(synth, no_tools, tmp_path, run_json):
    d, _ = synth
    gold = (255, 208, 0)
    # --channels alone (as punkst --channel-list): the other labels are dropped first, so label 3 is drawn in
    # pixel (20, 10), which label 0 wins in the full map
    code, res = run_json(*_args(d, "--pixel-mode", "majority", "--channels", "3", "--colors", "#ffd000",
                                "-o", str(tmp_path / "alone")))
    assert code == 0, res.get("message")
    a = rgb(res["result"]["images"][0]["path"])
    assert px(a, 20, 10) == gold and px(a, 30, 15) == gold and a.any(axis=2).sum() == 2
    assert "only the --channels labels compete" in res["result"]["images"][0]["competition"]
    # --others-as-background: every label competes; the pixel label 0 wins is background although the highlighted
    # label 3 has a molecule there
    code, res = run_json(*_args(d, "--channels", "3", "--colors", "#ffd000", "--others-as-background",
                                "-o", str(tmp_path / "bg")))
    assert code == 0, res.get("message")
    (img,) = res["result"]["images"]
    b = rgb(img["path"])
    assert px(b, 20, 10) == (0, 0, 0) and px(b, 30, 15) == gold and b.any(axis=2).sum() == 1
    assert img["pixel_mode"] == "majority" and img["others_as_background"] is True
    assert img["n_pixels_highlighted"] == 1 and img["n_pixels_others"] == 4
    side = json.loads(open(img["path"] + ".json").read())
    assert side["others_as_background"] is True and side["pixel_mode"] == "majority"
    assert list(pd.read_csv(res["result"]["legend"], sep="\t")["K"]) == [3]
    # --others COLOR in majority mode: the same owners, the losers in COLOR; never a blend
    code, res = run_json(*_args(d, "--pixel-mode", "majority", "--channels", "3", "--colors", "#ffd000",
                                "--others", "#404040", "-o", str(tmp_path / "oth")))
    assert code == 0, res.get("message")
    c = rgb(res["result"]["images"][0]["path"])
    assert px(c, 20, 10) == (64, 64, 64) and px(c, 30, 15) == gold and px(c, 2, 3) == (64, 64, 64)
    assert {tuple(v) for v in c.reshape(-1, 3)} == {(0, 0, 0), (64, 64, 64), gold}
    # the highlight panel owns exactly the pixels label 3 owns in the full majority map
    code, res = run_json(*_args(d, "--pixel-mode", "majority", "-o", str(tmp_path / "full")))
    full = rgb(res["result"]["images"][0]["path"])
    assert np.array_equal((full == COLORS[3]).all(axis=2), (b == gold).all(axis=2))


def test_others_as_background_with_island_smooth_goes_to_punkst(synth, tmp_path, run_json, monkeypatch):
    """With --island-smooth punkst counts and smooths every label; the others get black in its colour table."""
    d, _ = synth
    calls = []

    def run(cmd, **kw):
        cmd = [str(c) for c in cmd]
        calls.append((cmd, open(cmd[cmd.index("--in-color") + 1]).read() if "--in-color" in cmd else None))
        Image.new("RGB", (40, 20), (0, 0, 0)).save(cmd[cmd.index("--out") + 1])
    monkeypatch.setattr(D.tools, "run", run)
    code, res = run_json(*_args(d, "--channels", "3", "--others-as-background", "--island-smooth", "1",
                                "-o", str(tmp_path / "s")))
    assert code == 0, res.get("message")
    cmd, table = calls[-1]
    assert "--island-smooth" in cmd and "--top-only" in cmd and "--channel-list" not in cmd
    rows = [ln.split("\t")[:3] for ln in table.strip().splitlines()[1:]]          # R G B of labels 0..3
    assert rows[:3] == [["0", "0", "0"]] * 3 and rows[3] == ["255", "255", "0"]
    assert res["result"]["images"][0]["pixel_mode"] == "island-smooth"


# ---------------------------------------------------------------- CLI: --mask-roi

def _mask_file(tmp_path, name="m.geojson"):
    poly = Polygon([(4.3, 1.2), (33.6, 2.4), (36.1, 17.2), (18.4, 11.6), (6.2, 18.7)])
    p = tmp_path / name
    p.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": "region"}, "geometry": shapely.geometry.mapping(poly)}]}))
    return p, poly


def _dense_table(tmp_path, box=(0, 0, 40, 20)):
    """A molecule in every 0.5 µm cell of the box, so that every pixel of any draw of it is coloured."""
    xs, ys = np.meshgrid(np.arange(box[0] + 0.25, box[2], 0.5), np.arange(box[1] + 0.25, box[3], 0.5))
    k = (xs.ravel() // 10).astype(int) % 4
    t = pd.DataFrame({"x": xs.ravel(), "y": ys.ravel(), "gene": "A", "count": 1, "m4_K1": k, "m4_P1": 1.0})
    p = tmp_path / "dense.tsv"
    t.to_csv(p, sep="\t", index=False)
    return p


def _inside(side, poly):
    """Pixel-centre-in-polygon mask of an image from its sidecar's own pixel -> µm map (independent of the
    scan-line code)."""
    W, H = side["size"]
    m = np.array(side["orient"]["px_to_um"])
    cc, rr = np.meshgrid(np.arange(W) + 0.5, np.arange(H) + 0.5)
    return shapely.contains_xy(poly, m[0, 0] * cc + m[0, 1] * rr + m[0, 2], m[1, 0] * cc + m[1, 1] * rr + m[1, 2])


@pytest.mark.parametrize("extra", [
    [],                                                        # frame = the polygon's bounding box
    ["--bbox", "0", "0", "40", "20"],                          # one shared frame for several masked panels
    ["--bbox", "0", "0", "40", "20", "--orient", "yup+rot90"],
    ["--bbox", "0", "0", "40", "20", "--orient", "yup", "--rotate-deg", "25"],
    ["--pad", "2", "--orient", "rot180", "--fill-empty", "2"],
], ids=["own-frame", "bbox", "bbox-yup-rot90", "bbox-free-rotation", "pad-rot180-fill"])
def test_cli_mask_roi_everything_outside_is_background(synth, no_tools, tmp_path, run_json, extra):
    d, _ = synth
    dense = _dense_table(tmp_path)
    mask, poly = _mask_file(tmp_path)
    code, res = run_json("draw", "factors", "-d", str(d), "-m", "m4", "--molecules", str(dense), "--scale", "0.5",
                         "--pixel-mode", "majority", "--mask-roi", str(mask), *extra, "-o", str(tmp_path / "o"))
    assert code == 0, res.get("message")
    (img,) = res["result"]["images"]
    a = rgb(img["path"])
    side = json.loads(open(img["path"] + ".json").read())
    inside = _inside(side, poly)
    assert a.shape[:2] == inside.shape and inside.sum() > 1000 and (~inside).sum() > 200
    assert not a[~inside].any()                                # every pixel outside the polygon: exactly background
    assert a[inside].any(axis=1).all()                         # and nothing inside was lost
    assert side["mask_roi"]["names"] == ["region"] and side["mask_roi"]["n_pixels_inside"] == int(inside.sum())
    assert side["mask_roi"]["file"] == str(mask) and "centre" in side["mask_roi"]["rule"]
    prov = json.loads(open(res["result"]["provenance"]).read())
    assert prov["inputs"]["mask_roi"]["file"] == str(mask) and prov["inputs"]["mask_roi"]["rois"][0]["name"] == "region"
    assert prov["params"]["mask_roi"] == str(mask) and prov["notes"]["images"][0]["mask_roi"]["hashes"]
    if "--bbox" in extra:
        assert side["bounds"] == [0, 0, 40, 20]
    else:
        pad = 2 if "--pad" in extra else 0
        b = poly.bounds
        assert side["bounds"] == [np.floor((b[0] - pad) * 2) / 2, np.floor((b[1] - pad) * 2) / 2,
                                  np.ceil((b[2] + pad) * 2) / 2, np.ceil((b[3] + pad) * 2) / 2]


def test_cli_masked_panels_share_one_frame(synth, no_tools, tmp_path, run_json):
    """Two masks, one --bbox: the same frame, each panel empty outside its own polygon, together the full map."""
    d, _ = synth
    dense = _dense_table(tmp_path)
    left, right = Polygon([(0, 0), (20, 0), (20, 20), (0, 20)]), Polygon([(20, 0), (40, 0), (40, 20), (20, 20)])
    imgs = []
    for name, poly in (("left", left), ("right", right)):
        f = tmp_path / f"{name}.geojson"
        f.write_text(json.dumps({"type": "Feature", "properties": {"name": name},
                                 "geometry": shapely.geometry.mapping(poly)}))
        code, res = run_json("draw", "factors", "-d", str(d), "-m", "m4", "--molecules", str(dense), "--scale", "1",
                             "--pixel-mode", "majority", "--bbox", "0", "0", "40", "20", "--mask-roi", str(f),
                             "-o", str(tmp_path / name))
        assert code == 0, res.get("message")
        imgs.append(rgb(res["result"]["images"][0]["path"]))
    code, res = run_json("draw", "factors", "-d", str(d), "-m", "m4", "--molecules", str(dense), "--scale", "1",
                         "--pixel-mode", "majority", "--bbox", "0", "0", "40", "20", "-o", str(tmp_path / "full"))
    full = rgb(res["result"]["images"][0]["path"])
    assert imgs[0].shape == imgs[1].shape == full.shape == (20, 40, 3)
    assert not imgs[0][:, 20:].any() and not imgs[1][:, :20].any()
    assert np.array_equal(imgs[0] + imgs[1], full)


def test_mask_applies_to_tool_drawn_maps_and_other_backgrounds(tmp_path):
    """apply_mask on any PNG (what punkst / spatula / go-pmtiles wrote), with a white background and with alpha."""
    fr = D.make_frame((0, 0, 40, 20), scale=0.5)
    poly = Polygon([(5, 5), (30, 5), (30, 15), (5, 15)])
    p = tmp_path / "a.png"
    Image.new("RGB", fr.size, (200, 10, 10)).save(p)
    rec = D.apply_mask(p, poly, fr, background=(255, 255, 255))
    a = rgb(p)
    assert (a[10:30, 10:60] == (200, 10, 10)).all() and (a[:10] == 255).all() and (a[:, 60:] == 255).all()
    assert rec["n_pixels_inside"] == 50 * 20 and rec["background"] == "#ffffff" and rec["n_pixels_cleared"] == 80 * 40 - 1000
    q = tmp_path / "b.png"
    Image.new("RGBA", fr.size, (10, 200, 10, 0)).save(q)
    D.apply_mask(q, poly, fr)
    b = np.asarray(Image.open(q))
    assert b.shape[2] == 4 and tuple(b[0, 0]) == (0, 0, 0, 255) and tuple(b[20, 20]) == (10, 200, 10, 0)
    assert D._background_rgb({"background": [255, 255, 255]}) == (255, 255, 255)
    assert D._background_rgb({"disc": {"background": "#102030"}}) == (16, 32, 48) and D._background_rgb({}) == (0, 0, 0)


def test_cli_mask_with_tool_route_and_outline(synth, tmp_path, run_json, monkeypatch):
    """A punkst-drawn map (stand-in: all red) is masked the same way; --outline without --roi outlines the mask."""
    d, _ = synth
    mask, poly = _mask_file(tmp_path)

    def run(cmd, **kw):
        cmd = [str(c) for c in cmd]
        Image.new("RGB", (40, 20), (255, 0, 0)).save(cmd[cmd.index("--out") + 1])
    monkeypatch.setattr(D.tools, "run", run)
    code, res = run_json(*_args(d, "--top-only", "--mask-roi", str(mask), "-o", str(tmp_path / "t")))
    assert code == 0, res.get("message")
    (img,) = res["result"]["images"]
    a = rgb(img["path"])
    inside = _inside(json.loads(open(img["path"] + ".json").read()), poly)
    assert (a[inside] == (255, 0, 0)).all() and not a[~inside].any() and img["pixel_mode"] == "top"
    code, res = run_json(*_args(d, "--top-only", "--mask-roi", str(mask), "--outline", "-o", str(tmp_path / "u")))
    assert code == 0 and (rgb(res["result"]["images"][0]["path"]) == 255).all(axis=2).sum() > 40
    code, res = run_json(*_args(d, "--top-only", "--mask-roi", str(tmp_path / "missing.geojson"),
                                "-o", str(tmp_path / "v")))
    assert code == 4


# ---------------------------------------------------------------- scale-bar label in print units

def _label_rows(a, bar_top):
    """Rows above the bar that hold label pixels (white on black)."""
    rows = np.flatnonzero((a[:bar_top - 1] == 255).all(axis=2).any(axis=1))
    return int(rows.min()), int(rows.max())


def test_scalebar_label_size_rule():
    assert D.scalebar_label_px((2000, 2000)) == round(2000 / 22) and D.scalebar_label_px((100, 60)) == 10
    # the default follows the image, not the page: about 4.6 pt on a square map printed 35 mm wide
    assert D.scalebar_label_pt(D.scalebar_label_px((2000, 2000)), 2000, 35) == pytest.approx(4.5, abs=0.15)
    px7 = D.scalebar_label_px((2000, 1200), 7, 35)
    assert px7 == pytest.approx(7 * (25.4 / 72) * 2000 / 35, abs=0.01)
    assert D.scalebar_label_pt(px7, 2000, 35) == pytest.approx(7, abs=0.001)
    assert D.scalebar_label_pt(D.scalebar_label_px((800, 800), 5, 20), 800, 20) == pytest.approx(5, abs=0.01)
    for bad in ((7, None), (None, 35), (0, 35), (7, -1)):
        with pytest.raises(UserFixableError):
            D.scalebar_label_px((100, 100), *bad)


def test_scalebar_label_has_the_requested_point_size(tmp_path):
    """Measured on the pixels: the label is as high as the same text set in a 7 pt (and a 5 pt) font is on a page
    where the 2000 px image is 35 mm wide."""
    from matplotlib import font_manager
    from PIL import ImageFont
    fr = D.make_frame((0, 0, 2000, 1200), scale=1)
    heights = {}
    for pt in (5, 7):
        p = tmp_path / f"bar{pt}.png"
        Image.new("RGB", fr.size).save(p)
        lpx = D.scalebar_label_px(fr.size, pt, 35)
        D.add_scalebar(p, fr, 500, label_px=lpx)
        a = rgb(p)
        side = min(fr.size)
        bar_top = fr.height - max(4, round(side * 0.04)) - max(2, round(side / 80))
        top, bottom = _label_rows(a, bar_top)
        heights[pt] = bottom - top + 1
        # height of the text at exactly `pt` points: pt x 0.3528 mm x (2000 px / 35 mm), times the height of
        # this text per unit of font size (measured from the typeface itself at a large size)
        big = ImageFont.truetype(font_manager.findfont("DejaVu Sans"), 1000)
        ink = (big.getbbox("500 µm")[3] - big.getbbox("500 µm")[1]) / 1000
        want = pt * (25.4 / 72) * (2000 / 35) * ink
        assert heights[pt] == pytest.approx(want, abs=2), (pt, heights[pt], want)
    assert heights[7] / heights[5] == pytest.approx(7 / 5, abs=0.05)
    # without the option: the old rule, a font of (shorter side / 22) px, whatever the print width
    p = tmp_path / "old.png"
    Image.new("RGB", fr.size).save(p)
    D.add_scalebar(p, fr, 500)
    top, bottom = _label_rows(rgb(p), bar_top)
    assert bottom - top + 1 == pytest.approx(round(1200 / 22) * ink, abs=2)


def test_cli_scalebar_pt(synth, no_tools, tmp_path, run_json):
    d, saved = synth
    base = ["draw", "factors", "-d", str(d), "-m", "m4", "--molecules", str(saved), "--bbox", "0", "0", "40", "20",
            "--scale", "0.05", "--pixel-mode", "majority", "--scalebar", "10"]
    code, res = run_json(*base, "--scalebar-pt", "7", "--print-width-mm", "35", "-o", str(tmp_path / "a"))
    assert code == 0, res.get("message")
    (img,) = res["result"]["images"]
    bar = img["scalebar"]
    assert bar["label_pt"] == pytest.approx(7, abs=0.01) and bar["print_width_mm"] == 35
    assert bar["label_px"] == pytest.approx(7 * (25.4 / 72) * 800 / 35, abs=0.01)
    assert json.loads(open(img["path"] + ".json").read())["scalebar"]["label_pt_requested"] == 7
    # after --orient rot90 the printed width is the displayed width (400 px), so the label is half as many pixels
    code, res = run_json(*base, "--scalebar-pt", "7", "--print-width-mm", "35", "--orient", "rot90",
                         "-o", str(tmp_path / "r"))
    assert code == 0 and res["result"]["images"][0]["scalebar"]["label_px"] == pytest.approx(bar["label_px"] / 2, abs=0.01)
    # default: unchanged, and no print keys
    code, res = run_json(*base, "-o", str(tmp_path / "b"))
    assert code == 0 and res["result"]["images"][0]["scalebar"] == {"tissue_um": 10.0, "units": 10.0}
    plain = rgb(res["result"]["images"][0]["path"])
    assert not np.array_equal(plain, rgb(img["path"]))
    for extra, word in ((["--scalebar-pt", "7"], "--print-width-mm"), (["--print-width-mm", "35"], "--scalebar-pt")):
        code, res = run_json(*base, *extra, "-o", str(tmp_path / "c"))
        assert code == 4 and word in res["message"]
    code, res = run_json("draw", "factors", "-d", str(d), "-m", "m4", "--molecules", str(saved), "--bbox", "0", "0",
                         "40", "20", "--scale", "1", "--pixel-mode", "majority", "--scalebar-pt", "7",
                         "--print-width-mm", "35", "-o", str(tmp_path / "e"))
    assert code == 4 and "--scalebar UM" in res["message"]


# ---------------------------------------------------------------- review additions

def test_majority_tie_does_not_depend_on_the_order_of_the_molecules():
    """Two labels with the same count and the same summed probability (0.1 + 0.2 + 0.3 = 0.3 + 0.2 + 0.1): a
    floating-point sum differs in its last bit with the order, which must not decide the tie. Probabilities are
    summed as whole millionths, so the smaller label wins whatever the order and the chunks."""
    assert (0.1 + 0.2) + 0.3 != 0.1 + (0.2 + 0.3)              # the trap
    k = np.array([5, 5, 5, 4, 4, 4])
    p = np.array([0.1, 0.2, 0.3, 0.3, 0.2, 0.1])
    for order in ([0, 1, 2, 3, 4, 5], [2, 1, 0, 5, 4, 3], [3, 0, 4, 1, 5, 2], [5, 4, 3, 2, 1, 0]):
        for step in (1, 2, 6):
            mr = RA.MajorityRaster(0, 0, 1, 2, 2)
            for i in range(0, 6, step):
                j = order[i:i + step]
                mr.add(np.full(len(j), 0.5), np.full(len(j), 0.5), k[j], p[j])
            lab, stats = mr.labels()
            assert lab[0, 0] == 4 and stats["n_pixels_tied"] == 1, (order, step)
    rng = np.random.default_rng(11)
    n = 60000
    x, y = rng.uniform(0, 40, n), rng.uniform(0, 30, n)
    kk, pp = rng.integers(0, 6, n), rng.uniform(0.1, 1, n).round(2)

    def count(order, chunk):
        mr = RA.MajorityRaster(0, 0, 1, 40, 30)
        for i in range(0, n, chunk):
            j = order[i:i + chunk]
            mr.add(x[j], y[j], kk[j], pp[j])
        return mr.labels()[0]
    assert np.array_equal(count(np.arange(n), 25000), count(rng.permutation(n), 7000))


def test_majority_three_labels_ties_and_frame_edges():
    mr = RA.MajorityRaster(10, 5, 2, 4, 3)                      # x 10..18, y 5..11, 2 µm pixels
    rows = [  # x, y, k, p
        (10.0, 5.0, 7, 0.5),                                    # exactly on the lower-left corner: pixel (0, 0)
        (18.0, 6.0, 1, 1.0), (12.0, 11.0, 1, 1.0),              # exactly on xmax / ymax: outside
        (9.999, 6.0, 1, 1.0), (12.0, 4.999, 1, 1.0),            # just below xmin / ymin: outside (not pixel 0)
        (17.999, 10.999, 3, 0.2),                               # the last pixel (3, 2)
        # pixel (1, 1): labels 2, 5, 9 with 2 molecules each; 5 has the highest summed probability
        (12.1, 7.1, 2, 0.4), (12.2, 7.2, 2, 0.4), (12.3, 7.3, 5, 0.5), (12.4, 7.4, 5, 0.4),
        (12.5, 7.5, 9, 0.3), (12.6, 7.6, 9, 0.3),
        # pixel (2, 1): labels 8, 6, 3 with one molecule and the same probability each: the smallest label
        (14.1, 7.1, 8, 0.5), (14.2, 7.2, 6, 0.5), (14.3, 7.3, 3, 0.5),
        # pixel (3, 0): 3 labels, a clear winner by count although its probabilities are the lowest
        (16.1, 5.1, 4, 0.1), (16.2, 5.2, 4, 0.1), (16.3, 5.3, 2, 1.0), (16.4, 5.4, 0, 1.0),
    ]
    x, y, k, p = (np.array(v) for v in zip(*rows))
    mr.add(x, y, k, p)
    lab, stats = mr.labels()
    want = np.full((3, 4), -1)
    want[0, 0], want[2, 3], want[1, 1], want[1, 2], want[0, 3] = 7, 3, 5, 3, 4
    assert np.array_equal(lab, want)
    assert mr.n_counted == len(rows) - 4
    assert stats == {"n_pixels_labeled": 5, "n_pixels_mixed": 3, "n_pixels_tied": 2}


def _brute_majority(t, xmin, ymin, s, W, H):
    """Label image by a plain group-by (count, then summed probability, then the smaller label)."""
    c, r = np.floor((t.x - xmin) / s).astype(int), np.floor((t.y - ymin) / s).astype(int)
    ok = (t.k >= 0) & (c >= 0) & (c < W) & (r >= 0) & (r < H)
    g = pd.DataFrame({"c": c[ok], "r": r[ok], "k": t.k[ok], "p": np.rint(t.p[ok] * 1e6)})
    g = g.groupby(["r", "c", "k"]).agg(n=("p", "size"), ps=("p", "sum")).reset_index()
    best = g.sort_values(["r", "c", "n", "ps", "k"], ascending=[True, True, False, False, True]
                         ).groupby(["r", "c"]).head(1)
    img = np.zeros((H, W, 3), dtype=int)
    for kk, col in COLORS.items():
        sel = best[best.k == kk]
        img[sel.r, sel.c] = col
    return img


@pytest.mark.parametrize("extra", [[], ["--orient", "yup+rot90"], ["--orient", "yup", "--rotate-deg", "30"],
                                   ["--rotate-deg", "211"]], ids=["raw", "yup-rot90", "yup-30", "211"])
def test_cli_majority_with_bbox_rotation_and_a_mask_with_a_hole(synth, no_tools, tmp_path, run_json, extra):
    """Everything together on a table that is larger than the frame: a --bbox inside it, a mask of two polygons
    (one with a hole), an orientation. Each displayed pixel shows the majority label of the frame pixel under
    its centre when the centre is inside the mask, and background otherwise."""
    d, _ = synth
    rng = np.random.default_rng(5)
    n = 30000
    t = pd.DataFrame({"x": rng.uniform(-5, 65, n), "y": rng.uniform(-5, 45, n), "k": rng.integers(0, 4, n),
                      "p": rng.uniform(0.2, 1, n).round(3)})
    t.loc[rng.random(n) < 0.05, "k"] = -1
    saved = tmp_path / "wide.tsv"
    pd.DataFrame({"x": t.x, "y": t.y, "gene": "A", "count": 1, "m4_K1": t.k, "m4_P1": t.p}
                 ).to_csv(saved, sep="\t", index=False)
    geom = MultiPolygon([
        Polygon([(12.3, 7.1), (47.7, 9.2), (48.2, 33.9), (30.1, 22.4), (14.4, 31.2)],
                holes=[[(20.2, 12.1), (26.9, 12.3), (23.5, 18.7)]]),
        Polygon([(45.2, 5.4), (49.9, 5.4), (49.9, 8.1)])])
    mask = tmp_path / "holes.geojson"
    mask.write_text(json.dumps({"type": "Feature", "properties": {"name": "holes"},
                                "geometry": shapely.geometry.mapping(geom)}))
    code, res = run_json("draw", "factors", "-d", str(d), "-m", "m4", "--molecules", str(saved), "--bbox", "10", "5",
                         "50", "35", "--scale", "0.5", "--pixel-mode", "majority", "--mask-roi", str(mask), *extra,
                         "-o", str(tmp_path / "o"))
    assert code == 0, res.get("message")
    (img,) = res["result"]["images"]
    a = rgb(img["path"])
    side = json.loads(open(img["path"] + ".json").read())
    assert side["bounds"] == [10, 5, 50, 35]
    W, H = side["size"]
    m = np.array(side["orient"]["px_to_um"])
    cc, rr = np.meshgrid(np.arange(W) + 0.5, np.arange(H) + 0.5)
    ux, uy = m[0, 0] * cc + m[0, 1] * rr + m[0, 2], m[1, 0] * cc + m[1, 1] * rr + m[1, 2]
    inside = shapely.contains_xy(geom, ux, uy)
    clear = shapely.distance(geom.boundary, shapely.points(ux, uy)) > 1e-6
    full = _brute_majority(t, 10, 5, 0.5, 80, 60)
    c0, r0 = np.floor((ux - 10) / 0.5).astype(int), np.floor((uy - 5) / 0.5).astype(int)
    ok = inside & (c0 >= 0) & (c0 < 80) & (r0 >= 0) & (r0 < 60)
    want = np.zeros_like(a)
    want[ok] = full[r0[ok], c0[ok]]
    assert inside.sum() > 2000 and (~inside).sum() > 2000 and (~clear).sum() < 5
    assert np.array_equal(a[clear], want[clear])
    assert not a[~inside & clear].any()                       # the hole and everything outside: background


def test_cli_mask_outside_the_frame_warns(synth, no_tools, tmp_path, run_json, capsys):
    d, saved = synth
    far = tmp_path / "far.geojson"
    far.write_text(json.dumps({"type": "Feature", "properties": {"name": "far"}, "geometry": shapely.geometry.mapping(
        Polygon([(200, 200), (210, 200), (210, 210)]))}))
    code, res = run_json(*_args(d, "--pixel-mode", "majority", "--mask-roi", str(far), "-o", str(tmp_path / "far")))
    assert code == 0, res.get("message")
    (img,) = res["result"]["images"]
    assert not rgb(img["path"]).any()
    assert "does not overlap" in img["mask_roi"]["warning"] and img["mask_roi"]["n_pixels_inside"] == 0
    assert "does not overlap" in json.loads(open(img["path"] + ".json").read())["mask_roi"]["warning"]
    # a mask that overlaps: no warning key
    mask, _ = _mask_file(tmp_path)
    code, res = run_json(*_args(d, "--pixel-mode", "majority", "--mask-roi", str(mask), "-o", str(tmp_path / "in")))
    assert code == 0 and "warning" not in res["result"]["images"][0]["mask_roi"]


def test_help_example_shows_the_mask_and_the_majority(capsys):
    from cartoagent.cli import build_parser
    with pytest.raises(SystemExit):
        build_parser().parse_args(["draw", "factors", "--help"])
    text = " ".join(capsys.readouterr().out.split())
    tail = text[text.rindex("example:"):]
    assert "--mask-roi ROI.geojson --pixel-mode majority" in tail and "--bbox X0 Y0 X1 Y1" in tail
