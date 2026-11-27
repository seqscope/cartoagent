"""The notebook core (ADR 0011 to 0015): notebooks are the analysis, they share through files, and their state
is judged from what is on disk. All names here are drafts.

This file fixes what the modules of this package offer and the two JSON shapes they exchange, so that each module
can be written and tested on its own. It holds only constants and two shape checks and imports nothing.

Layout of a Runbook in the notebook layout (paths in a notebook are relative to the unit folder)

    common/<NN>-<what>/   notebooks/<name>.ipynb  notebooks/<name>.run.json  scripts/  results/  cache/
    items/<NN>-<name>/    item.json  rebuild.sh  notebooks/<NN>-<name>.ipynb (exactly one)  scripts/  results/  cache/
    summary/              notebooks/summary.ipynb  scripts/  results/  cache/
    backups/<stamp>-<label>/                       copies made before a repair; never tracked

    A unit is one folder common/<group>, items/<name> or summary. cache/ and backups/ are never tracked.

Modules

  hashing   (complete)  cell hash, context hash, code hash, cell kinds. See its own text.

  layout
      is_notebook_layout(folder) -> bool             the Runbook has common/ or any items/*/notebooks/
      units(root) -> [Unit]                          Unit: kind ('common' | 'items' | 'summary'), name, path, rel
      notebooks(root) -> [Path]                      every <unit>/notebooks/*.ipynb, sorted
      unit_of(notebook) -> Unit                      the unit a notebook file belongs to
      runbook_of(path) -> Path | None                the folder with runbook.yaml above a path
      run_file(notebook) -> Path                     notebooks/<stem>.run.json  (+ '.partial' during a clean run)
      resolve(root, text) -> Path                    a notebook from a path or a unit name with one notebook
      to_runbook(unit_rel, entry) -> str             a needs / makes entry made relative to the Runbook
      patterns_overlap(a, b) -> bool                 two path patterns (* and ? inside one path part) can name
                                                     the same file; decided from the two texts alone
      covers(makes_entry, needs_entry) -> bool       the rule behind an edge of the graph
      left_out_groups(root) -> [{unit, bytes, largest, reason}]
                                                     common groups whose results/ are not tracked: a file over
                                                     LARGE_FILE_BYTES or more than LARGE_GROUP_BYTES in total
      next_number(root, kind) -> int                 the next free two-digit number

  parse
      read(path) -> dict                             the .ipynb as JSON (standard library only)
      declaration(nb) -> Declaration                 needs, makes, embed_images, name, var ('nb'), problem
                                                     (problem is text when the lists cannot be read; nothing runs)
      code_sha256(nb), classify(...), cells(nb)      the functions of hashing, under these names
      free_cells(nb) -> [{index, id, first_line}]

  runfile
      load(notebook, partial=False) -> dict | None   the run file of a notebook
      save(notebook, obj, partial=False) -> Path     written whole, then renamed into place
      empty(notebook_rel) -> dict                    a run file with no steps
      file_entry(path, root) -> {path, sha256, size} path relative to the Runbook; the whole file is hashed
      dataset_entry(root, alias) -> {alias, sha256[, catalog_sha256]}
      put_steps(obj, cell_sha256, entries) -> dict   replaces every entry of that cell
      finish_clean(notebook, clean) -> Path          the partial file becomes the run file, with its clean block
      set_failure(notebook, failure) -> Path         keeps the old steps, sets last_failure

  status
      judge(root, notebooks=None) -> dict            the status shape below; reads files only
      good_to_read(root, path, state=None) -> (bool, reason | None)      reason: one of FILE_REASONS
      evidence(root, notebook, state=None) -> [{path, reason, notebook, command}]
                                                     clear evidence that something a notebook needs must be
                                                     re-run first (per needed file)
      graph(root) -> {nodes, edges: [{from, to, files}], run_order, rules}

  runner   (needs the extra: pip install 'cartoagent[notebook]')
      run_clean(notebook, timeout=None, save=True, progress=None) -> dict     one entry of `ran` or `failed`
      run_cells(notebook, cells, timeout=None, save=True, progress=None) -> dict
      clean_outputs(nb) -> nb                        the one output rule applied on every write-back
      require_extra() -> None                        raises the "install the notebook extra" message

  backup
      make(root, units, label=None, reason=None) -> {backup, units, files, bytes}
      list_backups(root) -> [dict]
      restore(root, stamp, units=None) -> dict       first backs up the present state

  The cell helper is `cartoagent.nb` (notebook, Notebook.step / script / run_args / draw / show / table).

The run file, notebooks/<stem>.run.json (tracked; written by the helper after each step and by a clean run)

    {"format": "cartoagent notebook run", "format_version": 1,
     "notebook": "items/01-panel/notebooks/01-panel.ipynb",          relative to the Runbook
     "steps": [
       {"key": "3f9a12c4d0e1:0",        first 12 characters of cell_sha256 + ':' + number of the helper call
                                        inside that cell, counted as the cell runs (loop turns count on)
        "cell_sha256": "...",           the step's own cell
        "context_sha256": "...",        the declaration cell and the constants and free cells above it, and
                                        the lines of step cells above it that set a name (hashing.carried)
        "clean": true,                  written inside a clean run of the whole notebook (false: run by hand
                                        or with `notebook run --cells`)
        "command": "cartoagent plot panel",
        "record": "items/01-panel/results/panel.panel.plot.provenance.json",     or null
        "reads":  [{"path": "...", "sha256": "...", "size": 1}],   files the step's Records name as read
        "needs":  [{"path": "...", "sha256": "...", "size": 1}],   every file matching the notebook's needs
                                                                   list that is not already in reads
        "writes": [{"path": "...", "sha256": "...", "size": 1}],   the Records' outputs, then the Records
                                                                   themselves, hashed after the step
        "datasets": [{"alias": "kidney-sc", "sha256": "..."}]}     + "catalog_sha256" for a local Catalog
     ],
     "clean": {"ok": true, "date": "2026-11-15T10:02:11", "code_sha256": "...", "seconds": 41,
               "cartoagent": {"version": "0.1.0", "commit": "..."}},       or null: never run clean
                                        + "outputs_saved": false when that run did not write its outputs
                                        into the notebook file (--no-save, or the file was changed while it
                                        ran); the key is absent when they were stored. Such a notebook is
                                        without the outputs of a run (cartoagent.notebook.stored)
     "last_failure": null}              or {date, code_sha256, cell_index, cell_id, kind: stop | step | python,
                                            exit_code, message, choices}

    One entry is written for each call of nb.step, nb.script and nb.run_args (nb.draw: one for each command
    it runs). nb.show, nb.table and viewer.show_map write no entry. `hashing.cells` marks each step cell with
    `records`: true when it has such a call. Only those cells are asked for an entry: "every step cell has a
    current entry" (edited, run_clean) means every step cell with records true; a step cell with records false
    never makes a notebook edited or not yet run clean.

    Paths are relative to the Runbook; a file outside it keeps its absolute path. A step entry is current when
    the notebook still has a cell with its cell_sha256 and that cell's context hash now equals context_sha256
    (hashing.is_current). A made file is good to read when the entry that wrote it is current and clean, every
    reads / needs / datasets hash of the entry equals what is on disk, and the file's own hash equals the one
    in writes; otherwise the reason is one of FILE_REASONS. `step-edited` there means "the entry is not
    current": the cell was edited or removed, or the cell is as it was and a cell above it changed (the status
    then adds `cause: "cell-above-changed"`, and never calls that cell edited).

The status shape (`status.judge`, printed by `cartoagent notebook status`)

    {"runbook": "<name>", "clean": false,
     "notebooks": [
       {"notebook": "common/01-tiles/notebooks/01-tiles.ipynb", "unit": "common/01-tiles", "kind": "common",
        "required": true, "exploration": false,           a required notebook must pass a clean run; a common
                                                          notebook nothing reads is exploration, not required
        "primary": "up-to-date", "categories": ["up-to-date"],          keys of CATEGORIES; primary = the first
        "out_of_date": false,
        "run_clean": true,                                only for required notebooks; false = not yet run clean
        "why": [{"category": "input-changed", "path": "...", "detail": "changed"}],
        "needs": ["..."], "makes": ["results/..."], "needed_by": ["items/..."],
        "free_cells": [{"index": 3, "id": "...", "first_line": "import pandas"}],
        "last_clean": "2026-11-15T10:02:11", "seconds": 62, "tool_changed": false}],
     "results": [{"path": "common/01-tiles/results/tiles.tsv", "made_by": "<notebook>" | "free cell code" | null,
                  "category": "up-to-date"}],             'no-notebook' for a result no notebook makes
     "rules": [{"rule": "item-reads-item", "notebook": "...", "path": "..."}],       keys of LAYOUT_RULES
     "run_order": ["..."], "out_of_date": ["..."], "notes": []}

How the notebook core and the map viewer (`cartoagent.viewer`) meet: five points, fixed before either is built

    1. The static image of a view description is made by `nb.draw(desc, out=...)`, which runs each argument
       list of `desc.draw_commands(out)` through `nb.run_args`. The viewer never runs a step itself, and
       `cartoagent.nb` never imports the viewer.
    2. The description is built in the cell with `viewer.describe(...)`; its arguments are in the cell and so in the
       cell's hash. A saved `<name>.view.json` is optional: when a cell uses `viewer.load(path)`, the path is
       listed in the notebook's needs list (so it is hashed with every step) and `nb.draw` passes it on as
       `reads`.
    3. Every path in a view description is relative to the unit folder, the working folder the helper sets.
       Draw outputs go to `cache/...`; an item's final image is written as `results/...` and redirected to
       `cache/rebuilt/` (the redirect also applies to the `--out` value inside a `run_args` list).
    4. `viewer.describe`, `viewer.load` and `viewer.show_map` in a cell are step-cell forms, not Free cell code
       (hashing.classify), with the viewer imported as `from cartoagent import viewer [as v]`,
       `import cartoagent.viewer [as v]` or `from cartoagent.viewer import describe, load, show_map`. A description
       set in one cell and drawn in a later cell is in the later cell's context hash (hashing.carried).
    5. The clean-run signal is the environment variable CARTOAGENT_CLEAN_RUN=1. Widget outputs and
       `metadata.widgets` are never stored: the runner removes them on write-back and `runbook check` refuses
       them.

    `nb.draw` also prints each line of `desc.map_only_notes()` when the description has that method: the
    fields only the map uses, so the static image differs from the map there. The shape of the map message
    (what Python hands to the widget) is written in `cartoagent/viewer/__init__.py`.
"""

import re

RUN_FORMAT = "cartoagent notebook run"
RUN_FORMAT_VERSION = 1
RUN_SUFFIX = ".run.json"               # notebooks/<stem>.run.json
PARTIAL_SUFFIX = ".partial"            # notebooks/<stem>.run.json.partial, while a clean run is going

UNIT_KINDS = ("common", "items", "summary")
UNIT_KEPT_FOLDERS = ("notebooks", "scripts", "results")       # the real folders of a unit (ADR 0021)
CACHE = "cache"                        # <runbook>/cache/<unit path>/ holds a unit's working files; the unit has
#                                        a link of this name to it. The one place that knows where:
#                                        notebook.layout.cache_dir
PREVIEWS = "previews"                  # <unit>/previews/<notebook stem>/: small copies of the images of steps
PREVIEW_MAX_PX = 1000                  # the long side of a preview, at most
PREVIEW_SEP = "--"                     # stands for "/" in the file name of a preview
REBUILT = "rebuilt"                    # in the cache of an Item folder: what a clean run of the item made
REVIEW = "review"                      # <runbook>/review/: the review page and the images it shows
LARGE_FILE_BYTES = 10 * 1024 ** 2      # a common group with a result file over this is left out of tracking
LARGE_GROUP_BYTES = 50 * 1024 ** 2     # ... or with results over this in total (a convention, not a tuned value)

# Environment variables. The first two are set by `notebook run` for the kernel, the others by the helper for
# the process of one step and read by tools.write_provenance.
ENV_NOTEBOOK = "CARTOAGENT_NOTEBOOK"          # the path of the notebook being run
ENV_CLEAN_RUN = "CARTOAGENT_CLEAN_RUN"        # "1" during a clean run (also read by viewer.show_map)
ENV_STEP = "CARTOAGENT_STEP"                  # JSON {notebook, key, cell_sha256, reads}: copied into the Record.
#                                               A step whose cell could not be told also has "recorded": false
#                                               (it has no run-file entry); its cell_sha256 may then be null
ENV_STEP_LOG = "CARTOAGENT_STEP_LOG"          # a file that gets the path of each Record the step writes
ENV_RECORD_ROOT = "CARTOAGENT_RECORD_ROOT"    # the Runbook folder: Records are written relative to it

# The seven categories, in the order they are collected for a notebook; 'no-notebook' is per file.
CATEGORIES = {
    "fails": "fails to run",
    "edited": "notebook edited since its results were made",
    "input-changed": "something it reads has changed since its results were made",
    "result-changed": "a result was changed or deleted by hand",
    "undeclared": "reads or writes something it does not declare",
    "up-to-date": "up to date",
    "no-notebook": "a result no notebook makes",
}
FILE_REASONS = ("step-edited", "not-run-clean", "input-changed", "changed-by-hand", "missing")
LAYOUT_RULES = ("item-reads-item", "common-reads-later", "item-reads-summary", "cycle", "needs-unmade")
FAILURE_KINDS = ("stop", "step", "python")

_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_KEY = re.compile(r"^[0-9a-f]{12}:\d+$")


def _is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def _file_list_problems(where, value):
    if not isinstance(value, list):
        return [f"{where}: not a list"]
    out = []
    for i, f in enumerate(value):
        if not isinstance(f, dict) or not isinstance(f.get("path"), str) or not f.get("path"):
            out.append(f"{where}[{i}]: needs a path")
        elif not (isinstance(f.get("sha256"), str) and _HEX64.match(f["sha256"])):
            out.append(f"{where}[{i}]: sha256 is not a sha256")
        elif not _is_int(f.get("size")) or f["size"] < 0:
            out.append(f"{where}[{i}]: size is not a whole number")
    return out


def runfile_problems(obj):
    """What is wrong with the shape of a run file, as a list of lines (empty when it has the agreed shape).
    Only the shape is checked; no file is read."""
    if not isinstance(obj, dict):
        return ["the run file is not a JSON object"]
    out = []
    if obj.get("format") != RUN_FORMAT:
        out.append(f"format is not '{RUN_FORMAT}'")
    if obj.get("format_version") != RUN_FORMAT_VERSION:
        out.append(f"format_version is not {RUN_FORMAT_VERSION}")
    nbp = obj.get("notebook")
    if not isinstance(nbp, str) or not nbp.endswith(".ipynb") or nbp.startswith("/"):
        out.append("notebook: not a path of an .ipynb file relative to the Runbook")
    for key in ("steps", "clean", "last_failure"):
        if key not in obj:
            out.append(f"{key}: missing")
    steps = obj.get("steps")
    if not isinstance(steps, list):
        out.append("steps: not a list")
        steps = []
    seen = set()
    for i, s in enumerate(steps):
        w = f"steps[{i}]"
        if not isinstance(s, dict):
            out.append(f"{w}: not an object")
            continue
        for key in ("cell_sha256", "context_sha256"):
            if not (isinstance(s.get(key), str) and _HEX64.match(s[key])):
                out.append(f"{w}.{key}: not a sha256")
        key = s.get("key")
        if not (isinstance(key, str) and _KEY.match(key)):
            out.append(f"{w}.key: not '<12 hex characters>:<number>'")
        else:
            if isinstance(s.get("cell_sha256"), str) and not s["cell_sha256"].startswith(key.split(":")[0]):
                out.append(f"{w}.key: does not start with the cell's hash")
            if key in seen:
                out.append(f"{w}.key: '{key}' is there twice")
            seen.add(key)
        if not isinstance(s.get("clean"), bool):
            out.append(f"{w}.clean: not true or false")
        if not isinstance(s.get("command"), str) or not s.get("command"):
            out.append(f"{w}.command: missing")
        if "record" not in s or not (s["record"] is None or isinstance(s["record"], str)):
            out.append(f"{w}.record: not a path or null")
        for key in ("reads", "needs", "writes"):
            out += _file_list_problems(f"{w}.{key}", s.get(key))
        ds = s.get("datasets")
        if not isinstance(ds, list):
            out.append(f"{w}.datasets: not a list")
        else:
            for j, d in enumerate(ds):
                if not isinstance(d, dict) or not isinstance(d.get("alias"), str) or \
                        not (isinstance(d.get("sha256"), str) and _HEX64.match(d["sha256"])):
                    out.append(f"{w}.datasets[{j}]: needs alias and sha256")
    clean = obj.get("clean")
    if clean is not None:
        if not isinstance(clean, dict):
            out.append("clean: not an object or null")
        else:
            if not isinstance(clean.get("ok"), bool):
                out.append("clean.ok: not true or false")
            if not isinstance(clean.get("date"), str):
                out.append("clean.date: missing")
            if not (isinstance(clean.get("code_sha256"), str) and _HEX64.match(clean["code_sha256"])):
                out.append("clean.code_sha256: not a sha256")
            if isinstance(clean.get("seconds"), bool) or not isinstance(clean.get("seconds"), (int, float)):
                out.append("clean.seconds: not a number")
            tool = clean.get("cartoagent")
            if not isinstance(tool, dict) or "version" not in tool or "commit" not in tool:
                out.append("clean.cartoagent: needs version and commit")
    fail = obj.get("last_failure")
    if fail is not None:
        if not isinstance(fail, dict):
            out.append("last_failure: not an object or null")
        else:
            for key in ("date", "code_sha256", "cell_index", "cell_id", "kind", "exit_code", "message", "choices"):
                if key not in fail:
                    out.append(f"last_failure.{key}: missing")
            if "kind" in fail and fail["kind"] not in FAILURE_KINDS:
                out.append(f"last_failure.kind: not one of {', '.join(FAILURE_KINDS)}")
    return out


_STATUS_KEYS = ("runbook", "clean", "notebooks", "results", "rules", "run_order", "out_of_date", "notes")
_NOTEBOOK_KEYS = ("notebook", "unit", "kind", "required", "exploration", "primary", "categories", "out_of_date",
                  "why", "needs", "makes", "needed_by", "free_cells", "last_clean", "seconds", "tool_changed")


def status_problems(obj):
    """What is wrong with the shape of a status result (`status.judge`), as a list of lines."""
    if not isinstance(obj, dict):
        return ["the status is not a JSON object"]
    out = [f"{k}: missing" for k in _STATUS_KEYS if k not in obj]
    if "clean" in obj and not isinstance(obj["clean"], bool):
        out.append("clean: not true or false")
    for key in ("notebooks", "results", "rules", "run_order", "out_of_date", "notes"):
        if key in obj and not isinstance(obj[key], list):
            out.append(f"{key}: not a list")
    for i, n in enumerate(obj.get("notebooks") or []):
        w = f"notebooks[{i}]"
        if not isinstance(n, dict):
            out.append(f"{w}: not an object")
            continue
        out += [f"{w}.{k}: missing" for k in _NOTEBOOK_KEYS if k not in n]
        if n.get("kind") not in UNIT_KINDS:
            out.append(f"{w}.kind: not one of {', '.join(UNIT_KINDS)}")
        cats = n.get("categories")
        if not isinstance(cats, list) or not cats or any(c not in CATEGORIES or c == "no-notebook" for c in cats):
            out.append(f"{w}.categories: not a list of category keys")
        elif n.get("primary") != cats[0]:
            out.append(f"{w}.primary: not the first category")
        for key in ("required", "exploration", "out_of_date"):
            if key in n and not isinstance(n[key], bool):
                out.append(f"{w}.{key}: not true or false")
        if "run_clean" in n and not isinstance(n["run_clean"], bool):
            out.append(f"{w}.run_clean: not true or false")
        for j, y in enumerate(n.get("why") or []):
            if not isinstance(y, dict) or ("category" not in y and "detail" not in y):
                out.append(f"{w}.why[{j}]: needs a category or a detail")
    for i, r in enumerate(obj.get("results") or []):
        if not isinstance(r, dict) or not isinstance(r.get("path"), str) or "made_by" not in r \
                or r.get("category") not in CATEGORIES:
            out.append(f"results[{i}]: needs path, made_by and a category key")
    for i, r in enumerate(obj.get("rules") or []):
        if not isinstance(r, dict) or r.get("rule") not in LAYOUT_RULES:
            out.append(f"rules[{i}]: rule is not one of {', '.join(LAYOUT_RULES)}")
    return out
