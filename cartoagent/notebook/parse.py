"""Reading a notebook file without running it (ADR 0011, 0013): the needs / makes list of its first code cell,
its cells and their kinds, and its Free cell code. Standard library only; the file is read as plain JSON.

The needs / makes list is the call `nb = notebook(needs=[...], makes=[...], embed_images=False)` in the first
code cell that has any source. Only that call is read, with `ast.literal_eval`, so each value must be written
out in the cell (a list of plain texts, True or False); a name, a sum or a call in its place cannot be read.
The call must be a statement of the cell itself (not inside a function or an `if`) and its result must be
assigned to one name, the same rule as `hashing.declared_name`, because the cells below are read with that
name. Lines starting with `%` or `!` in the first cell are passed over (`hashing.declaration_tree`).
Other calls in the cell, also ones named `notebook` that are not assigned at the top of the cell, are not read.
When the list cannot be read, `Declaration.problem` says why in one line and the lists are empty: `notebook
status` then reports the notebook under "fails to run" and `notebook run` exits 4.

    read(path)             the .ipynb as a dict
    declaration(nb)        Declaration(needs, makes, embed_images, name, var, problem)
    entry_problems(decl)   entries that break the form (a makes entry outside results/, an absolute path, ...)
    cells(nb), classify(...), code_sha256(nb)      the functions of `hashing`, under these names
    free_cells(nb)         [{index, id, first_line}] of the cells that are Free cell code

Every function that takes `nb` accepts the parsed notebook (a dict) or the path of an `.ipynb` file. All names
are drafts.
"""

import ast
import json
from dataclasses import dataclass, field
from pathlib import Path

from . import hashing
from .hashing import cells, classify, code_sha256          # noqa: F401  (offered under these names)
from .layout import DATASET_PREFIX, has_wildcard, is_dataset

ARGUMENTS = ("needs", "makes", "embed_images", "name")      # of notebook(...), in the order of its signature


@dataclass
class Declaration:
    needs: list = field(default_factory=list)      # as typed: paths relative to the unit folder, 'dataset:<Alias>'
    makes: list = field(default_factory=list)      # as typed: paths under results/
    embed_images: bool = False
    name: str = None                               # notebook(name='x.ipynb'), when given
    var: str = "nb"                                # the name the helper object is assigned to
    problem: str = None                            # one line when the lists cannot be read; else None
    index: int = None                              # position of the declaration cell in the notebook

    @property
    def ok(self):
        return self.problem is None

    @property
    def datasets(self):
        """The Aliases of the 'dataset:<Alias>' entries of needs, in order."""
        return [e[len(DATASET_PREFIX):] for e in self.needs if is_dataset(e)]

    @property
    def files(self):
        """The needs entries that are paths (or path patterns), in order."""
        return [e for e in self.needs if not is_dataset(e)]


def read(path):
    """The notebook file as a dict (plain JSON). Raises ValueError with one line when it is not a notebook."""
    try:
        nb = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as e:
        raise ValueError(f"{path}: cannot be read ({e})") from e
    except json.JSONDecodeError as e:
        raise ValueError(f"{path}: not a notebook file (not JSON: {e.msg}, line {e.lineno})") from e
    return _checked(nb, path)


def _checked(nb, where="the notebook"):
    if not isinstance(nb, dict) or not isinstance(nb.get("cells"), list):
        raise ValueError(f"{where}: not a notebook file (it has no list of cells)")
    if not all(isinstance(c, dict) for c in nb["cells"]):
        raise ValueError(f"{where}: not a notebook file (a cell is not an object)")
    for c in nb["cells"]:
        src = c.get("source") or ""
        if not isinstance(src, str) and not (isinstance(src, list) and all(isinstance(ln, str) for ln in src)):
            raise ValueError(f"{where}: not a notebook file (the source of a cell is not text)")
    return nb


def _load(nb):
    return _checked(nb) if isinstance(nb, dict) else read(nb)


def _is_notebook_call(node):
    if not isinstance(node, ast.Call):
        return False
    f = node.func
    return (isinstance(f, ast.Name) and f.id == "notebook") or (isinstance(f, ast.Attribute) and f.attr == "notebook")


def _text_list(label, node):
    """(list, None) for a written-out list or tuple of plain texts, else (None, problem)."""
    try:
        value = ast.literal_eval(node)
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        return None, (f"the {label} list of the first code cell cannot be read without running it: "
                      "write it out as a list of plain texts in quotes")
    if not isinstance(value, (list, tuple)):
        return None, f"{label} in the first code cell is not a list"
    for v in value:
        if not isinstance(v, str):
            return None, f"the {label} list of the first code cell has an entry that is not plain text: {v!r}"
        if not v.strip():
            return None, f"the {label} list of the first code cell has an empty entry"
    seen, out = set(), []
    for v in value:                                 # an entry typed twice counts once
        if v not in seen:
            seen.add(v)
            out.append(v)
    return out, None


def declaration(nb):
    """The needs / makes list of a notebook, read from its first code cell without running anything."""
    try:
        nb = _load(nb)
    except ValueError as e:
        return Declaration(problem=str(e))
    first = next(iter(hashing.code_cells(nb)), None)
    if first is None:
        return Declaration(problem="the notebook has no code cell, so it has no needs / makes list")
    index, src = first
    decl = Declaration(index=index)
    tree = hashing.declaration_tree(src)            # lines starting with % or ! are passed over
    if tree is None:
        decl.problem = ("the first code cell is not plain Python (unfinished code), so its needs / makes list "
                        "cannot be read")
        return decl
    # Only statements of the cell itself count; the usable form is one name assigned the call (the rule of
    # hashing.declared_name, which gives the cells below the helper's name).
    assigned = [n for n in tree.body if isinstance(n, ast.Assign) and len(n.targets) == 1
                and isinstance(n.targets[0], ast.Name) and _is_notebook_call(n.value)]
    if not assigned:
        loose = any(_is_notebook_call(v) for n in tree.body if isinstance(n, (ast.Assign, ast.AnnAssign, ast.Expr))
                    for v in ast.walk(n))
        decl.var = None
        decl.problem = ("the first code cell must hold nb = notebook(needs=[...], makes=[...]), assigned to one name"
                        if loose else
                        "the first code cell has no needs / makes list: it must hold "
                        "nb = notebook(needs=[...], makes=[...])")
        return decl
    if len(assigned) > 1:
        decl.problem = "the first code cell calls notebook(...) more than once"
        return decl
    call = assigned[0].value
    decl.var = assigned[0].targets[0].id
    given = {}
    if len(call.args) > len(ARGUMENTS) or any(isinstance(a, ast.Starred) for a in call.args):
        decl.problem = "notebook(...) in the first code cell has arguments that cannot be read without running it"
        return decl
    for key, node in zip(ARGUMENTS, call.args):
        given[key] = node
    for kw in call.keywords:
        if kw.arg is None:
            decl.problem = "notebook(...) in the first code cell uses **, which cannot be read without running it"
            return decl
        if kw.arg in given:
            decl.problem = f"notebook(...) in the first code cell gives {kw.arg} twice"
            return decl
        given[kw.arg] = kw.value
    for label in ("needs", "makes"):
        if label in given:
            value, problem = _text_list(label, given[label])
            if problem:
                decl.problem = problem
                return decl
            setattr(decl, label, value)
    for label, kinds, what in (("embed_images", (bool,), "True or False"), ("name", (str, type(None)), "a text")):
        if label in given:
            try:
                value = ast.literal_eval(given[label])
            except (ValueError, SyntaxError, TypeError):
                value = ...
            if not isinstance(value, kinds):
                decl.problem = f"{label} in the first code cell must be written out as {what}"
                return decl
            setattr(decl, label, value)
    return decl


def entry_problems(decl):
    """What is wrong with the entries of a readable list, as a list of lines (empty when all have the agreed
    form). The form: a needs entry is 'dataset:<Alias>' or a path relative to the unit folder; a makes entry
    is a path under results/ of the notebook's own unit; `*` and `?` stand inside one path part ('**' is not
    used); no path is absolute."""
    out = []
    for label, entries in (("needs", decl.needs), ("makes", decl.makes)):
        for e in entries:
            if is_dataset(e):
                if label == "makes":
                    out.append(f"makes: '{e}' is a Dataset, not a file this notebook writes")
                elif not e[len(DATASET_PREFIX):].strip():
                    out.append("needs: 'dataset:' has no Alias after it")
                continue
            if e.startswith("/") or e.startswith("~") or (len(e) > 1 and e[1] == ":"):
                out.append(f"{label}: '{e}' is an absolute path; write it relative to the unit folder")
            elif "\\" in e:
                out.append(f"{label}: '{e}' has a backslash; write paths with /")
            elif "**" in e:
                out.append(f"{label}: '{e}' uses **; a wildcard stands inside one path part only")
            elif label == "makes" and (not e.startswith("results/") or ".." in e.split("/")
                                       or e.rstrip("/") == "results" or e.endswith("/")):
                out.append(f"makes: '{e}' is not a file under results/ of this notebook's own folder")
            elif label == "needs" and has_wildcard(e) and e.endswith("/"):
                out.append(f"needs: '{e}' ends with /; name the files, for example '{e}*'")
    return out


def free_cells(nb):
    """The cells that are Free cell code: [{index, id, first_line}] (first_line: the first line that is not
    empty)."""
    out = []
    for row in cells(_load(nb)):
        if row["kind"] == "free":
            first = next((ln.strip() for ln in row["source"].splitlines() if ln.strip()), "")
            out.append({"index": row["index"], "id": row["id"], "first_line": first})
    return out
