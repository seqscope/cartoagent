"""The first cell of the Report notebook: what was asked and the steps, kept up to date by cartoagent.

    block(ctx)              the Markdown between the two markers, as it would be written now
    cell_text(source, ctx)  a cell's text with that block put in (or brought up to date), and the note of earlier
                            versions about the pages for the web browser taken out
    behind(root, ctx=None)  whether the Report notebook's cell is not what would be written now
    update(root, ctx=None)  write it when it differs; returns whether the notebook file was written

The Report notebook (summary/notebooks/summary.ipynb) is where a reader starts in JupyterLab. Its first Markdown
cell holds, between `<!-- cartoagent:start -->` and `<!-- cartoagent:end -->`:

    what was found: the answer of runbook.yaml `summary:`
    what was asked: the summary bullets of the prompt (runbook.yaml `prompt:`), with its label, and the path
    of the file that holds the full prompt (a path as text, not a link)
    the steps in the order of a run, each a Markdown link to its notebook (a relative .ipynb path) with its
    `result` line of `steps:` ({{num:ID}} filled in with the text the Report shows; a number that could not
    be collected by `Context.not_found`)
    where in this notebook the findings are

The words and the numbers are those the Front page shows (`context.Context`): of the Report as it was last
exported, or of claims.yaml as written before the first Report.

Only that cell is touched: the rest of the notebook stays as it is, so it still runs, and `notebook status`
does not see a change (text cells are never part of what it compares). When the first cell is a Markdown cell
the block is added at its end; otherwise a new Markdown cell is put at the top. The cell never links to an
.html page.
"""
import json
import posixpath
import re
from pathlib import Path

from cartoagent.pages.context import replace_refs

__all__ = ["block", "cell_text", "behind", "update", "START", "END"]

START = "<!-- cartoagent:start -->"
END = "<!-- cartoagent:end -->"
_BLOCK = re.compile(re.escape(START) + r".*?" + re.escape(END), re.S)
# the note earlier versions put into the first cell of a new notebook
_OLD_PAGES_NOTE = re.compile(r"\n*\*\*Pages of this Runbook for the web browser\.\*\*.*?`cartoagent runbook index`"
                             r"[^\n]*?writes them\.[ \t]*", re.S)


def _plain(text):
    return re.sub(r"[`*]", "", str(text or "")).strip()


def _md_text(text):
    """Text for a Markdown link label: no square brackets."""
    return str(text).replace("[", "(").replace("]", ")")


def _words(ctx, text):
    """A text of the Report's words with its references filled in as plain words (a notebook links only to
    notebooks): a number by its text, a figure by its short name or its title, a claim by its title."""
    def one(kind, rid):
        if kind == "num":
            return ctx.numbers.get(rid) or ctx.not_found
        if kind == "item":
            short = ctx.figure_short.get(rid)
            return _plain(short) if short else f"“{_plain(ctx.figures.get(rid) or rid)}”"
        return f"“{_plain(ctx.claim_titles.get(rid) or rid)}”"
    return " ".join(replace_refs(text, one).split())


def block(ctx):
    """The Markdown of the block, markers included, or None when the Runbook has no Report notebook."""
    from cartoagent.pages.context import _text
    from cartoagent.pages.front_page import step_number, step_title
    report = ctx.report_notebook
    if not report:
        return None
    here = posixpath.dirname(report)
    p = ctx.prompt
    lines = [START]
    answer = _text(ctx.meta.get("summary"))
    if answer:
        lines += ["**What was found**", "", _words(ctx, answer), ""]
    if p["summary"] or p["files"]:
        label = f" ({p['label']})" if p["label"] else ""
        lines += [f"**What was asked**{label}", ""]
        if p["summary"]:
            lines += [f"- {b}" for b in p["summary"]] + [""]
        if p["files"]:
            lines += ["The full prompt: " + ", ".join(f"`{f}`" for f in p["files"]) + " (from the Runbook folder).",
                      ""]
    steps = [n for n in ctx.run_order() if n != report]
    if steps:
        lines.append("**The steps, in order.** Click one to open its notebook.")
        lines.append("")
        for nb in steps:
            unit = ctx.unit(nb)
            if unit.startswith("items/"):
                title = f"Display item {posixpath.basename(unit)}"
            else:
                number = step_number(unit)
                title = step_title(ctx.title(nb) or posixpath.basename(nb)[:-len(".ipynb")], number)
                title = f"{number} {title}" if number else title
            link = posixpath.relpath(nb, here)
            result = ctx.steps.get(nb)
            lines.append(f"- [{_md_text(title)}]({link})" + (f": {_words(ctx, result)}" if result else ""))
        lines.append("")
    lines.append("The rest of this notebook builds the Report: the numbers, the figures and tables, then the "
                 "findings and the summary at the very end.")
    lines.append("")
    lines.append("*cartoagent writes this part from `runbook.yaml` and `claims.yaml`. To change it, change those "
                 "files, not this cell.*")
    lines.append(END)
    return "\n".join(lines)


def cell_text(source, ctx, new=None):
    """The text of the first cell with the block of `ctx` in it (`new`: the block, when already made)."""
    new = block(ctx) if new is None else new
    text = _OLD_PAGES_NOTE.sub("", str(source))
    if new is None:
        return text
    if _BLOCK.search(text):
        return _BLOCK.sub(lambda m: new, text, count=1)
    return text.rstrip("\n") + ("\n\n" if text.strip() else "") + new


def _source(cell):
    src = cell.get("source", "")
    return "".join(src) if isinstance(src, list) else str(src or "")


def _planned(root, ctx):
    """(notebook path, the notebook as read, the new notebook) or None when nothing would change."""
    if ctx is None:
        from cartoagent.pages.context import Context
        ctx = Context(root)
    if not ctx.report_notebook:
        return None
    path = Path(ctx.root) / ctx.report_notebook
    try:
        nb = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    cells = nb.get("cells") if isinstance(nb, dict) else None
    if not isinstance(cells, list):
        return None
    new = block(ctx)
    if new is None:
        return None
    at = next((i for i, c in enumerate(cells) if isinstance(c, dict) and c.get("cell_type") == "markdown"
               and START in _source(c)), None)
    if at is None and cells and isinstance(cells[0], dict) and cells[0].get("cell_type") == "markdown":
        at = 0
    if at is not None:
        old = _source(cells[at])
        text = cell_text(old, ctx, new)
        if text == old:
            return None
        cell = dict(cells[at])
        cell["source"] = text.splitlines(keepends=True)
        out = dict(nb)
        out["cells"] = cells[:at] + [cell] + cells[at + 1:]
        return path, nb, out
    cell = {"cell_type": "markdown", "id": "cartoagent-steps", "metadata": {},
            "source": new.splitlines(keepends=True)}
    out = dict(nb)
    out["cells"] = [cell] + cells
    return path, nb, out


def behind(root, ctx=None):
    """Whether the first cell of the Report notebook is not what would be written now."""
    return _planned(root, ctx) is not None


def update(root, ctx=None):
    """Bring the first cell of the Report notebook up to date. Returns the notebook (relative to the Runbook) when
    the file was written, else None."""
    from cartoagent.notebook import write as W
    found = _planned(root, ctx)
    if found is None:
        return None
    path, _, out = found
    from cartoagent import pages
    pages.write_text(path, W.dumps(out))
    return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
