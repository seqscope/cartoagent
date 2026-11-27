"""`cartoagent notebook run`: run notebooks in a fresh session.

    cartoagent notebook run NOTEBOOK [NOTEBOOK ...]      a clean run of the named notebooks, makers first
    cartoagent notebook run --out-of-date                runs nothing: lists what is out of date and asks (exit 3)
    cartoagent notebook run --out-of-date --all          a clean run of every out-of-date notebook, and of
                                                         every notebook whose file holds no outputs of a run
    cartoagent notebook run --out-of-date NOTEBOOK ...   a clean run of those of the named ones that are out of date
    cartoagent notebook run --all                        a clean run of the whole Runbook: redoes everything
    cartoagent notebook run NOTEBOOK --cells 3,4         the everyday route: chosen cells only (not a clean run)

A clean run starts a fresh session with this Python, runs every cell from top to bottom and stops at the first
error. When it goes through, the notebook file gets its outputs and the run file beside it is written; when it
fails, both stay as they were and the run file notes the failure. The full text of each step is in logs/ of
the unit's cache folder, <runbook>/cache/<unit>/ (the unit's `cache` is a link to it).

What is printed while it runs (stderr): in a terminal one line for each notebook, which changes as the cells
go by; elsewhere (a pipe, a log file) one line when each cell ends. When everything is done, an empty line and
one result line for each notebook follow. With -v or --json: one line when each cell starts and one when it
ends, and the result line of a notebook right after it (the form of earlier versions). The JSON result is the
same in every form.

--out-of-date --all judges again when its list is done: a notebook that became out of date because one of
the list ran (it reads a file that was written again) runs in the same call, each notebook once, so one call
leaves nothing out of date unless a notebook failed.

Before anything runs, the files the chosen notebooks need are judged. When one of them must be made again first
by a notebook that was not chosen, nothing runs (exit 4): the message and `result.rerun` name the notebooks and
the exact command. With nothing of that kind the results on disk are used as they are.

--all empties the cache folder of each unit (<runbook>/cache/<unit>/) just before its first notebook runs,
and of no other unit (an item's cache/rebuilt/ is kept; the link `cache` in the unit stays). A clean run of an item notebook leaves the item's results/ (the kept image)
exactly as it was: what the run wrote there is in the item's cache/rebuilt/ afterwards, to compare with
`cartoagent figures verify` and to take with `cartoagent figures accept`
(cartoagent.item_notebook.run_item). Chosen cells (--cells) of an item notebook still write straight into its
results/; when the item has an item.json (a kept image) and the cells replaced a file there, `result.warnings`
names the files. A common notebook that nothing reads (exploration) is not run by --all or
--out-of-date and is left exactly as it is; it is listed under `skipped`. It can be run by name. One
exception: a notebook whose file does not hold the outputs of a run of the whole notebook (never run, outputs
cleared, last run with --no-save; `cartoagent.runbook.without_outputs`) is run by --out-of-date, required or
not and also when it is otherwise up to date, because no notebook of a Runbook may stay that way. So
`--out-of-date --all` is the one command that clears that list. The same holds for a notebook whose run record
names another Runbook (`cartoagent.runbook.run_elsewhere`): it was copied here with its outputs and results,
and running it here is what makes them this Runbook's own.

On a copy of the Runbook that came without its cache (`layout.copy_has_no_cache`), nothing runs (exit 4) when a
chosen notebook reads cache files that the run would not make itself (`cache_needed`, from its run file: with
--cells, the files the steps of the chosen cells read, since the steps above them are not run). The message
says that the cache was not copied and to do this on the computer that ran the notebooks. A run that stops at a
missing cache file that the run file could not show (code that is not a cartoagent command) gets the same
answer.

--threads N (or the global `cartoagent -t N notebook run`) sets CARTOAGENT_THREADS=N for the session and so for
every step, each of which is a process of its own; without it the steps read CARTOAGENT_THREADS as it is, else 8.
The thread count is not part of a step's hash.

--cells runs, in a fresh session, the needs / makes cell, the cells above the last chosen cell that set values,
and the chosen cells. Their entries in the run file are marked as not from a clean run, so for what they wrote
`notebook status` says that its results come from cells run one at a time until the whole notebook is run clean.

Exit codes: 0 all ran; 3 a step needs a decision (its `choices` are passed through) or --out-of-date alone;
4 a notebook failed in its Python code, something must be re-run first, or a layout rule is broken; 5 a tool
of a step failed. With --keep-going the exit code is that of the first failure.

A shell that may not open a local connection (a coding agent that runs its commands in a sandbox) cannot start
the usual session. The notebooks then run without one, and one line says so; the notebook files and run files
come out the same (`cartoagent.notebook.runner`, "The session"). When that way cannot start either, nothing is
run: exit code 5 with the `error` key `NoLocalConnection`, and a message that says what to tell the user.
"""

import contextlib
import os
import re
import shutil
import sys

from cartoagent import cli, errors, item_notebook, tools
from cartoagent import notebook as NBK
from cartoagent.cli import echo
from cartoagent.figure_commands import ExampleHelp
from cartoagent.notebook import layout, runner, status as S

from . import _common as C

EXPLORATION = "exploration: nothing reads it"


def register(sub):
    p = sub.add_parser(
        "run", help="a clean run of notebooks in a fresh session, or chosen cells with --cells",
        description="Run notebooks of a Runbook in a fresh session: by name, the out-of-date ones "
                    "(--out-of-date with --all or names; alone it only lists them and exits 3), or all of them "
                    "(--all). Makers run before their readers. --cells runs chosen cells of one notebook, which "
                    "is not a clean run. Needs the extra: pip install 'cartoagent[notebook]'.",
        epilog="example:\n"
               "  cartoagent notebook run 01-regions --runbook NAME\n"
               "  cartoagent notebook run --out-of-date --all --threads 2 --runbook NAME\n\n"
               "The first line runs one notebook by its name. The second runs every notebook that is out of date, "
               "and the tools of every step use 2 threads.",
        formatter_class=ExampleHelp)
    p.add_argument("notebooks", nargs="*", metavar="NOTEBOOK", help=C.NOTEBOOK_HELP)
    C.add_runbook_arg(p)
    p.add_argument("--out-of-date", action="store_true",
                   help="only notebooks that are out of date or whose file holds no outputs of a run made in "
                        "this Runbook (never run, outputs cleared, run with --no-save, or run in another "
                        "Runbook and copied here). Alone: run nothing, list them and exit 3; "
                        "with --all: run all of them; with names: run those of the named ones")
    p.add_argument("--all", action="store_true",
                   help="every required notebook (not the exploration ones, except with --out-of-date one "
                        "that holds no outputs of a run). Without --out-of-date this redoes the whole Runbook "
                        "and empties the cache folder of each unit it runs (<runbook>/cache/<unit>/)")
    p.add_argument("--cells", metavar="I,J",
                   help="run only these cells of one notebook (numbers as `notebook show` prints them); not a "
                        "clean run")
    p.add_argument("--timeout", type=float, default=None, metavar="SECONDS",
                   help="longest time for one cell (default: no limit)")
    p.add_argument("--keep-going", action="store_true",
                   help="after a failure go on with the notebooks that do not need the one that failed")
    p.add_argument("--threads", dest="step_threads", type=int, default=None, metavar="N",
                   help="threads for the tools of every step (sets CARTOAGENT_THREADS for the steps; each step is "
                        "a process of its own). The same as `cartoagent -t N notebook run`. Default: "
                        "CARTOAGENT_THREADS, else 8. The count is not part of a step's hash")
    p.add_argument("--no-save", action="store_true",
                   help="do not write the outputs back into the notebook file. The run file is still written and "
                        "says that the outputs were not stored, so the notebook is not ready to hand over until "
                        "it is run again without this option")
    p.set_defaults(func=run)


# ------------------------------------------------------------------------------------------------ what to run

def _option(root):
    """` --runbook X` for a command a message gives, with the X that reaches this Runbook folder."""
    from cartoagent import runbook as rbmod
    return rbmod.option(root)


def _reason(e):
    """Why a file is not ready (an evidence entry): the key the JSON carries, then the same in plain words."""
    from .status import FILE_WORDS, file_words
    reason = e["reason"]
    return f"{reason}: {file_words(e)}" if reason in FILE_WORDS else str(reason)


def _short(root):
    """A function that gives the name a command takes for a notebook: 01-regions for the one notebook of that
    unit, else its path from the Runbook folder."""
    from cartoagent.notebook import layout
    return lambda notebook: layout.short_name(root, notebook)


_CELL_END = re.compile(r"  (ok|failed|needs a decision) \d+ s$")


class Progress:
    """What a run prints while it goes, from the two lines the runner gives for each cell (one when it starts,
    one when it ends). full: both lines, as they come. Else, in a terminal: one line for each notebook, written
    over as the cells go by (`close` ends it, and leaves the last line on the screen); elsewhere: the line of
    each cell's end. `said`: whether anything was printed."""

    def __init__(self, full=False, stream=None):
        self.stream = stream if stream is not None else sys.stderr
        self.full = full
        self.terminal = not full and bool(getattr(self.stream, "isatty", lambda: False)())
        self.open = self.said = False

    def __call__(self, line):
        end = _CELL_END.search(line)
        if self.terminal:
            width = max(20, shutil.get_terminal_size((80, 24)).columns - 1)
            shown = line if len(line) <= width else self._fit(line, end, width)
            self.stream.write("\r\x1b[2K" + shown)
            self.open = True
            if end and end.group(1) != "ok":
                self.close()                                # a cell that failed stays on the screen
        elif self.full or end:
            self.stream.write(line + "\n")
        else:
            return
        self.said = True
        self.stream.flush()

    @staticmethod
    def _fit(line, end, width):
        tail = end.group(0) if end else ""
        return line[:max(0, width - len(tail) - 4)].rstrip() + " ..." + tail

    def close(self):
        """The end of a notebook: the line that was written over stays, and the next one starts below it."""
        if self.open:
            self.stream.write("\n")
            self.stream.flush()
            self.open = False


def _lacking(root, rows):
    """The notebooks whose file does not hold the outputs of a run of the whole notebook made in this Runbook:
    never run, outputs cleared, or last run with --no-save (the one rule, `cartoagent.runbook.without_outputs`),
    and those whose run record names another Runbook (`cartoagent.runbook.run_elsewhere`: the notebook was
    copied here with its outputs)."""
    from cartoagent import runbook as rbmod
    out = set()
    for rule in (rbmod.without_outputs, rbmod.run_elsewhere):
        try:
            out |= {rel for rel, _ in rule(root, list(rows))}
        except Exception:   # noqa: BLE001 - a notebook that cannot be read is said by `notebook status`
            pass
    return out


def _ask_out_of_date(state, rows, root=None, lacking=()):
    """--out-of-date alone: nothing runs."""
    listed = [n for n in state["run_order"] if n in state["out_of_date"] or n in lacking]
    if not listed:
        echo("nothing is out of date")
        return {"ran": [], "failed": [], "skipped": [], "warnings": [], "out_of_date": [], "no_outputs": [],
                "message": "nothing is out of date"}
    no_outputs = [n for n in listed if n in lacking]
    parts = [f"{n} ({C.rough_time(rows[n].get('seconds'))}"
             + (", does not hold the outputs of a run made in this Runbook)" if n in lacking else ")")
             for n in listed]
    what = "are out of date" if not no_outputs else \
        "are out of date or do not hold the outputs of a run made in this Runbook"
    err = errors.AmbiguousError(
        f"{len(listed)} notebook(s) {what}, in the order of a run: " + "; ".join(parts)
        + ". Ask whether to run all of them or only some, then run one of the choices. To run all of them: "
        + f"cartoagent notebook run --out-of-date --all{_option(root)}",
        choices=["notebook run --out-of-date --all", "notebook run --out-of-date NOTEBOOK ..."])
    err.result = {"out_of_date": [{"notebook": n, "seconds": rows[n].get("seconds"), "why": rows[n]["why"]}
                                  for n in listed], "no_outputs": no_outputs}
    raise err


def _choose(args, state, rows, named, lacking=()):
    """(notebooks to run in order, skipped entries). `lacking`: the notebooks whose file holds no outputs of a
    run (`_lacking`); --out-of-date runs them like the out-of-date ones, also one that nothing reads."""
    order = state["run_order"]
    if args.out_of_date:
        if args.all:
            todo = [n for n in order if n in state["out_of_date"] or n in lacking]
            return todo, [e for e in _exploration(rows, order) if e["notebook"] not in todo]
        todo = [n for n in order if n in named and (rows[n]["out_of_date"] or n in lacking)]
        return todo, [{"notebook": n, "reason": "not out of date"} for n in order if n in named and n not in todo]
    if args.all:
        return [n for n in order if not rows[n]["exploration"]], _exploration(rows, order)
    return [n for n in order if n in named], []


def _exploration(rows, order):
    return [{"notebook": n, "reason": EXPLORATION} for n in order if rows[n]["exploration"]]


def _check_rules(state, todo):
    broken = [r for r in state["rules"]
              if r["notebook"] in todo or any(n in todo for n in r.get("notebooks") or [])]
    if not broken:
        return
    parts = [f"{r['rule']}: {r['notebook']}" + (f" ({r['path']})" if r.get("path") else "") for r in broken]
    err = errors.UserFixableError(
        "nothing was run: a layout rule is broken (" + "; ".join(parts) + "). An item reads only common results; "
        "a common notebook reads no item and no summary; no notebook needs what it makes itself through others; "
        "a needed file under results/ is made by a notebook.")
    err.result = {"rules": broken}
    raise err


def _check_needs(root, state, todo, cells=False):
    """Clear evidence that something the chosen notebooks need must be made again first, by a notebook that was
    not chosen: nothing runs (exit 4). Returns the findings instead when `cells` (the everyday route goes on
    with what is on disk and says so)."""
    st = S.load(root)
    found, seen = [], set()
    for n in todo:
        for e in S.evidence(root, n, state=st):
            if e["notebook"] in todo or (e["path"], e["reason"]) in seen:
                continue
            seen.add((e["path"], e["reason"]))
            if e["reason"] == "missing" and e["notebook"] is None and not _still_needed(st, e["path"]):
                # only the record of an earlier run names this file: the notebook read it then, and its
                # needs list names it no longer. The run that is asked for writes that record anew; a cell
                # that still reads the file stops with its own message.
                continue
            found.append(dict(e, needed_by=n))
    if not found or cells:
        return found
    makers = [n for n in state["run_order"] if any(e["notebook"] == n for e in found)]
    rerun = [{"notebook": m, "command": f"cartoagent notebook run {m}",
              "files": [{"path": e["path"], "reason": e["reason"]} for e in found if e["notebook"] == m]}
             for m in makers]
    problems = [e for e in found if e["notebook"] is None]
    both = [n for n in state["run_order"] if n in makers or n in todo]
    lines = [f"{e['path']} ({_reason(e)}" + (f", made by {e['notebook']})" if e["notebook"] else
                                             ", made by no notebook)") for e in found]
    msg = "nothing was run: " + "; ".join(lines) + "."
    if makers:
        short = _short(root)
        msg += (" Run these first, or together: cartoagent notebook run " + " ".join(short(n) for n in both)
                + _option(root))
    if problems:
        gone = [e for e in problems if e["reason"] == "missing"]
        if gone:
            short = _short(root)
            names = ", ".join(dict.fromkeys(short(e["needed_by"]) for e in gone))
            msg += (f" A file that is not there and that no notebook makes: put it back, or, when it is no "
                    f"longer used, take it off the needs list in the first code cell of {names} and run again.")
        if len(gone) < len(problems):
            msg += (" A file under results/ that no notebook makes has to be declared in the makes list of the "
                    "notebook that writes it.")
    err = errors.UserFixableError(msg)
    err.result = {"rerun": rerun, "problems": problems,
                  "command": "cartoagent notebook run " + " ".join(both) if makers else None}
    raise err


def _still_needed(st, path):
    """Whether the needs list of a notebook of the Runbook, as it stands now, names the file `path` (relative
    to the Runbook). `st`: the Runbook as `status.load` read it."""
    return any(layout.matches(rb, path) for n in st.nbs for _, rb in n.needs_rb)


def cache_needed(notebook, cells=None):
    """The cache files a run of this notebook would read without writing them first, from its run file (paths
    relative to the Runbook, at their real place). A clean run: what its steps read from a cache that no step
    of the notebook writes (another unit's cache, a file put there by hand). Chosen cells: what the steps of
    those cells read from the cache and do not write themselves, since the steps above them are not run; when
    a chosen step cell has no entry in the run file (new or edited), the reads of every step count. Reads of
    code that is not a cartoagent command are not recorded and cannot be told."""
    from cartoagent.notebook import hashing, parse, runfile

    def cached(step, key):
        return {layout.cache_spelling(f["path"]) for f in step.get(key) or []
                if isinstance(f, dict) and isinstance(f.get("path"), str) and layout.is_cache_path(f["path"])}

    steps = [s for s in (runfile.load(notebook) or {}).get("steps") or [] if isinstance(s, dict)]
    chosen = steps
    if cells:
        try:
            rows = [r for r in hashing.cells(parse.read(notebook)) if r.get("index") in cells]
        except ValueError:
            rows = []
        step_rows = [r for r in rows if r.get("kind") == "step"]
        mine = [s for s in steps if s.get("cell_sha256") in {r.get("cell_sha256") for r in step_rows}]
        if all(any(s.get("cell_sha256") == r.get("cell_sha256") for s in mine) for r in step_rows):
            chosen = mine
    reads = set().union(*(cached(s, "reads") for s in chosen)) if chosen else set()
    made = set().union(*(cached(s, "writes") for s in chosen)) if chosen else set()
    return sorted(reads - made)


def _refuse_without_cache(root, todo, cells, args):
    """On a copy that came without its cache (`layout.copy_has_no_cache`): nothing runs when a chosen notebook
    reads cache files that the run does not make (`cache_needed`). Called before anything is written."""
    need = {n: cache_needed(root / n, cells) for n in todo}
    need = {n: files for n, files in need.items() if files}
    if not need:
        return
    short = _short(root)
    n, files = next(iter(need.items()))
    shown = ", ".join(files[:3]) + (f" and {len(files) - 3} more" if len(files) > 3 else "")
    doing = "notebook run " + (f"{short(n)} --cells {args.cells}" if cells else " ".join(short(x) for x in todo))
    err = layout.cache_not_copied(
        root, doing,
        why=(f"{short(n)} reads files from it that " + ("the chosen cells do not make" if cells else
                                                         "the run does not make") + f": {shown}"))
    err.result.update(needs={k: v for k, v in need.items()})
    raise err


def _cache_failure(root, res, cells):
    """The "not copied" answer for a run that failed on a copy without its cache, when its message names a file
    in the cache (a read of code that is not a cartoagent command, which the run file cannot show). None when
    the failure is of another kind."""
    msg = str(res.get("message") or "")
    if res.get("ok") or f"{NBK.CACHE}/" not in msg or not \
            any(t in msg for t in ("No such file", "not found", "does not exist", "FileNotFoundError")):
        return None
    where = f"{res.get('notebook')}" + (f" cell {res['cell_index']}" if res.get("cell_index") is not None else "")
    return layout.cache_not_copied(root, f"notebook run {where}" + (" (chosen cells)" if cells else ""),
                                   why=f"the run stopped at a file it reads from it ({msg})")


def empty_cache(unit_folder, kind):
    """Delete what is in a unit's cache folder, <runbook>/cache/<unit>/ (an item's rebuilt/ is kept). The
    folder itself and the unit's link to it stay. Returns how many entries went."""
    cache = layout.cache_dir(unit_folder, make=False)
    if not cache.is_dir():
        return 0
    gone = 0
    for p in sorted(cache.iterdir()):
        if kind == "items" and p.name == "rebuilt":
            continue
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(p)
        else:
            p.unlink()
        gone += 1
    return gone


def _cache_shown(root, unit):
    """The cache folder of a unit (its path relative to the Runbook) as the result names it:
    'cache/common/01-tiles/' ('common/01-tiles/cache/' for a unit still in the old layout)."""
    return layout.runbook_rel(root, layout.cache_dir(root / unit, make=False)) + "/"


# ------------------------------------------------------------------------------------------------ the result

def _failure_error(first, result):
    where = f"{first['notebook']}" + (f" cell {first['cell_index']}" if first.get("cell_index") is not None else "")
    msg = f"{where}: {first.get('message')}"
    if first.get("log"):
        msg += f" (the full text: {first['log']})"
    code = first.get("exit_code")
    if code == 3:
        err = errors.AmbiguousError(msg, choices=first.get("choices"))
    elif code == 5:
        err = errors.ToolFailure(msg)
    elif code == 1:
        err = errors.CartoagentError(msg)
    else:
        err = errors.UserFixableError(msg)
    err.result = result
    return err


def _step_warnings(res):
    out = [f"{res['notebook']} cell {s.get('cell_index')}: {w}" for s in res.get("steps") or []
           for w in s.get("warnings") or []]
    if res.get("warning"):
        out.append(res["warning"])
    return out


def _say(res):
    if res["ok"]:
        echo(f"ran {res['notebook']}: {res['cells']} cell(s), {len(res['steps'])} step(s), {res['seconds']} s"
             + ("" if res.get("clean") else " (chosen cells; not a clean run)"))
    else:
        echo(f"failed {res['notebook']}"
             + (f" cell {res['cell_index']}" if res.get("cell_index") is not None else "")
             + f": {res.get('message')}")


def step_threads(args):
    """The thread count the steps get: `notebook run --threads N`, else the global `cartoagent -t N`; None when
    neither was given (the steps then read CARTOAGENT_THREADS as it is, else 8)."""
    n = getattr(args, "step_threads", None)
    if n is None:
        n = getattr(args, "threads", None)
    if n is not None and n < 1:
        raise errors.UsageError(f"--threads takes a number of threads of 1 or more, got {n}")
    return n


@contextlib.contextmanager
def threads_for_steps(n):
    """CARTOAGENT_THREADS=n in this process's environment while the notebooks run: the session and every step
    process start from it (cartoagent.notebook.runner and cartoagent.nb copy os.environ). Put back afterwards."""
    if n is None:
        yield
        return
    old = os.environ.get("CARTOAGENT_THREADS")
    os.environ["CARTOAGENT_THREADS"] = str(int(n))
    try:
        yield
    finally:
        if old is None:
            os.environ.pop("CARTOAGENT_THREADS", None)
        else:
            os.environ["CARTOAGENT_THREADS"] = old


def run(args):
    with threads_for_steps(step_threads(args)):
        return _run(args)


def _run(args):
    root = C.need_layout(C.runbook_root(args, near=args.notebooks))
    if args.cells and (args.all or args.out_of_date or len(args.notebooks) != 1):
        raise errors.UsageError("--cells takes exactly one NOTEBOOK and neither --all nor --out-of-date")
    if args.all and args.notebooks:
        raise errors.UsageError("give --all or notebook names, not both")
    if not (args.all or args.out_of_date or args.notebooks):
        raise errors.UsageError("name a notebook, or give --all or --out-of-date")
    named = [C.find(root, t) for t in args.notebooks]
    state = S.judge(root)
    rows = {r["notebook"]: r for r in state["notebooks"]}
    lacking = _lacking(root, rows) if args.out_of_date else set()
    if args.out_of_date and not args.all and not named:
        return _ask_out_of_date(state, rows, root, lacking)
    todo, skipped = _choose(args, state, rows, named, lacking)
    result = {"ran": [], "failed": [], "skipped": skipped, "warnings": [], "out_of_date": state["out_of_date"]}
    whole = args.all and not args.out_of_date
    if not todo:
        echo("nothing to run")
        return result
    _check_rules(state, todo)
    cells = C.cell_numbers(args.cells) if args.cells else None
    no_cache = layout.copy_has_no_cache(root)      # asked before a run writes its logs into the cache
    if no_cache:
        _refuse_without_cache(root, todo, cells, args)
    not_ready = _check_needs(root, state, todo, cells=bool(args.cells))
    if tools.is_dry_run():
        for n in todo:
            echo(f"would run {n}" + (f" cells {', '.join(map(str, cells))}" if cells else ""))
        return dict(result, would_run=todo,
                    would_empty=sorted({_cache_shown(root, rows[n]["unit"]) for n in todo}) if whole else [])
    runner.require_extra()
    for e in not_ready:
        result["warnings"].append(f"{e['needed_by']} reads {e['path']}, which is not ready "
                                  f"({_reason(e)}); it was "
                                  "read as it is on disk" + (f". To make it again: {e['command']}"
                                                              if e.get("command") else ""))
    # -v and --json keep the full form: two lines for each cell, and each result line right after its notebook
    progress = Progress(full=bool(getattr(args, "verbose", 0)) or cli.json_mode())
    done = []
    makers = {}
    for e in S.graph(root)["edges"]:
        makers.setdefault(e["to"], set()).add(e["from"])
    emptied, held, stopped, tried = [], set(), False, set()
    queue = list(todo)
    while queue:
        n = queue.pop(0)
        tried.add(n)
        if stopped:
            skipped.append({"notebook": n, "reason": "not run: an earlier notebook failed"})
            continue
        behind = sorted(makers.get(n, set()) & held)
        if behind:
            held.add(n)
            skipped.append({"notebook": n, "reason": f"not run: it needs {behind[0]}, which was not run through"})
            continue
        unit = rows[n]["unit"]
        if whole and unit not in emptied:
            empty_cache(root / unit, rows[n]["kind"])
            emptied.append(unit)
        try:
            if cells:                            # an item's steps write to cache/rebuilt/, never over results/
                res = runner.run_cells(root / n, cells, timeout=args.timeout, save=not args.no_save,
                                       progress=progress)
            elif rows[n]["kind"] == "items":     # the item flow: results/ (the kept image) stays as it was
                res = item_notebook.run_item(root, root / n, timeout=args.timeout, save=not args.no_save,
                                             progress=progress)
            else:
                res = runner.run_clean(root / n, timeout=args.timeout, save=not args.no_save, progress=progress)
        finally:
            progress.close()
        if progress.full:
            _say(res)
        else:
            done.append(res)
        result["warnings"] += _step_warnings(res)
        if res["ok"]:
            result["ran"].append(res)
        else:
            result["failed"].append(res)
            held.add(n)
            stopped = not args.keep_going
        if not queue and args.out_of_date and args.all and not result["failed"]:
            # a notebook that ran can put a reader out of date that was not on the list (it wrote a file the
            # reader reads again); those run in the same call, each notebook once
            queue = [m for m in S.judge(root)["out_of_date"] if m not in tried]
    if done:                                     # the result lines, set apart from what the run printed
        if progress.said:
            echo("")
        for res in done:
            _say(res)
    if whole:
        result["emptied"] = [_cache_shown(root, u) for u in emptied]
    after = S.judge(root)
    result["out_of_date"] = after["out_of_date"]
    # an item that ran and drew other pixels than its kept image stays out of date until someone looks: running
    # it again changes nothing, so it is said apart, with what to do
    differs = [r["notebook"] for r in after["notebooks"] if r["notebook"] in result["out_of_date"]
               and r.get("why") and all(y.get("detail") == S.REBUILT_DIFFERS for y in r["why"])]
    result["image_differs"] = differs
    again = [n for n in result["out_of_date"] if n not in differs]
    if differs:
        echo("the new image differs from the kept one: " + ", ".join(differs) + ". Running it again changes "
             f"nothing. Look at the difference (cartoagent figures verify{_option(root)}), then change the "
             "notebook, or keep the new image on the user's word (cartoagent figures accept). The new and the kept "
             f"image side by side on one local page: cartoagent figures review{_option(root)}")
    if again:
        echo("still out of date: " + ", ".join(again)
             + ("" if result["failed"] else
                f". To run them: cartoagent notebook run --out-of-date --all{_option(root)}"))
    if args.out_of_date:
        left = _lacking(root, rows)
        result["no_outputs"] = [n for n in state["run_order"] if n in left]
        if result["no_outputs"] and args.no_save and not result["failed"]:
            echo("the outputs were not stored (--no-save): " + ", ".join(result["no_outputs"])
                 + f". To store them: cartoagent notebook run --out-of-date --all{_option(root)}")
    if result["failed"]:
        gone = _cache_failure(root, result["failed"][0], cells) if no_cache else None
        if gone is not None:
            gone.result.update(result)
            raise gone
        raise _failure_error(result["failed"][0], result)
    return result
