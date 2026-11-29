"""Display items in the notebook layout (ADR 0011, 0013): an Item folder whose image is made by its own notebook.

    items/<NN>-<name>/   item.json  rebuild.sh  notebooks/<NN>-<name>.ipynb  scripts/  results/  cache -> link

`cache` is a link to the item's cache folder, <runbook>/cache/items/<NN>-<name>/ (ADR 0021,
`notebook.layout.cache_dir`). A cell and this text name a cache file as it is typed in the item, `cache/...`;
a run file names it at its real place, `cache/items/<NN>-<name>/...` (`layout.runbook_rel`).

`results/` holds the kept image (the one the user designated) and is changed only by `figures accept`. A clean
run of the item notebook that cartoagent starts (`figures add --item`, `figures verify`, `notebook run`,
rebuild.sh) leaves `results/` exactly as it was: what the run wrote there is put in `cache/rebuilt/` and the kept
files are put back (`run_item`). `out_path` is the same rule for the cell helper (`results/x` is written as
`cache/rebuilt/x`); a cell run by hand follows it once the helper calls it.

`cartoagent.items` hands an Item folder over to this module when its item.json says `format_version` 2; an Item
folder of the earlier layout (format 1: `<name>.reproduce.md`, `inputs/`) stays with the code in `items.py`.

    item.json (format_version 2), written by cartoagent; only `title` and `figure` are meant for hand edits

    {"format": "cartoagent display item", "format_version": 2,
     "name": "01-panel", "title": null, "figure": null, "added": "2026-11-15T10:00:00",
     "notebook": "notebooks/01-panel.ipynb",
     "image": {"file": "results/panel.panel.png", "sha256": "...", "pixel_sha256": "...", "size_px": [w, h]},
     "files": [{"path": "results/panel.panel.pdf", "sha256": "..."}],
     "status": "verified" | "unchecked" | "differs" | "failed" | "kept-changed" (the image in results/ is not
               the one `image` records: it was replaced without `figures accept`),
     "made_from": {"code_sha256": "...", "reads": [{path, sha256}], "needs": [{path, sha256}],
                   "datasets": [{alias, sha256}]},          what the kept image was made from
     "record": "results/panel.panel.plot.provenance.json",   the Record of the step that wrote the kept image
     "checks": [{date, result, pixels_differ, pixels_total, common: "on disk" | "re-run", code, tools, python,
                 side_by_side}],                             the last ten
     "accepted": [{date, by: "user", pixel_sha256, code, tools, python}]}

    add_item(root, name)      `figures add --item NAME`: a clean run, then item.json when it reproduces the image
                              in results/ (or, with no image there, an unchecked item that waits for `accept`)
    add_image(root, image)    `figures add IMAGE`: for an image made while exploring. Writes the Item folder and
                              its notebook from the Records behind the image (one cell for each recorded step,
                              only the paths changed), then goes on as add_item; the folder is kept only when the
                              clean run makes the same image
    verify(root, name)        a clean run, then the kept image against cache/rebuilt/, pixel by pixel; when
                              they differ, the difference image is <runbook>/review/<name>.differences.png
    accept(root, name)        cache/rebuilt/ becomes the kept image (only on the user's word)
    rename, remove, refresh   as their `figures` subcommands
    collect(root, out)        copies of every item's results/ in one folder
    status_row, warnings      for `figures items | status` and `runbook check`
    kept_changed(folder, item)  one line when the image in results/ is not the one item.json records as kept
    run_item(root, notebook)  the clean run that leaves results/ as it was
    out_path(nb, out)         the rule for the cell helper
"""

import json
import os
import shutil
from pathlib import Path

from cartoagent import notebook as NBK
from cartoagent import tools
from cartoagent.errors import AmbiguousError, CartoagentError, ToolFailure, UserFixableError
from cartoagent.notebook import hashing, layout, parse, runfile
from cartoagent.record_index import ITEMS_DIR

FORMAT = "cartoagent display item"
FORMAT_VERSION = 2
ITEM_JSON = "item.json"
REBUILD_SH = "rebuild.sh"
RESULTS = "results"
REBUILT = "cache/rebuilt"              # as typed in the item (through its link); the folder: layout.rebuilt_dir
KEPT_COPY = ".kept-before-run"         # in cache/rebuilt/ while a clean run goes: the files of results/ as they were
MAX_CHECKS = 10
RECORD_SUFFIX = ".provenance.json"
NOTEBOOK_OUT_DIR = "summary/results/figures"     # where the figures manifest writes in the notebook layout

# the three options of the earlier layout, each answered with one line for an item of the notebook layout
RECOMPUTE_LINE = ("--recompute is for an Item folder of the earlier layout. In the notebook layout ROI detection "
                  "is a step of a common notebook: `cartoagent figures verify NAME --from-source` runs it again.")
KEEP_LINE = ("--keep is for an Item folder of the earlier layout. In the notebook layout the rebuild is always "
             "kept, in the item's cache/rebuilt/.")
MAX_DATA_LINE = ("--max-data-mb is for an Item folder of the earlier layout. In the notebook layout no data piece "
                 "is saved: the item notebook reads the results of the common notebooks.")


# ================================================================ small helpers

def _items():
    from cartoagent import items
    return items


def _status():
    from cartoagent.notebook import status
    return status


def out_path(nb, out):
    """Where a step of a notebook writes when its cell says `out`: in a unit under items/, `results/x` becomes
    `cache/rebuilt/x`, so the kept image is never written over. Anything else is returned as it is. `nb` is the
    cell helper object (it has `unit_rel`)."""
    text = str(out)
    if str(getattr(nb, "unit_rel", "")).startswith(ITEMS_DIR + "/") and \
            (text == RESULTS or text.startswith(RESULTS + "/")):
        return REBUILT + text[len(RESULTS):]
    return out


def difference_path(name, side):
    """The difference image a check names (`side_by_side` of item.json), relative to the Runbook. It is written
    to review/<name>.differences.png and item.json names it that way; an item.json written before the cache
    was moved names it relative to the Item folder (cache/<name>.differences.png)."""
    side = str(side)
    return side if side.startswith(NBK.REVIEW + "/") else f"{ITEMS_DIR}/{name}/{side}"


def _remove_folder(root, folder, missing_ok=False, keep_differences=False):
    """Delete an Item folder with what belongs to it outside the folder: its cache folder
    (<runbook>/cache/items/<name>) and its files in review/. keep_differences: the difference image stays."""
    folder = Path(folder)
    cache = layout.cache_dir(folder, make=False)
    shutil.rmtree(folder, ignore_errors=missing_ok)
    shutil.rmtree(cache, ignore_errors=True)              # no longer there when it was a folder inside the item
    shutil.rmtree(layout.review_image(root, folder.name, "x").parent, ignore_errors=True)
    if not keep_differences:
        layout.review_differences(root, folder.name).unlink(missing_ok=True)


def is_v2(folder):
    """Whether an Item folder is of the notebook layout: its item.json says format_version 2."""
    try:
        d = json.loads((Path(folder) / ITEM_JSON).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(d, dict) and d.get("format_version") == FORMAT_VERSION


def has_old_items(root):
    """Whether the Runbook has an Item folder of the earlier layout (an item.json that is not format 2)."""
    base = Path(root) / ITEMS_DIR
    if not base.is_dir():
        return False
    return any((d / ITEM_JSON).is_file() and not is_v2(d) for d in base.iterdir() if d.is_dir())


def read_item(folder):
    p = Path(folder) / ITEM_JSON
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = None
    if not isinstance(d, dict):
        raise UserFixableError(f"{p}: missing or not valid JSON")
    bad = [k for k, t in (("name", str), ("notebook", str), ("checks", list), ("files", list), ("accepted", list))
           if k in d and not isinstance(d[k], t)]
    bad += [k for k in ("name", "notebook") if not d.get(k)]
    if "image" in d and d["image"] is not None and not isinstance(d["image"], dict):
        bad.append("image")
    if bad:
        raise UserFixableError(f"{p}: " + ", ".join(sorted(set(bad))) + " missing or of the wrong kind")
    return d


def write_item(folder, item):
    """Write item.json and rebuild.sh."""
    folder = Path(folder)
    item = {k: v for k, v in item.items() if k != "folder"}
    item["checks"] = list(item.get("checks") or [])[-MAX_CHECKS:]
    tmp = folder / (ITEM_JSON + f".tmp{os.getpid()}")
    tmp.write_text(json.dumps(item, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(folder / ITEM_JSON)
    write_script(folder, item)
    return folder


def render_script(item):
    name, nb = item["name"], item["notebook"]
    return ("#!/usr/bin/env bash\n"
            f"# Rebuild the display item {name}: runs its notebook from top to bottom in a fresh session.\n"
            "# The new image is written to cache/rebuilt/; the kept image in results/ is not changed.\n"
            f"# Compare them with: cartoagent figures verify {name}\n"
            "# Needs cartoagent with the notebook extra (pip install 'cartoagent[notebook]') first on PATH.\n"
            "# Written by cartoagent (figures add / refresh / rename); do not edit.\n"
            f'cd "$(dirname "$0")" && exec cartoagent notebook run {nb} "$@"\n')


def write_script(folder, item):
    sh = Path(folder) / REBUILD_SH
    sh.write_text(render_script(item), encoding="utf-8")
    sh.chmod(0o755)
    return sh


def find_folder(root, name):
    """The folder of a notebook item the user named: items/<name>, or the one whose name without its two-digit
    number is `name`."""
    base = Path(root).resolve() / ITEMS_DIR
    exact = base / str(name)
    if exact.is_dir() and "/" not in str(name):
        return exact
    hits = [d for d in sorted(base.iterdir()) if d.is_dir() and (m := layout.NUMBERED.match(d.name))
            and d.name[m.end():] == name] if base.is_dir() else []
    if len(hits) == 1:
        return hits[0]
    have = ", ".join(d.name for d in sorted(base.iterdir()) if d.is_dir()) if base.is_dir() else ""
    raise UserFixableError(f"no Item folder '{name}' in {base}" + (f"; folders there: {have}" if have else "")
                           + ". Start one with: cartoagent notebook new --item NAME")


def notebook_of(folder):
    """The one notebook of an Item folder."""
    found = layout.unit_notebooks(folder)
    if len(found) != 1:
        raise UserFixableError(
            f"{Path(folder).name}: an Item folder has exactly one notebook in notebooks/ (found {len(found)})"
            + ("" if found else ". Start one with: cartoagent notebook new --item NAME"))
    return found[0]


def _item_notebook(folder, item):
    p = Path(folder) / item["notebook"]
    if not p.is_file():
        raise UserFixableError(f"{Path(folder).name}: its notebook {item['notebook']} is not there")
    return p.resolve()


def _image_of(decl, item=None):
    """The item's image, as the notebook's makes list names it: `image.file` of item.json when the list still
    has it, else the first PNG of the list."""
    pngs = [m for m in decl.makes if m.lower().endswith(".png") and not layout.has_wildcard(m)
            and m.startswith(RESULTS + "/")]
    have = ((item or {}).get("image") or {}).get("file")
    if have in pngs:
        return have
    return pngs[0] if pngs else None


def _kept_files(folder, decl, image):
    """The other files of the makes list that are in results/ now: [(path relative to the item, sha256)]."""
    folder = Path(folder)
    out = []
    for m in decl.makes:
        if layout.is_dataset(m) or not m.startswith(RESULTS + "/"):
            continue
        found = sorted(p.relative_to(folder).as_posix() for p in folder.glob(m)) if layout.has_wildcard(m) else [m]
        out += [f for f in found if f != image and (folder / f).is_file() and f not in out]
    return [(f, tools.sha256_file(folder / f)) for f in out]


def _image_entry(folder, image):
    pix, size = _items().pixel_digest(Path(folder) / image)
    return {"file": image, "sha256": tools.sha256_file(Path(folder) / image), "pixel_sha256": pix, "size_px": size}


def _versions():
    return {"code": tools.code_version(), "tools": tools.tool_versions(), "python": tools.python_versions()}


# ================================================================ the clean run that leaves results/ as it was

def _files_under(folder):
    folder = Path(folder)
    if not folder.is_dir():
        return {}
    return {p.relative_to(folder).as_posix(): p for p in sorted(folder.rglob("*")) if p.is_file()}


def _run_going_on(unit):
    """The process number of a clean run of this item that is still going in another process, else None."""
    try:
        pid = int((layout.rebuilt_dir(unit) / KEPT_COPY / "pid").read_text().strip())
    except (OSError, ValueError):
        return None
    if pid == os.getpid():
        return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return None
    except OSError:
        pass                                      # it is there, and belongs to someone else
    return pid


def _recover(unit):
    """A run that was stopped from outside may have left files of the run in results/ and the kept files in the
    copy: put the kept files back. Called before anything reads or writes results/ (`run_item`, `verify`,
    `accept`, `refresh`, `collect`). Refuses (exit 4) while that run is still going in another process."""
    unit = Path(unit)
    copy = layout.rebuilt_dir(unit) / KEPT_COPY
    listed = copy / "files.json"
    if not copy.is_dir():
        return
    pid = _run_going_on(unit)
    if pid:
        raise UserFixableError(f"{unit.name}: a run of its notebook is going on (process {pid}), and its results/ "
                               "holds the files of that run until it ends. Try again when it has ended.")
    if listed.is_file():
        try:
            before = json.loads(listed.read_text(encoding="utf-8"))
        except ValueError:
            before = None
        if isinstance(before, dict):
            _put_back(unit, before, written=())
            return
    shutil.rmtree(copy, ignore_errors=True)       # the copy was never finished: results/ was not touched yet


def _keep_copy(unit):
    """Copy results/ aside before a run. Returns {path inside results/: [sha256, time of its last change]} of
    what was there (the time only tells a file the run wrote again with the same content)."""
    copy = layout.rebuilt_dir(unit, make=True) / KEPT_COPY      # also makes the item's link to its cache
    if copy.exists():
        shutil.rmtree(copy)
    copy.mkdir(parents=True)
    (copy / "pid").write_text(f"{os.getpid()}\n", encoding="utf-8")
    before = {}
    for rel, p in _files_under(unit / RESULTS).items():
        (copy / "files" / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, copy / "files" / rel)
        before[rel] = [tools.sha256_file(p), p.stat().st_mtime_ns]
    (copy / "files.json").write_text(json.dumps(before) + "\n", encoding="utf-8")     # written last: the copy is whole
    return before


def _put_back(unit, before, written):
    """After a run: every file of results/ that the run wrote (`written`, paths inside results/) or that is new
    or has other content than before goes to cache/rebuilt/; then results/ gets the files it had before.
    Returns the paths (inside results/) that went to cache/rebuilt/."""
    results, rebuilt = unit / RESULTS, layout.rebuilt_dir(unit, make=True)
    copy = rebuilt / KEPT_COPY
    moved = []
    for rel, p in _files_under(results).items():
        if rel in written or rel not in before or p.stat().st_mtime_ns != before[rel][1] \
                or tools.sha256_file(p) != before[rel][0]:
            (rebuilt / rel).parent.mkdir(parents=True, exist_ok=True)
            os.replace(p, rebuilt / rel)
            moved.append(rel)
    for rel in before:
        if not (results / rel).is_file() and (copy / "files" / rel).is_file():
            (results / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(copy / "files" / rel, results / rel)
    for d in sorted((p for p in results.rglob("*") if p.is_dir()), reverse=True) if results.is_dir() else []:
        if not any(d.iterdir()):
            d.rmdir()                                       # a folder the run made and that is empty again
    shutil.rmtree(copy, ignore_errors=True)
    return moved


def _repoint(root, notebook, unit_rel):
    """Name the files of the run under the place they are now: every path under <unit>/results/ that a step of
    this run wrote is written as cache/<unit>/rebuilt/... in the run file (its writes, its Record and the reads
    of later steps), which is the form `notebook status` expects for an item."""
    obj = runfile.load(notebook)
    if not obj:
        return
    pre = f"{unit_rel}/{RESULTS}/"
    new = layout.runbook_rel(root, layout.rebuilt_dir(Path(root) / unit_rel)) + "/"
    wrote = {w["path"] for s in obj.get("steps") or [] for w in s.get("writes") or [] if isinstance(w, dict)
             and str(w.get("path", "")).startswith(pre)}
    recs = {s["record"] for s in obj.get("steps") or [] if str(s.get("record") or "").startswith(pre)}
    if not wrote and not recs:
        return
    for s in obj["steps"]:
        for key in ("writes", "reads", "needs"):
            for f in s.get(key) or []:
                if isinstance(f, dict) and f.get("path") in wrote:
                    f["path"] = new + f["path"][len(pre):]
        if s.get("record") in recs:
            s["record"] = new + s["record"][len(pre):]
    runfile.save(notebook, obj)


def run_item(root, notebook, timeout=None, save=True, progress=None):
    """A clean run of an item notebook that leaves the item's results/ exactly as it was. What the run wrote
    under results/ is in cache/rebuilt/ afterwards (same file names), and the run file names it there. Returns
    the entry `runner.run_clean` gives, with `rebuilt`: the files the steps of this run left in cache/rebuilt/,
    as they are named from the item folder, 'cache/rebuilt/x' (for a run that failed: only the files that were
    moved there from results/)."""
    from cartoagent.notebook import runner
    runner.require_extra()
    notebook = Path(notebook).resolve()
    unit = layout.unit_of(notebook)
    if unit.kind != "items":
        return runner.run_clean(notebook, timeout=timeout, save=save, progress=progress)
    root = Path(root).resolve()
    _recover(unit.path)
    before = _keep_copy(unit.path)
    res, written = None, set()
    try:
        res = runner.run_clean(notebook, timeout=timeout, save=save, progress=progress)
        if res.get("ok"):
            pre = f"{unit.rel}/{RESULTS}/"
            for s in (runfile.load(notebook) or {}).get("steps") or []:
                paths = [w.get("path") for w in s.get("writes") or [] if isinstance(w, dict)] + [s.get("record")]
                written.update(p[len(pre):] for p in paths if isinstance(p, str) and p.startswith(pre))
    finally:
        moved = _put_back(unit.path, before, written)
    if res.get("ok"):
        _repoint(root, notebook, unit.rel)
        made = [layout.rebuilt_name(unit.rel, str(w.get("path", "")))
                for s in (runfile.load(notebook) or {}).get("steps") or []
                for w in s.get("writes") or [] if isinstance(w, dict)]
        res["rebuilt"] = sorted({f"{REBUILT}/{m}" for m in made if m is not None})
    else:
        res["rebuilt"] = sorted(f"{REBUILT}/{m}" for m in moved)
    return res


# ================================================================ what a clean run left

class _Rebuild:
    """The newest clean run of an item notebook, read from its run file. `problem` says why it cannot be used
    as the rebuild of the notebook as it is now (None when it can)."""

    def __init__(self, root, notebook):
        self.root, self.notebook = Path(root).resolve(), Path(notebook).resolve()
        self.unit = layout.unit_of(self.notebook)
        self.code = hashing.code_sha256(self.notebook)
        rf = runfile.load(self.notebook) or {}
        self.steps = [s for s in rf.get("steps") or [] if isinstance(s, dict)]
        clean, last = rf.get("clean") or {}, rf.get("last_failure") or {}
        self.problem = None
        if not clean or not clean.get("ok"):
            self.problem = "the notebook was never run clean"
        elif clean.get("code_sha256") != self.code:
            self.problem = "the notebook was edited since its last clean run"
        elif last and last.get("code_sha256") == self.code and str(last.get("date") or "") > str(clean.get("date")):
            self.problem = "the last run of the notebook failed"
        else:
            for row in hashing.cells(self.notebook):
                if row.get("kind") != "step" or not row.get("records"):
                    continue
                mine = [s for s in self.steps if s.get("cell_sha256") == row["cell_sha256"]
                        and s.get("context_sha256") == row["context_sha256"]]
                if not mine or not all(s.get("clean") for s in mine):
                    self.problem = f"cell {row['index']} was not run in a clean run of the notebook as it is now"
                    break
        results = f"{self.unit.rel}/{RESULTS}/"
        self.writes, own = {}, set()            # {name under results/, relative to the item: (path now, sha256)}
        for s in self.steps:
            for w in s.get("writes") or []:
                if not isinstance(w, dict) or not isinstance(w.get("path"), str):
                    continue
                own.add(w["path"])
                below = layout.rebuilt_name(self.unit.rel, w["path"])
                if below is not None:
                    own.add(results + below)
                    self.writes[f"{RESULTS}/{below}"] = (w["path"], w.get("sha256"), s)
        self.reads, self.needs, self.datasets = [], [], []
        seen, aliases = set(), set()
        for s in self.steps:
            for key, into in (("reads", self.reads), ("needs", self.needs)):
                for f in s.get(key) or []:
                    if isinstance(f, dict) and isinstance(f.get("path"), str) and f["path"] not in own \
                            and f["path"] not in seen:
                        seen.add(f["path"])
                        into.append({"path": f["path"], "sha256": f.get("sha256")})
            for d in s.get("datasets") or []:
                if isinstance(d, dict) and d.get("alias") not in aliases:
                    aliases.add(d.get("alias"))
                    self.datasets.append(dict(d))

    def made_from(self):
        return {"code_sha256": self.code, "reads": self.reads, "needs": self.needs, "datasets": self.datasets}

    def path(self, name):
        """The rebuilt file for `results/x`, or None when no step of the run wrote it."""
        w = self.writes.get(name)
        return self.root / w[0] if w else None

    def record(self, name):
        """The Record (path relative to the Runbook) of the step that wrote `results/x`, or None."""
        w = self.writes.get(name)
        return (w[2].get("record") or None) if w else None

    def changed_since(self):
        """What is not as the run left it or read it: the first finding as one line, or None."""
        for name, (path, sha, _) in self.writes.items():
            if tools.sha256_file(self.root / path) != sha:
                return f"{path} is not the file the run wrote"
        for f in self.reads + self.needs:
            p = Path(f["path"]) if f["path"].startswith("/") else self.root / f["path"]
            if tools.sha256_file(p) != f.get("sha256"):
                return f"{f['path']} changed since the run"
        for d in self.datasets:
            now = runfile.dataset_entry(self.root, d.get("alias"))
            if now.get("sha256") != d.get("sha256") or now.get("catalog_sha256") != d.get("catalog_sha256"):
                return f"the Dataset {d.get('alias')} changed since the run"
        return None


def _copy_record(rb, folder, image):
    """Copy the Record of the step that wrote the image from cache/rebuilt/ into results/; returns its path
    relative to the item (or None when the step wrote none)."""
    rec = rb.record(image)
    if not rec:
        return None
    src = rb.root / rec
    below = layout.rebuilt_name(rb.unit.rel, rec)
    if not src.is_file() or below is None:
        return None
    rel = f"{RESULTS}/{below}"
    # the two ways the Record may name the rebuilt folder relative to the Runbook (the real place, and through
    # the item's link)
    pres = (f"{NBK.CACHE}/{rb.unit.rel}/{NBK.REBUILT}/", f"{rb.unit.rel}/{REBUILT}/")
    (Path(folder) / rel).parent.mkdir(parents=True, exist_ok=True)
    try:
        obj = json.loads(src.read_text(encoding="utf-8"))
    except ValueError:
        shutil.copyfile(src, Path(folder) / rel)
        return rel
    # the kept Record names the files where they are kept (results/), whichever of the two places the step
    # wrote to; `copied_from` says where the Record of the run is
    kept = f"{rb.unit.rel}/{RESULTS}/"

    def fix(v):
        if isinstance(v, str):
            for pre in pres:
                v = v.replace(pre, kept)
            return RESULTS + v[len(REBUILT):] if v.startswith(REBUILT + "/") else v
        if isinstance(v, list):
            return [fix(x) for x in v]
        if isinstance(v, dict):
            return {k: fix(x) for k, x in v.items()}
        return v

    obj = fix(obj)
    if isinstance(obj, dict):
        obj["copied_from"] = rec
    (Path(folder) / rel).write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return rel


# ================================================================ what must be made first

def _makers(root, nb_rel, state):
    """The notebooks an item notebook needs, through the graph, in the order of a run."""
    g = _status().graph(root, state)
    into = {}
    for e in g["edges"]:
        into.setdefault(e["to"], set()).add(e["from"])
    found, todo = set(), [nb_rel]
    while todo:
        for m in into.get(todo.pop(), ()):
            if m not in found:
                found.add(m)
                todo.append(m)
    return [n for n in g["run_order"] if n in found]


def _refuse_not_ready(name, found):
    """Exit 4: something the item needs must be made again first."""
    makers = list(dict.fromkeys(e["notebook"] for e in found if e["notebook"]))
    lines = [f"{e['path']} ({e['reason']}, " + (f"made by {e['notebook']})" if e["notebook"]
                                                 else "made by no notebook)") for e in found]
    msg = f"{name}: nothing was run. It needs files that must be made again first: " + "; ".join(lines) + "."
    if makers:
        msg += (" Run: cartoagent notebook run " + " ".join(makers)
                + f" (or cartoagent figures verify {name} --from-source, which runs the notebooks it needs first)")
    problems = [e for e in found if not e["notebook"]]
    if problems:
        msg += (" A file that no notebook makes has to be put there by hand, or declared in the makes list of "
                "the notebook that writes it.")
    err = UserFixableError(msg)
    err.result = {"name": name,
                  "rerun": [{"notebook": m, "command": f"cartoagent notebook run {m}",
                             "files": [{"path": e["path"], "reason": e["reason"]} for e in found
                                       if e["notebook"] == m]} for m in makers],
                  "problems": [f"{e['path']}: {e['reason']}" for e in problems]}
    raise err


def _run_error(name, res):
    """The error for an item notebook that did not run through (exit code of its failure)."""
    where = f"{name}: {res['notebook']}" + (f" cell {res['cell_index']}" if res.get("cell_index") is not None
                                            else "")
    msg = f"{where}: {res.get('message')}" + (f" (the full text: {res['log']})" if res.get("log") else "")
    err = _error_of(res, msg)
    err.result = {"name": name, "failed": res}
    return err


def _error_of(res, msg):
    """The error whose exit code is that of the failed run `res`, with the text `msg`."""
    code = res.get("exit_code")
    return (AmbiguousError(msg, choices=res.get("choices")) if code == 3 else ToolFailure(msg) if code == 5
            else CartoagentError(msg) if code == 1 else UserFixableError(msg))


def _step_warnings(res):
    out = [f"cell {s.get('cell_index')}: {w}" for s in res.get("steps") or [] for w in s.get("warnings") or []]
    return out + ([res["warning"]] if res.get("warning") else [])


def _compare(folder, name, kept, rebuilt):
    """Compare the kept image with the rebuilt one. Returns the comparison (identical, pixels_differ,
    pixels_total, ...) with `side_by_side`: the path of the difference image relative to the Runbook,
    review/<name>.differences.png (written only when they differ), and `message` when the sizes differ."""
    I = _items()
    cmp = I.compare_images(kept, rebuilt)
    mask = cmp.pop("mask")
    root = Path(folder).resolve().parent.parent
    diff = layout.review_differences(root, name)
    cmp["side_by_side"] = None
    if cmp["identical"]:
        diff.unlink(missing_ok=True)
    else:
        if cmp["pixels_differ"] is not None:
            cmp["fraction_differ"] = cmp["pixels_differ"] / max(1, cmp["pixels_total"])
        else:
            cmp["message"] = (f"size {cmp['size_rebuilt'][0]}x{cmp['size_rebuilt'][1]} instead of "
                              f"{cmp['size_original'][0]}x{cmp['size_original'][1]}")
        layout.review_dir(root, make=True)
        I.side_by_side(kept, rebuilt, mask, diff)
        cmp["side_by_side"] = diff.relative_to(root).as_posix()
    return cmp


# ================================================================ add

def add_item(root, name, figure=None, timeout=None):
    """`figures add --item NAME`: make the Item folder items/<name>/ (written with `notebook new --item`) a
    Display item. Its notebook is run clean. When results/ already holds the image, item.json is written only
    when the run reproduces it with no pixel different (else exit 4, with the difference image). When results/
    has no image yet, item.json is written with status 'unchecked' and the returned dict has `ask`: the caller
    exits 3 with the choice `figures accept NAME`. Refuses (exit 4, `result.problems`) when a layout rule is
    broken (the item needs a file no notebook makes, or reads another item) or the image is not written by a
    step."""
    I, S = _items(), _status()
    root = Path(root).resolve()
    folder = find_folder(root, name)
    name = I.check_name(folder.name)
    if (folder / ITEM_JSON).is_file():
        raise UserFixableError(f"'{name}' is already a display item ({ITEMS_DIR}/{name}/{ITEM_JSON}); check it "
                               f"with `cartoagent figures verify {name}`")
    notebook = notebook_of(folder)
    nb_rel = layout.rel_to_root(root, notebook)
    decl = parse.declaration(parse.read(notebook))
    problems = []
    if decl.problem:
        problems.append(f"{nb_rel}: {decl.problem}")
    image = None if decl.problem else _image_of(decl)
    if not decl.problem and not image:
        problems.append(f"{nb_rel}: its makes list names no PNG under results/ (the item's image)")
    state = S.load(root)
    for r in S.graph(root, state)["rules"]:
        if r["notebook"] == nb_rel or nb_rel in (r.get("notebooks") or []):
            problems.append({"needs-unmade": f"it needs {r.get('path')}, which no notebook makes",
                             "item-reads-item": f"it reads another item ({r.get('path')})",
                             "item-reads-summary": f"it reads the summary ({r.get('path')})",
                             "cycle": "it needs what it makes itself, through other notebooks"}.get(
                                 r["rule"], f"{r['rule']}: {r.get('path')}"))
    if problems:
        err = UserFixableError(f"cannot make {name} a display item: " + "; ".join(problems))
        err.result = {"name": name, "problems": problems}
        raise err
    found = S.evidence(root, nb_rel, state=state)
    if found:
        _refuse_not_ready(name, found)
    res = run_item(root, notebook, timeout=timeout)
    if not res.get("ok"):
        raise _run_error(name, res)
    rb = _Rebuild(root, notebook)
    rebuilt = rb.path(image)
    if rebuilt is None or not rebuilt.is_file():
        how = ("it is written by Free cell code; a display item's image is written by a step (nb.step or nb.script)"
               if parse.free_cells(parse.read(notebook)) else "no step of the notebook wrote it")
        err = UserFixableError(f"cannot make {name} a display item: its image {image} was not made by the run: "
                               + how)
        err.result = {"name": name, "problems": [f"{image}: {how}"]}
        raise err
    item = {"format": FORMAT, "format_version": FORMAT_VERSION, "name": name, "title": None, "figure": figure,
            "added": I.now(), "notebook": notebook.relative_to(folder).as_posix()}
    out = {"name": name, "folder": str(folder), "notebook": nb_rel, "image": f"{ITEMS_DIR}/{name}/{image}",
           "rebuilt": layout.runbook_rel(root, rebuilt), "steps": res.get("steps") or [],
           "warnings": _step_warnings(res)}
    kept = folder / image
    if not kept.is_file():
        item.update(image={"file": image}, files=[], status="unchecked", made_from=None, record=None, checks=[],
                    accepted=[])
        write_item(folder, item)
        return dict(out, status="unchecked", ask=True, choices=[f"figures accept {name}"])
    cmp = _compare(folder, name, kept, rebuilt)
    if not cmp["identical"]:
        how = (f"{cmp['pixels_differ']} of {cmp['pixels_total']} pixels differ" if cmp["pixels_differ"] is not None
               else cmp.get("message"))
        side = cmp["side_by_side"]
        err = UserFixableError(f"{name} was not made a display item: its notebook does not reproduce the image in "
                               f"{ITEMS_DIR}/{name}/{image} ({how}). Look at {side} (kept | rebuilt | difference); "
                               "then change the notebook, or put the image you mean into results/")
        err.result = dict(out, result="differs", pixels_differ=cmp["pixels_differ"],
                          pixels_total=cmp["pixels_total"], side_by_side=side)
        raise err
    check = {"date": I.now(), "result": "verified", "pixels_differ": 0, "pixels_total": cmp["pixels_total"],
             "common": "on disk", **_versions(), "side_by_side": None}
    item.update(image=_image_entry(folder, image),
                files=[{"path": f, "sha256": sha} for f, sha in _kept_files(folder, decl, image)],
                status="verified", made_from=rb.made_from(), record=_copy_record(rb, folder, image),
                checks=[check], accepted=[])
    write_item(folder, item)
    return dict(out, status="verified", pixels_differ=0, pixels_total=cmp["pixels_total"], record=item["record"])


# ================================================================ add an image made while exploring

# words of a recorded cartoagent command line that the cell helper gives itself, with the number of values each
# takes: they are left out of the argument list written into the notebook
_HELPER_WORDS = {"--json": 0, "--refresh": 0, "-v": 0, "-vv": 0, "--verbose": 0, "--runbook": 1}
_NO_RECORDS_IN = ("backups", "transcripts", "node_modules")       # folders whose Records are never read
_UNIT_FOLDERS_MADE = (RESULTS, NBK.CACHE)                         # what is in them is made by a step


def _record_index(root):
    """{absolute path of a file: the newest Record that lists it as an output}, over the Records of the Runbook
    outside items/ and outside the cache folders of items (an item's files are its own)."""
    from cartoagent import record_index
    root = Path(root).resolve()
    found = {}
    cache = layout.cache_root(root)
    # the walk does not go through a link: the cache folders are reached at <runbook>/cache, which is walked
    # by itself when it is a link to another disk
    walks = [os.walk(root)] + ([os.walk(cache.resolve())] if cache.is_symlink() else [])
    for here, folders, files in (step for walk in walks for step in walk):
        top = Path(here) in (root, cache, cache.resolve())
        folders[:] = sorted(d for d in folders if d not in _NO_RECORDS_IN and d != record_index.REBUILT_DIR
                            and not d.startswith(".") and not (top and d == ITEMS_DIR))
        for fn in sorted(files):
            if not fn.endswith(RECORD_SUFFIX):
                continue
            rp = Path(here) / fn
            rec = record_index._load_json(rp)
            if not isinstance(rec, dict):
                continue
            for o in _record_outputs(root, rec, rp):
                when = str(rec.get("time") or "")
                if o not in found or when >= found[o][0]:
                    found[o] = (when, rp)
    return {o: rp for o, (_, rp) in found.items()}


def _record_bases(root, rec, record_path):
    """The folders a path in a Record may be relative to, the likeliest first. A Record written from the shell
    has the folder the command ran in; the Record of a notebook step has that folder relative to the Runbook, and
    names some files relative to it and others relative to the Runbook (cartoagent.tools.write_provenance)."""
    cwd = rec.get("cwd")
    if isinstance(cwd, str) and cwd and Path(cwd).is_absolute():
        return [Path(cwd)]
    bases = [Path(os.path.normpath(root / cwd))] if isinstance(cwd, str) and cwd else [Path(record_path).parent]
    return bases + [b for b in (Path(root), Path(record_path).parent) if b not in bases]


def _record_outputs(root, rec, record_path):
    """The files a Record lists as outputs, as absolute paths."""
    from cartoagent import record_index
    bases = _record_bases(root, rec, record_path)
    if isinstance(rec.get("step"), dict):
        bases = [Path(root)]                      # the Record of a notebook step: outputs relative to the Runbook
    out = []
    for o in rec.get("outputs") or []:
        cands = [record_index._abs(str(o), b) for b in bases]
        out.append(str(next((c for c in cands if c.is_file()), cands[0])))
    return out


class _RecordedStep:
    """One Record read as a step to write into an item notebook."""

    def __init__(self, root, record_path, rec):
        from cartoagent import record_index
        self.record, self.rec = Path(record_path), rec
        self.argv = [str(a) for a in rec.get("argv") or []]
        self.key = record_index._cmd_key(self.argv)
        self.is_script = self.key == ("script",)
        self.bases = _record_bases(root, rec, record_path)
        self.outputs = _record_outputs(root, rec, record_path)
        self.script = None                     # the saved script, absolute
        sp = (rec.get("script") or {}).get("path") if isinstance(rec.get("script"), dict) else None
        if sp:
            cands = [record_index._abs(sp, b) for b in [Path(root)] + self.bases]
            self.script = next((c for c in cands if c.is_file()), cands[0])
        self.out = None                        # the folder and name its files start with, absolute
        self.new_out = None                    # the same in the item, relative to the Item folder
        self.final = False

    @property
    def command(self):
        return f"python {self.script.name}" if self.is_script and self.script else \
            "cartoagent " + " ".join(self.key)

    @property
    def words(self):
        """The recorded words after the program (and, for a script, after the script)."""
        return self.argv[2:] if self.is_script else self.argv[1:]

    def out_value(self):
        from cartoagent import record_index
        return record_index._out_value(self.words)

    def reads(self):
        """(files the step read, files it names that are gone), absolute. A path is looked up in the folder
        the command ran in first, then in the Runbook."""
        from cartoagent import record_index
        refs, gone, typed = [], None, set()
        for base in self.bases:
            st = record_index.Step(self.record, dict(self.rec, cwd=str(base)))
            st.outputs = list(self.outputs)
            found, missing = record_index.file_refs(st, split_equals=True)
            for f in found:
                if os.path.relpath(f, base) not in typed and f not in refs:
                    refs.append(f)
            typed |= {os.path.relpath(f, base) for f in found}
            here = {os.path.relpath(m, base): m for m in missing}
            # gone only when no folder has it; the path of the first folder is the one reported
            gone = here if gone is None else {k: v for k, v in gone.items() if k in here}
        skip = set(self.outputs) | ({str(self.script)} if self.script else set())
        return [f for f in refs if f not in skip], [m for m in (gone or {}).values() if m not in skip]


class _ImageTrace:
    """What is behind an image made while exploring: the recorded steps to copy into its item notebook (in the
    order they must run), the files the item needs from elsewhere, and what stands in the way (`problems`).

    A file that a common notebook lists under makes, a Judgement file and a hand-made input (a Names table, a
    marker table) are needs: the trace stops there. A file with a Record that no notebook makes was made while
    exploring: its step is copied, and what that step read is traced in turn. A step that makes a choice or
    keeps a judgement (`roi`, `sections`, `annotate`, ...) is never copied: its output has to be made by a
    common notebook, or be a Judgement file."""

    def __init__(self, root, image, state):
        from cartoagent import record_index
        self.record_index = record_index
        self.root, self.image, self.state = Path(root).resolve(), Path(image).resolve(), state
        self.index = _record_index(self.root)
        self.steps, self.needs, self.datasets, self.problems = [], [], [], []
        self.gone = []                         # [(word that looks like a file that is not there, Record it is in)]
        self._files, self._records = set(), set()
        made = self.index.get(str(self.image))
        if made is None:
            self.problems.append(f"{self.rel(self.image)}: no Record says how it was made (no *{RECORD_SUFFIX} "
                                 "lists it as an output). Make it with a cartoagent command, or with a saved "
                                 "script that calls cartoagent.record.write")
            return
        self._step(made, final=True)

    def rel(self, path):
        return layout.runbook_rel(self.root, path)

    def _step(self, record_path, final=False):
        if record_path in self._records:
            return
        self._records.add(record_path)
        rec = self.record_index._load_json(record_path)
        rel = self.rel(record_path)
        if not isinstance(rec, dict):
            self.problems.append(f"{rel}: not a readable Record")
            return
        st = _RecordedStep(self.root, record_path, rec)
        st.final = final
        if st.key == ("other",) or (not st.is_script and not st.key):
            self.problems.append(f"{rel}: made by `{' '.join(st.argv[:2])}`, which is neither a cartoagent command "
                                 "nor a saved script")
            return
        if st.is_script:
            if st.script is None or (len(st.argv) > 1 and st.argv[1] in ("-c", "-")):
                self.problems.append(f"{rel}: made by `python -c` or from standard input; save the code as a "
                                     "script that calls cartoagent.record.write")
                return
            if not st.script.is_file():
                self.problems.append(f"{rel}: its script {self.rel(st.script)} is no longer there")
                return
            want = (rec.get("script") or {}).get("sha256")
            if want and tools.sha256_file(st.script) != want:
                self.problems.append(f"{rel}: the script {self.rel(st.script)} changed after it ran; run it again "
                                     "so that its Record fits")
                return
        ds_rec = self.record_index.record_inputs(rec).get("dataset")
        alias = ds_rec.get("alias") if isinstance(ds_rec, dict) else None
        known = self.state.meta.get("datasets") if isinstance(self.state.meta.get("datasets"), dict) else {}
        for a in [alias] + _option_values(st.words, self.record_index._DATASET_OPTS):
            if isinstance(a, str) and a in known and a not in self.datasets:
                self.datasets.append(a)
        refs, gone = st.reads()
        for f in refs + gone:
            self._file(f, st)
        self.steps.append(st)                  # after what it reads: the order of a run

    def _file(self, f, reader):
        if f in self._files:
            return
        self._files.add(f)
        rel = self.rel(f)
        by = f" (read by {self.rel(reader.record)})"
        if rel.startswith("/"):
            self.problems.append(f"{rel}{by}: it is outside the Runbook; copy it into the Runbook and make the "
                                 "image again")
            return
        parts = layout.unit_spelling(rel).split("/")       # a cache file counts as a file of its unit
        maker = self.state.maker(rel)
        if maker is not None and maker.kind != "common":
            what = "another display item" if maker.kind == "items" else "the summary"
            self.problems.append(f"{rel}{by}: it is a result of {what} ({maker.rel}); a display item reads the "
                                 "results of common notebooks only")
            return
        if maker is not None:
            self.needs.append(f)
            return
        if parts[0] in (ITEMS_DIR, "summary"):
            what = "another display item" if parts[0] == ITEMS_DIR else "the summary"
            self.problems.append(f"{rel}{by}: it is a file of {what}; a display item reads the results of common "
                                 "notebooks only")
            return
        if Path(f).is_file() and self.state.is_judgement(rel):
            self.needs.append(f)
            return
        made = self.index.get(f)
        if made is not None:
            rec = self.record_index._load_json(made) or {}
            key = self.record_index._cmd_key([str(a) for a in rec.get("argv") or []])
            role = (rec.get("script") or {}).get("role") if isinstance(rec.get("script"), dict) else None
            if self.record_index._is_choice(key) or self.record_index._is_saved(key) or role == "choice":
                cmd = "a saved script" if key == ("script",) else "`cartoagent " + " ".join(key) + "`"
                self.problems.append(
                    f"{rel}{by}: no notebook makes it. It was made by {cmd}, a step that makes a choice, and such "
                    "a step is not copied into a display item. Put that step into a common notebook with its "
                    "file under results/, list the file under makes, run the notebook (cartoagent notebook run "
                    "NOTEBOOK), make the image again from that file, then add it")
                return
            self._step(made)
            return
        if not Path(f).is_file():
            # A word that only looks like the path of a file (a title with a slash and a dot in it), or a file
            # that is gone: the word stays as recorded, and the clean run decides. It is remembered, so that a
            # run that fails can say that a file may have been removed after the image was made.
            self.gone.append((rel, self.rel(reader.record)))
            return
        in_unit = (parts[0] == "common" and len(parts) > 2 and parts[2] in _UNIT_FOLDERS_MADE) or \
            parts[0] in _UNIT_FOLDERS_MADE
        if in_unit or _items()._is_image(Path(f)):
            self.problems.append(
                f"{rel}{by}: no notebook makes it and no Record says how it was made. A display item needs only "
                "files that a common notebook makes (listed under its makes), Judgement files and hand-made "
                "tables")
            return
        self.needs.append(f)                   # a hand-made input: a Names table, a marker table


def _option_values(words, opts):
    """The values of an option in a list of words (`-d x`, `--dataset=x`)."""
    out = []
    for i, t in enumerate(words):
        if t in opts and i + 1 < len(words):
            out.append(words[i + 1])
        else:
            out += [t.split("=", 1)[1] for o in opts if t.startswith(o + "=")]
    return out


def _plan_outputs(trace, folder):
    """Say where each copied step writes in the item (working files to cache/, the last step to results/) and
    return {absolute path as recorded: path relative to the Item folder} for every file a step may name: the
    needs and the files the steps write. Adds to trace.problems when a step's files cannot be placed."""
    R = trace.record_index
    place = {f: Path(os.path.relpath(f, folder)).as_posix() for f in trace.needs}
    taken = set()
    for n, st in enumerate(trace.steps, 1):
        rel = trace.rel(st.record)
        value = st.out_value()
        if value is None:
            trace.problems.append(f"{rel}: its command line has no --out, so the place of its files in the item "
                                  "cannot be set")
            continue
        old = next((p for p in (str(R._abs(value, b)) for b in st.bases)
                    if st.outputs and all(o.startswith(p) for o in st.outputs)), None)
        if old is None:
            trace.problems.append(f"{rel}: it wrote files that do not start with its --out ({value})")
            continue
        name = Path(value.rstrip("/")).name + ("/" if value.endswith("/") else "")
        new = f"{RESULTS}/{name}" if st.final else f"cache/{name}"
        if new in taken:                           # two steps wrote files of the same name in other folders
            new = f"cache/step{n}/{name}"
        taken.add(new)
        st.out, st.new_out = old, new
        for o in st.outputs:
            place[o] = new + o[len(old):]
    return place


def _moved_words(st, place, script_out=False):
    """The recorded words of a step with only the paths changed: `--out` to the step's place in the item, every
    file in `place` to its path relative to the Item folder. The words the cell helper gives itself (--json,
    --runbook NAME, -v) are left out of a cartoagent command. Nothing else is touched. script_out: return
    (words without --out, the out value) when the option is spelled `--out`, for nb.script(..., out=)."""
    R = _record_index_module()

    def one(tok):
        if not tok or R._is_url(tok):
            return None
        for b in st.bases:
            hit = place.get(str(R._abs(tok, b)))
            if hit is not None:
                return hit
        return None

    def piece(tok):
        hit = one(tok)
        if hit is not None:
            return hit
        if "=" in tok and not tok.startswith("-"):
            name, path = tok.split("=", 1)
            hit = one(path)
            return f"{name}={hit}" if hit is not None else tok
        return tok

    def part(tok):
        hit = one(tok)
        if hit is not None:
            return hit
        return ",".join(piece(x) for x in tok.split(",")) if "," in tok else piece(tok)

    def value(tok):
        hit = one(tok)
        if hit is not None:
            return hit
        if ":" in tok and not R._is_url(tok):
            return ":".join(part(x) for x in tok.split(":"))
        return part(tok)

    # in a script's own words `-o` stays as typed, so the helper's rule for results/ is applied here
    new_out = st.new_out
    typed_out = (REBUILT + new_out[len(RESULTS):]) if st.is_script and new_out.startswith(RESULTS + "/") else new_out
    words, out, skip = [], None, 0
    src = st.words
    for i, t in enumerate(src):
        if skip:
            skip -= 1
            continue
        if not st.is_script and t in _HELPER_WORDS:
            skip = _HELPER_WORDS[t]
            continue
        if not st.is_script and t.startswith("--runbook="):
            continue
        if t in R._OUT_OPTS and i + 1 < len(src):
            skip = 1
            if script_out and t == "--out":
                out = new_out
            else:
                words += [t, typed_out if st.is_script else new_out]
            continue
        opt = next((o for o in R._OUT_OPTS if t.startswith(o + "=")), None)
        if opt:
            if script_out and opt == "--out":
                out = new_out
            else:
                words.append(f"{opt}={typed_out if st.is_script else new_out}")
            continue
        if t in R._DATASET_OPTS and i + 1 < len(src):
            words += [t, src[i + 1]]
            skip = 1
            continue
        if t.startswith("-") and "=" in t:
            name, val = t.split("=", 1)
            words.append(f"{name}={value(val)}")
        elif t.startswith("-"):
            words.append(t)
        else:
            words.append(value(t))
    return (words, out) if script_out else words


def _record_index_module():
    from cartoagent import record_index
    return record_index


def _item_name(root, image, name):
    """The folder name of the new item: the given or default name with the next free two-digit number in front
    (a name that starts with two digits and a hyphen keeps its number). Refuses a name that is there."""
    I = _items()
    name = I.check_name(name or I.default_name(image))
    m = layout.NUMBERED.match(name)
    bare = name[m.end():] if m else name
    if not bare:
        raise UserFixableError(f"'{name}': give a name after the number, e.g. 03-panel")
    base = Path(root) / ITEMS_DIR
    for have in sorted(p.name for p in base.iterdir() if p.is_dir()) if base.is_dir() else []:
        hm = layout.NUMBERED.match(have)
        if have == name or (hm and have[hm.end():] == bare) or (not hm and have == bare):
            raise UserFixableError(f"{ITEMS_DIR}/{have} is already there; remove it first (`cartoagent figures "
                                   f"remove {have}`) or give another --name")
    return name if m else f"{layout.next_number(root, ITEMS_DIR):02d}-{name}"


def _image_notebook_cells(trace, name, image, image_new, place, folder):
    """The cells of the item notebook, and [(script to copy, its path in the item)]."""
    from cartoagent.notebook import write as W
    scripts, used = [], set()
    needs = [f"{layout.DATASET_PREFIX}{a}" for a in trace.datasets] + [place[f] for f in trace.needs]
    final = trace.steps[-1]
    makes = [place[o] for o in final.outputs if Path(o).is_file()]
    kept = f"{REBUILT}/{image_new[len(RESULTS) + 1:]}"
    cells = [W.note(
        f"# Display item: {name}\n\n"
        f"Written by `cartoagent figures add` from the Records behind `{trace.rel(image)}`. Each step below is "
        "one recorded command with only its paths changed: working files go to `cache/`, the image to "
        "`results/`, and what the item needs from elsewhere is named relative to this folder.\n\n"
        f"The kept image is `{image_new}`. A run of this notebook writes the new image to `{kept}` and leaves "
        f"the kept image as it is; `cartoagent figures verify {name}` compares the two."),
        W.declaration(needs, makes)]
    for n, st in enumerate(trace.steps, 1):
        cells.append(W.note(f"## Step {n}: `{st.command}`\n\nAs recorded in `{trace.rel(st.record)}`."))
        if st.is_script:
            dest = st.script.name
            if dest in used:
                dest = f"step{n}-{dest}"
            used.add(dest)
            scripts.append((st.script, f"scripts/{dest}"))
            words, out = _moved_words(st, place, script_out=True)
            cells.append(W.script(f"scripts/{dest}", words, out=out))
        else:
            cells.append(W.run_args(_moved_words(st, place)))
    cells += [W.note("## The kept image"), W.show(image_new)]
    return cells, scripts, needs, makes


def _keep_failed_log(root, image, name, log, ending="failed-step.log"):
    """Copy the text of a failed step out of the cache of an Item folder that is about to be removed: into the
    cache folder of the unit the image is in, else beside the image, as <name>.<ending>. Returns its path
    relative to the Runbook (None when there is none)."""
    src = Path(root) / log if log else None
    if src is None or not src.is_file():
        return None
    parts = layout.unit_spelling(layout.runbook_rel(root, image)).split("/")
    if parts[0] == "common" and len(parts) > 2:
        dest = layout.cache_dir(Path(root) / "common" / parts[1]) / f"{name}.{ending}"
    elif parts[0] == "summary" and len(parts) > 1 and (Path(root) / "summary" / "notebooks").is_dir():
        dest = layout.cache_dir(Path(root) / "summary") / f"{name}.{ending}"
    else:
        dest = Path(image).with_name(f"{name}.{ending}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)
    return layout.runbook_rel(root, dest)


def add_image(root, image, name=None, figure=None, timeout=None, dry_run=False):
    """`figures add IMAGE` in the notebook layout: make an image that was made while exploring (for example in
    the cache/ of a common group) a Display item.

    The image is traced through the Records (`_ImageTrace`). The Item folder items/<NN>-<name>/ is written with
    its notebook: one `nb.run_args([...])` cell for each recorded cartoagent command (one `nb.script(...)` cell
    for a recorded saved script, which is copied into scripts/), holding the recorded words with only the paths
    changed. The image and the files made with it are copied to results/, and the item is then added exactly as
    `figures add --item` adds one (`add_item`): its notebook is run clean, and item.json is written only when
    the run reproduces the image with no pixel different.

    Refuses (exit 4, `result.problems`) when the image cannot be traced or would need a file that no notebook
    makes. When the clean run fails or does not reproduce the image, the new folder is removed again and the
    command exits 4 (with `result.side_by_side`, the difference image, when the pixels differ; with
    `result.failed`, whose `log` is a copy of the failed step's text kept outside the folder, and
    `result.missing`, when a step failed). The cache folder of the removed item is removed with it; the
    difference image stays in review/: an image that cannot be made again is not a Display item. dry_run: say what would be written, write nothing."""
    I, S = _items(), _status()
    root = Path(root).resolve()
    image = Path(image).resolve()
    if image.suffix.lower() != ".png":
        png = image.with_suffix(".png")
        if not png.is_file():
            raise UserFixableError(f"{image}: a display item needs its PNG ({png.name}) as the kept image")
        image = png
    if not image.is_file():
        raise UserFixableError(f"no such image: {image}")
    image_rel = layout.runbook_rel(root, image)
    if layout.unit_spelling(image_rel).split("/")[0] == ITEMS_DIR:
        raise UserFixableError(f"{image_rel} is inside an Item folder. To make that folder a display item: "
                               "cartoagent figures add --item NAME")
    name = _item_name(root, image, name)
    folder = root / ITEMS_DIR / name
    trace = _ImageTrace(root, image, S.load(root))
    place = {} if trace.problems else _plan_outputs(trace, folder)
    image_new = place.get(str(image))
    if not trace.problems and not (image_new or "").startswith(RESULTS + "/"):
        trace.problems.append(f"{image_rel}: the step that made it does not list it among its files")
    if trace.problems:
        err = UserFixableError(f"cannot make {image_rel} a display item:\n  - " + "\n  - ".join(trace.problems))
        err.result = {"image": str(image), "problems": list(trace.problems)}
        raise err
    cells, scripts, needs, makes = _image_notebook_cells(trace, name, image, image_new, place, folder)
    plan = {"name": name, "folder": str(folder), "steps": [trace.rel(st.record) for st in trace.steps],
            "needs": needs, "makes": makes, "source": image_rel}
    if dry_run:
        return dict(plan, dry_run=True, inputs=needs)
    from cartoagent.notebook import runner, write as W
    runner.require_extra()                     # before anything is written: the clean run needs it
    folder.mkdir(parents=True)
    try:
        for sub in NBK.UNIT_KEPT_FOLDERS:
            (folder / sub).mkdir(exist_ok=True)
        layout.cache_dir(folder)                   # the item's cache folder and the link to it
        W.write(folder / "notebooks" / f"{name}.ipynb", cells)
        for src, dest in scripts:
            shutil.copyfile(src, folder / dest)
        final = trace.steps[-1]
        for o in final.outputs:                # the image and the files made with it (a PDF beside the PNG)
            if Path(o).is_file():
                (folder / place[o]).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(o, folder / place[o])
        for suffix in I.NOTE_SUFFIXES:         # a caption or message note written beside the image
            note = image.with_name(image.name[:-len(".png")] + suffix)
            if note.is_file():
                shutil.copyfile(note, folder / (image_new[:-len(".png")] + suffix))
        res = add_item(root, name, figure=figure, timeout=timeout)
        if res.get("ask"):                     # cannot be: results/ holds the image
            raise CartoagentError(f"{name}: the image was not found in results/ after it was copied there")
    except BaseException as e:
        result = getattr(e, "result", None)
        side = result.get("side_by_side") if isinstance(result, dict) else None
        kept = side if side and (root / side).is_file() else None       # in review/, outside the folder
        failed = result.get("failed") if isinstance(result, dict) else None
        log = _keep_failed_log(root, image, name, failed.get("log")) if isinstance(failed, dict) else None
        _remove_folder(root, folder, missing_ok=True, keep_differences=bool(kept))
        if isinstance(failed, dict):           # the clean run stopped in a step
            where = f"cell {failed['cell_index']} of " if failed.get("cell_index") is not None else ""
            msg = (f"{image_rel} was not made a display item: {where}the notebook written from its Records did "
                   f"not run through: {failed.get('message')}. Nothing was kept: {ITEMS_DIR}/{name}/ was removed."
                   + (f" The full text of the failed step: {log}." if log else ""))
            if trace.gone:
                msg += (" A recorded step names what looks like a file that is no longer there: "
                        + "; ".join(f"{g} (in {r})" for g, r in trace.gone)
                        + ". If the step read that file, it was removed after the image was made: put it back, or "
                          "make the image again, then add it.")
            err = _error_of(failed, msg)
            err.result = {"name": name, "image": image_rel, "failed": dict(failed, log=log),
                          "removed": f"{ITEMS_DIR}/{name}", "missing": [g for g, _ in trace.gone],
                          "steps": plan["steps"]}
            raise err from e
        if kept:
            how = (f"{result['pixels_differ']} of {result['pixels_total']} pixels differ"
                   if result.get("pixels_differ") is not None else "the rebuilt image has another size")
            err = UserFixableError(
                f"{image_rel} was not made a display item: the notebook written from its Records does not make "
                f"the same image ({how}). Look at {kept} (the image | rebuilt | difference). Nothing was kept: "
                f"{ITEMS_DIR}/{name}/ was removed. A file behind the image may have changed since the image was "
                "made: make the image again and add it, or write the item notebook by hand (cartoagent notebook "
                f"new --item NAME, then cartoagent figures add --item NAME)")
            err.result = {"name": name, "image": image_rel, "result": "differs", "removed": f"{ITEMS_DIR}/{name}",
                          "pixels_differ": result.get("pixels_differ"), "pixels_total": result.get("pixels_total"),
                          "side_by_side": kept, "steps": plan["steps"]}
            raise err from e
        if isinstance(result, dict):
            result["removed"] = f"{ITEMS_DIR}/{name}"
        raise
    return dict(res, source=image_rel, written_from=plan["steps"], needs=needs, makes=makes,
                scripts=[d for _, d in scripts])


# ================================================================ verify, accept

def kept_changed(folder, item):
    """One line when the image in results/ is not the one item.json records as kept (it was replaced without
    `figures accept`, for example by a step run by hand), else None. The same bytes or the same pixels count as
    the same image. An item with no kept image yet, or whose kept image is missing, gives None."""
    image = item.get("image") or {}
    rel, name = image.get("file"), item.get("name")
    if not rel or not (image.get("sha256") or image.get("pixel_sha256")):
        return None
    p = Path(folder) / rel
    if not p.is_file() or tools.sha256_file(p) == image.get("sha256"):
        return None
    try:
        if image.get("pixel_sha256") and _items().pixel_digest(p)[0] == image["pixel_sha256"]:
            return None
    except (OSError, ValueError):
        pass
    where = f"{ITEMS_DIR}/{name}/{rel}"
    if (layout.rebuilt_dir(folder) / KEPT_COPY).is_dir():
        return (f"{where} is not the kept image: a run of the item's notebook is going on or was stopped half "
                f"way. `cartoagent figures verify {name}` puts the kept files back")
    return (f"{where} is not the image item.json records as kept: it was replaced without `figures accept`. Put "
            "the kept image back (`cartoagent notebook backup --restore STAMP`, or from version control), or, "
            f"when the user says the new image is the one they mean: `cartoagent figures verify {name}`, then "
            f"`cartoagent figures accept {name}`")


def out_of_date(root, name):
    """(whether the item is out of date, the first reason as one line or None), from `notebook status`."""
    return out_of_date_all(root).get(name, (False, None))


def out_of_date_all(root):
    """{item name: (out of date, first reason)} for every notebook item of the Runbook."""
    S = _status()
    out = {}
    for row in S.judge(root)["notebooks"]:
        if row["kind"] == "items":
            out[row["unit"].split("/", 1)[1]] = (bool(row["out_of_date"]), _reason(row) if row["out_of_date"]
                                                 else None)
    return out


def _reason(row):
    """The first reason a notebook row gives for being out of date, in plain words."""
    for y in row.get("why") or []:
        cat, detail, path = y.get("category"), y.get("detail"), y.get("path")
        if cat == "edited":
            return (f"the saved script {path} changed since the kept image was made" if detail == "script"
                    else "the notebook was edited since the kept image was made")
        if cat == "input-changed":
            return f"{path} changed since the kept image was made"
        if cat == "result-changed" and detail in ("missing", _status().NOT_MADE_HERE):
            return f"{path} is missing" if path else str(detail)
        if detail == "needs-not-ready":
            return f"{path} must be made again first ({y.get('reason')})"
        if detail == "not-run-clean":
            return "the notebook was last run by hand, not in a clean run"
    return "the notebook was not yet run clean" if row.get("run_clean") is False else "out of date"


def verify(root, name, from_source=False, recompute=False, keep=None, timeout=None, session=None):
    """Rebuild one item and compare it with the kept image; record the result in item.json. Returns the check
    with `name`, `folder`, `out_of_date`, `steps` and `warnings`. result: 'verified' | 'differs' | 'failed' |
    'stopped' (a step needs a decision: `message`, `choices`) | 'unchecked' (no kept image yet).

    from_source: first run the notebooks the item needs, clean (`session`: a dict shared by the items of one
    command, so each such notebook runs once). Without it, clear evidence that something the item needs must be
    made again first stops the check (exit 4, naming what to run). recompute / keep: options of the earlier
    layout, answered with one line."""
    if recompute:
        raise UserFixableError(RECOMPUTE_LINE.replace("NAME", name))
    if keep:
        raise UserFixableError(KEEP_LINE)
    I, S = _items(), _status()
    root = Path(root).resolve()
    folder = root / ITEMS_DIR / name
    item = read_item(folder)
    _recover(folder)
    notebook = _item_notebook(folder, item)
    nb_rel = layout.rel_to_root(root, notebook)
    decl = parse.declaration(parse.read(notebook))
    if decl.problem:
        raise UserFixableError(f"{nb_rel}: {decl.problem}")
    image = _image_of(decl, item)
    if not image:
        raise UserFixableError(f"{nb_rel}: its makes list names no PNG under results/ (the item's image)")
    check = {"date": I.now(), "result": None, "pixels_differ": None, "pixels_total": None,
             "common": "re-run" if from_source else "on disk", **_versions(), "side_by_side": None}
    extra = {"steps": [], "warnings": []}

    was = json.dumps(item, sort_keys=True, default=str)

    def same_as_last():
        """Whether this check says what item.json already says: the item was verified, it is verified again,
        and nothing of the check but its date differs from the newest stored one. item.json is then left as
        it is, so that a check that found nothing new does not put what reads item.json out of date."""
        last = (item.get("checks") or [None])[-1]
        if check["result"] != "verified" or not isinstance(last, dict):
            return False
        rest = lambda c: {k: v for k, v in c.items() if k not in ("date", "choices")}     # noqa: E731
        return rest(last) == json.loads(json.dumps(rest(check), default=str)) and \
            json.dumps(dict(item, status="verified"), sort_keys=True, default=str) == was

    def done(result, **more):
        check.update(result=result, **more)
        if result != "stopped" and same_as_last():
            check["same_as"] = item["checks"][-1].get("date")
        elif result != "stopped":
            item["status"] = result
            item.setdefault("checks", []).append({k: v for k, v in check.items() if k != "choices"})
            write_item(folder, item)
        stale, why = out_of_date(root, name)
        return dict(check, name=name, folder=str(folder), out_of_date=stale, out_of_date_reason=why, **extra)

    if from_source:
        from cartoagent.notebook import runner
        ran = session.setdefault("ran", {}) if session is not None else {}
        for m in _makers(root, nb_rel, S.load(root)):
            if m not in ran:
                unit = layout.unit_of(root / m)
                ran[m] = run_item(root, root / m, timeout=timeout) if unit.kind == "items" else \
                    runner.run_clean(root / m, timeout=timeout)
            if not ran[m].get("ok"):
                r = ran[m]
                if r.get("exit_code") == 3:
                    return done("stopped", message=f"{m}: {r.get('message')}", choices=r.get("choices"))
                return done("failed", message=f"{m} did not run through: {r.get('message')}")
    found = S.evidence(root, nb_rel)
    if found:
        _refuse_not_ready(name, found)
    res = run_item(root, notebook, timeout=timeout)
    extra.update(steps=res.get("steps") or [], warnings=_step_warnings(res))
    if not res.get("ok"):
        where = f"cell {res['cell_index']}: " if res.get("cell_index") is not None else ""
        if res.get("exit_code") == 3:
            return done("stopped", message=where + str(res.get("message")), choices=res.get("choices"))
        return done("failed", message=where + str(res.get("message")))
    rb = _Rebuild(root, notebook)
    rebuilt, kept = rb.path(image), folder / image
    if rebuilt is None or not rebuilt.is_file():
        return done("failed", message=f"the notebook did not make {image}")
    if not kept.is_file():
        return done("unchecked", message=f"there is no kept image {image} yet; the rebuilt one is "
                                         f"{REBUILT}/{image[len(RESULTS) + 1:]}. On the user's word: "
                                         f"cartoagent figures accept {name}")
    changed = kept_changed(folder, item)
    if changed:               # never compared with an image nobody accepted; `made_from` stays as it was
        return done("kept-changed", message=changed)
    cmp = _compare(folder, name, kept, rebuilt)
    check.update(pixels_differ=cmp["pixels_differ"], pixels_total=cmp["pixels_total"],
                 side_by_side=cmp["side_by_side"])
    for k in ("fraction_differ", "message"):
        if k in cmp:
            check[k] = cmp[k]
    if cmp["identical"]:
        item["made_from"] = rb.made_from()        # the kept image is what this code and these inputs give
        return done("verified")
    return done("differs")


def accept(root, name):
    """`figures accept NAME` (only on the user's word): the files of the newest rebuild in cache/rebuilt/ are
    copied over results/ and become the kept image; item.json gets the new `image`, `files`, `made_from` and
    `record`, one more `accepted` entry and status 'verified'. Refused (exit 4) unless the rebuild came from a
    clean run of the notebook as it is now and from the inputs as they are now."""
    I = _items()
    root = Path(root).resolve()
    folder = root / ITEMS_DIR / name
    item = read_item(folder)
    _recover(folder)
    notebook = _item_notebook(folder, item)
    decl = parse.declaration(parse.read(notebook))
    image = None if decl.problem else _image_of(decl, item)
    rb = _Rebuild(root, notebook)
    problem = decl.problem or rb.problem or rb.changed_since()
    if not problem and (not image or rb.path(image) is None):
        problem = "the last clean run did not make the item's image"
    if problem:
        err = UserFixableError(f"{name}: not accepted ({problem}). rebuild first: cartoagent figures verify {name}")
        err.result = {"name": name, "problem": problem}
        raise err
    before = (item.get("image") or {}).get("pixel_sha256")
    copied = []
    for rel, (path, _, _) in sorted(rb.writes.items()):
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / path, folder / rel)
        copied.append(rel)
    item["image"] = _image_entry(folder, image)
    item["files"] = [{"path": f, "sha256": sha} for f, sha in _kept_files(folder, decl, image)]
    item["made_from"] = rb.made_from()
    item["record"] = _copy_record(rb, folder, image)
    item.setdefault("accepted", []).append({"date": I.now(), "by": "user",
                                            "pixel_sha256": item["image"]["pixel_sha256"], **_versions()})
    item["status"] = "verified"
    write_item(folder, item)
    layout.review_differences(root, name).unlink(missing_ok=True)
    shutil.rmtree(layout.review_image(root, name, "x").parent, ignore_errors=True)   # the copy the review page showed
    (folder / NBK.CACHE / f"{name}.differences.png").unlink(missing_ok=True)      # where it was before review/
    return {"name": name, "folder": str(folder), "status": "verified", "image": f"{ITEMS_DIR}/{name}/{image}",
            "copied": copied, "record": item["record"], "pixel_sha256": item["image"]["pixel_sha256"],
            "replaced": before, "changed": before != item["image"]["pixel_sha256"]}


# ================================================================ rename, remove, refresh

def _swap(value, old, new):
    """Every 'items/<old>/' in the texts of a JSON value replaced by 'items/<new>/'."""
    a, b = f"{ITEMS_DIR}/{old}/", f"{ITEMS_DIR}/{new}/"
    if isinstance(value, str):
        return value.replace(a, b)
    if isinstance(value, list):
        return [_swap(v, old, new) for v in value]
    if isinstance(value, dict):
        return {k: _swap(v, old, new) for k, v in value.items()}
    return value


def rename(root, old, new):
    """Rename a notebook item: its folder, its cache folder (<runbook>/cache/items/<name>, with the link to
    it), its notebook and run file (when they are named after the item), its files in review/, `name` in
    item.json and rebuild.sh. Result files keep their names, so no cell changes and the item stays as it was
    checked."""
    I = _items()
    I.check_name(new)
    root = Path(root).resolve()
    folder = root / ITEMS_DIR / old
    item = read_item(folder)
    dest = root / ITEMS_DIR / new
    if dest.exists():
        raise UserFixableError(f"display item '{new}' exists")
    link = layout.unit_cache_link(folder)
    cache_old = layout.cache_dir(folder, make=False) if link.is_symlink() or not link.exists() else None
    folder.rename(dest)
    if cache_old is not None:                  # the cache folder is outside the item: it gets the new name too
        cache_new = cache_old.with_name(new)
        if cache_old.is_dir():
            shutil.rmtree(cache_new, ignore_errors=True)      # what an item of that name left behind earlier
            cache_old.rename(cache_new)
        layout.cache_dir(dest)                 # the link now leads to the folder of the new name
    nb_old = dest / item["notebook"]
    nb_new = nb_old
    if nb_old.stem == old:
        nb_new = nb_old.with_name(new + nb_old.suffix)
        nb_old.rename(nb_new)
        run_old = runfile.path_of(nb_old)
        if run_old.is_file():
            run_old.rename(runfile.path_of(nb_new))
    obj = runfile.load(nb_new)
    if obj:
        obj = _swap(obj, old, new)
        obj["notebook"] = layout.rel_to_root(root, nb_new)
        runfile.save(nb_new, obj)
    for diff in (layout.review_differences(root, old), dest / NBK.CACHE / f"{old}.differences.png"):
        if diff.is_file():
            diff.rename(diff.with_name(f"{new}.differences.png"))
    waiting = layout.review_image(root, old, "x").parent
    if waiting.is_dir() and not waiting.with_name(new).exists():
        waiting.rename(waiting.with_name(new))
    item = _swap({k: v for k, v in item.items() if k != "folder"}, old, new)
    item["name"] = new
    item["notebook"] = nb_new.relative_to(dest).as_posix()
    for c in item.get("checks") or []:
        for where in (NBK.REVIEW, NBK.CACHE):
            if isinstance(c, dict) and c.get("side_by_side") == f"{where}/{old}.differences.png":
                c["side_by_side"] = f"{where}/{new}.differences.png"
    item.setdefault("renamed", []).append({"from": old, "date": I.now()})
    write_item(dest, item)
    return dict(item, folder=str(dest))


def remove(root, name):
    """Delete the Item folder, its notebook included, with its cache folder and its files in review/."""
    folder = Path(root).resolve() / ITEMS_DIR / name
    try:
        item = read_item(folder)
    except UserFixableError:
        item = {}
    _remove_folder(Path(root).resolve(), folder)
    return {"name": name, "removed": str(folder), "image_kept": None, "notebook_removed": item.get("notebook")}


def refresh(root, name):
    """Write rebuild.sh again, and read `image.file` and `files` again from the notebook's makes list (hashes
    already in item.json are kept: only `figures accept` changes what the kept files are)."""
    folder = Path(root).resolve() / ITEMS_DIR / name
    item = read_item(folder)
    _recover(folder)
    notebook = _item_notebook(folder, item)
    decl = parse.declaration(parse.read(notebook))
    if decl.problem:
        raise UserFixableError(f"{layout.rel_to_root(Path(root).resolve(), notebook)}: {decl.problem}")
    image = _image_of(decl, item)
    if image and (item.get("image") or {}).get("file") != image:
        item["image"] = {"file": image}
        item["status"] = "unchecked"
    known = {f.get("path"): f for f in item.get("files") or [] if isinstance(f, dict)}
    item["files"] = [known.get(f) or {"path": f} for f, _ in _kept_files(folder, decl, image)]
    write_item(folder, item)
    return dict(item, folder=str(folder))


# ================================================================ rows, warnings, collect

def list_items(root):
    """The readable notebook items of a Runbook, each with `folder`."""
    base = Path(root) / ITEMS_DIR
    out = []
    for d in sorted(base.iterdir()) if base.is_dir() else []:
        if is_v2(d):
            try:
                out.append(dict(read_item(d), folder=str(d)))
            except UserFixableError:
                continue
    return out


def status_row(root, item, numbers=None, stale=None):
    """One row of `figures items | status` for a notebook item: the keys of the earlier layout plus
    `out_of_date` and `out_of_date_reason`. stale: the result of `out_of_date_all`, to judge the Runbook once."""
    root = Path(root).resolve()
    last = (item.get("checks") or [None])[-1] or {}
    fig = item.get("figure")
    name = item["name"]
    image = (item.get("image") or {}).get("file")
    late, why = (stale if stale is not None else out_of_date_all(root)).get(name, (False, None))
    row = {"name": name, "figure": fig, "number": (numbers or {}).get(fig) if fig else None,
           "status": item.get("status", "unchecked"), "checked": str(last.get("date") or "")[:10] or None,
           "pixels_differ": last.get("pixels_differ"),
           "image": f"{ITEMS_DIR}/{name}/{image}" if image else None, "folder": f"{ITEMS_DIR}/{name}",
           "out_of_date": late, "out_of_date_reason": why}
    changed = kept_changed(root / ITEMS_DIR / name, item)
    if changed:                # judged from disk: whatever the last check said, the kept image is another one now
        row.update(status="kept-changed", kept_changed=changed)
    return row


def warnings(root):
    """One line for every notebook item that is out of date (verified or not)."""
    names = {i["name"] for i in list_items(root)}
    if not names:
        return []
    return [f"display item {name}: out of date ({why}); check it again with `cartoagent figures verify {name}`"
            for name, (late, why) in sorted(out_of_date_all(root).items()) if late and name in names]


def collect(root, out, flat=False):
    """Copy every notebook item's results/ into `out`/<item>/ (flat: into `out` itself, each file with the item
    name in front) and write `out`/items.tsv (name, figure, state, out of date, files). Local only."""
    root, out = Path(root).resolve(), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    stale = out_of_date_all(root)
    rows, total = [], 0
    for item in list_items(root):
        _recover(item["folder"])              # before anything is copied: no file of a stopped run is collected
    for item in list_items(root):
        name = item["name"]
        row = status_row(root, item, stale=stale)
        files = []
        for rel, p in _files_under(Path(item["folder"]) / RESULTS).items():
            dest = out / f"{name}.{rel.replace('/', '.')}" if flat else out / name / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, dest)
            files.append(dest.relative_to(out).as_posix())
        total += len(files)
        rows.append({"name": name, "figure": row["figure"], "status": row["status"],
                     "out_of_date": row["out_of_date"], "files": files})
    lines = ["name\tfigure\tstate\tout_of_date\tfiles"]
    lines += ["\t".join([r["name"], r["figure"] or "", r["status"], "yes" if r["out_of_date"] else "no",
                         ",".join(r["files"])]) for r in rows]
    (out / "items.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"out": str(out), "items": rows, "files": total}


def default_out_dir(root, old):
    """The default output folder of the figures manifest: `summary/results/figures` in the notebook layout, so
    that no command makes a top-level results/ again; `old` (results/figures) in the earlier layout, and while
    a Runbook that is being converted still has that folder."""
    root = Path(root)
    if layout.is_notebook_layout(root) and not (root / old).is_dir():
        return NOTEBOOK_OUT_DIR
    return old
