"""Where in a notebook a step is, as the notebook file is now. Standard library only; files are read, nothing
is run, and no status is worked out (so the cell helper and the page writers can call this cheaply).

A step is known by the file it makes, by the `step` block of its Record, or by its entry in the run file. Each
lookup gives one dict, a "place":

    {"notebook": "common/05-flows-dotplots/notebooks/05-flows-dotplots.ipynb",    relative to the Runbook
     "key": "3aaf57009327:0",            the key of the run-file entry, or None
     "command": "cartoagent plot dotplot",                 from the run file, or None when it has no such entry
     "cell": 7,                          the number `notebook show` prints and `--cells` takes (it starts at 0),
                                         or None when no cell of the file has the step's code any more
     "cell_id": "c7",
     "heading": "Marker genes by label", the nearest heading in a note above the cell, as typed (it may hold
                                         Markdown such as `code`); None when there is none. The title of the
                                         notebook is not counted as a heading above a cell.
     "edited_since": false,              true: the cell was edited after this step ran, so it cannot be told
                                         which cell it is ("cell" is then None, "heading", "sets", "uses" empty)
     "context_changed": false,           true: the cell is found, but a value or free cell above it was edited
                                         after this step ran
     "sets": ["GENES_INF"],              names the cell itself gives a value (not loop names, not `r = nb.step`)
     "uses": [{"name": "D", "cell": 2}, {"name": "PB", "cell": 2}, {"name": "MK", "cell": 2}],
                                         names the cell uses that an earlier cell sets, in the order of first
                                         use, each with the last cell above that sets it. The helper (`nb`) and
                                         imported names are left out.
     "reads": [{"path": "common/03-region-tables/results/pb/x.tsv", "unit": "common/03-region-tables"}],
                                         files the step read that are not in the notebook's own unit folder
                                         (from `reads` of the run-file entry); unit is None for a file that is
                                         in no unit, such as names/...
     "reads_outside": 0,                 how many files it read from outside the Runbook (their paths are
                                         machine paths, so they are counted and not listed)
     "made": ["common/05-flows-dotplots/results/infiltrate.dotplot.png", ...],
                                         the files the step wrote, without its Records
     "records": ["common/05-flows-dotplots/results/infiltrate.dotplot.plot.provenance.json"],
     "problem": None}                    one line when the notebook file cannot be read; "cell" is then None
                                         and "edited_since" false

    of_file(root, path)                  the place of the step that made a file (path relative to the Runbook,
                                         or absolute), with "file": the path; None when no run file names it.
                                         When several entries wrote the file, the last one whose cell is still
                                         in the notebook is taken.
    of_step(root, step, notebook=None)   the place of a Record's `step` block ({notebook, key, cell_sha256,
                                         ...}) or of a run-file entry (then say which notebook)
    of_record(root, record)              the same from the path of a Record; None when it holds no step
    book(root, notebook)                 a Book: one notebook read once, for many lookups
        .title                           the first heading of the first note, or None
        .of_file(path), .of_step(step)   as above
        .cells()                         one dict per cell: index, id, kind, heading, sets, uses (both as in a
                                         place), used_by (cell numbers below that use a name this cell sets,
                                         loop names included), steps (the run-file
                                         entries of this cell: key, command, made, records) and made
        .edited_since()                  the run-file entries that belong to no cell of the file as it is now
                                         (key, command, made, records)
    title(notebook)                      the title of a notebook file (path or parsed notebook), or None

Headings are lines starting with one to six `#` in a Markdown cell, outside a fenced block; a heading written
by underlining a line is not read.
"""

import ast
import json
import posixpath
import re
from pathlib import Path

from . import hashing, layout
from . import RUN_SUFFIX

RECORD_SUFFIX = ".provenance.json"
_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
_PLAIN_ASSIGN = (ast.Assign, ast.AnnAssign, ast.AugAssign)


# ------------------------------------------------------------------------------------------------ headings

def headings(source):
    """[(level, text)] of the headings of one Markdown cell, in order."""
    out, fence = [], None
    for line in hashing.source_text(source).splitlines():
        m = _FENCE.match(line)
        if m:
            mark = m.group(1)[0]
            if fence is None:
                fence = mark
            elif fence == mark:
                fence = None
            continue
        if fence is None:
            h = _HEADING.match(line)
            if h and h.group(2).strip("# \t"):
                out.append((len(h.group(1)), h.group(2).strip()))
    return out


def _load_notebook(nb):
    if isinstance(nb, dict):
        return nb
    try:
        obj = json.loads(Path(nb).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(obj, dict) or not isinstance(obj.get("cells"), list) \
            or not all(isinstance(c, dict) for c in obj["cells"]):
        return None
    return obj


def _first_note(nb):
    """(index of the first Markdown cell, its headings) or (None, [])."""
    for i, cell in enumerate(nb.get("cells") or []):
        if isinstance(cell, dict) and cell.get("cell_type") == "markdown":
            return i, headings(cell)
    return None, []


def title(notebook):
    """The title of a notebook: the first heading of its first note (Markdown cell). None when the notebook has
    no note, its first note has no heading, or the file cannot be read."""
    nb = _load_notebook(notebook)
    if nb is None:
        return None
    _, heads = _first_note(nb)
    return heads[0][1] if heads else None


# ------------------------------------------------------------------------------------------------ names

class _Names:
    """The names of one top-level statement: used (with their place in the text), set at the level of the cell,
    set only inside (a function's own names, the names of a comprehension), imported, and loop names."""

    def __init__(self, stmt):
        self.loads, self.stores, self.inner, self.imported, self.loop = [], set(), set(), set(), set()
        if isinstance(stmt, (ast.For, ast.AsyncFor)):
            self.loop.update(n.id for n in ast.walk(stmt.target) if isinstance(n, ast.Name))
        self._visit(stmt, False)

    def _bind(self, name, inner):
        (self.inner if inner else self.stores).add(name)

    def _visit(self, node, inner):
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Load):
                self.loads.append((node.lineno, node.col_offset, node.id))
            else:
                self._bind(node.id, inner)
            return
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            self.imported.update((a.asname or a.name).split(".")[0] for a in node.names)
            return
        if isinstance(node, _SCOPES):
            self._bind(node.name, inner)
            for part in getattr(node, "decorator_list", []) + getattr(node, "bases", []):
                self._visit(part, inner)
            if not isinstance(node, ast.ClassDef):
                self._arguments(node.args, inner)
            for part in node.body:
                self._visit(part, True)
            return
        if isinstance(node, ast.Lambda):
            self._arguments(node.args, inner)
            self._visit(node.body, True)
            return
        if isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
            self.loads.append((node.target.lineno, node.target.col_offset, node.target.id))
        if isinstance(node, ast.ExceptHandler) and node.name:
            self._bind(node.name, inner)
        deeper = inner or isinstance(node, _COMPREHENSIONS)
        for child in ast.iter_child_nodes(node):
            self._visit(child, deeper)

    def _arguments(self, args, inner):
        for a in args.posonlyargs + args.args + args.kwonlyargs + [args.vararg, args.kwarg]:
            if a is not None:
                self.inner.add(a.arg)
        for d in args.defaults + [d for d in args.kw_defaults if d is not None]:
            self._visit(d, inner)


def _cell_names(tree, nb_name):
    """(sets, own, uses, imported) of one cell. sets: every name the cell leaves set (not imports). own: the
    names it gives a value in a plain assignment, in order, without results of helper calls. uses: names used
    before the cell itself sets them, in the order of first use. imported: names it imports."""
    sets, own, uses, imported, here = [], [], [], set(), set()
    for stmt in tree.body:
        n = _Names(stmt)
        plain = isinstance(stmt, _PLAIN_ASSIGN)
        local = n.inner if plain else (n.inner | n.stores | n.loop)
        for _, _, name in sorted(n.loads):
            if name not in here and name not in local and name not in n.imported and name not in uses:
                uses.append(name)
        imported |= n.imported
        helper = plain and not isinstance(stmt, ast.AugAssign) and stmt.value is not None \
            and hashing._method_call(stmt.value, (nb_name,), hashing.HELPER_CALLS)
        for name in sorted(n.stores | n.loop):
            here.add(name)
            if name not in sets:
                sets.append(name)
        if plain and not helper:
            targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
            for t in targets:
                for name in hashing._target_names(t):
                    if name not in own:
                        own.append(name)
    return sets, own, uses, imported


# ------------------------------------------------------------------------------------------------ one notebook

def _clean_path(root, path):
    """A path as text relative to the Runbook, with `/` and no `.` or `..` parts; a path outside it stays
    absolute."""
    text = str(path).replace("\\", "/")
    if text.startswith("/") or (len(text) > 1 and text[1] == ":"):
        return layout.rel_to_root(root, text)
    return posixpath.normpath(text)


def _unit_rel(path):
    """The unit a Runbook-relative path is in ('common/<group>', 'items/<name>', 'summary'), or None."""
    parts = path.split("/")
    if parts[0] in ("common", "items") and len(parts) > 2:
        return "/".join(parts[:2])
    if parts[0] == "summary" and len(parts) > 1:
        return "summary"
    return None


def _written(entry):
    return [w.get("path") for w in entry.get("writes") or [] if isinstance(w, dict) and w.get("path")]


def _load_runfile(notebook):
    p = Path(notebook)
    try:
        obj = json.loads(p.with_name(p.stem + RUN_SUFFIX).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return obj if isinstance(obj, dict) else None


class Book:
    """One notebook as it is now, read once: its cells, headings, names and run file."""

    def __init__(self, root, notebook, runfile=...):
        self.root = Path(root)
        p = Path(notebook)
        self.path = p if p.is_absolute() else self.root / p
        self.rel = layout.rel_to_root(self.root, self.path)
        self.unit = _unit_rel(self.rel)
        self.nb = _load_notebook(self.path)
        self.problem = None if self.nb is not None else "the notebook file is missing or cannot be read"
        self.runfile = _load_runfile(self.path) if runfile is ... else runfile
        self.steps = [s for s in (self.runfile or {}).get("steps") or [] if isinstance(s, dict)]
        self.rows, self.title = [], None
        if self.nb is not None:
            try:
                self.rows = hashing.cells(self.nb)
            except (AttributeError, TypeError, ValueError, RecursionError):
                self.nb, self.problem = None, "the notebook file is missing or cannot be read"
        if self.nb is not None:
            self._read_notes()
            self._read_names()

    # -- reading

    def _read_notes(self):
        first, heads = _first_note(self.nb)
        self.title = heads[0][1] if heads else None
        current = None
        for row in self.rows:
            if row["type"] == "markdown":
                found = headings(row["source"])
                if row["index"] == first:
                    found = found[1:]                       # the title is not a heading above a cell
                if found:
                    current = found[-1][1]
            row["heading"] = current

    def _read_names(self):
        self.nb_name = "nb"
        last, declared = {}, False                          # name -> the last cell that set it (None: imported)
        for row in self.rows:
            row.update(sets=[], own=[], uses=[], used_by=[])
            if "cell_sha256" not in row:
                continue
            src = hashing.normalize(row["source"])
            if not declared:
                declared = True
                self.nb_name = hashing.declared_name(src) or self.nb_name
                tree = hashing.declaration_tree(src)
            else:
                tree = hashing._tree(src)
            if tree is None:
                continue
            sets, own, uses, imported = _cell_names(tree, self.nb_name)
            for name in uses:
                at = last.get(name)
                if at is not None and name != self.nb_name:
                    row["uses"].append({"name": name, "cell": at})
                    if row["index"] not in self.rows[at]["used_by"]:
                        self.rows[at]["used_by"].append(row["index"])
            row["sets"] = [n for n in sets if n != self.nb_name]
            row["own"] = [n for n in own if n != self.nb_name]
            for name in imported:
                last[name] = None
            for name in sets:
                last[name] = row["index"]

    # -- matching

    def _row_of(self, entry):
        """The cell a step entry belongs to now, or None."""
        sha, key = entry.get("cell_sha256"), entry.get("key")
        if isinstance(sha, str) and sha:
            rows = [r for r in self.rows if r.get("cell_sha256") == sha]
        elif isinstance(key, str) and ":" in key and key.split(":")[0]:
            rows = [r for r in self.rows if r.get("cell_sha256", "").startswith(key.split(":")[0])]
        else:
            rows = []
        same = [r for r in rows if r.get("context_sha256") == entry.get("context_sha256")]
        return (same or rows or [None])[0]

    def _entry_of(self, step):
        """The run-file entry with the key of a Record's step block, else the block itself."""
        if "writes" in step or "context_sha256" in step:
            return step
        key = step.get("key")
        found = next((s for s in self.steps if key and s.get("key") == key), None)
        return found if found is not None else step

    def _files(self, entry):
        written = _written(entry)
        made = [p for p in written if not p.endswith(RECORD_SUFFIX)]
        return made, [p for p in written if p.endswith(RECORD_SUFFIX)]

    def _place(self, entry):
        row = None if self.nb is None else self._row_of(entry)
        made, records = self._files(entry)
        reads, outside = [], 0
        for f in entry.get("reads") or []:
            path = f.get("path") if isinstance(f, dict) else None
            if not isinstance(path, str) or not path:
                continue
            if path.startswith("/") or (len(path) > 1 and path[1] == ":"):
                outside += 1
                continue
            unit = _unit_rel(path)
            if unit is None or unit != self.unit:
                if not any(r["path"] == path for r in reads):
                    reads.append({"path": path, "unit": unit})
        told = bool(entry.get("cell_sha256") or entry.get("key"))
        context = entry.get("context_sha256")
        return {
            "notebook": self.rel,
            "key": entry.get("key"),
            "command": entry.get("command"),
            "cell": row["index"] if row else None,
            "cell_id": row["id"] if row else None,
            "heading": row["heading"] if row else None,
            "edited_since": self.nb is not None and row is None and told,
            "context_changed": bool(row and context and row.get("context_sha256") != context),
            "sets": list(row["own"]) if row else [],
            "uses": [dict(u) for u in row["uses"]] if row else [],
            "reads": reads,
            "reads_outside": outside,
            "made": made,
            "records": records,
            "problem": self.problem,
        }

    # -- lookups

    def of_step(self, step):
        """The place of a Record's `step` block or of a run-file entry of this notebook."""
        return self._place(self._entry_of(step if isinstance(step, dict) else {}))

    def of_file(self, path):
        """The place of the step of this notebook that made a file, or None when its run file does not name
        the file."""
        path = _clean_path(self.root, path)
        entries = [s for s in self.steps if path in _written(s)]
        if not entries:
            return None
        current = [s for s in entries if self.nb is not None and self._row_of(s) is not None]
        place = self._place((current or entries)[-1])
        place["file"] = path
        return place

    def cells(self):
        """One dict per cell of the notebook, in order: index, id, kind, heading, sets, uses, used_by, steps
        (the run-file entries of the cell: key, command, made, records) and made (every file the cell makes)."""
        by_cell = {}
        for s in self.steps:
            row = self._row_of(s)
            if row is not None:
                by_cell.setdefault(row["index"], []).append(s)
        out = []
        for row in self.rows:
            steps, made = [], []
            for s in by_cell.get(row["index"], []):
                files, records = self._files(s)
                steps.append({"key": s.get("key"), "command": s.get("command"), "made": files,
                              "records": records})
                made += [f for f in files if f not in made]
            out.append({"index": row["index"], "id": row["id"], "kind": row["kind"], "heading": row["heading"],
                        "sets": list(row["own"]), "uses": [dict(u) for u in row["uses"]],
                        "used_by": sorted(row["used_by"]), "steps": steps, "made": made})
        return out

    def edited_since(self):
        """The run-file entries that belong to no cell of the notebook as it is now: [{key, command, made,
        records}]. Empty when the notebook cannot be read."""
        out = []
        if self.nb is None:
            return out
        for s in self.steps:
            if self._row_of(s) is None:
                files, records = self._files(s)
                out.append({"key": s.get("key"), "command": s.get("command"), "made": files, "records": records})
        return out


def book(root, notebook):
    """A Book for one notebook (a path relative to the Runbook, or absolute)."""
    return Book(root, notebook)


# ------------------------------------------------------------------------------------------------ lookups

def of_step(root, step, notebook=None):
    """The place of a step, from the `step` block of a Record ({notebook, key, cell_sha256, ...}) or from a
    run-file entry (then `notebook` says which notebook: a path relative to the Runbook, or absolute). None
    when no notebook is named."""
    step = step if isinstance(step, dict) else {}
    notebook = notebook or step.get("notebook")
    if not notebook:
        return None
    return Book(root, notebook).of_step(step)


def of_record(root, record):
    """The place of the step that wrote a Record (its path relative to the Runbook, or absolute). None when the
    Record cannot be read or was not written by a step of a notebook."""
    p = Path(record)
    try:
        obj = json.loads((p if p.is_absolute() else Path(root) / p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    step = obj.get("step") if isinstance(obj, dict) else None
    return of_step(root, step) if isinstance(step, dict) else None


def of_file(root, path):
    """The place of the step that made a file (path relative to the Runbook, or absolute), with "file": the
    path relative to the Runbook. The notebooks of the file's own unit are asked first, then every other
    notebook of the Runbook. None when no run file names the file."""
    root = Path(root)
    path = _clean_path(root, path)
    unit = _unit_rel(path)
    first = layout.unit_notebooks(root / unit) if unit else []
    seen = set()
    for group in (first, None):
        for nb in (layout.notebooks(root) if group is None else group):
            if nb in seen:
                continue
            seen.add(nb)
            runfile = _load_runfile(nb)
            if runfile is None or not any(path in _written(s) for s in runfile.get("steps") or []
                                          if isinstance(s, dict)):
                continue
            place = Book(root, nb, runfile=runfile).of_file(path)
            if place is not None:
                return place
    return None
