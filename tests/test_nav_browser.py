"""The trail of tests/test_nav_e2e.py, clicked in a browser from the disk (file://), the way a reader opens the
pages by double-click. Opt-in: runs only with CARTOAGENT_BROWSER_TESTS=1 (headless Chromium, closed by the test).

The Runbook is built by `test_nav_e2e.build_trail` (a new Runbook, two notebooks, a run, the Report). Then:

    - every link of every page is opened in the browser: the file is found, and the place it names is on it
      (looked up with document.getElementById, since the place of a step holds `/` and `.`);
    - every picture of every page is shown;
    - the reader's clicks, one after the other: the Front page, a figure named in a finding, its place in the
      Report, a number of a Claim and its row, the Prompt page from the top bar, and home again; with no page
      error.

Nothing is asked of the network: a request to a web address is refused (the Report names one script library
there and draws its flows without it).
"""
import re
from pathlib import Path
from urllib.parse import unquote, urlparse

import pytest

from cartoagent import pages as P
import test_nav_e2e as E

trail_env = E.trail_env         # the Workspace fixture of the trail


def _path(url):
    return Path(unquote(urlparse(url).path))


@pytest.mark.browser
def test_the_trail_clicked_in_a_browser(trail_env, run_json):
    pytest.importorskip("playwright")
    from helpers import lab
    root = E.build_trail(trail_env, run_json).resolve()
    E.walk(root)                                             # the same Runbook passes the walk without a browser
    pages = E.the_pages(root)
    assert E.REPORT in pages and P.PROMPT_PAGE in pages

    with lab.browser() as b:
        ctx = b.new_context(viewport={"width": 1440, "height": 900})
        ctx.route(re.compile(r"^https?://"), lambda route: route.abort())
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        def at(place):
            """Whether the page that is open has this place, and whether it is the place the address names."""
            return page.evaluate(
                "p => { var el = document.getElementById(p);"
                " return [!!el, decodeURIComponent(location.hash.slice(1)) === p]; }", place)

        # ---- every link and every picture of every page
        opened = 0
        for rel in pages:
            page.goto((root / rel).as_uri())
            links = page.eval_on_selector_all("a[href]", "els => els.map(function (a) { return a.href; })")
            # (the Report keeps one empty <img> for its enlarged view; it has no picture until a figure is clicked)
            shown = page.eval_on_selector_all(
                "img[src]:not([src=''])", "els => els.map(function (i) { return [i.src.slice(0, 80), i.complete && i.naturalWidth > 0]; })")
            assert all(ok for _, ok in shown), (rel, shown)
            for url in sorted(set(links)):
                if not url.startswith("file:"):
                    assert rel in (E.REPORT, E.DRAFT), (rel, url)      # only the Report names a web address
                    continue
                target = _path(url)
                assert target.is_file(), f"{rel}: {url}"
                assert root in target.parents, f"{rel}: {url} leaves the Runbook"
                if target.suffix != ".html":
                    continue                                 # a result file: the browser shows or saves it
                page.goto(url)
                opened += 1
                place = unquote(urlparse(url).fragment)
                if place:
                    assert at(place) == [True, True], f"{rel}: {url}"
        assert opened >= 10

        # ---- the reader's clicks
        page.goto((root / P.FRONT_PAGE).as_uri())
        assert "status-box" not in page.content()
        # a figure named in a finding opens its place in the Report
        page.click("#findings a[href$='report.html#item-tile_a']")
        assert _path(page.url) == root / E.REPORT and at("item-tile_a") == [True, True]
        # the "made by" line is plain text: the path of the notebook and its cell
        made = page.inner_text("#item-tile_a .madeby")
        assert E.TILES_NB in made and f"cell {E.TILES_STEP}" in made
        assert page.eval_on_selector_all("#item-tile_a .madeby a", "els => els.length") == 0
        # a number of a Claim opens the row it was read from
        page.click("a.num[href='#row-tiles-0']")
        assert at("row-tiles-0") == [True, True]
        # the Prompt page, from the top bar of the Report
        page.click("text=Prompt")
        assert _path(page.url) == root / P.PROMPT_PAGE
        # and home again
        page.click("nav.topbar >> text=Front page")
        assert _path(page.url) == root / P.FRONT_PAGE
        # a copy control is there for the commands, and a click on a command selects all of it
        assert page.eval_on_selector_all(".copybtn", "els => els.length") > 0
        page.click("code.copyline >> nth=0")
        assert page.evaluate("String(window.getSelection())").startswith("cartoagent ")
        assert errors == []
        ctx.close()
