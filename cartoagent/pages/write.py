"""Writing the pages of one Runbook, and telling which of them are behind.

    tracked_pages(root)                 {page relative to the Runbook: its text}: the Prompt page and the Front
                                        page, as they would be written now
    write_all(root)                     write every page whose bytes differ, bring the first cell of the Report
                                        notebook up to date, and take away the pages of earlier versions
    check(root)                         the pages (and the Report notebook's first cell) that are behind
    refresh_after(command, root)        `write_all` for the end of another command; never raises
    pages_wanted()                      False when CARTOAGENT_PAGES=off
    old_files(root)                     the pages of earlier versions that `write_all` takes away
    foreign_files(root)                 files in the same places that cartoagent did not write; never touched
    say_removed(removed)                one log line for each file taken away

Earlier versions wrote guide.html, cache/status.js and a page beside each notebook (`<unit>/notebooks/<stem>.html`
beside `<stem>.ipynb`). `write_all` deletes such a file only when its first bytes show that cartoagent wrote it
(`pages.written_by_cartoagent`). A file of the same name that someone else put there (for example the page
`jupyter nbconvert --to html` writes beside a notebook) is left as it is and named under "left" in the result;
`cartoagent runbook check` says what to do with it. Nothing else is ever deleted.

A page is written only when its bytes differ, so a page changes in git only when what it shows changes. Writing
reads files only: it runs no notebook and changes no result and no run file; of the notebooks it changes only
the first cell of the Report notebook (`report_cell`). It does not fail on what is missing: a page that cannot
be made is left out and named in `problems`, and so is a part of the Front page that could not be made.
"""
import os
from pathlib import Path

from cartoagent.pages import FRONT_PAGE, GUIDE_PAGE, PROMPT_PAGE, STATUS_FILE, write_text, written_by_cartoagent

__all__ = ["tracked_pages", "write_all", "check", "refresh_after", "pages_wanted", "old_files", "foreign_files",
           "say_removed", "ENV_SWITCH", "CELL_BEHIND", "OLD_FILE"]

ENV_SWITCH = "CARTOAGENT_PAGES"         # "off": the commands do not bring the pages up to date by themselves
CELL_BEHIND = "its first cell is not what would be written now"
OLD_FILE = "left from an earlier version"


def pages_wanted():
    """Whether the commands bring the pages up to date when they end (CARTOAGENT_PAGES=off turns it off)."""
    return os.environ.get(ENV_SWITCH, "").strip().lower() not in ("off", "0", "no", "false")


def _modules():
    from cartoagent.pages import front_page, prompt_page
    return ((PROMPT_PAGE, prompt_page), (FRONT_PAGE, front_page))


def _texts(root, problems):
    """(ctx, {page: text}) in the order of writing; a page that cannot be made is named in `problems`, and so is
    a part of a page that had to be left out."""
    from cartoagent.pages.context import Context
    ctx = Context(Path(root).resolve())
    out = {}
    for rel, module in _modules():
        try:
            out[rel] = module.render(ctx, problems=problems)
        except Exception as e:                          # noqa: BLE001
            problems.append(f"{rel}: {type(e).__name__}: {e}")
    return ctx, out


def tracked_pages(root):
    """{page relative to the Runbook: its text} for every page written here, as it would be written now. Nothing
    is written."""
    return _texts(root, [])[1]


def _old_places(root):
    """Where earlier versions wrote a file, relative to the Runbook, for the files that are there now:
    guide.html, cache/status.js and `<stem>.html` beside each `<stem>.ipynb` of a notebooks/ folder."""
    out = [rel for rel in (GUIDE_PAGE, STATUS_FILE) if (root / rel).is_file()]
    try:
        from cartoagent.notebook import layout
        books = layout.notebooks(root)
    except Exception:                                   # noqa: BLE001  (no notebooks to speak of)
        books = []
    for nb in books:
        page = nb.with_suffix(".html")
        if nb.parent.name == "notebooks" and page.is_file():
            out.append(page.relative_to(root).as_posix())
    return out


def old_files(root):
    """The files of earlier versions in a Runbook folder that cartoagent wrote, relative to it: guide.html,
    cache/status.js and the page beside a notebook. Only a file whose first bytes are those of a cartoagent
    page (or of the status file) is listed; `write_all` deletes these and nothing else."""
    root = Path(root).resolve()
    return [rel for rel in _old_places(root) if written_by_cartoagent(root / rel)]


def foreign_files(root):
    """Files that sit where earlier versions wrote a page (guide.html, `<stem>.html` beside a notebook) and that
    cartoagent did not write. They are never changed or deleted."""
    root = Path(root).resolve()
    return [rel for rel in _old_places(root) if rel != STATUS_FILE and not written_by_cartoagent(root / rel)]


def write_all(root):
    """Write the pages of the Runbook folder `root`, bring the Report notebook's first cell up to date, and take
    away the pages of earlier versions that cartoagent wrote (`old_files`).

    Returns {"runbook": its name, "pages": every page, "written": those whose bytes differed (and the Report
    notebook when its first cell was written), "removed": the files taken away, "left": the files in those
    places that cartoagent did not write and so did not touch, "problems": what could not be made, as plain
    lines}."""
    root = Path(root).resolve()
    problems = []
    ctx, texts = _texts(root, problems)
    written = []
    for rel, text in texts.items():
        try:
            if write_text(root / rel, text):
                written.append(rel)
        except OSError as e:
            problems.append(f"{rel}: {e}")
    try:
        from cartoagent.pages import report_cell
        nb = report_cell.update(root, ctx)
        if nb:
            written.append(nb)
    except Exception as e:                              # noqa: BLE001
        problems.append(f"the first cell of the Report notebook: {type(e).__name__}: {e}")
    removed = []
    for rel in old_files(root):
        try:
            (root / rel).unlink()
            removed.append(rel)
        except OSError as e:
            problems.append(f"{rel}: not taken away: {e}")
    return {"runbook": ctx.name, "pages": list(texts), "written": written, "removed": removed,
            "left": foreign_files(root), "problems": problems}


def say_removed(removed):
    """One log line for each file `write_all` took away, so that no command deletes a file without saying so."""
    import logging
    for rel in removed or ():
        logging.getLogger("cartoagent").info("removed %s (a page written by an earlier version of cartoagent; "
                                             "it is no longer made)", rel)


def check(root):
    """What is behind: [{"page": relative to the Runbook, "why": "not written yet" | "not what would be written
    now" | CELL_BEHIND | OLD_FILE}], the pages compared byte for byte. Nothing is written. A leftover
    cache/status.js is not named (it is never tracked), and neither is a file cartoagent did not write."""
    root = Path(root).resolve()
    from cartoagent.pages.context import Context
    ctx = Context(root)
    behind = []
    for rel, module in _modules():
        text = module.render(ctx)
        try:
            same = (root / rel).read_bytes() == text.encode("utf-8")
        except OSError:
            behind.append({"page": rel, "why": "not written yet"})
            continue
        if not same:
            behind.append({"page": rel, "why": "not what would be written now"})
    try:
        from cartoagent.pages import report_cell
        if report_cell.behind(root, ctx):
            behind.append({"page": ctx.report_notebook, "why": CELL_BEHIND})
    except Exception:                                   # noqa: BLE001  (unreadable: notebook status says so)
        pass
    behind += [{"page": rel, "why": OLD_FILE} for rel in old_files(root) if rel != STATUS_FILE]
    return behind


def refresh_after(command, root):
    """Bring the pages of a Runbook up to date at the end of the command named `command` ("notebook run"). Never
    raises. Nothing is written when CARTOAGENT_PAGES=off, or while the Runbook has no Front page yet (pages
    appear with `cartoagent runbook index`, `runbook new` or `report export`, not by themselves).

    Returns {"written": [...], "removed": [the pages of earlier versions taken away], "warning": None or one
    line "the pages were not updated: ..."}."""
    out = {"command": str(command), "written": [], "removed": [], "warning": None}
    try:
        root = Path(root).resolve()
        if not pages_wanted() or not (root / FRONT_PAGE).is_file():
            return out
        res = write_all(root)
        out["written"] = res["written"]
        out["removed"] = res["removed"]
        if res["problems"]:
            out["warning"] = "the pages were not updated: " + "; ".join(res["problems"][:3])
    except Exception as e:                              # noqa: BLE001  (a page never fails a command)
        out["warning"] = f"the pages were not updated: {type(e).__name__}: {e}"
    return out
