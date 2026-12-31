"""The exported page (cartoagent.viewer.to_html) opened from disk in a browser, without JupyterLab.

Opt-in: CARTOAGENT_BROWSER_TESTS=1; markers `browser` and `network`; skipped with a reason unless playwright
imports (anywidget and jupyterlab are not needed: the page is opened as a file).

The data is the public IgAN kidney Dataset on CartoStore, read by the browser directly. The page is written
into a temporary folder and opened as file://...; no server is started.

Checked:

  1. the page draws: the bundle inside it starts, both headers are read, the tile size is read from one tile,
     the map has the pixel size and the µm per pixel of the static image, lit pixels, cell outlines after
     zooming in, the same controls (switches, scale bar in µm, the view as text)
  2. the static image given to `to_html` is shown beside the map, at its own size
  3. nothing but the page itself and byte ranges of the bucket was asked for (every one answered 206); a
     request to any other address is refused by the page's own policy
  4. a layer switched off is hidden

A screenshot is written to the folder named by CARTOAGENT_BROWSER_SHOTS, or to the test's temporary folder.
"""
import os
import re
from pathlib import Path

import pytest

from helpers.live import BULL2024

DATASET = BULL2024                 # public, on CartoStore (the id is kept in tests/helpers/live.py)
FRAME = [600.0, 3000.0, 1400.0, 3500.0]                     # Catalog µm
SCALE = 1.25                                                # µm per pixel: the static image is 640 x 400
MAPS = "(window.__cartoagentMaps || [])"
HOOK = f"{MAPS}[0]"


@pytest.fixture(scope="module")
def opened(tmp_path_factory):
    """The exported page, open in headless Chromium. The browser is always closed at the end."""
    pytest.importorskip("playwright")
    from PIL import Image
    from cartoagent import viewer
    from helpers import lab as L
    base = tmp_path_factory.mktemp("viewer_export")
    shots = Path(os.environ.get("CARTOAGENT_BROWSER_SHOTS") or base / "shots")
    shots.mkdir(parents=True, exist_ok=True)
    # a stand-in for the static image, with the pixel size the draw commands give this frame
    Image.new("RGB", (640, 400), (12, 30, 90)).save(base / "static.png")
    desc = viewer.describe(DATASET, bbox=FRAME, scale=SCALE, layers=("dapi", "cells"))
    html = viewer.to_html(desc, base / "page" / "kidney.html", image=base / "static.png", title="Exported map")
    assert sorted(p.name for p in html.parent.iterdir()) == ["kidney.html"]

    with L.browser() as b:
        ctx = b.new_context(viewport={"width": 1400, "height": 900}, device_scale_factor=1)
        page = ctx.new_page()
        page.responses, page.console_errors, page.failed = [], [], []
        page.on("response", lambda r: page.responses.append((r.status, r.url)))
        page.on("console", lambda m: page.console_errors.append(m.text[:300]) if m.type == "error" else None)
        page.on("pageerror", lambda e: page.console_errors.append(str(e)[:300]))
        page.on("requestfailed", lambda r: page.failed.append(r.url))
        page.L, page.shots, page.file = L, shots, html
        page.goto(html.as_uri())
        try:
            # the page's policy forbids eval, which Playwright's wait_for_function needs: ask again and again
            for _ in range(480):
                if page.evaluate(f"{MAPS}.length >= 1 && {HOOK}.ready"):
                    break
                page.wait_for_timeout(250)
            else:
                raise AssertionError("the map of the exported page did not load: " + page.evaluate(
                    "JSON.stringify([window.__cartoagentPage, document.getElementById('cartoagent-map-problem').textContent])"))
            L.settle(page)
        except Exception:
            page.screenshot(path=str(shots / "FAILED_export.png"))
            ctx.close()
            raise
        yield page
        ctx.close()


def _status(page):
    return page.evaluate("JSON.parse(JSON.stringify(window.__cartoagentPage.values.status))")


@pytest.mark.browser
@pytest.mark.network
def test_exported_page_draws_from_disk(opened):
    import numpy as np
    from PIL import Image
    from cartoagent.viewer import coords
    page, L = opened, opened.L
    assert page.url.startswith("file://")
    assert page.evaluate("window.__cartoagentPage.drawn") is True
    assert page.evaluate("window.__cartoagentPage.problem") is None
    assert page.evaluate("document.getElementById('cartoagent-map-problem').hidden") is True
    st = _status(page)                         # written by the bundle to the stand-in for the Jupyter model
    assert st["loaded"] is True and st["errors"] == [], st
    assert st["headers"]["l0"]["tile_type"] in ("png", "jpeg", "webp")
    assert st["headers"]["l1"]["tile_type"] == "mvt" and st["headers"]["l1"]["source_layer"]
    assert st["tile_px"] == {"l0": 512}
    assert st["box"] == [640, 400] and st["um_per_px"] == pytest.approx(SCALE)
    assert st["bytes"]["http_requests"] > 0 and st["bytes"]["channel_requests"] == 0
    # the same controls as in JupyterLab
    assert page.evaluate(f"{MAPS}.length") == 1 and page.locator(".cartoagent-map-box").count() == 1
    assert page.locator(".cartoagent-map-panel input[type=checkbox]").count() == 2
    assert re.fullmatch(r"[\d.]+ (µm|mm)", page.locator(".cartoagent-map-scale").inner_text().strip())
    view = page.evaluate("window.__cartoagentPage.values.view_text")
    assert view == "--bbox 600.0 3000.0 1400.0 3500.0   centre 1000.0 3250.0   1.2500 µm per pixel"
    assert view in page.locator(".cartoagent-map-view").inner_text().replace("\xa0", " ")
    body = page.locator("body").inner_text()
    assert "map: dapi, cells; frame 600 3000 1400 3500 µm; orientation raw" in body
    assert re.search(r"data read: [\d.]+ (kB|MB) from the network in \d+ requests", body)
    # the picture
    page.screenshot(path=str(page.shots / "export_page.png"), full_page=True)
    px = np.asarray(Image.open(L.shot(page, page.shots / "export_map.png")).convert("RGB")).astype(int)
    assert px.shape[:2] == (400, 640)
    assert float((px.max(axis=2) > 40).mean()) > 0.05, "the map is dark"
    page.evaluate(f"{HOOK}.map.jumpTo({{center: {list(coords.um_to_lonlat(1250, 3250))!r}, "
                  f"zoom: {HOOK}.map.getZoom() + 2}})")
    L.settle(page)
    assert page.evaluate(f"{HOOK}.map.queryRenderedFeatures({{layers: ['l1']}}).length") > 0
    L.shot(page, page.shots / "export_map_zoomed_in.png")
    page.evaluate(f"{HOOK}.reset()")
    L.settle(page)
    assert _status(page)["errors"] == []
    assert not page.console_errors, page.console_errors


@pytest.mark.browser
@pytest.mark.network
def test_static_image_is_beside_the_map(opened):
    page = opened
    img = page.evaluate("(() => { const i = document.getElementById('cartoagent-static-image'); "
                        "const r = i.getBoundingClientRect(); "
                        "return {w: i.naturalWidth, h: i.naturalHeight, src: i.src.slice(0, 22), left: r.left, top: r.top, "
                        "right: r.right, width: r.width}; })()")
    assert (img["w"], img["h"]) == (640, 400) and img["src"] == "data:image/png;base64,"
    assert img["width"] == pytest.approx(640, abs=1)
    box = page.evaluate(f"(() => {{ const r = {HOOK}.box.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }})()")
    assert box[0] >= img["right"], "the map is not to the right of the static image"
    assert abs(box[1] - img["top"]) <= 2, "the map and the static image do not start at the same height"
    assert box[2:] == [640, 400]


@pytest.mark.browser
@pytest.mark.network
def test_only_the_page_and_the_bucket_are_asked(opened):
    page = opened
    asked = {u for _, u in page.responses}
    other = sorted(u.split("?")[0] for u in asked
                   if not (u == page.file.as_uri() or u.startswith(("blob:", "data:"))
                           or u.startswith("https://cartostore.s3.")))
    assert not other, other
    bucket = [(s, u) for s, u in page.responses if u.startswith("https://cartostore.s3.")]
    assert bucket and {s for s, _ in bucket} == {206}, sorted({s for s, _ in bucket})
    assert all(".pmtiles" in u for _, u in bucket)
    assert not page.failed, page.failed
    # the page's own policy refuses every other address
    said = page.evaluate("fetch('https://example.org/').then(() => 'answered', (e) => 'refused')")
    assert said == "refused"
    page.console_errors.clear()                # the browser reports the refused request on its console


@pytest.mark.browser
@pytest.mark.network
def test_switch_hides_a_layer(opened):
    page, L = opened, opened.L
    assert page.evaluate(f"{HOOK}.map.getLayoutProperty('l1', 'visibility')") != "none"
    page.locator(".cartoagent-map-panel input[type=checkbox][data-layer=l1]").uncheck()
    L.settle(page)
    assert page.evaluate(f"{HOOK}.map.getLayoutProperty('l1', 'visibility')") == "none"
    page.locator(".cartoagent-map-panel input[type=checkbox][data-layer=l1]").check()
    L.settle(page)
    assert page.evaluate(f"{HOOK}.map.getLayoutProperty('l1', 'visibility')") == "visible"
    assert not page.console_errors, page.console_errors
