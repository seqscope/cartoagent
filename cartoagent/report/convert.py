"""From a `report.yaml` to the Report notebook: `cartoagent report convert`.

A Runbook whose page is made from `summary/report.yaml` gets the two files of the Report route
(`cartoagent.report.shapes`): `summary/claims.yaml`, with everything a person wrote, and
`summary/notebooks/summary.ipynb`, whose cells say where each number, figure and table comes from.

    run(spec_path, root, figures=None, dry_run=False) -> dict

What each part of report.yaml becomes:

    title, subtitle, round, date, context     the same keys of claims.yaml
    summary                                   `lead:` of claims.yaml, text unchanged
    numbers                                   nb.number(...) lines, one cell for each table; the table's path
                                              is a constant, relative to summary/
    claims                                    copied into claims.yaml; one nb.claim(ID) cell each
    an image item                             nb.figure(ID, item="<name>") when the image is a Display item's
                                              own image, else nb.figure(ID, "<image>"); title, caption, group
                                              and wide go to `figures:` of claims.yaml
    a flow item (spec: JSON, png: image)      nb.sankey(ID, "<JSON>", image="<image>")
    a table item                              nb.data_table(ID, "<table>", columns=[...], max_rows=N)
    a text item                               one more section of claims.yaml
    sections, questions                       the same keys of claims.yaml; one nb.lead() cell
    evidence that names a file (`path:`)      a cell for the file (nb.data_table for a table a notebook made,
                                              nb.figure for an image, nb.judgement for any other file) and
                                              evidence that cites it
    commands, provenance, base, notes         dropped (the notebooks and Records say all of it)

An image that is a small copy in summary/ (a .webp file written by an earlier export) is traced back to the
image it was copied from, and the cell points at that image with `copy="<name of the copy>"`; `cartoagent report export` then
writes the copy. `figures` gives the pairs, {name of a copy in summary/: the image it was copied from, relative
to the Runbook folder}; by default they are read from the FIGURES list of the notebook that is in
summary/notebooks/ now (the stand-in that runs `report build`), and for a copy that list does not have, from
the Record `report image` wrote beside the copy.

The first cell needs: the list of the notebook that is there now without `report.yaml` and `../README.md`, plus
`claims.yaml` and every file a cell reads (tables, images, their Records, `item.json`, caption files).

report.yaml is never deleted or changed. Nothing is written when something cannot be converted (a number that
is typed and not read from a table, a file outside the Runbook, a text item that the words cite): the error
names each one. With `dry_run` nothing is written at all; the result holds the text of both files.
"""

import ast
import json
import os
import re
import tempfile
import types
from pathlib import Path

import yaml

from cartoagent.errors import UserFixableError
from cartoagent.notebook import hashing, layout, parse, write
from cartoagent.report import claims as C
from cartoagent.report import shapes
from cartoagent.report import spec as S

TABLE_SUFFIXES = (".tsv", ".tsv.gz")
IMAGE_SUFFIXES = (".png", ".webp", ".jpg", ".jpeg", ".svg")
STAND_IN_STEPS = ("report image", "report check", "report build")
FIGURES_NAME = "FIGURES"                      # the list of (image, copy) pairs in the stand-in notebook

HEADER = ("# The words of the Report: title, lead text, claims with their status, sections, questions, and the\n"
          "# title, caption and group of each figure. This is a saved file: to change it, ask the agent.\n"
          "# No path and no number source belongs here; the cells of notebooks/summary.ipynb say where each\n"
          "# number ({{num:ID}}) and figure ({{item:ID}}) comes from.\n")


# ------------------------------------------------------------------------------------------------ small helpers

def _lit(v):
    """A Python literal for a value read from YAML (text, number, true / false, null, list, mapping)."""
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if v is None or isinstance(v, (bool, int, float)):
        return repr(v)
    if isinstance(v, dict):
        return "{" + ", ".join(f"{_lit(k)}: {_lit(x)}" for k, x in v.items()) + "}"
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_lit(x) for x in v) + "]"
    return json.dumps(str(v), ensure_ascii=False)              # a date


class _Dumper(yaml.SafeDumper):
    pass


def _text(dumper, value):
    style = "|" if "\n" in value else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_Dumper.add_representer(str, _text)


def _dump(doc):
    return HEADER + yaml.dump(doc, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=110)


def _rel(root, path):
    """A path relative to the Runbook folder with /, or None when it lies outside."""
    try:
        return Path(os.path.normpath(path)).resolve().relative_to(root).as_posix()
    except ValueError:
        return None


def _cell_path(root, rel):
    """A file of the Runbook as a cell of the Report notebook types it: relative to summary/."""
    return Path(os.path.relpath(root / rel, root / shapes.SUMMARY_DIR)).as_posix()


def _constant_name(rel, used):
    name = Path(rel).name
    for suf in (".gz", ".tsv", ".csv", ".txt"):
        if name.endswith(suf):
            name = name[: -len(suf)]
    base = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_").upper() or "TABLE"
    if base[0].isdigit():
        base = "T_" + base
    if base == FIGURES_NAME or base == write.HELPER_NAME.upper():
        base += "_TABLE"
    out, i = base, 2
    while out in used:
        out, i = f"{base}_{i}", i + 1
    used.add(out)
    return out


def _new_id(rel, used):
    name = Path(rel).name
    for suf in (".gz", ".tsv", ".png", ".webp"):
        if name.endswith(suf):
            name = name[: -len(suf)]
    base = re.sub(r"[^A-Za-z0-9_.\-]+", "_", name).strip("_.") or "file"
    out, i = base, 2
    while out in used:
        out, i = f"{base}_{i}", i + 1
    used.add(out)
    return out


def _record_of(root, path, saved=False):
    """The Record the cell forms find for a file (the helper's own rule), or None."""
    from cartoagent import nb as nbmod
    try:
        return nbmod.Notebook._record_of(types.SimpleNamespace(root=root), path, saved=saved)
    except OSError:
        return None


# ------------------------------------------------------------------------------------------------ the old notebook

def _value(node, names):
    """The value of a written-out text, list or pair in a cell (f-texts and names of texts set above
    included); raises ValueError for anything else."""
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name) and node.id in names:
        return names[node.id]
    if isinstance(node, ast.JoinedStr):
        out = ""
        for part in node.values:
            if isinstance(part, ast.FormattedValue):
                if part.conversion != -1 or part.format_spec is not None:
                    raise ValueError
                part = _value(part.value, names)
            else:
                part = _value(part, names)
            if not isinstance(part, str):
                raise ValueError
            out += part
        return out
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        a, b = _value(node.left, names), _value(node.right, names)
        if isinstance(a, str) and isinstance(b, str):
            return a + b
        raise ValueError
    if isinstance(node, (ast.List, ast.Tuple)):
        return [_value(x, names) for x in node.elts]
    raise ValueError


def read_stand_in(notebook, root):
    """What the notebook in summary/notebooks/ says, read without running it:
    {"needs": [entries as typed], "figures": {copy name: image relative to the Runbook}, "other": [first lines
    of code cells that are neither the first cell, nor names of texts, nor the stand-in's three commands],
    "problem": one line or None}."""
    out = {"needs": [], "figures": {}, "other": [], "problem": None}
    try:
        nb = parse.read(notebook)
        decl = parse.declaration(nb)
        rows = hashing.cells(nb)
    except (OSError, ValueError) as e:
        out["problem"] = f"{notebook} cannot be read ({e})"
        return out
    if decl.problem:
        out["problem"] = f"the needs list of {Path(notebook).name} cannot be read: {decl.problem}"
    else:
        out["needs"] = list(decl.needs)
    names = {}
    for row in rows:
        if row["type"] != "code" or row["kind"] in ("empty", "declaration"):
            continue
        try:
            tree = ast.parse(hashing.normalize(row["source"]))
        except SyntaxError:
            out["other"].append(_first_line(row["source"]))
            continue
        sets = [n for n in tree.body
                if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)]
        for node in sets:
            try:
                names[node.targets[0].id] = _value(node.value, names)
            except ValueError:
                names.pop(node.targets[0].id, None)
        if row["kind"] == "constants" or (len(sets) == len(tree.body)
                                          and all(n.targets[0].id in names for n in sets)):
            continue                                    # a cell that only sets names of texts and lists
        if not any(f'"{s}"' in row["source"] or f"'{s}'" in row["source"] for s in STAND_IN_STEPS):
            out["other"].append(_first_line(row["source"]))
    pairs = names.get(FIGURES_NAME)
    for pair in pairs if isinstance(pairs, list) else []:
        if isinstance(pair, list) and len(pair) == 2 and all(isinstance(x, str) for x in pair):
            src = _rel(root, root / shapes.SUMMARY_DIR / pair[0])
            if src is not None:
                out["figures"][Path(pair[1]).name] = src
    return out


def _first_line(source):
    return next((ln.strip() for ln in str(source).splitlines() if ln.strip()), "")


def _copy_source(root, copy):
    """The image a small copy was made from, as the Record `report image` wrote beside it says, or None."""
    name = copy.name[: -len(copy.suffix)] if copy.suffix else copy.name
    rp = copy.with_name(f"{name}.image.provenance.json")
    try:
        rec = json.loads(rp.read_text(encoding="utf-8"))
        files = rec["inputs"]["files"]
        cwd = str(rec.get("cwd") or ".")
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not isinstance(files, list) or len(files) != 1 or not isinstance(files[0], dict) or not files[0].get("file"):
        return None
    src = Path(str(files[0]["file"]))
    src = src if src.is_absolute() else (Path(cwd) if os.path.isabs(cwd) else root / cwd) / src
    rel = _rel(root, src)
    return rel if rel is not None and (root / rel).is_file() else None


# ------------------------------------------------------------------------------------------------ the conversion

class _Conversion:
    def __init__(self, spec, root, figures, old):
        self.spec, self.root, self.old = spec, root, old
        self.copies = dict(old["figures"])
        for name, src in (figures or {}).items():
            rel = _rel(root, src if os.path.isabs(str(src)) else root / str(src))
            if rel is None:
                raise UserFixableError(f"figures: {src} (the image the copy {name} was made from) is outside the "
                                       f"Runbook {root}")
            self.copies[Path(str(name)).name] = rel
        self.sources = {src: name for name, src in reversed(list(self.copies.items()))}
        self.warnings, self.stops = [], []
        self.reads = []                       # files the cells read, relative to the Runbook, in order
        self.constants = {}                   # table (relative to the Runbook) -> name
        self.used_names = set()
        self.items = None

    # -------------------------------------------------------- files

    def path(self, what, written):
        """A path of report.yaml relative to the Runbook; a file outside it stops the conversion."""
        rel = _rel(self.root, self.spec.resolve(written))
        if rel is None:
            self.stops.append(f"{what}: {written} is outside the Runbook; the Report shows only files of its "
                              "Runbook")
            return None
        if not (self.root / rel).is_file():
            self.warnings.append(f"{what}: {rel} is not there now; its cell will fail until it is")
        return rel

    def read(self, *rels):
        for rel in rels:
            if rel is not None and rel not in self.reads:
                self.reads.append(rel)

    def record(self, rel, saved=False):
        if rel is None or not (self.root / rel).is_file():
            return None
        rp = _record_of(self.root, self.root / rel, saved=saved)
        return _rel(self.root, rp) if rp is not None else None

    def table(self, rel):
        """The constant that holds a table's path (made on first use)."""
        if rel not in self.constants:
            self.constants[rel] = _constant_name(rel, self.used_names)
        return self.constants[rel]

    def image(self, what, written):
        """(image relative to the Runbook, name of its small copy or None) for an image report.yaml names:
        a small copy in summary/ is traced back to the image it was copied from."""
        rel = self.path(what, written)
        if rel is None:
            return None, None
        parent, name = os.path.split(rel)
        if parent == shapes.SUMMARY_DIR:
            src = self.copies.get(name) or _copy_source(self.root, self.root / rel)
            if src is not None:
                if not (self.root / src).is_file():
                    self.warnings.append(f"{what}: {src} (the image {name} was copied from) is not there now; "
                                         "its cell will fail until it is")
                return src, name
            if name.lower().endswith(".webp"):
                self.warnings.append(f"{what}: {rel} looks like a small copy, and the image it was copied from "
                                     "is not known; the cell points at the copy itself. Give the pair with "
                                     "figures= (--figure COPY=IMAGE) to point at the image its notebook made")
            return rel, None
        return rel, self.sources.get(rel)

    def display_item(self, rel):
        """The Display item whose own image this is, or None."""
        from cartoagent import items as I
        if self.items is None:
            self.items = I.list_items(self.root)
        p = (self.root / rel).resolve()
        for it in self.items:
            file = (it.get("image") or {}).get("file") if isinstance(it.get("image"), dict) else None
            if file and (Path(it["folder"]) / file).resolve() == p:
                return it
        return None

    # -------------------------------------------------------- cells

    def figure_cell(self, fid, rel, copy):
        from cartoagent import items as I
        image = self.root / rel
        args = [_lit(fid)]
        it = self.display_item(rel)
        record = None
        if it is not None:
            args.append(f"item={_lit(str(it['name']))}")
            folder = Path(it["folder"])
            self.read(rel)
            if it.get("record") and (folder / it["record"]).is_file():
                record = _rel(self.root, folder / it["record"])
            self.read(record or self.record(rel), _rel(self.root, folder / I.ITEM_JSON))
        else:
            args.append(_lit(_cell_path(self.root, rel)))
            self.read(rel, self.record(rel))
        cap = I._caption_files(image).get(".caption.md") if image.is_file() else None
        self.read(_rel(self.root, cap) if cap is not None else None)
        if copy:
            args.append(f"copy={_lit(copy)}")
        return f"{write.HELPER_NAME}.figure({', '.join(args)})"

    def sankey_cell(self, fid, rel, image, copy):
        args = [_lit(fid), _lit(_cell_path(self.root, rel))]
        self.read(rel)
        if image is not None:
            args.append(f"image={_lit(_cell_path(self.root, image))}")
            self.read(image)
            if copy:
                args.append(f"copy={_lit(copy)}")
        self.read(self.record(rel), self.record(image))
        return f"{write.HELPER_NAME}.sankey({', '.join(args)})"

    def table_cell(self, fid, rel, columns=None, max_rows=None):
        args = [_lit(fid), self.constants[rel] if rel in self.constants else _lit(_cell_path(self.root, rel))]
        if columns is not None:
            args.append(f"columns={_lit([str(c) for c in columns])}")
        if max_rows is not None:
            args.append(f"max_rows={_lit(max_rows)}")
        self.read(rel, self.record(rel))
        return f"{write.HELPER_NAME}.data_table({', '.join(args)})"

    def judgement_cell(self, rel, claim_ids):
        self.read(rel, self.record(rel, saved=True))
        return f"{write.HELPER_NAME}.judgement({_lit(_cell_path(self.root, rel))}, claims={_lit(claim_ids)})"


def _in_unit_results(rel):
    """Whether a file is a result a notebook makes: <kind>/<unit>/results/..."""
    parts = rel.split("/")
    return len(parts) > 3 and parts[2] == "results"


def _convert(spec, root, figures, old):
    cv = _Conversion(spec, root, figures, old)
    raw = spec.raw

    # ---- numbers: one cell for each table
    typed = [nid for nid, n in spec.numbers.items() if "tsv" not in n]
    if typed:
        cv.stops.append("numbers typed in report.yaml and not read from a table: " + ", ".join(typed)
                        + ". In the Report notebook every number is read from a table: give each one a table, "
                          "a row and a column in report.yaml, or take it out of the words")
    by_table = {}
    for nid, n in spec.numbers.items():
        if "tsv" not in n:
            continue
        rel = cv.path(f"number {nid}", n["tsv"])
        if rel is None:
            continue
        cv.table(rel)
        cv.read(rel)
        args = [_lit(nid), cv.constants[rel]]
        if n.get("row") is not None:
            args.append(f"row={_lit(n['row'])}")
        args.append(f"col={_lit(str(n.get('col')))}")
        for k in ("format", "unit"):
            if n.get(k) is not None:
                args.append(f"{k}={_lit(str(n[k]))}")
        if n.get("label") is not None and str(n["label"]) != nid:
            args.append(f"label={_lit(str(n['label']))}")
        if n.get("note") is not None:
            args.append(f"note={_lit(str(n['note']))}")
        if "value" in n or "tol" in n:
            cv.warnings.append(f"number {nid}: the value typed beside its table (value, tol) is not carried "
                               "over; the cell reads the table")
        by_table.setdefault(rel, []).append(f"{write.HELPER_NAME}.number({', '.join(args)})")

    # ---- figures, flows and tables, in the order of report.yaml
    words, figure_cells, kinds, sections = {}, [], {"image": 0, "sankey": 0, "table": 0}, []
    table_ids, ids = {}, {it["id"] for it in spec.items}
    text_items = []
    for it in spec.items:
        fid, kind = it["id"], it["kind"]
        if not S.ID_RE.match(fid):
            cv.stops.append(f"item {fid}: its id must match [A-Za-z0-9_.-]+")
            continue
        said = {k: it[k] for k in ("title", "caption", "group") if it.get(k) is not None}
        if it.get("wide") is not None:
            said["wide"] = bool(it["wide"])
        if kind == "text":
            text_items.append(fid)
            sections.append({"title": str(it.get("title") or fid), "text": str(it.get("text") or "")})
            cv.warnings.append(f"item {fid}: a text item has no cell form; it is now a section of claims.yaml "
                               "(sections are shown after the claims)")
            continue
        for k in ("pdf", "provenance"):
            if it.get(k) is not None:
                cv.warnings.append(f"item {fid}: '{k}: {it[k]}' is not carried over (the cell finds the Record "
                                   "of the file itself)")
        if kind == "sankey" and it.get("spec"):
            rel = cv.path(f"item {fid}", it["spec"])
            image, copy = cv.image(f"item {fid}", it["png"]) if it.get("png") else (None, None)
            if rel is None or (it.get("png") and image is None):
                continue
            figure_cells.append(cv.sankey_cell(fid, rel, image, copy))
            kinds["sankey"] += 1
        elif kind in ("image", "sankey"):               # a flow with an image only is shown as a figure
            image, copy = cv.image(f"item {fid}", it.get("path") or it.get("png"))
            if image is None:
                continue
            figure_cells.append(cv.figure_cell(fid, image, copy))
            kinds["image"] += 1
        else:
            rel = cv.path(f"item {fid}", it["path"])
            if rel is None:
                continue
            if not rel.endswith(TABLE_SUFFIXES):
                cv.warnings.append(f"item {fid}: {rel} is not a .tsv; nb.data_table reads tab-separated tables")
            if it.get("max_rows") is not None and (isinstance(it["max_rows"], bool)
                                                   or not isinstance(it["max_rows"], int)):
                cv.stops.append(f"item {fid}: max_rows must be a whole number")
                continue
            figure_cells.append(cv.table_cell(fid, rel, it.get("columns"), it.get("max_rows")))
            table_ids.setdefault(rel, fid)
            kinds["table"] += 1
        words[fid] = said

    # ---- claims: copied; evidence that names a file gets a cell and cites it
    claims, evidence_cells, judged = [], [], {}
    for rc, c in zip(S._as_list(raw.get("claims")), spec.claims):
        out = {"id": c["id"]}
        if not S.ID_RE.match(c["id"]) or c["id"] == shapes.LEAD_ID:
            cv.stops.append(f"claim {c['id']}: its id must match [A-Za-z0-9_.-]+ and not be '{shapes.LEAD_ID}'")
        for k in shapes.CLAIM_KEYS + S.CLAIM_PAGE_KEYS:
            if k == "id" or rc.get(k) is None:
                continue
            if k == "evidence":
                continue
            out[k] = rc[k]
        out.setdefault("title", c["title"])
        if out.get("status") is None or S.normalize_status(out["status"]) is None:
            out["status"] = c["status"]
        evidence = []
        for e in c["evidence"]:
            e = dict(e)
            path = e.pop("path", None)
            e = {k: v for k, v in e.items() if k in shapes.EVIDENCE_KEYS}
            if path is not None and not ({"item", "number"} & set(e)):
                rel = cv.path(f"claim {c['id']}, evidence", path)
                if rel is None:
                    continue
                if rel.endswith(TABLE_SUFFIXES) and _in_unit_results(rel):
                    if rel not in table_ids:
                        table_ids[rel] = _new_id(rel, ids)
                        evidence_cells.append(cv.table_cell(table_ids[rel], rel))
                        words[table_ids[rel]] = {"title": Path(rel).name}
                        kinds["table"] += 1
                    e = dict({"item": table_ids[rel]}, **e)
                elif rel.lower().endswith(IMAGE_SUFFIXES):
                    image, copy = cv.image(f"claim {c['id']}, evidence", path)
                    if image is None:
                        continue
                    fid = _new_id(image, ids)
                    evidence_cells.append(cv.figure_cell(fid, image, copy))
                    words[fid] = {"title": Path(image).name}
                    kinds["image"] += 1
                    e = dict({"item": fid}, **e)
                else:
                    judged.setdefault(rel, []).append(c["id"])
                    if "text" not in e:
                        e = dict({"text": f"`{rel}` (a saved file)"}, **e)
            if {"item", "number", "text"} & set(e):
                evidence.append(e)
        if evidence:
            out["evidence"] = evidence
        out = {k: out[k] for k in shapes.CLAIM_KEYS + S.CLAIM_PAGE_KEYS if k in out}
        claims.append(out)
    judgement_cells = [cv.judgement_cell(rel, list(dict.fromkeys(cids))) for rel, cids in judged.items()]

    cited = set()
    for c in spec.claims:
        cited |= {str(e["item"]) for e in c["evidence"] if e.get("item") is not None}
    for _, text in S.text_fields(spec):
        cited |= {rid for kind, rid in S.REF_RE.findall(str(text or "")) if kind == "item"}
    held = [t for t in text_items if t in cited]
    if held:
        cv.stops.append("text items that the words cite: " + ", ".join(held) + ". A text item becomes a section, "
                        "which cannot be cited: take the {{item:...}} and the evidence entries that name them "
                        "out of report.yaml")

    # ---- the words
    doc = {}
    for k in ("title", "subtitle", "round", "date"):
        if raw.get(k) is not None:
            doc[k] = raw[k] if k == "round" else str(raw[k])
    if raw.get("summary") is not None:
        doc["lead"] = str(raw["summary"])
    if spec.context:
        doc["context"] = dict(spec.context)
    doc["claims"] = claims
    if spec.sections or sections:
        doc["sections"] = [dict(s) for s in spec.sections] + sections
    if raw.get("questions") is not None:
        doc["questions"] = [q if isinstance(q, str) else
                            {k: v for k, v in q.items() if k in ("id", "text", "claim") + S.QUESTION_PAGE_KEYS}
                            for q in S._as_list(raw["questions"])]
    for k in S.PAGE_KEYS:                       # the optional parts of the page: the same keys in both files
        if raw.get(k) is not None:
            doc[k] = raw[k]
    if words:
        doc["figures"] = words
    for k in ("notes",):
        if raw.get(k):
            cv.warnings.append(f"'{k}' of report.yaml is not carried over (claims.yaml has no such key)")

    # ---- the first cell
    needs = [shapes.CLAIMS_FILE]
    dropped = (shapes.OLD_SPEC_FILE, "../README.md")
    for entry in old["needs"]:
        if entry not in dropped and entry not in needs:
            needs.append(entry)
    for rel in cv.reads:
        typed_path = _cell_path(root, rel)
        if not any(layout.matches(n, typed_path) for n in needs if not layout.is_dataset(n)):
            needs.append(typed_path)

    # ---- the cells
    cells = [write.note(
        "# Report\n\n"
        f"The findings of this Runbook{' (' + str(spec.runbook) + ')' if spec.runbook else ''}. The words are in "
        "`claims.yaml`, a saved file: to change a claim, its status, a caption or the lead text, ask the agent. "
        "The cells below say where each number, figure and table comes from. `cartoagent report export` runs "
        "this notebook and writes the page, `results/report.html`.\n\n"
        "Notes like this one are for the reader of the notebook; they are not carried into the Report."),
        write.declaration(needs=needs, makes=[])]
    if cv.constants:
        cells.append(write.note("## The tables\n\nThe tables the numbers are read from, each under a short name."))
        cells.append(("code", "\n".join(f"{name} = {_lit(_cell_path(root, rel))}"
                                        for rel, name in cv.constants.items())))
    if by_table:
        cells.append(write.note("## The numbers\n\nEach line reads one cell of one table: the row that matches, "
                                "the column, and how the number is shown. The words cite a number as "
                                "`{{num:ID}}`; no number is typed."))
        cells += [("code", "\n".join(lines)) for lines in by_table.values()]
    if figure_cells or evidence_cells:
        cells.append(write.note("## The figures, flows and tables\n\nIn the order the Report shows them. The "
                                "words cite one as `{{item:ID}}`; its title and caption are in `claims.yaml` "
                                "under `figures:`."))
        cells += [("code", c) for c in figure_cells + evidence_cells]
    if judgement_cells:
        cells.append(write.note("## Saved files the claims rest on"))
        cells += [("code", c) for c in judgement_cells]
    cells.append(write.note("## The claims\n\nEach claim as `claims.yaml` has it, with its numbers filled in."))
    cells += [("code", f"{write.HELPER_NAME}.claim({_lit(c['id'])})") for c in claims]
    cells.append(write.note("## The lead text, sections and questions"))
    cells.append(("code", f"{write.HELPER_NAME}.lead()"))

    counts = {"numbers": sum(len(v) for v in by_table.values()), "number_cells": len(by_table),
              "claims": len(claims), "figures": kinds["image"], "flows": kinds["sankey"],
              "tables": kinds["table"], "judgements": len(judgement_cells),
              "sections": len(doc.get("sections") or []), "questions": len(doc.get("questions") or []),
              "copies": sum(1 for c in figure_cells + evidence_cells if "copy=" in c)}
    return cv, doc, cells, needs, counts


def _check(doc, text, cells):
    """What is wrong with the converted files, as plain lines: claims.yaml by its own check and against the ids
    the cells give; every code cell a step cell."""
    found = list(shapes.claims_problems(doc))
    pr = S.Problems()
    if not found:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / shapes.CLAIMS_FILE
            p.write_text(text, encoding="utf-8")
            words = C.load(p, pr)
        found += pr.errors
        numbers, figures = [], []
        for kind, source in cells:
            if kind != "code":
                continue
            numbers += re.findall(r"\.number\(\"((?:[^\"\\]|\\.)*)\"", source)
            figures += re.findall(r"\.(?:figure|sankey|data_table)\(\"((?:[^\"\\]|\\.)*)\"", source)
        found += C.unmatched(words, numbers, figures)
    nb = write.notebook(cells)
    for row in hashing.cells(nb):
        if row["type"] == "code" and row["kind"] not in ("declaration", "constants", "step"):
            found.append(f"cell {row['index']} of the converted notebook is not a step cell: "
                         f"{_first_line(row['source'])}")
    decl = parse.declaration(nb)
    if decl.problem:
        found.append(f"the needs list of the converted notebook cannot be read: {decl.problem}")
    else:
        found += [str(p) for p in parse.entry_problems(decl)]
    return found, list(pr.warnings)


def run(spec_path, root, figures=None, dry_run=False):
    """Convert the report.yaml `spec_path` of the Runbook `root` to summary/claims.yaml and the Report notebook
    summary/notebooks/summary.ipynb (see the module text). `figures`: {name of a copy in summary/: the image
    it was copied from, relative to the Runbook}; by default read from the FIGURES list of the notebook that
    is there now. report.yaml is left as it is. With `dry_run` nothing is written.

    When the notebook that is there now has code cells that are not carried over, or cannot be read, the whole
    summary/ folder is first copied to a new folder under backups/ (as `cartoagent notebook backup` does), and
    a warning says where.

    Returns {"spec", "claims", "notebook" (paths), "written" (false for a dry run), "counts", "needs",
    "warnings", "backup" (the folder of that copy, relative to the Runbook, or None), "next" (what to do
    after), "claims_yaml" (the text of claims.yaml), "cells" ([kind, source])}.
    Raises UserFixableError, with nothing written, when the Runbook already has a claims.yaml, when report.yaml
    has errors, or when a part of it cannot be converted."""
    root = Path(root).resolve()
    spec_path = Path(spec_path)
    f = shapes.files(root)
    if not root.is_dir():
        raise UserFixableError(f"the Runbook folder was not found: {root}")
    if f["claims"].exists():
        raise UserFixableError(f"{f['claims']} is already there: this Runbook has been converted. Its page is "
                               "written by `cartoagent report export`. To convert again, move that file and "
                               f"{f['notebook'].name} away first.")
    pr = S.Problems()
    spec = S.load_spec(spec_path, base=root, problems=pr)
    if pr.errors:
        raise UserFixableError(f"{spec_path} has {len(pr.errors)} problem(s); fix them before converting "
                               "(`cartoagent report check` lists them):\n  - " + "\n  - ".join(pr.errors))
    old = {"needs": [], "figures": {}, "other": [], "problem": None}
    warnings = []
    if f["notebook"].is_file():
        old = read_stand_in(f["notebook"], root)
        if old["problem"]:
            warnings.append(old["problem"])
        if old["other"]:
            warnings.append(f"{len(old['other'])} code cell(s) of the notebook that is there now are not carried "
                            "over: " + "; ".join(old["other"][:5]) + (" ..." if len(old["other"]) > 5 else ""))
    cv, doc, cells, needs, counts = _convert(spec, root, figures, old)
    if cv.stops:
        raise UserFixableError(f"{spec_path} cannot be converted as it is; nothing was written:\n  - "
                               + "\n  - ".join(cv.stops))
    text = _dump(doc)
    found, load_warnings = _check(doc, text, cells)
    if found:
        raise UserFixableError(f"{spec_path} cannot be converted as it is; nothing was written:\n  - "
                               + "\n  - ".join(found))
    backup = None
    if f["notebook"].is_file() and (old["other"] or old["problem"]):
        # the notebook that is there now holds more than the stand-in's cells: it is kept before it is replaced
        if dry_run:
            warnings.append(f"{f['notebook'].name} as it is now would first be copied to a new folder under "
                            "backups/")
        else:
            from cartoagent.notebook import backup as B
            backup = B._make(root, [shapes.SUMMARY_DIR], label="before-convert",
                             reason="report convert: the notebook held cells that are not carried over")["backup"]
            warnings.append(f"{f['notebook'].name} as it was is kept in {backup}/{shapes.SUMMARY_DIR}/"
                            f"{shapes.NOTEBOOK_FILE} (`cartoagent notebook backup --list`)")
    warnings = list(dict.fromkeys(warnings + cv.warnings + load_warnings))
    if not dry_run:
        f["claims"].parent.mkdir(parents=True, exist_ok=True)
        f["claims"].write_text(text, encoding="utf-8")
        write.write(f["notebook"], cells)
    rel = lambda p: _rel(root, p) or str(p)             # noqa: E731
    return {"spec": spec_path, "claims": f["claims"], "notebook": f["notebook"], "written": not dry_run,
            "dry_run": bool(dry_run), "counts": counts, "needs": needs, "warnings": warnings, "backup": backup,
            "next": [f"{rel(spec_path)} was left as it is; while it and {rel(f['claims'])} are both there, the "
                     "page is made from claims.yaml (`cartoagent report export`)",
                     "the Report notebook has not been run: `cartoagent report export` runs it and writes the "
                     "Report"],
            "claims_yaml": text, "cells": [[k, s] for k, s in cells]}


__all__ = ["run", "read_stand_in"]
