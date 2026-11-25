"""`cartoagent plot panel --roi-labels / --roi-colors / --roi-highlight`: the names of the regions beside their
outlines on a print map (cartoagent/panel_print.py roi_label_places). A synthetic whole-section map with its
`cartoagent draw` sidecar and nine regions, some crowded and some at the image's edge; sizes are measured on the
written PDF (text spans) and PNG (pixels at a known dpi)."""

import json

import numpy as np
import pytest
from PIL import Image
from shapely.geometry import LineString, Polygon, box

from cartoagent import figures as F, panel_print as PP, tools
from cartoagent.orient import Orient, write_sidecar

pytest.importorskip("pypdf")

DPI = 600
PX = DPI / 25.4                       # pixels per mm of the PNG
PANEL, STRIP = 44.0, 7.53
W, H, UPP = 880, 1500, 5.0            # the map: 4400 x 7500 µm, shown 44 x 75 mm (1 mm per 100 µm)
ORIGIN = (1000.0, 2000.0)
MM = 100.0                            # µm per printed mm
COLORS = np.array([(0, 0, 0), (200, 70, 60), (60, 170, 90), (70, 110, 220)], "uint8")
BASE = ["--panel-mm", str(PANEL), "--strip-mm", str(STRIP), "--dpi", str(DPI), "--scale-bar", "0"]
# name -> box in printed mm from the map's top left corner (x0, y0, x1, y1)
NINE = {"R1": (7, 12, 13, 18),
        "R2": (13.4, 30, 18.4, 35), "R3": (19, 30, 24, 35), "R4": (24.6, 30, 29.6, 35),   # a crowded row
        "R5": (19, 35.6, 24, 40.6),                                                       # ... and one below R3
        "R6": (-1, 44, 4, 50), "R7": (30, -1, 36, 3), "R8": (39, 70, 45, 76),             # at the image's edge
        "R9": (20, 55, 23, 58)}


@pytest.fixture(autouse=True)
def _tools():
    tools.configure()
    yield
    tools.configure()


def _map(path, orient="raw"):
    """Tissue as an ellipse of three colours on black, with the sidecar of `cartoagent draw`."""
    yy, xx = np.mgrid[0:H, 0:W]
    drawn = ((xx - W / 2) / (0.36 * W)) ** 2 + ((yy - H / 2) / (0.4 * H)) ** 2 <= 1
    lab = np.zeros((H, W), int)
    lab[drawn] = 1 + ((xx // 40 + yy // 60) % 3)[drawn]
    o = Orient.parse(orient)
    Image.fromarray(o.apply(COLORS[lab])).save(path)
    write_sidecar(path, o.place(ORIGIN[0], ORIGIN[1], UPP, W, H), {"kind": "factors"})
    return str(path)


def _rois(path, boxes):
    feats = []
    for name, (x0, y0, x1, y1) in boxes.items():
        ring = [[ORIGIN[0] + x * MM, ORIGIN[1] + y * MM] for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1),
                                                                      (x0, y0))]
        feats.append({"type": "Feature", "properties": {"name": name},
                      "geometry": {"type": "Polygon", "coordinates": [ring]}})
    path.write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    return str(path)


def _png(prefix):
    return np.asarray(Image.open(f"{prefix}.panel.png").convert("RGB")).astype(int)


def _crop(img, rec, strip=STRIP):
    x0, y0 = int(np.floor(rec["x_mm"] * PX)), int(np.floor((strip + rec["y_mm"]) * PX))
    x1, y1 = int(np.ceil((rec["x_mm"] + rec["w_mm"]) * PX)), int(np.ceil((strip + rec["y_mm"] + rec["h_mm"]) * PX))
    return img[y0:y1, x0:x1]


def _is(px, rgb, tol=40):
    return np.abs(np.asarray(px) - np.asarray(rgb)).sum(-1) <= tol


def _rect(rec):
    return box(rec["x_mm"], rec["y_mm"], rec["x_mm"] + rec["w_mm"], rec["y_mm"] + rec["h_mm"])


def _clean(labels, boxes, w=PANEL, h=PANEL * H / W):
    """No name's box on another name's box, on any outline or inside any region, and every box on the map."""
    rects = {r["name"]: _rect(r) for r in labels}
    names = list(rects)
    for i, a in enumerate(names):
        assert box(0, 0, w, h).contains(rects[a]), a
        for b in names[i + 1:]:
            assert not rects[a].intersects(rects[b]), (a, b)
        for n, bb in boxes.items():
            assert rects[a].distance(box(*bb)) > 0.2, (a, n)     # clear of the outline and of the inside


# ---------------------------------------------------------------- the placement rule (no picture)

def test_places_beside_on_the_emptier_side_and_leaders_only_when_needed():
    drawn = np.zeros((400, 400), bool)
    drawn[:, 200:] = True                                    # right half drawn, left half empty
    fs = PP.FreeSpace(drawn, 40.0)
    g = box(18, 18, 22, 22)                                  # a region across the border of the two halves
    rec, = PP.roi_label_places(["R1"], [g], [(3.0, 2.0)], 40.0, 40.0, fs)
    assert rec["status"] == "beside" and rec["leader_mm"] is None and rec["drawn_fraction_under"] == 0
    assert rec["x_mm"] + rec["w_mm"] < 18 and PP.LABEL_CLEAR_MM <= rec["gap_mm"] <= PP.LABEL_TOUCH_MM
    assert abs(rec["y_mm"] + 1.0 - 20) < 0.3                 # level with the middle of the region
    # a region in a corridor lower than the name, closed on the left: the name goes past the corridor's end
    c, top, bottom, left = box(10, 20, 12, 21), box(8, 16, 17, 19.5), box(8, 21.5, 17, 25), box(8, 19.7, 9.5, 21.3)
    recs = PP.roi_label_places(["C", "top", "bottom", "left"], [c, top, bottom, left], [(3.0, 2.0)] * 4, 40.0, 40.0)
    by = {r["name"]: r for r in recs}
    assert by["C"]["status"] == "leader" and by["C"]["gap_mm"] > PP.LABEL_TOUCH_MM
    a, b = by["C"]["leader_mm"]
    assert b == [12.0, pytest.approx(b[1])] and 20 <= b[1] <= 21 and a[0] > 17      # from the box to C's right side
    assert np.hypot(a[0] - b[0], a[1] - b[1]) == pytest.approx(by["C"]["gap_mm"] + PP.LABEL_PAD_MM, abs=0.15)
    assert all(by[n]["status"] == "beside" and by[n]["leader_mm"] is None for n in ("top", "bottom", "left"))
    _clean(recs, {"C": c.bounds, "top": top.bounds, "bottom": bottom.bounds, "left": left.bounds}, 40.0, 40.0)


def test_no_place_is_forced_or_left_out():
    # nine regions in a tight grid: the middle one has no place outside the others within reach
    grid = {f"G{r}{c}": (5 + 10.4 * c, 5 + 10.4 * r, 15 + 10.4 * c, 15 + 10.4 * r) for r in range(3)
            for c in range(3)}
    recs = PP.roi_label_places(list(grid), [box(*b) for b in grid.values()], [(4.0, 2.0)] * 9, 41.0, 41.0)
    by = {r["name"]: r for r in recs}
    # ... so its name goes inside its own region, off its outline
    assert by["G11"]["status"] == "inside" and by["G11"]["leader_mm"] is None
    assert box(*grid["G11"]).buffer(-0.3).contains(_rect(by["G11"]))
    assert all(r["status"] == "beside" for r in recs if r["name"] != "G11")
    rects = [_rect(r) for r in recs]
    assert not any(a.intersects(b) for i, a in enumerate(rects) for b in rects[i + 1:])   # never on another name
    # 25 small regions in a tight grid: a name does not fit inside one, so the inner ones are forced; no leader
    # runs along another region's outline in the 0.4 mm lanes between them
    small = {f"S{r}{c}": (12 + 3.4 * c, 12 + 3.4 * r, 15 + 3.4 * c, 15 + 3.4 * r) for r in range(5)
             for c in range(5)}
    recs = PP.roi_label_places(list(small), [box(*b) for b in small.values()], [(4.0, 2.0)] * 25, 41.0, 41.0)
    by = {r["name"]: r for r in recs}
    assert by["S22"]["status"] == "forced" and by["S22"]["x_mm"] is not None
    assert {r["status"] for r in recs} <= {"beside", "leader", "forced"}
    for r in recs:
        if r["status"] == "leader":
            line = LineString(r["leader_mm"])
            assert all(line.distance(box(*b).exterior) > 0.1 for n, b in small.items() if n != r["name"]), r
    rects = [_rect(r) for r in recs]
    assert not any(a.intersects(b) for i, a in enumerate(rects) for b in rects[i + 1:])
    # a region that fills the map and holds another: its name goes inside it, outside the one it holds
    recs = PP.roi_label_places(["all", "in"], [box(-1, -1, 41, 41), box(10, 10, 30, 30)], [(4.0, 2.0)] * 2,
                               40.0, 40.0)
    assert recs[0]["status"] == "inside" and not _rect(recs[0]).buffer(0.3).intersects(box(10, 10, 30, 30))
    # other lines drawn on the map (the box of the inset's field) are kept clear, and so is an earlier leader
    mark = [(20, 30), (23, 30), (23, 33), (20, 33), (20, 30)]
    rec, = PP.roi_label_places(["N"], [box(23.6, 30, 27, 33)], [(1.7, 2.0)], 44.0, 75.0)
    assert _rect(rec).intersects(LineString(mark))                                  # without it: on the mark
    rec, = PP.roi_label_places(["N"], [box(23.6, 30, 27, 33)], [(1.7, 2.0)], 44.0, 75.0, lines=[mark])
    assert rec["status"] == "beside" and _rect(rec).distance(LineString(mark)) >= 0.3
    # everything on the map is taken (an inset over all of it): the name is left out
    fs = PP.FreeSpace(np.zeros((400, 400), bool), 40.0)
    fs.take(0, 0, 40, 40)
    rec, = PP.roi_label_places(["R1"], [box(18, 18, 22, 22)], [(3.0, 2.0)], 40.0, 40.0, fs)
    assert rec["status"] == "left out" and rec["x_mm"] is None
    rec, = PP.roi_label_places(["far"], [box(50, 50, 60, 60)], [(3.0, 2.0)], 40.0, 40.0)
    assert rec["status"] == "outside"
    # a region inside another: the outer one is only an outline for it, so its name may sit inside the outer one
    recs = PP.roi_label_places(["outer", "inner"], [box(5, 5, 35, 35), box(18, 18, 22, 22)], [(4.0, 2.0)] * 2,
                               40.0, 40.0)
    assert [r["status"] for r in recs] == ["beside", "beside"]
    assert box(5, 5, 35, 35).contains(_rect(recs[1])) and not box(5, 5, 35, 35).intersects(_rect(recs[0]))


# ---------------------------------------------------------------- the command

def test_nine_names_at_print_size(tmp_path, run_json):
    img, roi = _map(tmp_path / "m.t12-f48.png"), _rois(tmp_path / "nine.geojson", NINE)
    code, res = run_json("plot", "panel", img, *BASE, "-r", roi, "--roi-style", "solid", "--roi-labels",
                         "--roi-label-color", "#ff00ff", "--letter", "C", "--title", "Regions",
                         "-o", str(tmp_path / "nine"))
    assert code == 0, res
    assert not any("name" in w for w in res["warnings"]), res["warnings"]
    rec = res["result"]["roi"]["labels"]
    assert rec["pt"] == 6 and rec["by"] == "name"
    labels = rec["images"][0]["labels"]
    assert [r["name"] for r in labels] == list(NINE)
    assert all(r["status"] == "beside" and r["leader_mm"] is None and r["color"] == "#ff00ff" for r in labels)
    _clean(labels, NINE)
    # the names lie beside their own outline, the crowded ones included
    for r in labels:
        assert _rect(r).distance(box(*NINE[r["name"]])) <= PP.LABEL_TOUCH_MM + 0.05, r
    # R1 lies in the tissue's left part: its name goes to the empty side
    assert labels[0]["x_mm"] + labels[0]["w_mm"] < NINE["R1"][0]
    # the PDF holds each name once as text, 6 pt
    spans = [s for s in F.measure_pdf(f"{tmp_path / 'nine'}.panel.pdf")["spans"] if s["text"] in NINE]
    assert sorted(s["text"] for s in spans) == sorted(NINE) and {round(s["size"], 2) for s in spans} == {6.0}
    # ... and on the PNG the letters are as high as 6 pt capitals (0.716 x 6 pt = 1.52 mm)
    png = _png(tmp_path / "nine")
    for r in labels:
        ink = _is(_crop(png, r), (255, 0, 255), tol=120)
        rows = np.flatnonzero(ink.any(1))
        assert rows.size and (rows[-1] - rows[0] + 1) / PX == pytest.approx(PP.CAP * 6 * PP.PT, abs=0.12), r
        if r["name"] in ("R2", "R3", "R4", "R5", "R9"):                    # on tissue: the black halo shows
            assert _is(_crop(png, r), (0, 0, 0), tol=60).mean() > 0.1
    # a larger size is measured the same way
    code, res = run_json("plot", "panel", img, *BASE, "-r", roi, "--roi-labels", "name", "--roi-label-pt", "7",
                         "--roi-label-color", "#ff00ff", "-o", str(tmp_path / "seven"))
    assert code == 0, res
    labels7 = res["result"]["roi"]["labels"]["images"][0]["labels"]
    assert res["result"]["roi"]["labels"]["pt"] == 7
    _clean(labels7, NINE)
    png = _png(tmp_path / "seven")
    rows = np.flatnonzero(_is(_crop(png, labels7[0]), (255, 0, 255), tol=120).any(1))
    assert (rows[-1] - rows[0] + 1) / PX == pytest.approx(PP.CAP * 7 * PP.PT, abs=0.12)
    # the Record keeps where each name went
    prov = json.loads((tmp_path / "nine.panel.plot.provenance.json").read_text())
    assert isinstance(prov["inputs"], dict) and prov["inputs"]["rois"] == [roi]
    assert prov["params"]["roi"]["labels"]["images"][0]["labels"] == labels


def test_no_option_is_the_same_picture_and_colours(tmp_path, run_json):
    img, roi = _map(tmp_path / "m.t12-f48.png"), _rois(tmp_path / "nine.geojson", NINE)
    code, res = run_json("plot", "panel", img, *BASE, "-r", roi, "--roi-style", "solid", "-o", str(tmp_path / "a"))
    assert code == 0 and "roi" not in res["result"], res
    code, res = run_json("plot", "panel", img, *BASE, "-r", roi, "--roi-style", "solid", "--roi-labels", "none",
                         "-o", str(tmp_path / "b"))
    assert code == 0 and "roi" not in res["result"], res
    a = _png(tmp_path / "a")
    assert (a == _png(tmp_path / "b")).all()
    assert _is(a[int((STRIP + 12) * PX), int(8 * PX):int(12 * PX)], (255, 255, 255)).all()   # R1's top side, white
    # one colour per region, in order; a highlight over it; each name in its outline's colour
    cols = "#ffffff,#00ffff,#ffffff,#ffffff,#ffffff,#ffffff,#ffffff,#ffffff,#ffffff"
    code, res = run_json("plot", "panel", img, *BASE, "-r", roi, "--roi-style", "solid", "--roi-colors", cols,
                         "--roi-highlight", "R1", "--roi-highlight", "R9:#ff00ff", "--roi-labels",
                         "-o", str(tmp_path / "c"))
    assert code == 0, res
    rec = res["result"]["roi"]
    assert rec["colors"]["R1"] == "#ffd92f" and rec["colors"]["R2"] == "#00ffff" and rec["colors"]["R9"] == "#ff00ff"
    assert rec["colors"]["R3"] == "#ffffff"
    c = _png(tmp_path / "c")
    assert _is(c[int((STRIP + 12) * PX), int(8 * PX):int(12 * PX)], (255, 217, 47)).all()      # R1 highlighted
    assert _is(c[int((STRIP + 30) * PX), int(14 * PX):int(18 * PX)], (0, 255, 255)).all()      # R2 from the list
    assert _is(c[int((STRIP + 30) * PX), int(20 * PX):int(23 * PX)], (255, 255, 255)).all()    # R3 white
    by = {r["name"]: r for r in rec["labels"]["images"][0]["labels"]}
    assert by["R1"]["color"] == "#ffd92f" and by["R3"]["color"] == "#ffffff"
    assert _is(_crop(c, by["R1"]), (255, 217, 47), tol=90).mean() > 0.05
    assert _is(_crop(c, by["R3"]), (255, 255, 255), tol=90).mean() > 0.05
    # mistakes are said
    for extra, word in ((["--roi-colors", "#fff,#000"], "2 colours for 9 ROIs"),
                        (["--roi-highlight", "R12"], "no ROI named 'R12'"),
                        (["--roi-highlight", "R1:notacolour"], "not a colour")):
        code, res = run_json("plot", "panel", img, *BASE, "-r", roi, *extra, "-o", str(tmp_path / "x"))
        assert code == 4 and word in res["message"], res
    code, res = run_json("plot", "panel", img, *BASE, "--roi-labels", "-o", str(tmp_path / "x"))
    assert code == 4 and "-r ROI.geojson" in res["message"], res


def test_names_keep_clear_of_the_legend_the_scale_bar_and_warn(tmp_path, run_json):
    (tmp_path / "colors.tsv").write_text("layer\tK\tname\thex\nt12-f48\t1\tMyofiber\t#c8463c\n"
                                         "t12-f48\t2\tStroma\t#3caa5a\n")
    img = _map(tmp_path / "m.t12-f48.png")
    # R7 at the top edge, where the legend goes; R8 in the lower right corner, where the scale bar goes
    roi = _rois(tmp_path / "nine.geojson", NINE)
    args = ["plot", "panel", img, "--panel-mm", str(PANEL), "--strip-mm", str(STRIP), "--dpi", str(DPI),
            "-r", roi, "--roi-style", "solid", "--roi-labels", "--legend-inside",
            f"t12-f48:{tmp_path / 'colors.tsv'}:1,2", "--scale-bar", "1000", "--scale-bar-where", "lower-left"]
    code, res = run_json(*args, "-o", str(tmp_path / "busy"))
    assert code == 0, res
    labels = res["result"]["roi"]["labels"]["images"][0]["labels"]
    _clean(labels, NINE)
    taken = [_rect(res["result"]["legend_inside"][0]), _rect(res["result"]["scale_bars"][0])]
    for r in labels:
        assert all(not _rect(r).intersects(t) for t in taken), r
    # the thin scale bar (lower right, label above it) is kept clear too
    thin = [a for a in args if a not in ("--scale-bar-where", "lower-left")]
    code, res = run_json(*thin, "-o", str(tmp_path / "thin"))
    assert code == 0, res
    bar = box(PANEL * 0.96 - 10, 75 * 0.93, PANEL * 0.96, 75 * 0.96)
    for r in res["result"]["roi"]["labels"]["images"][0]["labels"]:
        assert not _rect(r).intersects(bar), r
    # a tight grid: the name of the middle region has no clean place; it is written anyway and the log names it
    grid = {f"G{r}{c}": (6 + 10.4 * c, 20 + 10.4 * r, 16 + 10.4 * c, 30 + 10.4 * r) for r in range(3)
            for c in range(3)}
    roi = _rois(tmp_path / "grid.geojson", grid)
    code, res = run_json("plot", "panel", img, *BASE, "-r", roi, "--roi-labels", "-o", str(tmp_path / "grid"))
    assert code == 0, res
    warned = [w for w in res["warnings"] if "is written inside its region" in w]
    assert len(warned) == 1 and "'G11'" in warned[0], res["warnings"]
    by = {r["name"]: r for r in res["result"]["roi"]["labels"]["images"][0]["labels"]}
    assert by["G11"]["status"] == "inside" and all(v["status"] == "beside" for k, v in by.items() if k != "G11")
    # small regions in a tight grid: a name does not fit inside; the forced ones are named in the log
    small = {f"S{r}{c}": (12 + 3.4 * c, 25 + 3.4 * r, 15 + 3.4 * c, 28 + 3.4 * r) for r in range(5)
             for c in range(5)}
    roi = _rois(tmp_path / "small.geojson", small)
    code, res = run_json("plot", "panel", img, *BASE, "-r", roi, "--roi-labels", "-o", str(tmp_path / "small"))
    assert code == 0, res
    forced = [r["name"] for r in res["result"]["roi"]["labels"]["images"][0]["labels"] if r["status"] == "forced"]
    warned = [w for w in res["warnings"] if "no free place for the name" in w]
    assert "S22" in forced and len(warned) == len(forced) and any("'S22'" in w for w in warned)


def test_names_keep_off_the_box_of_the_insets_field_and_colours_are_hex(tmp_path, run_json):
    img = _map(tmp_path / "m.t12-f48.png")
    ins = tmp_path / "inset.t12-f48.png"                    # a closer draw of 20-23 x 30-33 mm of the map
    Image.fromarray(np.full((300, 300, 3), 90, "uint8")).save(ins)
    write_sidecar(ins, Orient.parse("raw").place(ORIGIN[0] + 20 * MM, ORIGIN[1] + 30 * MM, 1.0, 300, 300),
                  {"kind": "factors"})
    roi = _rois(tmp_path / "near.geojson", {"N": (23.6, 30, 27, 33)})   # just right of that field
    code, res = run_json("plot", "panel", img, *BASE, "-r", roi, "--roi-labels", "--roi-highlight", "N",
                         "--inset", str(ins), "--inset-frac", "0.3", "-o", str(tmp_path / "ins"))
    assert code == 0, res
    rec, = res["result"]["roi"]["labels"]["images"][0]["labels"]
    q = res["result"]["inset"]["box_mm"]
    x, y, w, h = res["result"]["inset"]["rect_mm"]
    assert rec["status"] == "beside" and _rect(rec).distance(LineString(q + q[:1])) >= 0.3
    assert not _rect(rec).intersects(box(x, y, x + w, y + h))
    assert res["result"]["roi"]["colors"] == {"N": "#ffd92f"} and rec["color"] == "#ffd92f"
    # a highlight alone: the other regions are recorded as hex too, and the names take those colours
    roi = _rois(tmp_path / "nine.geojson", NINE)
    code, res = run_json("plot", "panel", img, *BASE, "-r", roi, "--roi-labels", "--roi-highlight", "R1",
                         "-o", str(tmp_path / "hl"))
    assert code == 0, res
    assert res["result"]["roi"]["colors"]["R2"] == "#ffffff"
    assert [r["color"] for r in res["result"]["roi"]["labels"]["images"][0]["labels"]][:2] == ["#ffd92f", "#ffffff"]


@pytest.mark.parametrize("orient", ["rot90", "yup"])
def test_turned_maps_several_images_and_one_letter(tmp_path, run_json, orient):
    raw, turned = _map(tmp_path / "raw.t12-f48.png"), _map(tmp_path / f"{orient}.t12-f48.png", orient)
    roi = _rois(tmp_path / "nine.geojson", NINE)
    code, res = run_json("plot", "panel", raw, turned, "--panel-mm", str(PANEL), "--strip-mm", str(STRIP), "--dpi",
                         "300", "--scale-bar", "0", "-r", roi, "--roi-style", "solid", "--roi-labels", "--letter",
                         "C", "--title", "Regions", "--titles", "i,ii", "--one-letter", "-o", str(tmp_path / "two"))
    assert code == 0, res
    first, second = res["result"]["roi"]["labels"]["images"]
    assert first["image"] == raw and second["image"] == turned
    f = res["result"]["images"][0]["panel_mm"][0] / PANEL     # the widest image gets --panel-mm
    _clean(first["labels"], {n: tuple(v * f for v in b) for n, b in NINE.items()}, PANEL * f, 75 * f)
    # on the turned map every outline is where the map's own µm -> pixel map puts it, and its name beside it
    o = Orient.parse(orient).place(ORIGIN[0], ORIGIN[1], UPP, W, H)
    (wp, hp), (w_mm, h_mm) = o.size, res["result"]["images"][1]["panel_mm"]
    turned_boxes = {}
    for name, (x0, y0, x1, y1) in NINE.items():
        u, v = o.to_px([ORIGIN[0] + x0 * MM, ORIGIN[0] + x1 * MM], [ORIGIN[1] + y0 * MM, ORIGIN[1] + y1 * MM])
        u, v = np.asarray(u) / wp * w_mm, np.asarray(v) / hp * h_mm
        turned_boxes[name] = (u.min(), v.min(), u.max(), v.max())
    _clean(second["labels"], turned_boxes, w_mm, h_mm)
    for r in second["labels"]:
        assert r["status"] == "beside" and Polygon(_rect(r).exterior).distance(box(*turned_boxes[r["name"]])) \
            <= PP.LABEL_TOUCH_MM + 0.05, r


def test_without_the_options_the_pixels_are_those_of_the_last_commit(tmp_path):
    """The same `plot panel` commands with the code of the last commit (`git archive HEAD`, another process) and
    with this code: outlines, a legend inside the map, both scale-bar styles, turned maps."""
    import os
    import subprocess
    import sys
    sys.path.insert(0, os.path.dirname(__file__))
    from test_plot_crosstab_more import REPO, head_package
    sys.path.pop(0)
    head = head_package(tmp_path / "head")
    if head is None:
        pytest.skip("git archive HEAD is not available here")
    (tmp_path / "colors.tsv").write_text("layer\tK\tname\thex\nt12-f48\t1\tMyofiber\t#c8463c\n")
    raw, turned = _map(tmp_path / "raw.t12-f48.png"), _map(tmp_path / "rot90.t12-f48.png", "rot90")
    roi = _rois(tmp_path / "nine.geojson", NINE)
    size = ["--panel-mm", str(PANEL), "--strip-mm", str(STRIP), "--dpi", "200"]
    runs = {"dashed": [raw, "-r", roi, "--dpi", "200"],
            "print": [raw, *size, "-r", roi, "--roi-style", "solid", "--legend-inside",
                      f"t12-f48:{tmp_path / 'colors.tsv'}:1", "--scale-bar", "1000", "--scale-bar-where",
                      "lower-left"],
            "row": [raw, turned, *size, "-r", roi, "--titles", "i,ii", "--one-letter", "--letter", "C"]}
    for which, root in (("head", head), ("now", REPO)):
        env = dict(os.environ, PYTHONPATH=str(root), MPLBACKEND="Agg")
        for name, opts in runs.items():
            r = subprocess.run([sys.executable, "-P", "-m", "cartoagent", "plot", "panel", *opts, "-o",
                                str(tmp_path / f"{which}-{name}")], env=env, capture_output=True, text=True)
            assert r.returncode == 0, (which, name, r.stderr[-2000:])
    for name in runs:
        a = np.asarray(Image.open(tmp_path / f"head-{name}.panel.png").convert("RGBA"))
        b = np.asarray(Image.open(tmp_path / f"now-{name}.panel.png").convert("RGBA"))
        assert a.shape == b.shape and (a == b).all(), f"{name}: the picture changed"
