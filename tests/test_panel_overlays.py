"""`cartoagent plot panel --overlay FILE`: lines, polygons, circles and markers drawn over a map from a YAML file,
in the image's µm frame and orientation. A synthetic 213 µm field at 0.25 µm/px; what was drawn is read from the
result and checked on the written PNG (pixels at a known dpi)."""

import json

import numpy as np
import pytest
from PIL import Image

from cartoagent import overlays as OV, tools
from cartoagent.orient import Orient, write_sidecar

DPI = 600
PX = DPI / 25.4                       # pixels per mm of the PNG
STRIP = 7.53
N, UPP = 852, 0.25                    # 213 µm
X0, Y0 = 5000.0, 7000.0
MM = 42.6                             # the map's side on the page: 5 µm per mm
UM_PER_MM = N * UPP / MM
WHITE = (255, 255, 255)


@pytest.fixture(autouse=True)
def _tools():
    tools.configure()
    yield
    tools.configure()


def um(fx, fy):
    return X0 + fx * N * UPP, Y0 + fy * N * UPP


def _field(tmp_path, orient="yup", name="field.png"):
    """A black 852 x 852 px map at 0.25 µm/px with a few grey pixels, drawn with `orient`."""
    arr = np.zeros((N, N, 3), "uint8")
    arr[::97, ::89] = 60
    place = Orient.parse(orient).place(X0, Y0, UPP, N, N)
    Image.fromarray(place.apply(arr)).save(tmp_path / name)
    write_sidecar(tmp_path / name, place, {"kind": "factors"})
    return str(tmp_path / name)


def _mm(x, y, orient="yup"):
    """µm -> mm from the map's top left corner, for a raw or a yup image."""
    fx, fy = (x - X0) / (N * UPP), (y - Y0) / (N * UPP)
    return fx * MM, ((1 - fy) if orient == "yup" else fy) * MM


def _overlay(tmp_path, layers, name="overlay.yaml"):
    (tmp_path / name).write_text("overlays:\n" + "".join(f"  - {json.dumps(lay)}\n" for lay in layers))
    return str(tmp_path / name)


def _panel(run_json, tmp_path, image, *more, out="p"):
    code, res = run_json("plot", "panel", image, "-o", str(tmp_path / out), "--panel-mm", str(MM), "--strip-mm",
                         str(STRIP), "--dpi", str(DPI), "--scale-bar", "0", *more)
    return code, res


def _png(tmp_path, out="p"):
    return np.asarray(Image.open(tmp_path / f"{out}.panel.png").convert("RGB")).astype(int)


def _at(img, x_mm, y_mm):
    return img[int(round((STRIP + y_mm) * PX)), int(round(x_mm * PX))]


def _white_share(img, pts_mm, reach=2):
    """Share of the points (mm on the map) with a white pixel within `reach` px."""
    hit = 0
    for x, y in pts_mm:
        r, c = int(round((STRIP + y) * PX)), int(round(x * PX))
        hit += bool((img[r - reach:r + reach + 1, c - reach:c + reach + 1].min(-1) > 200).any())
    return hit / len(pts_mm)


def _table(tmp_path, out="p"):
    lines = (tmp_path / f"{out}.panel.overlays.tsv").read_text().splitlines()
    assert lines[0].split("\t") == list(OV.TABLE_COLUMNS)
    return [dict(zip(OV.TABLE_COLUMNS, ln.split("\t"))) for ln in lines[1:]]


def _layers(res):
    img, = res["result"]["overlays"]["images"]
    return img["layers"]


CIRCLES = [um(0.15, 0.2), um(0.3, 0.3), um(0.2, 0.45), um(0.42, 0.18), um(0.45, 0.55), um(0.7, 0.2)]


def _circles_tsv(tmp_path):
    (tmp_path / "dividing.tsv").write_text("cx\tcy\n" + "".join(f"{x}\t{y}\n" for x, y in CIRCLES))
    return "dividing.tsv"


# ---------------------------------------------------------------- circles

def test_six_dotted_circles(tmp_path, run_json):
    image = _field(tmp_path)
    ov = _overlay(tmp_path, [{"kind": "circles", "file": _circles_tsv(tmp_path), "x": "cx", "y": "cy", "r_um": 8,
                              "style": "dotted", "width_pt": 0.6}])
    code, res = _panel(run_json, tmp_path, image, "--overlay", ov)
    assert code == 0, res
    lay, = _layers(res)
    assert lay["kind"] == "circles" and lay["drawn"] == 6
    img = _png(tmp_path)
    t = np.linspace(0, 2 * np.pi, 400, endpoint=False)
    for x, y in CIRCLES:
        cx, cy = _mm(x, y)
        on = np.array([(img[int(round((STRIP + cy + 8 / UM_PER_MM * np.sin(a)) * PX)),
                            int(round((cx + 8 / UM_PER_MM * np.cos(a)) * PX))] > 200).all() for a in t])
        assert 0.15 < on.mean() < 0.75, on.mean()             # dots with gaps, not a solid ring
        assert np.abs(np.diff(on.astype(int))).sum() >= 20    # many dots around the ring
        assert (_at(img, cx, cy) < 80).all()                  # nothing at the centre
        assert _white_share(img, [(cx + 5 / UM_PER_MM * np.cos(a), cy + 5 / UM_PER_MM * np.sin(a)) for a in t],
                            reach=0) == 0                     # the ring is 8 µm out, not 5
    rows = _table(tmp_path)
    assert len(rows) == 6 and {r["kind"] for r in rows} == {"circles"}
    assert [(float(r["x_um"]), float(r["y_um"])) for r in rows] == [(round(x, 3), round(y, 3)) for x, y in CIRCLES]
    assert rows[0]["layer"] == "overlay.yaml#1" and rows[0]["image"] == image


# ---------------------------------------------------------------- markers

def _boxes_apart(a, b):
    return a[0] + a[2] <= b[0] or b[0] + b[2] <= a[0] or a[1] + a[3] <= b[1] or b[1] + b[3] <= a[1]


def test_four_arrowheads_turn_inward_and_texts_do_not_overlap(tmp_path, run_json):
    image = _field(tmp_path)
    marks = [(um(0.30, 0.30), "Goblet"), (um(0.34, 0.33), "Tuft"), (um(0.985, 0.60), "Border cell"),
             (um(0.70, 0.20), "EEC")]
    (tmp_path / "markers.tsv").write_text("x\ty\tlabel\n" + "".join(f"{x}\t{y}\t{s}\n" for (x, y), s in marks))
    for direction in ("auto", "E"):
        ov = _overlay(tmp_path, [{"kind": "markers", "file": "markers.tsv", "text": "label", "r_um": 8,
                                  "size_mm": 1.2, "text_pt": 6, "direction": direction}])
        code, res = _panel(run_json, tmp_path, image, "--overlay", ov, out=direction)
        assert code == 0, res
        lay, = _layers(res)
        ms = lay["markers"]
        assert lay["drawn"] == 4 and [m["text"] for m in ms] == [s for _, s in marks]
        img = _png(tmp_path, direction)
        for m, ((x, y), _) in zip(ms, marks):
            px, py = _mm(x, y)
            assert m["point_mm"] == pytest.approx([px, py], abs=0.01)
            for bx, by, bw, bh in (m["mark_mm"], m["text_mm"]):            # all of it inside the map
                assert bx >= 0.3 - 1e-6 and by >= 0.3 - 1e-6 and bx + bw <= MM - 0.3 + 1e-6 \
                    and by + bh <= MM - 0.3 + 1e-6
            # the tip stops 8 µm short of the point: the mark's nearest corner is r_um away, the point is bare
            mx, my, mw, mh = m["mark_mm"]
            near = np.hypot(max(mx - px, 0, px - mx - mw), max(my - py, 0, py - my - mh))
            assert 8 / UM_PER_MM * 0.7 <= near <= 8 / UM_PER_MM + 0.02
            assert (_at(img, px, py) < 80).all()
            assert (_at(img, mx + mw / 2, my + mh / 2) > 200).all()        # the arrowhead is drawn, in white
            tx, ty, tw, th = m["text_mm"]
            crop = img[int((STRIP + ty) * PX):int((STRIP + ty + th) * PX), int(tx * PX):int((tx + tw) * PX)]
            assert (crop.min(-1) > 200).mean() > 0.05                      # the text is drawn in its box
        for i in range(4):
            for j in range(i + 1, 4):
                assert _boxes_apart(ms[i]["text_mm"], ms[j]["text_mm"])
                assert _boxes_apart(ms[i]["text_mm"], ms[j]["mark_mm"])
                assert _boxes_apart(ms[i]["mark_mm"], ms[j]["text_mm"])
        border = ms[2]
        assert border["direction"] in ("W", "NW", "SW")                    # at the right border: it stands inside
        if direction == "E":
            assert border["status"] == "turned"
            assert ms[3]["direction"] == "E" and ms[3]["status"] == "clear"
            assert {m["status"] for m in ms} == {"clear", "turned"}
        else:
            assert {m["status"] for m in ms} == {"clear"}
    rows = _table(tmp_path, "auto")
    assert [r["text"] for r in rows] == [s for _, s in marks] and {r["kind"] for r in rows} == {"markers"}


def test_marker_texts_keep_off_the_legend_and_the_scale_bar(tmp_path, run_json):
    image = _field(tmp_path)
    (tmp_path / "colors.tsv").write_text("layer\tK\tname\thex\nL\t1\tEpithelium\t#962828\nL\t2\tStroma\t#28783c\n")
    # a point just right of the upper-left legend (its text asked to its left), and one just above the scale bar
    # at the lower right (its text asked below it)
    (tmp_path / "key.tsv").write_text("x\ty\ttext\n" + "\t".join(map(str, um(0.40, 0.93))) + "\tBy the key\n")
    (tmp_path / "bar.tsv").write_text("x\ty\ttext\n" + "\t".join(map(str, um(0.80, 0.16))) + "\tBy the bar\n")
    ov = _overlay(tmp_path, [{"kind": "markers", "file": "key.tsv", "text": "text", "shape": "dot",
                              "size_mm": 0.8, "direction": "W", "key": "Dividing cell"},
                             {"kind": "markers", "file": "bar.tsv", "text": "text", "direction": "S"}])
    common = ("--print-width-mm", str(MM), "--dpi", "300", "--scale-bar", "50", "--overlay", ov, "--legend-inside",
              f"L:{tmp_path}/colors.tsv:1,2", "--legend-inside-where", "upper-left")
    code, res = run_json("plot", "panel", image, "-o", str(tmp_path / "p"), *common, "--scale-bar-where",
                         "lower-right")
    assert code == 0, res
    r = res["result"]
    leg, = r["legend_inside"]
    bar, = r["scale_bars"]
    assert [e["label"] for e in leg["entries"]] == ["1 Epithelium", "2 Stroma", "Dividing cell"]
    assert leg["entries"][-1]["overlay"] is True
    ms = [lay["markers"][0] for lay in _layers(res)]
    for m in ms:
        for box in (m["mark_mm"], m["text_mm"]):
            assert _boxes_apart(box, leg["box_mm"])
            assert _boxes_apart(box, [bar["x_mm"], bar["y_mm"], bar["w_mm"], bar["h_mm"]])
    assert ms[0]["direction"] != "W" and ms[0]["status"] == "turned"       # W would lie on the legend
    assert ms[1]["direction"] != "S" and ms[1]["status"] == "turned"       # S would lie on the scale bar
    code, res = run_json("plot", "panel", image, "-o", str(tmp_path / "thin"), *common)      # the thin default bar
    assert code == 0, res
    thin = _layers(res)[1]["markers"][0]
    assert thin["direction"] != "S" and thin["status"] == "turned"


# ---------------------------------------------------------------- an open dotted line

def test_open_200_vertex_dotted_line(tmp_path, run_json):
    image = _field(tmp_path)
    t = np.linspace(0.0, 1.5 * np.pi, 200)                # three quarters of a circle: open between its ends
    line = [list(um(0.5 + 0.3 * np.cos(a), 0.5 + 0.3 * np.sin(a))) for a in t]
    (tmp_path / "surface.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": "luminal_surface"},
         "geometry": {"type": "LineString", "coordinates": line}},
        {"type": "Feature", "properties": {"name": "other"},
         "geometry": {"type": "LineString", "coordinates": [list(um(0.05, 0.05)), list(um(0.95, 0.05))]}}]}))
    ov = _overlay(tmp_path, [{"kind": "lines", "file": "surface.geojson", "feature": "luminal_surface",
                              "style": "dotted", "width_pt": 0.75, "color": "#ffffff"}])
    code, res = _panel(run_json, tmp_path, image, "--overlay", ov)
    assert code == 0, res
    assert _layers(res)[0]["drawn"] == 1
    img = _png(tmp_path)
    fine = np.linspace(0.0, 1.5 * np.pi, 3000)
    on = np.array([(_at(img, *_mm(*um(0.5 + 0.3 * np.cos(a), 0.5 + 0.3 * np.sin(a)))) > 200).all() for a in fine])
    assert 0.2 < on.mean() < 0.7                           # dots and gaps along the whole line
    runs = np.flatnonzero(np.diff(on.astype(int)) == 1).size
    length_mm = 1.5 * np.pi * 0.3 * MM
    pitch = 2.21 * 0.75 * 25.4 / 72                        # one dot every 2.21 line widths
    assert runs == pytest.approx(length_mm / pitch, rel=0.1)
    width_px = max(len(s) for s in "".join("1" if v else "0" for v in on).split("0"))
    assert width_px * (length_mm / 3000) == pytest.approx(0.75 * 25.4 / 72, abs=0.12)      # dots 0.75 pt across
    # open: nothing on the chord between its two ends, nor on the missing quarter of the circle
    a, b = np.array(_mm(*line[0])), np.array(_mm(*line[-1]))
    assert _white_share(img, [tuple(a + f * (b - a)) for f in np.linspace(0.15, 0.85, 60)]) == 0
    assert _white_share(img, [_mm(*um(0.5 + 0.3 * np.cos(q), 0.5 + 0.3 * np.sin(q)))
                              for q in np.linspace(1.6 * np.pi, 1.9 * np.pi, 60)]) == 0
    assert _white_share(img, [_mm(*um(f, 0.05)) for f in np.linspace(0.1, 0.9, 40)]) == 0   # `other` is not drawn
    row, = _table(tmp_path)
    assert row["text"] == "luminal_surface" and row["kind"] == "lines"


# ---------------------------------------------------------------- filled zones

ZONES = [("Surface", 0.62, 0.74), ("Middle", 0.50, 0.62), ("Base", 0.38, 0.50)]


def _zones(tmp_path):
    feats = []
    for k, (name, y0, y1) in enumerate(ZONES):
        ring = [um(0.55, y0), um(0.97, y0), um(0.97, y1), um(0.55, y1), um(0.55, y0)]
        feats.append({"type": "Feature", "properties": {"zone": f"z{k}", "name": name},
                      "geometry": {"type": "Polygon", "coordinates": [[list(p) for p in ring]]}})
    (tmp_path / "zones.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    return "zones.geojson"


def test_three_filled_zones_with_their_legend_lines(tmp_path, run_json):
    from matplotlib.colors import to_rgb
    from cartoagent.colors import palette
    image = _field(tmp_path)
    (tmp_path / "colors.tsv").write_text("layer\tK\tname\thex\nL\t1\tEpithelium\t#962828\n")
    ov = _overlay(tmp_path, [{"kind": "polygons", "file": _zones(tmp_path), "fill": "@zone", "alpha": 1.0,
                              "edge": "none", "key": "@name", "colors": {"z1": "#ff00ff"}}])
    code, res = _panel(run_json, tmp_path, image, "--overlay", ov, "--legend-inside",
                       f"L:{tmp_path}/colors.tsv:1", "--legend-inside-where", "lower-left")
    assert code == 0, res
    assert _layers(res)[0]["drawn"] == 3
    want = [palette(2)[0], "#ff00ff", palette(2)[1]]       # the default palette, and the colour given for z1
    img = _png(tmp_path)
    for (name, y0, y1), hexcol in zip(ZONES, want):
        rgb = np.array(to_rgb(hexcol)) * 255
        for fx in (0.6, 0.76, 0.92):
            assert np.abs(_at(img, *_mm(*um(fx, (y0 + y1) / 2))) - rgb).max() <= 3
    assert (_at(img, *_mm(*um(0.40, 0.56))) < 80).all()    # outside the zones
    assert (_at(img, *_mm(*um(0.76, 0.80))) < 80).all()
    leg, = res["result"]["legend_inside"]
    assert [e["label"] for e in leg["entries"]] == ["1 Epithelium", "Surface", "Middle", "Base"]
    for (x, y, side), hexcol in zip(leg["chips_mm"][1:], want):            # each line's square has the zone's colour
        assert np.abs(_at(img, x + side / 2, y + side / 2) - np.array(to_rgb(hexcol)) * 255).max() <= 3
    assert [r["text"] for r in _table(tmp_path)] == ["Surface", "Middle", "Base"]
    assert res["result"]["overlays"]["layers"][0]["key"] == ["Surface", "Middle", "Base"]


# ---------------------------------------------------------------- orientation

def test_every_overlay_moves_with_orient(tmp_path, run_json):
    """The same overlay file on the same field drawn yup, drawn raw, and drawn raw then oriented by
    `plot panel --orient yup`: every mark is at the place its µm coordinates have in that image."""
    _zones(tmp_path)
    _circles_tsv(tmp_path)
    (tmp_path / "markers.tsv").write_text("x\ty\tlabel\n" + "\t".join(map(str, um(0.3, 0.75))) + "\tCell\n")
    (tmp_path / "line.geojson").write_text(json.dumps({"type": "LineString", "coordinates": [
        list(um(0.1, 0.9)), list(um(0.5, 0.9))]}))
    ov = _overlay(tmp_path, [
        {"kind": "polygons", "file": "zones.geojson", "fill": "#00ff00", "alpha": 1.0, "edge": "none"},
        {"kind": "lines", "file": "line.geojson", "width_pt": 1.0},
        {"kind": "circles", "file": "dividing.tsv", "x": "cx", "y": "cy", "r_um": 8, "width_pt": 1.0},
        {"kind": "markers", "file": "markers.tsv", "text": "label", "shape": "dot", "size_mm": 1.0}])
    cases = {"yup": (_field(tmp_path, "yup", "yup.png"), [], "yup"),
             "raw": (_field(tmp_path, "raw", "raw.png"), [], "raw"),
             "panel-yup": (_field(tmp_path, "raw", "raw2.png"), ["--orient", "yup"], "yup")}
    seen = {}
    for name, (image, more, shown) in cases.items():
        code, res = _panel(run_json, tmp_path, image, "--overlay", ov, *more, out=name)
        assert code == 0, res
        assert [lay["drawn"] for lay in _layers(res)] == [3, 1, 6, 1]
        img = _png(tmp_path, name)
        for _, y0, y1 in ZONES:                                            # polygons
            assert tuple(_at(img, *_mm(*um(0.76, (y0 + y1) / 2), shown))) == (0, 255, 0)
        assert _white_share(img, [_mm(*um(f, 0.9), shown) for f in np.linspace(0.12, 0.48, 30)]) == 1   # line
        cx, cy = _mm(*CIRCLES[0], shown)                                   # circles
        assert _white_share(img, [(cx + 8 / UM_PER_MM * np.cos(a), cy + 8 / UM_PER_MM * np.sin(a))
                                  for a in np.linspace(0, 6.2, 40)]) == 1
        m, = _layers(res)[3]["markers"]                                    # markers
        assert m["point_mm"] == pytest.approx(list(_mm(*um(0.3, 0.75), shown)), abs=0.01)
        assert (_at(img, *m["point_mm"]) > 200).all()
        seen[name] = img
    assert tuple(_at(seen["raw"], *_mm(*um(0.76, 0.68), "yup"))) != (0, 255, 0)     # the zones did move
    assert (seen["yup"] == seen["panel-yup"]).mean() > 0.999


# ---------------------------------------------------------------- mistakes, the Record, no overlay

def _exit4(run_json, tmp_path, image, layers_or_text):
    if isinstance(layers_or_text, str):
        (tmp_path / "bad.yaml").write_text(layers_or_text)
        ov = str(tmp_path / "bad.yaml")
    else:
        ov = _overlay(tmp_path, layers_or_text, "bad.yaml")
    code, res = _panel(run_json, tmp_path, image, "--overlay", ov, out="bad")
    assert code == 4, res
    assert not (tmp_path / "bad.panel.png").exists()
    return json.dumps(res)


def test_mistakes_in_the_overlay_file_exit_4(tmp_path, run_json):
    image = _field(tmp_path)
    tsv = _circles_tsv(tmp_path)
    _zones(tmp_path)
    msg = _exit4(run_json, tmp_path, image, [{"kind": "cells", "file": tsv}])
    assert "'cells' is not a kind" in msg and "lines, polygons, circles, markers" in msg
    msg = _exit4(run_json, tmp_path, image, [{"kind": "circles", "file": tsv, "x": "cx", "y": "cy", "r_um": 8,
                                              "radius": 3}])
    assert "unknown key radius" in msg and "r_um" in msg and "width_pt" in msg
    msg = _exit4(run_json, tmp_path, image, [{"kind": "circles", "file": tsv, "r_um": 8}])
    assert "no column 'x'" in msg and "cx, cy" in msg
    msg = _exit4(run_json, tmp_path, image, [{"kind": "circles", "file": tsv, "x": "cx", "y": "cy"}])
    assert "`r_um:` is needed" in msg
    msg = _exit4(run_json, tmp_path, image, [{"kind": "circles", "file": tsv, "x": "cx", "y": "cy", "r_um": 8,
                                              "style": "dots"}])
    assert "solid, dashed, dotted" in msg
    msg = _exit4(run_json, tmp_path, image, [{"kind": "markers", "file": tsv, "x": "cx", "y": "cy",
                                              "direction": "up"}])
    assert "auto, N, NE, E, SE, S, SW, W, NW" in msg
    msg = _exit4(run_json, tmp_path, image, [{"kind": "markers", "file": tsv, "x": "cx", "y": "cy",
                                              "shape": "star"}])
    assert "arrowhead, dot" in msg
    msg = _exit4(run_json, tmp_path, image, [{"kind": "lines", "file": "zones.geojson"}])
    assert "no LineString / MultiLineString feature" in msg and "Polygon" in msg
    msg = _exit4(run_json, tmp_path, image, [{"kind": "polygons", "file": "zones.geojson", "feature": "Deep"}])
    assert "Surface, Middle, Base" in msg
    msg = _exit4(run_json, tmp_path, image, [{"kind": "polygons", "file": "zones.geojson", "fill": "@depth"}])
    assert "zone, name" in msg
    msg = _exit4(run_json, tmp_path, image, [{"kind": "lines", "file": "nowhere.geojson"}])
    assert "not found" in msg and "relative to the overlay file" in msg
    msg = _exit4(run_json, tmp_path, image, "layers:\n  - {kind: lines}\n")
    assert "one list named `overlays:`" in msg
    msg = _exit4(run_json, tmp_path, image, "overlays:\n  - {kind: lines, file: a, file: b}\n")
    assert "given twice" in msg


def test_record_lists_the_overlay_files_and_no_overlay_changes_nothing(tmp_path, run_json):
    image = _field(tmp_path)
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "dividing.tsv").write_text("x\ty\n" + "".join(f"{x}\t{y}\n" for x, y in CIRCLES))
    _zones(tmp_path)
    ov = _overlay(tmp_path, [{"kind": "circles", "file": "sub/dividing.tsv", "r_um": 8},
                             {"kind": "polygons", "file": "zones.geojson"}])
    code, plain = _panel(run_json, tmp_path, image, out="plain")
    assert code == 0, plain
    code, plain2 = _panel(run_json, tmp_path, image, out="plain2")
    code, res = _panel(run_json, tmp_path, image, "--overlay", ov, out="with")
    assert code == 0, res
    # without --overlay: no table, nothing about overlays in the result or the Record, the same picture twice
    rec0 = json.loads((tmp_path / "plain.panel.plot.provenance.json").read_text())
    assert "overlays" not in plain["result"] and "overlays" not in rec0["params"] and "overlays" not in rec0["inputs"]
    assert not (tmp_path / "plain.panel.overlays.tsv").exists()
    assert len(rec0["outputs"]) == 2
    assert (tmp_path / "plain.panel.png").read_bytes() == (tmp_path / "plain2.panel.png").read_bytes()
    assert (tmp_path / "plain.panel.png").read_bytes() != (tmp_path / "with.panel.png").read_bytes()
    # with it: the overlay file and every file it names, with checksum and size; the layers and their counts
    rec = json.loads((tmp_path / "with.panel.plot.provenance.json").read_text())
    files = {e["file"]: e for e in rec["inputs"]["overlays"]}
    assert set(files) == {ov, str((tmp_path / "sub" / "dividing.tsv").resolve()),
                          str((tmp_path / "zones.geojson").resolve())}
    for path, e in files.items():
        assert e["sha256"] == tools.sha256_file(path) and e["size"] > 0
    p = rec["params"]["overlays"]
    assert [(lay["kind"], lay["layer"]) for lay in p["layers"]] == [("circles", 1), ("polygons", 2)]
    assert p["layers"][0]["r_um"] == 8.0 and p["layers"][1]["edge"] == "#ffffff" and p["layers"][1]["fill"] == "none"
    assert [lay["drawn"] for lay in p["images"][0]["layers"]] == [6, 3]
    table = str(tmp_path / "with.panel.overlays.tsv")
    assert rec["outputs"][-1] == table and p["table"] == table and len(_table(tmp_path, "with")) == 9
    assert res["result"]["figures"][0]["tables"] == [table]
    assert "tables" not in plain["result"]["figures"][0]


def test_overlay_from_a_spec_and_on_every_image(tmp_path, run_json):
    a, b = _field(tmp_path, "yup", "a.png"), _field(tmp_path, "raw", "b.png")
    ov = _overlay(tmp_path, [{"kind": "circles", "file": _circles_tsv(tmp_path), "x": "cx", "y": "cy", "r_um": 8}])
    code, res = run_json("plot", "panel", a, b, "-o", str(tmp_path / "two"), "--scale-bar", "0", "--set",
                         f"overlay={ov}")
    assert code == 0, res
    imgs = res["result"]["overlays"]["images"]
    assert [i["image"] for i in imgs] == [a, b] and [i["layers"][0]["drawn"] for i in imgs] == [6, 6]
    rows = (tmp_path / "two.panel.overlays.tsv").read_text().splitlines()
    assert len(rows) == 13
