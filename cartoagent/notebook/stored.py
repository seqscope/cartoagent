"""Whether a notebook file holds the outputs of a run of the whole notebook.

A notebook of a Runbook is kept as it was after `cartoagent notebook run`: every code cell numbered, every cell
that shows something with what it showed. A notebook written but never run, or run without storing (`--no-save`,
outputs cleared in an editor), shows a reader the code and nothing of what it gave. This is judged from the
tracked files alone (the .ipynb and its run file), so every copy of a Runbook gives the same answer.

    state(path)                    what the file and its run file say (see the function)
    lacking(st)                    whether that makes the notebook one "without the outputs of a run"
    sentence(st, short, runbook)   the same in one plain sentence, with the command to run

`lacking` is the one rule; `cartoagent.runbook.without_outputs` applies it to the notebooks of a Runbook, and
notebook status, runbook check, report export and the Front page all read that list. A notebook that was run as
a whole, holds every output and was edited afterwards is not on it: it is out of date, which is another thing.
"""

import ast
from pathlib import Path

from cartoagent.notebook import hashing, runfile

# the calls that always show something when they run: every call of the cell helper (nb.step, nb.show, ...) and
# viewer.show_map. A step cell without one of them (imports of cartoagent, a constant, `desc =
# viewer.describe(...)`) is numbered by a run and rightly shows nothing.
PRINTING_CALLS = tuple(hashing.HELPER_CALLS) + (hashing.VIEWER_SHOW,)


def prints(source):
    """Whether a step cell with this source shows something when it runs: it holds a call of the cell helper
    or of viewer.show_map (also inside its loop)."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        if isinstance(f, ast.Attribute) and f.attr in PRINTING_CALLS:
            return True
        if isinstance(f, ast.Name) and f.id == hashing.VIEWER_SHOW:
            return True
    return False


def state(path):
    """{code_cells, not_numbered: [cell index], no_output: [cell index], run_whole: bool, not_saved: bool,
    never_run: bool, ok: bool} for the notebook at `path`.

    not_numbered: non-empty code cells without an execution count (never run, or cleared).
    no_output:    step cells that show something when they run (`prints`) and hold no stored output.
    run_whole:    the run file records a run of the whole notebook that went through, for the code as it is
                  now, and the outputs of that run were stored in the file.
    not_saved:    the run file records such a run, but its outputs were not stored (`clean.outputs_saved` is
                  false: --no-save, or the file was changed while it ran).
    never_run:    no code cell is numbered and no run of the whole notebook is on record.
    ok:           run_whole and nothing in not_numbered or no_output."""
    path = Path(path)
    nb = hashing.read(path)
    raw = {i: c for i, c in enumerate(nb.get("cells", []))}
    code, not_numbered, no_output = 0, [], []
    for row in hashing.cells(nb):
        if row["type"] != "code" or row["kind"] == "empty":
            continue
        code += 1
        cell = raw[row["index"]]
        if cell.get("execution_count") is None:
            not_numbered.append(row["index"])
        if row["kind"] == "step" and not cell.get("outputs") and prints(row["source"]):
            no_output.append(row["index"])
    run = runfile.load(path) or {}
    clean = run.get("clean") or {}
    ran = bool(clean.get("ok")) and clean.get("code_sha256") == hashing.code_sha256(nb)
    not_saved = ran and clean.get("outputs_saved", True) is False
    run_whole = ran and not not_saved
    never_run = code > 0 and len(not_numbered) == code and not ran
    return {"code_cells": code, "not_numbered": not_numbered, "no_output": no_output, "run_whole": run_whole,
            "not_saved": not_saved, "never_run": never_run,
            "ok": code == 0 or (run_whole and not not_numbered and not no_output)}


def lacking(st):
    """Whether a notebook with this `state` is without the outputs of a run of the whole notebook: never run,
    a code cell without a number, a cell that shows something without its output, or a last run whose outputs
    were not stored. False for a notebook that holds them all and was edited since (it is out of date)."""
    return bool(st["never_run"] or st["not_numbered"] or st["no_output"] or st.get("not_saved"))


def sentence(st, short, runbook):
    """One plain sentence for a notebook whose file does not hold its outputs, ending in the command to run;
    None when `st` (from `state`) is ok."""
    if st["ok"]:
        return None
    run = f"cartoagent notebook run {short} --runbook {runbook}"
    if st["never_run"]:
        return (f"this notebook was never run as a whole, so its file holds no outputs "
                f"({st['code_cells']} code cell{'' if st['code_cells'] == 1 else 's'}). Run: {run}")
    if st.get("not_saved"):
        shows = "no outputs" if len(st["not_numbered"]) == st["code_cells"] else "older outputs"
        return ("the last run of this notebook did not store its outputs (it was run with --no-save, or the "
                f"file was changed while it ran), so the file shows {shows}. Run: {run}")
    if st["not_numbered"] or st["no_output"]:
        cells = sorted(set(st["not_numbered"]) | set(st["no_output"]))
        named = ("cell " if len(cells) == 1 else "cells ") + ", ".join(str(i) for i in cells)
        return (f"{named} {'holds' if len(cells) == 1 else 'hold'} no stored output. This happens when cells "
                "were run one at a time, when a cell was added after the last run, when the notebook was run "
                f"with --no-save, or when the outputs were cleared in an editor. Run the whole notebook: {run}")
    return f"no run of the whole notebook is on record for the code as it is now. Run: {run}"
