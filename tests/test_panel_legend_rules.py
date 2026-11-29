"""`cartoagent plot panel`: the legend inside the map placed by rule (--legend-inside-where, -ncol, -box, -chip,
-weight, -offset-mm), the scale bar that keeps one corner and gives way to the legend, ROI names that are blank or
shared (--roi-labels), and the edge check of a reworded --legend line. Synthetic maps with `cartoagent draw`
sidecars; places are read from the result and checked on the written PNG (pixels at a known dpi) and PDF."""

import json

import numpy as np
import pytest
from PIL import Image

from cartoagent import figures as F, panel_print as PP, tools
from cartoagent.orient import Orient, write_sidecar
from cartoagent.roi import load_rois

pytest.importorskip("pypdf")

DPI = 600
PX = DPI / 25.4                       # pixels per mm of the PNG
STRIP = 7.53
UPP = 0.5
ORIGIN = (1000.0, 2000.0)
COLORS = np.array([(0, 0, 0), (230, 60, 60), (60, 200, 90), (70, 110, 240)], "uint8")
HEX = {1: (230, 60, 60), 2: (60, 200, 90), 3: (70, 110, 240)}
EDGE = PP.EDGE_MM


@pytest.fixture(autouse=True)
def _tools():
    tools.configure()
    yield
    tools.configure()


def _map(path, density, w=460, h=460, seed=0):
    """A w x h px label map at 0.5 µm/px with `density` of its pixels drawn (three colours on black)."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w]
    lab = np.where(rng.random((h, w)) < density, 1 + (xx // 40 + yy // 60) % 3, 0)
    Image.fromarray(COLORS[lab]).save(path)
    write_sidecar(path, Orient.parse("raw").place(ORIGIN[0], ORIGIN[1], UPP, w, h), {"kind": "factors"})
    return str(path)


def _legend(tmp_path):
    (tmp_path / "colors.tsv").write_text("layer\tK\tname\thex\nt12-f48\t1\tMyofiber\t#e63c3c\n"
                                         "t12-f48\t2\tStroma\t#3cc85a\nt12-f48\t3\tVessel\t#466ef0\n")
    return f"t12-f48:{tmp_path / 'colors.tsv'}:1,2,3"


def _png(prefix):
    return np.asarray(Image.open(f"{prefix}.panel.png").convert("RGB")).astype(int)


def _crop(img, x, y, w, h, x_off=0.0, y_off=STRIP):
    return img[int(round((y_off + y) * PX)):int(round((y_off + y + h) * PX)),
               int(round((x_off + x) * PX)):int(round((x_off + x + w) * PX))]


def _near(px, rgb, tol=60):
    return np.abs(np.asarray(px) - np.asarray(rgb)).sum(-1) <= tol


DENSITIES = (0.0, 0.05, 0.4, 0.9)


# ---------------------------------------------------------------- one corner on every map

def test_lower_right_with_box_is_the_same_on_maps_of_any_density(tmp_path, run_json):
    legend = _legend(tmp_path)
    maps = [_map(tmp_path / f"m{i}.png", d, seed=i) for i, d in enumerate(DENSITIES)]
    recs = []
    for i, m in enumerate(maps):                  # four items made one by one, 23 mm each
        code, res = run_json("plot", "panel", m, "-o", str(tmp_path / f"one{i}"), "--panel-mm", "23", "--strip-mm",
                             str(STRIP), "--dpi", str(DPI), "--scale-bar", "0", "--legend-inside", legend,
                             "--legend-inside-where", "lower-right", "--legend-inside-box")
        assert code == 0, res
        rec, = res["result"]["legend_inside"]
        recs.append(rec)
        x, y, w, h = rec["box_mm"]
        assert x + w == pytest.approx(23 - EDGE, abs=0.002) and y + h == pytest.approx(23 - EDGE, abs=0.002)
        assert rec["where"] == "lower-right" and rec["offset_mm"] == [EDGE, EDGE] and not rec["box_by_rule"]
        assert rec["box"] == {"fill": "#000000", "alpha": 0.6, "edge": "#ffffff", "edge_pt": 0.3, "pad_mm": 0.5}
        img = _png(tmp_path / f"one{i}")
        # the box's white edge line runs along its right and bottom sides, 1.2 mm from the map's corner
        right = _crop(img, x + w - 0.08, y + 0.5, 0.16, h - 1.0)
        bottom = _crop(img, x + 0.5, y + h - 0.08, w - 1.0, 0.16)
        assert (right.min(-1) > 150).any(1).mean() > 0.95 and (bottom.min(-1) > 150).any(0).mean() > 0.95
        # the three colour squares are whole inside the box, whatever lies under it
        for (cx, cy, side), k in zip(rec["chips_mm"], (1, 2, 3)):
            assert _near(_crop(img, cx + 0.3, cy + 0.3, side - 0.6, side - 0.6), HEX[k]).all()
    assert all(r["box_mm"] == recs[0]["box_mm"] and r["x_mm"] == recs[0]["x_mm"] and r["y_mm"] == recs[0]["y_mm"]
               for r in recs)
    assert [r["drawn_fraction_under"] for r in recs] == sorted(r["drawn_fraction_under"] for r in recs)
    # the same as four images of one panel
    code, res = run_json("plot", "panel", *maps, "-o", str(tmp_path / "row"), "--panel-mm", "23", "--dpi", "300",
                         "--legend-inside", legend, "--legend-inside-where", "lower-right", "--legend-inside-box",
                         "fill=#202020,alpha=0.8,edge=none,pad-mm=0.8", "--legend-inside-offset-mm", "2,1")
    assert code == 0, res
    boxes = [r["box_mm"] for r in res["result"]["legend_inside"]]
    assert len(boxes) == 4 and all(b == boxes[0] for b in boxes)
    assert boxes[0][0] + boxes[0][2] == pytest.approx(23 - 2, abs=0.002)
    assert boxes[0][1] + boxes[0][3] == pytest.approx(23 - 1, abs=0.002)
    assert res["result"]["legend_inside"][0]["box"] == {"fill": "#202020", "alpha": 0.8, "edge": "none",
                                                        "edge_pt": 0.3, "pad_mm": 0.8}


def test_box_comes_by_rule_only_over_the_map(tmp_path, run_json):
    legend = _legend(tmp_path)
    base = ["--panel-mm", "23", "--dpi", "300", "--scale-bar", "0", "--legend-inside", legend]
    got = {}
    for name, d in (("empty", 0.0), ("dense", 0.6)):
        m = _map(tmp_path / f"{name}.png", d)
        for where in ("upper-left", "auto"):
            code, res = run_json("plot", "panel", m, "-o", str(tmp_path / f"{name}-{where}"), *base,
                                 "--legend-inside-where", where)
            assert code == 0, res
            got[name, where] = res["result"]["legend_inside"][0]
    assert got["empty", "upper-left"]["box"] is None and got["empty", "auto"]["box"] is None
    assert got["dense", "upper-left"]["box"] and got["dense", "upper-left"]["box_by_rule"]
    assert got["dense", "auto"]["box"] and got["dense", "auto"]["box_by_rule"]      # no place under 5 % drawn
    # the text stands at the same place with and without the box
    assert got["empty", "upper-left"]["x_mm"] == got["dense", "upper-left"]["x_mm"]
    code, res = run_json("plot", "panel", str(tmp_path / "dense.png"), "-o", str(tmp_path / "off"), *base,
                         "--legend-inside-where", "upper-left", "--legend-inside-box", "off")
    assert code == 0 and res["result"]["legend_inside"][0]["box"] is None


# ---------------------------------------------------------------- one row, numbers in the squares

def test_top_row_with_number_chips(tmp_path, run_json):
    legend = _legend(tmp_path)
    m = _map(tmp_path / "whole.png", 0.5, w=700, h=900)
    out = tmp_path / "row"
    code, res = run_json("plot", "panel", m, "-o", str(out), "--panel-mm", "35", "--strip-mm", str(STRIP), "--dpi",
                         str(DPI), "--scale-bar", "0", "--legend-inside", legend, "--legend-inside-where", "top-row",
                         "--legend-inside-chip", "number")
    assert code == 0, res
    rec, = res["result"]["legend_inside"]
    assert (rec["where"], rec["chip"], rec["ncol"], rec["nrow"]) == ("top-row", "number", 3, 1)
    assert [e["label"] for e in rec["entries"]] == ["Myofiber", "Stroma", "Vessel"]     # the number is in the square
    chips = rec["chips_mm"]
    assert len({c[1] for c in chips}) == 1 and chips[0][0] < chips[1][0] < chips[2][0]  # one row, left to right
    assert rec["box_mm"][0] == pytest.approx(EDGE) and rec["box_mm"][1] == pytest.approx(EDGE)
    assert rec["box_mm"][0] + rec["box_mm"][2] < 35
    img = _png(out)
    spans = F.measure_pdf(f"{out}.panel.pdf")["spans"]
    for (cx, cy, side), k in zip(chips, (1, 2, 3)):
        sq = _crop(img, cx + 0.1, cy + 0.1, side - 0.2, side - 0.2)
        colour = _near(sq, HEX[k])
        ink = _near(sq, (255, 255, 255), tol=150) | _near(sq, (0, 0, 0), tol=150)
        assert colour.mean() > 0.5 and 0.03 < ink.mean() < 0.5          # a number written inside its colour
        assert colour[0].all() and colour[-1].all() and colour[:, 0].all() and colour[:, -1].all()
        num, = [s for s in spans if s["text"].strip() == str(k)]        # the number is text of its own in the PDF
        assert num["size"] == pytest.approx(5.0, abs=0.05)
    assert {"Myofiber", "Stroma", "Vessel"} <= {s["text"].strip() for s in spans}
    # two columns asked for: two rows; a normal weight is passed on
    code, res = run_json("plot", "panel", m, "-o", str(tmp_path / "two"), "--panel-mm", "35", "--dpi", "300",
                         "--scale-bar", "0", "--legend-inside", legend, "--legend-inside-where", "bottom-row",
                         "--legend-inside-ncol", "2", "--legend-inside-weight", "normal")
    rec, = res["result"]["legend_inside"]
    assert code == 0 and (rec["ncol"], rec["nrow"], rec["weight"]) == (2, 2, "normal")
    h = res["result"]["images"][0]["panel_mm"][1]
    assert rec["box_mm"][1] + rec["box_mm"][3] == pytest.approx(h - EDGE, abs=0.002)
    # a row wider than the map wraps
    code, res = run_json("plot", "panel", m, "-o", str(tmp_path / "wrap"), "--panel-mm", "20", "--dpi", "300",
                         "--scale-bar", "0", "--legend-inside", legend, "--legend-inside-where", "top-row")
    rec, = res["result"]["legend_inside"]
    assert code == 0 and rec["nrow"] > 1 and rec["box_mm"][0] + rec["box_mm"][2] <= 20


# ---------------------------------------------------------------- nothing changes without the options

def test_default_is_unchanged(tmp_path, run_json):
    legend = _legend(tmp_path)
    m = _map(tmp_path / "half.png", 0.0)
    arr = np.asarray(Image.open(m)).copy()
    arr[230:] = COLORS[1]
    Image.fromarray(arr).save(m)                  # the top half is empty: the legend has a place
    base = ["plot", "panel", m, "--panel-mm", "23", "--strip-mm", str(STRIP), "--dpi", "300", "--legend-inside",
            legend, "--scale-bar-where", "lower-right"]
    code, res = run_json(*base, "-o", str(tmp_path / "a" / "x"))
    assert code == 0, res
    rec, = res["result"]["legend_inside"]
    assert set(rec) == {"x_mm", "y_mm", "w_mm", "h_mm", "drawn_fraction_under", "allowed_drawn_fraction", "image",
                        "layer", "roi", "entries", "pt"}
    assert "scale_bar_moved" not in res["result"] and "moved_from" not in res["result"]["scale_bars"][0]
    assert (rec["x_mm"], rec["y_mm"]) == (0.3, 0.3) and res["result"]["scale_bars"][0]["where"] == "lower-right"
    prov = json.loads((tmp_path / "a" / "x.panel.plot.provenance.json").read_text())
    assert not [k for k in prov["params"] if "inside_" in k]
    # the options at their default values draw the same bytes
    code, res2 = run_json(*base, "-o", str(tmp_path / "b" / "x"), "--legend-inside-where", "auto",
                          "--legend-inside-chip", "square", "--legend-inside-weight", "bold", "--legend-inside-ncol",
                          "1")
    assert code == 0, res2
    for ext in ("png", "pdf"):
        assert (tmp_path / "a" / f"x.panel.{ext}").read_bytes() == (tmp_path / "b" / f"x.panel.{ext}").read_bytes()
    assert res2["result"]["legend_inside"][0]["where"] == "auto"      # ... and what was used is recorded


def test_options_come_from_a_spec_and_mistakes_exit_4(tmp_path, run_json):
    legend = _legend(tmp_path)
    m = _map(tmp_path / "m.png", 0.3)
    base = ["plot", "panel", m, "-o", str(tmp_path / "s"), "--panel-mm", "23", "--dpi", "300", "--legend-inside",
            legend]
    code, res = run_json(*base, "--set", "legend-inside-where=upper-right", "--set", "legend-inside-chip=number",
                         "--set", "legend-inside-box=alpha=0.9")
    assert code == 0, res
    rec, = res["result"]["legend_inside"]
    assert rec["where"] == "upper-right" and rec["chip"] == "number" and rec["box"]["alpha"] == 0.9
    for bad, word in ((["--legend-inside-box", "colour=red"], "fill"), (["--legend-inside-box", "alpha=2"], "alpha"),
                      (["--legend-inside-box", "fill=notacolour"], "colour"),
                      (["--legend-inside-offset-mm", "3"], "DX,DY"), (["--legend-inside-offset-mm", "-1,2"], "0"),
                      (["--legend-inside-ncol", "0"], "1 or more")):
        code, res = run_json(*base, *[f"{bad[0]}={bad[1]}"])
        assert code == 4 and word in json.dumps(res, ensure_ascii=False), (bad, res)


# ---------------------------------------------------------------- the scale bar keeps its corner, or gives way

def test_scale_bar_corner_is_the_same_on_every_map_and_moves_for_the_legend(tmp_path, run_json):
    legend = _legend(tmp_path)
    maps = [_map(tmp_path / f"m{i}.png", d, seed=i) for i, d in enumerate(DENSITIES)]
    for where in ("lower-right", "upper-left"):
        bars = []
        for i, m in enumerate(maps):
            code, res = run_json("plot", "panel", m, "-o", str(tmp_path / f"bar{i}"), "--panel-mm", "23", "--dpi",
                                 "300", "--scale-bar", "50", "--scale-bar-where", where)
            assert code == 0, res
            bars.append(res["result"]["scale_bars"][0])
        assert all((b["where"], b["x_mm"], b["y_mm"]) == (where, bars[0]["x_mm"], bars[0]["y_mm"]) for b in bars)
    assert bars[0]["x_mm"] == pytest.approx(EDGE) and bars[0]["y_mm"] == pytest.approx(EDGE)
    # the legend takes the bar's corner: the bar goes across, to the lower left
    wide = _map(tmp_path / "wide.png", 0.4, w=700, h=500)
    code, res = run_json("plot", "panel", wide, "-o", str(tmp_path / "move"), "--panel-mm", "35", "--dpi", "300",
                         "--scale-bar", "50", "--scale-bar-where", "lower-right", "--legend-inside", legend,
                         "--legend-inside-where", "lower-right")
    assert code == 0, res
    bar, = res["result"]["scale_bars"]
    assert bar["where"] == "lower-left" and bar["moved_from"] == "lower-right" and bar["x_mm"] == pytest.approx(EDGE)
    # a legend along the bottom takes both lower corners: the bar goes up
    code, res = run_json("plot", "panel", maps[2], "-o", str(tmp_path / "up"), "--panel-mm", "30", "--dpi", "300",
                         "--scale-bar", "50", "--scale-bar-where", "lower-left", "--legend-inside", legend,
                         "--legend-inside-where", "bottom-row")
    assert code == 0 and res["result"]["scale_bars"][0]["where"] == "upper-left"
    # the thin default bar (no print option) gives way too
    code, res = run_json("plot", "panel", wide, "-o", str(tmp_path / "thin"), "--panel-mm", "35", "--dpi", "300",
                         "--legend-inside", legend, "--legend-inside-where", "lower-right")
    assert code == 0 and res["result"]["scale_bar_moved"] == [{"image": wide, "from": "lower-right",
                                                               "to": "lower-left"}]


# ---------------------------------------------------------------- bug: blank and shared ROI names

def _circle(cx, cy, r=18.0, n=24):
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    ring = [[cx + r * np.cos(a), cy + r * np.sin(a)] for a in t]
    return {"type": "Polygon", "coordinates": [ring + ring[:1]]}


def test_roi_labels_with_blank_and_shared_names(tmp_path, run_json):
    m = _map(tmp_path / "m.png", 0.1)             # 230 x 230 µm from (1000, 2000)
    feats = [{"type": "Feature", "properties": {"name": "Tumor"}, "geometry": _circle(1000 + x, 2000 + y)}
             for x, y in ((50, 50), (170, 50), (50, 170), (170, 170))]
    feats.append({"type": "Feature", "properties": {"name": "   "}, "geometry": _circle(1115, 2115, 12)})
    feats.append({"type": "Feature", "properties": {"name": ""}, "geometry": _circle(1115, 2040, 10)})
    rois = tmp_path / "rois.geojson"
    rois.write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    out = tmp_path / "named"
    code, res = run_json("plot", "panel", m, "-o", str(out), "--panel-mm", "40", "--strip-mm", str(STRIP), "--dpi",
                         "300", "--scale-bar", "0", "-r", str(rois), "--roi-labels")
    assert code == 0, res
    labels = res["result"]["roi"]["labels"]["images"][0]["labels"]
    assert [p["name"] for p in labels] == ["Tumor"] * 4 + ["", ""]
    assert [p["status"] for p in labels[4:]] == ["no name", "no name"] and labels[4]["x_mm"] is None
    placed = [p for p in labels[:4]]
    assert all(p["status"] in ("beside", "leader") and p["x_mm"] is not None for p in placed)
    assert len({(p["x_mm"], p["y_mm"]) for p in placed}) == 4           # four names, one beside each circle
    texts = [s["text"].strip() for s in F.measure_pdf(f"{out}.panel.pdf")["spans"]]
    assert texts.count("Tumor") == 4
    # the analysis commands still get one ROI per name
    merged = load_rois(rois)
    assert [r.name for r in merged].count("Tumor") == 1 and len(merged) == 3
    assert len([r for r in load_rois(rois, merge=False) if r.name == "Tumor"]) == 4
    assert PP.roi_label_size(None, "   ", 6.0) == (0.0, 0.0)


# ---------------------------------------------------------------- bug: a reworded --legend line is not "cut"

def test_reworded_legend_line_is_not_reported_as_cut(tmp_path, run_json, capsys):
    legend = _legend(tmp_path).rsplit(":", 1)[0]
    m = _map(tmp_path / "m.png", 0.3, w=800, h=600)
    base = ["plot", "panel", m, "-o", str(tmp_path / "leg"), "--panel-mm", "40", "--dpi", "300", "--legend", legend]
    for extra in ([], ["--strip-mm", str(STRIP)], ["--print-width-mm", "60"]):
        capsys.readouterr()
        with pytest.raises(SystemExit) as e:
            from cartoagent import cli
            cli.main([*base, *extra, "--text", "1:Myofiber=MAP7 (apical)"])
        assert e.value.code == 0
        assert "reaches beyond the edge" not in capsys.readouterr().err, extra
    # a line that really runs past the saved figure is still reported
    capsys.readouterr()
    with pytest.raises(SystemExit):
        cli.main([*base, "--strip-mm", str(STRIP), "--text", "1:Myofiber=" + "a very long legend line " * 6])
    assert "reaches beyond the edge" in capsys.readouterr().err
