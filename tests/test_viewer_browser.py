"""The map in JupyterLab (cartoagent.viewer.show_map): the widget, its controls and what `show_map` prints.

Two groups of tests.

Without a browser (always run): the fixed line `show_map` prints, the Clean-run rule, the lines for "no map", and
the widget class (these skip without anywidget).

With a browser (opt-in: CARTOAGENT_BROWSER_TESTS=1; markers `browser` and `network`; skipped with a reason
unless anywidget, jupyterlab and playwright import). A private JupyterLab is started on a free loopback port in
a temporary folder, notebooks are run in headless Chromium, and each map is checked through the hook it adds to
the page. The data is the public IgAN kidney Dataset on CartoStore, read by the browser directly.

  1. DAPI + cell outlines + outline files: loaded, headers read, tile size read, lit pixels, cell outlines
     drawn after zooming in, every request to the bucket answered 206, the map shown once
  2. a layer switched off is hidden; the opacity slider changes the paint value
  3. the printed view equals the frame of the description within one pixel; the scale bar is in µm
  4. orientation raw, yup, rot90 and a free angle (raw turned 30 degrees): a known asymmetric shape ("F") is
     drawn where `cartoagent.orient.Placement` (the code behind `--orient`) puts it, a drag moves the tissue
     with the pointer, the printed view after the drag is the frame moved by the drag, and wheel zoom keeps
     the point under the pointer
  also: two maps on one page, the same widget shown twice, a cell narrower than the static image (the map is
  drawn smaller, the same frame), and a layer whose tiles fail after its header was read (one line, one entry
  in the status, one message to the kernel).

The position of an outline is checked against where Placement puts a known shape; the map's pixels are never
compared with the static image (ADR 0016).

Screenshots and the measurement of the first map (seconds and bytes per view) are written to the folder named
by CARTOAGENT_BROWSER_SHOTS, or to the test's temporary folder.
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from helpers.live import BULL2024

ROOT = Path(__file__).resolve().parent.parent
DATASET = BULL2024                 # public, on CartoStore (the id is kept in tests/helpers/live.py)
FRAME = [600.0, 3000.0, 1400.0, 3500.0]                     # Catalog µm
SCALE = 1.25                                                # µm per pixel: the static image is 640 x 400
# an "F": reads upright only in the raw orientation, and sits off the middle of the frame
F = [(700, 3050), (1000, 3050), (1000, 3100), (760, 3100), (760, 3150), (920, 3150), (920, 3200), (760, 3200),
     (760, 3300), (700, 3300)]
MAGENTA = "#ff00ff"
ORIENTATIONS = {"raw": ("raw", None), "yup": ("yup", None), "rot90": ("rot90", None), "raw_deg30": ("raw", 30.0)}


# ---- without a browser ------------------------------------------------------------------------------------

def _python(code, **env):
    full = {**os.environ, **env}
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120, cwd=ROOT, env=full)


def _desc(**more):
    from cartoagent import viewer
    args = {"bbox": FRAME, "scale": SCALE, "layers": ("dapi", "cells")}
    args.update(more)
    return viewer.describe(DATASET, **args)


def test_fixed_line():
    from cartoagent import viewer
    assert viewer.show_line(_desc()) == "map: dapi, cells; frame 600 3000 1400 3500 µm; orientation raw"
    turned = _desc(orient="yup", rotate_deg=30, outlines=[("some/folder/glom.geojson", "glomeruli")])
    assert viewer.show_line(turned) == ("map: dapi, cells, glomeruli; frame 600 3000 1400 3500 µm; "
                                        "orientation yup, turned 30 degrees")
    roi = viewer.describe(DATASET, roi=["some/folder/glom_05.geojson"], pad=25, layers=("hne",))
    line = viewer.show_line(roi)
    assert line == "map: hne; frame: the ROI with 25 µm around it; orientation raw"
    assert "folder" not in line and "/" not in line          # no path in the stored line


def test_clean_run_prints_the_line_only():
    """During a Clean run `show_map` prints its fixed line, returns None, opens nothing and does not load anywidget."""
    r = _python(
        "import sys\n"
        "sys.modules['anywidget'] = None\n"
        "from cartoagent import viewer\n"
        f"d = viewer.describe('no-such-dataset', bbox={FRAME!r}, layers=('dapi',))\n"
        "print(repr(viewer.show_map(d)))\n"
        "assert 'cartoagent.viewer.widget' not in sys.modules and 'cartoagent.dataset' not in sys.modules\n",
        CARTOAGENT_CLEAN_RUN="1")
    assert r.returncode == 0, r.stderr[-2000:]
    assert r.stdout.splitlines() == ["map: dapi; frame 600 3000 1400 3500 µm; orientation raw", "None"]


def test_returned_value_is_for_interactive_use_only():
    """`show_map` returns None in a Clean run, so a line that uses the returned map stops a Clean run; the
    docstrings say so, and the notebook rules take `viewer.show_map(desc)` as the map cell only when its value is
    not kept."""
    from cartoagent import viewer
    from cartoagent.notebook import hashing
    r = _python(
        "from cartoagent import viewer\n"
        f"m = viewer.show_map(viewer.describe('no-such-dataset', bbox={FRAME!r}, layers=('dapi',)))\n"
        "m.print_view()\n", CARTOAGENT_CLEAN_RUN="1")
    assert r.returncode != 0 and "AttributeError" in r.stderr
    for text in (viewer.__doc__, viewer.show_map.__doc__):
        assert "interactive use only" in " ".join(text.split())
    head = f"from cartoagent import viewer\ndesc = viewer.describe({DATASET!r}, bbox={FRAME!r})\n"
    plain, kept = hashing.classify(head + "viewer.show_map(desc)\n"), hashing.classify(head + "m = viewer.show_map(desc)\n")
    assert (plain, kept) == ("step", "free"), "only the cell that does not keep the returned map is the map cell"


def test_without_the_extra_one_line():
    code = ("import sys\n"
            "sys.modules['anywidget'] = None\n"
            "from cartoagent import viewer\n"
            f"d = viewer.describe('no-such-dataset', bbox={FRAME!r}, layers=('dapi',))\n"
            "print(repr(viewer.show_map(d)))\n"
            "print(viewer.availability(d))\n")
    env = {k: v for k, v in os.environ.items() if k != "CARTOAGENT_CLEAN_RUN"}
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120, cwd=ROOT, env=env)
    assert r.returncode == 0, r.stderr[-2000:]
    lines = r.stdout.splitlines()
    assert lines[0].startswith("map: dapi;")
    assert lines[1] == ("no map: the optional extra is not installed (pip install 'cartoagent[map]'); the static "
                        "image is shown.")
    assert lines[2] == "None" and lines[3].startswith("(False, ") and "no map: the optional extra is not installed" in lines[3]


def test_outside_a_notebook_one_line(capsys, monkeypatch):
    pytest.importorskip("anywidget")
    from cartoagent import viewer
    monkeypatch.delenv("CARTOAGENT_CLEAN_RUN", raising=False)
    assert viewer.show_map(_desc()) is None
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("map: dapi, cells;")
    assert out[1] == "no map: no notebook is open to show it in (the map needs JupyterLab); the static image is shown."


def test_widget_class():
    pytest.importorskip("anywidget")
    from cartoagent.viewer import widget
    message = json.loads((ROOT / "tests" / "data" / "viewer" / "message.example.json").read_text())
    m = widget.Map(message, height=300, files={"k1": "/somewhere/cells.pmtiles"})
    assert m.message == message and m.height == 300 and m.status == {} and m.view_text == ""
    assert (widget._STATIC / "widget.js").is_file()
    assert "/somewhere" not in json.dumps(m.message)              # the table of files stays in Python
    assert widget.Map(message).height == 0
    for bad in (0, -5, 2.5, True, "300"):
        with pytest.raises(ValueError, match="height"):
            widget.Map(message, height=bad)


def test_print_view(capsys):
    pytest.importorskip("anywidget")
    from cartoagent.viewer import widget
    m = widget.Map({"layers": []})
    assert m.print_view() is None
    assert "has not reported its view yet" in capsys.readouterr().out
    m.view_text = "--bbox 1.0 2.0 3.0 4.0   centre 2.0 3.0   1.0000 µm per pixel"
    assert m.print_view() is None
    assert capsys.readouterr().out.strip() == m.view_text


# ---- with a browser ---------------------------------------------------------------------------------------

def _view_cell(orient="raw", rotate_deg=None, layers=("dapi", "cells"), sections=False, show="m = viewer.show_map(desc)"):
    outlines = [{"file": "F.geojson", "label": "F", "color": MAGENTA, "width": 3}]
    if sections:
        outlines.append({"file": "sections.geojson", "label": "sections", "color": "roi", "width": 2})
    return (f"from cartoagent import viewer\n"
            f"desc = viewer.describe({DATASET!r}, bbox={FRAME!r}, scale={SCALE!r}, orient={orient!r}, "
            f"rotate_deg={rotate_deg!r}, layers={tuple(layers)!r}, outlines={outlines!r})\n"
            f"{show}\n")


STATE_CELL = ("s = m.status\n"
              "print('loaded', s.get('loaded'), 'errors', len(s.get('errors', [])), 'tile px', s.get('tile_px'))\n"
              "m.print_view()\n")


@pytest.fixture(scope="module")
def session(tmp_path_factory):
    """A private JupyterLab, a headless browser and the notebooks of this file. Always stopped at the end."""
    pytest.importorskip("anywidget")
    pytest.importorskip("jupyterlab")
    pytest.importorskip("playwright")
    from helpers import lab as L
    base = tmp_path_factory.mktemp("viewer_lab")
    root = base / "root"
    root.mkdir()
    ring = [list(p) for p in F + F[:1]]
    (root / "F.geojson").write_text(json.dumps(
        {"type": "Feature", "properties": {"name": "F"}, "geometry": {"type": "Polygon", "coordinates": [ring]}}))
    # two shapes with their own colours, in the form of a file of Tissue sections (hand-made boxes)
    boxes = {"S01": ("#00c8ff", [1010, 3020, 1190, 3480]), "S02": ("#ffb000", [1210, 3020, 1390, 3480])}
    (root / "sections.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": name, "color": color},
         "geometry": {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}}
        for name, (color, (x0, y0, x1, y1)) in boxes.items()]}))
    L.write_notebook(root / "main.ipynb", [_view_cell(sections=True), STATE_CELL])
    L.write_notebook(root / "fail.ipynb", [_view_cell(), STATE_CELL])
    for name, (orient, deg) in ORIENTATIONS.items():
        L.write_notebook(root / f"o_{name}.ipynb", [_view_cell(orient, deg, layers=("dapi",))])
    L.write_notebook(root / "two.ipynb", [
        _view_cell(show="a = viewer.show_map(desc)"),
        _view_cell(orient="yup", layers=("dapi",), show="b = viewer.show_map(desc)")])
    L.write_notebook(root / "small.ipynb", [_view_cell(layers=("dapi",), show="m = viewer.show_map(desc, height=200)")])
    L.write_notebook(root / "twice.ipynb", [_view_cell(), "m", "viewer.show_map(desc)"])
    shots = Path(os.environ.get("CARTOAGENT_BROWSER_SHOTS") or base / "shots")
    shots.mkdir(parents=True, exist_ok=True)

    class Session:
        pass
    s = Session()
    s.L, s.shots, s.root = L, shots, root
    with L.running_lab(root, base / "work") as lab, L.browser() as b:
        s.lab, s.browser = lab, b
        yield s
    assert L.port_is_free(lab.port), f"port {lab.port} is still in use"


def _hook(i=0):
    return f"(window.__cartoagentMaps || [])[{i}]"


def _open(session, notebook, cells=(0,), maps=1, viewport=(1400, 1100)):
    L = session.L
    page = L.open_notebook(session.browser, session.lab, notebook, viewport=viewport)
    try:
        for c in cells:
            L.run_cell(page, c)
        L.wait_for_maps(page, maps)
    except Exception:
        page.screenshot(path=str(session.shots / f"FAILED_{Path(notebook).stem}.png"))
        raise
    return page


def _state(page, i=0):
    return page.evaluate(f"(() => {{ const h = {_hook(i)}; return {{zoom: h.map.getZoom(), view: h.viewText(), "
                         f"status: h.status, counts: h.counts, id: h.id}}; }})()")


def _reset(page, session, i=0):
    page.evaluate(f"{_hook(i)}.reset()")
    session.L.settle(page, i)


def _um_at(page, x, y, i=0):
    return page.evaluate(f"{_hook(i)}.umAt({x}, {y})")


def _pixels(page, session, name, i=0, bare=True):
    """A screenshot of the map box as an array (height, width, 3). `bare` hides the switches and the scale
    bar, so that only the map itself is in the picture."""
    import numpy as np
    from PIL import Image
    hide = "hidden" if bare else "visible"
    page.evaluate(f"(() => {{ for (const e of {_hook(i)}.box.querySelectorAll('.cartoagent-map-panel, "
                  f".cartoagent-map-scale')) e.style.visibility = '{hide}'; }})()")
    path = session.L.shot(page, session.shots / f"{name}.png", i)
    page.evaluate(f"(() => {{ for (const e of {_hook(i)}.box.querySelectorAll('.cartoagent-map-panel, "
                  f".cartoagent-map-scale')) e.style.visibility = 'visible'; }})()")
    return np.asarray(Image.open(path).convert("RGB")).astype(int)


def _lit(px):
    """The share of pixels that are not dark."""
    return float((px.max(axis=2) > 40).mean())


def _magenta(px):
    return (px[:, :, 0] > 170) & (px[:, :, 2] > 170) & (px[:, :, 1] < 110)


def _near(mask, u, v, r=2):
    h, w = mask.shape
    u, v = int(round(u)), int(round(v))
    return bool(mask[max(0, v - r):min(h, v + r + 1), max(0, u - r):min(w, u + r + 1)].any())


def _bbox_of(text):
    m = re.match(r"--bbox (\S+) (\S+) (\S+) (\S+)   centre (\S+) (\S+)   (\S+) µm per pixel", text)
    assert m, f"the view text has another form: {text!r}"
    v = [float(g) for g in m.groups()]
    return v[:4], v[4:6], v[6]


def _placement(orient, deg):
    from cartoagent.orient import Orient
    w, h = round((FRAME[2] - FRAME[0]) / SCALE), round((FRAME[3] - FRAME[1]) / SCALE)
    return Orient.parse(orient, deg).place(FRAME[0], FRAME[1], SCALE, w, h)


@pytest.fixture(scope="module")
def main(session):
    """The page of the first map: DAPI, cell outlines, the "F" and two section boxes, read from CartoStore."""
    L = session.L
    page = L.open_notebook(session.browser, session.lab, "main.ipynb")
    t0 = time.time()                                      # from running the cell to the first view drawn
    L.run_cell(page, 0)
    page.wait_for_function("(window.__cartoagentMaps || []).length >= 1 && window.__cartoagentMaps[0].ready",
                           timeout=120000)
    page.first_view = {"seconds": round(time.time() - t0, 2), **page.evaluate(f"({{...{_hook()}.status.bytes}})")}
    L.wait_for_maps(page, 1)
    yield page
    page.context.close()


@pytest.mark.browser
@pytest.mark.network
def test_map_from_cartostore(session, main):
    L = session.L
    st = _state(main)
    status = st["status"]
    assert status["loaded"] is True and status["errors"] == [], status
    assert not main.console_errors, main.console_errors
    # headers: read in the browser, per file
    assert status["headers"]["l0"]["tile_type"] in ("png", "jpeg", "webp")
    assert status["headers"]["l1"]["tile_type"] == "mvt" and status["headers"]["l1"]["source_layer"]
    assert status["tile_px"] == {"l0": 512}                           # read from one tile, not assumed
    assert status["box"] == [640, 400] and status["um_per_px"] == pytest.approx(SCALE)
    assert status["bytes"]["http_requests"] > 0 and status["bytes"]["http_bytes"] > 0
    # shown once, with its fixed line above it and the note under it
    assert main.evaluate("(window.__cartoagentMaps || []).length") == 1
    assert main.locator(".cartoagent-map-box").count() == 1
    out = L.cell_text(main, 0)
    assert out.startswith("map: dapi, cells, F, sections; frame 600 3000 1400 3500 µm; orientation raw")
    assert "cell colours are shown in the static image only" in out
    assert re.search(r"data read: [\d.]+ (kB|MB) from the network in \d+ requests", out)
    # the picture: tissue is lit, and the outline files are drawn in their colours
    L.shot(main, session.shots / "main_map.png")
    px = _pixels(main, session, "main_map_bare")
    assert px.shape[:2] == (400, 640)
    assert _lit(px) > 0.05, "the map is dark"
    pl = _placement("raw", None)
    mask = _magenta(px)
    assert all(_near(mask, *pl.to_px(x, y)) for x, y in F), "the F is not where the frame puts it"
    for color, x in (((0, 200, 255), 1010), ((255, 176, 0), 1390)):             # the two section boxes
        u, v = pl.to_px(x, 3250)
        near = px[int(v) - 3:int(v) + 4, int(u) - 3:int(u) + 4].reshape(-1, 3)
        assert (abs(near - color).sum(axis=1) < 90).any(), f"no section outline of colour {color} at {u}, {v}"
    # cell outlines are drawn after zooming in on tissue
    from cartoagent.viewer import coords
    first = main.evaluate(f"{_hook()}.map.queryRenderedFeatures({{layers: ['l1']}}).length")
    main.evaluate(f"{_hook()}.map.jumpTo({{center: {list(coords.um_to_lonlat(1250, 3250))!r}, "
                  f"zoom: {_hook()}.map.getZoom() + 2}})")
    L.settle(main)
    zoomed = main.evaluate(f"{_hook()}.map.queryRenderedFeatures({{layers: ['l1']}}).length")
    assert first > 0 and zoomed > 0, (first, zoomed)
    L.shot(main, session.shots / "main_map_zoomed_in.png")
    # every request to the bucket was a byte range that was answered
    bucket = [(s, u) for s, u in main.responses if "cartostore" in u]
    assert bucket and {s for s, _ in bucket} == {206}, sorted({s for s, _ in bucket})
    _reset(main, session)
    # the Python side has what the browser reported
    L.run_cell(main, 1)
    text = L.cell_text(main, 1)
    assert "loaded True errors 0 tile px {'l0': 512}" in text
    assert "--bbox 600.0 3000.0 1400.0 3500.0   centre 1000.0 3250.0   1.2500 µm per pixel" in text.replace("\xa0", " ")


@pytest.mark.browser
@pytest.mark.network
def test_switch_and_opacity(session, main):
    _reset(main, session)
    h = _hook()
    assert main.evaluate(f"{h}.map.getLayoutProperty('l1', 'visibility')") == "visible"
    lines_before = int(((_pixels(main, session, "switch_on") > 235).all(axis=2)).sum())
    main.evaluate(f"{h}.box.querySelector('input[type=checkbox][data-layer=\"l1\"]').click()")
    session.L.settle(main)
    assert main.evaluate(f"{h}.map.getLayoutProperty('l1', 'visibility')") == "none"
    lines_after = int(((_pixels(main, session, "switch_off") > 235).all(axis=2)).sum())
    assert lines_before > 500 and lines_after < lines_before / 5, (lines_before, lines_after)   # the white outlines went
    main.evaluate(f"{h}.box.querySelector('input[type=checkbox][data-layer=\"l1\"]').click()")
    assert main.evaluate(f"{h}.map.getLayoutProperty('l1', 'visibility')") == "visible"
    for layer, prop in (("l0", "raster-opacity"), ("l1", "line-opacity"), ("l2", "line-opacity")):
        assert main.evaluate(f"{h}.map.getPaintProperty('{layer}', '{prop}')") == 1
        main.evaluate(f"(() => {{ const s = {h}.box.querySelector('input[type=range][data-layer=\"{layer}\"]'); "
                      f"s.value = '0.4'; s.dispatchEvent(new Event('input', {{bubbles: true}})); }})()")
        assert main.evaluate(f"{h}.map.getPaintProperty('{layer}', '{prop}')") == pytest.approx(0.4)
        main.evaluate(f"(() => {{ const s = {h}.box.querySelector('input[type=range][data-layer=\"{layer}\"]'); "
                      f"s.value = '1'; s.dispatchEvent(new Event('input', {{bubbles: true}})); }})()")


@pytest.mark.browser
@pytest.mark.network
def test_printed_view_and_scale_bar(session, main):
    _reset(main, session)
    box, centre, um = _bbox_of(_state(main)["view"])
    assert box == pytest.approx(FRAME, abs=SCALE)                    # within one pixel
    assert centre == pytest.approx([1000.0, 3250.0], abs=SCALE) and um == pytest.approx(SCALE, abs=1e-4)
    assert main.locator(".cartoagent-map-view span").first.text_content() == _state(main)["view"]
    bar = main.evaluate(f"(() => {{ const b = {_hook()}.box.querySelector('.cartoagent-map-scale'); "
                        f"return [b.textContent, b.getBoundingClientRect().width, Number(b.dataset.um)]; }})()")
    assert bar[0] == "100 µm" and bar[2] == 100 and bar[1] == pytest.approx(100 / SCALE, abs=0.5)
    # one zoom level in: half the µm per pixel, and the bar follows
    main.evaluate(f"{_hook()}.map.jumpTo({{zoom: {_hook()}.map.getZoom() + 1}})")
    session.L.settle(main)
    _, _, um = _bbox_of(_state(main)["view"])
    bar = main.evaluate(f"(() => {{ const b = {_hook()}.box.querySelector('.cartoagent-map-scale'); "
                        f"return [b.textContent, b.getBoundingClientRect().width, Number(b.dataset.um)]; }})()")
    assert um == pytest.approx(SCALE / 2, abs=1e-4)
    assert bar[0] == "50 µm" and bar[1] == pytest.approx(50 / um, abs=0.5)
    _reset(main, session)


@pytest.mark.browser
@pytest.mark.network
def test_measure_first_map(session, main):
    """Seconds and bytes per view of the first map, written down for the planning of the later steps."""
    L = session.L
    _reset(main, session)
    h = _hook()
    rows = [{"view": "first view (cell run, Dataset opened, map drawn)", **main.first_view}]

    def step(name, action):
        """One change of the view: seconds until the map has drawn every tile of it, and what was read."""
        before = main.evaluate(f"({{...{h}.status.bytes}})")
        ms = main.evaluate(f"async () => {{ const h = {h}; const t = performance.now(); {action}; "
                           f"await new Promise(r => h.map.once('idle', r)); return performance.now() - t; }}")
        L.settle(main)
        after = main.evaluate(f"({{...{h}.status.bytes}})")
        rows.append({"view": name, "seconds": round(ms / 1000, 2),
                     "http_requests": after["http_requests"] - before["http_requests"],
                     "http_bytes": after["http_bytes"] - before["http_bytes"]})

    # the program of the map itself: sent by the kernel to the browser over the notebook's own channel, once
    # for every map made by a `show_map` call (not once per page), before any tile is read
    from cartoagent.viewer import widget
    rows.append({"view": "the map program (widget.js), sent over the kernel channel once per map; not in the "
                         "bytes of the other rows", "kernel_channel_bytes": (widget._STATIC / "widget.js").stat().st_size})
    step("moved right by one box width (inside the tiles already read)", "h.map.panBy([640, 0], {animate: false})")
    step("moved down by three box heights (outside the tiles already read)", "h.map.panBy([0, 1200], {animate: false})")
    moved_out = rows[-1]
    step("zoomed in two levels", "h.map.jumpTo({zoom: h.map.getZoom() + 2})")
    step("moved by two box widths and heights at that zoom", "h.map.panBy([-1280, -800], {animate: false})")
    moved_in = rows[-1]
    step("zoomed out four levels", "h.map.jumpTo({zoom: h.map.getZoom() - 4})")
    (session.shots / "measure.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False))
    assert rows[0]["http_bytes"] > 0 and all(r.get("seconds", 0) < 120 for r in rows)
    assert rows[1]["kernel_channel_bytes"] > 100000
    # at least one of the moves left the tiles that were already read, so the table has a real number for a move
    assert moved_out["http_requests"] + moved_in["http_requests"] > 0, rows
    _reset(main, session)


@pytest.mark.browser
@pytest.mark.network
@pytest.mark.parametrize("name", list(ORIENTATIONS))
def test_orientation(session, name):
    """The "F" is where Placement puts it; drag, printed view and wheel zoom behave as in an unmirrored map."""
    L = session.L
    orient, deg = ORIENTATIONS[name]
    pl = _placement(orient, deg)
    page = _open(session, f"o_{name}.ipynb")
    try:
        st = _state(page)
        assert st["status"]["loaded"] and st["status"]["errors"] == [], st["status"]
        x0, y0, w, h = L.box_rect(page)
        assert [w, h] == list(pl.size), "the map does not have the pixel size of the static image"
        assert st["status"]["mirror"] is (not orient.startswith("yup"))

        # a. the known shape: every corner of the F has the outline on it, at the pixel Placement gives
        px = _pixels(page, session, f"orient_{name}")
        mask = _magenta(px)
        want = [pl.to_px(x, y) for x, y in F]
        assert all(_near(mask, u, v) for u, v in want), f"{name}: the F is not where Placement puts it"
        vs, us = mask.nonzero()
        assert us.min() == pytest.approx(min(u for u, _ in want), abs=3) and us.max() == pytest.approx(max(u for u, _ in want), abs=3)
        assert vs.min() == pytest.approx(min(v for _, v in want), abs=3) and vs.max() == pytest.approx(max(v for _, v in want), abs=3)
        # ... and not where its mirror image would be (the F sits off the middle, so the two differ)
        assert not all(_near(mask, u, h - v) for u, v in want)
        assert not all(_near(mask, w - u, v) for u, v in want)

        # b. the first printed view is the frame of the description
        box, centre, um = _bbox_of(st["view"])
        assert box == pytest.approx(FRAME, abs=SCALE) and um == pytest.approx(SCALE, abs=1e-4)
        assert ("turned view" in st["view"]) is (deg is not None)
        notes = L.cell_text(page, 0)
        assert ("the map shows the tissue there" in notes) is (deg is not None)        # the corners, said once

        # c. a drag in both axes at once (unequal, so a swapped or flipped axis shows)
        p, d = (0.5 * w, 0.5 * h), (90, 50)
        before = _um_at(page, *p)
        page.mouse.move(x0 + p[0], y0 + p[1])
        page.mouse.down()
        for i in range(1, 11):
            page.mouse.move(x0 + p[0] + d[0] * i / 10, y0 + p[1] + d[1] * i / 10)
            page.wait_for_timeout(30)
        page.wait_for_timeout(500)                       # hold still, so the map is not thrown on release
        page.mouse.up()
        L.settle(page)
        after = _um_at(page, p[0] + d[0], p[1] + d[1])
        assert after == pytest.approx(before, abs=0.5 * SCALE), f"{name}: the tissue did not follow the pointer"
        # the printed view is the frame moved by the drag, by Placement's own arithmetic
        c0, c1 = pl.to_um(w / 2, h / 2), pl.to_um(w / 2 - d[0], h / 2 - d[1])
        shift = (c1[0] - c0[0], c1[1] - c0[1])
        box, centre, _ = _bbox_of(_state(page)["view"])
        moved = [FRAME[0] + shift[0], FRAME[1] + shift[1], FRAME[2] + shift[0], FRAME[3] + shift[1]]
        assert box == pytest.approx(moved, abs=SCALE), f"{name}: printed {box}, the frame moved by the drag is {moved}"
        assert centre == pytest.approx(list(c1), abs=SCALE)
        L.shot(page, session.shots / f"orient_{name}_dragged.png")
        _reset(page, session)

        # d. wheel zoom keeps the point under the pointer
        c = (round(0.3 * w), round(0.35 * h))
        before, z0 = _um_at(page, *c), _state(page)["zoom"]
        page.mouse.move(x0 + c[0], y0 + c[1])
        page.mouse.wheel(0, -300)
        L.settle(page)
        assert _state(page)["zoom"] > z0 + 0.3
        now = page.evaluate(f"{_hook()}.screenOf({before[0]}, {before[1]})")
        assert now == pytest.approx(list(c), abs=1.5), f"{name}: the point under the pointer moved to {now}"

        # e. the printed view after the zoom: a static image drawn from the printed box, at the printed µm per
        # pixel and in the same orientation, has the pixel size of the map and shows what the map shows
        from cartoagent.orient import Orient
        box, centre, um = _bbox_of(_state(page)["view"])
        assert um < SCALE * 0.85
        again = Orient.parse(orient, deg).place(box[0], box[1], um, round((box[2] - box[0]) / um),
                                                round((box[3] - box[1]) / um))
        assert list(again.size) == pytest.approx([w, h], abs=1), f"{name}: printed box gives {again.size}, the map is {w} x {h}"
        assert centre == pytest.approx(_um_at(page, w / 2, h / 2), abs=um)
        for sx, sy in ((w / 2, h / 2), (0.2 * w, 0.3 * h), (0.85 * w, 0.7 * h)):
            there = again.to_px(*_um_at(page, sx, sy))
            assert [float(v) for v in there] == pytest.approx([sx, sy], abs=2), \
                f"{name}: the tissue at {sx}, {sy} of the map would be at {there} of the static image"
        assert not page.console_errors, page.console_errors
    finally:
        page.context.close()


@pytest.mark.browser
@pytest.mark.network
def test_height_draws_the_same_frame_smaller(session):
    """`show_map(desc, height=200)`: half the size of the static image, the same frame, twice the µm per pixel."""
    page = _open(session, "small.ipynb")
    try:
        st = _state(page)
        _, _, w, h = session.L.box_rect(page)
        assert [w, h] == [320, 200] and st["status"]["box"] == [320, 200]
        box, _, um = _bbox_of(st["view"])
        assert box == pytest.approx(FRAME, abs=2 * SCALE) and um == pytest.approx(2 * SCALE, abs=1e-4)
        assert "the map is drawn at 50% of the size of the static image" in session.L.cell_text(page, 0)
        mask = _magenta(_pixels(page, session, "small"))
        pl = _placement("raw", None)
        assert all(_near(mask, *(v / 2 for v in pl.to_px(x, y))) for x, y in F)
    finally:
        page.context.close()


@pytest.mark.browser
@pytest.mark.network
def test_narrow_cell_draws_the_same_frame_smaller(session):
    """A cell narrower than the static image (the usual case for a wide image): the map is drawn smaller so
    that it fits, with the same frame, and says so once."""
    L = session.L
    page = _open(session, "o_raw.ipynb", viewport=(620, 900))
    try:
        st = _state(page)
        assert st["status"]["loaded"] and st["status"]["errors"] == [], st["status"]
        _, _, w, h = L.box_rect(page)
        room = page.evaluate(f"{_hook()}.box.parentElement.clientWidth")
        assert 100 < w < 640 and w <= room, (w, room)                 # smaller than the static image; fits the cell
        k = w / 640
        assert h == pytest.approx(400 * k, abs=1) and st["status"]["box"] == [w, h]
        box, centre, um = _bbox_of(st["view"])
        assert um == pytest.approx(SCALE / k, abs=1e-3) and st["status"]["um_per_px"] == pytest.approx(SCALE / k, abs=1e-3)
        assert box == pytest.approx(FRAME, abs=SCALE / k)             # the same frame, within one pixel
        assert centre == pytest.approx([1000.0, 3250.0], abs=SCALE / k)
        text = L.cell_text(page, 0)
        assert text.count("of the size of the static image, so that it fits") == 1
        assert f"the map is drawn at {round(k * 100)}% of the size" in text
        mask = _magenta(_pixels(page, session, "narrow"))
        pl = _placement("raw", None)
        assert all(_near(mask, *(v * k for v in pl.to_px(x, y))) for x, y in F), "the F is not at Placement's pixels times the factor"
        L.shot(page, session.shots / "narrow_map.png")
        assert not page.console_errors, page.console_errors
    finally:
        page.context.close()


@pytest.mark.browser
@pytest.mark.network
def test_two_maps_on_one_page(session):
    """Two maps of the same files in one notebook: each reads its own files and has its own switches."""
    L = session.L
    page = _open(session, "two.ipynb", cells=(0, 1), maps=2)
    try:
        a, b = _state(page, 0), _state(page, 1)
        assert a["id"] != b["id"]
        for st in (a, b):
            assert st["status"]["loaded"] and st["status"]["errors"] == [], st["status"]
            assert st["status"]["bytes"]["http_requests"] > 0          # read by this map, not borrowed
        assert a["status"]["mirror"] is True and b["status"]["mirror"] is False
        assert _lit(_pixels(page, session, "two_a", 0)) > 0.05 and _lit(_pixels(page, session, "two_b", 1)) > 0.05
        # the F of each map is where its own orientation puts it
        for i, orient in ((0, "raw"), (1, "yup")):
            mask = _magenta(_pixels(page, session, f"two_{'ab'[i]}", i))
            assert all(_near(mask, *_placement(orient, None).to_px(x, y)) for x, y in F), orient
        # switching DAPI off in the first map leaves the second alone
        page.evaluate(f"{_hook(0)}.box.querySelector('input[type=checkbox][data-layer=\"l0\"]').click()")
        L.settle(page, 0)
        assert page.evaluate(f"{_hook(0)}.map.getLayoutProperty('l0', 'visibility')") == "none"
        assert page.evaluate(f"{_hook(1)}.map.getLayoutProperty('l0', 'visibility')") == "visible"
        assert _lit(_pixels(page, session, "two_b_after", 1)) > 0.05
        page.screenshot(path=str(session.shots / "two_maps_page.png"), full_page=False)
        assert {s for s, u in page.responses if "cartostore" in u} == {206}
        assert not page.console_errors, page.console_errors
    finally:
        page.context.close()


@pytest.mark.browser
@pytest.mark.network
def test_same_widget_shown_twice(session):
    """`m` shown again in a later cell is a second, working view; `viewer.show_map(desc)` as the last line of a
    cell shows its map once, not twice."""
    L = session.L
    page = _open(session, "twice.ipynb", cells=(0,), maps=1)
    try:
        L.run_cell(page, 1)                               # the same widget again
        L.wait_for_maps(page, 2)
        a, b = _state(page, 0), _state(page, 1)
        assert a["id"] != b["id"]
        for i, st in enumerate((a, b)):
            assert st["status"]["loaded"] and st["status"]["errors"] == [], st["status"]
            assert st["status"]["bytes"]["http_requests"] > 0
            assert _lit(_pixels(page, session, f"twice_{i}", i)) > 0.05
        L.run_cell(page, 2)                               # show_map() as the last line of a cell
        L.wait_for_maps(page, 3)
        page.wait_for_timeout(1500)
        assert page.evaluate("(window.__cartoagentMaps || []).length") == 3
        assert page.locator(".jp-Notebook .jp-Cell").nth(2).locator(".cartoagent-map-box").count() == 1
        assert not page.console_errors, page.console_errors
    finally:
        page.context.close()


@pytest.mark.browser
@pytest.mark.network
def test_tiles_that_fail_after_the_header_give_one_line(session):
    """The file of the cell outlines stops answering after the map has loaded: one line under the map, however
    many tiles fail, one entry in the status, and the other layers go on."""
    L = session.L
    page = _open(session, "fail.ipynb")
    try:
        h = _hook()
        assert _state(page)["status"]["errors"] == []
        failed = []
        sent = _state(page)["counts"]["status_sent"]
        moves = 4
        page.route("**/xeniumranger-boundaries.pmtiles", lambda route: (failed.append(1), route.abort())[1])
        for _ in range(3):                                # new places need new tiles, again and again
            page.evaluate(f"{h}.map.panBy([0, 380], {{animate: false}})")
            L.settle(page)
        page.evaluate(f"{h}.map.jumpTo({{zoom: {h}.map.getZoom() + 1.2}})")
        L.settle(page)
        page.wait_for_timeout(500)
        st = _state(page)
        assert len(failed) > 1, "the test did not make more than one tile request fail"
        lines = page.locator(".cartoagent-map-error")
        assert lines.count() == 1, [lines.nth(i).inner_text() for i in range(lines.count())]
        text = lines.first.inner_text()
        assert text.startswith("layer 'cells': "), text
        assert re.search(r"\(\d+ errors on this layer; the first is shown\)$", text), text
        assert len(st["status"]["errors"]) == 1 and st["counts"]["error_lines"] == 1, st
        # the kernel was told once of the error, however many tiles failed; the only other messages are the
        # bytes read so far, at most one for each move of the view
        more = st["counts"]["status_sent"] - sent
        assert 1 <= more <= 1 + moves, f"{more} status messages for {len(failed)} failed requests"
        print(f"status messages: {more} for {len(failed)} failed requests in {moves} moves")
        assert st["status"]["errors"][0].startswith("layer 'cells': ")
        assert page.evaluate(f"{h}.map.getLayer('l0') != null") and _lit(_pixels(page, session, "fail_after")) > 0.02
        L.shot(page, session.shots / "fail_one_line.png")
        page.unroute("**/xeniumranger-boundaries.pmtiles")
        L.run_cell(page, 1)                               # the kernel was told once
        assert "loaded True errors 1 " in L.cell_text(page, 1)
    finally:
        page.context.close()
