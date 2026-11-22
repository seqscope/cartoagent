"""Reading the Report page (`report export`): a click on a number marks the cell it is read from as well as the
row; the hover text of a number ends with what made its table; a cited cell shows the value at the digits the
text uses, with the full value on hover and for sorting; times are printed as "15 Nov 2026, 22:47"; the top bar
wraps. None of it is on a page of `report build`, which stays the saved page (tests/test_polish_report.py).

The pages are rendered from the fixture of tests/helpers/summary.py with facts written here (no kernel, no
network). The last test opens the page in a browser and runs only with CARTOAGENT_BROWSER_TESTS=1."""

import importlib
import json
import re

import pytest
import yaml

from helpers import summary as S
from test_report_draft_render import FLOW_NB, TILES_NB, page_of

RD = importlib.import_module("cartoagent.report.render")

TILES_PAGE = "common/01-tiles/notebooks/01-tiles.html"
FLOW_PAGE = "common/03-flow/notebooks/03-flow.html"
AUTO = "src-common-03-flow-results-flow-shares-tsv"       # the table the page adds for the number share_a
SHARE_CELL = f"cell-{AUTO}-0-2"                            # row a, column `share` (the third of the file)
FULL_SHARE = "0.507153"                                    # what the file holds for it


def facts():
    """The switch of the Report route: what made the listed table and the table the page adds."""
    def maker(notebook, page, anchor, **more):
        return dict({"notebook": notebook, "page": page, "anchor": anchor, "free_code": False}, **more)
    return {"figures": {"tiles": maker(TILES_NB, TILES_PAGE, "made-results/tiles.tsv")},
            "table_files": {S.FLOW_TABLE: maker(FLOW_NB, FLOW_PAGE, "made-results/flow.shares.tsv")}}


def rewrite(fx, change):
    d = S.spec_dict()
    change(d)
    fx.spec.write_text(yaml.safe_dump(d, sort_keys=False, allow_unicode=True))


def number_links(page):
    """The <a> tag of every number link in the text, in the order of the page."""
    return re.findall(r'<a class="num"[^>]*>[^<]*</a>', page)


def row(page, rid):
    m = re.search(rf'<tr id="{re.escape(rid)}">.*?</tr>', page, re.S)
    assert m, rid
    return m.group(0)


def cell(page, cid):
    found = re.findall(rf'<td [^>]*id="{re.escape(cid)}"[^>]*>.*?</td>', page, re.S)
    assert len(found) == 1, (cid, found)                   # one cell, so that the page script finds it by its id
    return found[0]


# ------------------------------------------------------------------------------------------------ small parts

@pytest.mark.parametrize("text, shown", [
    ("2026-11-15T22:47:03", "15 Nov 2026, 22:47"),
    ("2026-11-15 22:47:03", "15 Nov 2026, 22:47"),
    ("2026-11-15T22:47", "15 Nov 2026, 22:47"),
    ("2026-11-15T22:47:03.123456", "15 Nov 2026, 22:47"),
    ("2026-11-15T22:47:03+01:00", "15 Nov 2026, 22:47"),   # the clock as written: no time zone is worked out
    ("2026-11-15T22:47:03Z", "15 Nov 2026, 22:47"),
    ("2026-11-16T03:51:21", "16 Nov 2026, 03:51"),
    ("2026-01-05T00:00:00", "5 Jan 2026, 00:00"),
    ("2026-11-15", "15 Nov 2026"),                         # a date alone
    ("2026-13-15", "2026-13-15"),                          # no such month: as it is
    ("last week", "last week"),                            # and so is anything that is not a time
    ("", ""),
])
def test_a_time_is_printed_to_the_minute(text, shown):
    assert RD.plain_time(text) == shown


@pytest.mark.parametrize("value, in_text, shown", [
    ("0.5412345", ["54%"], "0.541"),                       # another form in the text: one digit more
    ("0.5412345", ["54.1%"], "0.5412"),
    ("0.507153", ["0.507"], "0.507"),                      # the same number, shorter: that form
    ("0.507153", ["0.51", "0.507"], "0.507"),              # cited twice: the longer form
    ("1234.5678", ["1,235"], "1235"),
    ("12345.678", ["12 thousand"], "12346"),               # never rounded to the left of the point
    ("1.2345e-05", ["1.2e-05"], "1.23e-05"),
    ("0.5", ["50%"], "0.5"),                               # would not get shorter
    ("73316", ["73,316"], "73316"),                        # a whole number
    ("glomerulus", ["glomerulus"], "glomerulus"),          # not a number
    ("0", ["0%"], "0"),
    ("nan", ["n/a"], "nan"),
])
def test_a_cited_value_at_the_digits_the_text_uses(value, in_text, shown):
    assert RD.round_as_text(value, in_text) == shown


def test_the_page_script_finds_the_cell_by_its_id():
    js = (RD.ASSETS / "reading.js").read_text()
    assert "getElementById" in js and 'querySelector("#' not in js and "querySelector('#" not in js
    assert "fetch(" not in js and "http" not in js
    # sorting reads the full value: the page script takes `data-v` before the text of a cell
    assert 'td.getAttribute("data-v")' in (RD.ASSETS / "report.js").read_text()


# ------------------------------------------------------------------------------------------------ the page

def test_a_number_names_its_cell_and_what_made_its_table(tmp_path):
    fx = S.fixture_spec(tmp_path)
    page = page_of(fx, facts())
    links = number_links(page)
    assert len(links) == 7
    for a in links:
        # the link still goes to the row; the cell is named beside it and is on the page once
        row_id = re.search(r'href="#(row-[^"]+)"', a).group(1)
        cid = re.search(r'data-cell="([^"]+)"', a).group(1)
        assert cid in row(page, row_id) and cell(page, cid)
        assert re.search(r'; made by common/0[13]-(tiles|flow)">', a), a
    share = [a for a in links if "share of the red signal" in a]
    assert share and all(
        f'href="#row-{AUTO}-0" data-cell="{SHARE_CELL}" title="tile a, share of the red signal '
        f'({S.FLOW_TABLE}, row 1, column share); made by common/03-flow">0.507</a>' in a for a in share)
    assert 'column size); made by common/01-tiles">24</a>' in page


def test_the_hover_text_names_a_display_item_or_the_report_notebook(tmp_path):
    fx = S.fixture_spec(tmp_path)
    rep = facts()
    rep["figures"]["tiles"]["item"] = "01-panel"
    rep["table_files"][S.FLOW_TABLE]["notebook"] = "summary/notebooks/summary.ipynb"
    page = page_of(fx, rep)
    assert 'column size); made by Display item 01-panel">24</a>' in page
    assert 'column share); made by the Report notebook">0.507</a>' in page
    # nothing known about what made a table: the hover text ends as it did, and the cell is still named
    page = page_of(fx, {})
    assert f'data-cell="{SHARE_CELL}" title="tile a, share of the red signal ({S.FLOW_TABLE}, row 1, column share)">' in page
    assert "; made by" not in page


def test_a_cited_cell_is_marked_and_its_row_keeps_its_id(tmp_path):
    fx = S.fixture_spec(tmp_path)
    page = page_of(fx, facts())
    # the row is where it was, with the id the number links have always used
    assert row(page, f"row-{AUTO}-0").startswith(f'<tr id="row-{AUTO}-0"><td class="rn" data-v="1">1</td>')
    share = cell(page, SHARE_CELL)
    assert share == (f'<td class="n cited" id="{SHARE_CELL}" data-v="{FULL_SHARE}" '
                     f'title="full value {FULL_SHARE}; the text shows it as 0.507">0.507</td>')
    # a whole number is shown as the file has it; the form with a comma is not repeated beside it
    assert cell(page, "cell-tiles-0-2") == ('<td class="n cited" id="cell-tiles-0-2" data-v="73316" '
                                            'title="73316; the text shows it as 73,316">73316</td>')
    # a cell nobody cites is as before: no mark, no id
    other = row(page, f"row-{AUTO}-1")
    assert '<td class="n">0.492847</td>' in other and "cited" not in other and 'id="cell-' not in other
    assert page.count('class="n cited"') == 4               # size a, red a, red b, share a
    # the mark does not need scripts: it is a style of the page
    css = page.split("</style>", 1)[0]
    assert "table.data td.cited {" in css and "table.data td.hlc {" in css
    assert ("Click a number in the text to see the table row it comes from. A cell the text cites is underlined "
            "and rounded as in the text; hover over it for the full value.") in page


def test_the_full_value_is_on_hover_and_sorting_uses_it(tmp_path):
    fx = S.fixture_spec(tmp_path)
    rewrite(fx, lambda d: d["numbers"]["share_a"].update(format=".0%"))
    page = page_of(fx, facts())
    assert ">51%</a>" in page
    share = cell(page, SHARE_CELL)
    # three digits beside the two of the text, the form of the text beside it, the full value for hover and sort
    assert share == (f'<td class="n cited" id="{SHARE_CELL}" data-v="{FULL_SHARE}" '
                     f'title="full value {FULL_SHARE}; the text shows it as 51%">0.507 '
                     '<span class="astext">51%</span></td>')
    # every cited cell carries what the file holds as its sort value
    held = {"a": {"size": "24", "red_sum": "73316", "share": FULL_SHARE}, "b": {"red_sum": "71248"}}
    values = re.findall(r'<td class="n cited" id="[^"]*" data-v="([^"]*)"', page)
    assert sorted(values) == sorted([held["a"]["size"], held["a"]["red_sum"], held["b"]["red_sum"], FULL_SHARE])


def test_a_number_whose_column_the_table_does_not_show(tmp_path):
    fx = S.fixture_spec(tmp_path)
    rewrite(fx, lambda d: [it.update(columns=["tile", "size"]) for it in d["items"] if it["id"] == "tiles"])
    page = page_of(fx, facts())
    red = [a for a in number_links(page) if "red sum" in a]
    assert len(red) == 2
    for a in red:
        assert 'href="#row-tiles-' in a and "data-cell" not in a and "; made by common/01-tiles" in a
    assert 'id="cell-tiles-0-1"' in page and 'id="cell-tiles-0-2"' not in page


def test_times_are_plain_on_the_report_page(tmp_path):
    fx = S.fixture_spec(tmp_path)
    for rel in (S.TILES_RECORD, S.FLOW_RECORD, S.PANEL_RECORD):         # the time a Record says it was written
        rec = json.loads((fx.root / rel).read_text())
        rec["time"] = "2026-11-14T22:47:03"
        (fx.root / rel).write_text(json.dumps(rec, indent=2) + "\n")
    page = page_of(fx, facts())
    body = page.split("</style>", 1)[1]
    # when the page was built, and that it is a local file, is said once, under Provenance
    assert "<span>Built" not in body and "Local file; not published" not in body
    assert ("<tr><th>Built</th><td><code>15 Nov 2026, 12:00</code></td></tr><tr><th>This page</th><td><code>a local "
            "file; nothing was published</code></td></tr>") in body
    made = re.findall(r"<span>made ([^<]*)</span>", body)
    assert len(made) == 3 and set(made) == {"14 Nov 2026, 22:47"}, made  # under each of the three figures
    assert "<td>14 Nov 2026, 22:47</td></tr>" in body                    # and in the list of Records
    assert not re.search(r"\d{4}-\d\d-\d\dT\d\d:\d\d", re.sub(r"<script\b.*?</script>", "", body, flags=re.S))
    # the page of `report build` prints the same times as it always has
    old = page_of(fx)
    assert "<span>made 2026-11-14T22:47:03</span>" in old and "14 Nov 2026" not in old
    assert "<span>Local file; not published</span>" in old and "This page" not in old
    assert S.DATE == "2026-11-15" and "<span>Date 15 Nov 2026</span>" in body   # a date alone, the same way


def test_the_top_bar_wraps(tmp_path):
    fx = S.fixture_spec(tmp_path)
    css = page_of(fx, facts()).split("</style>", 1)[0]
    assert ".toc { flex-wrap: wrap; overflow-x: visible; }" in css
    assert ".topbar-in { flex-wrap: wrap;" in css


def test_places_stop_below_the_bar_as_high_as_it_is(tmp_path):
    """The height of the bar is measured on the page (reading.js sets --bar-now); without scripts it is taken as
    two rows. On a phone the bar wraps to several rows, so it scrolls away with the page instead of staying."""
    fx = S.fixture_spec(tmp_path)
    page = page_of(fx, facts())
    css = page.split("</style>", 1)[0]
    assert ":root { --bar: var(--bar-now, 4.4rem); }" in css and "--bar-h" not in css
    phone = css[css.index("@media (max-width: 700px) {\n  .topbar { position: static; }"):]
    assert ":root { --bar: 0px; }" in phone.split("}\n}", 1)[0] + "}"
    assert css.index(":root { --bar: var(--bar-now, 4.4rem); }") < css.index(":root { --bar: 0px; }")
    assert not hasattr(RD, "_shared_bar_height")
    assert "main [id] { scroll-margin-top: calc(var(--bar) + .6rem); }" in css
    assert "html { scroll-padding-top: 0; }" in css               # the fixed 64px is not added to it
    assert ".tbl-from { position: sticky; top: var(--bar);" in css
    assert "9.5rem" not in css
    assert 'style.setProperty("--bar-now", bar.offsetHeight + "px")' in page


def test_what_made_a_table_stays_with_the_table(tmp_path):
    """A number may land on row 64 of a table: the line with the title of the table and "made by" is a strip of
    its own, right above the rows, that the style keeps in view under the bar."""
    fx = S.fixture_spec(tmp_path)
    for rel in (TILES_PAGE, FLOW_PAGE):
        (fx.root / rel).parent.mkdir(parents=True, exist_ok=True)
        (fx.root / rel).write_text("<!doctype html><title>a page</title>\n")
    page = page_of(fx, facts())
    body = page.split("</style>", 1)[1]
    strips = re.findall(r'<div class="tbl-from">(.*?)</div><div class="tbl-wrap">', body, re.S)
    assert len(strips) == 2                                       # the listed table and the one the page adds
    assert strips[0].startswith('<span class="tbl-name">Table: The tiles table</span><span class="madeby">made by '
                                f"<code>{TILES_NB}</code>")
    assert f"made by <code>{FLOW_NB}</code>" in strips[1]
    assert f'data-copy="cartoagent notebook open {FLOW_NB}">copy the command that opens it</button>' in strips[1]
    assert body.count(f"made by <code>{TILES_NB}</code>") == 1      # said once for each table, not twice
    assert "made by <a " not in body and ".html#made-" not in body


def test_a_table_without_a_title_takes_the_heading_of_its_step(tmp_path):
    fx = S.fixture_spec(tmp_path)
    switch = facts()
    switch["table_files"][S.FLOW_TABLE]["heading"] = "Shares of `red` in each tile"
    body = page_of(fx, switch).split("</style>", 1)[1]
    assert (f'<details class="tbl" id="item-{AUTO}"><summary>Shares of red in each tile: flow.shares.tsv<span class="src">'
            f'{S.FLOW_TABLE}</span>') in body
    assert "under &ldquo;Shares of <code>red</code> in each tile&rdquo;" in body     # the heading, with its code
    # with no heading known the name of the file is the title, as before
    assert f'id="item-{AUTO}"><summary>flow.shares.tsv<span' in page_of(fx, facts())


@pytest.mark.parametrize("text, shown", [
    ("where `t12-f48` factor 31 sits", "where <code>t12-f48</code> factor 31 sits"),
    ("`a` and `b`", "<code>a</code> and <code>b</code>"),
    ("no marks, 2 * 3 * 4 and [x](y)", "no marks, 2 * 3 * 4 and [x](y)"),           # only code is marked
    ("`<script>alert(1)</script>`", "<code>&lt;script&gt;alert(1)&lt;/script&gt;</code>"),
    ('<img src=x onerror="y"> `ok`', "&lt;img src=x onerror=&quot;y&quot;&gt; <code>ok</code>"),
    ("one ` alone", "one ` alone"),
    ("</code><b>`x`", "&lt;/code&gt;&lt;b&gt;<code>x</code>"),
])
def test_code_in_a_plain_line_is_marked_after_the_line_is_made_safe(text, shown):
    assert RD.code_marks(text) == shown


def test_hostile_text_stays_escaped_where_code_is_marked(tmp_path):
    """A claim, a caption, the title of a notebook, a note and a check warning may hold `code`; whatever else
    they hold is shown as text."""
    fx = S.fixture_spec(tmp_path)
    bad = "<img src=x onerror=alert(1)>"

    def hostile(d):
        d["claims"][0]["statement"] = f"The `tile` is {bad} here."
        d["items"][1]["caption"] = f"A tile with `code` and {bad}."
    rewrite(fx, hostile)
    switch = facts()
    switch["notebooks"] = [{"path": TILES_NB, "title": f"01 Tiles: the `two` tiles {bad}", "command": "x"}]
    switch["notes"] = [f"run `cartoagent names approve` {bad}"]
    switch["checks"] = {"claims": {"c_size": {"checks": [
        {"date": "2026-11-16T03:51:21", "by": "agent", "note": f"read `tiles.tsv` again {bad}"}]}}}
    page = page_of(fx, switch)
    body = re.sub(r"<script\b.*?</script>", "", page.split("</style>", 1)[1], flags=re.S)
    assert "<img src=x" not in body and body.count("&lt;img src=x onerror=alert(1)&gt;") >= 5
    assert "The <code>tile</code> is &lt;img" in body                       # the claim
    assert "A tile with <code>code</code> and &lt;img" in body              # the caption
    assert ">01 Tiles</span>: the <code>two</code> tiles &lt;img" in body   # the notebook, by its short name
    assert "run <code>cartoagent names approve</code> &lt;img" in body      # the note
    assert "16 Nov 2026, 03:51, checked by the agent: read <code>tiles.tsv</code> again &lt;img" in body
    assert "`" not in re.sub(r"<pre.*?</pre>|data-[a-z]+=\"[^\"]*\"|title=\"[^\"]*\"", "", body, flags=re.S)


def test_check_warnings_are_one_line_for_each_kind(tmp_path):
    not_item = "item {}: common/x/results/{}.png is not a display item; make it one with `cartoagent figures add " \
               "<its source image>` so that it can be rebuilt without an agent"
    leans = 'note for the author: item {}: its caption begins "{}", which points to another figure; a figure ' \
            "can be opened alone, so say in the caption itself what it shows"
    lines = [not_item.format(f"f{i}", f"f{i}") for i in range(16)] \
        + [leans.format("f1", "As above"), leans.format("f2", "As the")] \
        + ["claim c_a: no cell of the Report notebook shows it", "something <b>else</b> with `code`",
           "number n1: the table common/a/results/t.tsv has no row 4",
           "number n2: the table common/b/results/u.tsv has no row 17"]
    html = RD._warnings(lines)
    assert html.startswith('<div class="warns" id="check-warnings"><p class="warns-head"><span class="badge warn">'
                           "22 check warnings</span> of 5 kinds</p>")
    kinds = re.findall(r'<details class="warn-kind"><summary>(.*?)</summary><ul>(.*?)</ul></details>', html, re.S)
    assert len(kinds) == 3 and "<details open" not in html                   # folded until asked for
    assert kinds[0][0].startswith("16 figures are not Display items.") and kinds[0][1].count("<li>") == 16
    assert "<li><code>f0</code>: <code>common/x/results/f0.png</code></li>" in kinds[0][1]
    assert html.count("is not a display item") == 0                          # the sentence is said once, plainly
    assert "its source image" not in html                                    # nothing the reader cannot fill in
    assert html.count("<code>cartoagent figures add</code> followed by the path of its file, as the list "
                      "gives it.") == 1
    assert RD.count_warnings(lines) == (22, 5)                               # the terminal counts with this
    assert kinds[1][0].startswith("2 captions begin with words that point to another figure.")
    assert "<li><code>f2</code>: begins &ldquo;As the&rdquo;</li>" in kinds[1][1]
    # lines that say the same about different things are one kind, with the lines themselves in the list
    assert kinds[2][0].startswith("2 numbers, each with this warning: the table \u2026 has no row \u2026")
    assert "<li>number n2: the table common/b/results/u.tsv has no row 17</li>" in kinds[2][1]
    # a line of its own is shown as it is, made safe, with its code marked
    assert '<p class="warn-one">claim c_a: no cell of the Report notebook shows it</p>' in html
    assert '<p class="warn-one">something &lt;b&gt;else&lt;/b&gt; with <code>code</code></p>' in html
    one = RD._warnings(["claim c_a: nothing shows it"])
    assert "1 check warning</span></p>" in one and "kinds" not in one and "<details" not in one


def test_the_report_page_lists_its_check_warnings_by_kind(tmp_path):
    fx = S.fixture_spec(tmp_path)
    body = page_of(fx, facts()).split("</style>", 1)[1]
    part = body[body.index('<div class="warns"'):body.index('<section id="claims">')]
    assert '<span class="badge warn">2 check warnings</span></p>' in part and " kinds" not in part
    assert "2 figures are not Display items." in part and part.count("<li>") == 2
    assert "<li><code>tile_a</code>: <code>common/01-tiles/results/tiles.a.png</code></li>" in part
    # the page of `report build` lists them as it always has
    old = page_of(fx)
    assert 'class="warns"' not in old and "<li>item tile_a: common/01-tiles/results/tiles.a.png is not" in old


def test_a_page_of_report_build_has_none_of_it(tmp_path):
    fx = S.fixture_spec(tmp_path)
    page = page_of(fx)
    assert f"Built {S.BUILT}" in page
    for text in ("data-cell", 'class="n cited"', "td.cited", 'id="cell-', "astext", "; made by", "hlc",
                 "flex-wrap: wrap; overflow-x: visible", "tbl-from", "warn-kind", "--bar-now", "fold-hint"):
        assert text not in page, text
    assert "Numbers in the claims link to their source row, which is highlighted." in page
    assert '<td class="n">0.507153</td>' in page


# ------------------------------------------------------------------------------------------------ in a browser

@pytest.mark.browser
def test_in_a_browser_the_bar_shows_every_entry_and_a_click_frames_the_cell(tmp_path):
    """The page opened from the disk in headless Chromium, 1440 px wide: every entry of the top bar can be seen;
    a click on a number highlights its row and frames its cell; a click on another number moves the frame."""
    pytest.importorskip("playwright")
    from helpers import lab
    fx = S.fixture_spec(tmp_path)
    for rel in ("index.html", "guide.html"):
        (fx.root / rel).write_text("<!doctype html><title>a page</title>\n")
    out = fx.summary / "report.html"
    out.write_text(page_of(fx, facts()), encoding="utf-8")
    with lab.browser() as b:
        page = b.new_context(viewport={"width": 1440, "height": 900}).new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(out.as_uri())
        seen = page.evaluate(
            "Array.prototype.map.call(document.querySelectorAll('nav.toc a'), function (a) {"
            " var r = a.getBoundingClientRect();"
            " return [a.textContent, r.width > 0 && r.left >= 0 && r.right <= window.innerWidth]; })")
        assert [t for t, _ in seen][0] == "Front page" and [t for t, _ in seen][-1] == "How to change something"
        assert len(seen) >= 8 and all(ok for _, ok in seen), seen
        assert page.evaluate("var n = document.querySelector('nav.toc'); n.scrollWidth <= n.clientWidth")
        page.click(f"a.num[data-cell='{SHARE_CELL}']")
        assert page.evaluate("document.getElementById(%r).className" % SHARE_CELL) == "n cited hlc"
        assert page.evaluate("document.getElementById(%r).className" % f"row-{AUTO}-0") == "hl"
        assert page.evaluate("document.getElementById(%r).closest('details').open" % SHARE_CELL)
        page.click("a.num[data-cell='cell-tiles-1-2']")
        assert page.evaluate("document.getElementById(%r).className" % SHARE_CELL) == "n cited"
        assert page.evaluate("document.getElementById('cell-tiles-1-2').className") == "n cited hlc"
        assert page.evaluate("document.querySelectorAll('td.hlc').length") == 1
        # the height of the bar is measured, and the line that says what made a table sticks right under it
        bar = page.evaluate("document.querySelector('.topbar').offsetHeight")
        assert page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--bar-now')") == f"{bar}px"
        assert page.evaluate("getComputedStyle(document.querySelector('.tbl-from')).position") == "sticky"
        assert page.evaluate("getComputedStyle(document.querySelector('.tbl-from')).top") == f"{bar}px"
        page.goto(out.as_uri() + "#item-tiles")
        page.wait_for_timeout(200)
        top = page.evaluate("document.getElementById('item-tiles').getBoundingClientRect().top")
        assert bar <= top <= bar + 16, (bar, top)                  # below the bar, and right below it
        # a number whose row is far down a long table (review: the strip covered the row of column names, so
        # the framed number had no column heading on screen): the names of the columns stay in view under
        # the strip, with the row and its framed cell below them
        for size in ({"width": 1280, "height": 800}, {"width": 900, "height": 700}):
            page.set_viewport_size(size)
            page.goto(out.as_uri())
            page.evaluate(
                "(function () { var cell = document.getElementById('cell-tiles-1-2'), tr = cell.closest('tr');"
                " for (var i = 0; i < 80; i++) { var c = tr.cloneNode(true); c.removeAttribute('id');"
                "  Array.prototype.forEach.call(c.querySelectorAll('[id]'), function (e) { e.removeAttribute('id'); });"
                "  tr.parentNode.insertBefore(c, tr); } })()")
            page.click("a.num[data-cell='cell-tiles-1-2']")
            page.wait_for_timeout(300)
            got = page.evaluate(
                "(function () { var cell = document.getElementById('cell-tiles-1-2'), tr = cell.closest('tr');"
                " var body = tr.closest('.tbl-body'); function r(e) { var b = e.getBoundingClientRect();"
                "  return [b.top, b.bottom]; }"
                " return {bar: r(document.querySelector('.topbar')), strip: r(body.querySelector('.tbl-from')),"
                "  head: r(tr.closest('table').querySelector('thead th')), row: r(tr), cell: cell.className,"
                "  h: window.innerHeight}; })()")
            assert got["cell"] == "n cited hlc"
            assert got["bar"][1] <= got["strip"][0] + 1, got                       # the strip under the bar
            assert got["strip"][1] <= got["head"][0] + 1, got                      # the column names under the strip
            assert got["head"][1] <= got["row"][0] + 1 and got["row"][1] <= got["h"], got   # and the row below them
        assert errors == []
