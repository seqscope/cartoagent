"""`cartoagent notebook graph`: which notebook needs what another makes, and the order of a run.

The graph is worked out from the needs / makes lists of the notebooks alone, never from the files on disk, so it
is the same after a deletion and on a fresh clone. An arrow A -> B means: B needs a file that A makes. A common
notebook with no arrow leaving it is an exploration notebook. Broken layout rules are listed (an item that reads
another item, a common notebook that reads an item or the summary, a cycle, a needed result no notebook makes).

--format text (default), json, dot (Graphviz) or mermaid; -o / --out FILE writes it to a file instead of printing it.
"""

import json
from pathlib import Path

from cartoagent import tools
from cartoagent.cli import echo, json_mode
from cartoagent.notebook import status as S

from . import _common as C
from .status import state_text

FORMATS = ("text", "json", "dot", "mermaid")


def register(sub):
    p = sub.add_parser(
        "graph", help="which notebook needs what another makes, and the order of a run",
        description="The graph of a Runbook's notebooks, from their needs / makes lists alone: nodes (kind, "
                    "whether it is a required notebook, state), arrows with the files behind each, the order of a run and "
                    "the layout rules that are broken. Reads only.")
    C.add_runbook_arg(p)
    p.add_argument("--format", choices=FORMATS, default="text", help="how to print it (default %(default)s)")
    p.add_argument("-o", "--out", metavar="FILE", help="write it to this file instead of printing it")
    p.set_defaults(func=run)


def _ids(nodes):
    return {n["notebook"]: f"n{i}" for i, n in enumerate(nodes)}


def _label(n):
    return n["notebook"].rsplit("/", 1)[-1][:-len(".ipynb")]


def as_text(g):
    out = ["notebooks, in the order of a run:"]
    by = {n["notebook"]: n for n in g["nodes"]}
    for i, name in enumerate(g["run_order"], 1):
        n = by[name]
        out.append(f"  {i}. {name} ({n['kind']}; {'exploration' if n['exploration'] else 'required'}; "
                   f"{n['state_text']})")
    out.append("arrows (maker -> reader: files):" if g["edges"] else "no notebook needs what another makes")
    for e in g["edges"]:
        out.append(f"  {e['from']} -> {e['to']}: " + ", ".join(e["files"]))
    for r in g["rules"]:
        out.append(f"layout rule broken: {r['rule']}: {r['notebook']}" + (f" ({r['path']})" if r.get("path") else ""))
    return "\n".join(out) + "\n"


def as_dot(g):
    ids = _ids(g["nodes"])
    out = ["digraph notebooks {", "  rankdir=LR;", "  node [shape=box];"]
    for n in g["nodes"]:
        style = ", style=dashed" if n["exploration"] else ""
        out.append(f'  {ids[n["notebook"]]} [label="{_label(n)}\\n{n["state_text"]}"{style}];')
    for e in g["edges"]:
        out.append(f'  {ids[e["from"]]} -> {ids[e["to"]]} [label="{len(e["files"])} file(s)"];')
    return "\n".join(out + ["}"]) + "\n"


def as_mermaid(g):
    ids = _ids(g["nodes"])
    out = ["graph LR"]
    for n in g["nodes"]:
        out.append(f'  {ids[n["notebook"]]}["{_label(n)}<br/>{n["state_text"]}"]')
    for e in g["edges"]:
        out.append(f'  {ids[e["from"]]} -->|{len(e["files"])} file(s)| {ids[e["to"]]}')
    return "\n".join(out) + "\n"


def run(args):
    root = C.need_layout(C.runbook_root(args))
    state = S.judge(root)
    raw = S.graph(root)
    nodes = [{"notebook": r["notebook"], "unit": r["unit"], "kind": r["kind"], "required": r["required"],
              "exploration": r["exploration"], "state": r["primary"], "state_text": state_text(r),
              "out_of_date": r["out_of_date"]} for r in state["notebooks"]]
    g = {"nodes": nodes, "edges": [dict(e) for e in raw["edges"]], "run_order": list(raw["run_order"]),
         "rules": [dict(r) for r in raw["rules"]]}
    text = {"text": as_text, "dot": as_dot, "mermaid": as_mermaid,
            "json": lambda x: json.dumps(x, indent=1) + "\n"}[args.format](g)
    if args.out:
        out = Path(args.out)
        if tools.is_dry_run():
            echo(f"would write {out}")
            return dict(g, would_write=str(out))
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        echo(f"wrote {out}")
        return dict(g, out=str(out))
    if not json_mode():
        echo(text.rstrip("\n"))
    return g
