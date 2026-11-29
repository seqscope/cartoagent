"""The Report page and the other pages of its Runbook: the "made by" line of every figure, flow and table (plain
text: the notebook's path, the cell and the heading; never a link), the same line in the enlarged view, the top
bar (Front page, Prompt, Report), the line under the claims, the list of notebooks, and the rule for what the
page may link to.

The first part renders the page from facts written here (no kernel). The second part is a real
`cartoagent.report.export.run` on the fixture of tests/helpers/summary.py, with the pages of the Runbook written
by `cartoagent.pages.write.write_all`, so that every link is followed to a place that is there. As in
tests/test_report_export.py, only `cartoagent.report.changes.pending` is replaced. No network."""

import importlib
import json
import re
import sys
import types

import pytest

import cartoagent.report as R
from cartoagent import notebook as NBK
from cartoagent.report import shapes
from helpers import notebooks as NB
from helpers import summary as S
from test_report_draft_render import FLOW_NB, PANEL_NB, TILES_NB, allowed_target, local_links, page_of

RD = importlib.import_module("cartoagent.report.render")
PW = importlib.import_module("cartoagent.pages.write")

TILES_PAGE = "common/01-tiles/notebooks/01-tiles.html"
FLOW_PAGE = "common/03-flow/notebooks/03-flow.html"
PANEL_PAGE = "items/01-panel/notebooks/01-panel.html"
REPORT_PAGE = "summary/notebooks/summary.html"
AUTO = "src-common-03-flow-results-flow-shares-tsv"       # the table the page adds for the number share_a
F_NUMBER = {"kind": "number-changed", "what": "share_a", "was": "0.412", "now": "0.398",
            "message": "the number share_a was 0.412 when this finding was last checked and is 0.398 now"}


def card(page, iid):
    m = re.search(rf'<figure class="card[^"]*" id="item-{iid}".*?</figure>', page, re.S)
    assert m, iid
    return m.group(0)


def table(page, tid):
    # to the end of the table itself: a note inside it may have a folded list of its own
    m = re.search(rf'<details class="tbl" id="item-{tid}".*?</table></div></div></details>', page, re.S)
    assert m, tid
    return m.group(0)


def enlarged(page, iid):
    """What the enlarged view of a figure shows under it (the page keeps it as data for its script)."""
    m = re.search(r'<script type="application/json" id="report-data">(.*?)</script>', page, re.S)
    return json.loads(m.group(1))["items"][iid]["caption_html"]


def no_scripts(page):
    return re.sub(r"<script\b.*?</script>", "", page, flags=re.S)


def touch_pages(fx, *rels):
    for rel in rels:
        (fx.root / rel).parent.mkdir(parents=True, exist_ok=True)
        (fx.root / rel).write_text("<!doctype html><title>a page</title>\n")


# ------------------------------------------------------------------------------------------------ from facts

def maker(notebook, cell, _made, **more):
    return dict({"notebook": notebook, "cell": cell, "free_code": False}, **more)


def opens(notebook):
    """The control under a figure or a table: it copies the whole line that opens the notebook in JupyterLab,
    the same line the Front page prints (typed in the Runbook folder)."""
    return (f'<button type="button" class="copybtn" data-copy="cartoagent notebook open {notebook}">copy the '
            "command that opens it</button>")


def facts():
    return {
        "figures": {
            "panel": maker(PANEL_NB, 4, "made-results/panel.panel.png", item="01-panel", steps=5,
                           heading="Put the panel together"),
            "tile_a": maker(TILES_NB, 3, "made-results/tiles.a.png", title="01 Tiles: two small tiles",
                            heading="Draw the <two> tiles", steps=1),
            "flow": maker(FLOW_NB, None, "made-results/flow.sankey.json", title="03 Flow"),
            "tiles": maker(TILES_NB, 3, "made-results/tiles.tsv", title="01 Tiles: two small tiles",
                           rests_on=["names/toy.tsv"])},
        "table_files": {S.FLOW_TABLE: maker(FLOW_NB, 5, "made-results/flow.shares.tsv", title="03 Flow")},
        "notebooks": [{"path": TILES_NB, "title": "01 Tiles: two small tiles",
                       "command": f"cartoagent notebook run {TILES_NB}"},
                      {"path": FLOW_NB, "command": f"cartoagent notebook run {FLOW_NB} --runbook toy"}]}


def test_every_card_and_table_says_what_made_it_as_plain_text(tmp_path):
    fx = S.fixture_spec(tmp_path)
    touch_pages(fx, "index.html", "prompt.html", TILES_PAGE, FLOW_PAGE, PANEL_PAGE)
    page = page_of(fx, facts())

    tile = card(page, "tile_a")
    # the path of the notebook, the cell and the heading (made safe), and the copy control; never a link
    assert (f'<span class="madeby">made by <code>{TILES_NB}</code>, cell 3, under &ldquo;Draw the &lt;two&gt; '
            "tiles&rdquo;</span>") in tile
    assert opens(TILES_NB) in tile and "copy notebook path" not in page
    assert "Rebuilt by its notebook; not pixel-checked." in tile  # this Runbook has a Display item to tell it from
    assert "earlier step" not in tile                              # one step: nothing to add

    panel = card(page, "panel")
    assert f"made by <code>{PANEL_NB}</code>, cell 4, under &ldquo;Put the panel together&rdquo;" in panel
    assert "4 earlier steps of that notebook prepare what this figure is made from." in panel
    assert "last of" not in page
    assert "not pixel-checked" not in panel                        # a Display item is pixel-checked
    assert 'class="ditem verified"' in panel                       # and keeps its mark

    flow = card(page, "flow")
    assert f'<span class="madeby">made by <code>{FLOW_NB}</code></span>' in flow    # no cell, no heading known

    # the command is shown as what the step ran, with the sentence that says what to edit
    for one in (tile, panel, flow):
        assert "<summary>The command this step ran</summary>" in one and "How it was made" not in one
        assert "To change the figure, edit the step in its notebook; do not retype this line." in one
        assert "<a href" not in re.search(r'<div class="origin">.*?</div>', one, re.S).group(0)

    listed, added = table(page, "tiles"), table(page, AUTO)
    assert f"made by <code>{TILES_NB}</code>, cell 3" in listed
    # the Judgement files behind a table: how many and of which kinds on one line, the list folded
    assert ('<details class="madeby rests" id="reads-tiles"><summary>The step that made this table read 1 Judgement file (decided, '
            "not computed): 1 Names table. Running a notebook does not change it; to change it, ask the "
            'agent. <span class="fold-hint">Show the file</span></summary><ul><li><code>names/toy.tsv</code></li>'
            "</ul></details>") in listed
    # what made the table is in the line that stays in view while the table is on the screen, with its title
    assert listed.index('<div class="tbl-from"><span class="tbl-name">Table: The tiles table</span>'
                        '<span class="madeby">made by <code>') < listed.index('<div class="tbl-wrap">')
    strip = listed[listed.index('<div class="tbl-from">'):listed.index('<div class="tbl-wrap">')]
    assert '<a class="tbl-reads" href="#reads-tiles">reads 1 Judgement file</a>' in strip

    assert "not pixel-checked" not in listed
    # the table the page adds by itself for a number has its maker too
    assert "added automatically" in added
    assert f"made by <code>{FLOW_NB}</code>, cell 5" in added
    assert "Judgement file" not in added and opens(FLOW_NB) in added
    assert ".html#made-" not in page and "made by <a" not in page


def test_a_runbook_without_display_items_says_nothing_about_pixel_checks(tmp_path):
    """Where no figure is a Display item, "not pixel-checked" is true of every figure and tells none apart."""
    fx = S.fixture_spec(tmp_path)
    page = page_of(fx, dict(facts(), display_items=False))
    assert "pixel-checked" not in page and "made by <code>" in card(page, "tile_a")
    two = dict(facts())
    two["figures"] = dict(two["figures"], tile_a=dict(two["figures"]["tile_a"], steps=2))
    assert "One earlier step of that notebook prepares what this figure is made from." in card(page_of(fx, two),
                                                                                             "tile_a")


def test_the_enlarged_view_keeps_the_made_by_line(tmp_path):
    fx = S.fixture_spec(tmp_path)
    page = page_of(fx, facts())
    for iid, nb in (("tile_a", TILES_NB), ("panel", PANEL_NB), ("flow", FLOW_NB)):
        shown = enlarged(page, iid)
        assert f"made by <code>{nb}</code>" in shown, iid
        assert opens(nb).replace('"', "&quot;") in shown or opens(nb) in shown
        assert "The command this step ran." in shown
        # the same block as under the card
        block = re.search(r'<div class="origin">.*?</div>', card(page, iid), re.S).group(0)
        assert block in shown
    assert "4 earlier steps of that notebook" in enlarged(page, "panel")


def test_the_top_bar_names_the_three_pages_and_nothing_else_of_the_runbook(tmp_path):
    fx = S.fixture_spec(tmp_path)
    # no page of the Runbook is there: the bar has only the parts of this page
    page = page_of(fx, facts())
    bar = re.search(r'<nav class="toc".*?</nav>', page, re.S).group(0)
    assert "Front page" not in bar and "Prompt" not in bar and "rb-page" not in bar
    assert "To change them, ask the agent.</p>" in page
    # the Front page and the Prompt page are there (and old pages that are never linked again)
    touch_pages(fx, "index.html", "prompt.html", "guide.html", TILES_PAGE)
    page = page_of(fx, facts(), commands=False)
    hrefs = re.findall(r'<a(?: class="rb-page")? href="([^"]*)"(?: aria-current="page")?>([^<]*)</a>',
                       re.search(r'<nav class="toc".*?</nav>', page, re.S).group(0))
    assert hrefs[:3] == [("../index.html", "Front page"), ("../prompt.html", "Prompt"), ("#summary", "Report")]
    assert ("#gallery", "Figures") in hrefs and ("#summary", "Summary") in hrefs and ("#tables", "Tables") in hrefs
    words = [w for _, w in hrefs]
    # the part that lists the notebooks is reached from the bar (a place on this page, never a notebook file)
    assert ("#commands", "Notebooks") in hrefs
    assert "How to change something" not in words and "guide" not in page.lower()
    assert '<section id="gallery"><h2>Figures</h2>' in page
    assert '<section id="commands"><h2>Notebooks, in the order of a run</h2>' in page
    body = page.split("</style>", 1)[1]
    assert ">Display items<" not in body and "<h2>Commands</h2>" not in body and ">Gallery<" not in body
    assert ('<p class="note-local claims-kept">The wording and status of each claim are kept in '
            "<code>summary/report.yaml</code>. To change them, ask the agent.</p>") in page
    # the notebooks: each with the line that opens it, as the Front page prints it; never a link to the file or
    # to a page beside it, and no line that runs a notebook (those are on the Front page)
    cmd = page[page.index('<section id="commands">'):page.index('<section id="provenance">')]
    assert (f'<li><span class="nbname" title="{TILES_NB}">01 Tiles</span>: two small tiles<div class="runline">'
            f'<span class="copy"><code class="copyline">cartoagent notebook open {TILES_NB}</code>') in cmd
    assert (f'<li><span class="nbname" title="{FLOW_NB}">03-flow</span><div class="runline"><span class="copy">'
            f'<code class="copyline">cartoagent notebook open {FLOW_NB}</code>') in cmd
    assert re.findall(r'href="([^"]*)"', cmd) == []
    assert "notebook run" not in cmd and "--runbook" not in cmd
    assert "type its line in a terminal, in the Runbook folder (the folder that holds index.html)" in cmd


def test_the_page_reads_without_scripts_and_the_places_on_it_are_as_before(tmp_path):
    fx = S.fixture_spec(tmp_path)
    touch_pages(fx, "index.html", "prompt.html")
    page = page_of(fx, facts())
    still = no_scripts(page)
    assert still.count("made by <code>") == 5                       # three cards and two tables
    assert "Front page</a>" in still and "Prompt</a>" in still
    assert "Notebooks, in the order of a run" in still and "claims-kept" in still
    # the copy control shows only when scripts run; the line it copies is printed beside it either way
    css = page.split("</style>", 1)[0]
    assert ".copybtn { display: none;" in css and ".can-copy .copybtn { display: inline-block; }" in css
    assert 'classList.add("can-copy")' in page and "can-copy" not in no_scripts(page).split("</style>", 1)[1]
    assert "select the line and copy it by hand" in page
    assert still.count('class="copyline"') == 2                     # the two run lines
    # the places other pages and the page's own links point at
    old = page_of(fx)
    ids = r' id="((?:item|claim|row|tbl|img)-[^"]*|summary|claims|gallery|tables|questions|changes|commands|provenance)"'
    assert re.findall(ids, page) == re.findall(ids, old)
    for place in ("item-panel", "item-tile_a", "item-flow", "item-tiles", f"item-{AUTO}", "claim-c_size",
                  "claim-c_red", "claim-c_names", "row-tiles-0", f"row-{AUTO}-0"):
        assert f' id="{place}"' in page, place
    # nothing of this computer, and nothing fetched by the added script
    assert str(tmp_path) not in page and "/Users/" not in page and "/private/" not in page


# ------------------------------------------------------------------------------------------------ a real export

@pytest.fixture
def stub(monkeypatch):
    """`changes.pending` replaced: it gives the findings in `stub.claims` (id: [finding])."""
    box = types.SimpleNamespace(claims={})

    def pending(root, collected, claims, checks, status):
        out = {"claims": {c["id"]: [] for c in claims["claims"]}, "report": []}
        out["claims"][shapes.LEAD_ID] = []
        for cid, fs in box.claims.items():
            out["claims"][cid] = list(fs)
        return out

    fake = types.ModuleType("cartoagent.report.changes")
    fake.pending = pending
    monkeypatch.setitem(sys.modules, "cartoagent.report.changes", fake)
    monkeypatch.setattr(R, "changes", fake, raising=False)
    return box


@pytest.fixture
def fx(tmp_path, monkeypatch, stub):
    """The Runbook on the Report route. The flow step also read the Names table, so that the table of shares
    rests on a Judgement file."""
    pytest.importorskip("nbclient")
    pytest.importorskip("ipykernel")
    monkeypatch.chdir(tmp_path)
    for name in (NBK.ENV_CLEAN_RUN, NBK.ENV_NOTEBOOK, shapes.ENV_COLLECT, "JPY_SESSION_NAME", "CARTOAGENT_RUNBOOK"):
        monkeypatch.delenv(name, raising=False)
    fx = S.fixture_summary(tmp_path)
    NB.write_runfile(fx.flow_nb, [{"cell": S.FLOW_STEP, "command": "python scripts/flow.py", "record": S.FLOW_RECORD,
                                   "reads": [S.FLOW_SCRIPT, NB.TILE_TABLE, S.NAMES], "needs": [NB.TILE_TABLE],
                                   "writes": [S.FLOW_TABLE, S.FLOW_JSON, S.FLOW_PNG]}], clean=True, root=fx.root)
    return fx


def export(fx):
    from cartoagent.report import export as E
    return E.run(fx.root, progress=lambda line: None)


def write_pages(fx):
    """The other pages of the Runbook, as cartoagent writes them (the Front page and the Prompt page)."""
    res = PW.write_all(fx.root)
    assert res["problems"] == []
    return res["written"]


def followed(fx, page_file, page):
    """Every local link of the page as (address, file it names from the Runbook folder, place in that file)."""
    out = []
    for u in local_links(page):
        path, _, place = u.partition("#")
        target = (page_file.parent / path).resolve()
        out.append((u, target.relative_to(fx.root.resolve()).as_posix(), place))
    return out


def test_an_export_names_the_step_of_every_figure_and_table_and_links_only_pages(fx):
    first = export(fx)
    assert first["is_draft"] is False and first["errors"] == []
    report = shapes.files(fx.root)["html"]
    before = report.read_text(encoding="utf-8")
    assert before.count("made by <code>") >= 5 and "made by <a" not in before

    wrote = write_pages(fx)
    assert {"index.html", "prompt.html"} <= set(wrote)
    again = export(fx)
    assert again["is_draft"] is False and again["errors"] == []
    page = report.read_text(encoding="utf-8")

    # all figure cards, the enlarged view of each, and all tables: the notebook, its cell and the heading
    for iid, nb in (("panel", PANEL_NB), ("tile_a", TILES_NB), ("flow", FLOW_NB)):
        assert re.search(rf"made by <code>{re.escape(nb)}</code>, cell \d+", card(page, iid)), iid
        assert f"made by <code>{nb}</code>" in enlarged(page, iid), iid
    assert re.search(rf"made by <code>{re.escape(TILES_NB)}</code>, cell \d+", table(page, "tiles"))
    added = table(page, AUTO)
    assert f"made by <code>{FLOW_NB}</code>" in added
    assert "The step that made this table read 1 Judgement file (decided, not computed): 1 Names table." in added
    assert f"<li><code>{S.NAMES}</code></li>" in added
    n_tables = len(re.findall(r'<details class="tbl" id="item-', page))
    n_cards = len(re.findall(r'<figure class="card', page))
    assert (n_cards, n_tables) == (3, 2)
    assert no_scripts(page).count("made by <code>") == n_cards + n_tables

    # every link is one the rule allows, names a file that is there, and a place that is on that file
    links = followed(fx, report, page)
    pages = set()
    for u, target, place in links:
        assert allowed_target(tuple(target.split("/"))), u
        assert (fx.root / target).is_file(), u
        if target.endswith(".html") and place:
            assert f'id="{place}"' in (fx.root / target).read_text(encoding="utf-8"), u
        if target.endswith(".html"):
            pages.add(target)
    assert pages == {"index.html", "prompt.html"}
    assert ".ipynb\"" not in " ".join(f'{u}"' for u, _, _ in links)

    # the notebooks in the order of a run, each with the line that opens it and no link
    cmd = page[page.index('<section id="commands">'):page.index('<section id="provenance">')]
    assert re.findall(r'href="([^"]*)"', cmd) == []
    assert len(re.findall(r'<code class="copyline">cartoagent notebook open [^<]+\.ipynb</code>', cmd)) == 5
    assert "--runbook" not in cmd
    # the button under a figure copies that same whole line, and it opens the notebook from the Runbook folder
    line = f"cartoagent notebook open {TILES_NB}"
    assert f'data-copy="{line}">copy the command that opens it</button>' in card(page, "tile_a")
    assert f'<code class="copyline">{line}</code>' in cmd
    assert f'<code class="copyline">{line}</code>' in (fx.root / "index.html").read_text(encoding="utf-8")
    assert "<code>summary/claims.yaml</code>" in page
    assert str(fx.root) not in page and str(fx.root.resolve()) not in page

    # the same bytes on a second export with the same pages, apart from the time the page was built
    third = export(fx)
    assert third["is_draft"] is False

    def steady(text):
        text = re.sub(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", "TIME", text)
        return re.sub(r"\d{1,2} [A-Z][a-z]{2} \d{4}, \d{2}:\d{2}", "TIME", text)   # the plain time of render.plain_time
    assert steady(report.read_text(encoding="utf-8")) == steady(page)


def test_the_draft_page_has_the_same_links(fx, stub):
    export(fx)
    write_pages(fx)
    export(fx)
    report = shapes.files(fx.root)["html"]
    kept = report.read_text(encoding="utf-8")
    stub.claims = {"c_red": [F_NUMBER]}
    res = export(fx)
    assert res["is_draft"] is True
    draft_file = shapes.files(fx.root)["draft"]
    draft = draft_file.read_text(encoding="utf-8")
    assert "DRAFT" in draft and draft.count('class="draft-banner"') == 2
    assert draft_file.parent == report.parent                      # so the same addresses hold
    assert local_links(draft) == local_links(kept)
    assert re.findall(r'<div class="origin">.*?</div>', draft, re.S) == re.findall(r'<div class="origin">.*?</div>', kept, re.S)
    for u, target, place in followed(fx, draft_file, draft):
        assert (fx.root / target).is_file(), u
