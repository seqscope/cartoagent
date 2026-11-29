"""`cartoagent notebook made-by`: which notebook, and which cell of it, made a file of a Runbook.

    $ cartoagent notebook made-by inf_dot --runbook compare-models-kidney
    common/05-flows-dotplots/results/infiltrate.dotplot.png   (Report figure inf_dot; behind claim c_inf)
      made by   common/05-flows-dotplots/notebooks/05-flows-dotplots.ipynb, cell 7, under "Marker genes by label"
      values    GENES_INF (cell 7); D, PB, MK (cell 2)
      reads     common/03-region-tables/results/pb/t12-f48.infiltrate_01.pseudobulk.tsv, ...
      read by   summary/notebooks/summary.ipynb
      to try    cartoagent notebook run 05-flows-dotplots --cells 7 --runbook compare-models-kidney

FILE-OR-ID is the path of a file (as typed, or written from the Runbook folder), or an id the Report uses for a
figure, a flow, a table or a number. Ids are read from summary/sources.json, which `cartoagent report export`
writes; a Runbook without that file answers for file paths only. The cell number is the one `notebook show`
prints and `notebook run --cells` takes, as the notebook file is now.

Files are read; nothing is run and nothing is written. The result under --json:

    {"runbook": "compare-models-kidney", "asked": "inf_dot",
     "results": [                        one per file; an id used for two files gives two
       {"file": "common/05-flows-dotplots/results/infiltrate.dotplot.png",   relative to the Runbook
        "exists": true,
        "report": [{"id": "inf_dot", "kind": "figure", "claims": ["c_inf"]}],     a number also has row, column:
                                         the row of data counted from 1, as the cell of the Report notebook
                                         prints it. Asked by id, that id is the first of the list.
        "rests_on": [],                  the Judgement files and Names tables behind a table or a number
                                         (decided, not computed; no run changes them), from summary/sources.json
        "made": "step",                  step | item | judgement | command | free cell code | no step |
                                         no notebook. "command": a cartoagent command wrote it outside a step
                                         of a notebook (the Report page and its small copies: report export)
        "notebook": "common/05-flows-dotplots/notebooks/05-flows-dotplots.ipynb",    or null
        "command": "cartoagent plot dotplot",
        "cell": 7, "heading": "Marker genes by label",
        "edited_since": false,           true: the cell was edited after the file was made; "cell" is then null
        "context_changed": false,        true: a value or a cell above it was edited after the file was made
        "values": [{"cell": 7, "names": ["GENES_INF"]}, {"cell": 2, "names": ["D", "PB", "MK"]}],
        "reads": [{"path": ..., "unit": ...}],   files of other units the step read
        "reads_outside": 0,              how many files it read from outside the Runbook (counted, not listed)
        "records": [...],                the Records the step wrote
        "read_by": ["summary/notebooks/summary.ipynb"],     other notebooks that read the file
        "item": null,                    for a file an Item notebook made: {"name", "kept": true | false,
                                         "new_version": where a run writes the new version of a kept file}
        "to_try": "cartoagent notebook run 05-flows-dotplots --cells 7 --runbook compare-models-kidney",
        "message": null}]}               one plain sentence when there is no cell to name
"""

import json
import posixpath
from pathlib import Path

from cartoagent import item_notebook, pages
from cartoagent.cli import echo
from cartoagent.errors import UserFixableError
from cartoagent.notebook import layout, status, where

from . import _common as C

MADE = ("step", "item", "judgement", "command", "free cell code", "no step", "no notebook")
JUDGEMENT = "no notebook makes this file and no run changes it; to change it, ask the agent"
NAMES_TABLE = ("a Names table: decided, not computed; no notebook makes it and no run changes it; to change a "
               "name, ask the agent")
NO_NOTEBOOK = ("no notebook of this Runbook makes this file (it was made by hand, or brought in from "
               "elsewhere)")
RESTS_ON = "decided, not computed; running a notebook does not change those; to change one, ask the agent"
RESTS_ON_ONE = "decided, not computed; running a notebook does not change it; to change it, ask the agent"
SHOWN = 6           # how many read files the text form prints before it says how many more there are


def register(sub):
    p = sub.add_parser(
        "made-by", help="which notebook and which cell made a file, or a figure, table or number of the Report",
        description="Say which notebook made a file and where in it: the cell number (the one `notebook show` "
                    "prints and `notebook run --cells` takes), the heading above the cell, the values it uses, "
                    "the files it reads from other notebooks, which notebooks read the file, and the one line "
                    "that makes it again. FILE-OR-ID is the path of a file, or an id the Report uses for a "
                    "figure, a flow, a table or a number (ids are known once `cartoagent report export` has "
                    "written summary/sources.json). Files are read; nothing is run and nothing is written.")
    p.add_argument("target", metavar="FILE-OR-ID",
                   help="the path of a file (as typed, or written from the Runbook folder), or an id of the "
                        "Report: a figure, a flow, a table or a number")
    C.add_runbook_arg(p)
    p.set_defaults(func=run)


# ------------------------------------------------------------------------------------------------ what was asked

def _report_ids(sources):
    """{kind: [ids]} of a sources object, in the order of the file."""
    out = {}
    for e in pages.entries_of(sources):
        if e.get("id") is not None:
            out.setdefault(str(e.get("kind")), []).append(str(e["id"]))
    return out


def _ids_sentence(sources):
    if sources is None:
        return ("This Runbook has no summary/sources.json, so the ids of its Report are not known here: that "
                "file is written by `cartoagent report export`. Give the path of the file instead.")
    ids = _report_ids(sources)
    if not ids:
        return "The Report of this Runbook has no figure, flow, table or number with an id."
    plural = {"figure": "figures", "flow": "flows", "table": "tables", "number": "numbers"}
    return "The ids of the Report: " + "; ".join(
        f"{plural.get(kind, kind)}: {', '.join(names)}" for kind, names in ids.items()) + "."


def _as_file(root, text):
    """The file a user typed, relative to the Runbook: as typed when that is a file inside the Runbook (an
    absolute path, or one from the current folder), else read as written from the Runbook folder. None when it
    lies outside the Runbook."""
    typed = Path(text).expanduser()
    if typed.is_absolute() or typed.exists():
        rel = layout.rel_to_root(root, typed)
        if not rel.startswith("/"):
            return rel
        if typed.is_absolute():
            return None
    rel = posixpath.normpath(str(text).replace("\\", "/"))
    return None if rel.startswith("../") or rel in ("..", ".") or rel.startswith("/") else rel


def _report_lines(sources, file, asked=None):
    """What the Report shows of a file: [{id, kind, claims[, row, column]}], for the entries that have an
    id (a 'table file' entry has none). The entries of the id that was asked come first."""
    out = []
    for e in pages.entries_of(sources, file=file):
        if e.get("id") is None:
            continue
        row = {"id": e["id"], "kind": e.get("kind"), "claims": list(e.get("claims") or [])}
        if e.get("kind") == "number":
            row["row"], row["column"] = e.get("row"), e.get("column")
        out.append(row)
    return [r for r in out if r["id"] == asked] + [r for r in out if r["id"] != asked]


def _rests_on(sources, file, asked=None):
    """The Judgement files and Names tables behind a file, from summary/sources.json: those of the id that was
    asked, else those of every entry of the file."""
    mine = pages.entries_of(sources, file=file)
    mine = [e for e in mine if asked is not None and e.get("id") == asked] or mine
    return sorted({r for e in mine for r in e.get("rests_on") or [] if isinstance(r, str)})


def _names_tables(meta):
    """The Names tables runbook.yaml lists under `names:`, relative to the Runbook."""
    out, todo = set(), [(meta or {}).get("names")]
    while todo:
        v = todo.pop()
        if isinstance(v, dict):
            todo += list(v.values())
        elif isinstance(v, str) and v.strip():
            out.add(posixpath.normpath(v.strip().replace("\\", "/")))
    return out


def _written_by(root, file):
    """For a file no notebook step made: the cartoagent command whose Record, beside the file, lists it among
    its outputs (the newest such Record), as {"command": "report export", "record": path relative to the
    Runbook, "by_report": whether the Report notebook ran it}. None when no Record beside the file lists it."""
    from cartoagent import record_index
    path = Path(root) / file
    newest = None
    try:
        beside = sorted(path.parent.glob("*" + where.RECORD_SUFFIX))
    except OSError:
        beside = []
    for rp in beside:
        rec = record_index._load_json(rp)
        if not isinstance(rec, dict) or rp == path:
            continue
        listed = any(posixpath.normpath(str(o).replace("\\", "/")) in (file, path.name)
                     for o in rec.get("outputs") or [])
        key = record_index._cmd_key(rec.get("argv") or [])
        if not listed or not key or key[0] in ("script", "other"):
            continue
        when = str(rec.get("time") or "")
        if newest is None or when >= newest[0]:
            step = rec.get("step") if isinstance(rec.get("step"), dict) else {}
            newest = (when, {"command": " ".join(key), "record": layout.rel_to_root(root, rp),
                             "by_report": str(step.get("notebook") or "").startswith("summary/")})
    return newest[1] if newest else None


# ------------------------------------------------------------------------------------------------ one file

def _run_name(root, notebook):
    """The shortest name `notebook run` takes for a notebook: its unit when that names one notebook, else its
    path from the Runbook folder."""
    return layout.short_name(root, notebook)


def _values(place):
    """The names a cell sets and uses, grouped by the cell that sets them: the cell itself first."""
    groups = []
    if place["sets"] and place["cell"] is not None:
        groups.append({"cell": place["cell"], "names": list(place["sets"])})
    for u in place["uses"]:
        g = next((g for g in groups if g["cell"] == u["cell"]), None)
        if g is None:
            g = {"cell": u["cell"], "names": []}
            groups.append(g)
        if u["name"] not in g["names"]:
            g["names"].append(u["name"])
    return groups


def _read_by(st, file, maker):
    """The notebooks, other than the maker, that read a file: named among what a step read in their last run,
    or fitting their needs list."""
    out = []
    for n in st.nbs:
        if n.rel == maker:
            continue
        steps = (n.rf or {}).get("steps") or []
        in_run = any(isinstance(f, dict) and f.get("path") == file
                     for s in steps if isinstance(s, dict)
                     for f in (s.get("reads") or []) + (s.get("needs") or []))
        if in_run or any(layout.matches(pattern, file) for _, pattern in n.needs_rb):
            out.append(n.rel)
    return out


def _item_unit(path):
    """'items/<name>' when a Runbook-relative path lies in an Item folder, else None."""
    parts = path.split("/")
    return "/".join(parts[:2]) if parts[0] == "items" and len(parts) > 2 else None


def _waiting(root, file):
    """For a file in the results/ of an Item folder: where a run of the Item notebook writes its new version
    (cache/items/<name>/rebuilt/...), which is the path the run file names. None for any other file."""
    unit = _item_unit(file)
    pre = f"{unit}/{item_notebook.RESULTS}/"
    if unit is None or not file.startswith(pre):
        return None
    return layout.runbook_rel(root, layout.rebuilt_dir(Path(root) / unit) / file[len(pre):])


def _waiting_place(root, file):
    """The place of the step that wrote the new version of a file of an Item folder's results/, or None. A
    run file written before the cache was moved names that file through the item's link
    (items/<name>/cache/rebuilt/...), so both spellings are asked."""
    new = _waiting(root, file)
    if new is None:
        return None
    for path in dict.fromkeys((new, layout.cache_spelling(new), layout.unit_spelling(new))):
        place = where.of_file(root, path)
        if place is not None:
            return place
    return None


def _item(root, notebook, file):
    """{"name", "kept", "new_version"} when an Item notebook made the file. kept: the file is the item's kept
    image or one of its kept files (item.json), which a run never overwrites. new_version: where a run writes
    the new version of a file of results/ (null for other files)."""
    unit = _item_unit(notebook)
    if unit is None:
        return None
    kept = set()
    try:
        obj = json.loads((root / unit / item_notebook.ITEM_JSON).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        obj = None
    if isinstance(obj, dict):
        image = obj.get("image") if isinstance(obj.get("image"), dict) else {}
        names = [image.get("file")] + [f.get("path") for f in obj.get("files") or [] if isinstance(f, dict)]
        kept = {posixpath.normpath(f"{unit}/{n}") for n in names if isinstance(n, str) and n}
    return {"name": unit.split("/")[1], "kept": file in kept, "new_version": _waiting(root, file)}


def answer(root, file, st=None, sources=None, asked=None):
    """What made one file (relative to the Runbook), as the dict of the module text. `asked`: the id of the
    Report that was asked for, when it was an id; its entry is then the first of "report"."""
    root = Path(root)
    st = st or status.load(root)
    from cartoagent import runbook as rbmod
    name = rbmod.reach(root)      # how a command names this Runbook from the current folder
    place = where.of_file(root, file)
    if place is None:
        # a run of an Item notebook never writes into results/: the run file names the new version in cache/
        place = _waiting_place(root, file)
    out = {"file": file, "exists": (root / file).is_file(), "report": _report_lines(sources, file, asked),
           "rests_on": _rests_on(sources, file, asked), "made": "no notebook", "notebook": None, "command": None, "cell": None, "heading": None,
           "edited_since": False, "context_changed": False, "values": [], "reads": [], "reads_outside": 0,
           "records": [], "read_by": [], "item": None, "to_try": None, "message": None}
    if place is not None:
        nb = place["notebook"]
        out.update(made="step", notebook=nb, command=place["command"], cell=place["cell"],
                   heading=place["heading"], edited_since=place["edited_since"],
                   context_changed=place["context_changed"], values=_values(place), reads=place["reads"],
                   reads_outside=place["reads_outside"], records=place["records"],
                   item=_item(root, nb, file))
        if out["item"]:
            out["made"] = "item"
        run_name = _run_name(root, nb)
        if place["cell"] is not None:
            out["to_try"] = f"cartoagent notebook run {run_name} --cells {place['cell']} --runbook {name}"
        elif place["edited_since"]:
            out["message"] = ("the cell that made this file was edited since, so it cannot be told which cell "
                              "it is now. The file on disk is from before the edit. To see what is out of "
                              f"date: cartoagent notebook status --runbook {name}")
        else:
            out["message"] = place["problem"] or "the cell that made this file is not found in the notebook"
    elif file in _names_tables(st.meta):
        out.update(made="judgement", message=NAMES_TABLE)
    elif st.is_judgement(file):
        out.update(made="judgement", message=JUDGEMENT)
    elif (st.maker(file) is None or st.maker(file).rel.startswith("summary/")) and _written_by(root, file):
        # a file cartoagent itself writes outside a step of a notebook: the Report page and its small copies
        # (the Report notebook may list the page among what it makes; no cell of it writes the page)
        by = _written_by(root, file)
        command = "report export" if by["by_report"] or by["command"].startswith("report ") else by["command"]
        via = f" (through `cartoagent {by['command']}`, which the Report notebook runs)" \
            if command != by["command"] else ""
        out.update(made="command", command=f"cartoagent {command}", records=[by["record"]],
                   message=f"written by `cartoagent {command}`{via}, not by a step of a notebook; run that "
                           "command to write it again")
        if command == "report export":
            out["to_try"] = f"cartoagent report export --runbook {name}"
    else:
        maker = st.maker(file)
        if maker is not None:
            free = bool(maker.free)
            out.update(made="free cell code" if free else "no step", notebook=maker.rel)
            out["message"] = (
                "this notebook lists the file among what it makes, and no cartoagent command of it is on "
                "record as writing it: " +
                ("it is written by Python code in a cell that is not a cartoagent command, so there is no "
                 "Record and no cell can be named here." if free else
                 "the notebook has not been run, or the cell that wrote the file is gone."))
            out["to_try"] = f"cartoagent notebook run {_run_name(root, maker.rel)} --runbook {name}"
        else:
            out["message"] = NO_NOTEBOOK
    out["read_by"] = _read_by(st, file, out["notebook"])
    return out


# ------------------------------------------------------------------------------------------------ printing

def _report_one(r):
    text = f"Report {r['kind']} {r['id']}"
    if r["kind"] == "number":
        row = r.get("row")
        found = isinstance(row, int) and row >= 1
        text += (f" = row {row}" if found else " = a row that was not found") + f", column {r.get('column')}"
    if r["claims"]:
        text += "; behind claim" + ("s " if len(r["claims"]) > 1 else " ") + ", ".join(r["claims"])
    return text


def _print(a, name, asked=None):
    rows = a["report"]
    mine = [r for r in rows if r["id"] == asked]
    others = [r for r in rows if r["id"] != asked]
    gone = "" if a["exists"] else "   (the file is not on this computer)"

    def line(label, text):
        echo(f"  {label:<9} {text}")

    # an id was asked: only that id on the first line; what else the Report takes from the file on the next
    first = mine or rows
    echo(a["file"] + ("   (" + " · ".join(_report_one(r) for r in first) + ")" if first else "") + gone)
    if mine and others:
        line("also", "the Report also takes from this file: "
             + ", ".join(dict.fromkeys(f"{r['kind']} {r['id']}" for r in others)))
    if a["notebook"]:
        text = a["notebook"]
        if a["cell"] is not None:
            text += f", cell {a['cell']}"
            text += f', under "{a["heading"]}"' if a["heading"] else ", with no heading above it"
        line("made by", text)
    if a["rests_on"]:
        n = len(a["rests_on"])
        shown = a["rests_on"][:SHOWN]
        line("reads", f"{n} Judgement file{'s' if n != 1 else ''} ({RESTS_ON if n != 1 else RESTS_ON_ONE}): "
             + ", ".join(shown) + (f", and {n - len(shown)} more (all of them with --json)" if n > len(shown) else ""))
    if a["item"]:
        item = a["item"]["name"]
        if a["item"]["kept"]:
            line("item", f"Display item {item}. This is a kept file of it: a run never overwrites it and "
                         f"writes the new version to {a['item']['new_version']}. To compare the two: "
                         f"cartoagent figures verify {item} --runbook {name}. The new version becomes the "
                         f"kept one only on your word: cartoagent figures accept {item} --runbook {name}")
        else:
            line("item", f"Display item {item}. This file is not one of its kept files.")
    if a["message"]:
        line("note", a["message"])
    if a["context_changed"]:
        line("note", "a value or a cell above this cell was edited since the file was made")
    if a["values"]:
        line("values", "; ".join(f"{', '.join(g['names'])} (cell {g['cell']})" for g in a["values"]))
    reads = [r["path"] for r in a["reads"]]
    if reads or a["reads_outside"]:
        shown = reads[:SHOWN]
        text = ", ".join(shown)
        if len(reads) > len(shown):
            text += f", and {len(reads) - len(shown)} more (all of them with --json)"
        if a["reads_outside"]:
            n = a["reads_outside"]
            text += ("; " if text else "") + f"{n} file{'s' if n != 1 else ''} outside the Runbook"
        line("reads", text)
    if a["read_by"]:
        line("read by", ", ".join(a["read_by"]))
    if a["to_try"]:
        line("to try", a["to_try"])


# ------------------------------------------------------------------------------------------------ the command

def run(args):
    text = str(args.target).strip()
    near = [text] if text and Path(text).exists() else []
    root = C.need_layout(C.runbook_root(args, near=near))
    sources = pages.read_sources(root)
    files = list(dict.fromkeys(e["file"] for e in pages.entries_of(sources, id=text)
                               if isinstance(e.get("file"), str) and e["file"]))
    st = status.load(root)
    asked = text if files else None
    if not files:
        file = _as_file(root, text) if text else None
        known = file is not None and (
            (root / file).is_file() or where.of_file(root, file) is not None
            or st.is_judgement(file) or st.maker(file) is not None)
        if not known:
            what = (f"'{text}' lies outside the Runbook {root.name}" if text and file is None else
                    f"'{text}' is not an id of the Report of the Runbook {root.name}, and not a file of it")
            raise UserFixableError(f"{what}. {_ids_sentence(sources)}")
        files = [file]
    from cartoagent import runbook as rbmod
    results = [answer(root, f, st=st, sources=sources, asked=asked) for f in files]
    for n, a in enumerate(results):
        if n:
            echo()
        _print(a, rbmod.reach(root), asked)
    return {"runbook": root.name, "asked": text, "results": results}
