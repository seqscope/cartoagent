"""`cartoagent notebook status`: the state of the notebooks of a Runbook, judged from the files on disk.

Nothing is run and nothing is written. Each notebook gets one or more of: fails to run; notebook edited since its
results were made; something it reads has changed since its results were made; a result was changed or deleted
by hand; reads or writes something it does not declare; up to date. A file under a unit's results/ that no
notebook makes is listed with --files. "Changed" always means the content differs; file times are not used.

A notebook is out of date when it was edited, when something it reads changed, when a file it makes is missing,
when it was not yet run clean, or when a file it needs is itself not ready. A common notebook that nothing reads
is an exploration notebook: it is shown, and never makes the Runbook not clean.
"""

from cartoagent import notebook as NBK
from cartoagent.cli import echo
from cartoagent.errors import UserFixableError
from cartoagent.notebook import status as S

from . import _common as C


def register(sub):
    p = sub.add_parser(
        "status", help="what is up to date, edited, out of date or not declared (reads only)",
        description="The state of every notebook of a Runbook, judged from the files on disk: the notebooks, "
                    "their run files and the content of every file a run file names. Nothing is run. Exit 0; "
                    "with --strict exit 4 when a required notebook is not clean.")
    p.add_argument("notebooks", nargs="*", metavar="NOTEBOOK",
                   help="only these notebooks (default: all). " + C.NOTEBOOK_HELP)
    C.add_runbook_arg(p)
    p.add_argument("--strict", action="store_true",
                   help="exit 4 when a required notebook is out of date, fails to run or reads or writes "
                        "something it does not declare")
    p.add_argument("--files", action="store_true",
                   help="also print one line for each result file, and each reason and note in full")
    p.set_defaults(func=run)


NOT_WHOLE = "its results come from cells run one at a time, not from a run of the whole notebook"
READS_BEHIND = "not changed itself, but a notebook it reads from is out of date"

# why a file that a notebook reads is not ready (notebook.FILE_REASONS), in plain words
FILE_WORDS = {
    "step-edited": "the cell that makes it was edited after it was made",
    "not-run-clean": "it was made by a cell run on its own, not by a run of the whole notebook",
    "input-changed": "something it was made from has changed",
    "changed-by-hand": "it was changed by hand after it was made",
    "missing": "it is not there",
}


# the same for a file whose cell was not edited itself (cause cell-above-changed)
WAITS_WORDS = "the cell that makes it has not been run since a cell above it changed"
MANY_FILES = 3      # more reasons about single files than this are said in one sentence (--files: each one)


def file_words(y):
    """Why a file is not ready, from an evidence entry or a `needs-not-ready` reason, in plain words."""
    if y.get("cause") == S.ABOVE_CHANGED:
        return WAITS_WORDS
    return FILE_WORDS.get(str(y.get("reason")), str(y.get("reason")))


def result_line(f):
    """The line --files prints for one result file. Why a file is not ready is said in the words used for a
    notebook that reads it, never as a key of the JSON."""
    said = NBK.CATEGORIES[f["category"]]
    if f.get("detail") in FILE_WORDS:
        said = "not ready: " + file_words({"reason": f["detail"], "cause": f.get("cause")})
    elif f.get("detail"):
        said += f" ({f['detail']})"
    return f"{f['path']}: {said}" + (f"; made by {f['made_by']}" if f.get("made_by") else "")


def state_text(row):
    """The state of one notebook in a few words."""
    text = NBK.CATEGORIES[row["primary"]]
    if row["primary"] == "up-to-date" and row.get("out_of_date"):
        # nothing of its own changed, so "up to date [out of date]" would contradict itself
        if any(y.get("detail") == "needs-not-ready" for y in row.get("why") or []):
            text = READS_BEHIND
        elif row.get("run_clean") is False:
            text = NOT_WHOLE
    elif row["primary"] == "up-to-date" and row.get("run_clean") is False:
        text += ", but " + NOT_WHOLE
    return text


def _cells(numbers):
    numbers = [str(c) for c in numbers]
    return ("cell " if len(numbers) == 1 else "cells ") + ", ".join(numbers)


def _why_text(y, notebook=None, option=""):
    """One reason in a sentence a person can act on. `notebook`: the notebook the reason is about, and
    `option`: how the Runbook is named, for the command a sentence gives."""
    detail, path = str(y.get("detail") or ""), y.get("path")
    paths = ", ".join(y.get("paths") or [])
    run = f"cartoagent notebook run {notebook}{option}" if notebook else "cartoagent notebook run NOTEBOOK"
    if detail == "not-run-clean":
        one = len(y.get("cells") or []) == 1
        return (f"{_cells(y.get('cells') or [])} {'was' if one else 'were'} run on {'its' if one else 'their'} "
                f"own (a try), so what {'it' if one else 'they'} made does not count yet. To make it count, run "
                f"the whole notebook: {run}")
    if detail == "needs-not-ready":
        maker = f"made by {y['notebook']}" if y.get("notebook") else "no notebook makes it"
        return f"it reads {path}, which is not ready: {file_words(y)} ({maker})"
    if detail == "never_run":
        return f"this notebook has not been run yet. To run it: {run}"
    if detail == "step-edited":
        return f"cell {y.get('cell')} was edited after its results were made"
    if detail == S.ABOVE_CHANGED:
        return _above_text([y.get("cell")], y.get("above") or [], y.get("changed") or [])
    if detail == "free-cell-code":
        return (f"{_cells(y.get('cells') or [])}: code typed in the cell that is not a cartoagent command, changed "
                "since the last run of the whole notebook")
    if detail == "script":
        return f"the saved script {path} changed after the results were made"
    if detail == "intermediate-changed":
        return f"{path}, a file this notebook makes and then reads, has changed since the run"
    if y.get("category") == "input-changed":
        return (f"it reads {path}, which is not there any more" if detail == "missing" else
                f"it reads {path}, which has changed since the results were made")
    if y.get("category") == "result-changed":
        if detail == "changed":
            return f"{path} was changed by hand after the run (a new run would overwrite the change)"
        if detail == "missing":
            return f"{path} was made by a run and is not there any more"
        if detail == S.NOT_MADE_HERE:
            return f"not made yet on this computer: {paths}. To make them: {run}"
        if detail == S.REBUILT_DIFFERS:
            parts = str(path or "").split("/")
            item = f" {parts[1]}" if len(parts) > 2 and parts[0] == "items" else ""
            return (f"{path}: the new image differs from the kept one and was not accepted. To compare them: "
                    f"cartoagent figures verify{item}{option}")
    if detail == "read-not-declared":
        return f"it reads {path}, which the needs list in its first code cell does not name"
    if detail == "write-not-declared":
        return f"it writes {path}, which the makes list in its first code cell does not name"
    if detail == "write-outside-unit":
        return f"it writes {path}, which lies outside its own folder"
    if detail == "declared-not-made":
        return f"the makes list in its first code cell names {path}, and the last run did not write it"
    if y.get("category") == "fails":
        where = f"cell {y['cell']} stopped" if y.get("cell") is not None else "it stopped"
        return f"{where}: {y.get('message')}" if y.get("message") else where
    # anything else: the words as they are (a layout rule, a message)
    parts = [] if y.get("message") else [detail]
    if path:
        parts.append(str(path))
    elif paths:
        parts.append(paths)
    if y.get("cell") is not None:
        parts.append(f"cell {y['cell']}")
    if y.get("cells"):
        parts.append(_cells(y["cells"]))
    if y.get("rule"):
        parts.append(f"breaks the layout rule {y['rule']}")
    if y.get("message"):
        parts.append(str(y["message"]))
    return " ".join(p for p in parts if p)


def _above_text(cells, above, changed=()):
    """`cells 9, 11 have not been run since cell 7 changed`: cells that are as they were when they ran, below
    a cell that changed since. `changed`: the cells shown to have changed; `above`: the cells that may be the
    one (none: it cannot be told which)."""
    one = len(cells) == 1
    it = "it" if one else "them"
    if changed:
        since = f"{_cells(changed)} changed"
    elif 1 <= len(above) <= MANY_FILES:
        which = f"cell {above[0]}" if len(above) == 1 else \
            "cell " + ", ".join(str(c) for c in above[:-1]) + f" or {above[-1]}"
        since = f"a cell above {it} changed ({which} sets values {'it uses' if one else 'they use'})"
    else:
        since = f"a cell above {it} was changed, added or removed"
    return (f"{_cells(cells)} {'has' if one else 'have'} not been run since {since}; "
            f"{'it was' if one else 'they were'} not edited")


def _is_file_reason(y):
    """A reason about one file the notebook reads: not ready, changed or gone."""
    if y.get("detail") == "needs-not-ready":
        return True
    return y.get("category") == "input-changed" and y.get("detail") in ("changed", "missing") \
        and not str(y.get("path") or "").startswith("dataset:")


def _files_sentence(found, notebook, option, short):
    """Many reasons about single files as one sentence: how many files, which notebooks have to run first,
    and the command that clears it."""
    n = len(dict.fromkeys(y.get("path") for y in found))
    makers = list(dict.fromkeys(short(y["notebook"]) for y in found
                                if y.get("detail") == "needs-not-ready" and y.get("notebook")))
    if makers:
        first = makers[0] if len(makers) == 1 else ", ".join(makers[:-1]) + " and " + makers[-1]
        return (f"{n} of the files it reads are not ready or were made again: {first} "
                f"{'has' if len(makers) == 1 else 'have'} to be run as a whole first (--files lists the files). "
                f"To bring everything up to date: cartoagent notebook run --out-of-date --all{option}")
    return (f"{n} of the files it reads have changed since its results were made (--files lists them). To "
            f"bring it up to date: cartoagent notebook run {short(notebook)}{option}")


def why_lines(row, option="", files=False, short=str):
    """The reasons of one notebook as sentences. Cells that wait for the same cell above them share one
    sentence, and more than MANY_FILES reasons about single files are one sentence with a count (`files`: each
    one is said). `short`: the name a command takes for a notebook."""
    why = list(row.get("why") or [])
    about_files = [y for y in why if _is_file_reason(y)]
    fold = not files and len(dict.fromkeys(y.get("path") for y in about_files)) > MANY_FILES
    out, waiting, folded = [], {}, False
    for y in why:
        if y.get("detail") == S.ABOVE_CHANGED:
            key = (tuple(y.get("above") or []), tuple(y.get("changed") or []))
            if key not in waiting:
                waiting[key] = len(out)
                out.append([])                              # filled below, at the place of the first such cell
            out[waiting[key]].append(y.get("cell"))
        elif fold and _is_file_reason(y):
            if not folded:
                folded = True
                out.append(_files_sentence(about_files, row["notebook"], option, short))
        else:
            out.append(_why_text(y, short(row["notebook"]), option))
    by_place = {place: key for key, place in waiting.items()}
    return [_above_text(x, *by_place[i]) if isinstance(x, list) else x for i, x in enumerate(out)]


def _note_text(n):
    """One note in a sentence. A note never makes anything out of date."""
    kind, who, path = n.get("note"), n.get("notebook"), n.get("path")
    if kind == "declared_not_read":
        return (f"{who} lists {path} among the files it needs, but its last run did not read it. Nothing is wrong "
                "with the results and nothing has to be done; the list is in the first code cell of the notebook, "
                "and you may ask the agent to tidy it")
    if kind == "tool_changed":
        return (f"{who}: cartoagent has changed since this notebook was last run as a whole. Nothing is out of "
                "date for it")
    if kind == "run_file_unreadable":
        return f"{who}: the record of its runs cannot be read ({n.get('message')}). To write it again, run the notebook"
    if kind == "kept, not reproducible":
        return f"{path} is kept although a run no longer makes the same file (kept, not reproducible)"
    if n.get("message"):
        return f"{path or who}: {n['message']}"
    return f"{kind}: {path or who or ''}".rstrip(": ")


def lines(state, files=False, root=None):
    """The text output: one line per notebook, its reasons below it, and with files one line per result.
    `root`: the Runbook folder, so that each command a line gives names the Runbook the way that reaches it."""
    option, short = "", str
    if root is not None:
        from cartoagent import runbook as rbmod
        from cartoagent.notebook import layout
        option = rbmod.option(root)
        names = {}

        def short(notebook):                  # the name a command takes: 01-regions for the one notebook there
            if notebook not in names:
                names[notebook] = layout.short_name(root, notebook)
            return names[notebook]
    out = head(state, root).split("\n")
    for r in state["notebooks"]:
        marks = []
        if r["out_of_date"]:
            marks.append("out of date")
        if r["exploration"]:
            marks.append("exploration: nothing reads it")
        if r.get("check_state"):
            marks.append(r["check_state"])
        line = f"  {r['notebook']}: {state_text(r)}"
        if marks:
            line += " [" + "; ".join(marks) + "]"
        if r.get("seconds") is not None:
            line += f" ({C.rough_time(r['seconds'])} to run)"
        out.append(line)
        out += [f"      {line}" for line in why_lines(r, option, files, short)]
    for rule in state["rules"]:
        out.append(f"  layout rule broken: {rule['rule']}: {rule['notebook']}"
                   + (f" ({rule['path']})" if rule.get("path") else ""))
    if files:
        out += ["  " + result_line(f) for f in state["results"]]
    else:
        loose = [f["path"] for f in state["results"] if f["category"] == "no-notebook"]
        if loose:
            out.append(f"  {len(loose)} result file(s) that no notebook makes (--files lists them)")
    # a note that asks nothing of the reader is counted, not printed (with --files each one is printed)
    quiet = [n for n in state["notes"] if n.get("note") in QUIET_NOTES and not files]
    for n in state["notes"]:
        if n not in quiet:
            out.append(f"  note: {_note_text(n)}")
    if quiet:
        one = len(quiet) == 1
        out.append(f"  {len(quiet)} {'note that needs' if one else 'notes that need'} no action (nothing is wrong "
                   f"with the results; --files shows {'it' if one else 'them'})")
    if state["out_of_date"]:
        out.append("out of date, in the order of a run: " + ", ".join(state["out_of_date"]))
        out.append(f"to run them: cartoagent notebook run --out-of-date --all{option}")
    elif state["clean"]:
        behind = [r for r in state["notebooks"] if not _current(r)]
        if not behind:
            out.append("Nothing to run: every notebook is up to date.")
        elif all(r.get("exploration") for r in behind):
            out.append("Nothing has to be run: every notebook that another notebook or the Report reads is up to "
                       "date. (A notebook marked \"exploration: nothing reads it\" may stay as it is.)")
        else:
            out.append("Nothing to run. The lines above say what else needs a look.")
    return out


QUIET_NOTES = ("declared_not_read", "tool_changed")


def _current(row):
    return row.get("primary") == "up-to-date" and not row.get("out_of_date")


def head(state, root=None):
    """The first line, counted as the Front page counts: 'Runbook toy: 11 of 11 notebooks up to date', with the
    folder the command read, so that the reader sees which copy the answer is about."""
    rows = state["notebooks"]
    counted = [r for r in rows if not r.get("exploration")]
    line = f"Runbook {state['runbook']}: "
    if not rows:
        line += "no notebooks yet"
    else:
        good = sum(1 for r in counted if _current(r))
        line += f"{good} of {len(counted)} notebook{'' if len(counted) == 1 else 's'} up to date"
        other = len(rows) - len(counted)
        if other:
            line += f" ({other} more that nothing reads)"
        if not state["clean"] and good == len(counted):
            line += "; something else needs a look (see below)"
    if root is not None:
        line += f"\nRunbook folder: {root}"
    return line


def run(args):
    root = C.need_layout(C.runbook_root(args, near=args.notebooks))
    chosen = [C.find(root, t) for t in args.notebooks] or None
    state = S.judge(root, notebooks=chosen)
    for line in lines(state, files=args.files, root=root):
        echo(line)
    if args.strict and not state["clean"]:
        # `clean` is always of the whole Runbook, so the notebooks named in the message are too
        rows = S.judge(root)["notebooks"] if chosen else state["notebooks"]
        bad = [r["notebook"] for r in rows
               if not r["exploration"] and (r["out_of_date"] or "fails" in r["categories"]
                                            or "undeclared" in r["categories"])]
        err = UserFixableError(f"the Runbook {state['runbook']} is not clean: " + ", ".join(bad))
        err.result = state
        raise err
    return state
