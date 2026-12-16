"""`cartoagent notebook new`: a new unit of a Runbook with a starter notebook.

    cartoagent notebook new --common regions      common/<NN>-regions/ with notebooks/<NN>-regions.ipynb
    cartoagent notebook new --item glom-panel     items/<NN>-glom-panel/ with notebooks/<NN>-glom-panel.ipynb
    cartoagent notebook new --report              summary/ with notebooks/summary.ipynb (the Report notebook)

The unit gets its three folders (notebooks/, scripts/, results/), the link `cache` to its working folder
<runbook>/cache/<unit>/, and a notebook with a title note and the cell that holds the needs / makes list, both
empty. The title note gives the rule for the note above a
step whose options are short codes, with one example (it names no page for the web browser: a notebook links
only to notebooks); the note of a new item names `figures verify` and `figures accept`. The words come
from `cartoagent.notebook.write`. The next free two-digit number is put in front of the
name; a name that already starts with two digits and a hyphen keeps its number. A name that is already there
is refused, also when the folder that has it holds no notebook (an Item folder of the earlier layout). When the
Runbook was not in the notebook layout before, the result carries a warning: from now on it counts as one. An item made this way becomes a Display item once its notebook makes the image and the image is
added with `cartoagent figures add --item`.

The Report notebook gets more: `claims.yaml` on its needs list, a note that shows the cell forms (nb.number,
nb.figure, nb.sankey, nb.data_table, nb.judgement, nb.claim) and which files each reads, the cell `nb.lead()`,
and beside it the starter of the words file, summary/claims.yaml (title, round 1, a lead text to replace; the
other keys as comments, `steps:` among them: the result line of each notebook, which the Front page shows). A claims.yaml that is already there is left as it is. With that file the Runbook's
page is the Report, written by `cartoagent report export`. A Runbook whose summary/ has a report.yaml and no
claims.yaml is refused: `cartoagent report convert` moves it.
"""

import json
import re

from cartoagent import notebook as NBK
from cartoagent import tools
from cartoagent.cli import echo
from cartoagent.errors import UserFixableError
from cartoagent.notebook import layout
from cartoagent.notebook import write as W

from . import _common as C

NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,62}$")
DECLARATION = ("from cartoagent.nb import notebook\n"
               "\n"
               "nb = notebook(\n"
               "    needs=[],\n"
               "    makes=[],\n"
               ")")
NOTE = ("# {title}\n"
        "\n"
        "Say here what this notebook is for. The next cell lists what it needs (files of other units, as paths "
        "relative to this unit's folder, or `dataset:<Alias>`) and what it makes (files in `results/`). "
        "Each step below is one call of `nb.step(...)` or `nb.script(...)`.\n"
        "\n"
        + W.STEP_NOTE_RULE.replace("{", "{{").replace("}", "}}") + " For example, above a dot plot: \""
        + W.STEP_EXAMPLES["plot dotplot"].replace("{", "{{").replace("}", "}}") + "\"")

# ---- the Report notebook: its cells say where each number, figure and table comes from; the words are in
# summary/claims.yaml (cartoagent/report/shapes.py has the shape of that file)
CLAIMS_FILE = "claims.yaml"
REPORT_DECLARATION = ("from cartoagent.nb import notebook\n"
                      "\n"
                      "nb = notebook(\n"
                      "    needs=[\n"
                      f"        \"{CLAIMS_FILE}\",\n"
                      "    ],\n"
                      "    makes=[],\n"
                      ")")
REPORT_NOTE = (
    "# {title}\n"
    "\n"
    "This notebook builds the Report. The wording of the findings is kept in `claims.yaml`, one folder up; the "
    "cells below say which table each number comes from and which file each figure is. `cartoagent report "
    "export` runs this notebook and writes the Report, `results/report.html`.")
REPORT_FORMS = (
    "## The cell forms\n"
    "\n"
    "Add one cell for each thing the words cite, above the cells of the claims. Paths are relative to this "
    "unit's folder (`summary/`).\n"
    "\n"
    "```python\n"
    "nb.number(\"n_first\", \"../common/01-what/results/scores.tsv\", row={{\"layer\": \"a\"}}, col=\"mean\",\n"
    "          format=\".3f\", label=\"what the number is\")          # cited as {{{{num:n_first}}}}\n"
    "nb.figure(\"fig_item\", item=\"01-name\")                          # a Display item, cited as "
    "{{{{item:fig_item}}}}\n"
    "nb.figure(\"fig_plot\", \"../common/01-what/results/plot.png\")   # a figure that a step of a notebook made\n"
    "nb.sankey(\"flow\", \"../common/01-what/results/flow.sankey.json\", image=\"../common/01-what/results/"
    "flow.sankey.png\")\n"
    "nb.data_table(\"scores\", \"../common/01-what/results/scores.tsv\", columns=[\"layer\", \"mean\"], "
    "max_rows=200)\n"
    "nb.judgement(\"../names/names.tsv\", claims=[\"c_first\"])        # a saved file these claims rest on\n"
    "nb.claim(\"c_first\")                                            # one cell for each claim of claims.yaml\n"
    "```\n"
    "\n"
    "Several `nb.number` lines may share a cell; one cell for each table reads well. `nb.lead()` stays the "
    "last cell.\n"
    "\n"
    "## What goes on the needs list\n"
    "\n"
    "Every file a cell reads must be on the needs list of the cell above, or the notebook counts as reading "
    "something it does not declare, and every export of the Report warns about it:\n"
    "\n"
    "| Cell | Files it reads |\n"
    "|---|---|\n"
    "| `nb.number` | the table |\n"
    "| `nb.figure(id, item=...)` | the item's image, the Record beside it (`*.provenance.json`), "
    "`item.json`, the image's `.caption.md` |\n"
    "| `nb.figure(id, path)` | the image, the Record beside it, its `.caption.md` when there is one |\n"
    "| `nb.sankey` | the JSON, the image, the Records beside them |\n"
    "| `nb.data_table` | the table, the Record beside it when there is one |\n"
    "| `nb.judgement` | the saved file, the Record beside it when there is one |\n"
    "| `nb.claim`, `nb.lead` | `claims.yaml` |\n"
    "\n"
    "A pattern covers a whole folder: `\"../common/01-what/results/*\"` for a common group, and "
    "`\"../items/01-name/item.json\"` with `\"../items/01-name/results/*\"` for a Display item (`*` stays "
    "inside one folder).")
REPORT_CLAIMS = (
    "# The words of the Report: everything a person reads. No file path and no typed number belongs here.\n"
    "# Cite a number as {{{{num:ID}}}}, a figure, flow or table as {{{{item:ID}}}}, another claim as "
    "{{{{claim:ID}}}}.\n"
    "# The cells of notebooks/summary.ipynb give the ids (nb.number, nb.figure, nb.sankey, nb.data_table).\n"
    "# This is a saved file: the wording and the status of a claim are changed by asking the agent.\n"
    "# Each claim answers one question of the prompt; add nothing the prompt did not ask.\n"
    "# A claim that is not open names its evidence (a figure or a number).\n"
    "# Write the page with: cartoagent report export\n"
    "# The title is the question that was asked, understandable alone; the lead is the answer, in one short\n"
    "# paragraph (about 110 words), in the plain past tense of a paper's Results, **key phrases** in bold.\n"
    "# Write for a scientist who was not in the session. The skill `session-report` has the writing rules.\n"
    "title: {title}\n"
    "# subtitle: \"One sentence: what was compared with what.\"\n"
    "# kicker: \"Topic \u00b7 tissue \u00b7 method\"            # one line above the title\n"
    "round: 1\n"
    "lead: |\n"
    "  The answer to the question of the title: what was found, in two to four sentences.\n"
    "# key_counts:                 # the few counts that size the study\n"
    "#   - {{value: 10, label: donors}}\n"
    "# source: \"The study or the data this is about, with a [link](https://...)\"\n"
    "# introduction:               # for a reader who was not in the session\n"
    "#   question: \"The background a newcomer needs, then the question that was asked.\"\n"
    "#   approach: \"The data, then the steps taken, as prose.\"\n"
    "#   follows: \"The story of the findings, in order (Finding 1 ... becomes a link).\"\n"
    "# terms:                      # words a biologist outside the group would not know\n"
    "#   Program: \"a group of genes found together ...\"\n"
    "# context:\n"
    "#   Dataset: \"...\"\n"
    "# claims:\n"
    "#   - id: c_first\n"
    "#     title: \"A heading that states the result\"\n"
    "#     status: open            # supported | partial | not-supported | open\n"
    "#     strength: suggestive    # optional: solid | suggestive | exploratory (how far to trust it)\n"
    "#     glance: \"One full sentence for the strip at the top of the page.\"\n"
    "#     figure: fig_plot        # optional: this figure is shown at full width under the statement\n"
    "#     look: \"What to look at in that figure.\"\n"
    "#     # crop: \"0-0.55\"       # show this part of the figure's width; a click opens all of it\n"
    "#     statement: \"... {{{{num:n_first}}}} ... {{{{item:fig_plot}}}}\"\n"
    "#     evidence: [{{item: fig_plot, note: \"...\"}}, {{number: n_first}}]\n"
    "#     interpretation: \"...\"\n"
    "#     caveats: [\"...\"]\n"
    "#     next: [\"...\"]\n"
    "# sections:\n"
    "#   - {{title: \"...\", text: \"...\"}}\n"
    "# limits:                     # what these results do not show, for the whole page\n"
    "#   - \"**Sample size.** ...\"\n"
    "# questions:                  # shown as Next steps\n"
    "#   - text: \"The open question, in one line.\"\n"
    "#     claim: c_first\n"
    "#     settles: \"What an answer would settle.\"\n"
    "#     prompt: \"The request to paste to the agent, as it would be typed.\"\n"
    "# figures:                    # words about figures, flows and tables, by the id the cell gives\n"
    "#   fig_plot: {{title: \"...\", caption: \"...\", group: \"...\"}}\n"
    "#   # optional `short:` is how a sentence names the figure (short: the infiltrate dot plot)\n"
    "# steps:                      # one per notebook of common/, in the order of a run\n"
    "#   - notebook: common/01-what/notebooks/01-what.ipynb\n"
    "#     result: \"what this step found, in one line, with {{{{num:n_first}}}}\"\n")


def register(sub):
    p = sub.add_parser(
        "new", help="a new unit (common group, item or the Report notebook) with a starter notebook",
        description="Create a unit of a Runbook: its folders notebooks/, scripts/ and results/, a link cache to "
                    "its working folder <runbook>/cache/<unit>/, and a starter notebook with a title note and the needs / makes cell. The next free two-digit "
                    "number is put in front of the name. Refuses a name that is already there.")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--common", metavar="WHAT", help="a common group, e.g. regions -> common/03-regions/")
    g.add_argument("--item", metavar="NAME", help="an item, e.g. glom-panel -> items/02-glom-panel/")
    g.add_argument("--report", action="store_true",
                   help="the Report notebook, summary/notebooks/summary.ipynb (the folder keeps the name summary/), "
                        "with a starter of the words file summary/claims.yaml beside it")
    p.add_argument("--title", metavar="T", help="the title in the notebook's first note (default: the name)")
    C.add_runbook_arg(p)
    p.set_defaults(func=run)


def _first_note(text, notebook=None, item=None):
    """The first note: the starter text and, for an item, the sentences about the kept image. (`notebook` is
    accepted for callers of earlier versions and not used.)"""
    parts = [text] + ([W.accept_note(item)] if item else [])
    return "\n\n".join(parts)


def starter(title, notebook=None, item=None):
    """The starter notebook as a dict (nbformat 4.5): a title note, then the needs / makes cell. `notebook`:
    its path from the Runbook folder (earlier versions named the pages for the web browser from it; the note
    names none now). With `item` (the item's folder name) it names `figures verify` and `figures accept`."""
    return {"cells": [
        {"cell_type": "markdown", "id": "title", "metadata": {},
         "source": _first_note(NOTE.format(title=title), notebook, item).splitlines(keepends=True)},
        {"cell_type": "code", "id": "needs-makes", "metadata": {}, "execution_count": None, "outputs": [],
         "source": DECLARATION.splitlines(keepends=True)}],
        "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                     "language_info": {"name": "python"}},
        "nbformat": 4, "nbformat_minor": 5}


def _md(cell_id, text):
    return {"cell_type": "markdown", "id": cell_id, "metadata": {}, "source": text.splitlines(keepends=True)}


def _code(cell_id, text):
    return {"cell_type": "code", "id": cell_id, "metadata": {}, "execution_count": None, "outputs": [],
            "source": text.splitlines(keepends=True)}


def report_starter(title, notebook=None):
    """The starter of the Report notebook as a dict (nbformat 4.5): a title note, the needs / makes cell with
    claims.yaml on the needs list, a note that shows the cell forms and what each reads, and `nb.lead()`. With
    `notebook` (its path from the Runbook folder) the title note also says where the pages are."""
    nb = starter(title)
    nb["cells"] = [_md("title", _first_note(REPORT_NOTE.format(title=title), notebook)),
                   _code("needs-makes", REPORT_DECLARATION),
                   _md("cell-forms", REPORT_FORMS.format()), _code("lead", "nb.lead()")]
    return nb


def report_claims(title):
    """The starter text of summary/claims.yaml: a title, round 1, a lead text to replace, and the other keys
    shown as comments."""
    return REPORT_CLAIMS.format(title=json.dumps(title, ensure_ascii=False))


def _numbered(root, kind, name):
    """(<NN>-<name>, the name without its number); refuses a bad or an existing name."""
    if not NAME.match(name or ""):
        raise UserFixableError(f"'{name}': use letters, digits, '.', '_' and '-' (at most 63 characters, "
                               "starting with a letter or a digit), e.g. regions")
    m = layout.NUMBERED.match(name)
    bare = name[m.end():] if m else name
    if not bare:
        raise UserFixableError(f"'{name}': give a name after the number, e.g. 03-regions")
    base = root / kind                  # every folder counts, also one with no notebooks/ (an old Item folder)
    for have in sorted(p.name for p in base.iterdir() if p.is_dir()) if base.is_dir() else []:
        um = layout.NUMBERED.match(have)
        if have == name or (um and have[um.end():] == bare) or (not um and have == bare):
            raise UserFixableError(f"{kind}/{have} is already there; choose another name")
    full = name if m else f"{layout.next_number(root, kind):02d}-{name}"
    if (root / kind / full).exists():
        raise UserFixableError(f"{kind}/{full} is already there; choose another name")
    return full, bare


def run(args):
    root = C.runbook_root(args)
    if args.report:
        rel, stem, title = "summary", "summary", args.title or "Report"
        if (root / "summary" / "notebooks").is_dir() and layout.unit_notebooks(root / "summary"):
            raise UserFixableError("summary/ already has a notebook")
        claims = root / "summary" / CLAIMS_FILE
        if (root / "summary" / "report.yaml").is_file() and not claims.is_file():
            raise UserFixableError(
                "summary/report.yaml is there: this Runbook's page is built from it (`cartoagent report build`). "
                "To move it to a Report notebook, run `cartoagent report convert`; it writes the notebook and "
                "summary/claims.yaml from report.yaml")
    else:
        kind = "common" if args.common else "items"
        full, bare = _numbered(root, kind, args.common or args.item)
        rel, stem, title = f"{kind}/{full}", full, args.title or bare
    unit = root / rel
    notebook = unit / "notebooks" / f"{stem}.ipynb"
    if notebook.exists():
        raise UserFixableError(f"{rel}/notebooks/{stem}.ipynb is already there")
    nb_rel = f"{rel}/notebooks/{stem}.ipynb"
    warnings = []
    if not args.report and not layout.is_notebook_layout(root):
        old = sorted(p.name for p in (root / "items").iterdir() if p.is_dir()) if (root / "items").is_dir() else []
        warnings.append(
            f"the Runbook {root.name} was not in the notebook layout; with {rel}/ it counts as one from now on"
            + (f". Its Item folders of the earlier layout ({', '.join('items/' + n for n in old)}) have no "
               "notebook and are not units: `cartoagent notebook status` does not see them" if old else ""))
    if tools.is_dry_run():
        echo(f"would create the unit {rel} with {nb_rel}")
        return {"unit": rel, "notebook": nb_rel, "would_create": True, "warnings": warnings}
    for sub in NBK.UNIT_KEPT_FOLDERS:
        (unit / sub).mkdir(parents=True, exist_ok=True)
    layout.cache_dir(unit)
    content = (report_starter(title, nb_rel) if args.report
               else starter(title, nb_rel, item=stem if args.item else None))
    notebook.write_text(json.dumps(content, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    echo(f"new unit {rel}: {nb_rel}")
    out = {"unit": rel, "notebook": nb_rel, "path": str(notebook)}
    if args.report:
        out["claims"] = f"{rel}/{CLAIMS_FILE}"
        out["claims_written"] = not claims.is_file()
        if out["claims_written"]:
            words_title = args.title or f"{root.name}: findings"
            claims.write_text(report_claims(words_title), encoding="utf-8")
            echo(f"  the words of the Report: {out['claims']} (a saved file; a starter to fill in)")
        else:
            echo(f"  the words of the Report: {out['claims']} (already there; left as it is)")
        echo("  write the page with: cartoagent report export")
    echo(f"  read it with: cartoagent notebook show {nb_rel}")
    echo("  run it before you hand over: a notebook that was never run fails `cartoagent runbook check`")
    for w in warnings:
        echo(f"  note: {w}")
    return dict(out, warnings=warnings) if warnings else out
