"""Running a notebook in a fresh session (ADR 0011, 0013). Needs the extra: pip install 'cartoagent[notebook]'.

    run_clean(notebook, timeout=None, save=True, progress=None)
        A clean run: a fresh session, every code cell from top to bottom, stop at the first error. When it goes
        through, the notebook is written back to its file (outputs and counts only, and the description of
        the Python behind it in its one fixed form, `write.describe`; save=False skips this) and
        the steps collected by the cell helper become the run file, with its `clean` block. When it fails, the
        notebook file and the old run file stay as they were and the run file gets `last_failure`.
    run_cells(notebook, cells, timeout=None, save=True, progress=None)
        The everyday route, not a clean run: a fresh session runs the declaration cell, every constants and
        free cell above the last chosen cell, and the chosen cells, in file order. Of a step cell above that
        was not chosen only the lines that set a name are run (`hashing.carried`: a constant, an import,
        `x = viewer.describe(...)`), since the cells below may use them; none of its steps run. The run-file
        entries of the chosen cells are replaced with `clean: false`; the `clean` block is not touched. The
        notebook is written back with the outputs of the cells that ran. `cells`: positions in the notebook's
        cell list, as `cartoagent notebook show` prints them.
    clean_outputs(nb)
        The one output rule, applied on every write-back: see the function.
    require_extra()
        Raises the "install the notebook extra" message when nbclient, nbformat or ipykernel is missing.
    can_run_here()
        Whether a notebook can run in this shell, and in which of the two ways (see "The session" below).

Both runs give one dict, an entry of `ran` or of `failed` in the result of `cartoagent notebook run`:

    {"notebook": "items/01-panel/notebooks/01-panel.ipynb", "ok": true, "clean": true, "seconds": 41, "cells": 7,
     "cell_indexes": [1, 2, 3], "saved": true,
     "steps": [{"key": "3f9a12c4d0e1:0", "cell_index": 3, "command": "cartoagent draw factors", "exit_code": 0,
                "warnings": [...], "names": {...}, "genes_all_kept": null,
                "log": "cache/items/01-panel/logs/3f9a12c4d0e1-0.log"}]}

    {"notebook": "...", "ok": false, "clean": true, "cell_index": 4, "cell_id": "...",
     "kind": "stop" | "step" | "python", "exit_code": 3 | 4 | 5 | 1, "message": "...", "choices": [...] | null,
     "log": "..." | null, "seconds": 3, "cells": 2, "steps": [...]}        cells: how many cells ran through

    When the notebook file was changed and saved while it ran: a change of its code makes the run fail (exit
    code 4, `cell_index` null, nothing written); a change of a note or a stored output only leaves the notebook
    file alone: the run file is written, `saved` is false and `warning` says so.

    kind 'stop': a step needs a decision (exit code 3; `choices` are passed through). 'step': a step failed
    (its own exit code). 'python': the code of a cell failed, the cell ran too long or the session ended
    (exit code 4; `traceback` holds the last lines).

The session is started with this interpreter (`sys.executable -m ipykernel_launcher`), never with a kernel the
user has registered under the name python3, so the cartoagent that runs the steps is the one that was called.
Its working folder is the notebook's folder; it gets CARTOAGENT_NOTEBOOK, MPLBACKEND=Agg and, for a clean run
only, CARTOAGENT_CLEAN_RUN=1.

The session is reached in one of two ways. The usual one is a Jupyter kernel, over local network connections.
A shell that may not open any (a coding agent that runs its commands in a sandbox) cannot start one; there the
same cells run in a process reached over pipes (`cartoagent.notebook.pipes`), and one line says so. The
notebook file, the run file and the result are the same in both ways. CARTOAGENT_NOTEBOOK_SESSION chooses one:
`pipes` (never a local connection) or `kernel` (never the other way: when no connection may be opened the run
stops with `NoLocalConnection`, exit code 5, and nothing is run). Unset: a kernel when a connection may be
opened, else pipes.

A clean run that did not write the notebook file (save=False, or the file was changed while it ran) says so in
the run file: `clean.outputs_saved` is false. The key is absent when the outputs were stored.

Progress: one line when each cell starts and one when it ends, to `progress` (a function of one text; by
default the line is printed to stderr):

    common/01-tiles 01-tiles.ipynb [3/4] cell 3: nb.script("scripts/tiles.py", seed=SEED, ...
    common/01-tiles 01-tiles.ipynb [3/4] cell 3: nb.script("scripts/tiles.py", seed=SEED, ...  ok 2 s

The `steps` list is read back from `logs/steps.jsonl` in the unit's cache folder (<runbook>/cache/<unit>/,
`layout.cache_dir`), one line for each step as it ends (`note_steps`, switched on in the session before the
first cell). A log is named by its real place in the Runbook (`layout.runbook_rel`).
"""

import copy
import datetime
import functools
import hashlib
import json
import os
import re
import socket
import sys
import tempfile
import time
import uuid
from pathlib import Path

from cartoagent import __version__, errors, tools
from cartoagent import notebook as NBK
from cartoagent.notebook import hashing, layout, parse, runfile
from cartoagent.notebook import write as notebook_write

EXTRA_MESSAGE = "install the notebook extra: pip install 'cartoagent[notebook]'"
WIDGET_VIEW = "application/vnd.jupyter.widget-view+json"
TRANSIENT_KEY, TRANSIENT_VALUE = "cartoagent", "transient"     # metadata of a display that is never saved
STEPS_FILE = "steps.jsonl"             # in <runbook>/cache/<unit>/logs/
FIRST_LINE_CHARS = 60                  # of a cell's first line, in a progress line
TRACEBACK_LINES = 15
_STEP_ERRORS = ("StepStopped", "StepFailed", "StepError")
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
# Run in the session before the first cell. It is not a cell of the notebook and is stored nowhere.
_SETUP = ("from cartoagent.notebook import runner as _cartoagent_runner\n"
          "_cartoagent_runner.note_steps()\n"
          "del _cartoagent_runner")
ENV_SESSION = "CARTOAGENT_NOTEBOOK_SESSION"    # 'pipes' or 'kernel': the way the session is reached (see above)
SESSION_WAYS = ("kernel", "pipes")
RUN_ALL = "cartoagent notebook run --out-of-date --all"
NO_CONNECTION_NOTICE = "this shell may not open local connections; the notebook was run without one"
NO_CONNECTION_WHY = (
    "this shell may not open a local connection, which a notebook session needs (your coding agent runs its "
    "commands in a sandbox). Do not work around it, and do not write the Report or the notebooks another way. "
    "Tell the user to allow local network access for commands in their tool, or to run this themselves in a "
    "terminal: {command}")
NO_CONNECTION = "nothing was run: " + NO_CONNECTION_WHY


def require_extra():
    """Raise the message that says how to install what a run needs, when it is not installed."""
    try:
        import ipykernel      # noqa: F401
        import nbclient       # noqa: F401
        import nbformat       # noqa: F401
    except ImportError as e:
        raise errors.UserFixableError(EXTRA_MESSAGE) from e


# ================================================================ whether a session can start here

def local_connection():
    """(True, None) when this shell may open a local network connection, which a Jupyter kernel needs; else
    (False, what the system said). Nothing is sent anywhere: one address on this computer is taken and given
    back."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1", 0))
        finally:
            sock.close()
    except OSError as e:
        return False, f"{type(e).__name__}: {e}"
    return True, None


def no_connection_error(root=None, cause=None):
    """The error of a session that cannot start because no local connection may be opened (exit code 5, the
    key `NoLocalConnection` in --json). `root`: the Runbook folder, for the command the message gives."""
    option = " --runbook NAME"
    if root is not None:
        try:
            from cartoagent import runbook as rbmod
            option = rbmod.option(root)
        except Exception:   # noqa: BLE001 - the message is given whatever the Runbook looks like
            pass
    err = errors.NoLocalConnection(NO_CONNECTION.format(command=RUN_ALL + option))
    err.result = {"reason": "no-local-connection", "detail": cause, "command": RUN_ALL + option}
    return err


def _session_way():
    """The way chosen with CARTOAGENT_NOTEBOOK_SESSION, or None."""
    way = (os.environ.get(ENV_SESSION) or "").strip().lower()
    if way and way not in SESSION_WAYS:
        raise errors.UserFixableError(
            f"{ENV_SESSION}={way}: not one of {', '.join(SESSION_WAYS)} (or leave it unset)")
    return way or None


def _pipes_work():
    """(True, None) when the session without a local connection starts and runs a cell here."""
    from cartoagent.notebook import pipes
    try:
        with tempfile.TemporaryDirectory() as folder:
            cell = {"cell_type": "code", "source": "print(6 * 7)", "outputs": [], "metadata": {}}
            session = pipes.Session(None, timeout=pipes.START_SECONDS)
            with session.setup_kernel(cwd=folder, env=dict(os.environ)):
                session.execute_cell(cell, 0)
        text = "".join(o.get("text", "") for o in cell["outputs"])
        return (True, None) if text.strip() == "42" else (False, "a cell gave no output")
    except Exception as e:   # noqa: BLE001 - whatever stops it, the answer is no, with the reason
        return False, f"{type(e).__name__}: {e}"


def can_run_here():
    """Whether `cartoagent notebook run` can start a session in this shell:
    {"ok", "way": "kernel" | "pipes" | None, "local_connection": true | false | None, "detail", "text"}.
    `text` is the line `cartoagent doctor` and `cartoagent agents check` print. No kernel is started; when no
    local connection may be opened, the other way is tried with one small cell, so that "yes" is measured."""
    head = "notebooks can run here: "
    out = {"ok": False, "way": None, "local_connection": None, "detail": None}
    try:
        require_extra()
        chosen = _session_way()
    except errors.UserFixableError as e:
        return dict(out, detail=str(e), text=f"{head}no ({e})")
    free, why = local_connection()
    out["local_connection"] = free
    if free and chosen != "pipes":
        return dict(out, ok=True, way="kernel", text=head + "yes")
    advice = NO_CONNECTION_WHY.format(command=RUN_ALL + " --runbook NAME")
    if chosen == "kernel":
        return dict(out, detail=why, text=f"{head}no: {advice} ({ENV_SESSION}=kernel is set; without it "
                                          "notebooks run here without a local connection.)")
    works, problem = _pipes_work()
    if not works:
        return dict(out, detail=problem or why,
                    text=f"{head}no: {advice} (Running without a local connection was tried and did not "
                         f"start: {problem}.)")
    if free:
        note = f"{ENV_SESSION}=pipes is set: notebooks run without a local connection"
    else:
        note = ("this shell may not open local connections, so notebooks run without one; the notebooks and "
                "results come out the same. JupyterLab, `cartoagent notebook open`, needs a terminal of your own")
    return dict(out, ok=True, way="pipes", detail=why, text=f"{head}yes ({note})")


# ================================================================ the one output rule

def clean_outputs(nb):
    """Apply the one output rule to a notebook (a dict as read from the file, or an nbformat notebook), in place,
    and return it. Removed: every stream output named stderr; every output that holds a widget view; every
    output marked `metadata.cartoagent = "transient"`; the notebook's `metadata.widgets`; and, unless the
    declaration cell says embed_images=True, the images stored in an output (an output left with nothing is
    removed too). Kept: everything else (text, Markdown, tables, stdout). So two runs of the same notebook
    give the same file even when a cell prints changing lines to stderr or shows a map."""
    embed = False
    try:
        decl = parse.declaration(nb)
        embed = bool(decl.ok and decl.embed_images)
    except Exception:   # noqa: BLE001 - a notebook whose list cannot be read stores no image
        embed = False
    for cell in nb.get("cells") or []:
        if cell.get("cell_type") != "code":
            continue
        kept = []
        for out in cell.get("outputs") or []:
            kind = out.get("output_type")
            if kind == "stream" and out.get("name") == "stderr":
                continue
            if (out.get("metadata") or {}).get(TRANSIENT_KEY) == TRANSIENT_VALUE:
                continue
            data = out.get("data")
            if kind in ("display_data", "execute_result") and isinstance(data, dict):
                if WIDGET_VIEW in data:
                    continue
                if not embed:
                    images = [k for k in data if k.startswith("image/")]
                    for k in images:
                        del data[k]
                        if isinstance(out.get("metadata"), dict):
                            out["metadata"].pop(k, None)
                    if images and not data:
                        continue
            kept.append(out)
        cell["outputs"] = kept
    meta = nb.get("metadata")
    if isinstance(meta, dict):
        meta.pop("widgets", None)
    return nb


# ================================================================ the steps of a run

def note_steps():
    """Make the cell helper of this session write one line to `logs/steps.jsonl` of the unit's cache folder
    (<runbook>/cache/<unit>/, `layout.cache_dir`) when each step ends: {notebook, key, command, exit_code,
    warnings, names, genes_all_kept, log} and, for a step that stopped or failed, message and choices. Called in
    the session by a run, before the first cell."""
    from cartoagent import nb as helper
    if getattr(helper.Notebook._run_step, "_notes_steps", False):
        return
    inner = helper.Notebook._run_step

    def note(self, row):
        try:
            folder = layout.cache_dir(self.unit) / "logs"
            folder.mkdir(parents=True, exist_ok=True)
            with open(folder / STEPS_FILE, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(dict(notebook=self.rel, **row)) + "\n")
        except (OSError, errors.CartoagentError):
            pass

    def row_of(self, key, command, exit_code, payload, log):
        payload = payload or {}
        return {"key": key, "command": command, "exit_code": exit_code,
                "warnings": list(payload.get("warnings") or []), "names": payload.get("names") or {},
                "genes_all_kept": payload.get("genes_all_kept"),
                "log": layout.runbook_rel(self.root, self.unit / log) if log else None}

    @functools.wraps(inner)
    def _run_step(self, command, argv, *args, **kwargs):
        try:
            result = inner(self, command, argv, *args, **kwargs)
        except helper.StepError as e:
            key = Path(e.log).stem if e.log else None
            if key and "-" in key:
                key = ":".join(key.rsplit("-", 1))
            row = row_of(self, key, e.command or command, e.exit_code, e.payload, e.log)
            row.update(message=e.message, choices=e.choices)
            note(self, row)
            raise
        note(self, row_of(self, result.key, result.command, result.exit_code, result.payload, result.log))
        return result

    _run_step._notes_steps = True
    helper.Notebook._run_step = _run_step


def _step_lines(path, rel=None):
    """The lines of a steps file as dicts (those of the notebook `rel`, or all)."""
    out = []
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return out
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and (rel is None or row.get("notebook") == rel):
            out.append(row)
    return out


def _forget_steps(path, rel):
    """Take the lines of an earlier run of this notebook out of the steps file."""
    rows = _step_lines(path)
    if not any(r.get("notebook") == rel for r in rows):
        return
    kept = [r for r in rows if r.get("notebook") != rel]
    if kept:
        Path(path).write_text("".join(json.dumps(r) + "\n" for r in kept), encoding="utf-8")
    else:
        Path(path).unlink(missing_ok=True)


# ================================================================ a run

def _say(line):
    print(line, file=sys.stderr, flush=True)


def _first_line(source):
    line = next((ln.strip() for ln in source.splitlines() if ln.strip()), "")
    return line if len(line) <= FIRST_LINE_CHARS else line[:FIRST_LINE_CHARS - 1].rstrip() + " ..."


def _kernel_manager():
    """A kernel manager whose kernel is this interpreter, whatever kernels are registered on the machine."""
    from jupyter_client.kernelspec import KernelSpec, KernelSpecManager
    from jupyter_client.manager import AsyncKernelManager

    class ThisPython(KernelSpecManager):
        def get_kernel_spec(self, kernel_name):
            return KernelSpec(argv=[sys.executable, "-m", "ipykernel_launcher", "-f", "{connection_file}"],
                              display_name="cartoagent", language="python")

    # the name python3 makes nbclient keep the session's command history in memory, not in the user's folder
    km = AsyncKernelManager(kernel_name="python3", kernel_spec_manager=ThisPython())
    folder = _connection_dir()
    if folder is not None:
        km.connection_file = str(folder / f"kernel-{uuid.uuid4().hex}.json")
    return km


def _pipes():
    from cartoagent.notebook import pipes
    return pipes


def _client(nb, way, timeout):
    """What runs the cells: nbclient with a kernel of this interpreter, or the session reached over pipes
    (`cartoagent.notebook.pipes`), which has the same calls and raises the same errors."""
    if way == "pipes":
        client = _pipes().Session(nb, timeout=timeout)
    else:
        from nbclient import NotebookClient
        client = NotebookClient(nb, km=_kernel_manager(), timeout=timeout, interrupt_on_timeout=False,
                                record_timing=False, store_widget_state=False, allow_errors=False,
                                extra_arguments=["--log-level=ERROR"])      # no notices of the session itself
    client.reset_execution_trackers()
    return client


_noticed = False


def _notice_no_connection():
    """Say once, on stderr, that the notebooks of this call ran without a local connection."""
    global _noticed
    if not _noticed:
        _noticed = True
        _say(f"note: {NO_CONNECTION_NOTICE}")


def _connection_dir():
    """Where the kernel's connection file goes: `kernels/` in the cartoagent cache (in a Workspace,
    <Workspace>/cache/kernels), so that a coding agent whose commands may write only inside the folder it was
    started in can still run a notebook. None (Jupyter's own folder under the user's home) when that folder
    cannot be made. The file is removed when the kernel stops."""
    from cartoagent import paths
    try:
        folder = paths.cache_dir() / "kernels"
        folder.mkdir(parents=True, exist_ok=True)
        os.chmod(folder, 0o700)
    except OSError:
        return None
    return folder


def _plan(rows, chosen, nb_name):
    """What a run does, in file order: [(cell index, 'run' | 'carry', code)]. chosen None: every code cell."""
    code = [r for r in rows if "cell_sha256" in r]
    if chosen is None:
        return [(r["index"], "run", None) for r in code]
    last = max(chosen)
    plan = []
    for r in code:
        if r["index"] > last:
            break
        if r["index"] in chosen or r["kind"] in hashing.CONTEXT_KINDS:
            plan.append((r["index"], "run", None))
        elif r["kind"] == "step":
            part = hashing.carried(r["source"], nb_name)
            if part.strip():
                plan.append((r["index"], "carry", part))
    return plan


def _chosen(rows, cells, rel):
    """The chosen cell positions, checked."""
    try:
        chosen = sorted({int(c) for c in cells})
    except (TypeError, ValueError) as e:
        raise errors.UserFixableError(f"--cells takes cell numbers, e.g. --cells 3,4 ({e})") from e
    if not chosen:
        raise errors.UserFixableError("say which cells to run, e.g. --cells 3,4")
    code = {r["index"]: r for r in rows if "cell_sha256" in r}
    wrong = [c for c in chosen if c not in code]
    if wrong:
        have = ", ".join(str(i) for i in code) or "none"
        raise errors.UserFixableError(
            f"{rel}: cell {', '.join(str(c) for c in wrong)} is not a code cell with code. Its code cells: {have} "
            "(cartoagent notebook show lists them).")
    return chosen


def _traceback(lines, root):
    text = _ANSI.sub("", "\n".join(lines or []))
    return tools.relativize("\n".join(text.splitlines()[-TRACEBACK_LINES:]), root)


def _run(notebook, cells, timeout, save, progress):
    require_extra()
    import nbformat
    from nbclient.exceptions import CellExecutionError, CellTimeoutError, DeadKernelError

    say = progress or _say
    chosen_way = _session_way()
    path = Path(notebook).resolve()
    unit = layout.unit_of(path)
    root = layout.unit_root(unit)
    if not path.is_file() or not (root / "runbook.yaml").is_file():
        raise errors.UserFixableError(
            f"{notebook}: not a notebook of a Runbook (the Runbook is the folder with runbook.yaml).")
    rel = path.relative_to(root).as_posix()
    clean = cells is None
    base = {"notebook": rel, "clean": clean}
    decl = parse.declaration(path)
    if not decl.ok:
        return dict(base, ok=False, cell_index=decl.index, cell_id=None, kind="python", exit_code=4,
                    message=f"{rel}: {decl.problem}", choices=None, log=None, seconds=0, cells=0, steps=[])
    rows = hashing.cells(path)
    by_index = {r["index"]: r for r in rows}
    code_before = hashing.code_sha256(path)
    plan = _plan(rows, None if clean else _chosen(rows, cells, rel), decl.var or "nb")
    total = sum(1 for _, what, _ in plan if what == "run")

    file_before = hashlib.sha256(path.read_bytes()).hexdigest()
    nb = nbformat.read(str(path), as_version=4)
    metadata = copy.deepcopy(nb.metadata)
    steps_path = layout.cache_dir(unit) / "logs" / STEPS_FILE      # also makes the unit's link <unit>/cache
    _forget_steps(steps_path, rel)
    partial = runfile.path_of(path, partial=True)
    partial.unlink(missing_ok=True)

    env = dict(os.environ)
    env[NBK.ENV_NOTEBOOK] = str(path)
    env["MPLBACKEND"] = "Agg"
    env.setdefault("PYDEVD_DISABLE_FILE_VALIDATION", "1")      # no debugger notice from the session
    if clean:
        env[NBK.ENV_CLEAN_RUN] = "1"
    else:
        env.pop(NBK.ENV_CLEAN_RUN, None)

    # how the session is reached: a kernel, or pipes where no local connection may be opened
    free, refused = (True, None) if chosen_way == "pipes" else local_connection()
    if not free and chosen_way == "kernel":
        raise no_connection_error(root, refused)
    ways = ["pipes"] if chosen_way == "pipes" or not free else ["kernel"] + ([] if chosen_way else ["pipes"])
    label = f"{unit.rel} {path.name}"
    steps, ran, failure, seen = [], [], None, 0
    started = time.monotonic()

    def new_steps(index):
        nonlocal seen
        lines = _step_lines(steps_path, rel)
        fresh, seen = lines[seen:], len(lines)
        for row in fresh:
            row.pop("notebook", None)
            row["cell_index"] = index
        return fresh

    def failed(index, kind, exit_code, message, choices=None, log=None, traceback=None):
        out = {"cell_index": index, "cell_id": by_index[index].get("id"), "kind": kind, "exit_code": exit_code,
               "message": tools.relativize(message, root), "choices": choices, "log": log}
        if traceback:
            out["traceback"] = traceback
        return out

    def cells_in(client):
        """Run the planned cells in the session that has started. Returns the failure entry, or None."""
        def hidden(code):
            # the cell that ran is put at the given place of the notebook: use a place after the last cell,
            # and take the cell away again
            nb.cells.append(nbformat.v4.new_code_cell(code))
            try:
                client.execute_cell(nb.cells[-1], len(nb.cells) - 1, store_history=False)
            finally:
                nb.cells.pop()

        index = plan[0][0]
        try:
            hidden(_SETUP)
            done = 0
            for index, what, code in plan:
                if what == "carry":
                    hidden(code)
                    continue
                done += 1
                line = f"{label} [{done}/{total}] cell {index}: {_first_line(by_index[index]['source'])}"
                say(line)
                t0 = time.monotonic()
                try:
                    client.execute_cell(nb.cells[index], index)
                except BaseException:
                    fresh = new_steps(index)
                    steps.extend({k: v for k, v in s.items() if k not in ("message", "choices")} for s in fresh)
                    bad = next((s for s in reversed(fresh) if s.get("exit_code")), None)
                    say(f"{line}  {'needs a decision' if bad and bad['exit_code'] == 3 else 'failed'} "
                        f"{round(time.monotonic() - t0)} s")
                    raise
                steps.extend(new_steps(index))
                ran.append(index)
                say(f"{line}  ok {round(time.monotonic() - t0)} s")
        except CellExecutionError as e:
            bad = next((s for s in reversed(_step_lines(steps_path, rel)) if s.get("exit_code")), None) \
                if e.ename in _STEP_ERRORS else None
            if bad is not None:
                return failed(index, "stop" if bad["exit_code"] == 3 else "step", bad["exit_code"],
                              bad.get("message") or e.evalue, choices=bad.get("choices"), log=bad.get("log"))
            if e.ename in _STEP_ERRORS:
                # no line of the step was found: in a clean run the cell helper has also noted the step
                # that stopped or failed in the partial run file, with its exit code and choices
                noted = ((runfile.load(path, partial=True) or {}).get("last_failure") or {}) if clean else {}
                if noted.get("exit_code"):
                    return failed(index, "stop" if noted["exit_code"] == 3 else "step", noted["exit_code"],
                                  noted.get("message") or e.evalue, choices=noted.get("choices"))
                return failed(index, "step", 4, e.evalue)
            return failed(index, "python", 4, f"{e.ename}: {e.evalue}",
                          traceback=_traceback(str(e.traceback or "").splitlines(), root))
        except CellTimeoutError:
            return failed(index, "python", 4, f"cell {index} ran longer than {timeout} s (--timeout)")
        except DeadKernelError:
            return failed(index, "python", 4, f"the session ended while cell {index} ran")
        return None

    completed = False
    try:
        while True:
            client, begun = _client(nb, ways.pop(0), timeout), False
            try:
                with client.setup_kernel(cwd=str(path.parent), env=env, cleanup_kc=True):
                    begun = True
                    failure = cells_in(client)
            except (OSError, _pipes().SessionNotStarted) as e:
                # A kernel that did not start because the local connection was refused: the same cells run
                # without one, or the run stops with the message that says what to tell the user. It is never
                # reported as an internal error.
                if begun:
                    raise
                if isinstance(client, _pipes().Session):
                    if refused:
                        raise no_connection_error(root, f"{refused}; without a connection: {e}") from e
                    raise errors.ToolFailure(f"nothing was run: the notebook session could not start ({e})") from e
                refused = f"{type(e).__name__}: {e}"
                if not ways:
                    raise no_connection_error(root, refused) from e
                continue
            break
        completed = True
    finally:
        if not completed and clean:                             # stopped from outside (Ctrl-C, a bug)
            partial.unlink(missing_ok=True)
    if refused and not chosen_way:
        _notice_no_connection()

    seconds = round(time.monotonic() - started)
    if failure is None and hashing.code_sha256(path) != code_before:
        index = plan[-1][0]
        failure = failed(index, "python", 4, f"{rel} was changed while it ran: its outputs and its run file "
                                             "were not written. Run it again.")
        failure["cell_index"] = failure["cell_id"] = None
    if failure is not None:
        if clean:
            entry = {"date": datetime.datetime.now().isoformat(timespec="seconds"), "code_sha256": code_before}
            entry.update({k: failure[k] for k in ("cell_index", "cell_id", "kind", "exit_code", "message",
                                                  "choices")})
            runfile.set_failure(path, entry, notebook_rel=rel)
        return dict(base, ok=False, **failure, seconds=seconds, cells=len(ran), steps=steps)

    clean_outputs(nb)
    nb.metadata = metadata                 # outputs and counts only: nothing else of the file changes,
    nb.metadata.pop("widgets", None)
    # but for the description of the Python behind it, which is put back to the one fixed form: a save in
    # JupyterLab writes the Python version of that computer there (cartoagent.notebook.write.describe)
    notebook_write.describe(nb.metadata)
    warning = None
    if save and hashlib.sha256(path.read_bytes()).hexdigest() != file_before:
        # the code is the same (checked above) but a note or a stored output was changed and saved meanwhile:
        # writing the copy read at the start would lose that change
        save = False
        warning = (f"{rel} was changed while it ran (a note or an output, not its code): the notebook file was "
                   "left as it is, so it does not show the outputs of this run. Run it again to store them.")
    if save:
        text = nbformat.writes(nb, version=4)
        tmp = path.with_name(path.name + f".tmp{os.getpid()}")
        tmp.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
        tmp.replace(path)
    if clean:
        if runfile.load(path, partial=True) is None:
            runfile.save(path, runfile.empty(rel), partial=True)
        block = {"ok": True, "date": datetime.datetime.now().isoformat(timespec="seconds"),
                 "code_sha256": code_before, "seconds": seconds,
                 "cartoagent": {"version": __version__, "commit": tools.code_version().get("commit")},
                 # the Runbook this run was made in: a run file copied to another Runbook still names this one
                 "runbook": runfile.runbook_name(root)}
        if not save:
            # the notebook file does not hold the outputs of this run (--no-save, or it was changed while it
            # ran): said here, so that the run is not taken for one whose outputs are stored
            block["outputs_saved"] = False
        runfile.finish_clean(path, block)
    out = dict(base, ok=True, seconds=seconds, cells=len(ran), cell_indexes=ran, saved=bool(save), steps=steps)
    if warning:
        out["warning"] = warning
    return out


def run_clean(notebook, timeout=None, save=True, progress=None):
    """A clean run of one notebook: see the module text. timeout: seconds for one cell (None: no limit).
    save=False leaves the notebook file as it is (the run file is still written). progress: a function that
    gets each progress line (default: printed to stderr). Returns one entry of `ran` or `failed`."""
    return _run(notebook, None, timeout, save, progress)


def run_cells(notebook, cells, timeout=None, save=True, progress=None):
    """Run chosen cells of one notebook in a fresh session; not a clean run: see the module text. cells: the
    positions of the chosen cells in the notebook. Returns one entry of `ran` or `failed`."""
    return _run(notebook, list(cells), timeout, save, progress)
