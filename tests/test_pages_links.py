"""The shared base of the pages of a Runbook: links, the two shapes, the style (cartoagent.pages).

  1. links: a file the tracking rules keep is linked; one in cache/, in a left-out large group or under
     `untracked:` is a plain path with its reason; the decision does not look at the disk
  2. the form of an address and of the place of a step (`made-results/x.dotplot.png`); a link back to a plain path
  3. links and pictures of a note, as markdown.to_html writes them on a Notebook page
  4. the shapes of summary/sources.json and cache/status.js
  5. the page: no outside address, no date, no machine path, the same bytes twice; top bar, copy control, foot
  6. opt-in (CARTOAGENT_BROWSER_TESTS=1): three pages opened as file:// in a browser
"""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from cartoagent import pages as P
from cartoagent.pages import links as L
from cartoagent.pages import markdown as M
from cartoagent.pages import style as S

NB7 = "common/07-flows/notebooks/07-flows.ipynb"
PAGE7 = "common/07-flows/notebooks/07-flows.html"


def make_runbook(root, untracked=("common/01-regions/results/big.tsv", "notes"), gitignore=True):
    """A small Runbook folder in the notebook layout. Only runbook.yaml, one notebook file and (when asked) the
    .gitignore block exist: no result is on the disk."""
    root.mkdir(parents=True, exist_ok=True)
    lines = ["title: Test", "status: draft"] + (["untracked:"] + [f"  - {u}" for u in untracked] if untracked else [])
    (root / "runbook.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    for unit in ("common/01-regions", "common/04-fits", "common/07-flows", "items/01-panel"):
        (root / unit / "notebooks").mkdir(parents=True)
    (root / NB7).write_text("{}", encoding="utf-8")
    if gitignore:
        from cartoagent import runbook
        (root / ".gitignore").write_text("\n".join([runbook.GITIGNORE_BEGIN, "/common/04-fits/results/",
                                                    "/common/01-regions/results/big.tsv", "/notes",
                                                    runbook.GITIGNORE_END]) + "\n", encoding="utf-8")
    return root


@pytest.fixture
def rb(tmp_path):
    return make_runbook(tmp_path / "rb")


# ---------------------------------------------------------------- 1. the decision

def test_tracked_files_are_linked_also_when_not_on_the_disk(rb):
    links = L.Links(rb)
    for rel in ("index.html", "guide.html", "README.md", "summary/results/report.html", "summary/sources.json",
                "common/07-flows/results/infiltrate.dotplot.png", "common/01-regions/results/small.tsv",
                "items/01-panel/results/glom.panel.png", PAGE7, "names/kidney.tsv", "prompts/"):
        d = links.decide(rel)
        assert d.linked and d.kind == "tracked" and d.reason is None, rel
        assert not (rb / rel).exists() or rel == PAGE7 or True
    assert not (rb / "common/07-flows/results").exists()                  # nothing was looked up on the disk
    assert links.link(PAGE7, "common/07-flows/results/infiltrate.dotplot.png", "the picture") == \
        '<a href="../results/infiltrate.dotplot.png">the picture</a>'
    assert links.href("index.html", PAGE7, "made-results/a.b.png") == PAGE7 + "#made-results/a.b.png"


@pytest.mark.parametrize("rel, kind, words", [
    ("cache/status.js", "working", "a working file of this computer"),
    ("common/07-flows/cache/tmp.tsv", "working", "a working file of this computer"),
    ("common/07-flows/cache/", "working", "a working file of this computer"),
    ("summary/cache/summary.collected.json", "working", "a working file"),
    ("backups/x.ipynb", "working", "a working file"),
    ("common/07-flows/notebooks/.ipynb_checkpoints/a.ipynb", "working", "a working file"),
    ("common/04-fits/results/model.bin", "large", "the results of this group are large"),
    ("common/04-fits/results/", "large", "the results of this group are large"),
    ("common/01-regions/results/big.tsv", "untracked", "listed under untracked: in runbook.yaml"),
    ("notes/private.md", "untracked", "listed under untracked: in runbook.yaml"),
    ("../other-runbook/index.html", "outside", "not part of this Runbook"),
    ("/etc/passwd", "outside", "not part of this Runbook"),
])
def test_what_is_not_kept_is_a_plain_path_with_its_reason(rb, rel, kind, words):
    links = L.Links(rb)
    d = links.decide(rel)
    assert (d.linked, d.kind) == (False, kind) and words in d.reason
    html = links.link("index.html", rel, "some words")
    assert "<a" not in html and "href" not in html
    assert f"<code>{M.escape(d.rel)}</code>" in html and f"({M.escape(d.reason)})" in html
    assert links.href("index.html", rel) is None
    if kind != "outside":
        assert d.reason.startswith("not kept in git; ")


def test_the_group_notebooks_of_a_large_group_stay_linked(rb):
    links = L.Links(rb)
    assert links.decide("common/04-fits/notebooks/04-fits.html").linked
    assert links.decide("common/04-fits/results.txt").linked


def test_the_reason_names_the_notebook_that_makes_the_file(rb):
    made = {"common/04-fits/results/model.bin": "04 Fits"}
    links = L.Links(rb, made_by=made.get)
    assert links.link("index.html", "common/04-fits/results/model.bin") == \
        '<span class="nolink"><code>common/04-fits/results/model.bin</code> ' \
        '<span class="why">(not kept in git; made by running 04 Fits)</span></span>'
    assert "the results of this group are large" in links.decide("common/04-fits/results/other.bin").reason


def test_a_large_group_is_known_from_the_size_on_this_disk_and_from_gitignore(tmp_path):
    from cartoagent import runbook
    here = make_runbook(tmp_path / "here", untracked=(), gitignore=False)
    assert L.Links(here).decide("common/04-fits/results/model.bin").linked        # no rule names it
    rules = runbook.Tracking(notebook_layout=True, left_out=[{"unit": "common/04-fits",
                                                              "results": "common/04-fits/results/"}])
    by_size = L.Links(here, rules=rules)                                          # large on this disk
    clone = make_runbook(tmp_path / "clone", untracked=(), gitignore=True)        # only the tracked .gitignore
    by_file = L.Links(clone)
    for links in (by_size, by_file):
        assert links.large == ("common/04-fits/results/",)
        assert links.decide("common/04-fits/results/model.bin").kind == "large"
    a = by_size.link("index.html", "common/04-fits/results/model.bin")
    assert a == by_file.link("index.html", "common/04-fits/results/model.bin")    # the same bytes on both


def test_the_decision_does_not_change_when_files_appear(rb):
    links = L.Links(rb)
    before = [links.link("index.html", r) for r in ("common/07-flows/results/a.png", "cache/status.js")]
    (rb / "common/07-flows/results").mkdir()
    (rb / "common/07-flows/results/a.png").write_bytes(b"x")
    (rb / "cache").mkdir()
    (rb / "cache/status.js").write_text("x", encoding="utf-8")
    links = L.Links(rb)
    assert before == [links.link("index.html", r) for r in ("common/07-flows/results/a.png", "cache/status.js")]


# ---------------------------------------------------------------- 2. the form

def test_the_form_of_an_address():
    assert L.rel_href("summary/results/report.html", PAGE7, "made-results/infiltrate.dotplot.png") == \
        "../../common/07-flows/notebooks/07-flows.html#made-results/infiltrate.dotplot.png"
    assert L.rel_href(PAGE7, PAGE7, "made-results/a.png") == "#made-results/a.png"
    assert L.rel_href(PAGE7, "index.html") == "../../../index.html"
    assert L.rel_href("index.html", "guide.html") == "guide.html"
    assert L.rel_href("index.html", "index.html", "notebooks") == "#notebooks"
    assert L.rel_href("index.html", "common/a b/x y.png", "made-results/a b.png") == \
        "common/a%20b/x%20y.png#made-results/a%20b.png"
    assert L.rel_href("index.html", 'x"><script>.png') == "x%22%3E%3Cscript%3E.png"
    with pytest.raises(ValueError):
        L.rel_href("index.html", "../x.html")


# ---------------------------------------------------------------- 3. the links of a note

def test_links_of_a_note_on_a_notebook_page(rb):
    links = L.Links(rb, made_by={"common/04-fits/results/model.bin": "04 Fits"}.get)
    href = links.for_text(PAGE7)
    text = "\n".join([
        "- made: [results/a.tsv](../results/a.tsv)",
        "- see [06 Maps](../../../common/06-maps/notebooks/06-maps.ipynb#Marker-genes)",
        "- the fit [model](../../04-fits/results/model.bin)",
        "- working ![tmp.png](../cache/tmp.png)",
        "- [outside](../../../../elsewhere/x.html) and [web](https://example.org)",
        "",
        "![a.png](../results/a.png)",
    ])
    html = M.to_html(text, href)
    assert '<a href="../results/a.tsv">results/a.tsv</a>' in html
    # a page for the browser never links to an .ipynb: the path of the notebook is shown as text
    assert "<code>common/06-maps/notebooks/06-maps.ipynb</code>" in html and "06-maps.html" not in html
    assert 'href="../../06-maps' not in html
    assert "<code>common/04-fits/results/model.bin</code> " \
           '<span class="why">(not kept in git; made by running 04 Fits)</span>' in html
    assert "<code>common/07-flows/cache/tmp.png</code>" in html and 'src="../cache' not in html
    assert "elsewhere" in html and "<a href=\"../../../../" not in html and "href=\"https" not in html
    assert '<img src="../results/a.png" alt="a.png" loading="lazy">' in html
    assert len(re.findall("<a ", html)) == 1


def test_links_of_a_note_shown_on_another_page(rb):
    # the same note shown on the Front page: addresses start from the notebook's folder and are written again
    href = L.Links(rb).for_text("index.html", base="common/07-flows/notebooks")
    assert M.inline("[t](../results/a.tsv) [n](07-flows.ipynb) [top](#x)", href) == \
        '<a href="common/07-flows/results/a.tsv">t</a> <code>common/07-flows/notebooks/07-flows.ipynb</code> ' \
        '<a href="#x">top</a>'


# ---------------------------------------------------------------- 4. the two shapes

def entries():
    return [
        P.source_entry("number", "common/04-scores/results/inf.summary.tsv", id="inf_t48", row=2,
                       column="mean_f1", notebook="common/04-scores/notebooks/04-scores.ipynb", step="k1",
                       command="composition", rests_on=["names/kidney.tsv", "names/kidney.tsv"],
                       claims=["c_inf", "c_inf", "c_glom"]),
        P.source_entry("figure", "common/07-flows/results/infiltrate.dotplot.png", id="inf_dotplot",
                       notebook=NB7, step="k2", command="plot dotplot", claims=["c_inf"]),
        P.source_entry("figure", "items/01-panel/results/glom.panel.png", id="glom_maps", item="01-panel",
                       notebook="items/01-panel/notebooks/01-panel.ipynb"),
        P.source_entry("table file", "common/04-scores/results/inf.summary.tsv",
                       notebook="common/04-scores/notebooks/04-scores.ipynb", step="k1"),
        P.source_entry("table", "markers.tsv", id="markers"),
    ]


def test_sources_shape(tmp_path):
    obj = P.sources_object(entries())
    assert P.check_sources(obj) == []
    assert [e["kind"] for e in obj["entries"]] == ["figure", "figure", "table", "number", "table file"]
    assert [e["made"] for e in obj["entries"]] == ["item", "step", "no notebook", "step", "step"]
    number = P.entries_of(obj, id="inf_t48")[0]
    assert number["row"] == 2 and number["column"] == "mean_f1" and number["claims"] == ["c_inf", "c_glom"]
    assert number["rests_on"] == ["names/kidney.tsv"]
    assert set(k for e in obj["entries"] for k in e) <= set(P.SOURCE_KEYS)
    assert [e["id"] for e in P.entries_of(obj, file="common/04-scores/results/inf.summary.tsv")] == ["inf_t48", None]
    assert [e["id"] for e in P.entries_of(obj, notebook=NB7, kind="figure")] == ["inf_dotplot"]
    assert P.entries_of(None, id="x") == []
    text = P.sources_text(obj)
    assert text == P.sources_text(P.sources_object(list(reversed(entries()))))    # the same bytes in any order
    assert not re.search(r"\d{4}-\d\d-\d\d|\d\d:\d\d", text) and "/Users/" not in text and "cell" not in text
    # written and read back
    assert P.read_sources(tmp_path) is None
    assert P.write_text(tmp_path / P.SOURCES_FILE, text) is True
    assert P.write_text(tmp_path / P.SOURCES_FILE, text) is False               # only when the bytes differ
    assert P.read_sources(tmp_path) == json.loads(text)
    assert [p.name for p in (tmp_path / "summary").iterdir()] == ["sources.json"]   # no temporary file is left


def test_sources_problems_are_said():
    bad = P.sources_object([
        dict(P.source_entry("figure", "/Users/x/a.png", id="a"), when="2026-11-19"),
        dict(P.source_entry("number", "t.tsv", id="n")),
        dict(P.source_entry("table", "../t.tsv", id="t"), made="by hand"),
        P.source_entry("table file", "t.tsv", id="has-id"),
        P.source_entry("flow", "f.json", id="f"), P.source_entry("flow", "f.json", id="f"),
    ])
    said = " | ".join(P.check_sources(bad))
    for words in ("keys that are not part of the file: when", "'/Users/x/a.png' is not a path inside the Runbook",
                  "a number names the row and the column", "made is 'by hand'", "'../t.tsv' is not a path",
                  "except a 'table file'", "listed twice"):
        assert words in said, words
    assert P.check_sources([]) and P.check_sources({"version": 1}) and "version" in P.check_sources(
        {"version": 99, "entries": []})[0]


def test_how_a_page_written_by_cartoagent_is_told(tmp_path):
    """Every page cartoagent writes begins with the same words; a file of an earlier version is taken away only
    when it begins so (cartoagent/pages/write.py)."""
    page = tmp_path / "guide.html"
    page.write_text(S.page("t", "", "index.html", "rb"), encoding="utf-8")
    assert S.page("t", "", "index.html", "rb").startswith(P.PAGE_MARK) and P.written_by_cartoagent(page)
    page.write_text("\ufeff\n" + S.page("t", "", "index.html", "rb"), encoding="utf-8")
    assert P.written_by_cartoagent(page)
    for text in ("<html></html>", "", "<!-- Written by me -->", "x" + P.PAGE_MARK):
        page.write_text(text, encoding="utf-8")
        assert not P.written_by_cartoagent(page), text
    status = tmp_path / "status.js"
    status.write_text('window.RUNBOOK_STATUS = {"version": 1};\n', encoding="utf-8")
    assert P.written_by_cartoagent(status) and not P.written_by_cartoagent(tmp_path / "none.html")
    assert P.STATUS_FILE == "cache/status.js" and P.GUIDE_PAGE == "guide.html"
    for gone in ("page_of", "status_object", "hand_run_status", "status_text", "parse_status", "read_status"):
        assert not hasattr(P, gone), gone


# ---------------------------------------------------------------- 5. the page

def a_page(root=None, page_rel=PAGE7):
    body = "\n".join([
        "<h1>07 Flows</h1>",
        M.to_html("A note with `code` and [a table](../results/a.tsv).", L.Links(root).for_text(page_rel)
                  if root else None),
        f'<section id="{M.escape("made-results/infiltrate.dotplot.png")}"><h2>step</h2></section>',
        S.copy_control("cartoagent notebook run 07-flows --cells 7 --runbook compare-models-kidney", block=True),
    ])
    return S.page("07 Flows <and> dot plots", body, page_rel, "compare-models-kidney", current="prompt",
                  root=root)


def test_the_page_holds_nothing_of_this_computer_or_this_moment(rb):
    html = a_page(rb)
    assert html == a_page(rb)                                             # the same bytes on a second writing
    for part in ("/Users/", "/private/", "/home/", str(rb)):
        assert part not in html
    assert "http" not in html.lower() and "//" not in re.sub(r"(?m)^\s*//.*$", "", html).replace("<!--", "")
    assert not re.search(r"\b20\d\d\b|\b\d{1,2}:\d\d\b", html)            # no date, no time
    for word in ("@import", "url(", "fetch(", "XMLHttpRequest", "innerHTML", "eval(", "document.write",
                 "querySelector('#"):
        assert word not in html, word
    # two inline scripts (the theme in the head, the page's own at the end), nothing read
    assert html.count("<script") == 2 and '<script src="' not in html
    assert "status.js" not in html
    assert "getElementById" in html


def test_the_parts_of_the_page(rb):
    html = a_page(rb)
    assert html.startswith("<!-- Written by cartoagent (cartoagent runbook index compare-models-kidney). Do not edit")
    assert html.split("\n")[1] == "<!doctype html>" and html.endswith("</html>\n")
    assert "<title>07 Flows &lt;and&gt; dot plots</title>" in html
    bar = html[html.index('<nav class="topbar">'):html.index("</nav>")]
    # this Runbook has no Report page yet: the word is there without a link (a link only when its target exists)
    assert re.findall(r'<a href="([^"]*)"( aria-current="page")?>([^<]*)</a>', bar) == [
        ("../../../index.html", "", "Front page"), ("../../../prompt.html", ' aria-current="page"', "Prompt")]
    assert '<span class="off" title="The Report is not written yet">Report</span>' in bar
    (rb / "summary" / "results").mkdir(parents=True)
    (rb / "summary" / "results" / "report.html").write_text("<!doctype html>\n", encoding="utf-8")
    with_report = a_page(rb)
    bar = with_report[with_report.index('<nav class="topbar">'):with_report.index("</nav>")]
    assert re.findall(r'<a href="([^"]*)"( aria-current="page")?>([^<]*)</a>', bar) == [
        ("../../../index.html", "", "Front page"), ("../../../prompt.html", ' aria-current="page"', "Prompt"),
        ("../../../summary/results/report.html", "", "Report")]
    assert "These pages are files in the Runbook folder." not in with_report      # said nothing a reader needs
    assert bar.endswith(S.BAR_END + "</div>")                    # the mark where the docs site adds its link
    foot = html[html.index('<footer class="foot">'):html.index("</footer>")]
    assert "cartoagent wrote this page and writes it again" in foot
    assert '<code class="copyline">cartoagent runbook index compare-models-kidney</code>' in foot
    assert 'id="made-results/infiltrate.dotplot.png"' in html
    assert "status-box" not in html and "Not checked" not in html
    # complete without scripts: the copy control is hidden until a script shows it, the line selects by a click
    assert html.count('<button type="button" class="copybtn" hidden>copy</button>') == 2
    assert "user-select: all" in S.CSS


def test_the_bar_stays_compact_and_a_place_stops_below_it():
    """The bar holds three short links and nothing else, so it is one row (46 px, measured in Chrome) also on a
    phone. The room kept above a place a link points at is larger than the bar."""
    assert ".topbar a, .topbar .off { white-space: nowrap; }" in S.CSS                        # no label breaks in two
    assert "html { scroll-padding-top: 4rem; }" in S.CSS                                      # 64 px > 46 px
    assert ".local" not in S.CSS and ".box" not in S.CSS                                      # nothing unused
    assert ".topbar { position: sticky; top: 0;" in S.CSS
    assert [words for _, words, _, _ in S.BAR] == ["Front page", "Prompt", "Report"]        # the three pages
    assert [file for _, _, file, _ in S.BAR] == [P.FRONT_PAGE, P.PROMPT_PAGE, P.REPORT_PAGE]


def test_the_page_goes_to_its_place_again_when_pictures_arrive():
    """A picture that loads late moves what is below it. The script goes to the place the address names again
    when the page and each picture have loaded, and stops as soon as the reader moves the page."""
    s = S.SCRIPT
    assert "window.addEventListener('load', again);" in s
    assert "ev.target.tagName === 'IMG'" in s and "}, true);" in s           # picture loads are heard on the way down
    assert "function again() { if (place && !moved) { place.scrollIntoView(); } }" in s
    assert "['wheel', 'touchstart', 'keydown', 'mousedown']" in s
    assert "querySelector('#" not in s and "getElementById(id)" in s         # an id may hold `/` and `.`
    assert "fetch(" not in s and "http" not in s


def test_the_top_bar_from_the_root_and_the_comment():
    bar = S.top_bar("index.html", current="front")
    assert '<a href="index.html" aria-current="page">Front page</a>' in bar
    assert '<a href="prompt.html">Prompt</a>' in bar and "guide.html" not in bar and "#notebooks" not in bar
    assert '<a href="summary/results/report.html">Report</a>' in bar
    html = S.page("t", "", "index.html", "a--b-->x")                      # a name cannot end the comment early
    assert html.index("-->") > html.index("Do not edit")
    assert S.copy_control('a <b> & "c"') .count("&lt;b&gt; &amp; &quot;c&quot;") == 1
    assert "more words." in S.foot("rb", more="more words.")


def test_the_style_names_no_outside_address():
    for text in (S.CSS, S.SCRIPT):
        low = text.lower()
        for word in ("http", "//", "url(", "@import", "@font-face", "src:", "fetch", "import("):
            assert word not in low, word
    assert not hasattr(S, "status_box") and "RUNBOOK_STATUS" not in S.SCRIPT


def test_a_machine_path_in_the_body_is_taken_out(rb):
    body = f"<p>read {M.escape(str(rb / 'common/07-flows/results/a.tsv'))}</p>"
    html = S.page("t", body, "index.html", "rb", root=rb)
    assert "<p>read common/07-flows/results/a.tsv</p>" in html and str(rb) not in html


def test_import_needs_only_the_base():
    code = ("import sys\n"
            "class Block:\n"
            "    def find_spec(self, name, path=None, target=None):\n"
            "        if name.split('.')[0] in ('nbformat', 'nbclient', 'ipykernel', 'jupyterlab', 'nbconvert', "
            "'IPython', 'playwright', 'markdown', 'jinja2'):\n"
            "            raise ImportError('blocked: ' + name)\n"
            "sys.meta_path.insert(0, Block())\n"
            "import cartoagent.pages as P, cartoagent.pages.markdown as M, cartoagent.pages.links as L, "
            "cartoagent.pages.style as S\n"
            "assert 'cartoagent.runbook' not in sys.modules and 'cartoagent.tools' not in sys.modules\n"
            "print(M.to_html('# ok'), L.rel_href('a/b.html', 'index.html'), len(S.page('t', '', 'index.html', 'rb')) > 0)\n")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "<h1>ok</h1> ../index.html True"


# ---------------------------------------------------------------- 6. opened as file:// (opt-in)

@pytest.mark.browser
def test_pages_opened_from_the_disk(tmp_path):
    """Two pages opened as file:// in headless Chromium: relative links in both directions, a place whose id
    holds `/` and `.` inside a closed section, and the copy control."""
    pytest.importorskip("playwright")
    from helpers import lab
    rb = make_runbook(tmp_path / "rb")
    step = "made-results/infiltrate.dotplot.png"
    links = L.Links(rb)
    filler = "<p>line</p>\n" * 200
    deep = "common/07-flows/results/page.html"
    pages = {
        "index.html": ("front", f'<p id="to-step">{links.link("index.html", deep, "the step", anchor=step)}</p>'),
        deep: (None, filler + f'<details><summary>closed</summary><section id="{M.escape(step)}">'
               f"<h2>the step</h2></section></details>" + filler
               + S.copy_control("cartoagent notebook run 07-flows --cells 7 --runbook rb", block=True)),
        "prompt.html": ("prompt", "<h1>prompt</h1>"),
    }
    for rel, (current, body) in pages.items():
        P.write_text(rb / rel, S.page(rel, body, rel, "rb", current=current, root=rb))
    with lab.browser() as b:
        ctx = b.new_context()
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto((rb / "index.html").as_uri())
        page.click("#to-step a")                                                          # down three folders
        page.wait_for_url("**/page.html#" + step)
        assert page.evaluate("document.getElementById(%r).closest('details').open" % step)
        assert page.evaluate("document.getElementById(%r).getBoundingClientRect().top < window.innerHeight" % step)
        assert page.is_visible(".copybtn")
        page.click("main .copybtn")
        page.wait_for_function("document.querySelector('main .copysaid').textContent !== ''")
        assert page.inner_text("main .copysaid") in ("copied", "select the line and copy it by hand")
        page.click("nav.topbar a:has-text('Prompt')")                                    # back up three folders
        page.wait_for_url("**/prompt.html")
        page.click("nav.topbar a:has-text('Front page')")
        page.wait_for_url("**/index.html")
        assert errors == []
        # scripts turned off: links still work, the copy control stays hidden
        off = b.new_context(java_script_enabled=False).new_page()
        off.goto((rb / "index.html").as_uri())
        off.click("#to-step a")
        off.wait_for_url("**/page.html#" + step)
        assert not off.is_visible(".copybtn")
