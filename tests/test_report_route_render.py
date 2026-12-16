"""cartoagent.report.render on the Report route: the one switch `ctx_info["report"]` (which notebook made a
figure, the notebook list, Free cell code, the notes, which pages of the Runbook the page may link to). Without
the switch the page is the saved page of `report build`, byte for byte. The page has no Draft banner, no mark on
a claim and no "checked" line (ADR 0024). The "made by" lines and their links are in test_report_links.py."""

import importlib
import re

from cartoagent import report as R

# the package gives the name `render` to the function, so the module is fetched by its full name
RD = importlib.import_module("cartoagent.report.render")
from cartoagent.report.spec import Problems, TableCache, check_spec, load_spec
from helpers import notebooks as NB
from helpers import summary as S

TILES_NB = "common/01-tiles/notebooks/01-tiles.ipynb"
FLOW_NB = "common/03-flow/notebooks/03-flow.ipynb"
PANEL_NB = "items/01-panel/notebooks/01-panel.ipynb"

def page_of(fx, report=None, commands=True):
    """The page of fx.spec, rendered as `cartoagent.report.build` does it (first round, fixed build time), with
    `report` as the switch. Nothing is written."""
    pr = Problems()
    spec = load_spec(fx.spec, problems=pr)
    if not commands:
        spec.commands = []
    tables = TableCache()
    numbers = check_spec(spec, pr, tables)
    assert pr.errors == []
    from cartoagent.report import history as H
    out = fx.summary / "report.html"
    snap = H.snapshot(spec, numbers, 0, spec.date)
    rnd = H.choose_round(spec.round, snap, [])
    snap["round"] = rnd
    info = {"out": out, "tables": tables, "warnings": [], "diff": None, "history": [snap], "history_enabled": True,
            "history_dir": R.default_history_dir(out), "round": rnd, "date": spec.date, "built": S.BUILT,
            "max_px": 2000, "max_image_bytes": 2_500_000, "cdn": True, "build_cmd": S.BUILD_CMD,
            "version": S.VERSION, "git_commit": None,
            "check_warnings": list(pr.warnings), "log": False}
    if report is not None:
        info["report"] = report
    first, img_bytes = RD.render(spec, numbers, dict(info))
    info.update(n_images=first.count('id="img-'), img_mb=img_bytes / 1e6)
    return RD.render(spec, numbers, info)[0]


def article(page, cid):
    m = re.search(rf'<article class="claim" id="claim-{cid}".*?</article>', page, re.S)
    assert m, cid
    return m.group(0)


def local_links(page):
    """Every href and src of the page that is a file path (not an anchor, a web address or embedded data)."""
    found = re.findall(r'(?:href|src)="([^"]*)"', page)
    return sorted({u for u in found if u and not re.match(r"^(#|https?://|data:|mailto:)", u)})


# ------------------------------------------------------------------------------------------------ no switch

def test_without_the_switch_the_page_is_the_saved_page(tmp_path):
    saved = S.SAVED_PAGE.read_bytes()
    fx = S.fixture_spec(tmp_path)
    assert S.build_old_route(fx)["out"].read_bytes() == saved
    # the way this file renders is the way `report build` renders
    assert page_of(fx).encode("utf-8") == saved
    for text in (b"madeby", b"nblist"):
        assert text not in saved


def test_the_styles_of_the_report_route_are_a_file_of_their_own():
    css = (RD.ASSETS / "report.css").read_text()
    extra = (RD.ASSETS / "export.css").read_text()
    for name in (".madeby", ".nblist", ".origin", ".copybtn", ".copyline", ".warns"):
        assert name in extra and name + " " not in css
    # a figure or table opened by its address is framed and stops below the bar; in the enlarged view a path
    # is light on the dark ground of that view
    assert ".card:target, details.tbl:target { outline:" in extra and "scroll-margin-top" in extra
    assert "scroll-margin-top: 9.5rem" not in extra          # the height of the bar is not a fixed number
    assert ".ov-cap code, .ov-cap .copyline { background: #2a2a2a; color: #eee;" in extra
    # the copy controls are a script file of their own too, and load nothing
    assert "copybtn" not in (RD.ASSETS / "report.js").read_text()
    links_js = (RD.ASSETS / "links.js").read_text()
    assert "fetch(" not in links_js and "http" not in links_js and "querySelector(\"#" not in links_js


def test_no_page_has_a_draft_banner_a_draft_mark_or_a_checked_line(tmp_path):
    """ADR 0024: the page of `report export` is always the Report. Nothing of the Draft report is left in the
    styles, the scripts or the page, whatever an old caller still passes in the switch."""
    for name in ("report.css", "export.css", "tokens.css", "report.js", "links.js", "reading.js"):
        text = (RD.ASSETS / name).read_text()
        assert "draft-" not in text and "newer-results" not in text and ".checked {" not in text, name
    assert not (RD.ASSETS / "draft.css").exists()
    fx = S.fixture_spec(tmp_path)
    old = {"draft": True, "checks": {"claims": {"c_size": {"checks": [{"by": "agent", "note": "read again"}]}}},
           "pending": {"claims": {"c_size": [{"kind": "number-changed", "what": "share_a", "message": "moved"}]},
                       "report": []}}
    page = page_of(fx, old)
    body = page.split("</style>", 1)[1]
    for text in ("DRAFT", "draft", "Not checked yet", "checked by", "Do not quote", "Newer results",
                 "cartoagent report notice"):
        assert text not in body, text
    assert "<title>DRAFT" not in page and 'data-draft' not in page
    assert article(page, "c_size").count("</details></article>") == 1      # the claim ends with its fold


# ------------------------------------------------------------------------------------------------ the Report route

def test_figures_say_which_notebook_made_them_as_plain_text(tmp_path):
    fx = S.fixture_spec(tmp_path)
    rep = {"figures": {"panel": {"notebook": PANEL_NB, "free_code": False},
                       "flow": {"notebook": FLOW_NB, "free_code": True},
                       "tiles": {"notebook": TILES_NB},
                       "tile_a": {"notebook": None, "free_code": False}}}
    page = page_of(fx, rep)

    def card(iid):
        m = re.search(rf'<figure class="card[^"]*" id="item-{iid}".*?</figure>', page, re.S)
        return m.group(0)
    assert f'<span class="madeby">made by <code>{PANEL_NB}</code></span>' in card("panel")
    assert "not a cartoagent command" not in card("panel")
    assert f"made by <code>{FLOW_NB}</code>" in card("flow")
    assert '<span class="madeby free">made by code that is not a cartoagent command</span>' in card("flow")
    assert "madeby" not in card("tile_a")
    table = re.search(r'<details class="tbl" id="item-tiles".*?</table></div></div></details>', page,
                      re.S).group(0)
    assert f"made by <code>{TILES_NB}</code>" in table
    for nb in (PANEL_NB, FLOW_NB, TILES_NB):
        assert nb not in " ".join(local_links(page))


def test_commands_list_the_notebooks_and_free_cell_code(tmp_path):
    fx = S.fixture_spec(tmp_path)
    notebooks = [
        {"path": TILES_NB, "title": "the tiles", "command": f"cartoagent notebook run {TILES_NB}"},
        {"path": FLOW_NB, "command": f"cartoagent notebook run {FLOW_NB}",
         "free_code": [{"cell": 4, "code": "x = 1 < 2\nopen('extra.tsv', 'w')"}, "print('by hand')"],
         "free_files": ["common/03-flow/results/extra.tsv"]}]
    page = page_of(fx, {"notebooks": notebooks}, commands=False)
    cmd = page[page.index('<section id="commands">'):page.index('<section id="provenance">')]
    assert "No command files listed in the spec." not in page
    assert cmd.index(TILES_NB) < cmd.index(FLOW_NB)
    # the short name first, with the path on hover; under it the whole line that opens the notebook in
    # JupyterLab, with its copy control (the reader does not put the command together from a sentence)
    line = f"cartoagent notebook open {TILES_NB}"
    assert (f'<li><span class="nbname" title="{TILES_NB}">the tiles</span><div class="runline"><span class="copy">'
            f'<code class="copyline">{line}</code><button type="button" class="copybtn" data-copy="{line}">copy'
            '</button>') in cmd
    assert f'<li><span class="nbname" title="{FLOW_NB}">03-flow</span><div class="runline">' in cmd
    assert f'<code class="copyline">cartoagent notebook open {FLOW_NB}</code>' in cmd
    assert "notebook run" not in cmd and "--runbook" not in cmd and "copy notebook path" not in cmd
    assert "followed by its path" not in cmd
    assert ("To read or change a notebook, open it in JupyterLab: type its line in a terminal, in the Runbook "
            "folder (the folder that holds index.html), or ask the agent to open it.") in cmd
    assert "<a " not in cmd                                                 # no link to a notebook or its page
    assert "<h2>Notebooks, in the order of a run</h2>" in cmd
    assert "Code in this notebook that is not a cartoagent command (not tested): 2 cells; it made 1 file<" in cmd
    assert "(s)" not in cmd
    assert cmd.count("not a cartoagent command (not tested)") == 1          # the tiles notebook has none
    assert "x = 1 &lt; 2" in cmd and "cell 4" in cmd and "print(&#x27;by hand&#x27;)" in cmd
    assert "<li><code>common/03-flow/results/extra.tsv</code></li>" in cmd
    assert "href" not in cmd
    # with command files in the spec as well, they follow the notebooks
    both = page_of(fx, {"notebooks": notebooks})
    cmd = both[both.index('<section id="commands">'):both.index('<section id="provenance">')]
    assert cmd.index(FLOW_NB) < cmd.index("README.md")
    # no notebooks given on this route: still not the old sentence
    none = page_of(fx, {"notebooks": []}, commands=False)
    assert "No command files listed in the spec." not in none and "No notebooks listed." in none
    # the old route keeps its sentence
    assert "No command files listed in the spec." in page_of(fx, commands=False)


def test_notes_are_plain_lines_under_the_summary(tmp_path):
    fx = S.fixture_spec(tmp_path)
    page = page_of(fx, {"notes": ["a newer tool version <0.2> wrote some Records"]})
    summary = page[page.index('<section id="summary">'):page.index('<section id="claims">')]
    assert '<span class="badge">1 note</span>' in summary
    assert "a newer tool version &lt;0.2&gt; wrote some Records" in summary
    two = page_of(fx, {"notes": ["one", "two"]})
    assert '<span class="badge">2 notes</span>' in two and "note(s)" not in two


def allowed_target(parts):
    """The rule for a local link of the Report page, on the parts of its target's path from the Runbook folder:
    the page's own folder summary/, a result of a notebook, and the Front page and the Prompt page at the top.
    Never a notebook file and never a page beside a notebook."""
    if parts[-1].endswith(".ipynb"):
        return False
    if parts[0] == "summary":
        return True
    if parts in (("index.html",), ("prompt.html",)):
        return True
    return parts[0] in ("common", "items") and len(parts) > 3 and parts[2] == "results"


def test_the_switch_links_only_to_the_pages_of_the_runbook(tmp_path):
    """The rule: a local link stays in the page's folder, goes to a result of a notebook of the same Runbook, or
    goes to a page of the Runbook that is there (the Front page, the Prompt page). A notebook file, and a page
    beside a notebook, is never a link: "made by" names the notebook as plain text. Everything else the switch
    adds (Free cell code and its files, a page that is not there) is plain text."""
    fx = S.fixture_spec(tmp_path)
    plain = local_links(page_of(fx))
    page_nb = "common/03-flow/notebooks/03-flow.html"
    rep = {"notes": ["see ../README.md"],
           "figures": {"panel": {"notebook": PANEL_NB, "page": "items/01-panel/notebooks/01-panel.html"},
                       "flow": {"notebook": FLOW_NB, "free_code": True, "page": page_nb,
                                "anchor": "made-results/flow.sankey.json"},
                       "tiles": {"notebook": TILES_NB, "page": "common/01-tiles/notebooks/01-tiles.html"},
                       # facts that name something other than a page of the Runbook are never made a link
                       "tile_a": {"notebook": TILES_NB, "page": TILES_NB}},
           "notebooks": [{"path": FLOW_NB, "command": f"cartoagent notebook run {FLOW_NB}",
                          "free_code": ["open('../../README.md')"], "free_files": ["README.md"]}]}
    # no page of the Runbook is there: nothing is added, the notebooks are plain paths
    page = page_of(fx, rep)
    assert local_links(page) == plain
    assert f"made by <code>{FLOW_NB}</code>" in page and "rb-page" not in page.split("</style>", 1)[1]
    # the pages are there: the Front page and the Prompt page are linked; a page beside a notebook (of an
    # earlier version) and the guide never are
    for rel in ("index.html", "prompt.html", "guide.html", page_nb):
        (fx.root / rel).write_text("<!doctype html><title>a page</title>\n")
    page = page_of(fx, rep)
    added = sorted(set(local_links(page)) - set(plain))
    assert added == ["../index.html", "../prompt.html"]
    bar = page[page.index('<nav class="toc"'):page.index("</nav>")]
    assert re.findall(r'class="rb-page" href="([^"]+)"[^>]*>([^<]+)<', bar) == [
        ("../index.html", "Front page"), ("../prompt.html", "Prompt"), ("#summary", "Report")]
    assert '<a href="#commands">Notebooks</a>' in bar and "How to change something" not in bar
    assert f"made by <code>{PANEL_NB}</code>" in page and f"made by <code>{FLOW_NB}</code>" in page
    # a page the caller will write in the same run is linked as if it were there
    (fx.root / "index.html").unlink()
    rep["pages"] = ["index.html"]
    page = page_of(fx, rep)
    assert "../index.html" in local_links(page)
    for u in local_links(page):
        target = (fx.summary / u.split("#")[0]).resolve()
        assert allowed_target(target.relative_to(fx.root).parts), u
        assert ".ipynb" not in u
    assert str(tmp_path) not in page and "/Users/" not in page
    # the page of `report build` links to none of them, with the pages there or not
    assert local_links(page_of(fx)) == plain


# ------------------------------------------------------------------------------------------------ the fixture

def test_the_fixture_notebooks_are_where_this_file_says(tmp_path):
    fx = S.fixture_spec(tmp_path)
    rels = [fx.rel(p) for p in fx.notebooks]
    for nb in (TILES_NB, FLOW_NB, PANEL_NB):
        assert nb in rels
    assert (fx.root / NB.TILE_TABLE).is_file()


def test_the_context_block_gives_the_full_address_of_each_dataset(tmp_path):
    """The rows come from runbook.yaml when the page is written: they are in no spec and no round, so a Report
    written before is not out of date for them."""
    from types import SimpleNamespace
    render = RD
    address = "s3://bucket/data/batch=2026_05/collection/xenium-human-kidney-20260615/catalog.yaml"
    (tmp_path / "runbook.yaml").write_text(
        "name: toy\ndatasets:\n"
        f"  kidney:\n    ref: {address}\n    samples:\n      s1: {{region: cortex, basis: user}}\n"
        "  brain: some-dataset-id-20260101\n  mine:\n    local: ../../data/secret-run\n")
    spec = SimpleNamespace(base=tmp_path, context={"Models": "two"})
    rows = render._dataset_rows(spec)
    assert (f'<tr><th>Dataset kidney</th><td><code style="overflow-wrap:anywhere">{address}</code>; Sample: s1'
            "</td></tr>") in rows
    assert ("<tr><th>Dataset brain</th><td>CartoStore id <code>some-dataset-id-20260101</code> (runbook.yaml gives "
            "this id and no address)</td></tr>") in rows
    assert ("<tr><th>Dataset mine</th><td>a folder on the computer where the analysis was run (runbook.yaml names "
            "no public copy)</td></tr>") in rows and "secret-run" not in rows
    # an address the words of claims.yaml already give is not said twice
    spec.context = {"Dataset": f"kidney, `{address}`"}
    assert "Dataset kidney" not in render._dataset_rows(spec) and "Dataset brain" in render._dataset_rows(spec)
    # no runbook.yaml, or no Dataset in it: no row
    assert render._dataset_rows(SimpleNamespace(base=tmp_path / "none", context={})) == ""


def test_the_report_page_shows_the_address_and_the_spec_does_not_hold_it(tmp_path):
    fx = S.fixture_spec(tmp_path)
    address = "https://example.org/data/toy/catalog.yaml"
    meta = fx.root / "runbook.yaml"
    text = meta.read_text()
    assert "datasets: {}\n" in text
    meta.write_text(text.replace("datasets: {}\n", f"datasets:\n  toy: {address}\n"))
    row = f'<tr><th>Dataset toy</th><td><code style="overflow-wrap:anywhere">{address}</code></td></tr>'
    # the page of the Report route has the row, first in the block under the Summary
    assert f'<table class="ctx">{row}' in page_of(fx, {})
    # the page `report build` has always written does not change
    assert "Dataset toy" not in page_of(fx)
    # and the spec the round is stored from does not hold the address
    assert address not in str(load_spec(fx.spec, problems=Problems()).context)
