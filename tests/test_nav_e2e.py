"""The whole trail of a reader, as one test, with real commands and real runs.

A new Runbook is made with `runbook new`, two notebooks and the Report notebook with `notebook new`; the cells
are filled in as the agent would fill them; then `notebook run --all`, `report export` (a Draft report, since no
Claim was read yet), `report recheck`, `report export` (the Report). Then a change by hand, with the lines the
Front page prints: a value is edited, `notebook run --cells`, `notebook run --all`, `report export` (a Draft
report), `report recheck`, `report export` (the Report).

After every command `walk` follows what a reader can click:

    - the pages are current (what `runbook index --check` compares);
    - every link and picture of the Front page, the Prompt page and the Report (or the Draft report) names a
      file that is there, and a place that is on that file;
    - every page is reached from the Front page by clicks alone, and every page leads back to the Front page
      and the Prompt page;
    - no page links to an .ipynb file, and no page of cartoagent holds a path of this computer;
    - what the notebooks store (notes and cell outputs) never links to an .html page, never adds a heading part
      to an .ipynb link, and links only to files that are there; the Report notebook's first cell links to
      every other notebook.

`build_trail` and `walk` are used again by tests/test_nav_browser.py, where the same links are clicked in a
browser. No network. The runs start a session, so this test needs the `notebook` extra.
"""
import json
import re
import shlex
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote

import pytest
import yaml

from cartoagent import notebook as NBK
from cartoagent import pages as P
from cartoagent.notebook import write as nb_write
from cartoagent.pages import write as pages_write
from helpers import notebooks as NB
from helpers import summary as S

NAME = "trail"
TILES_NB = "common/01-tiles/notebooks/01-tiles.ipynb"
FLOW_NB = "common/02-flow/notebooks/02-flow.ipynb"
REPORT_NB = "summary/notebooks/summary.ipynb"
TILES_PAGE = TILES_NB[:-len(".ipynb")] + ".html"   # a page of an earlier version: never written, never linked
REPORT = "summary/results/report.html"
DRAFT = "summary/results/report.draft.html"
TILE_A = "common/01-tiles/results/tiles.a.png"
TILES_STEP = 3                              # the cell of the tiles notebook that draws the tiles
HEADING = "Draw the two tiles"              # the heading above it
AUTO = "src-common-02-flow-results-flow-shares-tsv"     # the table the Report adds for the number share_a
OLD_SUM, NEW_SUM = "73,316", "74,880"       # the red sum of tile a with SEED = 1 and with SEED = 2, as printed
WEB = re.compile(r"^(https?:|data:|mailto:|javascript:)", re.I)

TILES_CELLS = [
    'from cartoagent.nb import notebook\n\nnb = notebook(\n    needs=[],\n    makes=[\n'
    '        "results/tiles.a.png",\n        "results/tiles.b.png",\n        "results/tiles.tsv",\n    ],\n)',
    ("md", f"## {HEADING}\n\n`SEED` chooses the colours and `SIZE` is the side of a tile in pixels."),
    'SEED = 1\nSIZE = 24\nnb.script("scripts/tiles.py", seed=SEED, size=SIZE, out="results/tiles")',
    ("md", "## The table of the tiles"),
    'nb.table("results/tiles.tsv")',
]
FLOW_CELLS = [
    'from cartoagent.nb import notebook\n\nnb = notebook(\n    needs=["../01-tiles/results/tiles.tsv"],\n'
    '    makes=[\n        "results/flow.shares.tsv",\n        "results/flow.sankey.json",\n'
    '        "results/flow.sankey.png",\n    ],\n)',
    ("md", "## Share of the red signal"),
    'nb.script("scripts/flow.py", table="../01-tiles/results/tiles.tsv", out="results/flow")',
]
REPORT_CELLS = [
    'from cartoagent.nb import notebook\n\nnb = notebook(\n    needs=[\n        "claims.yaml",\n'
    '        "../common/01-tiles/results/*",\n        "../common/02-flow/results/*",\n    ],\n    makes=[],\n)',
    'TILES = "../common/01-tiles/results/tiles.tsv"\nSHARES = "../common/02-flow/results/flow.shares.tsv"',
    'nb.number("size_a", TILES, row={"tile": "a"}, col="size", label="tile a, side in pixels")\n'
    'nb.number("red_a", TILES, row={"tile": "a"}, col="red_sum", label="tile a, red sum")',
    'nb.number("share_a", SHARES, row={"tile": "a"}, col="share", format=".3f", '
    'label="tile a, share of the red signal")',
    'nb.figure("tile_a", "../common/01-tiles/results/tiles.a.png")',
    'nb.sankey("flow", "../common/02-flow/results/flow.sankey.json", '
    'image="../common/02-flow/results/flow.sankey.png")',
    'nb.data_table("tiles", TILES, columns=["tile", "size", "red_sum"], max_rows=50)',
    'nb.claim("c_size")',
    'nb.claim("c_red")',
    "nb.lead()",
]
CLAIMS = {
    "title": "trail: findings", "round": 1,
    "lead": "Tile a carries {{num:share_a}} of the red signal of the two tiles. {{item:tile_a}}\n",
    "claims": [
        {"id": "c_size", "title": "The two tiles have the same size", "status": "supported",
         "statement": "Tile a is {{num:size_a}} pixels wide, as tile b is. {{item:tile_a}}",
         "evidence": [{"item": "tile_a", "note": "tile a"}, {"number": "size_a"}]},
        {"id": "c_red", "title": "Tile a carries about half of the red signal", "status": "partial",
         "statement": "Its share is {{num:share_a}} (red sum {{num:red_a}}). {{item:flow}}",
         "evidence": [{"item": "flow"}, {"number": "share_a"}, {"item": "tiles"}]}],
    "figures": {"tile_a": {"title": "Tile a", "caption": "Tile a alone.", "group": "Tiles"},
                "flow": {"title": "Red signal by tile", "caption": "Each tile's red sum.", "group": "Flows"},
                "tiles": {"title": "The tiles table"}},
}


# ------------------------------------------------------------------------------------------------ reading a page

class _Reader(HTMLParser):
    """The addresses (href, src) and the places (id, and name of <a>) of one page. What stands inside <script>
    and <style> is not read as tags."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.addresses, self.places, self.scripts = [], set(), []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        for key in ("href", "src"):
            if a.get(key) is not None:
                self.addresses.append(a[key])
        if tag == "script" and a.get("src") is not None:
            self.scripts.append(a["src"])
        if a.get("id"):
            self.places.add(a["id"])
        if tag == "a" and a.get("name"):
            self.places.add(a["name"])

    handle_startendtag = handle_starttag


def read_page(text):
    r = _Reader()
    r.feed(text)
    # the enlarged view of a Report figure shows a block the page keeps as data: its links count too
    m = re.search(r'<script type="application/json" id="report-data">(.*?)</script>', text, re.S)
    if m:
        for item in (json.loads(m.group(1)).get("items") or {}).values():
            r.feed(str(item.get("caption_html") or ""))
    return r


def the_pages(root):
    """Every page a reader can open, relative to the Runbook: the Front page, the Prompt page, and the Report and
    the Draft report when they are there."""
    return [P.FRONT_PAGE, P.PROMPT_PAGE] + [p for p in (REPORT, DRAFT) if (root / p).is_file()]


def follow(root, page, address):
    """(file relative to the Runbook, place) an address of `page` leads to."""
    path, _, place = address.partition("#")
    path = unquote(path.partition("?")[0])
    target = (root / page).parent / path if path else root / page
    return target.resolve().relative_to(root.resolve()).as_posix(), unquote(place)


def stored_links(root):
    """Every link of what the notebooks store, as (notebook, address): the notes and the outputs of the cells."""
    found = []
    for nb in sorted(root.rglob("*.ipynb")):
        rel = nb.relative_to(root).as_posix()
        if {"cache", "backups", ".ipynb_checkpoints"} & set(rel.split("/")):
            continue
        texts = []
        for cell in json.loads(nb.read_text(encoding="utf-8"))["cells"]:
            if cell["cell_type"] == "markdown":
                texts.append("".join(cell["source"]))
            for out in cell.get("outputs", []):
                for kind, value in (out.get("data") or {}).items():
                    if kind in ("text/markdown", "text/html"):
                        texts.append("".join(value) if isinstance(value, list) else str(value))
        for text in texts:
            for address in re.findall(r"\]\(([^)\s]+)\)", text) + re.findall(r'(?:href|src)="([^"]*)"', text):
                found.append((rel, address))
    return found


def walk(root, early=None):
    """Follow everything a reader can click in this Runbook, as it is now. Returns {page: its text}.

    No link may lead nowhere. A link to the Report itself is written only once the Report page is there; one
    that is found before that is added to the list `early` as (page, address), which the test expects to stay
    empty."""
    root = Path(root)
    assert pages_write.check(root) == []                    # no page is behind
    pages = the_pages(root)
    texts = {p: (root / p).read_text(encoding="utf-8") for p in pages}
    read = {p: read_page(t) for p, t in texts.items()}
    reached = {}
    for page in pages:
        reached[page] = set()
        for address in read[page].addresses:
            if not address or address == "#" or WEB.match(address):
                assert page in (REPORT, DRAFT) or not re.match(r"^https?:", address or ""), (page, address)
                continue
            target, place = follow(root, page, address)
            if target == REPORT and early is not None and not (root / REPORT).is_file():
                early.append((page, address))
                continue
            assert (root / target).is_file(), f"{page}: {address} names a file that is not there"
            assert not target.endswith(".ipynb"), f"{page}: {address} opens a notebook file in the browser"
            if target.endswith(".html"):
                assert target in read, f"{page}: {address} is a page nothing writes"
                reached[page].add(target)
                if place:
                    assert place in read[target].places, f"{page}: {address} names a place that is not there"
    # from the Front page, by clicks alone, to every page
    seen, todo = {P.FRONT_PAGE}, [P.FRONT_PAGE]
    while todo:
        for nxt in reached[todo.pop()] - seen:
            seen.add(nxt)
            todo.append(nxt)
    assert seen == set(pages), sorted(set(pages) - seen)
    # every page leads back to the Front page and to the Prompt page (the top bar)
    for page in pages:
        assert P.FRONT_PAGE in reached[page] and P.PROMPT_PAGE in reached[page], page
        assert set(reached[page]) <= {P.FRONT_PAGE, P.PROMPT_PAGE, REPORT, DRAFT}, page
    # the pages of an earlier version are gone
    assert not (root / P.GUIDE_PAGE).exists() and not (root / P.STATUS_FILE).exists()
    assert not [p for p in root.rglob("notebooks/*.html")]
    # the pages cartoagent writes for the browser: nothing of this computer, nothing fetched, no script file
    for page in pages:
        if page in (REPORT, DRAFT):
            continue
        text = texts[page]
        for bad in (str(root), str(root.resolve()), "/Users/", "/private/", "/home/", "fetch("):
            assert bad not in text, (page, bad)
        assert read[page].scripts == [], page
    # what the notebooks store
    for nb, address in stored_links(root):
        if WEB.match(address) or address.startswith("#"):
            continue
        path, _, place = address.partition("#")
        assert not path.endswith(".html"), f"{nb}: a stored link to the page {address}"
        assert not (path.endswith(".ipynb") and place), f"{nb}: {address} has a heading part"
        assert ((root / nb).parent / unquote(path)).is_file(), f"{nb}: {address} names a file that is not there"
    return texts


def made_by(text):
    """The "made by" lines of a Report page (cards and tables; not the enlarged view), as plain text."""
    still = re.sub(r"<script\b.*?</script>", "", text, flags=re.S)
    return re.findall(r'made by <code>([^<]*)</code>((?:, cell \d+)?)', still)


def first_cell(root):
    return "".join(json.loads((root / REPORT_NB).read_text(encoding="utf-8"))["cells"][0]["source"])


def front_commands(text):
    """Every line the Front page offers to copy."""
    return re.findall(r'<code class="copyline">([^<]*)</code>', text)


def text_of(html):
    html = re.sub(r"<(style|script)\b.*?</\1>", "", html, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def behind(root):
    return [b["page"] for b in pages_write.check(root)]


# ------------------------------------------------------------------------------------------------ the trail

@pytest.fixture
def trail_env(workspace, monkeypatch):
    """A Workspace to work in: the automatic writing of the pages is on, and nothing says a notebook step is
    running."""
    pytest.importorskip("nbclient")
    pytest.importorskip("ipykernel")
    monkeypatch.chdir(workspace)
    for name in (pages_write.ENV_SWITCH, NBK.ENV_CLEAN_RUN, NBK.ENV_NOTEBOOK, NBK.ENV_STEP, "JPY_SESSION_NAME",
                 "CARTOAGENT_RUNBOOK"):
        monkeypatch.delenv(name, raising=False)
    return workspace


def _fill(root, rel, cells):
    """Write the cells of a notebook under the first note that `notebook new` gave it."""
    first = "".join(json.loads((root / rel).read_text(encoding="utf-8"))["cells"][0]["source"])
    first = first.replace("Say here what this notebook is for.", "What this notebook does, in the agent's words.")
    NB.write_nb(root / rel, [("md", first)] + cells)


def fill_in(root):
    """What the agent writes into a new Runbook: two saved scripts, the cells of the three notebooks, the words."""
    (root / "common/01-tiles/scripts/tiles.py").write_text(NB.TILES_SCRIPT)
    (root / "common/02-flow/scripts/flow.py").write_text(S._flow_script())
    _fill(root, TILES_NB, TILES_CELLS)
    _fill(root, FLOW_NB, FLOW_CELLS)
    _fill(root, REPORT_NB, REPORT_CELLS)
    (root / "summary/claims.yaml").write_text(yaml.safe_dump(CLAIMS, sort_keys=False))


def edit_value(root, old="SEED = 1", new="SEED = 2"):
    """Change one value of the tiles notebook by hand, the way a save in JupyterLab leaves the file."""
    nb = json.loads((root / TILES_NB).read_text(encoding="utf-8"))
    hits = 0
    for cell in nb["cells"]:
        src = "".join(cell["source"])
        if old in src:
            cell["source"] = src.replace(old, new)
            hits += 1
    assert hits == 1
    (root / TILES_NB).write_text(nb_write.dumps(nb), encoding="utf-8")


def build_trail(workspace, run_json, check=lambda root: None):
    """From nothing to a Runbook with its Report: `check(root)` is called after every command. Returns the
    Runbook folder."""
    def run(*args):
        code, out = run_json(*args)
        assert code == 0, out
        assert not [w for w in out["warnings"] if "pages were not updated" in w], out["warnings"]
        check(root)
        return out["result"]

    root = workspace / "personal" / NAME
    run("runbook", "new", NAME)
    run("notebook", "new", "--common", "tiles", "--title", "Tiles: two small tiles", "--runbook", NAME)
    run("notebook", "new", "--common", "flow", "--title", "Flow", "--runbook", NAME)
    run("notebook", "new", "--report", "--runbook", NAME)
    fill_in(root)
    ran = run("notebook", "run", "--all", "--runbook", NAME)
    assert [r["notebook"] for r in ran["ran"]] == [TILES_NB, FLOW_NB, REPORT_NB] and not ran["failed"]
    first = run("report", "export", "--runbook", NAME)
    assert first["is_draft"] is True                        # no Claim has been read yet
    run("report", "recheck", "--runbook", NAME, "--all", "--note", "Read against the tiles; it stands.")
    second = run("report", "export", "--runbook", NAME)
    assert second["is_draft"] is False
    return root


def test_the_whole_trail(trail_env, run_json):
    workspace = trail_env
    root = workspace / "personal" / NAME
    seen = []                                                # what `walk` read after each command
    early = []                                               # links to the Report before there is one (see `walk`)

    def run(*args, code=0):
        got, out = run_json(*args)
        assert got == code, out
        assert not [w for w in out["warnings"] if "pages were not updated" in w], out["warnings"]
        if code == 0:
            seen.append(walk(root, early))
        return out.get("result", out)

    def typed(line):
        """Run a command line as the Front page prints it: typed in the Runbook folder."""
        import os
        words = shlex.split(line)
        assert words[0] == "cartoagent"
        here = os.getcwd()
        os.chdir(root)
        try:
            return run(*words[1:])
        finally:
            os.chdir(here)

    # ---- a new Runbook has its Front page and its Prompt page at once
    run("runbook", "new", NAME)
    assert set(seen[-1]) == {P.FRONT_PAGE, P.PROMPT_PAGE}
    # nothing was exported yet: the top bar names the Report in plain words, without a link that would lead
    # nowhere
    assert early == []
    assert all('<span class="off" title="The Report is not written yet">Report</span>' in t
               for t in seen[-1].values())

    # ---- each new notebook is listed on the Front page with the line that opens it
    run("notebook", "new", "--common", "tiles", "--title", "Tiles: two small tiles", "--runbook", NAME)
    run("notebook", "new", "--common", "flow", "--title", "Flow", "--runbook", NAME)
    run("notebook", "new", "--report", "--runbook", NAME)
    front = seen[-1][P.FRONT_PAGE]
    assert "Tiles: two small tiles" in front
    opens = [c for c in front_commands(front) if c.startswith("cartoagent notebook open ")]
    assert opens == [f"cartoagent notebook open {nb}" for nb in (REPORT_NB, TILES_NB, FLOW_NB)]
    # the first note of a new notebook names no page for the browser
    note = "".join(json.loads((root / TILES_NB).read_text())["cells"][0]["source"])
    assert ".html" not in note and "](" not in note
    # the Report notebook starts with the steps, each a link to its notebook
    cell = first_cell(root)
    assert "(../../common/01-tiles/notebooks/01-tiles.ipynb)" in cell and "(../../common/02-flow/notebooks/" \
        "02-flow.ipynb)" in cell

    # ---- the cells are written with no cartoagent command: the Front page is behind, and the check says so
    fill_in(root)
    assert P.FRONT_PAGE in behind(root)
    kept = (root / P.FRONT_PAGE).read_bytes()
    run("runbook", "index", NAME, "--check", code=4)
    assert (root / P.FRONT_PAGE).read_bytes() == kept        # the check writes nothing
    assert "(../../common/01-tiles/notebooks/01-tiles.ipynb)" in first_cell(root)     # fill_in kept the cell

    # ---- a run of everything; no Report yet
    ran = run("notebook", "run", "--all", "--runbook", NAME)
    assert [r["notebook"] for r in ran["ran"]] == [TILES_NB, FLOW_NB, REPORT_NB] and not ran["failed"]
    assert "The Report is not written yet" in seen[-1][P.FRONT_PAGE]

    # ---- the first export is a Draft report: no Claim has been read yet
    first = run("report", "export", "--runbook", NAME)
    assert first["is_draft"] is True and (root / DRAFT).is_file() and not (root / REPORT).is_file()
    assert DRAFT in seen[-1] and "report.draft.html" in seen[-1][P.FRONT_PAGE]
    # the Front page now shows the findings of the Draft, marked as a draft, and its bar links the Draft report
    # in place of the words "Report" that led nowhere
    front = seen[-1][P.FRONT_PAGE]
    assert "The Report is not written yet" not in front
    assert f'<a href="{DRAFT}">Draft report</a>' in front.split("</nav>", 1)[0]
    assert "These findings are a draft." in text_of(front)
    assert DRAFT in read_page(seen[-1][P.FRONT_PAGE]).addresses
    assert (root / P.SOURCES_FILE).is_file()

    # ---- the Claims are read, and the next export is the Report
    run("report", "recheck", "--runbook", NAME, "--all", "--note", "Read against the tiles; it stands.")
    second = run("report", "export", "--runbook", NAME)
    assert second["is_draft"] is False and (root / REPORT).is_file() and not (root / DRAFT).is_file()
    assert early == []                                       # no page linked to the Report before it was there
    pages = seen[-1]
    assert DRAFT not in pages and "report.draft.html" not in pages[P.FRONT_PAGE]
    assert "Draft report</a>" not in pages[P.FRONT_PAGE].split("</nav>", 1)[0]   # the bar links the Report again
    report = pages[REPORT]

    # the Front page: the findings with the numbers of the Report, a figure linked to its place in the Report
    front = pages[P.FRONT_PAGE]
    for address in (REPORT, f"{REPORT}#item-tile_a", f"{REPORT}#item-flow", P.PROMPT_PAGE):
        assert address in read_page(front).addresses, address
    numbers = {e["id"]: e["display"] for e in json.loads((root / P.SOURCES_FILE).read_text())["entries"]
               if e["kind"] == "number"}
    words = text_of(front)
    assert f"Tile a is {numbers['size_a']} pixels wide" in words
    assert f"Its share is {numbers['share_a']} (red sum {numbers['red_a']})" in words
    assert OLD_SUM in words and numbers["share_a"] in report

    # the Report: each figure and table names its notebook and cell as plain text, with the heading
    steps = made_by(report)
    assert sorted(steps) == sorted([(TILES_NB, f", cell {TILES_STEP}"), (FLOW_NB, ", cell 3"),
                                    (TILES_NB, f", cell {TILES_STEP}"), (FLOW_NB, ", cell 3")])
    assert f"made by <code>{TILES_NB}</code>, cell {TILES_STEP}, under &ldquo;{HEADING}&rdquo;" in report
    assert f'href="#row-{AUTO}-0"' in report and 'href="#row-tiles-0"' in report
    # in the Report notebook, each figure, table and number ends with "Made by" and a link to the notebook
    stored = json.loads((root / REPORT_NB).read_text())
    told = ["".join(o["data"]["text/markdown"]) for c in stored["cells"] for o in c.get("outputs", [])
            if "text/markdown" in (o.get("data") or {})]
    makers = [t for t in told if "Made by: [" in t]
    assert len(makers) == 6                                          # three numbers, a figure, a flow, a table
    assert sum(f'Made by: [common/01-tiles](../../{TILES_NB}), under "{HEADING}"' in t for t in makers) == 4
    # `notebook made-by` gives the same answer as the page
    answer = run("notebook", "made-by", "tile_a", "--runbook", NAME)["results"][0]
    assert (answer["made"], answer["notebook"], answer["cell"], answer["heading"]) == (
        "step", TILES_NB, TILES_STEP, HEADING)

    # ---- a change by hand, with the lines the Front page prints
    lines = front_commands(front)
    run_all, export = "cartoagent notebook run --all", "cartoagent report export"
    for line in (run_all, export, "cartoagent notebook status", f"cartoagent notebook open {TILES_NB}"):
        assert line in lines, line
    assert not [line for line in lines if "--runbook" in line]      # every line is typed in the Runbook folder
    assert typed("cartoagent notebook status")["clean"] is True
    edit_value(root)
    tried = run("notebook", "run", TILES_NB, "--cells", str(TILES_STEP), "--runbook", NAME)
    assert tried["ran"][0]["clean"] is False and tried["ran"][0]["cell_indexes"][-1] == TILES_STEP
    counted = typed(run_all)
    assert [r["notebook"] for r in counted["ran"]] == [TILES_NB, FLOW_NB, REPORT_NB]
    assert all(r["clean"] for r in counted["ran"])
    # bring the Report up to date: a Draft report, and the last Report stays where it was
    before = (root / REPORT).read_text(encoding="utf-8")
    third = typed(export)
    assert third["is_draft"] is True and third["pending"]["claims"]["c_red"]
    pages = seen[-1]
    assert REPORT in pages and DRAFT in pages
    draft = pages[DRAFT]
    assert "DRAFT" in draft and sorted(made_by(draft)) == sorted(steps)
    assert OLD_SUM in before and OLD_SUM in pages[REPORT] and NEW_SUM not in pages[REPORT]   # the kept Report
    assert NEW_SUM in draft                                          # the Draft report has the new numbers
    # the Front page quotes the Report, not the Draft report, and says that a Draft report waits
    assert "report.draft.html" in pages[P.FRONT_PAGE] and OLD_SUM in text_of(pages[P.FRONT_PAGE])
    assert NEW_SUM not in text_of(pages[P.FRONT_PAGE])
    typed(f"cartoagent report recheck --runbook {NAME} --all --note 'Seed changed; the Claims stand.'")
    last = typed(export)
    assert last["is_draft"] is False and not (root / DRAFT).is_file()
    pages = seen[-1]
    assert DRAFT not in pages and "report.draft.html" not in pages[P.FRONT_PAGE]
    assert sorted(made_by(pages[REPORT])) == sorted(steps)
    assert NEW_SUM in pages[REPORT] and pages[REPORT] != before      # the new numbers are in it
    assert NEW_SUM in text_of(pages[P.FRONT_PAGE]) and OLD_SUM not in text_of(pages[P.FRONT_PAGE])

    # ---- where things stand: nothing behind, nothing out of date, no error, no dead link
    typed(f"cartoagent runbook index {NAME}")
    assert run("runbook", "index", NAME, "--check")["behind"] == []
    assert run("notebook", "status", "--runbook", NAME)["clean"] is True
    checked = run("runbook", "check", NAME)
    assert checked["errors"] == []
    assert not [w for w in checked["warnings"] if str(w.get("path", "")).endswith((".html", ".ipynb"))], checked
    assert early == []                                               # no link led nowhere since the first Report
    assert len(seen) >= 16                                           # the trail was walked after every command
