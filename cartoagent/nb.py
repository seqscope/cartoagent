"""The cell helper of a cartoagent notebook (ADR 0011).

The first code cell of a notebook says what it reads and what it makes:

    from cartoagent.nb import notebook

    nb = notebook(needs=["../../common/01-regions/results/glom.geojson"], makes=["results/panel.png"])

Every other cell that makes a file calls one of these. Each call is one step: it runs as its own process, so its
Record is the same as from the command line.

    nb.step("draw factors", dataset="kidney-sc", top_only=True, pad=25, out="cache/maps/glom")
                                   one cartoagent command. key=value becomes --key value ('_' becomes '-', a
                                   one-letter key becomes -k value, True gives the flag alone, False and None
                                   are left out, a list repeats the option (layer=["a", "b"] gives
                                   --layer a --layer b), a tuple gives one option with several values
                                   (rect=(0, 0, 10, 10) gives --rect 0 0 10 10; a list of tuples repeats it),
                                   a dict repeats the option as NAME=VALUE (the figure spec options:
                                   spec="house.yaml", set={"font-size": 7, "trim": True} gives
                                   --set font-size=7 --set trim=true, text={"old": "new"} gives
                                   --text old=new),
                                   lambda_= gives --lambda);
                                   out= is written last as --out. show_text=True (not passed to the command;
                                   text=True is the same) also shows what the command printed when it made no
                                   file (`info` and the like); text= with a mapping, a list or a text is --text
    nb.script("scripts/tiles.py", seed=1, out="results/tiles")
                                   one saved script under the unit's scripts/ (it must end with
                                   cartoagent.record.write)
    nb.run_args(["draw", "cells", "kidney-sc", "--out", "cache/fig1a"], reads=["cache/fig1a.view.json"])
                                   one ready argument list (everything after `cartoagent`)
    nb.draw(description, out="cache/fig1a")
                                   every draw command of a view description (any object with
                                   draw_commands(out); this module never imports the viewer)
    nb.show("results/panel.png")   show images by link (the notebook file stores the link, not the image)
    nb.table("results/tiles.tsv")  show the first rows of a table

Paths are relative to the unit folder (common/<group>, items/<name> or summary), which the helper makes the
working folder.

What a step leaves behind:

  - an entry in the run file beside the notebook (`notebooks/<stem>.run.json`, cartoagent.notebook.runfile): the
    hash of the step's cell and of the cells it depends on, and the content hash of every file it read (from its
    Records and from the notebook's needs list) and wrote. The entry is written only when the text of the running
    cell is a code cell of the saved notebook file; otherwise the step runs and the cell says
    "not recorded: save the notebook, then run the cell again".
  - everything the step printed, in `cache/logs/<step key>.log` (`cache` in the unit is a link to the unit's
    folder in <runbook>/cache/). It is never stored in the notebook.
  - a short text in the cell: the command, its warnings, the images it made, the files it made by link, then
    its notes. An image the step made in cache/ is shown through its preview, a small copy in
    `previews/<notebook>/` (cartoagent.notebook.previews), so the stored text shows a picture on a copy of the
    Runbook that came without its cache; an image an Item notebook made for results/ is shown by the link to
    results/, where it is once accepted. A line said several times is shown once with its count; when the cell asked for draft names,
    the lines that say so are one note, not warnings (StepResult.warnings keeps every line). No time, no date,
    no machine path, so running the cell again does not change the notebook file.

The first code cell shows the working folder and, from the needs list alone, which other notebooks this one
reads from (by link) and what else it reads. A link is written only to a file the Runbook keeps in git
(cartoagent.pages.links), and never to an .html page: a notebook links only to notebooks.

The process of a step gets SOURCE_DATE_EPOCH (a fixed date, unless it is already set), so a PDF or SVG that
matplotlib writes carries that date and not today's, and the same step gives the same file again.

A step that needs a decision (exit code 3) raises StepStopped with the choices; any other failure raises
StepFailed with the message and the last lines the step printed.

The Report notebook (summary/notebooks/summary.ipynb) has cell forms of its own. They say where each number,
figure and table of the Report comes from; the words are in the saved file summary/claims.yaml.

    nb.number("glom_t48", "../common/04-scores/results/glomeruli.summary.tsv", row={"layer": "t12-f48"},
              col="mean_f1", format=".3f", label="glomeruli, mean F1")
                                   one cell of one table; exactly one row must match. Cited as {{num:glom_t48}}
    nb.figure("glom_maps", item="01-glom-panel")
                                   a figure that is a Display item
    nb.figure("glom_dot", "../common/07-flows/results/glomeruli.dotplot.png")
                                   a figure that is a result of a common group. (An older notebook may also
                                   say copy="NAME.webp", a small copy in summary/ that `cartoagent report
                                   export` still writes; no page needs it, so new cells leave it out.)
    nb.sankey("glom_flow", "../common/07-flows/results/glomeruli.sankey.json", image="....sankey.png")
                                   a flow diagram: the JSON for the page, the image for the notebook
    nb.data_table("names", "../common/02-evidence/results/names-compare.tsv", columns=[...], max_rows=200)
                                   a table shown in full in the Report
    nb.judgement("../names/kidney-sc.t12-f48.tsv", claims=["c_names"])
                                   a Judgement file, shown read-only, that those claims rest on
    nb.claim("c_inf")              one claim of claims.yaml, with its numbers filled in
    nb.lead()                      the lead text, context, sections and questions of claims.yaml

A figure, flow, table and number cell ends with where the file is and what made it: the notebook (a link that
opens it in JupyterLab), the heading above the step as it is now, and the step, all read from the Record of the
very file the cell reads (cartoagent.notebook.where). Paths in these texts start at the Runbook folder; `../`
appears only inside link targets.

Each of these runs inside the session (no process, no Record) and leaves two things behind:

  - one entry in the run file with the files it read and their hashes, and no needs list: the table
    (nb.number, nb.data_table, with its Record); the image, its Record and its .caption.md (nb.figure; for a
    Display item also item.json); the JSON, the image and their Records (nb.sankey); the Judgement file and its
    Record (nb.judgement); claims.yaml (nb.claim, nb.lead). Every such file belongs on the needs list. The
    title and caption that claims.yaml gives a figure are shown by the figure's cell too, but claims.yaml is
    listed as read only by nb.claim and nb.lead.
  - its part in `cache/summary.collected.json` (cartoagent.report.shapes), which `cartoagent report export`
    draws the page from. The file is started anew by the first of these calls of a session; a part with the
    same id takes the place of the older one. It stores the hash of the notebook's code.

A form that cannot go on fails its cell (StepFailed, exit code 4). With $CARTOAGENT_REPORT_COLLECT=1 (set by the
export) a number whose table, column or row is missing is collected as MISSING instead and the cell goes on.
Today's checks run in these cells and show as warnings: draft names in a caption, the Display-item check and
the print check of the figures manifest (nb.figure, nb.sankey), typed percentages (nb.claim, nb.lead). One of
them is shown as a plain sentence instead, in the cell only: an image that is not a Display item. The warning
itself stays in the collected file, where `cartoagent report export` and the agent read it.
"""

import base64
import csv
import glob
import json
import os
import posixpath
import shlex
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path

from cartoagent import notebook as NBK
from cartoagent import record_index, tools
from cartoagent.notebook import hashing, runfile

__all__ = ["notebook", "Notebook", "StepResult", "StepError", "StepStopped", "StepFailed", "NotebookError"]

_START_DIR = Path.cwd()          # the folder the kernel started in (the helper changes the working folder later)
TAIL_LINES = 20                  # lines of a failed step's output that go into the error text
MAX_LISTED = 12                  # output files named in a step's short text
MAX_IMAGES = 4                   # PNG outputs shown by link in a step's short text
TRANSIENT = {"cartoagent": "transient"}     # metadata of a display the runner removes before saving
NOT_RECORDED = "not recorded: save the notebook, then run the cell again"
# a step of an item notebook that was told to write to results/ (the text has no time and no machine path)
WAITS_IN_CACHE = ("written to cache/rebuilt/; the kept files in results/ are unchanged (compare with `cartoagent "
                  "figures verify`, take the new ones with `cartoagent figures accept`)")
NEW_NOT_ACCEPTED = "new (not accepted)"
# beside the path of a result that is a page (.html): a stored text never links to one
HTML_NOT_LINKED = ("a page for a web browser: open it from the Runbook folder on your computer by double-click; it "
                   "does not open properly inside JupyterLab")
_REBUILT_PREFIX = "cache/rebuilt/"
STOP_LINE = "cartoagent needs a decision: choose one and edit this cell"
FIXED_DATE_EPOCH = "946684800"   # SOURCE_DATE_EPOCH of a step: 2000-01-01, so a result holds no date of its run
MAX_TEXT_LINES = 200             # lines of printed text a step shows with text=True
LOG_LINE = "[cartoagent "        # how a line of the log starts (not part of what a command prints for the reader)
SAVED_FILE_LINE = "saved file; to change it, ask the agent"     # under a claim, the lead text and a Judgement file
# under a figure, flow or table with no Record. What made a file is read from its Record (the "Made by" line);
# with no Record the cell cannot say, and says only this. `report export` then asks
# cartoagent.notebook.status.made_from, which knows the notebooks and their makes lists.
NO_RECORD_LINE = "- no Record found for this file"
NO_NOTEBOOK = "no notebook (the Record of this file names none)"
NOT_A_DISPLAY_ITEM = "is not a display item"     # the words of that warning (cartoagent.report.spec)
NOT_COMPARED_LINE = "It is not a Display item, so a new image is not compared with the old one."
JUDGEMENT_LINE = "- a Judgement file: decided, not computed. Running notebooks does not change it."
DRAFT_NAMES_NOTE = "draft names used"
MAX_PREVIEW_LINES = 20           # lines of a Judgement file that is not a table, shown by nb.judgement
_OUT_OPTS = ("--out", "-o")
_DATASET_OPTS = ("--dataset", "-d")
_IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".svg": "image/svg+xml"}


# ================================================================ errors

class NotebookError(Exception):
    """The helper cannot tell which notebook this is, or the notebook is not where a Runbook keeps notebooks."""


class StepError(Exception):
    """A step did not end well. exit_code, message, choices (a list, or None), log (the step's log file,
    relative to the unit folder), payload (the JSON object the command printed, or None)."""

    title = "the step failed"

    def __init__(self, message, exit_code=1, choices=None, log=None, payload=None, command=None, tail=None):
        super().__init__(message)
        self.message = message
        self.exit_code = exit_code
        self.choices = list(choices) if choices is not None else None
        self.log = log
        self.payload = payload
        self.command = command
        self.tail = list(tail or [])

    def lines(self):
        """The error as the lines a cell shows."""
        out = [self.message]
        if self.tail:
            out += ["", "last lines the step printed:"] + ["  " + ln for ln in self.tail]
        if self.log:
            out += ["", f"everything it printed: {self.log}"]
        return out

    def __str__(self):
        return "\n".join(self.lines())

    def _render_traceback_(self):          # IPython shows these lines instead of a long traceback
        lines = self.lines()
        return [f"{type(self).__name__}: {lines[0]}", *lines[1:]]


class StepStopped(StepError):
    """The command needs a decision from the user (exit code 3). `choices` lists what to choose from."""

    title = "the step needs a decision"

    def lines(self):
        return [self.message, "", STOP_LINE, *[f"  - {c}" for c in self.choices or []]]


class StepFailed(StepError):
    """The command or script failed (any exit code other than 0 and 3), or a script wrote no Record."""


# ================================================================ showing things in a cell

def _shell():
    """The running IPython shell (a Jupyter kernel or IPython), or None. IPython is never imported here."""
    ip = sys.modules.get("IPython")
    try:
        return ip.get_ipython() if ip is not None else None
    except Exception:   # noqa: BLE001 - an odd IPython must not stop a step
        return None


def _display(bundle, metadata=None, display_id=None, update=False):
    """Show one output in the cell: `bundle` maps a type ('text/markdown', 'text/plain', 'image/png') to its
    content. Without IPython (code run as plain Python) the text is printed. Returns the display id when one was
    asked for."""
    sh = _shell()
    if sh is None:
        if not update:
            print(bundle.get("text/markdown") or bundle.get("text/plain") or "")
        return display_id
    from IPython.display import display, update_display
    if update:
        update_display(bundle, raw=True, metadata=metadata or {}, display_id=display_id)
        return display_id
    handle = display(bundle, raw=True, metadata=metadata or {}, display_id=display_id or None)
    return getattr(handle, "display_id", None) if display_id else None


class _Live:
    """The lines a step prints, shown while it runs in one display that the short result text then replaces.
    Used only when a cell is run by hand in a front end; nothing is shown live in a clean run."""

    def __init__(self, title, on):
        self.on, self.title, self.id, self.last = on, title, None, 0.0
        if on:
            try:
                self.id = _display({"text/plain": f"running: {title}"}, display_id=True)
            except Exception:   # noqa: BLE001 - a front end without displays: run without the live lines
                self.id = None
            self.on = self.id is not None

    def lines(self, tail):
        if self.on and time.monotonic() - self.last > 0.3:
            self.last = time.monotonic()
            _display({"text/plain": "\n".join([f"running: {self.title}", *list(tail)[-12:]])},
                     display_id=self.id, update=True)

    def finish(self, bundle):
        if self.on:
            _display(bundle, display_id=self.id, update=True)
        else:
            _display(bundle)


# ================================================================ the result of a step

def _folded(lines):
    """The lines in their order, each once; a line said several times ends with its count."""
    counts = {}
    for line in lines:
        counts[line] = counts.get(line, 0) + 1
    return [line if n == 1 else f"{line} (said {n} times)" for line, n in counts.items()]


class StepResult:
    """What one step gave.

    warnings     every warning the command gave, each as often as it gave it (the cell's text shortens them)
    command      'cartoagent plot panel' or 'python scripts/tiles.py'
    argv         the argument list that ran, as typed (paths relative to the unit folder)
    exit_code    0
    payload      the whole JSON object the command printed (None for a script); result, warnings, names and
                 genes_all_kept are shortcuts into it
    records      the Records the step wrote; outputs: the files they list; log: the step's log file
                 (all relative to the unit folder)
    key          the step's key in the run file; recorded: whether its entry was written
    """

    def __init__(self, command, argv, exit_code, payload, records, outputs, log, key, recorded, links=None,
                 note=None, printed=None, plain=None, images=None):
        self.command, self.argv, self.exit_code, self.payload = command, list(argv), exit_code, payload
        self.records, self.outputs, self.log = list(records), list(outputs), log
        self.key, self.recorded = key, recorded
        self._links = dict(links or {})       # output -> link relative to the notebook file
        self._plain = dict(plain or {})       # output -> why it gets no link (a file the Runbook does not keep)
        self._images = dict(images or {})     # image output -> the link that shows it (its preview, or results/)
        self._notes = [note] if isinstance(note, str) else list(note or [])
        self._printed = printed               # with text=True and no file made: the lines the command printed
        self._shown = False

    @property
    def result(self):
        return (self.payload or {}).get("result") or {}

    @property
    def warnings(self):
        return list((self.payload or {}).get("warnings") or [])

    @property
    def names(self):
        return (self.payload or {}).get("names") or {}

    @property
    def genes_all_kept(self):
        return (self.payload or {}).get("genes_all_kept") or {}

    @property
    def draft_names_used(self):
        return any(isinstance(info, dict) and info.get("draft_used")
                   for layers in self.names.values() if isinstance(layers, dict) for info in layers.values())

    def text(self):
        """The short text shown in the cell (Markdown). It has no time, no date and no machine path."""
        # The order: the command, the warnings, the images, the files by link, the notes. A line said several
        # times is shown once with its count. When the cell asked for draft names, the lines that say so are
        # one note and not warnings; `warnings` keeps every line for the agent.
        draft = self.draft_names_used
        said = [w for w in self.warnings if draft and "draft names" in str(w).lower()]
        blocks = [[f"`{shlex.join(self.argv)}`"]]
        warned = _folded(f"- warning: {w}" for w in self.warnings if w not in said)
        if warned:
            blocks.append(warned)
        for o in [o for o in self.outputs if o.lower().endswith(".png")][:MAX_IMAGES]:
            blocks.append([f"![{Path(o).name}]({self._images.get(o) or self._links.get(o, o)})"])

        def link(o):
            if o in self._plain:
                return f"`{o}` ({self._plain[o]})"
            return f"[{o}]({self._links.get(o, o)})"

        if self.outputs:
            shown = self.outputs[:MAX_LISTED]
            more = len(self.outputs) - len(shown)
            notes = ["- made: " + ", ".join(link(o) for o in shown) + (f" and {more} more" if more else "")]
        else:
            notes = ["- made no file"]
        notes += _folded(f"- {n}" for n in self._notes)
        if draft:
            notes.append(f"- {DRAFT_NAMES_NOTE}" + (f" (said {len(said)} times)" if len(said) > 1 else ""))
        blocks.append(notes)
        if self._printed and not self.outputs:
            blocks.append(["```text", *self._printed, "```"])
        return "\n\n".join("\n".join(b) for b in blocks)

    def _bundle(self):
        text = self.text()
        return {"text/markdown": text, "text/plain": text}

    def _ipython_display_(self):
        # The helper has shown the text already when the step ended, so a cell that ends with nb.step(...)
        # does not show it twice.
        if not self._shown:
            self._shown = True
            _display(self._bundle())

    def __repr__(self):
        return f"StepResult({self.command!r}, key={self.key!r}, outputs={self.outputs!r})"


# ================================================================ finding the notebook

def _existing(text, folders):
    p = Path(os.path.expanduser(str(text)))
    cands = [p] if p.is_absolute() else [f / p for f in folders] + [f / p.name for f in folders]
    for c in cands:
        if c.suffix == ".ipynb" and c.is_file():
            return c.resolve()
    return None


def _find_notebook(name=None):
    """The notebook file this kernel is running, found in this order: `name`; $CARTOAGENT_NOTEBOOK (set by
    `cartoagent notebook run`); $JPY_SESSION_NAME (set by JupyterLab); the variable __vsc_ipynb_file__ of the
    kernel (VS Code); the only .ipynb in the folder the kernel started in."""
    folders = list(dict.fromkeys([_START_DIR, Path.cwd(), Path.cwd() / "notebooks"]))
    if name:
        found = _existing(name, folders)
        if found is None:
            raise NotebookError(f"notebook(name={name!r}): there is no such notebook file in {_START_DIR}")
        return found
    sh = _shell()
    vsc = None
    if sh is not None:
        try:
            vsc = sh.user_ns.get("__vsc_ipynb_file__")
        except Exception:   # noqa: BLE001
            vsc = None
    for value in (os.environ.get(NBK.ENV_NOTEBOOK), os.environ.get("JPY_SESSION_NAME"), vsc):
        if value:
            found = _existing(value, folders)
            if found is not None:
                return found
    for folder in folders[:2]:
        here = sorted(p for p in folder.glob("*.ipynb") if not p.name.startswith("."))
        if len(here) == 1:
            return here[0].resolve()
    raise NotebookError("say which notebook this is: notebook(name='x.ipynb', ...)")


def _place(path):
    """(Runbook folder, unit folder) of a notebook at <unit>/notebooks/<x>.ipynb, where the unit is
    common/<group>, items/<name> or summary of a folder with runbook.yaml."""
    unit = path.parent.parent
    ok = path.parent.name == "notebooks"
    root = None
    if ok and unit.name == "summary" and (unit.parent / "runbook.yaml").is_file():
        root = unit.parent
    elif ok and unit.parent.name in ("common", "items") and (unit.parent.parent / "runbook.yaml").is_file():
        root = unit.parent.parent
    if root is None:
        raise NotebookError(
            f"{path}: a notebook belongs in a Runbook, at common/<group>/notebooks/, items/<name>/notebooks/ or "
            "summary/notebooks/ (the Runbook is the folder with runbook.yaml)")
    return root, unit


def notebook(needs=(), makes=(), embed_images=False, name=None):
    """Start the helper; call it once, in the first code cell: `nb = notebook(needs=[...], makes=[...])`.

    needs: files read from outside this notebook, as paths relative to the unit folder (`*` and `?` are allowed
    inside one path part), or `dataset:<Alias>`. makes: the files this notebook writes into its own results/.
    embed_images: True stores images inside the notebook file (off by default: images are shown by link).
    name: the notebook's file name, only when the helper cannot find it.

    It finds the notebook file, makes the unit folder the working folder and says so in one line, followed by
    the notebooks and other files the needs list reads from. It runs nothing and does not compare the lists with
    what is on disk."""
    for label, value in (("needs", needs), ("makes", makes)):
        if isinstance(value, str) or not all(isinstance(v, str) for v in value):
            raise NotebookError(f"notebook({label}=...): give a list of texts, e.g. {label}=['results/x.png']")
    path = _find_notebook(name)
    root, unit = _place(path)
    os.chdir(unit)
    from cartoagent.notebook import layout
    layout.cache_dir(unit)          # <runbook>/cache/<unit> and the link <unit>/cache to it, before any cell writes
    nb = Notebook(root, unit, path, list(needs), list(makes), bool(embed_images))
    print(f"working folder: {nb.unit_rel}")
    nb._show_opening()
    if nb.clean_run:
        from cartoagent.notebook import previews
        previews.clear(path)        # a run from the top: no preview stays of an image the notebook no longer makes
        runfile.save(path, runfile.empty(nb.rel), partial=True)
    return nb


# ================================================================ the helper object

def _option_args(options):
    """Keyword options as command-line words: see the module text."""
    out = []
    for key, value in options.items():
        name = key[:-1] if key.endswith("_") else key
        flag = f"-{name}" if len(name) == 1 else "--" + name.replace("_", "-")
        if value is None or value is False:
            continue
        if value is True:
            out.append(flag)
        elif isinstance(value, tuple):        # one option with several values: rect=(0, 0, 10, 10)
            out += [flag, *(str(v) for v in value)]
        elif isinstance(value, dict):         # the option repeated as NAME=VALUE: set={"font-size": 7}
            for k, v in value.items():
                out += [flag, f"{k}={_pair_value(v)}"]
        elif isinstance(value, list):         # the option repeated, once for each value (a tuple: several values)
            for v in value:
                out += [flag, *(str(x) for x in v)] if isinstance(v, tuple) else [flag, str(v)]
        else:
            out += [flag, str(value)]
    return out


def _pair_value(v):
    """A value of a dict option as the text after `NAME=`: true / false, null, a list or mapping as JSON."""
    if v is True or v is False:
        return "true" if v else "false"
    if v is None:
        return "null"
    if isinstance(v, (list, tuple, dict)):
        return json.dumps(v)
    return str(v)


def _is_file(path):
    """Whether `path` names a file. A text that cannot be a file name at all (longer than the file system
    allows: "File name too long") names none."""
    try:
        return Path(path).is_file()
    except (OSError, ValueError):
        return False


def _option_values(argv, opts):
    """The values of an option in an argument list (`--out x`, `-o x`, `--out=x`)."""
    out = []
    for i, t in enumerate(argv):
        if t in opts and i + 1 < len(argv):
            out.append(argv[i + 1])
        else:
            out += [t.split("=", 1)[1] for o in opts if t.startswith(o + "=")]
    return out


class Notebook:
    """The helper object of one notebook. root: the Runbook folder; unit: the unit folder (also the working
    folder); path: the .ipynb file. See the module text for step, script, run_args, draw, show and table."""

    def __init__(self, root, unit, path, needs=(), makes=(), embed_images=False):
        self.root, self.unit, self.path = Path(root).resolve(), Path(unit).resolve(), Path(path).resolve()
        self.needs, self.makes, self.embed_images = list(needs), list(makes), bool(embed_images)
        self.rel = self.path.relative_to(self.root).as_posix()
        self.unit_rel = self.unit.relative_to(self.root).as_posix()
        self.clean_run = bool(os.environ.get(NBK.ENV_CLEAN_RUN))
        self._run = None            # the cell that is running: {id, cell_sha256, n, entries}
        self._named = None          # the cell named with _cell() when there is no IPython
        self._untold = 0            # steps run so far whose cell could not be told
        self._runbook_env = False   # False: not looked up yet; None: leave $CARTOAGENT_RUNBOOK out
        self._collected = None      # the Report notebook: what its cell forms found in this session
        self._said = {}             # ... and what their checks said, by part
        self._decide = None         # the link rule of this Runbook (cartoagent.pages.links), read when first asked
        self._books = {}            # notebook -> (its files' times, cartoagent.notebook.where.Book)

    # ------------------------------------------------------------ which cell is running

    def _cell(self, index=None, source=None):
        """Say which cell is running when the code runs as plain Python (tests): the cell at `index` of the
        saved notebook, or a cell with this `source` text. In a kernel the helper reads the running cell's text
        from IPython and this is not needed."""
        if source is None:
            rows = {r["index"]: r for r in hashing.cells(self.path)}
            if index not in rows or "cell_sha256" not in rows[index]:
                raise IndexError(f"{self.rel}: cell {index} is not a code cell with source")
            source = rows[index]["source"]
        self._named = (object(), source)
        return self

    def _running(self):
        """(an id of this run of the cell, the cell's source), or (None, None) when it cannot be told."""
        sh = _shell()
        if sh is None:
            return self._named if self._named is not None else (None, None)
        try:                                  # the request the kernel is answering now holds the cell's text
            parent = sh.kernel.get_parent()
            code = parent["content"]["code"]
            if isinstance(code, str) and code.strip():
                return parent["header"]["msg_id"], code
        except Exception:   # noqa: BLE001 - no kernel (plain IPython) or an older one: use the history
            pass
        try:
            raw = sh.history_manager.input_hist_raw
            if raw and raw[-1].strip():
                return sh.execution_count, raw[-1]
        except Exception:   # noqa: BLE001
            pass
        return self._named if self._named is not None else (None, None)

    def _call(self):
        """The state of the running cell, with the number of this helper call inside it."""
        run_id, source = self._running()
        sha = hashing.cell_sha256(source) if source is not None else hashing.cell_sha256("")
        if source is None:
            # The cell cannot be told: such steps are counted over the life of the helper, so each one has its
            # own key and its own log file.
            self._run = {"id": (None, sha), "cell_sha256": sha, "n": self._untold, "entries": [], "known": False}
            self._untold += 1
        elif self._run is None or self._run["id"] != (run_id, sha):
            self._run = {"id": (run_id, sha), "cell_sha256": sha, "n": 0, "entries": [], "known": True}
        run = self._run
        n, run["n"] = run["n"], run["n"] + 1
        row = None
        if run["known"]:
            row = next((r for r in hashing.cells(self.path) if r.get("cell_sha256") == sha), None)
        return run, n, row

    # ------------------------------------------------------------ paths

    def _out_path(self, out):
        """Where a step writes when the cell says `out`. In a notebook of an Item folder `results/x` is written
        as `cache/rebuilt/x`, so the kept files in results/ are never written over (the new ones wait there for
        `figures verify` or `figures accept`); anywhere else `out` is returned as it is."""
        from cartoagent import item_notebook
        return item_notebook.out_path(self, out)

    def _waiting(self, p):
        """In a notebook of an Item folder: the file in cache/rebuilt/ that waits to take the place of the file
        `p` of results/, when there is one and it is not the same picture (or, for a file that is no image, not
        the same bytes) as `p`. None otherwise."""
        rel = self._unit_path(p)
        new = str(self._out_path(rel))
        if new == rel:
            return None
        q = self._abs(new)
        if not q.is_file():
            return None
        if p.is_file():
            from cartoagent import items
            a, b = items.pixel_digest(p)[0], items.pixel_digest(q)[0]
            if a is None or b is None:
                a, b = tools.sha256_file(p), tools.sha256_file(q)
            if a == b:
                return None
        return q

    def _read_path(self, path):
        """The file a cell means when the helper reads `path` (nb.table, the reads of run_args): the same rule
        as _out_path. In a notebook of an Item folder the steps write `results/x` as `cache/rebuilt/x`, so a
        path under results/ is read from cache/rebuilt/ when that file is there and is not older than the kept
        one in results/ (a file that plain cell code wrote into results/ just now is newer, and is read).
        Anywhere else, and for any other path, the path itself."""
        p = self._abs(path)
        rel = self._unit_path(p)
        new = str(self._out_path(rel))
        if new == rel:
            return p
        q = self._abs(new)
        if q.is_file() and (not p.is_file() or q.stat().st_mtime_ns >= p.stat().st_mtime_ns):
            return q
        return p

    def _abs(self, path):
        p = Path(os.path.expanduser(str(path)))
        return p if p.is_absolute() else self.unit / p

    def _unit_path(self, path):
        """A path as a cell would type it: relative to the unit folder. A file of the unit's cache is named
        through the unit's link, `cache/...`, also when the path names its real place in <runbook>/cache/."""
        from cartoagent.notebook import layout
        p = Path(os.path.abspath(self._abs(path)))
        real = layout.cache_dir(self.unit, make=False)
        for cache in (real, real.resolve()):
            if p == cache or cache in p.parents:
                return Path(NBK.CACHE, p.relative_to(cache)).as_posix()
        return Path(os.path.relpath(p, self.unit)).as_posix()

    def _link(self, path):
        """A path as a link from the notebook file."""
        return Path(os.path.relpath(self._abs(path), self.path.parent)).as_posix()

    def _image_link(self, path):
        """The link a stored text shows an image by. An image an Item notebook wrote to cache/rebuilt/ in place
        of results/ gets the link to results/, where it is once it is accepted. Any other image in the unit's
        cache gets the link to its preview, which is written (again) here; the cache is not copied with the
        Runbook and the previews are. Anything else, and a cache image no preview could be made of, gets the
        link to the file itself."""
        rel = self._unit_path(path)
        if rel.startswith(_REBUILT_PREFIX):
            kept = "results/" + rel[len(_REBUILT_PREFIX):]
            if str(self._out_path(kept)) == rel:
                return self._link(kept)
        if rel.startswith(NBK.CACHE + "/"):
            from cartoagent.notebook import previews
            made = previews.write(self.path, self._abs(rel))
            if made is not None:
                return self._link(made)
        return self._link(path)

    def _root_path(self, path):
        """A path as people read it: from the Runbook folder. None for a file outside the Runbook."""
        rel = Path(os.path.relpath(self._abs(path), self.root)).as_posix()
        return None if rel == ".." or rel.startswith("../") else rel

    def _no_link(self, rel):
        """Why a file (its path from the Runbook folder) gets no link in a stored text, or None when it gets
        one. The rule is the one of the pages (cartoagent.pages.links): a link is written only to a file the
        Runbook keeps in git, whether or not the file is on this disk, so the stored text is the same on every
        computer, and no link is left that does nothing on a copy that came through git."""
        if rel is None:
            return "not part of this Runbook"
        if str(rel).lower().endswith((".html", ".htm")):
            # also a result a step makes as a page (an interactive flow picture, `*.sankey.html`): JupyterLab
            # does not show such a page properly, so a stored text names it by its path and never links it
            return HTML_NOT_LINKED
        if self._decide is None:
            try:
                from cartoagent.pages.links import Links
                self._decide = Links(self.root).decide
            except Exception:   # noqa: BLE001 - a Runbook whose rules cannot be read: link as before
                self._decide = False
        if self._decide is False:
            return None
        d = self._decide(rel)
        return None if d.linked else (d.reason or "not kept in git")

    def _ref(self, rel, label=None):
        """A file of the Runbook in a stored text (Markdown): a link from the notebook file, shown as its path
        from the Runbook folder (or `label`); or the plain path with the reason when it gets no link."""
        why = self._no_link(rel)
        if why:
            return f"`{rel}` ({why})"
        return f"[{label or rel}]({self._link(self.root / rel)})"

    # ------------------------------------------------------------ what the first cell shows

    def _opening(self):
        """(lines stored with the first cell, lines shown only while the notebook is open). The stored lines
        come from the needs list alone: the notebooks this one reads from, and what else it reads. What reads
        this notebook depends on other notebooks, so it is never stored here; `cartoagent notebook made-by` and
        `cartoagent notebook graph` say it."""
        from cartoagent.notebook import layout
        units, others, datasets, outside = [], [], [], 0
        for need in self.needs:
            if need.startswith("dataset:"):
                datasets.append(need.split(":", 1)[1].strip())
                continue
            text = str(need).replace("\\", "/")
            if text.startswith(("/", "~")):
                outside += 1
                continue
            rel = posixpath.normpath(posixpath.join(self.unit_rel, text))
            if rel == ".." or rel.startswith("../"):
                outside += 1
                continue
            parts = rel.split("/")
            unit = "/".join(parts[:2]) if parts[0] in ("common", "items") and len(parts) > 2 else \
                "summary" if parts[0] == "summary" and len(parts) > 1 else None
            if unit is None:
                others.append(rel)
            elif unit != self.unit_rel and unit not in units:
                units.append(unit)
        stored = []
        if units:
            shown = []
            for unit in units:
                books = layout.unit_notebooks(self.root / unit)
                # a unit with several notebooks (or none) is named without a link: which one is meant
                # cannot be told from the needs list
                shown.append(self._ref(runfile.rel_path(books[0], self.root), unit) if len(books) == 1
                             else f"`{unit}`")
            # several notebooks: one line each (nine links on one unbroken line cannot be read)
            stored += ["- Reads from: " + shown[0]] if len(shown) == 1 else \
                ["- Reads from:"] + [f"  - {s}" for s in shown]
        also = [f"Dataset {a}" for a in dict.fromkeys(a for a in datasets if a)]
        others = list(dict.fromkeys(others))
        if others:
            more = len(others) - MAX_LISTED
            also.append(", ".join(f"`{o}`" for o in others[:MAX_LISTED]) + (f" and {more} more" if more > 0 else "")
                        + " (no notebook makes these)")
        if outside:
            also.append(f"{outside} file{'s' if outside != 1 else ''} outside the Runbook")
        if also:
            stored.append("- Also reads: " + "; ".join(also))
        return stored, []          # (lines shown only while the cell is run by hand: none at present)

    def _show_opening(self):
        try:
            stored, now = self._opening()
        except Exception:   # noqa: BLE001 - these lines are a help for the reader; they never stop a notebook
            return
        for lines, meta in ((stored, None), (now, dict(TRANSIENT))):
            if lines:
                text = "\n".join(tools.mask_machine_paths(lines, self.root))
                _display({"text/markdown": text, "text/plain": text}, metadata=meta)

    # ------------------------------------------------------------ steps

    def step(self, command, *args, out=None, show_text=False, **options):
        """Run one cartoagent command as a step, e.g. nb.step("plot panel", "a.png", "b.png", out="results/p").
        show_text=True: when the command makes no file (`info`), the cell also shows what it printed, without the
        log lines and with no path of this machine, cut at MAX_TEXT_LINES lines. text=True / False is the same
        switch (the older name); any other text= is the figure option --text: a mapping {"old": "new"}, a list
        ["old=new", ...] or one "old=new"."""
        text = options.pop("text", None)
        if isinstance(text, bool):
            show_text = show_text or text
        elif text is not None:
            if isinstance(text, (list, tuple)):
                text = list(text)          # a tuple would give one --text with several values
            options["text"] = text
        argv = [*str(command).split(), *[str(a) for a in args], *_option_args(options)]
        if out is not None:
            argv += ["--out", str(self._out_path(out))]
        return self._run_step("cartoagent " + " ".join(str(command).split()), argv, script=None,
                              text=bool(show_text))

    def script(self, script, *args, out=None, **options):
        """Run one saved script of the unit's scripts/ folder as a step. The script must end with
        cartoagent.record.write(...). Values to change go in as options from the cell."""
        sp = self._abs(script)
        scripts = self.unit / "scripts"
        if not sp.is_file() or scripts.resolve() not in sp.resolve().parents:
            # (a file that is there but in another folder: say the two ways out; a notebook runs only the
            # scripts of its own folder, so that the folder can be read and re-run by itself)
            advice = ("there is no such file" if not sp.is_file() else
                      f"a notebook runs only the scripts of its own folder: copy the script into "
                      f"{self.unit_rel}/scripts/, or run the step in a notebook of the folder that owns the script")
            raise StepFailed(f"nb.script: {script} is not a saved script in {self.unit_rel}/scripts/ ({advice})",
                             exit_code=4)
        argv = [self._unit_path(sp), *[str(a) for a in args], *_option_args(options)]
        if out is not None:
            argv += ["--out", str(self._out_path(out))]
        return self._run_step("python " + argv[0], argv, script=argv[0])

    def run_args(self, argv, reads=()):
        """Run one ready argument list as a step: everything after `cartoagent`, e.g.
        ["draw", "cells", "kidney-sc", "--out", "cache/fig1a"]. reads: other files the list was made from (a
        saved view description); they are hashed with the step and named in its Record."""
        argv = [str(a) for a in argv]
        if argv and Path(argv[0]).name == "cartoagent":
            argv = argv[1:]
        fixed = []
        for i, t in enumerate(argv):                    # the same rule for `out` as in step()
            if i and argv[i - 1] in _OUT_OPTS:
                t = str(self._out_path(t))
            else:
                for o in _OUT_OPTS:
                    if t.startswith(o + "="):
                        t = o + "=" + str(self._out_path(t.split("=", 1)[1]))
            fixed.append(t)
        key = record_index._cmd_key(["cartoagent", *[a for a in fixed if a != "--json"]])
        return self._run_step("cartoagent " + " ".join(key), fixed, script=None, reads=list(reads))

    def draw(self, description, out):
        """Make the static image of a view description: one step for each argument list of
        description.draw_commands(out). A description read from a file names that file in `reads`. When the
        description has `map_only_notes()`, each of its lines is printed first: what only the map shows, so the
        static image differs from the map there."""
        notes = getattr(description, "map_only_notes", None)
        for line in (notes() if callable(notes) else ()):
            print(f"note: {line}")
        reads = list(getattr(description, "reads", None) or ())
        return [self.run_args(argv, reads=reads) for argv in description.draw_commands(out)]

    def _env(self, step, step_log):
        env = dict(os.environ)
        env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
        if self._runbook_env is False:      # name the Runbook only when that name finds this folder
            self._runbook_env = None
            from cartoagent import runbook as rbmod
            try:
                # here=False: does the name lead to this folder from the places cartoagent keeps Runbooks in,
                # wherever this session happens to run
                _, folder = rbmod.find(self.root.name, here=False)
                # found through a linked folder: the name would give paths that are not under the folder the
                # Records are written relative to, so the folder itself is given (below)
                if Path(folder).resolve() == self.root and str(Path(folder).absolute()) == str(self.root):
                    self._runbook_env = self.root.name
            except Exception:   # noqa: BLE001 - not found, or two of that name
                self._runbook_env = None
            if self._runbook_env is None:
                # a Runbook folder that no place cartoagent looks in holds under this name (a copy elsewhere, a
                # folder received from a colleague, one reached through a link): give the folder itself, as
                # `--runbook FOLDER` does, so that the step finds its Datasets and its Names tables
                try:
                    _, folder = rbmod.find(str(self.root))
                    if Path(folder).resolve() == self.root:
                        self._runbook_env = str(self.root)
                except Exception:   # noqa: BLE001 - still not found: the command looks at --out
                    self._runbook_env = None
        if self._runbook_env:
            env["CARTOAGENT_RUNBOOK"] = self._runbook_env
        else:
            env.pop("CARTOAGENT_RUNBOOK", None)
        env[NBK.ENV_STEP] = json.dumps(step)
        env[NBK.ENV_STEP_LOG] = str(step_log)
        env[NBK.ENV_RECORD_ROOT] = str(self.root)
        env.setdefault("SOURCE_DATE_EPOCH", FIXED_DATE_EPOCH)
        return env

    def _process(self, argv, env, log_path, live=None):
        """Run one process in the unit folder. Everything it prints to stderr goes to `log_path`. Returns
        (exit code, stdout text, the last lines of stderr)."""
        tail = deque(maxlen=TAIL_LINES)
        proc = subprocess.Popen(argv, cwd=self.unit, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, errors="replace")
        chunks = []
        reader = threading.Thread(target=lambda: chunks.append(proc.stdout.read()), daemon=True)
        reader.start()
        try:
            with open(log_path, "a", encoding="utf-8") as fh:
                for line in proc.stderr:
                    fh.write(line)
                    fh.flush()
                    tail.append(line.rstrip("\n"))
                    if live is not None:
                        live.lines(tail)
            code = proc.wait()
            reader.join()
        except BaseException:
            proc.kill()
            raise
        return code, "".join(chunks), list(tail)

    def _printed(self, log_path, log_rel):
        """What a command printed for the reader: the lines of its log without the command line and the log
        lines, with no path of this machine, at most MAX_TEXT_LINES of them."""
        try:
            lines = Path(log_path).read_text(encoding="utf-8", errors="replace").splitlines()[1:]
        except OSError:
            return None
        lines = [ln.rstrip().replace("`" * 3, "'" * 3) for ln in lines if not ln.startswith(LOG_LINE)]
        while lines and not lines[-1]:
            lines.pop()
        lines = tools.mask_machine_paths(lines, self.root)
        if len(lines) > MAX_TEXT_LINES:
            more = len(lines) - MAX_TEXT_LINES
            lines = lines[:MAX_TEXT_LINES] + [f"... {more} more lines in {log_rel}"]
        return lines or None

    def _run_step(self, command, argv, script=None, reads=(), text=False):
        run, n, row = self._call()
        key = hashing.step_key(run["cell_sha256"], n)
        from cartoagent.notebook import layout
        layout.cache_dir(self.unit)                     # makes or repairs the unit's link <unit>/cache
        logs = self.unit / NBK.CACHE / "logs"           # through the link, so the log is named as a cell types it
        logs.mkdir(parents=True, exist_ok=True)
        log_path = logs / hashing.log_name(key)
        log_rel = self._unit_path(log_path)
        step_log = logs / (hashing.log_name(key) + ".records")
        step_log.unlink(missing_ok=True)
        extra = [self._read_path(r) for r in reads]
        step = {"notebook": self.rel, "key": key, "cell_sha256": run["cell_sha256"],
                "reads": [runfile.rel_path(p, self.root) for p in extra]}
        if row is None:
            # The step has no entry in the run file (its cell is not in the saved notebook, or cannot be told):
            # the Record says so, and names no cell when there is none to name.
            step["recorded"] = False
            if not run["known"]:
                step["cell_sha256"] = None
        shown = ["python" if script else "cartoagent", *argv]
        full = [sys.executable, *argv] if script else [sys.executable, "-m", "cartoagent", "--json", *argv]
        log_path.write_text("$ " + shlex.join(shown) + "\n", encoding="utf-8")
        live = _Live(shlex.join(shown), on=not self.clean_run and getattr(_shell(), "kernel", None) is not None)
        try:
            code, stdout, tail = self._process(full, self._env(step, step_log), log_path, live)
            payload = _json_object(stdout) if not script or code != 0 else None
            if script and stdout.strip():
                with open(log_path, "a", encoding="utf-8") as fh:
                    fh.write("--- printed to standard output ---\n" + stdout)
            record_paths = _lines(step_log)
            if code == 0 and script and not record_paths:
                raise StepFailed(
                    f"{argv[0]} ended without writing a Record: a saved script must end with "
                    "cartoagent.record.write(out, inputs=[...], outputs=[...], script=__file__)",
                    exit_code=4, log=log_rel, command=command)
            if code != 0:
                message = (payload or {}).get("message") or f"{command} ended with exit code {code}"
                message, tail = tools.relativize(message, self.root), tools.relativize(tail, self.root)
                if code == 3:
                    raise StepStopped(message, exit_code=3, choices=(payload or {}).get("choices") or [],
                                      log=log_rel, payload=payload, command=command)
                raise StepFailed(message, exit_code=code, log=log_rel, payload=payload, command=command, tail=tail)
        except StepError as e:
            self._note_failure(e, row)
            if live.on:
                live.finish({"text/plain": f"{e.title}: {shlex.join(shown)}"})
            raise
        finally:
            step_log.unlink(missing_ok=True)
        entry, outputs = self._entry(key, run, row, command, shown, record_paths, extra)
        recorded = row is not None
        if recorded:
            run["entries"] = [e for e in run["entries"] if e["key"] != key] + [entry]
            obj = runfile.load(self.path, partial=self.clean_run) or runfile.empty(self.rel)
            runfile.put_steps(obj, run["cell_sha256"], run["entries"])
            runfile.save(self.path, obj, partial=self.clean_run)
        outs = [self._unit_path(o) for o in outputs]
        notes = [] if recorded else [NOT_RECORDED]
        if any(str(self._out_path("results/" + o[len(_REBUILT_PREFIX):])) == o
               for o in outs if o.startswith(_REBUILT_PREFIX)):
            notes.append(WAITS_IN_CACHE)
        plain = {o: why for o, why in ((o, self._no_link(self._root_path(o))) for o in outs) if why}
        # every image the step made in cache/ gets its preview, also one the short text does not show
        from cartoagent.notebook import previews
        images = {o: self._image_link(o) for o in outs
                  if Path(o).suffix.lower() in previews.IMAGE_SUFFIXES and o.startswith(NBK.CACHE + "/")}
        result = StepResult(command, shown, 0, payload, [self._unit_path(r) for r in record_paths], outs, log_rel,
                            key, recorded, links={o: self._link(o) for o in outs}, plain=plain,
                            images=images, note=notes,
                            printed=self._printed(log_path, log_rel) if text and not outs else None)
        result._shown = True
        live.finish(result._bundle())
        return result

    def _entry(self, key, run, row, command, shown, record_paths, extra_reads):
        """The run-file entry of a step that ended well, and the files it wrote (absolute paths)."""
        outputs, reads = [], []
        for rp in record_paths:
            rec = record_index._load_json(rp)
            if not isinstance(rec, dict):
                continue
            # In a step's Record the outputs and the script are relative to the Runbook. The arguments are read
            # from the list the helper launched, which is relative to the unit folder. A path under `inputs` or
            # `names` is as the command wrote it: relative to the unit folder when it was typed so, relative to
            # the Runbook when the command had made it absolute. So such a path is taken against the unit
            # folder first, and against the Runbook only when it named no file in the unit folder; a file of
            # the same name at the top of the Runbook is then not taken for a read.
            at_root = record_index.Step(rp, dict(rec, cwd=str(self.root), argv=[]))
            at_unit = record_index.Step(rp, dict(rec, cwd=str(self.unit), argv=shown))
            at_unit.outputs = list(at_root.outputs)
            outputs += [o for o in at_root.outputs if o not in outputs]
            in_unit = record_index.file_refs(at_unit, split_equals=True)[0]
            typed = {os.path.relpath(r, self.unit) for r in in_unit}
            reads += in_unit
            reads += [r for r in record_index.file_refs(at_root, split_equals=True)[0]
                      if os.path.relpath(r, self.root) not in typed]
            sp = (rec.get("script") or {}).get("path")
            if sp:
                reads.append(str(record_index._abs(sp, self.root)))
        reads += [str(p) for p in extra_reads]
        outputs = [o for o in outputs if _is_file(o)]
        # The Records of the step are files it wrote too. They are listed after its outputs, so that a notebook
        # that reads a Record (the Summary page shows how each result was made) can name it in its needs list,
        # and the notebook that writes it in its makes list. A Record never has to be declared.
        own_records = [str(Path(rp).resolve()) for rp in record_paths if Path(rp).is_file()]
        written = outputs + [r for r in own_records if r not in outputs]
        seen = {runfile.rel_path(o, self.root) for o in written}
        read_entries = []
        for r in reads:
            if not _is_file(r):         # also a long text that only looked like a path (a --genes list)
                continue
            rel = runfile.rel_path(r, self.root)
            if rel not in seen:
                seen.add(rel)
                read_entries.append(runfile.file_entry(r, self.root))
        need_entries = []
        for pattern in self.needs:
            if pattern.startswith("dataset:"):
                continue
            for f in sorted(glob.glob(str(self._abs(pattern)))):
                rel = runfile.rel_path(f, self.root)
                if rel not in seen and Path(f).is_file():
                    seen.add(rel)
                    need_entries.append(runfile.file_entry(f, self.root))
        # Datasets of the step: the values of -d / --dataset, every other word of the command that is an Alias
        # of this Runbook (`draw cells kidney-sc`), and every `dataset:<Alias>` of the needs list (like the
        # files of the needs list, they go into each step's entry). A Dataset given as a plain word that is
        # not an Alias of this Runbook (a CartoStore id, a folder) is not listed.
        known = self._aliases()
        aliases = _option_values(shown[1:], _DATASET_OPTS) + \
            [w for w in shown[1:] if w in known] + \
            [n.split(":", 1)[1].strip() for n in self.needs if n.startswith("dataset:")]
        entry = {
            "key": key, "cell_sha256": run["cell_sha256"],
            "context_sha256": row["context_sha256"] if row is not None else hashing.cell_sha256(""),
            "clean": self.clean_run, "command": command,
            "record": runfile.rel_path(record_paths[0], self.root) if record_paths else None,
            "reads": read_entries, "needs": need_entries,
            "writes": [runfile.file_entry(o, self.root) for o in written],
            "datasets": [runfile.dataset_entry(self.root, a) for a in dict.fromkeys(a for a in aliases if a)],
        }
        return entry, outputs

    def _aliases(self):
        """The Aliases of this Runbook (the keys of `datasets` in runbook.yaml), as they are now."""
        import yaml
        try:
            meta = yaml.safe_load((self.root / "runbook.yaml").read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            return set()
        datasets = meta.get("datasets") if isinstance(meta, dict) else None
        return {str(a) for a in datasets} if isinstance(datasets, dict) else set()

    def _note_failure(self, error, row):
        """In a clean run, note the step that stopped or failed in the file the run collects its steps in, so
        `cartoagent notebook run` can say what happened."""
        if not self.clean_run:
            return
        import datetime
        obj = runfile.load(self.path, partial=True) or runfile.empty(self.rel)
        obj["last_failure"] = {
            "date": datetime.datetime.now().isoformat(timespec="seconds"),
            "code_sha256": hashing.code_sha256(self.path),
            "cell_index": row["index"] if row is not None else None,
            "cell_id": row["id"] if row is not None else None,
            "kind": "stop" if isinstance(error, StepStopped) else "step",
            "exit_code": error.exit_code, "message": error.message, "choices": error.choices,
        }
        runfile.save(self.path, obj, partial=True)

    # ------------------------------------------------------------ looking at results

    def show(self, *images, caption=True, width=None):
        """Show images by link: the notebook file stores the link, not the image, so it stays small and does
        not change when the image is made again. An image in cache/ is shown through its preview (a small copy
        in previews/, see _image_link), since the cache is not copied with the Runbook. caption=True adds the text of `<image without its ending>
        .caption.md` when there is one. With embed_images=True in notebook(...) the image itself is stored.
        In a notebook of an Item folder, an image of results/ whose new version waits in cache/rebuilt/ and is
        another picture is followed by that new one, labelled "new (not accepted)"; that part is shown only
        while the notebook is open and is never stored (so the stored text does not depend on cache/)."""
        for image in images:
            p = self._abs(image)
            name, link = p.name, self._image_link(p) if p.is_file() else self._link(p)
            new = self._waiting(p)
            if new is not None and not p.is_file():
                # nothing kept yet: the stored text is the link to the place the image has once it is accepted
                text = f"![{name}]({link})"
                _display({"text/markdown": text, "text/plain": text})
                self._show_new(new, width)
                continue
            if not p.is_file():
                _display({"text/markdown": f"`{self._unit_path(p)}`: this file is not there yet",
                          "text/plain": f"{self._unit_path(p)}: this file is not there yet"})
                continue
            kind = _IMAGE_TYPES.get(p.suffix.lower())
            if self.embed_images and kind:
                data = p.read_text(encoding="utf-8") if kind == "image/svg+xml" else \
                    base64.b64encode(p.read_bytes()).decode("ascii")
                meta = {kind: {"width": int(width)}} if width else None
                _display({kind: data, "text/plain": f"[image stored in the notebook: {name}]"}, metadata=meta)
                text = ""
            elif width:
                text = f'<img src="{link}" alt="{name}" width="{int(width)}">'
            else:
                text = f"![{name}]({link})"
            cap = p.with_name(p.stem + ".caption.md")
            if caption and cap.is_file():
                text = (text + "\n\n" if text else "") + cap.read_text(encoding="utf-8").strip()
            if text:
                _display({"text/markdown": text, "text/plain": text})
            if new is not None:
                self._show_new(new, width)

    def _show_new(self, new, width=None):
        """The image that waits in cache/rebuilt/, in a display that is never stored in the notebook."""
        name, link = new.name, self._link(new)
        image = f'<img src="{link}" alt="{name}" width="{int(width)}">' if width else f"![{name}]({link})"
        text = f"**{NEW_NOT_ACCEPTED}**: `{self._unit_path(new)}`\n\n{image}"
        _display({"text/markdown": text, "text/plain": text}, metadata=dict(TRANSIENT))

    def table(self, path, rows=20, columns=None):
        """Show the first `rows` rows of a table (.tsv, or .csv with commas) as text. columns: the columns to
        show, by their header names. In a notebook of an Item folder `results/x.tsv` is read where the steps of
        the notebook wrote it (cache/rebuilt/x.tsv, see _read_path). When that table is not the kept one, a line
        under it says "new (not accepted)" and names the file; like the new image of nb.show, that line is
        shown only while the notebook is open and is never stored (it stops being true at `figures accept`)."""
        kept = self._abs(path)
        p = self._read_path(path)
        if not p.is_file():
            raise FileNotFoundError(f"{self._unit_path(path)}: this table is not there yet")
        new = p != kept and not (kept.is_file() and tools.sha256_file(kept) == tools.sha256_file(p))
        with open(p, newline="", encoding="utf-8") as fh:
            data = list(csv.reader(fh, delimiter="," if p.suffix.lower() == ".csv" else "\t"))
        if not data:
            _display({"text/plain": f"{self._unit_path(path)}: the table is empty"})
            return
        header, body = data[0], data[1:]
        if columns:
            missing = [c for c in columns if c not in header]
            if missing:
                raise KeyError(f"{self._unit_path(p)} has no column {', '.join(missing)} (it has: "
                               f"{', '.join(header)})")
            idx = [header.index(c) for c in columns]
        else:
            idx = list(range(len(header)))
        pick = lambda row: [row[i] if i < len(row) else "" for i in idx]     # noqa: E731
        shown = [pick(header)] + [pick(r) for r in body[:max(int(rows), 0)]]
        widths = [max(len(r[j]) for r in shown) for j in range(len(idx))]
        lines = ["  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip() for r in shown]
        lines.insert(1, "  ".join("-" * w for w in widths))
        if len(body) > len(shown) - 1:
            lines.append(f"({len(shown) - 1} of {len(body)} rows)")
        _display({"text/plain": "\n".join(lines)})
        if new:
            text = f"{NEW_NOT_ACCEPTED}: this table was read from {self._unit_path(p)}"
            _display({"text/plain": text}, metadata=dict(TRANSIENT))


    # ------------------------------------------------------------ the cell forms of the Report notebook

    def _begin(self, form):
        """Start one cell form: the Report notebook only. Gives what the form needs to end (`_finish`) or to
        stop (`_stop`): the running cell, the number of this call in it, the cell's row in the saved notebook,
        and the collected parts of this session."""
        from cartoagent.report import shapes
        if self.unit_rel != shapes.SUMMARY_DIR:
            raise NotebookError(f"nb.{form} belongs in the Report notebook ({shapes.SUMMARY_DIR}/"
                                f"{shapes.NOTEBOOK_FILE}); this notebook is {self.rel}")
        run, n, row = self._call()
        if self._collected is None:
            import datetime
            self._collected = {
                "format": shapes.COLLECTED_FORMAT, "format_version": shapes.COLLECTED_VERSION,
                "notebook": self.rel, "code_sha256": hashing.code_sha256(self.path),
                "clean": self.clean_run,
                "run_date": datetime.datetime.now().isoformat(timespec="seconds"), "claims_sha256": None,
                "numbers": {}, "figures": [], "judgements": [], "claims": [], "lead": False,
                "warnings": [], "errors": []}
            self._said = {}
        return {"form": form, "run": run, "n": n, "row": row, "shapes": shapes}

    def _stop(self, ctx, message):
        """A cell form cannot go on: the cell fails with this one plain message (no machine path)."""
        e = StepFailed(tools.relativize(f"nb.{ctx['form']}: {message}", self.root), exit_code=4,
                       command=f"nb.{ctx['form']}")
        self._note_failure(e, ctx["row"])
        raise e

    def _finish(self, ctx, part, reads, lines, warnings=(), errors=(), quiet=()):
        """End one cell form: write its run-file entry (the files it read, no needs list, no Record), keep what
        its checks said under `part`, write the collected file and show `lines` in the cell. A call that noted
        `errors` (a number collected as MISSING) gets an entry that is not clean, so the notebook is not judged
        up to date after such a run. `quiet`: warnings that are collected like the others and not shown in the
        cell, because `lines` say the same in a plain sentence."""
        run, row = ctx["run"], ctx["row"]
        key = hashing.step_key(run["cell_sha256"], ctx["n"])
        seen, read_entries = set(), []
        for p in reads:
            if p is None or not Path(p).is_file():
                continue
            rel = runfile.rel_path(p, self.root)
            if rel not in seen:
                seen.add(rel)
                read_entries.append(runfile.file_entry(p, self.root))
        entry = {"key": key, "cell_sha256": run["cell_sha256"],
                 "context_sha256": row["context_sha256"] if row is not None else hashing.cell_sha256(""),
                 "clean": bool(self.clean_run and not errors), "command": f"nb.{ctx['form']}", "record": None,
                 "reads": read_entries, "needs": [], "writes": [], "datasets": []}
        if row is not None:
            run["entries"] = [e for e in run["entries"] if e["key"] != key] + [entry]
            obj = runfile.load(self.path, partial=self.clean_run) or runfile.empty(self.rel)
            runfile.put_steps(obj, run["cell_sha256"], run["entries"])
            runfile.save(self.path, obj, partial=self.clean_run)
        quiet = {str(w) for w in quiet}
        said = [(tools.relativize(str(w), self.root), str(w) in quiet) for w in warnings]
        warnings = [w for w, _ in said]
        self._said[part] = {"warnings": warnings, "errors": [str(e) for e in errors]}
        warnings = [w for w, hidden in said if not hidden]          # from here on: what the cell shows
        c = self._collected
        c["code_sha256"] = hashing.code_sha256(self.path)
        for k in ("warnings", "errors"):
            c[k] = list(dict.fromkeys(line for said in self._said.values() for line in said[k]))
        out = self.unit / ctx["shapes"].COLLECTED_FILE
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.name + f".tmp{os.getpid()}")
        tmp.write_text(json.dumps(c, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(out)
        lines = list(lines) + ([""] if warnings else []) + [f"- warning: {w}" for w in warnings]
        if row is None:
            lines += ["", f"- {NOT_RECORDED}"]
        text = "\n".join(tools.mask_machine_paths(lines, self.root))
        _display({"text/markdown": text, "text/plain": text})

    def _part_id(self, ctx, value):
        from cartoagent.report.spec import ID_RE
        if not isinstance(value, str) or not ID_RE.match(value):
            self._stop(ctx, f"the id {value!r} must be text of letters, digits, '_', '.' or '-'")
        if value == ctx["shapes"].LEAD_ID and ctx["form"] != "number":
            self._stop(ctx, f"the id '{value}' is kept for the lead text")
        return value

    def _in_runbook(self, ctx, path, what="file", must_exist=True):
        """(absolute path, path relative to the Runbook) of a file a cell names."""
        p = self._abs(path)
        rel = runfile.rel_path(p, self.root)
        if os.path.isabs(rel):
            self._stop(ctx, f"{path} is outside the Runbook; the Report shows only files of its Runbook")
        if must_exist and not p.is_file():
            self._stop(ctx, f"{rel}: this {what} is not there")
        return p, rel

    def _record_of(self, path, saved=False):
        """The Record of the step that wrote a file, or None: the one its name leads to (as the Report finds
        it today), else the newest Record in its folder that lists it as an output. saved=True (a Judgement
        file) looks in the other order."""
        from cartoagent.report.render import find_provenance
        p = Path(path).resolve()

        def by_name():
            f = find_provenance(p)
            return Path(f) if f is not None and Path(f).is_file() and Path(f).resolve() != p else None

        def by_outputs():
            best = None
            for rp in sorted(p.parent.glob("*.provenance.json")):
                rec = record_index._load_json(rp)
                if not isinstance(rec, dict) or rp.resolve() == p:
                    continue
                cwd = str(rec.get("cwd") or ".")
                bases = [Path(cwd) if os.path.isabs(cwd) else self.root / cwd, self.root, rp.parent]
                named = any(Path(os.path.normpath(str(b / str(o)))).resolve() == p
                            for o in rec.get("outputs") or [] for b in bases)
                if named and (best is None or str(rec.get("time") or "") >= best[0]):
                    best = (str(rec.get("time") or ""), rp)
            return best[1] if best else None

        for look in ((by_outputs, by_name) if saved else (by_name, by_outputs)):
            found = look()
            if found is not None:
                return found
        return None

    def _maker(self, record):
        """The notebook whose step wrote a Record (relative to the Runbook), or None when it does not say."""
        rec = record_index._load_json(record) if record is not None else None
        step = rec.get("step") if isinstance(rec, dict) else None
        made_by = step.get("notebook") if isinstance(step, dict) else None
        return made_by if isinstance(made_by, str) and made_by and not os.path.isabs(made_by) else None

    def _book(self, notebook):
        """A notebook of this Runbook as cartoagent.notebook.where reads it, read again only when the notebook
        or its run file changed."""
        from cartoagent.notebook import where
        p = self.root / notebook
        times = tuple(f.stat().st_mtime_ns if f.is_file() else None
                      for f in (p, p.with_name(p.stem + NBK.RUN_SUFFIX)))
        kept = self._books.get(notebook)
        if kept is None or kept[0] != times:
            kept = self._books[notebook] = (times, where.book(self.root, notebook))
        return kept[1]

    def _origin(self, record, notebook=None, item=None, file=None):
        """What made a file, from its Record: (the words after "Made by:", the notebook or None, the Judgement
        files the step read). The words name the notebook by a link that opens it in JupyterLab, the heading
        above the step as the notebook is now, and the step. The heading is not part of the link: JupyterLab
        does not scroll to a heading of a notebook it has just opened. No cell number is given: it would be
        wrong as soon as a cell is added above.

        `file` (from the Runbook folder): the file asked about. When the run file of the notebook names a step
        that wrote it, that step is the one named, as `cartoagent notebook made-by` and the Report name
        it. Without that, the step is the one the Record names (a Record found by the file's name can be the
        Record of a later step that only read the file: a table and the plot made from it share a name)."""
        rec = record_index._load_json(record) if record is not None else None
        step = rec.get("step") if isinstance(rec, dict) else None
        step = step if isinstance(step, dict) else {}
        named = step.get("notebook")
        notebook = notebook or (named if isinstance(named, str) and named and not os.path.isabs(named) else None)
        if not notebook:
            return NO_NOTEBOOK, None, []
        place, judged = None, []
        try:
            book = self._book(notebook)
            place = book.of_file(file) if file else None
            if place is None and step.get("notebook") == notebook:
                place = book.of_step(step)
            if place is not None:
                entry = next((s for s in book.steps if place["key"] and s.get("key") == place["key"]), {})
                judged = self._judgements_among(f.get("path") for f in entry.get("reads") or []
                                                if isinstance(f, dict))
        except Exception:   # noqa: BLE001 - the place is a help for the reader; the notebook is named all the same
            place = None
        unit = notebook.split("/notebooks/")[0]
        label = unit if Path(notebook).stem == unit.split("/")[-1] or unit == "summary" else notebook
        words = self._ref(notebook, label)
        if item:
            words += f", the notebook of Display item {item}"
        if place is not None:
            if place.get("heading"):
                words += f", under \"{place['heading']}\""
            command = place.get("command") or ""
            if command.startswith("cartoagent "):
                words += f" (step `{command[len('cartoagent '):]}`)"
            elif command.startswith("python "):
                words += f" (saved script {command[len('python '):]})"
            if place.get("edited_since"):
                words += "; its cell was edited after this file was made"
        return words, notebook, judged

    def _origin_lines(self, files, record, notebook=None, item=None, not_compared=False, judged=False):
        """The lines under a figure, flow or table: what made it, where the file is and, for an image that is
        not a Display item, that plain sentence. With no Record the last line says so, and nothing is said
        about what made the file. judged=True adds the line about Judgement files the step read."""
        many = "Files" if len(files) > 1 else "File"
        where_line = f"- {many}: " + ", ".join(self._ref(f) for f in files)
        if record is None and not notebook:
            return [where_line] + ([f"- {NOT_COMPARED_LINE}"] if not_compared else []) + [NO_RECORD_LINE]
        words, made_by, read = self._origin(record, notebook=notebook, item=item, file=files[0])
        lines = [f"- Made by: {words}", where_line]
        if not_compared:
            lines.append(f"- {'Rebuilt by its notebook. ' if made_by else ''}{NOT_COMPARED_LINE}")
        if judged and read:
            lines.append(self._judged_line(read))
        return lines

    def _judgements_among(self, paths):
        """The paths (from the Runbook folder) that fit the `judgements:` list of runbook.yaml."""
        import yaml
        from cartoagent.notebook import layout
        try:
            meta = yaml.safe_load((self.root / "runbook.yaml").read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            return []
        listed = meta.get("judgements") if isinstance(meta, dict) else None
        listed = [str(j) for j in listed] if isinstance(listed, list) else []
        return [p for p in dict.fromkeys(p for p in paths if isinstance(p, str) and p)
                if any(layout.patterns_overlap(j, p) for j in listed)]

    def _judged_line(self, judged):
        """The line under a number or table whose step read Judgement files."""
        n = len(judged)
        return (f"- made from {n} Judgement file{'s' if n != 1 else ''} (decided, not computed), such as "
                f"`{judged[0]}`; running notebooks does not change {'those' if n != 1 else 'it'}; to change one, "
                "ask the agent")

    def _words(self, ctx=None):
        """claims.yaml as cartoagent.report.claims.load gives it, with its path and hash. With `ctx` (nb.claim,
        nb.lead) a missing file or a file with errors stops the cell; without it (the words about a figure)
        the result is (None, None, None, []) then."""
        from cartoagent.report import claims as C
        from cartoagent.report import shapes, spec
        p = self.unit / shapes.CLAIMS_FILE
        if not p.is_file():
            if ctx is None:
                return None, None, None, []
            self._stop(ctx, f"{self.unit_rel}/{shapes.CLAIMS_FILE} is not there: the words of the Report are kept "
                            "in that file")
        pr = spec.Problems()
        try:
            words = C.load(p, pr)
        except Exception as e:   # noqa: BLE001 - a file that cannot be read at all
            pr.error(str(e))
            words = None
        if pr.errors or not isinstance(words, dict):
            if ctx is None:
                return None, None, None, []
            self._stop(ctx, f"{shapes.CLAIMS_FILE}: " + "; ".join(pr.errors or ["it cannot be read"]))
        return words, p, tools.sha256_file(p), list(pr.warnings)

    def _preview(self, header, rows, columns=None, n=20):
        """The first `n` rows of a table as lines of text."""
        idx = [header.index(c) for c in columns] if columns else list(range(len(header)))
        pick = lambda row: [row[i] if i < len(row) else "" for i in idx]     # noqa: E731
        shown = [pick(header)] + [pick(r) for r in rows[:n]]
        widths = [max(len(r[j]) for r in shown) for j in range(len(idx))]
        lines = ["  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip() for r in shown]
        lines.insert(1, "  ".join("-" * w for w in widths))
        if len(rows) > n:
            lines.append(f"({n} of {len(rows)} rows)")
        return ["```text", *[ln.replace("`" * 3, "'" * 3) for ln in lines], "```"]

    def _put_figure(self, part):
        figs = self._collected["figures"]
        at = next((i for i, f in enumerate(figs) if f["id"] == part["id"]), None)
        if at is None:
            figs.append(part)
        else:
            figs[at] = part

    def _figure_part(self, fid, kind, path, **more):
        part = {"id": fid, "kind": kind, "path": path, "image": None, "item": None, "copy": None, "columns": None,
                "max_rows": None, "record": None, "caption": None, "display_item": None, "notebook": None}
        part.update(more)
        return part

    def _copy_name(self, ctx, copy, image):
        if copy is None:
            return None
        if not isinstance(copy, str) or not copy or "/" in copy or "\\" in copy:
            self._stop(ctx, f"copy={copy!r}: give a file name with no folder; `cartoagent report export` writes "
                            f"the small copy into {self.unit_rel}/")
        if image is None:
            self._stop(ctx, "copy= needs image=: the small copy is made from the image")
        return copy

    def _image_checks(self, fid, image, title, caption, records, item=None):
        """What today's checks say about one image the Report shows (warnings), and the Display item it is
        ({name, status}, or None)."""
        from cartoagent import items as I
        from cartoagent.report import spec
        listed = I.list_items(self.root)
        warnings = list(spec.check_draft_names(fid, title, caption, [r for r in records if r is not None]))
        warnings += list(spec.check_display_item(self.root, fid, image, items=listed))
        d = item if item is not None else I.item_for_image(self.root, image, listed)
        warnings += self._print_warnings(fid, image, d)
        shown = {"name": str(d["name"]), "status": str(d.get("status") or "unchecked")} if d is not None else None
        return warnings, shown

    def _print_warnings(self, fid, image, item):
        """The print check of the figures manifest, for an image the manifest lists (as a part of a figure, or
        through its Display item): the manifest's own check, its FAIL and WARN lines as warnings."""
        manifest = self.root / "figures.yaml"
        if not manifest.is_file():
            return []
        try:
            from cartoagent import figures as F
            man = F.load(manifest)
            want = {Path(image).resolve(), Path(image).with_suffix(".pdf").resolve()}
            out = []
            for fig in man["figures"]:
                mine = [p.get("file") for p in F.page_parts(man, fig)
                        if p.get("file") and F._rel(man, p["file"]).resolve() in want]
                if not mine and not (item is not None and item.get("figure") and item["figure"] == fig["id"]):
                    continue
                for part, issues, _ in F.check_figure(man, fig):
                    if mine and part.get("file") not in mine:
                        continue
                    out += [f"item {fid}: print check of figure {fig['id']}, {part.get('file') or 'its page'}: "
                            f"{level} {message}" for level, message in issues if level in ("FAIL", "WARN")]
            return out
        except Exception as e:   # noqa: BLE001 - the print check is a warning; it never fails the cell
            return [f"item {fid}: the print check could not be run ({type(e).__name__}: {e})"]

    def number(self, id, table, row=None, col=None, format=None, unit=None, label=None, note=None):
        """Define one number of the Report: one cell of one table (.tsv). row: {column: value, ...} or a row
        number from 0; exactly one row must match. col: the column. format: e.g. ".3f". The words of the Report
        cite it as {{num:<id>}}. The cell fails when the table, the column or the row is missing."""
        import types
        from cartoagent.report import spec
        ctx = self._begin("number")
        nid = self._part_id(ctx, id)
        if not isinstance(col, str) or not col:
            self._stop(ctx, f"number {nid}: say the column, col=\"...\"")
        p, rel = self._in_runbook(ctx, table, must_exist=False)
        n = {"label": nid if label is None else str(label), "tsv": rel, "row": row, "col": col}
        n.update({k: v for k, v in (("format", format), ("unit", unit), ("note", note)) if v is not None})
        pr = spec.Problems()
        rec = spec.resolve_numbers(types.SimpleNamespace(numbers={nid: n}, resolve=lambda _: p),
                                   spec.TableCache(), pr)[nid]
        rec.update(tsv=rel, row=row, col=col, format=format, unit=unit)
        errors = []
        if rec["error"] is not None:
            rec["value"], rec["source"] = None, None
            if os.environ.get(ctx["shapes"].ENV_COLLECT) != "1":
                self._stop(ctx, f"number {nid}: {rec['error']}")
            errors = [f"number {nid}: {rec['error']}"]
            lines = [f"`{nid}` = **MISSING** ({rec['error']})"]
        else:
            # The Record of the table is read to say what made it; it is not one of the files the cell is
            # judged by (the table is), so a heading renamed in the other notebook does not make this one
            # out of date.
            src = rec["source"]
            lines = [f"`{nid}` = **{rec['display']}**", "",
                     f"- read from {self._ref(src['tsv'])}, row {src['row_index'] + 1}, column {src['col']}"]
            record = self._record_of(p)
            if record is None:
                lines.append(NO_RECORD_LINE)
            else:
                words, _, judged = self._origin(record, file=src["tsv"])
                lines.append(f"- Made by: {words}")
                lines += [self._judged_line(judged)] if judged else []
        self._collected["numbers"][nid] = rec
        self._finish(ctx, f"number:{nid}", [p], lines, errors=errors)

    def figure(self, id, path=None, item=None, copy=None):
        """Define one figure of the Report: a Display item (item="<its name>") or an image file of a common
        group (its path). The words of the Report cite it as {{item:<id>}}; its title, caption and group are in
        claims.yaml under `figures:` (the caption defaults to the image's .caption.md). copy: kept for older
        notebooks (the file name of a small copy in summary/, which `cartoagent report export` writes); no page
        needs it, so a new cell leaves it out."""
        from cartoagent import items as I
        from cartoagent.errors import UserFixableError
        ctx = self._begin("figure")
        fid = self._part_id(ctx, id)
        if (path is None) == (item is None):
            self._stop(ctx, f"figure {fid}: give the image's path, or item=\"<name of a Display item>\", one of "
                            "the two")
        d, record, extra, made_by = None, None, [], None
        if item is not None:
            try:
                folder, d = I.get(self.root, str(item))
            except UserFixableError as e:
                self._stop(ctx, f"figure {fid}: {e}")
            d = dict(d, folder=str(folder))
            file = (d.get("image") or {}).get("file") if isinstance(d.get("image"), dict) else None
            if not file:
                self._stop(ctx, f"figure {fid}: Display item {item} is of the earlier layout and names no image "
                                "of its own; give the image's path instead")
            image, rel = self._in_runbook(ctx, Path(folder) / file, what="image")
            if d.get("record") and (Path(folder) / d["record"]).is_file():
                record = Path(folder) / d["record"]
            extra = [Path(folder) / I.ITEM_JSON]
            if d.get("notebook"):
                made_by = runfile.rel_path(Path(folder) / d["notebook"], self.root)
        else:
            image, rel = self._in_runbook(ctx, path, what="image")
        copy = self._copy_name(ctx, copy, image)
        record = record or self._record_of(image)
        cap_file = I._caption_files(image).get(".caption.md")
        cap = cap_file.read_text(encoding="utf-8").strip() if cap_file is not None else None
        said = ((self._words()[0] or {}).get("figures") or {}).get(fid) or {}
        title, caption = said.get("title"), said.get("caption") or cap
        warnings, shown = self._image_checks(fid, image, title, caption, [record], item=d)
        self._put_figure(self._figure_part(
            fid, "image", rel, item=str(d["name"]) if item is not None else None, copy=copy,
            record=runfile.rel_path(record, self.root) if record is not None else None, caption=cap,
            display_item=shown, notebook=made_by or self._maker(record)))
        lines = [f"`{fid}`" + (f": {title}" if title else ""), "", f"![{image.name}]({self._link(image)})"]
        lines += ["", str(caption)] if caption else []
        lines.append("")
        quiet = [w for w in warnings if NOT_A_DISPLAY_ITEM in w]
        lines += self._origin_lines([rel], record, notebook=made_by, item=shown["name"] if item is not None else None,
                                    not_compared=bool(quiet))
        if shown is not None:
            lines.append(f"- Display item {shown['name']}: {shown['status']}")
        if copy:
            lines.append(f"- small copy: {self.unit_rel}/{copy} (written by `cartoagent report export`)")
        self._finish(ctx, f"figure:{fid}", [image, record, *extra, cap_file], lines, warnings=warnings,
                     quiet=quiet)

    def sankey(self, id, path, image=None, copy=None):
        """Define one flow diagram of the Report: path is its JSON (what the page draws), image its static
        image (what the notebook shows). copy: kept for older notebooks, as in `figure`."""
        ctx = self._begin("sankey")
        fid = self._part_id(ctx, id)
        p, rel = self._in_runbook(ctx, path, what="flow")
        try:
            flow = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            flow = None
        if not isinstance(flow, dict):
            self._stop(ctx, f"flow {fid}: {rel} is not a JSON object")
        img, img_rel = self._in_runbook(ctx, image, what="image") if image is not None else (None, None)
        copy = self._copy_name(ctx, copy, img)
        record = self._record_of(p)
        img_record = self._record_of(img) if img is not None else None
        said = ((self._words()[0] or {}).get("figures") or {}).get(fid) or {}
        title, caption = said.get("title") or flow.get("title"), said.get("caption")
        warnings, shown = self._image_checks(fid, img, title, caption, [img_record, record]) \
            if img is not None else ([], None)
        record = record or img_record
        self._put_figure(self._figure_part(
            fid, "sankey", rel, image=img_rel, copy=copy,
            record=runfile.rel_path(record, self.root) if record is not None else None,
            display_item=shown, notebook=self._maker(record)))
        lines = [f"`{fid}`" + (f": {title}" if title else "") + f" (flow: {rel})"]
        lines += ["", f"![{img.name}]({self._link(img)})"] if img is not None else []
        lines += ["", str(caption)] if caption else []
        lines.append("")
        quiet = [w for w in warnings if NOT_A_DISPLAY_ITEM in w]
        lines += self._origin_lines([rel] + ([img_rel] if img_rel else []), record, not_compared=bool(quiet))
        if copy:
            lines.append(f"- small copy: {self.unit_rel}/{copy} (written by `cartoagent report export`)")
        self._finish(ctx, f"figure:{fid}", [p, img, record, img_record], lines, warnings=warnings, quiet=quiet)

    def data_table(self, id, path, columns=None, max_rows=None):
        """Define one table the Report shows in full (.tsv): columns to show (default all), max_rows the most
        rows the page holds. (nb.table shows the first rows in the notebook only.)"""
        from cartoagent.report import spec
        ctx = self._begin("data_table")
        fid = self._part_id(ctx, id)
        p, rel = self._in_runbook(ctx, path, what="table")
        if columns is not None and (isinstance(columns, str) or not all(isinstance(c, str) for c in columns)):
            self._stop(ctx, f"table {fid}: columns must be a list of column names")
        if max_rows is not None and (isinstance(max_rows, bool) or not isinstance(max_rows, int) or max_rows < 1):
            self._stop(ctx, f"table {fid}: max_rows must be a whole number above 0")
        header, rows = spec.TableCache().get(p)
        missing = [c for c in columns or [] if c not in header]
        if missing:
            self._stop(ctx, f"table {fid}: {rel} has no column {', '.join(missing)} (it has: {', '.join(header)})")
        record = self._record_of(p)
        title = (((self._words()[0] or {}).get("figures") or {}).get(fid) or {}).get("title")
        self._put_figure(self._figure_part(
            fid, "table", rel, columns=list(columns) if columns is not None else None, max_rows=max_rows,
            record=runfile.rel_path(record, self.root) if record is not None else None,
            notebook=self._maker(record)))
        lines = [f"`{fid}`" + (f": {title}" if title else "") + f" (table: {rel}, {len(rows)} rows)", "",
                 *self._preview(header, rows, columns), "", *self._origin_lines([rel], record, judged=True)]
        self._finish(ctx, f"figure:{fid}", [p, record], lines)

    def judgement(self, path, claims=None):
        """Show a Judgement file (names, approvals, verdicts) read-only and note it as something the claims
        `claims` rest on (a list of claim ids; None: every claim). The file is changed by asking the agent,
        never in a cell."""
        from cartoagent.report import spec
        ctx = self._begin("judgement")
        p, rel = self._in_runbook(ctx, path, what="saved file")
        if claims is not None and (isinstance(claims, str) or not all(isinstance(c, str) for c in claims)):
            self._stop(ctx, f"{rel}: claims must be a list of claim ids, or None for every claim")
        record = self._record_of(p, saved=True)
        part = {"path": rel, "sha256": tools.sha256_file(p),
                "record": runfile.rel_path(record, self.root) if record is not None else None,
                "claims": list(claims) if claims is not None else None}
        js = self._collected["judgements"]
        at = next((i for i, j in enumerate(js) if j["path"] == rel), None)
        if at is None:
            js.append(part)
        else:
            js[at] = part
        if p.name.endswith((".tsv", ".tsv.gz")):
            header, rows = spec.TableCache().get(p)
            body = self._preview(header, rows)
        else:
            text = p.read_text(encoding="utf-8", errors="replace").splitlines()
            more = [f"({MAX_PREVIEW_LINES} of {len(text)} lines)"] if len(text) > MAX_PREVIEW_LINES else []
            body = ["```text", *[ln.replace("`" * 3, "'" * 3) for ln in text[:MAX_PREVIEW_LINES]], *more, "```"]
        who = "every claim" if claims is None else "claim " + ", ".join(claims)
        lines = [f"`{rel}` ({who} rests on it)", "", *body, "", f"- File: {self._ref(rel)}", JUDGEMENT_LINE, "",
                 SAVED_FILE_LINE]
        self._finish(ctx, f"judgement:{rel}", [p, record], lines)

    def _fill(self, text, words):
        """A text of claims.yaml with its references filled in: a number as shown, a figure by its title
        (*figure: title*, which does not look like a link, since it is not one here), a claim by its title."""
        from cartoagent.report.spec import REF_RE
        figs = words.get("figures") or {}
        titles = {c["id"]: c.get("title") for c in words.get("claims") or []}

        def one(m):
            kind, rid = m.group(1), m.group(2)
            if kind == "num":
                n = self._collected["numbers"].get(rid)
                return f"**{n['display']}**" if n else m.group(0)
            if kind == "item":
                kind = next((f.get("kind") for f in self._collected["figures"] if f.get("id") == rid), None)
                what = {"table": "table", "sankey": "flow"}.get(kind, "figure")
                return f"*{what}: {(figs.get(rid) or {}).get('title') or rid}*"
            return f"*claim: {titles.get(rid) or rid}*"

        return REF_RE.sub(one, str(text or "")).strip()

    def _undefined(self, quoted, words):
        """The references of a text that no cell above defined, as plain lines."""
        numbers = self._collected["numbers"]
        figures = {f["id"] for f in self._collected["figures"]}
        claims = {c["id"] for c in words.get("claims") or []}
        out = [f"{{{{num:{i}}}}} is not defined by a cell above (nb.number)"
               for i in quoted.get("numbers") or [] if i not in numbers]
        out += [f"{{{{item:{i}}}}} is not defined by a cell above (nb.figure, nb.sankey or nb.data_table)"
                for i in quoted.get("figures") or [] if i not in figures]
        out += [f"{{{{claim:{i}}}}} is not a claim of claims.yaml"
                for i in quoted.get("claims") or [] if i not in claims]
        return out

    def claim(self, id):
        """Show one claim of claims.yaml with its numbers filled in. The cell fails when the claim cites a
        number or a figure that no cell above defined. The wording and the status are a saved file: to change
        them, ask the agent."""
        from cartoagent.report import claims as C
        from cartoagent.report import spec
        ctx = self._begin("claim")
        words, path, sha, warnings = self._words(ctx)
        claim = next((c for c in words.get("claims") or [] if c.get("id") == id), None)
        if claim is None:
            known = ", ".join(str(c.get("id")) for c in words.get("claims") or []) or "none"
            self._stop(ctx, f"claims.yaml has no claim {id!r} (its claims: {known})")
        bad = self._undefined(C.quoted(words, id), words)
        if bad:
            self._stop(ctx, f"claim {id}: " + "; ".join(bad))
        warnings += list(spec.check_typed_percentages(f"claim {id}.statement", claim.get("statement")))
        c = self._collected
        c["claims_sha256"] = sha
        if id not in c["claims"]:
            c["claims"].append(id)
        lines = [f"`{id}` · {claim.get('status')} · **{claim.get('title')}**"]
        if claim.get("statement"):
            lines += ["", self._fill(claim["statement"], words)]
        for key, head in (("glance", "At a glance: "), ("look", "What to look at in its figure: ")):
            if claim.get(key):
                lines += ["", head + self._fill(claim[key], words)]
        evidence = []
        for e in claim.get("evidence") or []:
            e = e if isinstance(e, dict) else {"text": e}
            if e.get("number") is not None:
                n = c["numbers"][str(e["number"])]
                what = f"{n['label']}: {n['display']}"
            elif e.get("item") is not None:
                what = self._fill("{{item:%s}}" % e["item"], words)
            else:
                what = self._fill(e.get("text"), words)
            note = self._fill(e.get("note"), words) if e.get("note") and what != e.get("note") else ""
            evidence.append(f"- {what}" + (f" ({note})" if note else ""))
        lines += ["", "Evidence:", *evidence] if evidence else []
        if claim.get("interpretation"):
            lines += ["", "Interpretation: " + self._fill(claim["interpretation"], words)]
        for key, head in (("caveats", "Caveats:"), ("next", "Next:")):
            if claim.get(key):
                lines += ["", head, *[f"- {self._fill(t, words)}" for t in claim[key]]]
        lines += ["", SAVED_FILE_LINE]
        self._finish(ctx, f"claim:{id}", [path], lines, warnings=warnings)

    def lead(self):
        """Show the lead text, context, sections and questions of claims.yaml with their numbers filled in.
        Put it after the cells of the figures: the cell fails when the text cites a number or figure that no
        cell above defined, when claims.yaml has words for a figure no cell defined, or when nb.judgement
        named a claim that claims.yaml does not have."""
        from cartoagent.report import claims as C
        from cartoagent.report import spec
        ctx = self._begin("lead")
        lead_id = ctx["shapes"].LEAD_ID
        words, path, sha, warnings = self._words(ctx)
        c = self._collected
        bad = self._undefined(C.quoted(words, lead_id), words)
        defined = {f["id"] for f in c["figures"]}
        bad += [f"`figures: {fid}` has words but no cell defines that figure (nb.figure, nb.sankey or "
                "nb.data_table)" for fid in words.get("figures") or {} if fid not in defined]
        known = {k.get("id") for k in words.get("claims") or []}
        bad += [f"nb.judgement(\"{j['path']}\") names claim {cid}, which is not in claims.yaml"
                for j in c["judgements"] for cid in j["claims"] or [] if cid not in known]
        if bad:
            self._stop(ctx, "; ".join(bad))
        warnings += list(spec.check_typed_percentages("summary", words.get("lead")))
        questions = [q if isinstance(q, dict) else {"text": q} for q in words.get("questions") or []]
        for i, q in enumerate(questions):
            warnings += list(spec.check_typed_percentages(f"question {q.get('id') or 'q%d' % (i + 1)}",
                                                          q.get("text")))
        c["claims_sha256"], c["lead"] = sha, True
        lines = [f"**{words.get('title') or self.root.name}**"]
        if words.get("lead"):
            lines += ["", self._fill(words["lead"], words)]
        if words.get("context"):
            lines += ["", *[f"- {k}: {v}" for k, v in words["context"].items()]]
        intro = words.get("introduction") or {}
        for key, head in (("question", "The question"), ("approach", "The approach"), ("follows", "What follows")):
            if intro.get(key):
                lines += ["", f"**{head}**", "", self._fill(intro[key], words)]
        for s in words.get("sections") or []:
            lines += ["", f"**{s.get('title')}**", "", self._fill(s.get("text"), words)]
        if words.get("limits"):
            lines += ["", "What these results do not show:"]
            lines += [f"- {self._fill(x, words)}" for x in words["limits"]]
        if questions:
            lines += ["", "Questions:"]
            lines += [f"- {self._fill(q.get('text'), words)}" + (f" (claim {q['claim']})" if q.get("claim") else "")
                      for q in questions]
        lines += ["", SAVED_FILE_LINE]
        self._finish(ctx, lead_id, [path], lines, warnings=warnings)


def _json_object(text):
    """The JSON object a command printed on stdout (its one line), or None."""
    text = (text or "").strip()
    for cand in (text, text.splitlines()[-1] if text else ""):
        try:
            obj = json.loads(cand)
        except ValueError:
            continue
        if isinstance(obj, dict):
            return obj
    return None


def _lines(path):
    try:
        return list(dict.fromkeys(ln.strip() for ln in Path(path).read_text().splitlines() if ln.strip()))
    except OSError:
        return []
