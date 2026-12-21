"""The docs hook and the pages of a Runbook. A Runbook's entry on the site is built from its pages for the web
browser: the Front page (index.html), the Prompt page (prompt.html) and the Report (summary/results/report.html)
are copied to the same places under runbooks/<name>/, with the files they link to or show. A link whose file is
not on the site becomes its plain path. runbooks/index.md lists the Runbooks by the title and summary of their
runbook.yaml. No README.md is read. No site is built, except in the last test (mkdocs, strict).
"""

import importlib.util
import re
from pathlib import Path

import pytest
import yaml

from cartoagent.report import shapes

pytest.importorskip("mkdocs")

REPO = Path(__file__).resolve().parents[1]
NAME = "kidney-like"
BASE = f"runbooks/{NAME}/"
WHY = '<span class="why">(not on this site; it is in the Runbook folder)</span>'


@pytest.fixture
def gp(monkeypatch):
    monkeypatch.delenv("CARTOAGENT_DOCS_PRIVATE", raising=False)
    spec = importlib.util.spec_from_file_location("generated_pages_s", REPO / "docs" / "hooks" / "generated_pages.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_hook_uses_the_file_names_of_the_report_and_the_pages(gp):
    # the words of the Report, and three files an earlier version wrote that a Runbook may still hold
    assert set(gp._REPORT_WORKING_FILES) == {shapes.CLAIMS_FILE, shapes.OLD_CHECKED_FILE, shapes.OLD_DRAFT_HTML,
                                             shapes.OLD_DRAFT_RECORD_FILE}
    assert gp._REPORT_PAGE == shapes.REPORT_HTML
    from cartoagent import pages
    assert gp._FRONT_PAGE == getattr(pages, "FRONT_PAGE", "index.html")
    assert gp._PROMPT_PAGE == getattr(pages, "PROMPT_PAGE", "prompt.html")
    # the two marks the hook looks for are the ones the pages are written with (never a sentence of the page)
    from cartoagent.pages import front_page, style
    assert gp._BAR_END == style.BAR_END
    marked = f"a {front_page.GUIDE_OPEN}the guide, by its path{front_page.GUIDE_CLOSE} b"
    assert gp._GUIDE_MARK.sub("X", marked) == "a X b"
    assert (REPO / "docs" / (gp._GUIDE_PAGE + ".md")).as_posix().endswith(front_page.GUIDE_DOC)
    assert "summary/" + gp._REPORT_PAGE == pages.REPORT_PAGE


@pytest.mark.parametrize("rel, working", [
    ("claims.yaml", True),
    ("claims.checked.json", True),
    ("results/report.draft.html", True),
    ("results/report.draft.report.provenance.json", True),
    ("cache/summary.collected.json", True),
    ("notebooks/summary.run.json", True),
    ("sources.json", True),
    ("results/report.html", False),
    ("tile-a.webp", False),
    ("results/claims.yaml", False),
    ("results/sources.json", False),
])
def test_which_files_of_summary_are_working_files(gp, rel, working):
    assert gp._summary_working_file(Path(rel)) is working


@pytest.mark.parametrize("rel, copied", [
    ("common/01-a/results/plot.png", True),
    ("review/index.html", False),                           # the review page: copied with a Runbook, not tracked
    ("review/images/01-x/panel.png", False),
    ("items/01-x/previews/01-x/maps--a.png", False),        # a small picture of a step
    ("summary/previews/summary/a.png", False),
    ("items/01-x/cache/maps/a.png", False),
    ("items/01-x/results/previews/a.png", True),            # a results/ folder of that name holds results
])
def test_review_and_previews_are_not_copied_to_the_site(gp, tmp_path, rel, copied):
    (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / rel).write_bytes(b"png")
    assert gp._copyable(rel, tmp_path) is copied


FRONT = """<!doctype html><html><body>
<h1>Kidney</h1>
<a href="prompt.html">The full prompt</a>
<a href="summary/results/report.html#fig-a">figure A</a>
<a href="summary/results/report.html">the Report</a>
<img src="summary/tile-a.webp" alt="a">
<a href="common/01-a/results/scores.tsv">the scores</a>
<a href="common/01-a/results/big.png">a big picture</a>
<a href="common/01-a/notebooks/01-a.ipynb">a notebook</a>
<a href="common/01-a/notebooks/01-a.html">an old notebook page</a>
<a href="guide.html">the old guide</a>
<a href="summary/claims.yaml">the words</a>
<a href="common/01-a/cache/work.tsv">a working file</a>
<a href="README.md">the README</a>
<a href="https://example.org/x">outside</a><a href="#top">up</a>
<script>var a = '<a href="common/01-a/results/secret.tsv">x</a>';</script>
</body></html>
"""
PROMPT = """<!doctype html><html><body><h1>Prompt: Kidney</h1>
<blockquote>Compare the models.</blockquote>
<a href="index.html">Front page</a> <a href="summary/results/report.html">Report</a>
</body></html>
"""
REPORT = """<!doctype html><html><body><h1>Report</h1>
<a href="../../index.html">Front page</a> <a href="../../prompt.html">Prompt</a>
<figure id="fig-a"><img src="../../common/01-a/results/plot.png" alt="p"></figure>
<p>made by common/01-a/notebooks/01-a.ipynb, cell 3, under 'Scores'</p>
<a href="../../common/01-a/results/scores.tsv">table</a>
<a href="../../common/01-a/results/run.sankey.html">flow</a>
</body></html>
"""


def _repo(tmp_path, pages=True, summary="The answer | in brief.\nSecond line."):
    """A repository folder with one public Runbook whose pages are written by hand (the hook only copies them)."""
    repo = tmp_path / "repo"
    (repo / "docs").mkdir(parents=True)
    (repo / "skills").mkdir()
    root = repo / "runbooks" / NAME
    files = {
        "runbook.yaml": yaml.safe_dump({"name": NAME, "title": "Kidney: three models", "summary": summary,
                                        "status": "draft"}, sort_keys=False),
        "README.md": "# An old README\n\nNever read.\n",
        "common/01-a/results/scores.tsv": "k\tv\na\t1\n",
        "common/01-a/results/plot.png": "png",
        "common/01-a/results/run.sankey.html": "<html>flow</html>",
        "common/01-a/results/secret.tsv": "k\n",
        "common/01-a/notebooks/01-a.ipynb": "{}\n",
        "common/01-a/notebooks/01-a.html": "<html>old</html>",
        "common/01-a/cache/work.tsv": "k\n",
        "guide.html": "<html>old guide</html>",
        "summary/tile-a.webp": "webp",
        "summary/claims.yaml": "title: t\n",
        "summary/sources.json": "{}\n",
        "summary/results/report.draft.html": "<html>draft</html>",
    }
    if pages:
        files.update({"index.html": FRONT, "prompt.html": PROMPT, "summary/results/report.html": REPORT})
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    (root / "common/01-a/results/big.png").write_bytes(b"x" * (2_000_000 + 1))
    return repo, root


def test_the_three_pages_and_the_files_they_link_are_copied(gp, tmp_path):
    repo, root = _repo(tmp_path)
    gp._collect(repo, repo / "docs")
    assert set(gp._HTML) == {BASE + "index.html", BASE + "prompt.html", BASE + "summary/results/report.html"}
    assert {u for u in gp._STATIC if u.startswith(BASE)} == {
        BASE + "summary/tile-a.webp", BASE + "common/01-a/results/scores.tsv",
        BASE + "common/01-a/results/plot.png", BASE + "common/01-a/results/run.sankey.html"}
    assert gp._STATIC[BASE + "common/01-a/results/plot.png"] == root / "common/01-a/results/plot.png"
    for uri in gp._HTML:                                 # a page is written with its links adjusted, never copied
        assert uri not in gp._STATIC and gp._SRC2URI[uri] == uri
    # no page is made from the README, and nothing else of the folder is on the site
    assert not [u for u in gp._PAGES if u.startswith("runbooks/") and u != "runbooks/index.md"]
    assert f"runbooks/{NAME}/README.md" not in gp._SRC2URI


def test_a_link_to_a_file_that_is_not_copied_is_a_plain_path(gp, tmp_path):
    repo, root = _repo(tmp_path)
    gp._collect(repo, repo / "docs")
    front = gp._HTML[BASE + "index.html"]
    for kept in ('href="prompt.html"', 'href="summary/results/report.html#fig-a"', 'src="summary/tile-a.webp"',
                 'href="common/01-a/results/scores.tsv"', 'href="https://example.org/x"', 'href="#top"'):
        assert kept in front
    for rel in ("common/01-a/results/big.png", "common/01-a/notebooks/01-a.ipynb",
                "common/01-a/notebooks/01-a.html", "guide.html", "summary/claims.yaml",
                "common/01-a/cache/work.tsv", "README.md"):
        assert f'href="{rel}"' not in front
        assert f"<code>{rel}</code> {WHY}" in front
    # scripts are left as they are
    assert "<script>var a = '<a href=\"common/01-a/results/secret.tsv\">x</a>';</script>" in front
    report = gp._HTML[BASE + "summary/results/report.html"]
    assert 'href="../../index.html"' in report and 'href="../../prompt.html"' in report
    assert "made by common/01-a/notebooks/01-a.ipynb, cell 3, under 'Scores'" in report
    assert gp._HTML[BASE + "prompt.html"] == PROMPT


def test_the_list_of_runbooks_comes_from_runbook_yaml(gp, tmp_path):
    repo, root = _repo(tmp_path)
    skills, runbooks = gp._collect(repo, repo / "docs")
    md = gp._PAGES["runbooks/index.md"][0]
    assert "README" not in md
    row = f"| [Kidney: three models]({NAME}/index.html) | The answer / in brief. Second line. | draft |"
    assert row in md
    assert [r[0] for r in runbooks] == [NAME]


def test_a_runbook_without_pages_is_listed_without_a_link(gp, tmp_path):
    repo, root = _repo(tmp_path, pages=False)
    gp._collect(repo, repo / "docs")
    assert gp._HTML == {} and not [u for u in gp._STATIC if u.startswith(BASE)]
    md = gp._PAGES["runbooks/index.md"][0]
    assert f"| Kidney: three models (no pages yet: `cartoagent runbook index {NAME}`) |" in md


def test_a_folder_without_runbook_yaml_is_not_a_runbook(gp, tmp_path):
    repo, root = _repo(tmp_path)
    (root / "runbook.yaml").unlink()
    gp._collect(repo, repo / "docs")
    assert gp._HTML == {} and "*None yet.*" in gp._PAGES["runbooks/index.md"][0]


def test_the_pages_written_by_cartoagent_have_no_dead_local_link_on_the_site(gp, tmp_path):
    """The small notebook Runbook of the notebook tests, with a prompt, a Report and its pages written by
    cartoagent: every local link and picture of a copied page leads to a file on the site, or was turned into a
    plain path."""
    from html.parser import HTMLParser

    from cartoagent.pages import write
    from helpers import notebooks as NB

    class Links(HTMLParser):
        def __init__(self):
            super().__init__()
            self.found = []

        def handle_starttag(self, tag, attrs):
            a = dict(attrs)
            if tag == "a" and a.get("href"):
                self.found.append(a["href"])
            if tag == "img" and a.get("src"):
                self.found.append(a["src"])

    repo = tmp_path / "repo"
    (repo / "docs").mkdir(parents=True)
    (repo / "skills").mkdir()
    fx = NB.fixture_runbook(repo / "runbooks", name=NAME)
    root = fx.root
    (root / "prompts").mkdir()
    (root / "prompts" / "q.md").write_text("> Compare the tiles.\n", encoding="utf-8")
    report = root / "summary" / "results" / "report.html"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(f'<html><a href="../../index.html">Front page</a> <img src="../../{NB.TILE_A}" alt="a">'
                      '<p>made by common/01-tiles/notebooks/01-tiles.ipynb, cell 2</p></html>', encoding="utf-8")
    write.write_all(root)
    gp._collect(repo, repo / "docs")
    assert {BASE + "index.html", BASE + "prompt.html", BASE + "summary/results/report.html"} <= set(gp._HTML)
    assert BASE + NB.TILE_A in gp._STATIC
    on_site = set(gp._HTML) | set(gp._STATIC) | {u[:-len(".md")] + ".html" for u in gp._PAGES}
    assert "runbooks/index.html" in on_site                  # the list of Runbooks, made by the same hook
    for uri, text in gp._HTML.items():
        parser = Links()
        parser.feed(text)
        for address in parser.found:
            if not address or address.startswith("#") or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", address):
                continue
            target = gp._target(uri, address)
            assert target is not None and target in on_site, f"{uri}: {address} leads to nothing on the site"
            assert not target.endswith(".ipynb")
    for uri in gp._STATIC:
        assert not {"cache", "backups"} & set(uri.split("/")) and not uri.endswith(".ipynb")


def test_the_site_copy_links_back_to_the_list_and_to_the_guide(gp, tmp_path):
    """Only on the site: the Front page and the Prompt page get a link to the list of Runbooks (a reader who
    came from that list has a way back), and the guide is a link to its page of the site, not a path in the
    checkout. The files in the Runbook folder are not changed."""
    from cartoagent.pages import write
    from helpers import notebooks as NB

    repo = tmp_path / "repo"
    (repo / "docs" / "guides").mkdir(parents=True)
    (repo / "skills").mkdir()
    root = NB.fixture_runbook(repo / "runbooks", name=NAME).root
    write.write_all(root)
    local = {page: (root / page).read_text(encoding="utf-8") for page in ("index.html", "prompt.html")}
    for text in local.values():
        assert "All Runbooks" not in text and text.count(gp._BAR_END) == 1
    assert "<code>docs/guides/working-with-an-agent.md</code> in the cartoagent checkout." in local["index.html"]

    gp._collect(repo, repo / "docs")                         # a site without the guide: its path stays
    front = gp._HTML[BASE + "index.html"]
    assert "<code>docs/guides/working-with-an-agent.md</code>" in front
    (repo / "docs" / "guides" / "working-with-an-agent.md").write_text("# Working with an agent\n", encoding="utf-8")
    gp._collect(repo, repo / "docs")
    front, prompt = gp._HTML[BASE + "index.html"], gp._HTML[BASE + "prompt.html"]
    for text in (front, prompt):
        bar = text[text.index('<nav class="topbar">'):text.index("</nav>")]
        assert bar.endswith('<a href="../../runbooks/index.html">All Runbooks</a></div>')
        assert gp._BAR_END not in text
    assert ('<a href="../../guides/working-with-an-agent.html">How to work with an agent on a Runbook</a>.'
            in front)
    assert "docs/guides/working-with-an-agent.md" not in front and "cartoagent checkout" not in front
    assert gp._target(BASE + "index.html", "../../guides/working-with-an-agent.html") == \
        "guides/working-with-an-agent.html"
    for page, text in local.items():                         # the Runbook's own files are as they were
        assert (root / page).read_text(encoding="utf-8") == text


def test_a_small_site_builds_strict_with_the_pages(gp, tmp_path):
    from mkdocs.commands.build import build
    from mkdocs.config import load_config

    repo, root = _repo(tmp_path)
    (repo / "docs" / "index.md").write_text("# Home\n\n[Runbooks](runbooks/index.md)\n", encoding="utf-8")
    (repo / "docs" / "reference").mkdir()
    (repo / "docs" / "reference" / "cli-contract.md").write_text("# CLI contract\n", encoding="utf-8")
    (repo / "mkdocs.yml").write_text(
        "site_name: t\nuse_directory_urls: false\ntheme: {name: mkdocs}\n"
        f"hooks: ['{(REPO / 'docs' / 'hooks' / 'generated_pages.py').as_posix()}']\n"
        "nav:\n- Home: index.md\n- CLI: cli.md\n- Skills: skills/index.md\n- Runbooks: runbooks/index.md\n"
        "- Contract: reference/cli-contract.md\n",
        encoding="utf-8")
    build(load_config(str(repo / "mkdocs.yml"), strict=True))
    out = repo / "site" / "runbooks"
    assert f'href="{NAME}/index.html"' in (out / "index.html").read_text(encoding="utf-8")
    for rel in ("index.html", "prompt.html", "summary/results/report.html", "summary/tile-a.webp",
                "common/01-a/results/plot.png"):
        assert (out / NAME / rel).is_file(), rel
    for rel in ("guide.html", "README.md", "common/01-a/notebooks/01-a.html", "common/01-a/notebooks/01-a.ipynb",
                "summary/claims.yaml", "summary/sources.json", "summary/results/report.draft.html"):
        assert not (out / NAME / rel).exists(), rel
    assert not (out / f"{NAME}.html").exists()
