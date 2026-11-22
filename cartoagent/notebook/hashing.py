"""Hashes of notebook code and the kind of each cell (ADR 0011, 0013). Standard library only.

A notebook is read as plain JSON (`read`); nothing here runs a cell or imports nbformat. Every function that
takes `nb` accepts the parsed notebook (a dict) or the path of an `.ipynb` file.

Normalising (one rule for every hash): the cell source as one text, each line without its trailing spaces and
tabs, trailing blank lines removed, lines joined by "\\n". Text cells (Markdown, raw), outputs, execution counts
and metadata are never hashed, so editing only text is not a change.

    cell_sha256(source)          the hash of one code cell
    code_sha256(nb)              the hash of all non-empty code cells in order (joined by "\\n# ---\\n")
    context_sha256(nb, index)    the hash of the cells above cell `index` that it may depend on: the declaration
                                 cell and every constants or free cell above it, in order. Of a step cell
                                 above it only the lines that set a name are part of it (`carried`): a constant,
                                 `x = viewer.describe(...)`, an import. Its helper calls are left out, so adding or
                                 editing a step cell that sets no name changes nothing here. A name set inside
                                 a loop, and the result of a helper call (`r = nb.step(...)`), are not carried:
                                 use them only in their own cell.
    step_key(cell_sha256, n)     the key of the n-th helper call of a cell in the run file: "<12 hex>:<n>"
    cells(nb)                    one dict per cell: index, id, type, kind, source and, for a non-empty code cell,
                                 cell_sha256 and context_sha256; for a step cell also `records`: true when the
                                 cell calls step, script, run_args or draw, or one of the cell forms of the
                                 Report notebook (REPORT_CALLS: number, figure, sankey, data_table, judgement,
                                 claim, lead); it gets run-file entries. False when it only shows something
                                 (show, table, viewer.show_map) or sets names
    is_current(nb, entry)        whether a run-file step entry still belongs to a cell of the file as it is now

Cell kinds (`classify`, found from the syntax tree, nothing is run):

    declaration   the first non-empty code cell (it holds `nb = notebook(needs=[...], makes=[...])`, a
                  top-level `<name> = notebook(...)`; lines starting with `%` or `!` in it are passed over)
    constants     only assignments of constants: text, numbers, lists, tuples, sets and dicts of them, names,
                  f-strings and `+` of those (a cell with only comments counts as constants)
    step          only these statements: a call of nb.step / nb.script / nb.run_args / nb.draw / nb.show /
                  nb.table or of a cell form of the Report notebook (nb.number, nb.figure, nb.sankey,
                  nb.data_table, nb.judgement, nb.claim, nb.lead), alone or assigned to a name (`nb` is the name
                  the declaration assigned); an assignment
                  of a constant; an import of a cartoagent module; `x = viewer.describe(...)` or
                  `x = viewer.load(...)` with constant arguments and `viewer.show_map(x)` (the map cell; it makes
                  no file), where the viewer is named in one of these ways: `from cartoagent import viewer [as v]`,
                  `import cartoagent.viewer [as v]` (then `cartoagent.viewer.describe(...)`), or
                  `from cartoagent.viewer import describe, load, show_map [as ...]`; and at most one
                  `for` loop over a written-out list, or over a name assigned to one, whose body has only the
                  forms before it
    free          anything else (another import, pandas code, a function definition, `!` or `%` lines, a cell
                  that is not valid Python): Free cell code
    text, empty   a Markdown or raw cell; a code cell with no source
"""

import ast
import hashlib
import json
from pathlib import Path

SEPARATOR = "\n# ---\n"
# the cell forms of the Report notebook (cartoagent.nb): each reads files and writes one run-file entry, no Record
REPORT_CALLS = ("number", "figure", "sankey", "data_table", "judgement", "claim", "lead")
# methods of the Notebook helper object
HELPER_CALLS = ("step", "script", "run_args", "draw", "show", "table") + REPORT_CALLS
# the helper calls that write run-file entries
RECORDING_CALLS = ("step", "script", "run_args", "draw") + REPORT_CALLS
VIEWER_MAKERS = ("describe", "load")   # viewer.describe(...), viewer.load(...): give a view description
VIEWER_SHOW = "show_map"               # viewer.show_map(desc): the map; makes no file
CONTEXT_KINDS = ("declaration", "constants", "free")   # the kinds that are part of the context of cells below
CODE_KINDS = ("declaration", "constants", "step", "free")
KEY_CHARS = 12


def read(path):
    """The notebook file as a dict (plain JSON)."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _nb(nb):
    return nb if isinstance(nb, dict) else read(nb)


def source_text(cell_or_source):
    """The source of a cell (or a source given as text or as a list of lines) as one text, as stored."""
    src = cell_or_source.get("source", "") if isinstance(cell_or_source, dict) else cell_or_source
    if isinstance(src, (list, tuple)):
        src = "".join(src)
    return src or ""


def normalize(source):
    """The source with trailing spaces and tabs removed from each line and trailing blank lines removed."""
    lines = [ln.rstrip() for ln in source_text(source).splitlines()]
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines)


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def cell_sha256(source):
    """sha256 of one code cell's normalised source."""
    return _sha(normalize(source))


def code_cells(nb):
    """[(index, normalised source)] of the non-empty code cells, in file order. index counts all cells."""
    out = []
    for i, cell in enumerate(_nb(nb).get("cells") or []):
        if isinstance(cell, dict) and cell.get("cell_type") == "code":     # a cell that is not an object: skipped
            src = normalize(cell)
            if src.strip():
                out.append((i, src))
    return out


def code_sha256(nb):
    """The code hash of a notebook: all non-empty code cells, in order."""
    return _sha(SEPARATOR.join(src for _, src in code_cells(nb)))


def step_key(cell_sha, n):
    """Run-file key of the n-th helper call (0, 1, ...) made while the cell with this hash runs."""
    return f"{cell_sha[:KEY_CHARS]}:{int(n)}"


def log_name(key):
    """File name of a step's log in the unit's cache/logs/: '3f9a12c4d0e1:0' -> '3f9a12c4d0e1-0.log'."""
    return key.replace(":", "-") + ".log"


# ------------------------------------------------------------------------------------------------ cell kinds

def _tree(source):
    try:
        return ast.parse(normalize(source))
    except (SyntaxError, ValueError):      # `!` and `%` lines, unfinished code
        return None


def _is_magic(line):
    return line.lstrip().startswith(("%", "!"))


def declaration_tree(source):
    """The syntax tree of the declaration cell, or None when it is not Python. Lines starting with `%` or `!`
    are passed over (read as empty lines) when the cell is not Python with them; this is done for the
    declaration cell only, any other cell with such a line is Free cell code."""
    tree = _tree(source)
    if tree is not None:
        return tree
    lines = normalize(source).split("\n")
    if not any(_is_magic(ln) for ln in lines):
        return None
    return _tree("\n".join("" if _is_magic(ln) else ln for ln in lines))


def declared_name(source):
    """The name the declaration cell assigns the helper object to (`nb = notebook(...)` -> 'nb'), or None when
    the cell has no such assignment. Lines starting with `%` or `!` are passed over (`declaration_tree`)."""
    tree = declaration_tree(source)
    if tree is None:
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) \
                and isinstance(node.value, ast.Call):
            f = node.value.func
            if (isinstance(f, ast.Name) and f.id == "notebook") or \
                    (isinstance(f, ast.Attribute) and f.attr == "notebook"):
                return node.targets[0].id
    return None


def _const(node):
    """A constant expression: text, a number, a name, a list / tuple / set / dict of these, an f-string of
    these, `+` of these, or a signed number. No call, attribute or subscript."""
    if isinstance(node, (ast.Constant, ast.Name)):
        return True
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return all(_const(e) for e in node.elts)
    if isinstance(node, ast.Dict):
        return all(k is not None and _const(k) for k in node.keys) and all(_const(v) for v in node.values)
    if isinstance(node, ast.JoinedStr):
        return all(isinstance(v, ast.Constant) or
                   (isinstance(v, ast.FormattedValue) and _const(v.value) and
                    (v.format_spec is None or _const(v.format_spec))) for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _const(node.left) and _const(node.right)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        return _const(node.operand)
    return False


def _literal_list(node):
    return isinstance(node, (ast.List, ast.Tuple)) and _const(node)


def _plain_target(node):
    if isinstance(node, ast.Name):
        return True
    return isinstance(node, (ast.Tuple, ast.List)) and all(isinstance(e, ast.Name) for e in node.elts)


def _target_names(node):
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, (ast.Tuple, ast.List)):
        return [n for e in node.elts for n in _target_names(e)]
    return []


def _const_assign(node):
    if isinstance(node, ast.Assign):
        return all(_plain_target(t) for t in node.targets) and _const(node.value)
    if isinstance(node, ast.AnnAssign):
        return isinstance(node.target, ast.Name) and node.value is not None and _const(node.value)
    return isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)     # a bare text (a note)


def _dotted(node):
    """'a' for a name, 'a.b' for an attribute of names, else None."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return base + "." + node.attr if base else None
    return None


def _method_call(node, owners, methods):
    """A call `<owner>.<method>(...)`, or `<name>(...)` when owners has the pair (name, method): a function
    imported from the viewer module under that name."""
    if not isinstance(node, ast.Call):
        return False
    f = node.func
    if isinstance(f, ast.Attribute):
        return f.attr in methods and _dotted(f.value) in owners
    return isinstance(f, ast.Name) and any((f.id, m) in owners for m in methods)


def _cartoagent_import(node):
    if isinstance(node, ast.Import):
        return all(a.name == "cartoagent" or a.name.startswith("cartoagent.") for a in node.names)
    if isinstance(node, ast.ImportFrom):
        mod = node.module or ""
        return node.level == 0 and (mod == "cartoagent" or mod.startswith("cartoagent."))
    return False


def _viewer_aliases(node):
    """Names under which a statement imports the viewer module ('viewer', 'cartoagent.viewer'), and a pair
    (name, function) for each of describe, load and show_map imported from it."""
    out = []
    if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "cartoagent":
        out += [a.asname or a.name for a in node.names if a.name == "viewer"]
    if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "cartoagent.viewer":
        out += [(a.asname or a.name, a.name) for a in node.names if a.name in VIEWER_MAKERS + (VIEWER_SHOW,)]
    if isinstance(node, ast.Import):
        out += [a.asname or a.name for a in node.names if a.name == "cartoagent.viewer"]
    return out


def _call_args_const(call):
    return all(_const(a) for a in call.args) and all(k.arg is not None and _const(k.value) for k in call.keywords)


def _simple_step_stmt(node, nb_name, viewers):
    """One statement of a step cell, the `for` loop aside."""
    if _const_assign(node) or _cartoagent_import(node):
        return True
    if isinstance(node, ast.Expr):
        v = node.value
        if _method_call(v, (nb_name,), HELPER_CALLS):
            return True
        return _method_call(v, viewers, (VIEWER_SHOW,)) and bool(v.args) and isinstance(v.args[0], ast.Name) \
            and all(_const(a) for a in v.args[1:]) and all(k.arg is not None and _const(k.value) for k in v.keywords)
    if isinstance(node, ast.Assign) and all(_plain_target(t) for t in node.targets):
        v = node.value
        if _method_call(v, (nb_name,), HELPER_CALLS):
            return True
        return _method_call(v, viewers, VIEWER_MAKERS) and _call_args_const(v)
    return False


def _track(body, lists, viewers):
    """Update the names known to hold a written-out list, and the viewer aliases, from top-level statements."""
    for node in body:
        viewers.update(_viewer_aliases(node))
        targets = []
        if isinstance(node, ast.Assign):
            targets, value = [n for t in node.targets for n in _target_names(t)], node.value
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)) and isinstance(node.target, ast.Name):
            targets, value = [node.target.id], None
        for name in targets:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) \
                    and _literal_list(value):
                lists.add(name)
            else:
                lists.discard(name)


def classify(source, nb_name="nb", first=False, list_names=(), viewer_names=("viewer",)):
    """The kind of one code cell: 'declaration', 'constants', 'step' or 'free' ('empty' for no source).

    nb_name: the name the declaration assigned the helper to. first: this is the first non-empty code cell.
    list_names: names that cells above assigned a written-out list to (a loop may run over them).
    viewer_names: names under which the viewer module is imported (and pairs, see _viewer_aliases)."""
    if not normalize(source).strip():
        return "empty"
    if first:
        return "declaration"
    tree = _tree(source)
    if tree is None:
        return "free"
    if all(_const_assign(n) for n in tree.body):
        return "constants"
    lists, viewers = set(list_names), set(viewer_names)
    loops = 0
    for node in tree.body:
        if isinstance(node, ast.For):
            loops += 1
            over = node.iter
            ok = (_literal_list(over) or (isinstance(over, ast.Name) and over.id in lists)) \
                and _plain_target(node.target) and not node.orelse and loops == 1 \
                and all(_simple_step_stmt(b, nb_name, viewers) for b in node.body)
            if not ok:
                return "free"
        elif not _simple_step_stmt(node, nb_name, viewers):
            return "free"
        _track([node], lists, viewers)
    return "step"


def carried(source, nb_name="nb"):
    """The part of a step cell that the cells below it may depend on: the lines of its top-level statements
    that set a name other than to the result of a helper call (a constant, `x = viewer.describe(...)`, an import).
    '' when there is none. Statements inside a loop are left out."""
    src = normalize(source)
    tree = _tree(src)
    if tree is None:
        return ""
    lines, keep = src.split("\n"), []
    for node in tree.body:
        sets = isinstance(node, (ast.Import, ast.ImportFrom)) or \
            (isinstance(node, (ast.Assign, ast.AnnAssign)) and
             not _method_call(node.value, (nb_name,), HELPER_CALLS))
        if sets:
            keep += [n for n in range(node.lineno, (node.end_lineno or node.lineno) + 1) if n not in keep]
    return "\n".join(lines[n - 1] for n in keep)


def records(source, nb_name="nb"):
    """Whether a step cell gets run-file entries: it calls step, script, run_args, draw or a cell form of the
    Report notebook (also inside its loop). A cell that only shows something (show, table, viewer.show_map) or
    sets names writes no entry."""
    tree = _tree(source)
    return tree is not None and any(_method_call(n, (nb_name,), RECORDING_CALLS) for n in ast.walk(tree))


def cells(nb):
    """One dict per cell of the notebook, in file order:
    {index, id, type ('code' | 'markdown' | 'raw'), kind, source} and, for a non-empty code cell, cell_sha256
    and context_sha256; for a step cell also records (true | false, see `records`). kind is 'text' for
    Markdown and raw cells, else what `classify` gives."""
    out, context = [], []
    nb_name, first_seen = "nb", False
    lists, viewers = set(), {"viewer"}
    for i, cell in enumerate(_nb(nb).get("cells", [])):
        ctype = cell.get("cell_type")
        row = {"index": i, "id": cell.get("id"), "type": ctype, "source": source_text(cell)}
        if ctype != "code":
            row["kind"] = "text"
            out.append(row)
            continue
        src = normalize(cell)
        if not src.strip():
            row["kind"] = "empty"
            out.append(row)
            continue
        kind = classify(src, nb_name=nb_name, first=not first_seen, list_names=lists, viewer_names=viewers)
        is_declaration = not first_seen
        if not first_seen:
            first_seen = True
            nb_name = declared_name(src) or nb_name
        row.update(kind=kind, cell_sha256=_sha(src), context_sha256=_sha(SEPARATOR.join(context)))
        out.append(row)
        if kind in CONTEXT_KINDS:
            context.append(src)
        elif kind == "step":
            row["records"] = records(src, nb_name)
            part = carried(src, nb_name)
            if part:
                context.append(part)
        tree = declaration_tree(src) if is_declaration else _tree(src)
        if tree is not None:
            _track(tree.body, lists, viewers)
    return out


def context_sha256(nb, index):
    """The context hash of the code cell at `index` (a position in the notebook's cell list)."""
    for row in cells(nb):
        if row["index"] == index:
            if "context_sha256" not in row:
                raise ValueError(f"cell {index} is not a code cell with source")
            return row["context_sha256"]
    raise IndexError(f"the notebook has no cell {index}")


def is_current(nb, entry, rows=None):
    """Whether a step entry of the run file is current: the notebook has a code cell with the entry's
    cell_sha256, and the context hash of that cell now equals the entry's context_sha256. rows: the result of
    cells(nb), to avoid reading the notebook again."""
    rows = cells(nb) if rows is None else rows
    return any(r.get("cell_sha256") == entry.get("cell_sha256") and
               r.get("context_sha256") == entry.get("context_sha256") for r in rows)
