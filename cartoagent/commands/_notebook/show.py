"""`cartoagent notebook show`: the code and notes of one notebook, cell by cell.

Each cell is printed as `[number] kind` and its text. The number is the cell's place in the file, the one
`notebook run --cells` takes. kind is one of: text (a note), declaration (the cell with the needs / makes
list), constants (only sets plain values), step (calls of the cell helper), free (other Python code), empty.
With --outputs the stored text outputs follow each cell, each cut at 2 000 characters; a stored image is named
by its type and never printed. Nothing is run.
"""

from cartoagent.cli import echo
from cartoagent.errors import UserFixableError
from cartoagent.notebook import hashing, layout, parse

from . import _common as C

OUTPUT_CHARS = 2000


def register(sub):
    p = sub.add_parser(
        "show", help="the code and notes of one notebook, cell by cell (the way to read a notebook)",
        description="Print each cell of a notebook as `[number] kind` and its text; kind is text, declaration, "
                    "constants, step, free or empty. With --outputs also the stored text outputs, each cut at "
                    "2 000 characters; images are named, never printed. Nothing is run.")
    p.add_argument("notebook", metavar="NOTEBOOK", help=C.NOTEBOOK_HELP)
    C.add_runbook_arg(p)
    p.add_argument("--outputs", action="store_true", help="also show the stored text outputs of each code cell")
    p.add_argument("--cells", metavar="I,J", help="only these cells (numbers as this command prints them)")
    p.set_defaults(func=run)


def _text(value):
    return "".join(value) if isinstance(value, list) else str(value or "")


def _cut(text):
    if len(text) <= OUTPUT_CHARS:
        return text, False
    return text[:OUTPUT_CHARS], True


def outputs_of(cell):
    """The stored outputs of one code cell as [{type, text[, cut]} | {type: 'image', mime}]."""
    out = []
    for o in cell.get("outputs") or []:
        kind = o.get("output_type")
        if kind == "stream":
            text, cut = _cut(_text(o.get("text")))
            row = {"type": o.get("name") or "stream", "text": text}
        elif kind == "error":
            text, cut = _cut(f"{o.get('ename')}: {o.get('evalue')}")
            row = {"type": "error", "text": text}
        elif kind in ("display_data", "execute_result"):
            data = o.get("data") or {}
            out += [{"type": "image", "mime": k} for k in sorted(data) if k.startswith("image/")]
            key = next((k for k in ("text/markdown", "text/plain") if k in data), None)
            if key is None:
                out += [{"type": "other", "mime": k} for k in sorted(data) if not k.startswith("image/")]
                continue
            text, cut = _cut(_text(data[key]))
            row = {"type": "markdown" if key == "text/markdown" else "text", "text": text}
        else:
            continue
        if cut:
            row["cut"] = True
        out.append(row)
    return out


def run(args):
    root = C.need_layout(C.runbook_root(args, near=[args.notebook]))
    path = layout.resolve(root, args.notebook)
    try:
        nb = parse.read(path)
    except ValueError as e:
        raise UserFixableError(str(e)) from e
    rows = hashing.cells(nb)
    if args.cells:
        want = C.cell_numbers(args.cells)
        wrong = [c for c in want if c >= len(rows) or c < 0]
        if wrong:
            raise UserFixableError(f"{layout.rel_to_root(root, path)} has cells 0 to {len(rows) - 1}; no cell "
                                   + ", ".join(str(c) for c in wrong))
        rows = [r for r in rows if r["index"] in want]
    cells = []
    for r in rows:
        cell = {"index": r["index"], "id": r.get("id"), "type": r["type"], "kind": r["kind"], "source": r["source"]}
        if args.outputs and r["type"] == "code":
            cell["outputs"] = outputs_of(nb["cells"][r["index"]])
        cells.append(cell)
        echo(f"[{cell['index']}] {cell['kind']}")
        echo(cell["source"].rstrip("\n"))
        for o in cell.get("outputs") or []:
            if "text" in o:
                echo(f"  -- output ({o['type']})" + (", cut at 2 000 characters" if o.get("cut") else ""))
                echo(o["text"].rstrip("\n"))
            else:
                echo(f"  -- output ({o['type']} {o['mime']}, not printed)")
        echo()
    return {"notebook": layout.rel_to_root(root, path), "cells": cells}
