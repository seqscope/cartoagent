"""The Front page (cartoagent/pages/front_page.py), the Prompt page (prompt_page.py), the first cell of the
Report notebook (report_cell.py) and the writing of all of them (write.py). No kernel, no network; every
notebook, run file and saved file is written here."""
import hashlib
import json
import re
import time
from html.parser import HTMLParser
from pathlib import Path

import pytest

from cartoagent import pages as P
from cartoagent.pages import front_page as F
from cartoagent.pages import prompt_page as PP
from cartoagent.pages import report_cell as RC
from cartoagent.pages import style as S
from cartoagent.pages import write as W
from cartoagent.notebook import layout
from cartoagent.pages.context import Context
from helpers import earlier_layout
from helpers import notebooks as NB

NAME = "kidney-like"
LOCAL_DATA = "/data/private/run42"

# ---------------------------------------------------------------- a kidney-shaped Runbook
#
# 8 shared-step notebooks, 2 items and the Report notebook (11 notebooks); 6 claims and one section; 17 figures
# (15 pictures and 2 flows) and 11 tables in summary/sources.json, every number with the text the Report shows; a
# prompt with its summary and a label; three entries of claims.yaml `steps:`.

UNITS = ["01-regions", "02-annotation-evidence", "03-region-tables", "04-scores", "05-similarity", "06-maps",
         "07-flows-dotplots", "08-radial"]
TITLES = ["01 Regions: five glomeruli and an infiltrate", "02 Annotation evidence", "03 Region tables",
          "04 Scores: how well the labels fit", "05 Similarity", "06 Maps", "07 Flows and dot plots: the layers",
          "08 Radial profiles"]
ITEMS = ["01-glom-panel", "02-glom-zoom"]
NBS = "summary/notebooks/summary.ipynb"


def nb_of(unit):
    return f"common/{unit}/notebooks/{unit}.ipynb"


def item_nb(item):
    return f"items/{item}/notebooks/{item}.ipynb"


NB7 = nb_of("07-flows-dotplots")
RES7 = "common/07-flows-dotplots/results"
FIGS7 = [f"fig{i:02d}" for i in range(10)]                      # 10 figures of notebook 07
FIGS4 = ["scores_a", "scores_b"]
FLOWS = ["flow_a", "flow_b"]
CLAIMS = [("c_inf", "supported", "(b)(i) Immune infiltrate: is there a clear winner?",
           "Yes: t12-f48, with mean F1 {{num:t0_n}} against {{num:n0_0}}. See {{item:fig00}}."),
          ("c_glom", "supported", "(a)(i) Glomeruli: is there a clear winner?", "No: {{num:not_a_number}}."),
          ("c_sim", "supported", "How similar are the labels?", "Similar; see {{claim:c_inf}}."),
          ("c_names", "supported", "Are the names outdated?", "It holds."),
          ("c_k31", "partial", "Is factor 31 a podocyte factor?", "It holds."),
          ("c_b", "open", "B cells in a tubule cluster", "It holds.")]
PROMPT = ("# Compare three models\n\n> Use this dataset: s3://bucket/kidney/catalog.yaml\n>\n"
          "> (i) how well each model does;\n> (ii) how similar they are.\n\nThat is all.\n")


def decl(needs, makes):
    return f"from cartoagent.nb import notebook\n\nnb = notebook(needs={needs!r}, makes={makes!r})"


def write_unit(root, unit, title, needs, files, heading="The step", extra_cells=()):
    """One shared-step notebook with one step that makes `files` (relative to the unit)."""
    rel = f"common/{unit}"
    cells = [("md", f"# {title}\n"), decl(needs, files), ("md", f"## {heading}"),
             f'nb.step("plot dotplot", dataset="kidney-sc", out="results/x{unit[:2]}")', *extra_cells]
    nb = NB.write_nb(root / nb_of(unit), cells)
    for f in files:
        p = root / rel / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f + "\n", encoding="utf-8")
    NB.write_runfile(nb, [{"cell": 3, "command": "cartoagent plot dotplot",
                           "writes": [f"{rel}/{f}" for f in files]}])
    return nb


def sources():
    e = []
    for i, fid in enumerate(FIGS7):
        e.append(P.source_entry("figure", f"{RES7}/{fid}.png", id=fid, notebook=NB7, command="plot dotplot",
                                claims=["c_inf"] if i == 0 else []))
    for fid in FIGS4:
        e.append(P.source_entry("figure", f"common/04-scores/results/{fid}.png", id=fid, notebook=nb_of("04-scores"),
                                claims=["c_glom", "c_inf"]))
    for fid in FLOWS:
        e.append(P.source_entry("flow", f"{RES7}/{fid}.sankey.json", id=fid, notebook=NB7, claims=["c_sim"]))
    e.append(P.source_entry("figure", "common/01-regions/results/regions.png", id="regions",
                            notebook=nb_of("01-regions")))
    e.append(P.source_entry("figure", "common/06-maps/results/maps.png", id="maps", notebook=nb_of("06-maps")))
    e.append(P.source_entry("figure", f"items/{ITEMS[0]}/results/glom.panel.png", id="glom_maps",
                            notebook=item_nb(ITEMS[0]), item=ITEMS[0], claims=["c_k31"]))
    for i in range(5):                                           # listed tables
        e.append(P.source_entry("table", f"common/04-scores/results/t{i}.tsv", id=f"tab{i}",
                                notebook=nb_of("04-scores"),
                                rests_on=["names/kidney-sc.t12-f48.tsv"] if i == 0 else []))
    for i in range(6):                                           # tables that only numbers read
        file = f"common/02-annotation-evidence/results/n{i}.tsv"
        e.append(P.source_entry("table file", file, notebook=nb_of("02-annotation-evidence"),
                                rests_on=["common/02-annotation-evidence/results/a.verdicts.tsv"]))
        for j in range(i + 1):
            e.append(P.source_entry("number", file, id=f"n{i}_{j}", row=j + 1, column="n",
                                    notebook=nb_of("02-annotation-evidence"), display=f"0.{i}{j}1"))
    e.append(P.source_entry("number", "common/04-scores/results/t0.tsv", id="t0_n", row=1, column="f1",
                            notebook=nb_of("04-scores"), display="0.467"))
    return P.sources_object(e)


RUNBOOK_YAML = (
    f"name: {NAME}\ntitle: 'Three models of one kidney section'\n"
    "summary: Compares three models on five glomeruli and an infiltrate. t12-f48 wins with {{num:t0_n}}.\n"
    "status: draft\n"
    "prompt:\n  file: prompts/compare.md\n  label: reconstructed after the fact\n  agent: Codex\n"
    "  summary:\n  - One kidney section.\n  - Compare **three** models.\n"
    "datasets:\n  kidney-sc: DATASET\norganism: {kidney-sc: human}\ntissue: {kidney-sc: kidney}\n"
    "names:\n  kidney-sc:\n    t12-f48: names/kidney-sc.t12-f48.tsv\n"
    "judgements:\n- common/02-annotation-evidence/results/*.verdicts.tsv\n")
STEPS_YAML = ("steps:\n"
              f"- notebook: {nb_of('04-scores')}\n  result: 'Infiltrate: mean F1 {{{{num:t0_n}}}} for t12-f48.'\n"
              f"- notebook: {nb_of('01-regions')}\n  result: 'Five glomeruli; see {{{{item:regions}}}}.'\n"
              f"- notebook: {NB7}\n")


def ran(path, clean=None):
    """Leave a notebook file as a run of the whole notebook leaves it: every code cell numbered and with what
    it printed. `clean`: also write a run file that records that run (for a notebook that has none)."""
    nb = json.loads(Path(path).read_text(encoding="utf-8"))
    n = 0
    for cell in nb["cells"]:
        if cell["cell_type"] == "code":
            n += 1
            cell["execution_count"] = n
            cell["outputs"] = [{"output_type": "stream", "name": "stdout", "text": ["done\n"]}]
    Path(path).write_text(json.dumps(nb, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    if clean:
        NB.write_runfile(path, [])


def never_ran(path):
    """Leave a notebook file as a script that only writes it does: no cell numbered, nothing printed, and no
    run on record."""
    nb = json.loads(Path(path).read_text(encoding="utf-8"))
    for cell in nb["cells"]:
        if cell["cell_type"] == "code":
            cell["execution_count"], cell["outputs"] = None, []
    Path(path).write_text(json.dumps(nb, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    Path(path).with_name(Path(path).stem + ".run.json").unlink(missing_ok=True)


def make(tmp_path, report=True, with_sources=True, local=False, run=True):
    """`run`: False leaves every notebook as written and never run (no stored outputs)."""
    root = Path(tmp_path).resolve() / "rb"
    root.mkdir(parents=True)
    dataset = f"{{local: {LOCAL_DATA}, public: s3://bucket/kidney/catalog.yaml}}" if local \
        else "s3://bucket/kidney/catalog.yaml"
    (root / "runbook.yaml").write_text(RUNBOOK_YAML.replace("DATASET", dataset), encoding="utf-8")
    (root / "prompts").mkdir()
    (root / "prompts" / "compare.md").write_text(PROMPT, encoding="utf-8")
    (root / "names").mkdir()
    (root / "names" / "kidney-sc.t12-f48.tsv").write_text(
        "K\tname\tstatus\n0\tPodocytes\tdraft\n1\tT cells\tdraft\n2\tB cells\tdraft\n", encoding="utf-8")
    (root / "markers.tsv").write_text("set\tgene\nT cell\tCD3E\n", encoding="utf-8")
    (root / "transcripts").mkdir()
    (root / "transcripts" / ".gitkeep").write_text("", encoding="utf-8")
    regions = "../../common/01-regions/results/glom.geojson"
    made = {
        "01-regions": ["results/glom.geojson", "results/regions.png"],
        "02-annotation-evidence": [f"results/n{i}.tsv" for i in range(6)],
        "03-region-tables": ["results/pb.tsv"],
        "04-scores": [f"results/{f}.png" for f in FIGS4] + [f"results/t{i}.tsv" for i in range(5)],
        "05-similarity": ["results/sim.tsv"],
        "06-maps": ["results/maps.png"],
        "07-flows-dotplots": [f"results/{f}.png" for f in FIGS7] + ["results/fig00.pdf"]
        + [f"results/{f}.sankey.json" for f in FLOWS],
        "08-radial": ["results/radial.tsv"],
    }
    needs = {
        "01-regions": ["dataset:kidney-sc"],
        "02-annotation-evidence": [regions, "../../names/kidney-sc.t12-f48.tsv"],
        "03-region-tables": [regions],
        "04-scores": [regions, "../../common/03-region-tables/results/pb.tsv", "../../markers.tsv"],
        "05-similarity": ["dataset:kidney-sc"],
        "06-maps": [regions],
        "07-flows-dotplots": [regions, "../../common/03-region-tables/results/pb.tsv",
                              "../../common/04-scores/results/t0.tsv", "dataset:kidney-sc"],
        "08-radial": [regions],
    }
    for unit, title in zip(UNITS, TITLES):
        write_unit(root, unit, title, needs[unit], made[unit],
                   heading="Marker genes by label" if unit.startswith("07") else "The step")
    (root / "common/02-annotation-evidence/results/a.verdicts.tsv").write_text("k\tverdict\n", encoding="utf-8")
    for item in ITEMS:
        unit = f"items/{item}"
        cells = [("md", f"# Display item: {item}\n"), decl([regions], ["results/glom.panel.png"]),
                 ("md", "## The panel"), 'nb.step("plot panel", "cache/maps/a.png", out="results/glom")']
        nb = NB.write_nb(root / item_nb(item), cells)
        for f in ("results/glom.panel.png", "results/glom.panel.pdf", "cache/rebuilt/glom.panel.png"):
            p = root / unit / f
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(f, encoding="utf-8")
        NB.write_runfile(nb, [{"cell": 3, "command": "cartoagent plot panel",
                               "writes": [f"{unit}/cache/rebuilt/glom.panel.png"]}])
        (root / unit / "item.json").write_text(json.dumps({
            "name": item, "image": {"file": "results/glom.panel.png"},
            "files": [{"path": "results/glom.panel.pdf"}], "added": "2026-11-15T20:17:50"}), encoding="utf-8")
    summary = root / "summary"
    (summary / "results").mkdir(parents=True)
    report_cells = [("md", "# Report\n\nThe findings of this Runbook.\n"),
                    decl(["claims.yaml", "../common/07-flows-dotplots/results/fig00.png",
                          "../common/05-similarity/results/sim.tsv"], []),
                    'nb.figure("fig00", "../common/07-flows-dotplots/results/fig00.png", copy="fig00.webp")\n'
                    'nb.sankey("flow_a", "../common/07-flows-dotplots/results/flow_a.sankey.json")']
    NB.write_nb(root / NBS, report_cells)
    (summary / "fig00.webp").write_text("webp", encoding="utf-8")
    claims = "".join(f"- id: {cid}\n  title: '{title}'\n  status: {status}\n  statement: '{said}'\n"
                     for cid, status, title, said in CLAIMS)
    figures = "".join(f"  {fid}:\n    title: 'Figure {fid} <of> the Report'\n" for fid in FIGS7 + FIGS4 + FLOWS) \
        + "  regions:\n    title: 'The regions'\n  glom_maps:\n    title: 'One glomerulus in each layer'\n" \
        + "  tab0:\n    title: 'Marker-set scores'\n"
    sections = ("sections:\n- title: '(iii) Advantages and disadvantages'\n"
                "  text: |\n    **t12-f48.** Finest view; F1 {{num:t0_n}}.\n")
    (summary / "claims.yaml").write_text(f"title: Kidney\nround: 2\nclaims:\n{claims}{sections}figures:\n{figures}"
                                         + STEPS_YAML, encoding="utf-8")
    (summary / "claims.checked.json").write_text("{}\n", encoding="utf-8")
    if report:
        (summary / "results" / "report.html").write_text(report_page(), encoding="utf-8")
    if with_sources:
        P.write_text(root / P.SOURCES_FILE, P.sources_text(sources()))
    if run:
        for unit in UNITS:
            ran(root / nb_of(unit))
        for item in ITEMS:
            ran(root / item_nb(item))
        ran(root / NBS, clean=True)
    else:
        for nb in [nb_of(u) for u in UNITS] + [item_nb(i) for i in ITEMS]:
            never_ran(root / nb)
    return root


def report_page():
    """A stand-in for the Report page, with the places the other pages point at."""
    ids = [f"claim-{c[0]}" for c in CLAIMS] + [f"item-{f}" for f in FIGS7 + FIGS4 + FLOWS] \
        + ["summary", "item-regions", "item-maps", "item-glom_maps", "tables"] + [f"item-tab{i}" for i in range(5)]
    return "<!doctype html><html><body>" + "".join(f'<p id="{i}">x</p>' for i in ids) + "</body></html>\n"


@pytest.fixture
def rb(tmp_path):
    return make(tmp_path)


class Doc(HTMLParser):
    """The ids, links, pictures and scripts of a page."""

    def __init__(self, text):
        super().__init__()
        self.ids, self.hrefs, self.imgs, self.srcs, self.inline = [], [], [], [], 0
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.append(a["id"])
        if tag == "a" and "href" in a:
            self.hrefs.append(a["href"])
        if tag == "img":
            self.imgs.append(a.get("src"))
        if tag == "script":
            if "src" in a:
                self.srcs.append(a["src"])
            else:
                self.inline += 1


def front(root):
    return F.page(root)


def section(html, sid):
    start = html.index(f'<section id="{sid}">')
    return html[start:html.index("</section>", start)]


def below_the_bar(html):
    """The page without its top bar (the bar is the same on every page)."""
    return re.sub(r'<nav class="topbar">.*?</nav>', "", html, flags=re.S)


def text_of(html):
    """The words of a piece of a page, without tags, styles and scripts."""
    html = re.sub(r"<(style|script)\b.*?</\1>", "", html, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).replace(" .", ".").replace("&lt;", "<") \
        .replace("&gt;", ">").replace("&#x27;", "'")


def shared_assertions(text):
    """What every generated page keeps: nothing of this computer, no date or time, nothing from the internet."""
    for bad in ("/Users/", "/private/", "/home/", "/var/folders"):
        assert bad not in text
    assert not re.search(r"\b20\d\d-\d\d-\d\d\b", text)
    assert not re.search(r"\b\d{1,2}:\d\d(:\d\d)?\b", text_of(text))
    assert not re.search(r"\b\d{1,2} (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) 20\d\d", text)
    assert "http" not in text.replace("http-equiv", "")


def first_cell(root):
    nb = json.loads((root / NBS).read_text(encoding="utf-8"))
    return "".join(nb["cells"][0]["source"]), nb


# ---------------------------------------------------------------- 1. the Front page, top to bottom

def test_the_parts_in_order_and_nothing_of_the_old_page(rb):
    html = front(rb)
    body = below_the_bar(html)
    assert "<h1>Three models of one kidney section</h1>" in html
    assert "Compares three models on five glomeruli and an infiltrate. t12-f48 wins with 0.467." in text_of(body)
    places = [body.index(f'<section id="{s}">') for s in ("asked", "findings", "steps", "again", "ask")]
    assert places == sorted(places)
    for gone in ("status-box", "cache/status.js", "guide.html", 'id="figures"', 'id="tables"', 'id="notebooks"',
                 'id="items"', 'id="judgements"', 'id="where"', "made by", "Judgement file", "README.md"):
        assert gone not in html, gone
    assert 'aria-current="page">Front page</a>' in html
    assert '<a href="prompt.html">Prompt</a><a href="summary/results/report.html">Report</a>' in html


def test_what_was_asked(rb):
    part = section(front(rb), "asked")
    assert '<h2>What was asked <span class="label">(reconstructed after the fact)</span></h2>' in part
    assert "<li>One kidney section.</li>" in part and "<li>Compare <strong>three</strong> models.</li>" in part
    assert "Given to Codex." in text_of(part)
    # the reader is told that the prompt is a thing to use again, with the link inside the sentence
    assert ('To ask the same of your own data, copy <a href="prompt.html">the full prompt</a> and change the '
            "dataset and the names in it.") in part
    assert "<blockquote>" not in part                              # with bullets the prompt itself is not repeated


@pytest.mark.parametrize("written", ["'2026-11-21'", "2026-11-21", "2026-11-21 10:30:00"])
def test_the_prompt_date_quoted_or_not(rb, written):
    """YAML reads an unquoted date as a date object; another agent will often write it without quotes."""
    meta = (rb / "runbook.yaml").read_text(encoding="utf-8")
    (rb / "runbook.yaml").write_text(meta.replace("  agent: Codex\n", f"  agent: Codex\n  date: {written}\n"),
                                     encoding="utf-8")
    assert Context(rb).prompt["date"] == "2026-11-21"
    assert "Given to Codex on 21 Nov 2026." in text_of(section(front(rb), "asked"))
    assert "Given to Codex on 21 Nov 2026." in text_of(PP.page(rb))


def test_without_bullets_the_prompt_itself_is_shown(rb):
    meta = (rb / "runbook.yaml").read_text(encoding="utf-8")
    start, end = meta.index("prompt:"), meta.index("datasets:")
    (rb / "runbook.yaml").write_text(meta[:start] + meta[end:], encoding="utf-8")
    assert Context(rb).prompt["files"] == ["prompts/compare.md"]
    part = section(front(rb), "asked")
    assert "<h2>What was asked</h2>" in part and "<li>" not in part
    quote = part[part.index("<blockquote>"):part.index("</blockquote>")]
    assert "Use this dataset: s3://bucket/kidney/catalog.yaml" in quote
    assert "<p>(i) how well each model does;</p>" in quote and "<p>(ii) how similar they are.</p>" in quote
    assert "Compare three models" not in quote and "That is all." not in quote       # the quoted part is the prompt
    assert 'copy <a href="prompt.html">the full prompt</a>' in part
    # a long prompt: its first paragraph, and the reader is told that there is more
    long = "> " + "First paragraph of the prompt. " * 5 + "\n>\n> " + "word " * 400 + "\n"
    (rb / "prompts" / "compare.md").write_text(long, encoding="utf-8")
    part = section(front(rb), "asked")
    assert part.count("First paragraph of the prompt.") == 5 and "word word" not in part
    assert "The prompt goes on." in text_of(part)
    (rb / "prompts" / "compare.md").unlink()
    part = section(front(rb), "asked")
    assert "No prompt is saved with this Runbook yet." in part and "prompt.html" not in part


def test_findings_quote_the_numbers_of_the_report(rb):
    part = section(front(rb), "findings")
    words = text_of(part)
    assert "Yes: t12-f48, with mean F1 0.467 against 0.001." in words
    assert "No: (see the Report)." in words                         # a number the Report does not hold
    assert ('“<a href="summary/results/report.html#item-fig00">Figure fig00 &lt;of&gt; the Report</a>”'
            in part)                                                # a title is text, never HTML
    assert ('“<a href="summary/results/report.html#claim-c_inf">(b)(i) Immune infiltrate: is there a clear '
            "winner?</a>”") in part
    assert part.count('class="badge supported">Supported') == 4
    assert 'class="badge partial">Partial' in part and 'class="badge open">Open' in part
    # the words of a status are those of the Report, and each status shown is explained once
    import importlib
    RD = importlib.import_module("cartoagent.report.render")
    assert RD.STATUS_LABEL is P.STATUS_LABEL and "refuted" not in F.CSS
    assert ("Supported: the agent checked the statement against the tables behind it. Partial: the tables back "
            "only part of the statement. Open: not settled yet.") in words
    assert "Not supported:" not in words
    # the Names table of the fixture holds draft names
    assert "The names of factors and clusters on the figures are drafts" in words
    assert "<h3>(iii) Advantages and disadvantages</h3>" in part
    assert "<strong>t12-f48.</strong> Finest view; F1 0.467." in part
    assert '<a href="summary/results/report.html">The Report</a> has the figures and the evidence' in part


def test_a_figure_with_a_short_name_is_named_by_it_inside_a_sentence(rb):
    words = (rb / "summary" / "claims.yaml").read_text(encoding="utf-8")
    (rb / "summary" / "claims.yaml").write_text(
        words.replace("  fig00:\n    title: 'Figure fig00 <of> the Report'\n",
                      "  fig00:\n    title: 'Figure fig00 <of> the Report'\n    short: the infiltrate dot plot\n"),
        encoding="utf-8")
    part = section(front(rb), "findings")
    assert 'See <a href="summary/results/report.html#item-fig00">the infiltrate dot plot</a>.' in part
    assert "Figure fig00" not in part
    assert asks_of(front(rb))[0] == ("Which notebook made the infiltrate dot plot?",
                                     "In the Runbook kidney-like, which notebook made the infiltrate dot plot?")
    RC.update(rb)
    names = (rb / "names" / "kidney-sc.t12-f48.tsv")
    names.write_text(names.read_text(encoding="utf-8").replace("draft", "approved"), encoding="utf-8")
    assert "are drafts" not in front(rb)                           # no draft name: nothing is said about drafts


def exported(rb, round_no, numbers, words=None):
    """A round of the Report as `report export` saves it: the numbers, and the copy of claims.yaml."""
    history = rb / "summary" / "results" / "report" / "history"
    history.mkdir(parents=True, exist_ok=True)
    (history / f"round-{round_no:03d}.json").write_text(
        json.dumps({"round": round_no, "numbers": {k: {"display": v} for k, v in numbers.items()}}), encoding="utf-8")
    if words is None:
        words = (rb / "summary" / "claims.yaml").read_text(encoding="utf-8")
    (history / f"round-{round_no:03d}.spec.yaml").write_text(words, encoding="utf-8")


def test_words_and_numbers_come_from_the_same_export(rb):
    """Once a Report exists, the Front page and the first cell of the Report notebook show its words with its
    numbers, whatever claims.yaml and sources.json hold now (a Draft may be waiting)."""
    exported(rb, 1, {"t0_n": "0.111", "n0_0": "0.001"})
    exported(rb, 2, {"t0_n": "0.467", "n0_0": "0.001"})
    ctx = Context(rb)
    assert ctx.round["round"] == 2 and ctx.numbers == {"t0_n": "0.467", "n0_0": "0.001"}
    said = "Yes: t12-f48, with mean F1 0.467 against 0.001."
    assert said in text_of(section(front(rb), "findings"))
    # the claim is reworded, its status changed, a step reworded and a number changed; a Draft is exported
    words = (rb / "summary" / "claims.yaml").read_text(encoding="utf-8")
    (rb / "summary" / "claims.yaml").write_text(
        words.replace("Yes: t12-f48, with", "REWORDED, t12-f48 is ahead, with")
        .replace("- id: c_inf\n  title: '(b)(i) Immune infiltrate: is there a clear winner?'\n  status: supported",
                 "- id: c_inf\n  title: '(b)(i) Immune infiltrate: is there a clear winner?'\n  status: open")
        .replace("'Infiltrate: mean F1", "'NEW WORDS: mean F1"), encoding="utf-8")
    entries = [dict(e, display="0.300") if e.get("id") == "t0_n" else e for e in sources()["entries"]]
    P.write_text(rb / P.SOURCES_FILE, P.sources_text({"entries": entries}))
    (rb / "summary" / "results" / "report.draft.html").write_text("<html></html>", encoding="utf-8")
    part = section(front(rb), "findings")
    assert said in text_of(part) and "REWORDED" not in part and "0.300" not in part
    assert part.count('class="badge supported">Supported') == 4
    steps = text_of(section(front(rb), "steps"))
    assert "Infiltrate: mean F1 0.467 for t12-f48." in steps and "NEW WORDS" not in steps
    assert "NEW WORDS" not in RC.block(Context(rb)) and "mean F1 0.467 for t12-f48" in RC.block(Context(rb))
    # a number the Report does not hold is never taken from the Draft's file
    exported(rb, 2, {"n0_0": "0.001"}, words=words)
    assert "with mean F1 (see the Report) against 0.001" in text_of(section(front(rb), "findings"))
    # the next Report: its words and its numbers
    exported(rb, 3, {"t0_n": "0.300", "n0_0": "0.001"})
    assert "REWORDED, t12-f48 is ahead, with mean F1 0.300 against 0.001." in text_of(section(front(rb), "findings"))
    # a round whose copy of the words is missing does not count
    exported(rb, 4, {"t0_n": "0.9"})
    (rb / "summary" / "results" / "report" / "history" / "round-004.spec.yaml").unlink()
    assert Context(rb).round["round"] == 3


def test_before_the_first_report_the_numbers_come_from_the_tracked_file_then_the_working_files(rb):
    entries = [dict(e, display=None) if e.get("kind") == "number" else e for e in sources()["entries"]]
    P.write_text(rb / P.SOURCES_FILE, P.sources_text({"entries": entries}))
    assert Context(rb).numbers == {}
    layout.cache_dir(rb / "summary")                       # <runbook>/cache/summary, reached by summary/cache
    (rb / "summary" / "cache" / "summary.collected.json").write_text(json.dumps({"numbers": {
        "t0_n": {"display": "0.5", "error": None}, "n0_0": {"display": "9", "error": "gone"}}}), encoding="utf-8")
    (rb / "summary" / "claims.checked.json").write_text(json.dumps({"claims": {"c_inf": {"checks": [
        {"numbers": {"t0_n": {"display": "0.4"}, "n0_0": {"display": "0.002"}}}]}}}), encoding="utf-8")
    assert Context(rb).numbers == {"t0_n": "0.5", "n0_0": "0.002"}
    P.write_text(rb / P.SOURCES_FILE, P.sources_text(sources()))
    assert Context(rb).numbers["t0_n"] == "0.467"


def test_the_steps_in_the_order_of_a_run_the_report_notebook_first(rb):
    part = section(front(rb), "steps")
    words = text_of(part)
    assert "Start here: the Report notebook." in words
    opened = re.findall(r"cartoagent notebook open (\S+?)</code>", part)
    assert opened[0] == NBS and len(opened) == 11
    assert opened.index(nb_of("03-region-tables")) < opened.index(nb_of("04-scores")) < opened.index(NB7)
    assert '<span class="n">04</span><b>Scores: how well the labels fit</b>' in part     # the number once
    assert "Infiltrate: mean F1 0.467 for t12-f48." in words
    assert '“<a href="summary/results/report.html#item-regions">The regions</a>”' in part
    assert "<b>Display item 01-glom-panel</b>" in part
    assert 'href="common/' not in part and 'href="summary/notebooks' not in part     # no link to a notebook
    assert "in the folder that holds this page (<code>kidney-like</code>)" in part


def test_every_command_is_written_for_the_runbook_folder(rb):
    """One form for all the lines a reader copies: typed in the Runbook folder, so none names the Runbook."""
    html = below_the_bar(front(rb))
    lines = re.findall(r'<code class="copyline">(cartoagent [^<]+)</code>', html.split("<footer", 1)[0])
    assert len(lines) == 14 and not [line for line in lines if "--runbook" in line]
    # the one line that names the Runbook: the command of the note about notebooks that were never run, which
    # is also pasted where the agent works
    never_ran(rb / NB7)
    html = below_the_bar(front(rb))
    lines = re.findall(r'<code class="copyline">(cartoagent [^<]+)</code>', html.split("<footer", 1)[0])
    assert [line for line in lines if "--runbook" in line] == [
        "cartoagent notebook run --out-of-date --all --runbook kidney-like"]


def _needs(rb, unit, needs, makes):
    nb = json.loads((rb / nb_of(unit)).read_text(encoding="utf-8"))
    nb["cells"][1]["source"] = [decl(needs, makes)]
    (rb / nb_of(unit)).write_text(json.dumps(nb), encoding="utf-8")


def test_makers_come_before_readers_whatever_the_folder_order(rb):
    _needs(rb, "08-radial", ["dataset:kidney-sc"], ["results/radial.tsv"])
    _needs(rb, "01-regions", ["../../common/08-radial/results/radial.tsv"],
           ["results/glom.geojson", "results/regions.png"])
    order = Context(rb).run_order()
    assert order.index(nb_of("08-radial")) < order.index(nb_of("01-regions")) < order.index(nb_of("02-annotation-"
                                                                                                  "evidence"))
    assert order[-1] == NBS
    # a loop does not stop the order: the notebooks of the loop keep the order of their folders
    _needs(rb, "08-radial", ["../../common/01-regions/results/glom.geojson"], ["results/radial.tsv"])
    order = Context(rb).run_order()
    assert len(order) == 11 and order.index(nb_of("01-regions")) < order.index(nb_of("08-radial"))


def asks_of(html):
    """[(the sentence as the list shows it, the sentence its control copies)] of "Things to ask the agent"."""
    import html as H
    part = html if html.lstrip().startswith('<section id="ask"') else section(html, "ask")
    found = re.findall(r'<li><span class="copy"><span class="copyshown">(.*?)</span><button type="button" '
                       r'class="copybtn" hidden>copy</button><span class="copysaid" aria-live="polite"></span>'
                       r'<span class="copyline" hidden>(.*?)</span></span></li>', part, flags=re.S)
    return [(H.unescape(re.sub(r"<[^>]+>", "", shown)), H.unescape(full)) for shown, full in found]


def test_run_it_again_and_things_to_ask(rb):
    again = section(front(rb), "again")
    for line in ("cartoagent notebook run --all", "cartoagent report export", "cartoagent notebook status"):
        assert f'<code class="copyline">{line}</code>' in again
    assert "Says which notebooks are out of date." in again
    assert "Type these in a terminal, in the folder that holds this page." in again
    marked = section(front(rb), "ask")
    ask = text_of(marked)
    assert "docs/guides/working-with-an-agent.md" in ask
    assert marked.index(F.GUIDE_OPEN) < marked.index("docs/guides/") < marked.index(F.GUIDE_CLOSE)
    # the words every sentence starts with are said once, above the list
    assert "Start each with: <b>In the Runbook kidney-like,</b>" in marked
    assert marked.index("Start each with:") < marked.index("<ul")
    pairs = asks_of(front(rb))
    start = "In the Runbook kidney-like, "
    assert 3 <= len(pairs) <= 6
    # the list shows each sentence without these words, with a capital first letter; the control copies it whole
    assert [shown for shown, _ in pairs] == [
        "Which notebook made the figure “Figure fig00 <of> the Report”?",
        "Show me the numbers behind the finding “(b)(i) Immune infiltrate: is there a clear winner?”.",
        f"Walk me through {pairs[2][1].split('through ', 1)[1]}",
        "What is out of date?"]
    for shown, full in pairs:
        assert full == start + shown[0].lower() + shown[1:]
        assert "In the Runbook" not in shown
    assert pairs[2][1].endswith(".ipynb, one step at a time.")


def test_asks_of_runbook_yaml_with_or_without_the_words_that_name_the_runbook(rb):
    """`asks:` may be written with "In the Runbook NAME," or without: the list is the same, and the control
    copies the sentence with these words in front."""
    kept = (rb / "runbook.yaml").read_text(encoding="utf-8")
    start = "In the Runbook kidney-like, "
    (rb / "runbook.yaml").write_text(
        kept + f"asks:\n- '{start}why is factor 27 mixed?'\n- '{start}what is out of date?'\n", encoding="utf-8")
    with_words = section(front(rb), "ask")
    assert asks_of(with_words) == [("Why is factor 27 mixed?", start + "why is factor 27 mixed?"),
                                   ("What is out of date?", start + "what is out of date?")]
    assert "Start each with: <b>In the Runbook kidney-like,</b>" in with_words
    assert "which notebook made" not in with_words                 # the sentences of the page are not added
    (rb / "runbook.yaml").write_text(
        kept + "asks:\n- Why is factor 27 mixed?\n- What is out of date?\n", encoding="utf-8")
    assert section(front(rb), "ask") == with_words                 # the same page either way
    # some with the words and some without; a name or a short form at the start keeps its capital letter
    (rb / "runbook.yaml").write_text(
        kept + f"asks:\n- '{start}Why is factor 27 mixed?'\n- IgA deposits, where are they?\n"
               "- F1 of the infiltrate, please.\n", encoding="utf-8")
    assert asks_of(front(rb)) == [("Why is factor 27 mixed?", start + "Why is factor 27 mixed?"),
                                  ("IgA deposits, where are they?", start + "IgA deposits, where are they?"),
                                  ("F1 of the infiltrate, please.", start + "F1 of the infiltrate, please.")]
    # with scripts turned off the control is hidden and the sentence copied is not shown twice
    part = section(front(rb), "ask")
    assert part.count('<button type="button" class="copybtn" hidden>copy</button>') == 3
    assert part.count('<span class="copyline" hidden>') == 3
    assert F.split_ask("in the runbook KIDNEY-LIKE ,  what now?", "kidney-like")[0] == "What now?"


def test_every_local_link_resolves_and_none_goes_to_a_notebook(rb):
    res = W.write_all(rb)
    assert res["problems"] == []
    for page in (P.FRONT_PAGE, P.PROMPT_PAGE):
        html = (rb / page).read_text(encoding="utf-8")
        doc = Doc(html)
        assert doc.srcs == [] and doc.imgs == []
        for address in doc.hrefs:
            assert "://" not in address and not address.startswith("/")
            path, _, place = address.partition("#")
            assert path in (P.FRONT_PAGE, P.PROMPT_PAGE, P.REPORT_PAGE), address
            assert (rb / path).is_file(), address
            if place:
                assert place in Doc((rb / path).read_text(encoding="utf-8")).ids, address


def test_without_a_report_there_are_no_findings_and_nothing_links_to_it(tmp_path):
    """Before the first Report the page keeps its parts, and says that there are no findings yet: the claims of
    claims.yaml are not shown as findings until a Report holds them."""
    root = make(tmp_path, report=False)
    html = below_the_bar(front(root))
    assert "report.html" not in html
    part = section(html, "findings")
    assert "No findings yet. No Report has been exported yet. To export it, type this in a terminal" in text_of(part)
    assert '<code class="copyline">cartoagent report export</code>' in part
    assert "Yes: t12-f48" not in html and "badge supported" not in html and "Advantages" not in html
    assert '<span class="off" title="The Report is not written yet">Report</span>' in front(root)
    # a Draft report that was not written from claims.yaml as it is now: its words are not on record, so they
    # are not shown; the page links the Draft and says what to type
    (root / "summary" / "results" / "report.draft.html").write_text("<html></html>", encoding="utf-8")
    part = section(front(root), "findings")
    assert 'A Draft report is waiting to be read: <a href="summary/results/report.draft.html">open it</a>' in part
    assert "The wording of the findings was changed after the Draft report was written" in part
    assert "Yes: t12-f48" not in part
    no_folder_names(part)
    # the steps still say what each notebook found
    assert "Infiltrate: mean F1 0.467 for t12-f48." in text_of(section(front(root), "steps"))


def test_the_draft_line_appears_when_the_draft_file_exists(rb):
    exported(rb, 1, {"t0_n": "0.467", "n0_0": "0.001"})
    assert "report.draft.html" not in front(rb)
    (rb / "summary" / "results" / "report.draft.html").write_text("<html></html>", encoding="utf-8")
    part = section(front(rb), "findings")
    assert ('A Draft report with newer results is waiting to be read: '
            '<a href="summary/results/report.draft.html">open it</a>. Quote only the Report') in part
    no_folder_names(part)
    assert "Yes: t12-f48, with mean F1 0.467 against 0.001." in text_of(part)       # the findings of the Report


def test_a_report_whose_round_is_not_on_record_is_not_guessed_from_a_draft(rb):
    """The history folder was deleted and a Draft waits: claims.yaml and sources.json hold what the Draft says,
    and nothing says what the Report says. The page does not show the Draft's words as findings."""
    (rb / "summary" / "results" / "report.draft.html").write_text("<html></html>", encoding="utf-8")
    ctx = Context(rb)
    assert ctx.words_unknown and ctx.claims == [] and ctx.numbers == {} and ctx.steps == {}
    part = section(front(rb), "findings")
    assert '<a href="summary/results/report.html">The Report</a> has the findings.' in part
    assert '<a href="summary/results/report.draft.html">open it</a>' in part
    assert "A Draft report with newer results is waiting to be read:" in part
    assert "To write the Draft report again, type this in a terminal" in text_of(part)
    assert '<code class="copyline">cartoagent report export</code>' in part
    no_folder_names(part)
    assert "Yes: t12-f48" not in part and "0.467" not in front(rb).split('<section id="asked">')[1]
    (rb / "summary" / "results" / "report.draft.html").unlink()
    assert not Context(rb).words_unknown and "Yes: t12-f48" in section(front(rb), "findings")


def no_folder_names(part):
    """The Findings part is written for a scientist: it names no folder and no file of the Runbook in its words
    (a link may point to one)."""
    said = text_of(part)
    for word in ("summary/", "results/", "history", "claims.yaml", "sources.json", ".json", "round-"):
        assert word not in said, word


def drafted(root, pending=False):
    """A Draft report as `report export` leaves it: the page, and the checksum of claims.yaml as it was read, in
    the Draft's Record (or, with `pending`, in the working file the export writes before the page)."""
    claims = hashlib.sha256((root / "summary" / "claims.yaml").read_bytes()).hexdigest()
    if pending:
        layout.cache_dir(root / "summary")
        (root / "summary" / "cache" / "report.pending.json").write_text(
            json.dumps({"claims_sha256": claims}), encoding="utf-8")
    else:
        (root / "summary" / "results" / "report.draft.report.provenance.json").write_text(
            json.dumps({"inputs": {"files": [{"file": "summary/claims.yaml", "sha256": claims}]}}), encoding="utf-8")
    (root / "summary" / "results" / "report.draft.html").write_text(
        report_page().replace("<body>", "<body><!-- draft -->"), encoding="utf-8")


@pytest.mark.parametrize("pending", [False, True])
def test_the_findings_of_a_first_draft_are_shown_marked_as_a_draft(tmp_path, pending):
    """No Report yet, and a Draft report written from claims.yaml as it is now: a first-time reader still learns
    what was found. Every finding carries "Draft" in place of its status, a note says that the findings are not
    checked, and every link goes to the Draft report."""
    root = make(tmp_path, report=False)
    drafted(root, pending=pending)
    ctx = Context(root)
    assert ctx.draft_shown and not ctx.words_unknown and ctx.round is None
    html = front(root)
    part = section(html, "findings")
    said = text_of(part)
    assert "These findings are a draft." in said and "Do not quote them yet." in said
    assert "Yes: t12-f48, with mean F1 0.467 against 0.001." in said             # the numbers of the same export
    assert part.count('<span class="badge">Draft</span>') == len(ctx.claims) > 0
    assert "badge supported" not in part and "Supported:" not in said
    assert "The last Report" not in part
    assert '<a href="summary/results/report.draft.html">The Draft report</a> has the figures' in part
    assert "report.html" not in below_the_bar(html)                # nothing links to a Report that is not there
    no_folder_names(part)
    doc = Doc(part)
    assert doc.hrefs and all(h.split("#")[0] == "summary/results/report.draft.html" for h in doc.hrefs)
    # the wording changes after the Draft was written: the Draft's words are no longer on record
    words = root / "summary" / "claims.yaml"
    words.write_text(words.read_text(encoding="utf-8").replace("Yes: t12-f48, with", "REWORDED, with"),
                     encoding="utf-8")
    assert not Context(root).draft_shown
    part = section(front(root), "findings")
    assert "REWORDED" not in part and "Yes: t12-f48" not in part and "No findings yet." in part
    assert 'A Draft report is waiting to be read: <a href="summary/results/report.draft.html">open it</a>' in part


def test_draft_findings_take_their_numbers_from_the_export_only(tmp_path):
    """The numbers beside the Draft's words are those the export wrote, never those of an earlier run or check."""
    root = make(tmp_path, report=False, with_sources=False)
    layout.cache_dir(root / "summary")
    (root / "summary" / "cache" / "summary.collected.json").write_text(
        json.dumps({"numbers": {"t0_n": {"display": "0.999", "error": None}}}), encoding="utf-8")
    drafted(root)
    said = text_of(section(front(root), "findings"))
    assert "0.999" not in said and "with mean F1 (see the Report) against" in said


def test_a_draft_beside_a_report_whose_round_is_not_on_record(rb):
    """A Report page without its round on record, and a Draft written from claims.yaml as it is now: the Draft's
    findings are shown as a draft, and the note links the last Report."""
    drafted(rb)
    ctx = Context(rb)
    assert ctx.draft_shown and not ctx.words_unknown
    part = section(front(rb), "findings")
    assert "These findings are a draft." in part
    assert 'The <a href="summary/results/report.html">last Report</a> was written from older results.' in part
    no_folder_names(part)
    # with the Report's round on record, the Report's findings stay, and the Draft is only linked
    exported(rb, 1, {"t0_n": "0.467", "n0_0": "0.001"})
    assert not Context(rb).draft_shown
    part = section(front(rb), "findings")
    assert "These findings are a draft." not in part and 'class="badge supported">Supported' in part
    assert "A Draft report with newer results is waiting to be read:" in part


def bar_of(html):
    return re.search(r'<nav class="topbar">.*?</nav>', html, flags=re.S).group(0)


# ---------------------------------------------------------------- notebooks that were never run; a page that
#                                                                  is not the Report

RUN_THEM = '<code class="copyline">cartoagent notebook run --out-of-date --all --runbook kidney-like</code>'


def test_the_fixture_holds_its_outputs_and_the_page_says_nothing_of_runs(rb):
    ctx = Context(rb)
    assert ctx.not_run == [] and ctx.never_run == [] and ctx.report_by_export is None
    assert all(st and st["ok"] for st in ctx.stored.values()) and len(ctx.stored) == 11
    html = front(rb)
    assert 'id="notrun"' not in html and "never run" not in html and "badge notrun" not in html
    assert "Not confirmed" not in html and "not written by report export" not in html


def test_notebooks_that_were_never_run_are_said_at_the_top_and_beside_each(tmp_path):
    """What an agent delivered that wrote its notebooks with a script and never ran them: the page says so
    first, marks each such notebook, and shows no finding as settled."""
    root = make(tmp_path, run=False)
    ctx = Context(root)
    assert len(ctx.not_run) == len(ctx.never_run) == 11
    html = front(root)
    head = html[html.index("<h1>"):html.index('<section id="asked">')]
    assert ("11 of 11 notebooks were never run: their files hold no outputs, and the results below were not made "
            "by them. To run them:") in text_of(head)
    assert RUN_THEM in head and head.index('id="notrun"') < head.index('class="answer"')
    steps = section(html, "steps")
    assert steps.count('<span class="badge notrun">not run</span>') == 11
    assert '<b>Start here: the Report notebook.</b><span class="badge notrun">not run</span>' in steps
    assert ('<span class="n">04</span><b>Scores: how well the labels fit</b>'
            '<span class="badge notrun">not run</span>') in steps
    # the findings: their words, none with a status, under a note that says why
    part = section(html, "findings")
    said = text_of(part)
    assert "These findings are not confirmed." in said and "see the note at the top of this page" in said
    assert "Do not quote them until the notebooks have been run and the Report has been exported again." in said
    assert "Yes: t12-f48, with mean F1 0.467 against 0.001." in said
    assert part.count('<span class="badge">Not confirmed</span>') == len(ctx.claims) == 6
    assert "badge supported" not in html and "badge partial" not in html and "Supported:" not in said
    no_folder_names(part)
    # a number that could not be collected says why
    assert "No: (not collected: the Report notebook has not been run)." in said and "(see the Report)" not in html
    assert "(see the Report)" not in RC.block(ctx)
    shared_assertions(html)
    assert front(root) == html                                      # the same files, the same bytes
    # the same on a copy of the folder: nothing of this computer is read
    import shutil
    shutil.copytree(root, tmp_path / "copy" / "rb")
    assert front(tmp_path / "copy" / "rb") == html


def test_one_notebook_that_was_never_run_among_others(rb):
    never_ran(rb / NB7)
    html = front(rb)
    head = text_of(html[html.index("<h1>"):html.index('<section id="asked">')])
    assert ("1 of 11 notebooks was never run: its file holds no outputs, and the results below were not made by "
            "it. To run it:") in head
    assert RUN_THEM in html
    steps = section(html, "steps")
    assert steps.count("badge notrun") == 1
    assert '<b>Flows and dot plots: the layers</b><span class="badge notrun">not run</span>' in steps
    part = section(html, "findings")
    assert "These findings are not confirmed." in part and "badge supported" not in part
    # the Report notebook holds its outputs, so a number it did not collect is said as before
    assert "No: (see the Report)." in text_of(part)
    # run again, the page is as it was
    ran(rb / NB7)
    NB.write_runfile(rb / NB7, [])
    assert "never run" not in front(rb) and 'class="badge supported">Supported' in front(rb)


def test_cells_without_a_stored_output_and_a_notebook_edited_after_its_run(rb):
    """A notebook that ran and lost the output of a step (cleared in an editor, or run one cell at a time) is
    marked "outputs missing". One that ran and was edited afterwards still holds its outputs: that it is out of
    date is said by `notebook status` and by the next export, not here."""
    path = rb / nb_of("04-scores")
    nb = json.loads(path.read_text(encoding="utf-8"))
    nb["cells"][3]["outputs"], nb["cells"][3]["execution_count"] = [], None
    path.write_text(json.dumps(nb), encoding="utf-8")
    ctx = Context(rb)
    assert ctx.not_run == [nb_of("04-scores")] and ctx.never_run == []
    html = front(rb)
    head = html[html.index("<h1>"):html.index('<section id="asked">')]
    assert ("1 of 11 notebooks does not hold the outputs of a run: some of the cells have no stored output, so "
            "the results below cannot be checked against it. To run it:") in text_of(head)
    assert RUN_THEM in head                 # always the one command: it runs every notebook without outputs
    steps = section(html, "steps")
    assert steps.count("badge notrun") == 1 and '<span class="badge notrun">outputs missing</span>' in steps
    assert "These findings are not confirmed." in section(html, "findings")
    # edited after its run: every cell still holds what it printed
    ran(path)
    nb = json.loads(path.read_text(encoding="utf-8"))
    nb["cells"][3]["source"] = [nb["cells"][3]["source"][0] + "  # edited"]
    path.write_text(json.dumps(nb), encoding="utf-8")
    ctx = Context(rb)
    assert not ctx.stored[nb_of("04-scores")]["ok"] and ctx.not_run == []
    assert "badge notrun" not in front(rb) and "Not confirmed" not in front(rb)
    # run with --no-save: the run is on record, its outputs are not in the file. The same list as the checks
    ran(path, clean=True)
    rf = path.with_name(path.stem + ".run.json")
    obj = json.loads(rf.read_text(encoding="utf-8"))
    obj["clean"]["outputs_saved"] = False
    rf.write_text(json.dumps(obj), encoding="utf-8")
    from cartoagent import runbook
    ctx = Context(rb)
    assert ctx.not_run == [nb_of("04-scores")] == [rel for rel, _ in runbook.without_outputs(rb)]
    assert ctx.not_run_required == ctx.not_run and "These findings are not confirmed." in front(rb)


def test_a_notebook_that_nothing_reads_and_was_never_run_leaves_the_findings_as_they_are(rb):
    """An exploration notebook without outputs is said at the top and beside the notebook, and counted. Nothing
    in the Report rests on it, so no finding turns "Not confirmed" and no number "(not collected ...)"."""
    before = front(rb)
    write_unit(rb, "09-try", "A try", [], ["results/try.tsv"])
    never_ran(rb / nb_of("09-try"))
    ctx = Context(rb)
    assert ctx.required[nb_of("09-try")] is False and ctx.required[NB7] is True
    assert ctx.not_run == ctx.never_run == [nb_of("09-try")] and ctx.not_run_required == []
    html = front(rb)
    head = html[html.index("<h1>"):html.index('<section id="asked">')]
    assert ("1 of 12 notebooks was never run: its file holds no outputs. Nothing reads what it makes, so nothing "
            "in the Report rests on it. To run it:") in text_of(head)
    assert RUN_THEM in head and "results below" not in text_of(head)
    steps = section(html, "steps")
    assert steps.count("badge notrun") == 1 and '<b>A try</b><span class="badge notrun">not run</span>' in steps
    part = section(html, "findings")
    assert part == section(before, "findings")
    assert "Not confirmed" not in html and "Do not quote" not in html and "(not collected" not in html
    assert 'class="badge supported">Supported' in part
    # cells without a stored output in such a notebook: the same, in its own words
    ran(rb / nb_of("09-try"), clean=True)
    nb = json.loads((rb / nb_of("09-try")).read_text(encoding="utf-8"))
    nb["cells"][3]["outputs"] = []
    (rb / nb_of("09-try")).write_text(json.dumps(nb), encoding="utf-8")
    html = front(rb)
    assert ("1 of 12 notebooks does not hold the outputs of a run: its file shows the code without all of what "
            "it gave. Nothing reads what it makes, so nothing in the Report rests on it. To run it:") in text_of(html)
    assert '<span class="badge notrun">outputs missing</span>' in html and "Not confirmed" not in html
    # with a required notebook also on the list, the findings are not confirmed
    never_ran(rb / NB7)
    assert "These findings are not confirmed." in front(rb)


def test_a_new_runbook_whose_notebooks_were_not_run_yet(tmp_path):
    """Before any result: the note says what to run and speaks of no results."""
    root = make(tmp_path, report=False, run=False)
    html = front(root)
    head = text_of(html[html.index("<h1>"):html.index('<section id="asked">')])
    assert "11 of 11 notebooks were never run: their files hold no outputs. To run them:" in head
    assert "results below" not in head
    assert "No findings yet." in section(html, "findings") and "Not confirmed" not in html


def record_of(root, command, export=False):
    """The Record of the Report page as `report export` or `report build SPEC --out ...` leaves it."""
    inputs = {"claims": "summary/claims.yaml", "files": []} if export else \
        {"spec": "summary/local-render.yaml", "files": []}
    (root / "summary" / "results" / "report.report.provenance.json").write_text(
        json.dumps({"argv": command.split(), "inputs": inputs, "params": {"round": 1}}), encoding="utf-8")


BUILD = ("cartoagent report build summary/local-render.yaml --runbook kidney-like --out summary/results/report.html "
         "--no-cdn --no-history")


def test_a_page_that_report_export_did_not_write_is_not_called_the_report(rb):
    record_of(rb, "cartoagent --json report export", export=True)
    assert Context(rb).report_by_export is True
    assert '<a href="summary/results/report.html">The Report</a> has the figures' in front(rb)
    assert 'class="badge supported">Supported' in front(rb)
    record_of(rb, "cartoagent report export")                       # told by the command line alone as well
    assert Context(rb).report_by_export is True
    # written by `report build SPEC --out summary/results/report.html`: no notebook was checked
    record_of(rb, BUILD)
    assert Context(rb).report_by_export is False
    html = front(rb)
    part = section(html, "findings")
    said = text_of(part)
    assert ("These findings are not confirmed. The Report has not been written by cartoagent report export, so "
            "nothing has checked them against the notebooks. Do not quote them yet.") in said
    assert part.count('<span class="badge">Not confirmed</span>') == 6 and "badge supported" not in html
    assert ('There is no Report yet. In its place is <a href="summary/results/report.html">a page not written by '
            "report export</a>. It stands where the Report would be, but cartoagent did not check it against the "
            "notebooks. To write the Report, type this in a terminal, in the folder that holds this page: ") in part
    assert '<code class="copyline">cartoagent report export</code>' in part
    assert ">The Report</a>" not in html and "(see the Report)" not in html
    assert "No: (not collected: the Report has not been exported)." in said
    no_folder_names(part)
    assert '<span class="off" title="The Report is not written yet">Report</span>' in bar_of(html)
    # the Prompt page does not send the reader there either
    prompt = PP.page(rb)
    assert "report.html" not in prompt and "The results are on <a href=\"index.html\">the Front page</a>.</p>" \
        in prompt
    assert front(rb) == html
    # a Draft waits beside it
    drafted(rb)
    part = section(front(rb), "findings")
    assert ('<a href="summary/results/report.html">A page not written by report export</a> stands where the last '
            "Report would be.") in part and "last Report</a>" not in part
    # the next export writes the Report and its Record
    (rb / "summary" / "results" / "report.draft.html").unlink()
    record_of(rb, "cartoagent report export", export=True)
    assert "not written by report export" not in front(rb) and "Not confirmed" not in front(rb)
    assert "summary/results/report.html" in PP.page(rb)


def test_while_an_export_writes_the_pages_the_old_record_does_not_count(rb):
    """`report export` writes the pages before its Record. The Record on the disk is then still the one
    `report build` left; the working file the export wrote before the Report page says that this is an export."""
    import os
    results = rb / "summary" / "results"
    record_of(rb, BUILD)
    layout.cache_dir(rb / "summary")
    pending = rb / "summary" / "cache" / "report.pending.json"
    pending.write_text("{}", encoding="utf-8")
    t = 1_700_000_000
    os.utime(results / "report.report.provenance.json", (t, t))
    os.utime(pending, (t + 10, t + 10))
    os.utime(results / "report.html", (t + 20, t + 20))
    assert Context(rb).report_by_export is True
    # `report check` after a build writes the working file and no page: still not the Report
    os.utime(pending, (t + 30, t + 30))
    assert Context(rb).report_by_export is False
    # a build after an export: its Record is the newest of the three
    os.utime(pending, (t + 10, t + 10))
    os.utime(results / "report.report.provenance.json", (t + 40, t + 40))
    os.utime(results / "report.html", (t + 40, t + 40))
    assert Context(rb).report_by_export is False


def test_what_the_agent_delivered_never_run_and_built_by_another_command(tmp_path):
    """Both at once: the notebooks never ran and the page was written by `report build`."""
    root = make(tmp_path, run=False, with_sources=False)
    record_of(root, BUILD)
    html = front(root)
    assert "11 of 11 notebooks were never run:" in text_of(html) and RUN_THEM in html
    part = section(html, "findings")
    assert "badge supported" not in html and part.count("Not confirmed</span>") == 6
    assert "see the note at the top of this page" in part
    # there is no Report yet, so it is not exported "again"
    assert "until the notebooks have been run and the Report has been exported." in text_of(part)
    assert "exported again" not in html
    assert "a page not written by report export</a>" in part and ">The Report</a>" not in html
    assert text_of(part).count("(not collected: the Report notebook has not been run)") >= 2
    assert W.write_all(root)["problems"] == [] and W.check(root) == []
    assert (root / "index.html").read_text(encoding="utf-8") == front(root)


def test_the_bar_links_the_draft_report_while_its_findings_are_shown(rb, tmp_path):
    """The link in the bar goes to the page whose numbers the findings quote: the Draft report while the
    findings are the Draft's, the Report otherwise."""
    report = '<a href="summary/results/report.html">Report</a>'
    draft = '<a href="summary/results/report.draft.html">Draft report</a>'
    assert report in bar_of(front(rb)) and "Draft" not in bar_of(front(rb))
    # a Draft written from claims.yaml as it is now, and no round of the Report on record: the Draft's findings
    drafted(rb)
    assert Context(rb).draft_shown
    bar = bar_of(front(rb))
    assert draft in bar and "report.html" not in bar and ">Report<" not in bar
    # the Report's round on record: its findings are shown, and the bar links the Report again
    exported(rb, 1, {"t0_n": "0.467", "n0_0": "0.001"})
    bar = bar_of(front(rb))
    assert report in bar and "Draft" not in bar
    # no Report at all and a first Draft: the bar links the Draft, where it said that no Report is written
    root = make(tmp_path / "first", report=False)
    assert '<span class="off"' in bar_of(front(root))
    drafted(root)
    bar = bar_of(front(root))
    assert draft in bar and '<span class="off"' not in bar
    # the wording changed after the Draft was written: no findings are shown, and the bar is as without a Draft
    words = root / "summary" / "claims.yaml"
    words.write_text(words.read_text(encoding="utf-8").replace("Yes: t12-f48, with", "REWORDED, with"),
                     encoding="utf-8")
    bar = bar_of(front(root))
    assert "Draft" not in bar and '<span class="off" title="The Report is not written yet">Report</span>' in bar
    # the other pages keep their bar
    assert "Draft" not in S.top_bar("prompt.html", current="prompt")


def test_hostile_text_is_escaped(tmp_path):
    root = make(tmp_path)
    meta = (root / "runbook.yaml").read_text(encoding="utf-8")
    (root / "runbook.yaml").write_text(
        meta.replace("'Three models of one kidney section'", "'<script>alert(1)</script> [x](javascript:alert(2))'")
        .replace("One kidney section.", "<img src=x onerror=y>"), encoding="utf-8")
    words = (root / "summary" / "claims.yaml").read_text(encoding="utf-8")
    (root / "summary" / "claims.yaml").write_text(words.replace("Are the names outdated?", "<img src=x onerror=y>"),
                                                  encoding="utf-8")
    (root / "prompts" / "compare.md").write_text("<script>bad()</script> [x](javascript:y)\n", encoding="utf-8")
    for html in (front(root), PP.page(root)):
        assert "<script>alert" not in html and "<img src=x" not in html and 'href="javascript' not in html
        assert "<script>bad" not in html
    assert "&lt;script&gt;alert(1)" in front(root)


def test_a_local_dataset_path_is_never_printed(tmp_path):
    root = make(tmp_path, local=True)
    W.write_all(root)
    for page in (P.FRONT_PAGE, P.PROMPT_PAGE):
        text = (root / page).read_text(encoding="utf-8")
        assert LOCAL_DATA not in text and "run42" not in text


# ---------------------------------------------------------------- 2. the Prompt page

def test_the_prompt_page_shows_the_prompt_word_for_word(rb):
    html = PP.page(rb)
    assert "<title>Prompt: Three models of one kidney section</title>" in html
    assert ('<h1>Prompt: Three models of one kidney section <span class="label">(reconstructed after the fact)'
            "</span></h1>") in html
    assert "Given to Codex." in text_of(html)
    assert "<h2>Compare three models</h2>" in html
    quote = html[html.index("<blockquote>"):html.index("</blockquote>")]
    assert "Use this dataset: s3://bucket/kidney/catalog.yaml" in quote
    assert "<p>(i) how well each model does;</p>\n<p>(ii) how similar they are.</p>" in quote
    assert "<p>That is all.</p>" in html
    assert 'aria-current="page">Prompt</a>' in html
    assert "pre-line" not in html                                 # the lines of the file are not kept as they are
    assert re.findall(r'href="([^"]+)"', below_the_bar(html)) == ["index.html", "summary/results/report.html"]


WRAPPED = ("# Compare three models\n\n"
           "> Use this dataset: s3://bucket/kidney/catalog.yaml. It has five projections, of which three are\n"
           "> compared here, in two regions of the section.\n"
           ">\n"
           "> For each region separately, compare objectively:\n"
           "> (i) how well each model characterizes the key cell types and the gene programs that go\n"
           "> with them;\n"
           "> (ii) how similar the labels are;\n"
           "> (iii) the advantages of each model.\n"
           "> If there is a clear winner, say so.\n")


def test_a_hard_wrapped_prompt_is_not_wrapped_twice_and_its_points_stay_apart(rb):
    (rb / "prompts" / "compare.md").write_text(WRAPPED, encoding="utf-8")
    html = PP.page(rb)
    quote = html[html.index("<blockquote>"):html.index("</blockquote>")]
    paragraphs = re.findall(r"<p>(.*?)</p>", quote, flags=re.S)
    assert paragraphs == [
        "Use this dataset: s3://bucket/kidney/catalog.yaml. It has five projections, of which three are compared "
        "here, in two regions of the section.",
        "For each region separately, compare objectively:",
        "(i) how well each model characterizes the key cell types and the gene programs that go with them;",
        "(ii) how similar the labels are;",
        "(iii) the advantages of each model.",
        "If there is a clear winner, say so."]
    assert "\n" not in "".join(paragraphs)                         # no line break of the file is left in a paragraph


def test_the_prompt_can_be_copied_as_plain_text(rb):
    (rb / "prompts" / "compare.md").write_text(WRAPPED, encoding="utf-8")
    html = PP.page(rb)
    assert ("To ask the same of your own data, copy the prompt and change the dataset and the names in it."
            in text_of(html))
    assert '<button type="button" class="copybtn" hidden>copy the prompt</button>' in html
    copied = re.search(r'<pre class="copyline" hidden>(.*?)</pre>', html, flags=re.S).group(1)
    assert copied == PP.asked_text(WRAPPED) == (
        "Use this dataset: s3://bucket/kidney/catalog.yaml. It has five projections, of which three are compared "
        "here, in two regions of the section.\n\n"
        "For each region separately, compare objectively:\n"
        "(i) how well each model characterizes the key cell types and the gene programs that go with them;\n"
        "(ii) how similar the labels are;\n"
        "(iii) the advantages of each model.\n"
        "If there is a clear winner, say so.")
    assert "&gt;" not in copied and "Compare three models" not in copied      # no quote mark, not the record's heading
    # a prompt saved as plain text (no quote) is copied whole; a fenced block keeps its lines
    plain = "Compare the two\nmodels.\n\n```\nline one\nline two\n```\n"
    assert PP.asked_text(plain) == "Compare the two models.\n\n```\nline one\nline two\n```"
    assert "<pre><code>line one\nline two</code></pre>" in PP.to_html(PP.laid_out(plain))


def test_the_prompt_page_names_each_file_when_there_are_several(rb):
    (rb / "prompts" / "second.md").write_text("Then redo the names.\n", encoding="utf-8")
    meta = (rb / "runbook.yaml").read_text(encoding="utf-8")
    (rb / "runbook.yaml").write_text(meta.replace("  file: prompts/compare.md\n", "  file: [prompts/compare.md, "
                                                  "prompts/second.md, ../outside.md, /etc/passwd]\n"), encoding="utf-8")
    html = PP.page(rb)
    assert html.index("<code>prompts/compare.md</code>") < html.index("<code>prompts/second.md</code>")
    assert "Then redo the names." in html and "outside" not in html and "passwd" not in html


# ---------------------------------------------------------------- 3. the first cell of the Report notebook

def test_the_report_notebook_lists_what_was_asked_and_the_steps(rb):
    before = json.loads((rb / NBS).read_text(encoding="utf-8"))
    assert RC.behind(rb)
    assert RC.update(rb) == NBS
    text, nb = first_cell(rb)
    assert text.startswith("# Report\n\nThe findings of this Runbook.\n\n" + RC.START)
    assert text.endswith(RC.END)
    # the answer first, then what was asked, with the file of the full prompt as a path (not a link)
    assert ("**What was found**\n\nCompares three models on five glomeruli and an infiltrate. t12-f48 wins with "
            "0.467.\n\n**What was asked** (reconstructed after the fact)\n\n- One kidney section.\n") in text
    assert "\nThe full prompt: `prompts/compare.md` (from the Runbook folder).\n" in text
    assert "**The steps, in order.** Click one to open its notebook." in text
    assert "The rest of this notebook builds the Report: the numbers, the figures and tables, then the " \
           "findings and the summary at the very end." in text
    assert text.index("What was found") < text.index("What was asked") < text.index("The steps, in order") \
        < text.index("The rest of this notebook")
    assert ("- [01 Regions: five glomeruli and an infiltrate](../../common/01-regions/notebooks/01-regions.ipynb)"
            ": Five glomeruli; see “The regions”.") in text
    assert "](../../common/04-scores/notebooks/04-scores.ipynb): Infiltrate: mean F1 0.467 for t12-f48." in text
    assert "[Display item 01-glom-panel](../../items/01-glom-panel/notebooks/01-glom-panel.ipynb)" in text
    assert ".html" not in text
    assert nb["cells"][1:] == before["cells"][1:] and len(nb["cells"]) == len(before["cells"])
    assert RC.update(rb) is None and not RC.behind(rb)                # the same block: nothing written
    words = (rb / "summary" / "claims.yaml").read_text(encoding="utf-8")
    (rb / "summary" / "claims.yaml").write_text(words.replace("for t12-f48.", "for t12-f48, the best."),
                                                encoding="utf-8")
    assert RC.behind(rb) and RC.update(rb) == NBS
    text, _ = first_cell(rb)
    assert text.count(RC.START) == 1 and "for t12-f48, the best." in text


def test_the_old_note_about_pages_is_taken_out(rb):
    from cartoagent.notebook import write as NW
    old = ("**Pages of this Runbook for the web browser.** Open them from the Runbook folder.\n\n"
           "- `index.html`: the Front page.\n- `guide.html`: the Runbook guide.\n\n"
           "cartoagent writes these pages. When one is missing, `cartoagent runbook index` followed by the "
           "name of the Runbook writes them.")
    nb = json.loads((rb / NBS).read_text(encoding="utf-8"))
    nb["cells"][0]["source"] = ["# Report\n", "\n", "Kept words.\n", "\n"] + old.splitlines(keepends=True)
    (rb / NBS).write_text(NW.dumps(nb), encoding="utf-8")
    RC.update(rb)
    text, _ = first_cell(rb)
    assert text.startswith("# Report\n\nKept words.\n\n" + RC.START) and "guide.html" not in text
    assert not hasattr(NW, "pages_note")


def test_a_report_notebook_that_starts_with_code_gets_a_cell_of_its_own(rb):
    nb = json.loads((rb / NBS).read_text(encoding="utf-8"))
    nb["cells"] = nb["cells"][1:]
    (rb / NBS).write_text(json.dumps(nb), encoding="utf-8")
    RC.update(rb)
    text, after = first_cell(rb)
    assert text.startswith(RC.START) and after["cells"][1:] == nb["cells"]
    RC.update(rb)
    assert len(json.loads((rb / NBS).read_text(encoding="utf-8"))["cells"]) == len(nb["cells"]) + 1


# ---------------------------------------------------------------- 4. writing, checking, old files

OLD_PAGE = ("<!-- Written by cartoagent (cartoagent runbook index kidney-like). Do not edit: this page is written "
            "again after cartoagent commands run. -->\n<!doctype html>\n<html></html>\n")
OLD_STATUS = 'window.RUNBOOK_STATUS = {"version": 1};\n'
NBCONVERT = "<!DOCTYPE html>\n<html><head><title>07-flows-dotplots</title></head><body>mine</body></html>\n"
PAGE7 = "common/07-flows-dotplots/notebooks/07-flows-dotplots.html"


def test_write_all_writes_the_pages_and_the_cell_and_takes_away_the_old_pages_it_wrote(rb):
    old = [P.GUIDE_PAGE, P.STATUS_FILE, PAGE7, "summary/notebooks/summary.html"]
    keep = ["common/07-flows-dotplots/results/a.html", "common/07-flows-dotplots/notebooks/other.html"]
    for rel in old + keep:
        (rb / rel).parent.mkdir(parents=True, exist_ok=True)
        (rb / rel).write_text(OLD_STATUS if rel == P.STATUS_FILE else OLD_PAGE, encoding="utf-8")
    assert sorted(W.old_files(rb)) == sorted(old) and W.foreign_files(rb) == []
    behind = {b["page"]: b["why"] for b in W.check(rb)}
    assert behind[P.FRONT_PAGE] == behind[P.PROMPT_PAGE] == "not written yet"
    assert behind[NBS] == W.CELL_BEHIND
    assert {p for p, why in behind.items() if why == W.OLD_FILE} == set(old) - {P.STATUS_FILE}
    res = W.write_all(rb)
    assert res["problems"] == [] and res["left"] == []
    assert res["pages"] == [P.PROMPT_PAGE, P.FRONT_PAGE]
    assert res["written"] == [P.PROMPT_PAGE, P.FRONT_PAGE, NBS]
    assert sorted(res["removed"]) == sorted(old)
    assert not any((rb / rel).exists() for rel in old) and all((rb / rel).exists() for rel in keep)
    assert W.check(rb) == []
    second = W.write_all(rb)
    assert second["written"] == [] and second["removed"] == []


def test_a_file_cartoagent_did_not_write_is_never_deleted(rb, caplog, monkeypatch):
    """A guide.html of the user's own, or the page `jupyter nbconvert --to html` leaves beside a notebook, has
    the name of a page earlier versions wrote. It is decided by what the file holds, never by its name."""
    monkeypatch.delenv(W.ENV_SWITCH, raising=False)
    mine = {P.GUIDE_PAGE: "<html><body>my own guide</body></html>\n", PAGE7: NBCONVERT,
            P.STATUS_FILE: "var mine = 1;\n"}
    for rel, text in mine.items():
        (rb / rel).parent.mkdir(parents=True, exist_ok=True)
        (rb / rel).write_text(text, encoding="utf-8")
    assert W.old_files(rb) == [] and W.foreign_files(rb) == [P.GUIDE_PAGE, PAGE7]
    assert not [b for b in W.check(rb) if b["why"] == W.OLD_FILE]
    res = W.write_all(rb)
    assert res["removed"] == [] and res["left"] == [P.GUIDE_PAGE, PAGE7] and res["problems"] == []
    after = W.refresh_after("notebook run", rb)
    assert after["removed"] == [] and after["warning"] is None
    for rel, text in mine.items():
        assert (rb / rel).read_text(encoding="utf-8") == text
    # an old page of cartoagent's own is taken away by the same call, and the caller is told which
    (rb / "summary" / "notebooks" / "summary.html").write_text(OLD_PAGE, encoding="utf-8")
    after = W.refresh_after("notebook run", rb)
    assert after["removed"] == ["summary/notebooks/summary.html"]
    with caplog.at_level("INFO", logger="cartoagent"):
        W.say_removed(after["removed"])
    assert "removed summary/notebooks/summary.html" in caplog.text
    assert P.written_by_cartoagent(rb / "index.html") and not P.written_by_cartoagent(rb / "no-such-file")


def test_check_names_a_page_that_is_behind(rb):
    W.write_all(rb)
    nb = json.loads((rb / NB7).read_text(encoding="utf-8"))
    nb["cells"][0]["source"] = ["# 07 Flows, dot plots and more\n"]
    (rb / NB7).write_text(json.dumps(nb), encoding="utf-8")
    behind = {b["page"]: b["why"] for b in W.check(rb)}
    assert behind == {P.FRONT_PAGE: "not what would be written now", NBS: W.CELL_BEHIND}
    assert W.write_all(rb)["written"] == [P.FRONT_PAGE, NBS]
    assert W.check(rb) == []


def test_nothing_of_this_computer_or_this_moment(rb, tmp_path):
    W.write_all(rb)
    for page in (P.FRONT_PAGE, P.PROMPT_PAGE):
        html = (rb / page).read_text(encoding="utf-8")
        shared_assertions(html)
        assert str(tmp_path) not in html
        assert html.startswith(P.PAGE_MARK) and "cartoagent wrote this page" in html
        assert "These pages are files in the Runbook folder." not in html
        assert html.count(S.BAR_END) == 1                         # where the docs site adds its link


def test_refresh_after_never_raises_and_keeps_to_its_rules(rb, monkeypatch):
    monkeypatch.delenv(W.ENV_SWITCH, raising=False)
    assert W.refresh_after("notebook run", rb) == {"command": "notebook run", "written": [], "removed": [],
                                                  "warning": None}
    assert not (rb / "index.html").exists()                       # no Front page yet: none appears by itself
    W.write_all(rb)
    (rb / "index.html").write_text("old", encoding="utf-8")
    assert W.refresh_after("notebook run", rb)["written"] == ["index.html"]
    monkeypatch.setenv(W.ENV_SWITCH, "off")
    (rb / "index.html").write_text("old", encoding="utf-8")
    assert W.refresh_after("notebook run", rb)["written"] == [] and not W.pages_wanted()
    monkeypatch.delenv(W.ENV_SWITCH)
    monkeypatch.setattr(W, "write_all", lambda root: 1 / 0)
    res = W.refresh_after("notebook run", rb)
    assert res["written"] == [] and res["warning"].startswith("the pages were not updated: ZeroDivisionError")
    assert W.refresh_after("notebook run", rb / "no-such-folder")["warning"] is None


def test_a_page_writer_that_fails_leaves_the_others(rb, monkeypatch):
    monkeypatch.setattr(F, "render", lambda ctx, problems=None: 1 / 0)
    res = W.write_all(rb)
    assert any(line.startswith("index.html: ZeroDivisionError") for line in res["problems"])
    assert P.PROMPT_PAGE in res["written"] and "index.html" not in res["pages"]


def test_a_part_of_the_front_page_that_fails_is_named(rb, monkeypatch):
    """The other parts are still written, and the command that writes the page says which part is missing."""
    monkeypatch.delenv(W.ENV_SWITCH, raising=False)
    monkeypatch.setattr(F._Front, "findings", lambda self: 1 / 0)
    res = W.write_all(rb)
    assert res["problems"] == ["index.html: the part “Findings” was left out: ZeroDivisionError: division by zero"]
    html = (rb / "index.html").read_text(encoding="utf-8")
    assert '<section id="findings">' not in html and '<section id="steps">' in html
    assert W.refresh_after("notebook run", rb)["warning"].startswith("the pages were not updated: index.html: the "
                                                                     "part “Findings” was left out")


# ---------------------------------------------------------------- 5. an empty Runbook, an earlier-layout one

def empty(tmp_path, name="fresh"):
    root = Path(tmp_path).resolve() / name
    for d in ("prompts", "transcripts", "summary", "names", "common", "items"):
        (root / d).mkdir(parents=True)
        (root / d / ".gitkeep").write_text("", encoding="utf-8")
    (root / "runbook.yaml").write_text(f"name: {name}\ntitle: A fresh Runbook\nsummary: ''\nstatus: draft\n"
                                       "datasets: {}\nnames: {}\n", encoding="utf-8")
    return root


def test_an_empty_runbook(tmp_path):
    root = empty(tmp_path)
    res = W.write_all(root)
    assert res["problems"] == [] and res["written"] == [P.PROMPT_PAGE, P.FRONT_PAGE]
    html = (root / "index.html").read_text(encoding="utf-8")
    assert "<h1>A fresh Runbook</h1>" in html
    assert "This Runbook has no notebooks yet." in section(html, "steps")
    assert "No prompt is saved with this Runbook yet." in section(html, "asked")
    # the same parts as every Front page, in the same order
    body = below_the_bar(html)
    places = [body.index(f'<section id="{s}">') for s in ("asked", "findings", "steps", "again", "ask")]
    assert places == sorted(places)
    assert "No findings yet. No Report has been exported yet." in text_of(section(html, "findings"))
    assert 'report.html"' not in below_the_bar(html)
    assert "No prompt is saved with this Runbook yet." in (root / P.PROMPT_PAGE).read_text(encoding="utf-8")
    shared_assertions(html)
    assert W.check(root) == []


def test_an_earlier_layout_runbook(tmp_path):
    root = earlier_layout.make(empty(tmp_path, "older"))
    res = W.write_all(root)
    assert res["problems"] == []
    html = (root / "index.html").read_text(encoding="utf-8")
    assert "This Runbook has no notebooks yet." in section(html, "steps")
    assert "results/report.html" not in html
    shared_assertions(html)


def test_writing_never_fails_on_what_is_missing(tmp_path):
    root = make(tmp_path, with_sources=False, report=False)
    (root / "runbook.yaml").write_text("name: [not, a, name\n", encoding="utf-8")       # cannot be read
    (root / "summary" / "claims.yaml").write_text(": : :\n- [", encoding="utf-8")
    (root / "items" / ITEMS[0] / "item.json").write_text("{not json", encoding="utf-8")
    (root / NB7).write_text("not a notebook", encoding="utf-8")
    (root / NBS).write_text("not a notebook either", encoding="utf-8")
    res = W.write_all(root)
    assert res["written"] == [P.PROMPT_PAGE, P.FRONT_PAGE] and res["problems"] == []
    html = (root / "index.html").read_text(encoding="utf-8")
    assert "<h1>rb</h1>" in html                                  # the name of the folder
    assert '<section id="steps">' in html and "No findings yet." in section(html, "findings")


# ---------------------------------------------------------------- 6. size and time

def test_time_and_size_on_the_fixture(rb):
    start = time.perf_counter()
    res = W.write_all(rb)
    assert time.perf_counter() - start < 2.0
    assert res["problems"] == []
    assert (rb / "index.html").stat().st_size < 60_000


def test_import_needs_only_the_base():
    import subprocess
    import sys
    code = ("import sys; import cartoagent.pages.front_page, cartoagent.pages.prompt_page, "
            "cartoagent.pages.report_cell, cartoagent.pages.write; bad = [m for m in ('nbformat', 'nbclient', "
            "'numpy', 'pandas', 'matplotlib') if m in sys.modules]; assert not bad, bad")
    subprocess.run([sys.executable, "-c", code], check=True)


def test_a_prompt_file_that_cannot_be_read_is_said_by_the_command_that_writes_the_pages(rb):
    (rb / "prompts" / "compare.md").unlink()
    res = W.write_all(rb)
    assert res["problems"] == ["prompt.html: prompts/compare.md could not be read: FileNotFoundError: [Errno 2] No "
                               "such file or directory: 'prompts/compare.md'"] or \
        res["problems"][0].startswith("prompt.html: prompts/compare.md could not be read: FileNotFoundError")
    html = (rb / P.PROMPT_PAGE).read_text(encoding="utf-8")
    assert "<code>prompts/compare.md</code></p>\n<p>This file could not be read.</p>" in html
    assert "copy the prompt" not in html
    # the Front page still has its bullets, and every part
    assert "<li>One kidney section.</li>" in section((rb / "index.html").read_text(encoding="utf-8"), "asked")


# ------------------------------------------------------------------------------------------------ where the data came from

ADDRESS = "s3://bucket/data/batch=2026_05/collection/xenium-human-kidney-20260615/catalog.yaml"


def _with_datasets(root, block):
    """The fixture Runbook with another `datasets:` block; organism and tissue go, since they name the Alias."""
    path = root / "runbook.yaml"
    meta = path.read_text()
    start, end = meta.index("datasets:"), meta.index("names:")
    path.write_text(meta[:start] + block + meta[end:])


def test_what_was_asked_gives_the_full_address_of_each_dataset(rb):
    # an Alias given by an id: the id, said to be one, and no address made up from it
    _with_datasets(rb, "datasets:\n  kidney-sc: DATASET\n")
    part = section(front(rb), "asked")
    assert ('<p class="small" id="datasets">Dataset examined: <b>kidney-sc</b>, CartoStore id <code>DATASET</code> '
            "(runbook.yaml gives this id and no address)</p>") in part
    assert "s3://" not in part and "https://" not in part
    # an Alias given by the address of its Catalog: the address in full, above the line about the prompt
    _with_datasets(rb, f"datasets:\n  kidney-sc: {ADDRESS}\n")
    part = section(front(rb), "asked")
    line = f'<p class="small" id="datasets">Dataset examined: <b>kidney-sc</b>, read from <code>{ADDRESS}</code></p>'
    assert line in part and part.index(line) < part.index("To ask the same of your own data")
    # several, with the Samples runbook.yaml names; a local folder is said without its path
    _with_datasets(rb, "datasets:\n"
                       f"  kidney-sc:\n    ref: {ADDRESS}\n"
                       "    samples:\n      s1: {region: cortex, basis: user}\n      s2: {region: medulla, basis: user}\n"
                       "  brain: https://example.org/brain/catalog.yaml\n"
                       "  mine:\n    local: ../../data/secret-run\n"
                       "  both:\n    local: ../../data/other-run\n    public: public-copy-20260101\n")
    part = section(front(rb), "asked")
    assert '<p class="small" id="datasets">Datasets examined:</p><ul class="small">' in part
    assert f"<li><b>kidney-sc</b>, read from <code>{ADDRESS}</code>; Samples: s1, s2</li>" in part
    assert "<li><b>brain</b>, read from <code>https://example.org/brain/catalog.yaml</code></li>" in part
    assert ("<li><b>mine</b>, a folder on the computer where the analysis was run (runbook.yaml names no public "
            "copy)</li>") in part
    assert "<li><b>both</b>, CartoStore id <code>public-copy-20260101</code>" in part
    assert "secret-run" not in part and "other-run" not in part
    # no Dataset in runbook.yaml: nothing is said
    _with_datasets(rb, "")
    assert 'id="datasets"' not in front(rb)


def test_the_address_is_shown_when_no_prompt_is_saved(rb):
    meta = (rb / "runbook.yaml").read_text()
    start, end = meta.index("prompt:"), meta.index("datasets:")
    (rb / "runbook.yaml").write_text(meta[:start] + meta[end:])
    for p in (rb / "prompts").glob("*.md"):
        p.unlink()
    _with_datasets(rb, f"datasets:\n  kidney-sc: {ADDRESS}\n")
    part = section(front(rb), "asked")
    assert "No prompt is saved with this Runbook yet." in part and f"<code>{ADDRESS}</code>" in part


def test_the_front_page_does_not_speak_of_a_transcript(rb):
    """The page names no Transcript, so it never suggests one where transcripts/ is empty or missing."""
    assert [p.name for p in (rb / "transcripts").iterdir()] == [".gitkeep"]         # no Transcript was saved
    assert "transcript" not in front(rb).lower()
    (rb / "transcripts" / ".gitkeep").unlink()
    (rb / "transcripts").rmdir()
    assert "transcript" not in front(rb).lower()
