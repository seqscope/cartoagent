"""`cartoagent params show|init`: read and start Parameter files (tuned gate values with their provenance).

show  prints every value of one or more Parameter files or carto-ops profile directories, merged in order (a later
      one wins per value): module, key, value, class, source.
          cartoagent params show runbooks/<name>/params/sections.yaml [--module sections]
init  copies the values of a Parameter file or profile directory into a new Parameter file, marking each one
      INHERITED with source 'copied from <path>' (the original class, source, provenance text and note go into
      its note): a value tuned
      on another dataset is a starting point here, not a calibration.
          cartoagent params init --from PROFILE_DIR -o runbooks/<name>/params/tissue.yaml [--module kit]

A Parameter file is dataset data: keep it in the Runbook, never in the package or a skill (see cartoagent/params.py).
"""

import json
from pathlib import Path

import yaml

from cartoagent import params as PM, tools
from cartoagent.cli import add_group, echo
from cartoagent.errors import UserFixableError


def register(subparsers):
    sub = add_group(subparsers, "params", help="Parameter files: show their values, start one from another",
                    description="A Parameter file holds tuned gate values with their provenance (class and source). "
                                "Commands read one with --params FILE|DIR; a flag on the command line overrides it, "
                                "and a value tuned on one dataset that neither gives exits 4. Keep Parameter files "
                                "in the Runbook.")

    p = sub.add_parser("show", help="print the values of Parameter files: module, key, value, class, source",
                       description="Print the merged values of one or more Parameter files (YAML or JSON) or "
                                   "carto-ops profile directories; a later one overrides an earlier one per value.")
    p.add_argument("paths", nargs="+", metavar="FILE|DIR", help="Parameter file or carto-ops profile directory")
    p.add_argument("--module", "-M", action="append", default=[],
                   help="show only this module (repeatable)")
    p.set_defaults(func=run_show)

    p = sub.add_parser("init", help="start a Parameter file from another one, every value marked INHERITED",
                       description="Copy the values of a Parameter file or carto-ops profile directory into a new "
                                   "Parameter file. Each value is marked INHERITED with source 'copied from <path>'; "
                                   "its original class, source, provenance text and note are kept in its note. "
                                   "Review each value before "
                                   "relying on it: a value tuned on another dataset is not calibrated here.")
    p.add_argument("--from", dest="src", action="append", required=True, metavar="FILE|DIR",
                   help="Parameter file or carto-ops profile directory to copy (repeatable; a later one wins)")
    p.add_argument("--out", "-o", required=True,
                   help="the new Parameter file: .yaml / .yml (default form) or .json")
    p.add_argument("--module", "-M", action="append", default=[], help="copy only this module (repeatable)")
    p.add_argument("--force", action="store_true", help="overwrite --out if it exists")
    p.set_defaults(func=run_init)


def _fmt(v):
    s = json.dumps(v, default=str) if not isinstance(v, str) else v
    return s if len(s) <= 60 else s[:57] + "..."


def _select(P, modules):
    unknown = [m for m in modules if m not in P.modules()]
    if unknown:
        raise UserFixableError(f"module(s) not in {', '.join(P.files)}: {', '.join(unknown)} "
                               f"(modules: {', '.join(P.modules()) or 'none'})")
    rows = P.rows()
    return [r for r in rows if not modules or r["module"] in modules]


def run_show(args):
    P = PM.load(args.paths)
    rows = _select(P, args.module)
    echo(f"params show  {', '.join(P.files)}  ({len(rows)} values in {len({r['module'] for r in rows})} modules)")
    if rows:
        cols = ("module", "key", "value", "class", "source")
        table = [[r["module"], r["key"], _fmt(r["value"]), r["class"], r["source"]] for r in rows]
        widths = [min(max(len(c), *(len(t[i]) for t in table)), 60) for i, c in enumerate(cols)]
        echo("  ".join(c.ljust(w) for c, w in zip(cols, widths)).rstrip())
        for t in table:
            echo("  ".join(x.ljust(w) for x, w in zip(t, widths)).rstrip())
    return {"files": P.files, "modules": sorted({r["module"] for r in rows}), "rows": rows}


def _inherited_note(r):
    """'was CLASS (source: S)[: provenance free text][; note: N]': the original class, source, provenance and
    note all survive (a provenance that is only the class word adds nothing and is skipped)."""
    out = f"was {r['class']} (source: {r['source']})"
    why = PM.provenance_text(r.get("provenance"))
    if why:
        out += f": {why}"
    if r.get("note"):
        out += f"; note: {r['note']}"
    return out


def run_init(args):
    out = Path(args.out)
    suffix = out.suffix.lower()
    if suffix not in (".yaml", ".yml", ".json"):
        raise UserFixableError(f"--out must end in .yaml, .yml or .json, got {args.out}")
    if out.exists() and not args.force:
        raise UserFixableError(f"{out} exists: pass --force to overwrite it")
    P = PM.load(args.src)
    rows = _select(P, args.module)
    doc = {}
    for r in rows:
        doc.setdefault(r["module"], {})[r["key"]] = {
            "value": r["value"], "class": "INHERITED", "source": f"copied from {r['file']}",
            "note": _inherited_note(r)}
    if tools.is_dry_run():
        echo(f"dry-run: would write {out} ({len(rows)} values)")
        return {"dry_run": True, "path": str(out), "n_values": len(rows)}
    tools.ensure_parent(out)
    header = (f"Parameter file started by `cartoagent params init` from {', '.join(P.files)}.\n"
              "Every value is INHERITED: review it, and change class and source when you tune or rule on it.")
    if suffix == ".json":
        out.write_text(json.dumps({"_comment": header, **doc}, indent=1, allow_nan=False) + "\n")
    else:
        out.write_text("".join(f"# {line}\n" for line in header.splitlines()) +
                       yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=120))
    PM.read(out)                                       # what was written reads back
    prov = tools.write_provenance(str(out)[:-len(out.suffix)], inputs={"from": P.files}, outputs=[out],
                                  params={"modules": args.module or P.modules()})
    echo(f"params init  {len(rows)} values from {', '.join(P.files)} -> {out} (all INHERITED)")
    return {"path": str(out), "from": P.files, "n_values": len(rows),
            "modules": sorted(doc), "provenance": str(prov) if prov else None}
