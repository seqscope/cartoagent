"""CRC Fig. 3 requests, track profile-draw (synthetic data, offline).

- `profile distance --map-image`: the masks as a plain image with the sidecar of `cartoagent draw` (µm bounds,
  µm/px, orientation), so that `plot panel` places it and gives it a scale bar. A synthetic stroma band with one
  small piece under the structure size threshold.
- `draw factors / draw hex --stretch quantile`: a display-only brightness stretch of blended maps, recorded in the
  Record and the sidecar; without it nothing changes (no new Record key).
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from PIL import Image

from cartoagent.commands import draw as D
from helpers.catalogs import make_single
from helpers.frames import patch_loaders
from test_cmd_draw import BOX, cache, synth  # noqa: F401  (fixtures)

VALUES = ["--structure-sigma", "6", "--structure-min-fraction", "0.2", "--structure-min-density", "0.02",
          "--structure-min-area", "1500", "--structure-min-count", "20", "--min-unit-count", "5",
          "--bands", "0,20,50,100,200"]
SMALL = (100.0, 340.0)            # centre of the small stroma piece (under --structure-min-area)


# ---------------------------------------------------------------- profile distance --map-image

def _stroma_molecules(seed=0):
    """A 600 x 400 µm tissue: host genes everywhere, the stroma gene (named NPHS1, a gene of the toy Catalog) in a
    band y 150..250 and in one small disc (r 9 µm) at SMALL, a host gene (UMOD) denser near the band."""
    rng = np.random.default_rng(seed)
    n = 14000
    x, y = rng.uniform(0, 600, n), rng.uniform(0, 400, n)
    d = np.clip(np.maximum(150 - y, y - 250), 0, None)
    g = np.where(rng.random(n) < 0.2 * np.exp(-d / 40), "UMOD", rng.choice([f"B{i}" for i in range(6)], n))
    bx, by = rng.uniform(0, 600, 9000), rng.uniform(150, 250, 9000)
    r, a = 9 * np.sqrt(rng.random(120)), rng.uniform(0, 2 * np.pi, 120)
    sx, sy = SMALL[0] + r * np.cos(a), SMALL[1] + r * np.sin(a)
    X, Y = np.r_[x, bx, sx], np.r_[y, by, sy]
    G = np.r_[g, np.full(len(bx) + len(sx), "NPHS1")]
    m = len(X)
    df = pd.DataFrame({"x": X, "y": Y, "gene": pd.Categorical(G), "count": np.ones(m, dtype="int32")})
    df["cell_id"] = pd.Categorical.from_codes(np.full(m, -1, dtype=np.int8), ["UNASSIGNED"])
    df["roi"] = pd.Categorical(np.full(m, "all"))
    for i, p in ((1, 0.9), (2, 0.06), (3, 0.04)):
        df[f"t12-f3_K{i}"] = np.full(m, i - 1, dtype="int16")
        df[f"t12-f3_P{i}"] = np.float32(p)
    df.attrs.update({"layers": ["t12-f3"], "source": ["fake"], "joins": [], "coord_mode": "pmtiles"})
    return df


@pytest.fixture()
def stroma(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    cat = make_single(tmp_path / "toy")
    patch_loaders(monkeypatch, molecules=_stroma_molecules())
    return {"catalog": str(cat), "out": tmp_path / "res" / "d", "tmp": tmp_path}


def _distance(run_json, stroma, *extra, out=None):
    return run_json("profile", "distance", stroma["catalog"], "--structure-genes", "NPHS1", "--units", "bins:20",
                    "-g", "UMOD", *VALUES, *extra, "-o", str(out or stroma["out"]))


def test_distance_map_image_sidecar_and_panel(stroma, run_json):
    out = stroma["out"]
    code, p = _distance(run_json, stroma, "--map-image", "--map-scale", "2.5", "--orient", "yup")
    assert code == 0, p.get("message")
    png = Path(f"{out}.distance.map.image.png")
    side = json.loads(Path(f"{png}.json").read_text())
    assert str(png) in p["result"]["outputs"] and f"{png}.json" in p["result"]["outputs"]
    grid = np.load(f"{out}.distance.grid.npz")
    nx, ny, g = int(grid["nx"]), int(grid["ny"]), float(grid["grid_um"])
    x0, y0 = float(grid["x0"]), float(grid["y0"])
    # the draw sidecar: µm/px, µm bounds, orientation (y up), pixel size = grid cells x 2
    assert side["um_per_px"] == 2.5 and side["size"] == [2 * nx, 2 * ny]
    assert side["bounds"] == pytest.approx([x0, y0, x0 + nx * g, y0 + ny * g])
    assert side["orient"]["name"] == "yup" and side["kind"] == "distance-map"
    im = np.asarray(Image.open(png).convert("RGB"))
    assert im.shape == (2 * ny, 2 * nx, 3)

    def px(x, y):                    # µm -> pixel through the sidecar's own map
        (a, b, c), (d, e, f) = side["orient"]["um_to_px"]
        return im[int(d * x + e * y + f), int(a * x + b * y + c)]
    assert tuple(px(300, 200)) == (0xF2, 0x8C, 0x1A)          # the stroma band: structure (orange)
    assert tuple(px(*SMALL)) == (0x8C, 0x1A, 0x1A)           # the small piece: small component (dark red)
    assert tuple(px(300, 60)) == (0xD9, 0xD9, 0xD9)          # host tissue: light grey
    assert tuple(im[0, 0]) == (255, 255, 255)                # the margin outside the tissue: white
    # y up: the band's top (y 250) is above its bottom (y 150) in the image
    (a, b, c), (d, e, f) = side["orient"]["um_to_px"]
    assert e < 0
    smp = p["result"]["samples"][0]
    assert smp["qc"]["n_structures"] == 1
    prov = json.loads(Path(f"{out}.distance.provenance.json").read_text())
    mi = prov["params"]["map_image"]
    assert mi["um_per_px"] == 2.5 and mi["pixels_per_cell"] == 2 and mi["orient"] == "yup"
    # plot panel reads the sidecar: µm/px and bounds from it, and a scale bar is drawn
    code, q = run_json("plot", "panel", str(png), "--scale-bar", "100", "--scale-bar-color", "black",
                       "--titles", "distance to stroma", "--panel-mm", "60", "-o", str(stroma["tmp"] / "panel"))
    assert code == 0, q.get("message")
    pprov = json.loads(Path(stroma["tmp"] / "panel.panel.plot.provenance.json").read_text())
    blob = json.dumps(pprov)
    assert "distance.map.image.png.json" in blob                    # the scale came from the sidecar
    img = pprov["notes"]["images"][0] if "images" in pprov.get("notes", {}) else pprov["params"]["images"][0]
    assert img["um_per_px"] == 2.5
    assert "scale_bar" in blob


def test_distance_map_image_off_by_default_and_errors(stroma, run_json):
    out = stroma["out"]
    code, p = _distance(run_json, stroma)
    assert code == 0, p.get("message")
    assert not Path(f"{out}.distance.map.image.png").exists()
    assert not any("map.image" in o for o in p["result"]["outputs"])
    prov = json.loads(Path(f"{out}.distance.provenance.json").read_text())
    assert "map_image" not in prov["params"] and "orient" not in json.dumps(prov["params"])
    # the image's options without --map-image, and a scale that does not divide the grid: exit 4, plain words
    for bad, word in ((("--orient", "yup"), "--map-image"), (("--map-scale", "1"), "--map-image"),
                      (("--map-image", "--map-scale", "3"), "whole"), (("--map-image", "--map-scale", "0"), "> 0")):
        code, q = _distance(run_json, stroma, *bad, out=str(out) + "x")
        assert code == 4 and word in q["message"], (bad, q.get("message"))


# ---------------------------------------------------------------- display stretch

def _dark_blend(w=60, h=40):
    """A dark blended map: smooth mixes of three program colours at 20-45 % brightness, black outside."""
    yy, xx = np.mgrid[0:h, 0:w]
    a = np.exp(-((xx - 15) ** 2 + (yy - 20) ** 2) / 200.0)
    b = np.exp(-((xx - 45) ** 2 + (yy - 20) ** 2) / 200.0)
    c = 1 - np.maximum(a, b)
    cols = np.array([[230, 60, 60], [60, 200, 90], [70, 90, 230]], float)
    mix = (a[..., None] * cols[0] + b[..., None] * cols[1] + c[..., None] * cols[2]) / (a + b + c)[..., None]
    img = np.clip(mix * (0.25 + 0.25 * np.maximum(a, b))[..., None], 0, 255).astype(np.uint8)
    img[:, :4] = 0                                            # no molecules on the left edge
    return img


def test_apply_stretch_keeps_hue_and_black(tmp_path):
    p = tmp_path / "m.png"
    Image.fromarray(_dark_blend()).save(p)
    before = np.asarray(Image.open(p)).astype(float)
    spec = {"quantile": 0.995, "target": 0.9, "gamma": 1.0}
    rec = D.apply_stretch(p, spec)
    after = np.asarray(Image.open(p)).astype(float)
    on = before.max(axis=2) > 0
    assert (after[~on] == 0).all() and (after[on].max(axis=1) > 0).all()
    b2 = after[on].max(axis=1) / 255
    assert np.quantile(b2, 0.995) == pytest.approx(0.9, abs=0.01)
    assert rec["gain"] > 1.5 and rec["note"] == "brightness stretched to the 99.5th percentile; display only"
    # hue kept: channel ratios unchanged (within rounding)
    r0 = before[on] / before[on].max(axis=1, keepdims=True)
    r1 = after[on] / after[on].max(axis=1, keepdims=True)
    assert np.abs(r0 - r1).max() < 0.03
    # gamma > 1 lifts dim pixels more
    q = tmp_path / "g.png"
    Image.fromarray(_dark_blend()).save(q)
    D.apply_stretch(q, dict(spec, gamma=2.0))
    g2 = np.asarray(Image.open(q)).astype(float)
    assert (g2[on].max(axis=1) >= after[on].max(axis=1) - 1).all()
    assert D.stretch_note(dict(spec, quantile=0.99, gamma=2.0)) == \
        "brightness stretched to the 99th percentile, gamma 2; display only"


@pytest.fixture
def dark_tools(monkeypatch):
    """punkst stand-in that writes a dark blended 20 x 20 map at --out."""
    calls = []

    def run(cmd, **kw):
        cmd = [str(c) for c in cmd]
        calls.append(cmd)
        Image.fromarray(_dark_blend(20, 20)).save(cmd[cmd.index("--out") + 1])
    monkeypatch.setattr(D.tools, "run", run)
    return calls


def _box(*extra):
    return ["--bbox", *map(str, BOX), "--scale", "5", *extra]


def test_draw_factors_stretch(synth, dark_tools, tmp_path, run_json):  # noqa: F811
    out = tmp_path / "o" / "plain"
    code, res = run_json("draw", "factors", "-d", str(synth), *_box(), "-l", "t12-f4", "-o", str(out))
    assert code == 0, res.get("message")
    (plain,) = res["result"]["images"]
    prov = json.loads(Path(res["result"]["provenance"]).read_text())
    for k in D.STRETCH_DESTS:                   # not given: not in the Record, nor in the sidecar
        assert k not in prov["params"]
    assert "stretch" not in plain and "stretch" not in json.loads(Path(plain["path"] + ".json").read_text())
    out2 = tmp_path / "o" / "bright"
    code, res = run_json("draw", "factors", "-d", str(synth), *_box(), "-l", "t12-f4", "--stretch", "quantile",
                         "--orient", "yup", "-o", str(out2))
    assert code == 0, res.get("message")
    (img,) = res["result"]["images"]
    assert img["stretch"]["quantile"] == 0.995 and img["stretch"]["target"] == 0.9 and img["stretch"]["gain"] > 1
    side = json.loads(Path(img["path"] + ".json").read_text())
    assert side["stretch"]["note"].startswith("brightness stretched to the 99.5th percentile")
    prov = json.loads(Path(res["result"]["provenance"]).read_text())
    assert prov["params"]["stretch"] == "quantile" and "stretch_quantile" not in prov["params"]
    assert prov["notes"]["images"][0]["stretch"]["quantile"] == 0.995          # the value used, with its result
    a = np.asarray(Image.open(plain["path"]).convert("RGB")).astype(float)
    b = np.asarray(Image.open(img["path"]).convert("RGB")).astype(float)[::-1]      # undo yup
    assert b.max(axis=2).mean() > 1.5 * a.max(axis=2).mean()
    # wrong combinations: exit 4 naming what to do
    for extra, word in ((("--stretch", "quantile", "--top-only"), "--pixel-mode blend"),
                        (("--stretch", "quantile", "--pixel-mode", "majority"), "--pixel-mode blend"),
                        (("--stretch-quantile", "0.99"), "--stretch quantile"),
                        (("--gamma", "1.2"), "--stretch quantile"),
                        (("--stretch", "quantile", "--stretch-quantile", "1.5"), "(0, 1]"),
                        (("--stretch", "quantile", "--gamma", "0"), "> 0")):
        code, r = run_json("draw", "factors", "-d", str(synth), *_box(), "-l", "t12-f4", *extra,
                           "-o", str(tmp_path / "o" / "x"))
        assert code == 4 and word in r["message"], (extra, r.get("message"))
    code, r = run_json("draw", "factors", "-d", str(synth), *_box(), "-l", "t12-f4", "--stretch", "lin",
                       "-o", str(tmp_path / "o" / "x"))
    assert code == 2                                          # argparse names the choices


def test_draw_hex_stretch(synth, dark_tools, tmp_path, run_json, monkeypatch):  # noqa: F811
    hx = pd.DataFrame({"x": [920.0, 960.0], "y": [4020.0, 4060.0], "topK": [0, 1], "topP": [0.6, 0.7],
                       0: [0.6, 0.3], 1: [0.4, 0.7], 2: [0.0, 0.0], 3: [0.0, 0.0]})
    monkeypatch.setattr(D.M, "load_hexes", lambda *a, **k: hx)
    base = ["draw", "hex", "-d", str(synth), "-m", "t12-f4", *_box()]
    code, r = run_json(*base, "--stretch", "quantile", "-o", str(tmp_path / "h" / "x"))
    assert code == 4 and "--soft" in r["message"]
    code, r = run_json(*base, "--heat", "1", "--stretch", "quantile", "-o", str(tmp_path / "h" / "x"))
    assert code == 4 and "--vmax" in r["message"]
    code, r = run_json(*base, "--soft", "--stretch", "quantile", "--stretch-target", "0.8", "-o",
                       str(tmp_path / "h" / "soft"))
    assert code == 0, r.get("message")
    (img,) = r["result"]["images"]
    assert img["stretch"]["target"] == 0.8
    b = np.asarray(Image.open(img["path"]).convert("RGB")).max(axis=2) / 255
    assert np.quantile(b[b > 0], 0.995) == pytest.approx(0.8, abs=0.01)
