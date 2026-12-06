"""`cartoagent plot panel` print options (cartoagent/panel_print.py), on synthetic maps with `cartoagent draw`
sidecars: the legend inside the map with shares, the scale bar in print units, the inset and its box, solid ROI
outlines, connectors to both sides of a locator, and the letter-and-title strip of fixed height. Sizes are measured
on the written PDF (pypdf) and PNG (pixels at a known dpi)."""

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from cartoagent import figures as F, panel_print as PP, tools
from cartoagent.orient import Orient, write_sidecar

pytest.importorskip("pypdf")

DPI = 600
PX = DPI / 25.4                       # pixels per mm of the PNG
PANEL, STRIP = 35.8, 7.53
W, H, UPP = 716, 1000, 0.5            # the map: 358 x 500 µm, origin (1000, 2000) µm
ORIGIN = (1000.0, 2000.0)
COLORS = np.array([(0, 0, 0), (230, 60, 60), (60, 200, 90), (70, 110, 240)], "uint8")


@pytest.fixture(autouse=True)
def _tools():
    tools.configure()
    yield
    tools.configure()


def _labels(drawn):
    yy, xx = np.mgrid[0:H, 0:W]
    lab = np.zeros((H, W), int)
    lab[drawn] = 1 + ((xx // 40 + yy // 60) % 3)[drawn]
    return lab


def _map(path, drawn, orient="raw"):
    """A label map (three colours on black) with its sidecar; `drawn`: boolean rows x cols in the raw frame."""
    o = Orient.parse(orient)
    Image.fromarray(o.apply(COLORS[_labels(drawn)])).save(path)
    write_sidecar(path, o.place(ORIGIN[0], ORIGIN[1], UPP, W, H), {"kind": "factors"})
    return str(path)


def _lower(frac=0.45):
    yy, _ = np.mgrid[0:H, 0:W]
    return yy >= frac * H


def _tables(tmp_path):
    (tmp_path / "colors.tsv").write_text("layer\tK\tname\thex\nt12-f48\t1\tMyofiber\t#e63c3c\n"
                                         "t12-f48\t2\tStroma\t#3cc85a\nt12-f48\t3\tVessel\t#466ef0\n")
    (tmp_path / "x.composition.tsv").write_text(
        "roi\tlayer\tK\tname\tfraction\nmuscle\tt12-f48\t1\tMyofiber\t0.7771\nmuscle\tt12-f48\t2\tStroma\t0.1234\n"
        "muscle\tt12-f48\t3\tVessel\t0.0449\nskin\tt12-f48\t1\tMyofiber\t0.5\n")
    return f"t12-f48:{tmp_path / 'colors.tsv'}:1,2,3", f"{tmp_path / 'x.composition.tsv'}:muscle"


def _png(prefix):
    return np.asarray(Image.open(f"{prefix}.panel.png").convert("RGB")).astype(int)


def _at(img, x_mm, y_mm, strip=STRIP):
    """Pixel of the PNG at (x, y) mm from the image's top left corner (below the strip)."""
    return img[int(round((strip + y_mm) * PX)), int(round(x_mm * PX))]


def _box_px(img, rec, strip=STRIP):
    x0, y0 = int(np.floor(rec["x_mm"] * PX)), int(np.floor((strip + rec["y_mm"]) * PX))
    x1, y1 = int(np.ceil((rec["x_mm"] + rec["w_mm"]) * PX)), int(np.ceil((strip + rec["y_mm"] + rec["h_mm"]) * PX))
    return img[y0:y1, x0:x1]


def _spans(prefix):
    return {s["text"]: round(s["size"], 2) for s in F.measure_pdf(f"{prefix}.panel.pdf")["spans"]}


def _is(px, rgb, tol=40):
    return np.abs(np.asarray(px) - np.asarray(rgb)).sum(-1) <= tol


BASE = ["--panel-mm", str(PANEL), "--strip-mm", str(STRIP), "--dpi", str(DPI)]


# ---------------------------------------------------------------- pure helpers

def test_readable_length_and_labels():
    assert [PP.readable_length(v) for v in (50, 200, 1000, 2000, 1500)] == \
        ["50 µm", "200 µm", "1 mm", "2 mm", "1.5 mm"]
    assert PP.inside_label(5, "Myofiber", "K:name", 0.7771) == "5 Myofiber 77.7%"
    assert PP.inside_label(5, "Myofiber", "K", 0.05) == "5 5.0%"
    assert PP.inside_label(5, "Myofiber", "name") == "Myofiber"
    assert PP.parse_legend_inside("t12-f48:1,2") == ("t12-f48", None, [1, 2])
    assert PP.parse_legend_inside("t12-f48:a/b.tsv:7") == ("t12-f48", "a/b.tsv", [7])
    assert PP.strip_title("Segmented cells\\n(Xenium Ranger)") == "Segmented cells\n(Xenium Ranger)"
    for bad in ("t12-f48", "t12-f48:x,y", ":1"):
        with pytest.raises(Exception):
            PP.parse_legend_inside(bad)


def test_free_space_rule():
    drawn = np.zeros((400, 400), bool)
    drawn[:, 200:] = True                                    # right half drawn, left half empty
    fs = PP.FreeSpace(drawn, 40.0)                           # 0.1 mm per pixel
    pos, step = PP.place_free(fs, 10, 5, prefer_left_of=22, row_mm=2)
    assert step == 0.003 and pos == pytest.approx((0.3, 0.3)) and fs.under(*pos, 10, 5) == 0
    fs.take(*pos, 10, 5)
    pos2, _ = PP.place_free(fs, 10, 5)                       # the next box goes below the taken one
    assert pos2[1] >= pos[1] + 5 and fs.under(*pos2, 10, 5) == 0
    low, _ = PP.place_free(fs, 10, 5, from_bottom=True)
    assert low[1] == pytest.approx(40 - 5 - 0.3, abs=0.21)
    # the rule is the first (top-most) box under 0.3 %, not a fully empty one further down
    stray = np.zeros((400, 400), bool)
    stray[10, 10] = True                                     # one pixel in the top left, the rest empty
    fs = PP.FreeSpace(stray, 40.0)
    pos, step = PP.place_free(fs, 20, 10)
    assert step == 0.003 and pos == pytest.approx((0.3, 0.3)) and 0 < fs.under(*pos, 20, 10) < 0.003
    # sparse pixels everywhere: the first step that fits is used
    rng = np.random.default_rng(0)
    for share, want in ((0.001, 0.003), (0.02, 0.03), (0.04, 0.05)):
        fs = PP.FreeSpace(rng.random((400, 400)) < share, 40.0)
        pos, step = PP.place_free(fs, 20, 10)
        assert step == want and fs.under(*pos, 20, 10) < want
    fs = PP.FreeSpace(rng.random((400, 400)) < 0.5, 40.0)
    assert PP.place_free(fs, 20, 10) == (None, None) and fs.least(20, 10) is not None


# ---------------------------------------------------------------- legend inside the map, with shares

def test_legend_inside_lands_in_empty_space_with_shares(tmp_path, run_json):
    legend, shares = _tables(tmp_path)
    # 1. the top of the map is empty: the legend goes to the top left
    img = _map(tmp_path / "top.t12-f48.png", _lower())
    code, res = run_json("plot", "panel", img, *BASE, "--legend-inside", legend, "--legend-shares", shares,
                         "--scale-bar", "0", "-o", str(tmp_path / "top"))
    assert code == 0, res
    rec, = res["result"]["legend_inside"]
    assert [e["label"] for e in rec["entries"]] == ["1 Myofiber 77.7%", "2 Stroma 12.3%", "3 Vessel 4.5%"]
    assert [e["share_pct"] for e in rec["entries"]] == [77.7, 12.3, 4.5] and rec["roi"] == "muscle"
    assert rec["drawn_fraction_under"] == 0 and rec["allowed_drawn_fraction"] == 0.003
    assert res["result"]["text_pt"]["inside"] == 5
    assert rec["x_mm"] == pytest.approx(0.3, abs=0.05) and rec["y_mm"] == pytest.approx(0.3, abs=0.05)
    png = _png(tmp_path / "top")
    box = _box_px(png, rec)
    assert rec["y_mm"] + rec["h_mm"] < 0.45 * PANEL * H / W   # above the drawn part
    assert _is(box, (255, 255, 255)).mean() > 0.03           # white text in the box
    for j, hexcol in enumerate(((230, 60, 60), (60, 200, 90), (70, 110, 240))):   # the swatches, top to bottom
        ll = PP.line_mm(5)
        y = rec["y_mm"] + j * ll * (1 + PP.ROW_GAP) + 0.5 * ll + 0.15
        assert _is(_at(png, rec["x_mm"] + PP.SWATCH_MM / 2, y), hexcol)
    spans = _spans(tmp_path / "top")
    assert spans["1 Myofiber 77.7%"] == 5 and spans["3 Vessel 4.5%"] == 5

    # 2. everything is drawn but one window at the right, below the top: the legend goes there and covers nothing
    drawn = np.ones((H, W), bool)
    drawn[400:640, 330:700] = False                          # x 16.5-35 mm, y 20-32 mm of the panel
    img = _map(tmp_path / "win.t12-f48.png", drawn)
    code, res = run_json("plot", "panel", img, *BASE, "--legend-inside", legend, "--legend-shares", shares,
                         "--scale-bar", "0", "-o", str(tmp_path / "win"))
    assert code == 0, res
    rec, = res["result"]["legend_inside"]
    assert rec["drawn_fraction_under"] == 0
    assert 16.5 <= rec["x_mm"] and rec["x_mm"] + rec["w_mm"] <= 35.0
    assert 20.0 <= rec["y_mm"] <= 20.6 and rec["y_mm"] + rec["h_mm"] <= 32.0
    # in the source image no drawn pixel lies under the legend's box
    x0, x1 = int(rec["x_mm"] / PANEL * W), int(np.ceil((rec["x_mm"] + rec["w_mm"]) / PANEL * W))
    y0, y1 = int(rec["y_mm"] / PANEL * W), int(np.ceil((rec["y_mm"] + rec["h_mm"]) / PANEL * W))
    assert not drawn[y0:y1, x0:x1].any()
    box = _box_px(_png(tmp_path / "win"), rec)
    assert (_is(box, (0, 0, 0)).mean() > 0.5) and _is(box, (255, 255, 255)).mean() > 0.03

    # 3. no empty place at all: still drawn, over the map, and said
    img = _map(tmp_path / "full.t12-f48.png", np.ones((H, W), bool))
    code, res = run_json("plot", "panel", img, *BASE, "--legend-inside", "t12-f48:1,2", "--colors",
                         f"t12-f48:{tmp_path / 'colors.tsv'}", "--label-mode", "K", "--scale-bar", "0",
                         "-o", str(tmp_path / "full"))
    assert code == 0, res
    rec, = res["result"]["legend_inside"]
    assert rec["allowed_drawn_fraction"] is None and rec["drawn_fraction_under"] == 1
    assert [e["label"] for e in rec["entries"]] == ["1", "2"] and rec["entries"][0]["share_pct"] is None


def test_legend_inside_errors(tmp_path, run_json):
    legend, shares = _tables(tmp_path)
    img = _map(tmp_path / "m.t12-f48.png", _lower())
    path = shares.rsplit(":", 1)[0]
    code, res = run_json("plot", "panel", img, "--legend-inside", legend, "--legend-shares", path,
                         "-o", str(tmp_path / "e1"))
    assert code == 4 and "several ROIs" in res["message"] and "muscle" in res["message"]
    code, res = run_json("plot", "panel", img, "--legend-shares", shares, "-o", str(tmp_path / "e2"))
    assert code == 4 and "--legend-inside" in res["message"]
    code, res = run_json("plot", "panel", img, img, img, "--legend-inside", legend, "--legend-inside", "-",
                         "-o", str(tmp_path / "e3"))
    assert code == 4 and "once per image" in res["message"]
    code, res = run_json("plot", "panel", img, img, "--legend-inside", legend, "--legend-inside", "-",
                         "--scale-bar", "0", "-o", str(tmp_path / "two"))
    assert code == 0 and len(res["result"]["legend_inside"]) == 1


# ---------------------------------------------------------------- strip: letter, title, sizes

def test_strip_height_and_text_sizes(tmp_path, run_json):
    img = _map(tmp_path / "m.t12-f48.png", _lower())
    title = "Segmented cells\\n(Xenium Ranger)"
    code, a = run_json("plot", "panel", img, *BASE, "--letter", "A", "--title", title, "--scale-bar", "200",
                       "--scale-bar-pt", "7", "--scale-bar-where", "black-space", "-o", str(tmp_path / "a"))
    assert code == 0, a
    code, b = run_json("plot", "panel", img, *BASE, "--letter", "B", "--scale-bar", "0", "-o", str(tmp_path / "b"))
    assert code == 0, b
    code, c = run_json("plot", "panel", img, *BASE, "--scale-bar", "0", "-o", str(tmp_path / "c"))
    assert code == 0, c
    h_mm = PANEL * H / W
    for r in (a, b, c):                                      # the same size with a title, a letter only, nothing
        assert r["result"]["size_mm"] == pytest.approx([PANEL, STRIP + h_mm], abs=0.011)
    pa, pb, pc = (_png(tmp_path / n) for n in "abc")
    assert pa.shape == pb.shape == pc.shape
    assert pa.shape[1] == pytest.approx(PANEL * PX, abs=1.5)
    for png in (pa, pb, pc):                                 # the image starts exactly below the strip
        dark = (png.sum(-1) < 60).mean(1) > 0.9              # rows of the (black) image
        assert int(np.argmax(dark)) == pytest.approx(STRIP * PX, abs=1.5)
    assert pc[: int(STRIP * PX) - 2].min() == 255            # an empty strip is white
    # sizes in the PDF: 14 pt letter, 7 pt title lines, 7 pt scale bar label
    spans = _spans(tmp_path / "a")
    assert spans["A"] == 14 and spans["Segmented cells"] == 7 and spans["(Xenium Ranger)"] == 7
    assert spans["200 µm"] == 7
    assert a["result"]["text_pt"]["letter"] == 14 and a["result"]["strips"][0]["title"] == \
        "Segmented cells\n(Xenium Ranger)"
    page = __import__("pypdf").PdfReader(str(tmp_path / "a.panel.pdf")).pages[0]
    assert float(page.mediabox.width) == pytest.approx(PANEL * 72 / 25.4, abs=0.02)
    assert float(page.mediabox.height) == pytest.approx((STRIP + h_mm) * 72 / 25.4, abs=0.02)
    # the same sizes measured on the PNG: the cap height of the bold letter at 600 dpi is 0.716 x 14 pt
    fam = a["result"]["font"]["family"]
    lw = int(np.ceil(F.text_mm("B", 14, weight="bold", family=fam) * PX)) + 2
    ink = (pb[: int(STRIP * PX) - 2, :lw].sum(-1) < 380).any(1)
    rows = np.flatnonzero(ink)
    cap_px = rows[-1] - rows[0] + 1
    assert cap_px == pytest.approx(PP.CAP * 14 / 72 * DPI, abs=4)             # ~84 px
    assert rows[0] <= 0.3 * PX                                                # at the strip's top
    # the title starts 1.2 mm right of the letter and ends just above the image
    strip = a["result"]["strips"][0]
    assert strip["title_x_mm"] == pytest.approx(F.text_mm("A", 14, weight="bold", family=fam) + 1.2, abs=0.01)
    right = (pa[: int(STRIP * PX) - 2, int((strip["title_x_mm"] - 0.3) * PX):].sum(-1) < 380)
    cols, trows = np.flatnonzero(right.any(0)), np.flatnonzero(right.any(1))
    assert cols[0] / PX == pytest.approx(0.3, abs=0.35)                       # first ink where the title starts
    assert STRIP - (trows[-1] + 1) / PX == pytest.approx(0.5, abs=0.5)        # bottom-aligned, 0.5 mm above
    # the provenance records the options
    prov = json.loads((tmp_path / "a.panel.plot.provenance.json").read_text())
    assert prov["params"]["strip_mm"] == STRIP and prov["params"]["scale_bars"][0]["where"] == "black-space"


def test_strip_several_images_and_title_rules(tmp_path, run_json):
    img = _map(tmp_path / "m.t12-f48.png", _lower())
    code, res = run_json("plot", "panel", img, img, *BASE, "--letter", "C", "--titles", "One,Two",
                         "--scale-bar", "0", "-o", str(tmp_path / "two"))
    assert code == 0, res
    r = res["result"]
    assert [x["letter"] for x in r["letters"]] == ["C", "D"] and r["size_mm"][0] == pytest.approx(2 * PANEL + 2)
    assert [s["title"] for s in r["strips"]] == ["One", "Two"]
    # a title with a comma, for one image, through --title
    code, res = run_json("plot", "panel", img, *BASE, "--title", "Programs, K = 192", "--scale-bar", "0",
                         "-o", str(tmp_path / "one"))
    assert code == 0 and res["result"]["titles"] == ["Programs, K = 192"]
    # without --strip-mm nothing changes: titles from the file name, a tight box
    code, res = run_json("plot", "panel", img, "-o", str(tmp_path / "old"))
    assert code == 0 and res["result"]["titles"] == ["t12-f48"] and "strip_mm" not in res["result"]
    assert "strips" not in res["result"] and "scale_bars" not in res["result"]
    assert "inside" not in res["result"]["text_pt"]          # the Record of a call without the new options is as before
    assert res["result"]["scale_bar_um"] == 50


# ---------------------------------------------------------------- scale bar in print units

def test_scale_bar_print_units(tmp_path, run_json):
    img = _map(tmp_path / "m.t12-f48.png", _lower())
    out = {}
    for where in PP.BAR_PLACES:
        code, res = run_json("plot", "panel", img, *BASE, "--scale-bar", "200", "--scale-bar-pt", "7",
                             "--scale-bar-where", where, "-o", str(tmp_path / where))
        assert code == 0, res
        out[where], = res["result"]["scale_bars"]
        assert res["result"]["scale_bar_um"] == 200 and out[where]["label"] == "200 µm"
        assert out[where]["bar_mm"] == pytest.approx([200 / (W * UPP) * PANEL, 0.5])
        assert _spans(tmp_path / where)["200 µm"] == 7
    h_mm = PANEL * H / W
    assert out["lower-left"]["x_mm"] == pytest.approx(PP.EDGE_MM)
    assert out["lower-right"]["x_mm"] + out["lower-right"]["w_mm"] == pytest.approx(PANEL - PP.EDGE_MM, abs=0.02)
    assert out["lower-left"]["y_mm"] + out["lower-left"]["h_mm"] == pytest.approx(h_mm - PP.EDGE_MM, abs=0.02)
    bs = out["black-space"]                                  # the lowest empty place: just above the drawn part
    assert bs["where"] == "black-space" and bs["drawn_fraction_under"] == 0
    assert bs["y_mm"] + bs["h_mm"] <= 0.45 * h_mm and bs["y_mm"] > 0.45 * h_mm - bs["h_mm"] - 1.0
    # on the PNG: the bar is 0.5 mm thick and 200 µm long (lower-left: it starts at the box's left)
    png = _png(tmp_path / "lower-left")
    rec = out["lower-left"]
    white = _is(_box_px(png, dict(rec, w_mm=rec["bar_mm"][0])), (255, 255, 255))
    assert white.all(1).sum() == pytest.approx(0.5 * PX, abs=1.5)             # rows that are white all along
    row = _is(png[int(round((STRIP + rec["y_mm"] + 0.55 * rec["h_mm"] + 0.25) * PX))], (255, 255, 255))
    run = np.flatnonzero(row[: int((rec["x_mm"] + rec["bar_mm"][0] + 0.5) * PX)])
    assert (run[-1] - run[0] + 1) / PX == pytest.approx(rec["bar_mm"][0], abs=0.1)
    # a label of one's own, and millimetres for a long bar on a large map
    code, res = run_json("plot", "panel", img, *BASE, "--scale-bar", "100", "--scale-bar-label", "0.1 mm",
                         "-o", str(tmp_path / "lab"))
    assert code == 0 and res["result"]["scale_bars"][0]["label"] == "0.1 mm"
    assert res["result"]["scale_bars"][0]["where"] == "lower-right"
    big = tmp_path / "big.t12-f48.png"
    Image.fromarray(COLORS[_labels(_lower())]).save(big)
    write_sidecar(big, Orient.parse("raw").place(0, 0, 10.0, W, H), {"kind": "factors"})    # 7.16 mm wide
    code, res = run_json("plot", "panel", str(big), *BASE, "--scale-bar", "2000", "--scale-bar-where",
                         "black-space", "-o", str(tmp_path / "mm"))
    assert code == 0 and res["result"]["scale_bars"][0]["label"] == "2 mm"
    assert _spans(tmp_path / "mm")["2 mm"] == 7
    code, res = run_json("plot", "panel", img, *BASE, "--scale-bar", "400", "--scale-bar-where", "lower-left",
                         "-o", str(tmp_path / "long"))
    assert code == 4 and "shorter bar" in res["message"]


# ---------------------------------------------------------------- inset and its box

@pytest.mark.parametrize("orient,pos", [("raw", "lower-left"), ("yup", "upper-right")])
def test_inset_and_box_on_the_main_map(tmp_path, run_json, orient, pos):
    drawn = _lower(0.0)                                      # everything drawn: lines stand out against colours
    img = _map(tmp_path / "m.t12-f48.png", drawn, orient=orient)
    box = (1100.0, 2100.0, 1150.0, 2140.0)                   # 50 x 40 µm
    ins = tmp_path / "ins.t12-f48.png"
    o = Orient.parse(orient)
    a = np.zeros((320, 400, 3), "uint8")
    a[:] = (120, 120, 120)
    Image.fromarray(o.apply(a)).save(ins)
    write_sidecar(ins, o.place(box[0], box[1], 0.125, 400, 320), {"kind": "factors"})
    code, res = run_json("plot", "panel", img, *BASE, "--inset", str(ins), "--inset-pos", pos,
                         "--inset-frac", "0.56", "--inset-scale-bar", "20", "--scale-bar", "0",
                         "-o", str(tmp_path / "i"))
    assert code == 0, res
    rec = res["result"]["inset"]
    h_mm = PANEL * H / W
    # the box: (x - xmin) and (y - ymin) of the two sidecars at 0.1 mm per µm; y runs up with yup
    x0, x1 = 10.0, 15.0
    y0, y1 = (10.0, 14.0) if orient == "raw" else (h_mm - 14.0, h_mm - 10.0)
    xs, ys = sorted({round(p[0], 3) for p in rec["box_mm"]}), sorted({round(p[1], 3) for p in rec["box_mm"]})
    assert xs == pytest.approx([x0, x1], abs=0.01) and ys == pytest.approx([y0, y1], abs=0.01)
    png = _png(tmp_path / "i")
    white = (255, 255, 255)
    for x, y in (((x0 + x1) / 2, y0), ((x0 + x1) / 2, y1), (x0, (y0 + y1) / 2), (x1, (y0 + y1) / 2)):
        assert _is(_at(png, x, y), white), (x, y)                              # on the four sides
    assert not _is(_at(png, (x0 + x1) / 2, (y0 + y1) / 2), white)              # not filled
    assert not _is(_at(png, x0 - 0.5, (y0 + y1) / 2), white)
    line = _is(png[int(round((STRIP + (y0 + y1) / 2) * PX)), int((x0 - 0.5) * PX):int((x0 + 0.5) * PX)], white,
               tol=150)
    assert line.sum() == pytest.approx(0.6 / 72 * DPI, abs=1.5)                # 0.6 pt wide
    row = _is(png[int(round((STRIP + y0) * PX)), int((x0 + 0.3) * PX):int((x1 - 0.3) * PX)], white)
    assert row.all()                                                           # solid, not dashed
    # the inset: 0.56 of the panel wide, in its corner, with a white border of 0.8 pt
    iw = 0.56 * PANEL
    ih = iw * 320 / 400
    ix, iy = (0.0, h_mm - ih) if pos == "lower-left" else (PANEL - iw, 0.0)
    assert rec["rect_mm"] == pytest.approx([ix, iy, iw, ih], abs=0.01) and rec["pos"] == pos
    assert _is(_at(png, ix + iw / 2, iy + ih / 2), (120, 120, 120))
    edge_y = iy if pos == "lower-left" else iy + ih          # the border that lies inside the panel
    edge_x = ix + iw if pos == "lower-left" else ix
    assert _is(_at(png, ix + iw / 2, edge_y), white) and _is(_at(png, edge_x, iy + ih / 2), white)
    col = _is(png[int((STRIP + edge_y - 0.5) * PX):int((STRIP + edge_y + 0.5) * PX),
                  int(round((ix + iw / 2) * PX))], white, tol=150)
    assert col.sum() == pytest.approx(0.8 / 72 * DPI, abs=1.5)
    # its own scale bar: 20 µm of the 50 µm wide inset, 0.5 mm thick, label at 7 pt
    sb = rec["scale_bar"]
    assert sb["bar_mm"] == pytest.approx([20 / 50 * iw, 0.5], abs=0.01) and sb["label"] == "20 µm"
    assert _spans(tmp_path / "i")["20 µm"] == 7
    prov = json.loads((tmp_path / "i.panel.plot.provenance.json").read_text())
    assert prov["params"]["inset"]["box_um"] == list(box)
    assert prov["inputs"]["inset"] == str(ins)


def test_corner_bar_on_the_inset_is_said(tmp_path, run_json):
    """A lower-left bar under a lower-left inset would be hidden: the log says so; black-space keeps clear."""
    img = _map(tmp_path / "m.t12-f48.png", _lower())
    ins = tmp_path / "ins.t12-f48.png"
    Image.new("RGB", (400, 320), (120, 120, 120)).save(ins)
    write_sidecar(ins, Orient.parse("raw").place(1100.0, 2100.0, 0.125, 400, 320), {"kind": "factors"})
    common = [img, *BASE, "--inset", str(ins), "--inset-pos", "lower-left", "--inset-frac", "0.56", "--scale-bar",
              "50"]
    code, res = run_json("plot", "panel", *common, "--scale-bar-where", "lower-left", "-o", str(tmp_path / "ll"))
    assert code == 0 and any("lies on the inset" in w for w in res["warnings"]), res
    code, res = run_json("plot", "panel", *common, "--scale-bar-where", "lower-right", "-o", str(tmp_path / "lr"))
    assert code == 0 and not any("lies on the inset" in w for w in res["warnings"]), res
    code, res = run_json("plot", "panel", *common, "--scale-bar-where", "black-space", "-o", str(tmp_path / "bs"))
    assert code == 0 and not any("lies on the inset" in w for w in res["warnings"]), res
    bar, rect = res["result"]["scale_bars"][0], res["result"]["inset"]["rect_mm"]
    assert bar["where"] == "black-space" and bar["y_mm"] + bar["h_mm"] <= rect[1]      # above the inset


def test_legend_shares_of_a_table_with_several_samples(tmp_path):
    p = tmp_path / "multi.composition.tsv"
    p.write_text("sample\troi\tlayer\tK\tfraction\ns1\tmuscle\tt12-f48\t1\t0.25\ns2\tmuscle\tt12-f48\t1\t0.75\n"
                 "s2\tskin\tt12-f48\t1\t0.5\n")
    shares, roi, _ = PP.read_shares(f"{p}:s2/muscle")
    assert shares == {("t12-f48", 1): 0.75} and roi == "s2/muscle"
    shares, roi, _ = PP.read_shares(f"{p}:skin")             # a bare name that one Sample holds
    assert shares == {("t12-f48", 1): 0.5} and roi == "s2/skin"
    with pytest.raises(Exception, match="s1/muscle"):        # two Samples hold it: the choices are named
        PP.read_shares(f"{p}:muscle")


def test_inset_errors(tmp_path, run_json):
    img = _map(tmp_path / "m.t12-f48.png", _lower())
    bare = tmp_path / "bare.png"
    Image.new("RGB", (40, 40)).save(bare)
    code, res = run_json("plot", "panel", img, "--inset", str(bare), "-o", str(tmp_path / "e1"))
    assert code == 4 and "sidecar" in res["message"]
    far = tmp_path / "far.png"
    Image.new("RGB", (40, 40)).save(far)
    write_sidecar(far, Orient.parse("raw").place(9000, 9000, 0.5, 40, 40), {})
    code, res = run_json("plot", "panel", img, "--inset", str(far), "-o", str(tmp_path / "e2"))
    assert code == 4 and "none of the images" in res["message"]
    near = tmp_path / "near.png"
    Image.new("RGB", (40, 200)).save(near)
    write_sidecar(near, Orient.parse("raw").place(1100, 2100, 0.5, 40, 200), {})
    code, res = run_json("plot", "panel", img, "--inset", str(near), "--inset-frac", "1", "-o", str(tmp_path / "e3"))
    assert code == 4 and "smaller fraction" in res["message"]


# ---------------------------------------------------------------- ROI outline style

def test_roi_style_solid(tmp_path, run_json):
    img = _map(tmp_path / "m.t12-f48.png", _lower(0.0))
    roi = tmp_path / "r.geojson"
    roi.write_text(json.dumps({"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": {"name": "r"},
        "geometry": {"type": "Polygon", "coordinates": [[[1100, 2200], [1250, 2200], [1250, 2400], [1100, 2400],
                                                         [1100, 2200]]]}}]}))
    share = {}
    for style in ("dashed", "solid"):
        extra = ["--roi-style", style] if style == "solid" else []        # dashed is the default
        code, res = run_json("plot", "panel", img, *BASE, "-r", str(roi), *extra, "--scale-bar", "0",
                             "-o", str(tmp_path / style))
        assert code == 0, res
        png = _png(tmp_path / style)
        row = png[int(round((STRIP + 20.0) * PX)), int(10.5 * PX):int(24.5 * PX)]    # the top side, y = 2200 µm
        share[style] = _is(row, (255, 255, 255)).mean()
        assert res["result"].get("roi_style") == ("solid" if style == "solid" else None)
    assert share["solid"] == 1.0 and 0.4 < share["dashed"] < 0.8


# ---------------------------------------------------------------- connectors to both sides

def _locator(path):
    a = np.zeros((150, 200, 3), "uint8")
    a[:] = (40, 70, 200)
    Image.fromarray(a).save(path)
    write_sidecar(path, Orient.parse("raw").place(0, 0, 2.0, 200, 150), {"kind": "raster", "layer": "dapi"})
    return str(path)


def test_connectors_reach_both_edges(tmp_path, run_json):
    loc = _locator(tmp_path / "sec.dapi-raster.png")         # 400 x 300 µm shown 35.8 x 26.85 mm
    code, res = run_json("plot", "panel", loc, *BASE, "--letter", "E", "--overview-box", "100,100,200,180",
                         "--overview-connectors", "sides", "--scale-bar", "0", "-o", str(tmp_path / "loc"))
    assert code == 0, res
    rec, = res["result"]["locators"]
    f = PANEL / 400.0
    h_mm = 300 * f
    assert sorted({round(p[0], 2) for p in rec["box_mm"]}) == pytest.approx([100 * f, 200 * f], abs=0.01)
    ends = [c[1] for c in rec["connectors_mm"]]
    assert np.ravel(ends) == pytest.approx(np.ravel([[0, 0], [0, h_mm], [PANEL, 0], [PANEL, h_mm]]), abs=0.01)
    starts = [c[0] for c in rec["connectors_mm"]]
    assert np.ravel(starts) == pytest.approx(np.ravel(
        [[100 * f, 100 * f], [100 * f, 180 * f], [200 * f, 100 * f], [200 * f, 180 * f]]), abs=0.01)
    png = _png(tmp_path / "loc")
    top, bot, wpx = int(round(STRIP * PX)), png.shape[0], png.shape[1]
    blue = (40, 70, 200)
    k = int(0.5 * PX)                                        # the lines end in the image's four corners
    for name, part in (("upper left", png[top:top + k, :k]), ("lower left", png[bot - k:, :k]),
                       ("upper right", png[top:top + k, wpx - k:]), ("lower right", png[bot - k:, wpx - k:])):
        assert (~_is(part, blue, tol=60)).mean() > 0.2, name
        assert _is(part, (255, 255, 255)).any() and _is(part, (0, 0, 0)).any(), name
    for x in (0, wpx - 1):                                   # and touch the left and the right edge
        colmn = png[top:, x]
        assert (~_is(colmn, blue, tol=60)).sum() >= 4, x
    mid = png[top + int(h_mm / 2 * PX), :int(100 * f * PX) - 6]                # no line across the middle left
    assert _is(mid, blue).all()
    assert png[: top - 2, int(5 * PX):].min() == 255         # nothing is drawn into the strip beside the letter
    assert png[int(4 * PX): top - 2].min() == 255            # nor below it: the lines stop at the image's top
    # with --overview above a row of panels the lines run to the overview's own edges
    zoom = _map(tmp_path / "z.t12-f48.png", _lower())
    code, res = run_json("plot", "panel", zoom, "--overview", loc, "--overview-box", "100,100,200,180",
                         "--connectors", "sides", "-o", str(tmp_path / "ov"))
    assert code == 0, res
    o = res["result"]["overview"]
    assert o["connectors_style"] == "sides" and len(o["connectors_mm"]) == 4
    assert [c[1][0] for c in o["connectors_mm"]] == pytest.approx([0, 0, o["mm"][0], o["mm"][0]])
    code, res = run_json("plot", "panel", zoom, "--connectors", "sides", "-o", str(tmp_path / "e"))
    assert code == 4 and "--overview-box" in res["message"]


# ---------------------------------------------------------------- items made one by one line up on a page

def test_items_line_up_in_figures_compose(tmp_path, run_json):
    img = _map(tmp_path / "m.t12-f48.png", _lower())
    for name, extra in (("a", ["--letter", "A", "--title", "Two lines\\nof title"]), ("b", ["--letter", "B"]),
                        ("c", [])):
        code, res = run_json("plot", "panel", img, *BASE, *extra, "--scale-bar", "0", "-o", str(tmp_path / name))
        assert code == 0, res
    row = ",".join(str(tmp_path / f"{n}.panel.png") for n in "abc")
    code, res = run_json("figures", "compose", "--row", row, "--width-mm", "111.4", "--gap-mm", "2", "--dpi", "300",
                         "-o", str(tmp_path / "page"))
    assert code == 0, res
    panels = res["result"]["panels"]
    assert {p["y_mm"] for p in panels} == {0.0} and len({p["height_mm"] for p in panels}) == 1
    assert [p["width_mm"] for p in panels] == pytest.approx([PANEL] * 3, abs=0.02)
    page = np.asarray(Image.open(tmp_path / "page.compose.png").convert("RGB")).astype(int)
    tops = []
    for p in panels:                                         # every map starts at the same height on the page
        x = int((p["x_mm"] + p["width_mm"] / 2) / 25.4 * 300)
        tops.append(int(np.argmax(page[:, x].sum(-1) < 60)))
    assert max(tops) - min(tops) <= 1 and tops[0] == pytest.approx(STRIP / 25.4 * 300, abs=2)


# ---------------------------------------------------------------- --title-gap-mm (space between letter and title)

def _title_ink_mm(img, strip_mm, from_mm):
    """First inked column (mm from the left) of the strip's lower part, right of from_mm: where the title starts."""
    ink = img[int((strip_mm - 5.0) * PX): int(strip_mm * PX) - 2, int(from_mm * PX):].sum(-1) < 380
    return from_mm + np.flatnonzero(ink.any(0))[0] / PX


def test_title_gap_mm(tmp_path, run_json, capsys):
    img = _map(tmp_path / "m.t12-f48.png", _lower())
    strip_mm, title = 5.5, "Top cluster in\\nthe facial muscle"
    call = ["plot", "panel", img, "--panel-mm", str(PANEL), "--strip-mm", str(strip_mm), "--dpi", str(DPI),
            "--letter", "C", "--title", title, "--scale-bar", "0"]
    code, d = run_json(*call, "-o", str(tmp_path / "d"))
    assert code == 0, d
    code, g = run_json(*call, "--title-gap-mm", "2.2", "-o", str(tmp_path / "g"))
    assert code == 0, g
    code, same = run_json(*call, "--title-gap-mm", "1.2", "-o", str(tmp_path / "same"))
    assert code == 0, same
    fam = d["result"]["font"]["family"]
    lw = F.text_mm("C", 14, weight="bold", family=fam)
    sd, sg = d["result"]["strips"][0], g["result"]["strips"][0]
    # the default is as before (1.2 mm right of the letter) and its Record does not name the option
    assert sd["title_x_mm"] == pytest.approx(lw + 1.2, abs=0.01)
    assert "title_gap_mm" not in d["result"]
    assert "title_gap_mm" not in json.loads((tmp_path / "d.panel.plot.provenance.json").read_text())["params"]
    pd_, pg = _png(tmp_path / "d"), _png(tmp_path / "g")
    assert np.array_equal(pd_, _png(tmp_path / "same"))          # the default gap given by hand: the same pixels
    # 2.2 mm: the title starts exactly 1.0 mm further right, in the Record and on the PNG; nothing else moves
    assert sg["title_x_mm"] - sd["title_x_mm"] == pytest.approx(1.0, abs=0.002)
    assert g["result"]["title_gap_mm"] == 2.2
    assert json.loads((tmp_path / "g.panel.plot.provenance.json").read_text())["params"]["title_gap_mm"] == 2.2
    xd, xg = _title_ink_mm(pd_, strip_mm, lw + 0.3), _title_ink_mm(pg, strip_mm, lw + 0.3)
    assert xg - xd == pytest.approx(1.0, abs=1.5 / PX)
    assert pd_.shape == pg.shape and g["result"]["size_mm"] == d["result"]["size_mm"]
    lpx = int(np.ceil(lw * PX)) + 2
    assert np.array_equal(pd_[:, :lpx], pg[:, :lpx])              # the letter
    assert np.array_equal(pd_[int(strip_mm * PX) + 1:], pg[int(strip_mm * PX) + 1:])   # the map
    spans = _spans(tmp_path / "g")
    assert spans["C"] == 14 and spans["Top cluster in"] == 7 and spans["the facial muscle"] == 7
    # without a letter the gap does not apply: the title stays 0.3 mm from the left
    nl = [a for a in call if a not in ("--letter", "C")]
    code, n0 = run_json(*nl, "-o", str(tmp_path / "n0"))
    code2, n1 = run_json(*nl, "--title-gap-mm", "2.2", "-o", str(tmp_path / "n1"))
    assert code == 0 and code2 == 0
    assert n0["result"]["strips"][0]["title_x_mm"] == n1["result"]["strips"][0]["title_x_mm"] == PP.TITLE_LEFT_MM
    assert np.array_equal(_png(tmp_path / "n0"), _png(tmp_path / "n1"))
    # the width warning counts the gap in force: a title that fits at 1.2 mm and not at 20 mm
    import matplotlib.pyplot as plt
    fig, pt = plt.figure(), dict(PP.STRIP_PT)
    capsys.readouterr()
    PP.draw_strip(fig, 0, 30, PANEL, strip_mm, "C", PP.strip_title(title), pt, PANEL, 40, fam)
    assert "wide beside its letter" not in capsys.readouterr().err
    rec = PP.draw_strip(fig, 0, 30, PANEL, strip_mm, "C", PP.strip_title(title), pt, PANEL, 40, fam, title_gap_mm=20)
    plt.close(fig)
    assert rec["title_x_mm"] == pytest.approx(lw + 20, abs=0.01)
    assert "wide beside its letter" in capsys.readouterr().err
    # rules: not below 0, and only with the strip
    code, res = run_json(*call, "--title-gap-mm", "-1", "-o", str(tmp_path / "x"))
    assert code == 4 and "--title-gap-mm must be 0 or above" in res["message"]
    code, res = run_json("plot", "panel", img, "--title-gap-mm", "2.2", "-o", str(tmp_path / "x"))
    assert code == 4 and "--strip-mm" in res["message"]
    for bad in ("nan", "inf"):                # not a length: refused like a negative value, nothing drawn
        code, res = run_json(*call, "--title-gap-mm", bad, "-o", str(tmp_path / "x"))
        assert code == 4 and "--title-gap-mm must be 0 or above" in res["message"]


def test_title_gap_mm_several_images_and_one_letter(tmp_path, run_json):
    img = _map(tmp_path / "m.t12-f48.png", _lower())
    size = ["--panel-mm", str(PANEL), "--strip-mm", "5.5", "--dpi", "200", "--scale-bar", "0", "--letter", "C"]
    row = ["plot", "panel", img, img, *size, "--title", "Top cluster in\\nthe facial muscle", "--titles", "i,ii",
           "--one-letter"]
    code, d = run_json(*row, "-o", str(tmp_path / "d"))
    assert code == 0, d
    code, g = run_json(*row, "--title-gap-mm", "2.2", "-o", str(tmp_path / "g"))
    assert code == 0, g
    (sd,), (sg,) = d["result"]["strips"], g["result"]["strips"]
    assert sg["title_x_mm"] - sd["title_x_mm"] == pytest.approx(1.0, abs=0.002)
    assert g["result"]["title_gap_mm"] == 2.2 and "title_gap_mm" not in d["result"]
    assert g["result"]["tile_titles"] == d["result"]["tile_titles"]      # the tile titles stay where they were
    # several images, a letter each: every strip gets the gap
    two = ["plot", "panel", img, img, *size, "--titles", "One,Two"]
    code, d = run_json(*two, "-o", str(tmp_path / "d2"))
    code2, g = run_json(*two, "--title-gap-mm", "2.2", "-o", str(tmp_path / "g2"))
    assert code == 0 and code2 == 0
    assert [round(b["title_x_mm"] - a["title_x_mm"], 3) for a, b in zip(d["result"]["strips"], g["result"]["strips"])] \
        == [1.0, 1.0]


# ---------------------------------------------------------------- --legend-gap-mm, --legend-no-title, --legend-pad-mm

def _legend_rows(img, from_mm):
    """Rows (mm from the top) that hold ink below from_mm: the legend under the images."""
    ink = (img[int(from_mm * PX) + 1:].sum(-1) < 600).any(1)
    return from_mm + (np.flatnonzero(ink) + 1) / PX


def test_legend_gap_and_no_title(tmp_path, run_json):
    legend, _ = _tables(tmp_path)
    img = _map(tmp_path / "m.t12-f48.png", _lower())
    call = ["plot", "panel", img, *BASE, "--scale-bar", "0", "--legend", legend.rsplit(":", 1)[0]]
    out = {}
    for name, extra in (("d", []), ("same", ["--legend-gap-mm", "1.5"]), ("g0", ["--legend-gap-mm", "0"]), ("g3", ["--legend-gap-mm", "3"]),
                        ("nt", ["--legend-gap-mm", "0", "--legend-no-title"]),
                        ("empty", ["--legend-gap-mm", "0", "--legend-title", ""]),
                        ("pad", ["--legend-gap-mm", "0", "--legend-no-title", "--legend-pad-mm", "3"])):
        code, res = run_json(*call, *extra, "-o", str(tmp_path / name))
        assert code == 0, res
        out[name] = (res["result"], _png(tmp_path / name),
                     json.loads((tmp_path / f"{name}.panel.plot.provenance.json").read_text())["params"])
    bottom = STRIP + out["d"][0]["images"][0]["panel_mm"][1] + 0.1   # just under the map
    d, same, g0, nt, empty, pad = (out[k] for k in ("d", "same", "g0", "nt", "empty", "pad"))
    # the default is as before, and its Record does not name the options
    assert np.array_equal(d[1], same[1])
    assert not {"legend_gap_mm", "legend_no_title", "legend_pad_mm"} & set(d[2])
    top = {k: _legend_rows(v[1], bottom)[0] - bottom for k, v in out.items()}
    assert top["d"] == pytest.approx(1.5, abs=0.5)           # the heading's ink starts a little under its line top
    assert top["g3"] - top["d"] == pytest.approx(1.5, abs=2 / PX) and top["g0"] < 0.6
    # no heading: the entries start right at the gap, and the figure is one text line shorter
    assert top["nt"] < 0.4 and np.array_equal(nt[1], empty[1])
    assert nt[0]["size_mm"][1] < g0[0]["size_mm"][1] - 1.5 and g0[0]["size_mm"][1] == pytest.approx(
        d[0]["size_mm"][1] - 1.5, abs=0.02)
    # with --strip-mm the figure's height holds the legend exactly: the last inked row is at its bottom edge
    for k, v in out.items():
        assert v[0]["size_mm"][1] - _legend_rows(v[1], bottom)[-1] < 0.6, k
    assert pad[0]["size_mm"][1] > nt[0]["size_mm"][1] + 1.0  # more space between the rows of entries
    assert g0[2]["legend_gap_mm"] == 0.0 and nt[2]["legend_no_title"] is True and empty[2]["legend_no_title"] == [0]
    assert pad[2]["legend_pad_mm"] == 3.0 and pad[0]["legend_pad_mm"] == 3.0
    code, res = run_json(*call, "--legend-gap-mm", "-1", "-o", str(tmp_path / "x"))
    assert code == 4 and "--legend-gap-mm must be 0 or above" in res["message"]
