"""`cartoagent report init | check | build`: a Runbook's Summary as a LOCAL, self-contained interactive HTML.

  cartoagent report init  --runbook kidney-first-look      # starter spec: <runbook>/summary/report.yaml
  cartoagent report check --runbook kidney-first-look      # paths exist, numbers resolve, references defined
  cartoagent report build --runbook kidney-first-look      # -> <runbook>/summary/report.html
  cartoagent report image results/plots/x.png summary/x.webp   # a plot into the Summary, lossless WebP

The spec (YAML) lists one round of findings: claims with an honest status and their evidence, named numbers
read from TSV rows, display items (images, Sankey JSON, TSV tables, text), open questions, commands and
provenance globs. `build` embeds the images (base64; large PNGs as lossless WebP) so the HTML is one file, snapshots
the round into <html dir>/report/history/round-NNN.{json,spec.yaml} and shows what changed since the previous
round. Nothing is uploaded or published: the HTML is a local file.

The Record of `build` (<html without .html>.report.provenance.json) lists under `inputs.files` every file the
build read, each with its sha256: the spec, the tables of the numbers and table items, the Sankey specs, the
images, the files under `commands:` and the Records matched by `provenance:`. Run as a step of a notebook
(`nb.step("report check", ...)`, `nb.step("report image", ...)`), `check` and `image` write a Record too
(<spec without .yaml>.check.provenance.json, <copy without its ending>.image.provenance.json), so the notebook's
run file lists what the step read; outside a notebook they write none, as before. A table that a notebook made
(under common/<group>/results/ or items/<name>/results/ of the same Runbook) is linked from the page where it
lies; any other file outside the page's folder is named, not linked.

A Runbook whose words are in `summary/claims.yaml` has a Report notebook, and its page is made another way
(`cartoagent.report.shapes` has the files):

  cartoagent report export  --runbook NAME      # run the Report notebook clean, write the Report or a Draft report
  cartoagent report recheck --runbook NAME --claim c1 --note "..."   # record that a claim was read again
  cartoagent report convert --runbook NAME      # from summary/report.yaml to claims.yaml and the Report notebook

There `report check` with no SPEC runs the Report notebook and lists what is pending without writing a page, and
`report build` stops and names `report export` whenever its page would go into that Runbook's summary/. A
Runbook that has notebooks and neither `summary/claims.yaml` nor `summary/report.yaml` is kept the same way:
`init` and `build` write nothing into its summary/ and name `notebook new --report`. `report check SPEC`, a
page built outside a Runbook's summary/, a Runbook without notebooks, and a Runbook that still has its
`summary/report.yaml` (until `report convert`) are what they were.

Ported from miniagent's `ma report` (see PROVENANCE.tsv); `--use-case` became `--runbook`.
"""

import argparse
import json
import logging
import os
import shlex
import time
from pathlib import Path

from cartoagent import __version__, cli, tools
from cartoagent import runbook as rbmod
from cartoagent.errors import UserFixableError
from cartoagent.notebook import layout

log = logging.getLogger("cartoagent")

SPEC_NAME = "report.yaml"
HTML_NAME = "report.html"
SUMMARY_DIR = "summary"

TEMPLATE = """\
# Report spec for `cartoagent report build`: the Runbook's Summary. Rewrite it each round.
# Paths are relative to `base:` (relative to this file; here: the Runbook folder).
title: {title}
runbook: {name}
round: 1                       # bump each round; the build diffs against the previous round
# date: YYYY-MM-DD             # default: today
base: {base}
summary: |
  One paragraph: what was asked, what was done this round, the headline finding.
context:
{context}
numbers:
  example_cov:
    label: "Coverage of <LAYER> in <ROI>"
    tsv: results/<roi>.composition.tsv
    row: {{roi: <ROI>, layer: <LAYER>, K: 0}}
    col: coverage
    format: ".1%"
claims:
  - id: c1
    title: "Key message, as the user phrased it"
    status: open               # supported | partial | not-supported | open
    statement: "What the evidence says, with numbers like {{{{num:example_cov}}}}."
    evidence:
      - item: composition
      - number: example_cov
    interpretation: "What it means and what it does not."
    caveats:
      - "Coverage, panel gaps, DRAFT factor names, ROI choice ..."
items:
  - id: composition
    kind: image
    title: "Composition"
    path: results/<roi>.composition.png
    group: "Region 1"
    caption: "What the figure shows."
  # - {{id: flow, kind: sankey, spec: results/<roi>.sankey.json, png: results/<roi>.sankey.png}}
  # - {{id: table, kind: table, path: results/<roi>.composition.tsv, max_rows: 50}}
questions:
  - "What the user must decide next."
commands:
  - {{title: run.sh, path: run.sh}}
provenance:
  - results/**/*.provenance.json
"""


# ---------------------------------------------------------------- locating the Runbook and the spec

def _runbook_of(path):
    """(name, folder) of the Runbook a path lies in (a parent holding runbook.yaml), or (None, None)."""
    p = Path(os.path.expanduser(str(path))).absolute()
    for parent in [p] + list(p.parents):
        if (parent / "runbook.yaml").is_file():
            return parent.name, parent
    return None, None


def _active_runbook(args, near=None):
    """(name, folder) of the Runbook this call works on: --runbook, else the Runbook `near` (a spec or output
    path) lies in, else $CARTOAGENT_RUNBOOK, else the Runbook the current folder lies in; (None, None) when
    there is none. --runbook and $CARTOAGENT_RUNBOOK take a name or a folder."""
    if args.runbook:
        return args.runbook, _named(args.runbook)
    if near:
        name, folder = _runbook_of(near)
        if folder is not None:
            return name, folder
    env = (os.environ.get("CARTOAGENT_RUNBOOK") or "").strip()
    if env:
        return env, _named(env)
    here = rbmod.standing_in() if not near else None     # a SPEC or --out outside every Runbook stays on its own
    if here is not None:
        return here.name, here
    return None, None


def _named(text):
    """The Runbook folder a name or a folder path leads to (a relative path counts from the current folder)."""
    as_path = Path(os.path.expanduser(str(text)))
    if (as_path / "runbook.yaml").is_file():
        return as_path.resolve()
    return rbmod.find(text)[1]


def _opt(folder, name=None):
    """` --runbook X` for a command a message gives: the X that reaches the folder this call works on."""
    if folder is not None:
        return rbmod.option(folder)
    return f" --runbook {name}" if name else ""


def _spec_path(args):
    """(spec path, runbook name, runbook folder) for check/build."""
    name, folder = _active_runbook(args, near=args.spec)
    if args.spec:
        return Path(args.spec), name, folder
    if folder is None:
        raise UserFixableError("give the report spec (SPEC) or the Runbook (--runbook NAME, or $CARTOAGENT_RUNBOOK); "
                               "`cartoagent report init --runbook NAME` writes a starter spec")
    spec = folder / SUMMARY_DIR / SPEC_NAME
    if not spec.is_file():
        raise UserFixableError(f"{spec} not found: write it with `cartoagent report init{_opt(folder, name)}`")
    return spec, name, folder


def _base(args, folder):
    """Base of relative spec paths when the spec has no `base:` key: --base, else the Runbook folder."""
    if args.base:
        return args.base
    return str(folder) if folder is not None else None


# ---------------------------------------------------------------- init

def _context_lines(meta, folder):
    ds = meta.get("datasets") or {}
    lines = []
    if isinstance(ds, dict) and ds:
        from cartoagent import runbook as rbmod
        for alias, ref in ds.items():
            shown = rbmod.alias_ref(ref)
            lines.append(f"  {json.dumps('Dataset ' + str(alias))}: {json.dumps('`' + str(shown) + '`')}")
    else:
        lines.append('  Dataset: "<Dataset id>, Sample <SAMPLE>"')
    lines.append('  Layers: "<MODEL>, <CELL MODEL>-cell"')
    if folder is not None:
        lines.append(f"  Runbook: {json.dumps(folder.name)}")
    return "\n".join(lines)


def run_init(args):
    name, folder = _active_runbook(args, near=args.out)
    if args.out:
        out = Path(args.out)
    elif folder is not None:
        out = folder / SUMMARY_DIR / SPEC_NAME
    else:
        raise UserFixableError("give --runbook NAME (spec goes to <runbook>/summary/report.yaml) or --out SPEC.yaml")
    if out.suffix.lower() not in (".yaml", ".yml"):
        raise UserFixableError(f"--out must end in .yaml: {out}")
    if out.exists() and not args.force:
        raise UserFixableError(f"{out} exists (pass --force to overwrite)")
    owner = _report_summary_of(out, folder)
    if owner is not None and _written_from(owner) == "notebooks":
        raise UserFixableError(_not_here(owner, "init"))
    meta = rbmod.load_meta(folder) if folder is not None else {}
    title = args.title or (f"{meta.get('title') or name}: findings" if folder is not None else
                           f"{out.parent.name}: findings")
    base = os.path.relpath(folder.absolute(), out.parent.absolute()) if folder is not None else "."
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(TEMPLATE.format(title=json.dumps(title), name=json.dumps(name) if name else "null",
                                   base=json.dumps(base), context=_context_lines(meta, folder)),
                   encoding="utf-8")
    cli.echo(f"{out}\nnext: edit it (claims, numbers, items), then `cartoagent report check"
             + (f"{_opt(folder, name)}`" if name else f" {out}`"))
    return {"spec": str(out), "runbook": name, "runbook_path": str(folder) if folder is not None else None}


# ---------------------------------------------------------------- check

def _read_entries(files):
    """The files a report command read, as the `files` list under `inputs` of its Record (each gets its sha256
    and size there)."""
    return [{"file": str(f)} for f in files]


def run_check(args):
    from cartoagent import report as R
    name, folder = _on_report_route(args)
    if folder is not None:
        return _check_report(args, name, folder)
    spec_path, name, folder = _spec_path(args)
    spec, numbers, pr = R.check(spec_path, base=_base(args, folder))
    for w in pr.warnings:
        cli.echo(f"WARNING\t{w}")
    for e in pr.errors:
        cli.echo(f"ERROR\t{e}")
    nums = []
    for nid, n in numbers.items():
        src = n["source"]
        nums.append({"id": nid, "label": n.get("label"), "value": n.get("value"), "display": n["display"],
                     "source": src})
        if args.numbers:
            where = f"{src['tsv']}\trow {src['row_index'] + 1}\t{src['col']}" if src else "literal\t\t"
            cli.echo(f"NUMBER\t{nid}\t{n['display']}\t{where}")
    cli.echo(f"{spec_path}: {len(spec.claims)} claims, {len(spec.items)} items, {len(numbers)} numbers, "
             f"{len(spec.questions)} questions; {len(pr.errors)} errors, {len(pr.warnings)} warnings")
    if tools.in_notebook_step():
        # a step of a notebook: the Record says which files the check read, so the notebook's run file lists them
        tools.write_provenance(str(Path(spec_path).with_suffix("")), kind="check",
                               inputs={"spec": str(spec_path), "files": _read_entries(R.files_read(spec))},
                               outputs=[], params={"runbook": name, "strict": bool(args.strict)},
                               notes={"errors": list(pr.errors), "warnings": list(pr.warnings)})
    if pr.errors or (args.strict and pr.warnings):
        raise UserFixableError(f"report spec {spec_path} has {len(pr.errors)} error(s)"
                               + (f" and {len(pr.warnings)} warning(s) (--strict)" if args.strict else "")
                               + (":\n  - " + "\n  - ".join(pr.errors) if pr.errors else ""))
    return {"spec": str(spec_path), "runbook": name, "base": str(spec.base), "n_claims": len(spec.claims),
            "n_items": len(spec.items), "n_numbers": len(numbers), "n_questions": len(spec.questions),
            "errors": list(pr.errors), "warnings": list(pr.warnings), "numbers": nums}


# ---------------------------------------------------------------- build

def run_build(args):
    from cartoagent import report as R
    name, folder = _on_report_route(args, notebooks=True)
    if folder is not None:
        raise UserFixableError(_not_here(folder, "build", name))
    spec_path, name, folder = _spec_path(args)
    if args.out:
        out = Path(args.out)
    elif folder is not None:
        out = folder / SUMMARY_DIR / HTML_NAME
    else:
        raise UserFixableError(f"give --out HTML: {spec_path} is not inside a Runbook (or pass --runbook NAME, "
                               "whose Summary goes to <runbook>/summary/report.html)")
    if out.suffix.lower() not in (".html", ".htm"):
        raise UserFixableError(f"--out must end in .html: {out}")
    owner = _report_summary_of(out, folder)
    if owner is not None:
        raise UserFixableError(_not_here(owner, "build"))
    res = R.build(spec_path, out, base=_base(args, folder), history_dir=args.history_dir,
                  history=not args.no_history, max_px=args.max_px, max_image_mb=args.max_image_mb,
                  warn_mb=args.warn_mb, cdn=not args.no_cdn, keep_going=args.keep_going,
                  build_cmd=shlex.join(tools.command_line()), version=__version__,
                  git_commit=tools.git_commit())
    for w in res["warnings"]:
        log.warning("%s", w)
    for e in res["errors"]:
        log.warning("rendered with a placeholder (--keep-going): %s", e)
    prev = res["previous_round"]
    changes = res["diff_changes"]
    prov = tools.write_provenance(str(out.with_suffix("")), kind="report",
                                  inputs={"spec": str(spec_path), "files": _read_entries(res["files_read"])},
                                  outputs=[out] + res["history_files"],
                                  params={"runbook": name, "round": res["round"], "previous_round": prev,
                                          "size_mb": round(res["size_mb"], 2), "max_px": args.max_px,
                                          "max_image_mb": args.max_image_mb, "history": not args.no_history,
                                          "cdn": not args.no_cdn, "keep_going": args.keep_going},
                                  notes={"warnings": res["warnings"], "errors": res["errors"]},
                                  relative_to=folder)    # tracked in the Runbook's Summary: no machine paths
    from cartoagent.report import export as E
    hdir = Path(args.history_dir) if args.history_dir else R.default_history_dir(out)
    cli.echo(E.round_text({"round": res["round"], "previous_round": prev, "diff_changes": changes,
                           "history_dir": None if args.no_history else str(hdir)})
             + f"; {res['n_claims']} claims, {res['n_items']} items, {res['n_images']} images; "
               f"{res['size_mb']:.1f} MB")
    for o in [out] + res["history_files"] + ([prov] if prov else []):
        cli.echo(str(o))
    return {"html": str(out), "spec": str(spec_path), "runbook": name, "round": res["round"],
            "previous_round": prev, "diff_changes": changes, "n_claims": res["n_claims"],
            "n_items": res["n_items"], "n_images": res["n_images"], "size_mb": round(res["size_mb"], 3),
            "history_files": [str(p) for p in res["history_files"]], "provenance": str(prov) if prov else None,
            "errors": list(res["errors"])}


# ---------------------------------------------------------------- the Report route: export, check, recheck, convert

RECHECK_CMD = "cartoagent report recheck"


def _written_from(folder):
    """How the Report of the Runbook `folder` is written, when `report init` and `report build` must keep out of
    its summary/: "report" (it has summary/claims.yaml: `report export` writes the Report), "notebooks" (neither
    claims.yaml nor report.yaml, but it has notebooks: its Report is to be written from them, so a page of
    `report build` would check none of them), or None: `report build` writes the page as before. None is the
    earlier layout, a Runbook with no notebook yet, and a Runbook that has notebooks and still has its
    summary/report.yaml (it is built from that file until `report convert` changes it over)."""
    from cartoagent.notebook import layout
    from cartoagent.report import shapes
    how = shapes.route(folder)
    if how == "report":
        return "report"
    return "notebooks" if how is None and layout.notebooks(folder) else None


def _not_here(folder, command, name=None):
    """What `report init` and `report build` say when they would write into the summary/ of a Runbook whose
    Report comes from its notebooks (`_written_from`)."""
    from cartoagent.report import export as E
    opt = _opt(folder, name)
    export = f"`{E.EXPORT_CMD}{opt}`"
    if _written_from(folder) == "report":
        return (f"nothing was written: the Report of this Runbook is written only by {export}, which runs its "
                "notebooks and checks every number against them. Run that command; if it stops, tell the user "
                "what it says.")
    return (f"nothing was written: this Runbook has notebooks, so its Report is written from them by {export}, "
            f"which runs them and checks every number against them. A page of `cartoagent report {command}` would "
            f"check no notebook. Start the Report with `cartoagent notebook new --report{opt}`, then run {export}.")


def _report_summary_of(out, folder=None):
    """The folder of the Runbook whose summary/ the file `out` would be written into, when the Report of that
    Runbook comes from its notebooks (`_written_from`: it has summary/claims.yaml, or it has notebooks and no
    summary/report.yaml); None otherwise. Looked for in the Runbook this call works on (`folder`) and in the Runbook `out` lies in. A
    Runbook of the earlier layout (report.yaml, no notebook) is never named: `report build` writes its
    summary/report.html."""
    out = Path(os.path.abspath(os.path.expanduser(str(out)))).resolve()
    found = [Path(folder).resolve()] if folder is not None else []
    found += [p for p in out.parents if (p / "runbook.yaml").is_file()]
    for rb in found:
        try:
            out.relative_to(rb / SUMMARY_DIR)
        except ValueError:
            continue
        if _written_from(rb) is not None:
            return rb
    return None


def _on_report_route(args, notebooks=False):
    """(name, folder) of the Runbook when this call names no SPEC and the Runbook has summary/claims.yaml;
    (None, None) otherwise. notebooks=True (`report build`): also a Runbook that has notebooks and
    neither claims.yaml nor report.yaml. With a SPEC, `run_build` refuses only a page inside that Runbook's summary/
    (`_report_summary_of`); `report check SPEC` checks the spec as before."""
    if getattr(args, "spec", None):
        return None, None
    name, folder = _active_runbook(args)
    if folder is not None and _written_from(folder) in (("report", "notebooks") if notebooks else ("report",)):
        return name, folder
    return None, None


def _need_runbook(args, near=None):
    name, folder = _active_runbook(args, near=near)
    if folder is None:
        raise UserFixableError("give the Runbook (--runbook NAME, or $CARTOAGENT_RUNBOOK), or type the command "
                               "inside the Runbook's folder")
    return name, folder


def _export_result(res, name):
    """The JSON result of `report export` and of `report check` on the Report route."""
    from cartoagent.report import export as E
    keys = ("html", "draft", "is_draft", "pending", "pending_file", "round", "previous_round", "warnings", "errors",
            "record", "history_files", "copies", "n_claims", "n_marked", "n_items", "n_images", "script_figures")
    out = {k: res.get(k) for k in keys}
    out.update(runbook=name, size_mb=round(res["size_mb"], 3) if res.get("size_mb") is not None else None,
               next=E.next_commands(res["pending"], res.get("runbook_arg") or name) if res["is_draft"] else [],
               next_steps=E.next_steps(res["pending"], res.get("runbook_arg") or name) if res["is_draft"] else [],
               warnings_file=res.get("warnings_file"))
    return out


def run_export(args):
    from cartoagent.report import export as E
    name, folder = _need_runbook(args, near=args.out)
    quiet = not (cli.json_mode() or args.verbose)
    ran = []                # the progress lines of the Report notebook's run: one line for a person, all with -v
    started = time.monotonic()
    try:
        res = E.run(folder, out=args.out, strict=args.strict, cdn=not args.no_cdn, max_px=args.max_px,
                    max_image_mb=args.max_image_mb, warn_mb=args.warn_mb, progress=ran.append if quiet else None,
                    build_cmd=shlex.join(tools.command_line()), version=__version__,
                    git_commit=tools.git_commit())
    except Exception:
        for line in ran[-PROGRESS_KEPT:]:       # a run that stopped: where it was
            log.warning("%s", line)
        raise
    res["warnings_file"] = _write_warnings(folder, res["warnings"])
    if not quiet:
        # every warning on its own line (and in the `warnings` of --json)
        for w in res["warnings"]:
            log.warning("%s", w)
    else:
        # a person reads the last lines: the warnings are counted as the page counts them, and the full list
        # is in a file
        cli.echo(f"Ran the Report notebook and wrote the pages ({time.monotonic() - started:.0f} s).")
        shown = res["warnings_file"]
        try:
            shown = f"{Path(shown).resolve().relative_to(Path(folder).resolve()).as_posix()} (in the Runbook folder)"
        except (TypeError, ValueError):
            pass
        for line in E.warning_summary(res["warnings"], full_list=shown, check=res.get("check_warnings"),
                                      names=res.get("names"), runbook=res.get("runbook_arg")):
            cli.echo(line)
    for line in E.lines(res):
        cli.echo(line)
    return _export_result(res, name)


PROGRESS_KEPT = 6                          # progress lines shown when the Report notebook's run stops
WARNINGS_FILE = "report.warnings.txt"      # under summary/cache/: every warning of the last export, one a line


def _write_warnings(folder, warnings):
    """Write every warning of this export to summary/cache/report.warnings.txt (never tracked; replaced by each
    export, removed when there is none). Returns its path as text, or None when nothing was written."""
    try:
        if not warnings:
            (layout.cache_dir(Path(folder) / SUMMARY_DIR, make=False) / WARNINGS_FILE).unlink(missing_ok=True)
            return None
        path = layout.cache_dir(Path(folder) / SUMMARY_DIR) / WARNINGS_FILE
        path.write_text("".join(f"{w}\n" for w in warnings), encoding="utf-8")
    except (OSError, UserFixableError):
        return None
    return str(path)


def _check_report(args, name, folder):
    """`report check` in a Runbook with summary/claims.yaml: the export without its page."""
    from cartoagent.report import collect
    from cartoagent.report import export as E
    res = E.run(folder, write_page=False)
    for w in res["warnings"]:
        cli.echo(f"WARNING\t{w}")
    for e in res["errors"]:
        cli.echo(f"ERROR\t{e}")
    nums = []
    for nid, n in collect.read_collected(folder)["numbers"].items():
        src = n.get("source")
        nums.append({"id": nid, "label": n.get("label"), "value": n.get("value"), "display": n["display"],
                     "source": src})
        if args.numbers:
            where = f"{src['tsv']}\trow {src['row_index'] + 1}\t{src['col']}" if src else "missing\t\t"
            cli.echo(f"NUMBER\t{nid}\t{n['display']}\t{where}")
    for line in E.lines(res):
        cli.echo(line)
    n_findings = sum(len(v) for v in res["pending"]["claims"].values()) + len(res["pending"]["report"])
    cli.echo(f"{folder / SUMMARY_DIR / 'claims.yaml'}: {res['n_claims']} claims, {res['n_items']} items, "
             f"{len(nums)} numbers; {len(res['errors'])} errors, {len(res['warnings'])} warnings, "
             f"{n_findings} findings pending. No page was written (`{E.EXPORT_CMD}{_opt(folder, name)}` writes it).")
    if res["errors"] or (args.strict and (res["warnings"] or res["is_draft"])):
        raise UserFixableError(
            f"the Report of Runbook {name} has {len(res['errors'])} error(s)"
            + (f", {len(res['warnings'])} warning(s) and {n_findings} finding(s) pending (--strict)"
               if args.strict else "")
            + (":\n  - " + "\n  - ".join(res["errors"]) if res["errors"] else ""))
    out = _export_result(res, name)
    out.update(numbers=nums, n_numbers=len(nums), claims=str(folder / SUMMARY_DIR / "claims.yaml"))
    return out


class _InOrder(argparse.Action):
    """Keeps --claim, --removed and --note in the order they were typed, so that each note goes with the id
    just before it."""

    def __call__(self, parser, namespace, values, option_string=None):
        namespace.typed = list(getattr(namespace, "typed", None) or []) + [(self.dest, values)]


def _recheck_targets(args, pending):
    """[(kind, id, note)] with kind 'claim' or 'removed', from --claim/--removed/--note, --notes and --all.
    `pending`: {claim id: [finding]} as worked out now (for --all)."""
    targets, all_note = [], None
    for dest, value in getattr(args, "typed", None) or []:
        if dest != "note":
            if targets and targets[-1][2] is None:
                raise UserFixableError(f"--{targets[-1][0]} {targets[-1][1]} has no note: each --claim and each "
                                       "--removed is followed by its own --note")
            targets.append([dest, value, None])
        elif targets and targets[-1][2] is None:
            targets[-1][2] = value
        elif args.all and all_note is None:
            all_note = value
        else:
            raise UserFixableError("a --note with no --claim or --removed before it: write "
                                   '`--claim ID --note "..."` once for each claim'
                                   + ("" if args.all else ' (or `--all --note "..."`)'))
    if targets and targets[-1][2] is None:
        raise UserFixableError(f"--{targets[-1][0]} {targets[-1][1]} has no note: say in one or two plain sentences "
                               "what changed and why the claim still stands, or why its status or wording was changed")
    if args.notes:
        import yaml
        try:
            notes = yaml.safe_load(Path(args.notes).read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as e:
            raise UserFixableError(f"cannot read --notes {args.notes}: {e}") from e
        if not isinstance(notes, dict) or not all(isinstance(v, str) for v in notes.values()):
            raise UserFixableError(f"--notes {args.notes} must be a mapping of claim id to note (text)")
        targets += [["claim", str(k), v] for k, v in notes.items()]
    if args.all:
        if all_note is None:
            raise UserFixableError('--all needs one --note "..." of its own (use it only when every claim really '
                                   "was read again)")
        named = {t[1] for t in targets if t[0] == "claim"}
        targets += [["claim", cid, all_note] for cid, fs in pending.items() if fs and cid not in named]
    seen = set()
    for kind, cid, note in targets:
        if (kind, cid) in seen:
            raise UserFixableError(f"{cid} is named twice")
        seen.add((kind, cid))
        if not str(note or "").strip():
            raise UserFixableError(f"the note of {cid} is empty")
    return [tuple(t) for t in targets]


def _stale(folder, why):
    return UserFixableError(f"the findings are not the ones the last export showed ({why}); nothing was stored. "
                            f"Run `cartoagent report export{_opt(folder)}` again, read what it lists, then record "
                            "the re-check.")


def _same(finding):
    from cartoagent.report import shapes
    return json.dumps(shapes.cleared(finding), sort_keys=True, ensure_ascii=False, default=str)


def run_recheck(args):
    from cartoagent import report as R
    from cartoagent.notebook import status
    from cartoagent.report import changes, collect, shapes
    from cartoagent.report import claims as C
    from cartoagent.report import export as E
    name, folder = _need_runbook(args)
    root = Path(folder).resolve()
    f = shapes.files(root)
    E.check_route(root)
    if not (getattr(args, "typed", None) or args.notes or args.all):
        raise UserFixableError('say which claim was read again: --claim ID --note "..." (the id of the lead text is '
                               f"'{shapes.LEAD_ID}'), --notes FILE.yaml, --all --note \"...\", or --removed ID "
                               '--note "..." for a claim taken out on purpose')

    # what the last export showed, and whether the disk is still what it judged. Both are working files in the
    # cache: on a copy that came without it, they are not here, and the check belongs to the computer that ran
    # the notebooks
    if not (f["pending"].is_file() and f["collected"].is_file()) and layout.copy_has_no_cache(root):
        raise layout.cache_not_copied(
            root, "report recheck",
            why=(f"what the last export listed and what the Report notebook found are in it "
                 f"({shapes.SUMMARY_DIR}/{shapes.PENDING_FILE}, {shapes.SUMMARY_DIR}/{shapes.COLLECTED_FILE})"))
    if not f["pending"].is_file():
        raise _stale(folder, "no export has listed the findings of this Runbook yet")
    try:
        shown = json.loads(f["pending"].read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise _stale(folder, f"{shapes.SUMMARY_DIR}/{shapes.PENDING_FILE} cannot be read: {e}") from e
    if shapes.pending_problems(shown):
        raise _stale(folder, f"{shapes.SUMMARY_DIR}/{shapes.PENDING_FILE} does not have its shape")
    if not f["collected"].is_file():
        raise _stale(folder, "what the Report notebook found is no longer on disk")
    collected = collect.read_collected(root)
    if collected["clean"] is not True:
        raise _stale(folder, "what the Report notebook found was written by cells run by hand, not by a Clean run")
    claims_sha, collected_sha = tools.sha256_file(f["claims"]), tools.sha256_file(f["collected"])
    if claims_sha != shown["claims_sha256"]:
        raise _stale(folder, f"{shapes.SUMMARY_DIR}/{shapes.CLAIMS_FILE} was changed after the last export")
    if collected_sha != shown["collected_sha256"]:
        raise _stale(folder, "the Report notebook has run again since the last export")

    # the findings worked out again from the disk; no notebook is run
    spec, numbers, pr = collect.to_spec(root, state=status.load(root), collected=collected)
    expected = {f"number {nid}: {why}" for nid, why in collect.missing_numbers(numbers).items()}
    other = [e for e in pr.errors if e not in expected]
    if other:
        raise _stale(folder, "; ".join(other[:3]))
    now = E.find_pending(root, spec, numbers, status.judge(root), C.load_checked(root))
    was_report = {_same(x) for x in shown["report"]}
    new = [x for x in now["report"] if _same(x) not in was_report]
    if new:
        raise _stale(folder, "new since the export: " + "; ".join(E.finding_line("(whole Report)", x) for x in new[:3]))

    targets = _recheck_targets(args, now["claims"])
    if not targets:
        cli.echo("Nothing is pending on any claim: nothing to record.")
        return {"runbook": name, "checked": [], "removed": [], "by": args.by, "file": None, "next": []}
    plan, problems = [], []
    for kind, cid, note in targets:
        if kind == "removed":
            if not any(x["kind"] == "claim-removed" and x["what"] == cid for x in now["report"]):
                problems.append(f"{cid}: the last export does not list it as a claim that was taken out "
                                "(a claim still in claims.yaml is re-checked with --claim)")
            continue
        if cid not in shown["claims"] or cid not in now["claims"]:
            problems.append(f"{cid}: no such claim in {shapes.SUMMARY_DIR}/{shapes.CLAIMS_FILE} (known: "
                            + ", ".join(shown["claims"]) + ")")
            continue
        found = now["claims"][cid]
        if shapes.pending_key(found, claims_sha, collected_sha) != shown["claims"][cid]["key"]:
            raise _stale(folder, f"what is pending on {cid} has changed")
        stuck = [x for x in found if x["kind"] in shapes.NOT_CLEARABLE]
        for x in stuck:
            problems.append(f"{cid}: {x['message']}" + (
                f". A re-check cannot clear this: run `{E.RUN_OUT_OF_DATE}{_opt(folder, name)}`, then "
                f"`{E.EXPORT_CMD}{_opt(folder, name)}`"
                if x["kind"] == "not-clean" else
                f". A re-check cannot clear this: reword the claim so that it no longer quotes {x['what']}, or "
                f"bring the number back, then `{E.EXPORT_CMD}{_opt(folder, name)}`"))
        if not stuck:
            plan.append((cid, note, found, shown["claims"][cid]["key"],
                         changes.state(root, collected, spec.words, cid)))
    if problems:
        raise UserFixableError("nothing was stored:\n  - " + "\n  - ".join(problems))

    date = R.now_iso()
    who = "the agent" if args.by == "agent" else "the user"
    checked, removed = [], []
    from cartoagent.notebook import runfile
    here = runfile.runbook_name(root)       # kept in each entry: a file copied to another Runbook still names this one
    for cid, note, found, key, state in plan:
        entry = C.record_check(root, cid, note, args.by, date, state, found, key, runbook=here)
        cleared = [E.finding_line(cid, x).split("  ", 1)[1] for x in found] if args.by in shapes.CLEARS_DRAFT else []
        cli.echo(f"{cid}  re-checked by {who}" + (": " + "; ".join(cleared) if cleared else ""))
        checked.append({"claim": cid, "date": entry["date"], "by": entry["by"], "note": entry["note"],
                        "status": entry["status"], "cleared": entry["cleared"]})
    for kind, cid, note in targets:
        if kind == "removed":
            entry = C.record_removed(root, cid, note, args.by, date)
            cli.echo(f"{cid}  noted by {who} as taken out on purpose")
            removed.append(entry)
    nxt = [E.EXPORT_CMD + _opt(folder, name)]
    cli.echo(f"Stored in {f['checked']}")
    if args.by not in shapes.CLEARS_DRAFT:
        cli.echo("The page will show it as read by the user. A reading by the user does not turn the Draft into "
                 f"the Report: the Draft mark stays until the agent has re-checked. Ask the agent: \"{E.ASK_AGENT}\"")
        cli.echo(f"To see your note on the Draft page: {nxt[0]}")
    else:
        cli.echo(f"Next: {nxt[0]}")
    return {"runbook": name, "checked": checked, "removed": removed, "by": args.by, "file": str(f["checked"]),
            "next": nxt}


def run_convert(args):
    from cartoagent.report import convert
    name, folder = _need_runbook(args, near=args.spec)
    spec = Path(args.spec) if args.spec else folder / SUMMARY_DIR / SPEC_NAME
    if not spec.is_file():
        raise UserFixableError(f"{spec} not found: `report convert` reads the report.yaml of a Runbook and writes "
                               "its claims.yaml and Report notebook")
    figures = {}
    for pair in args.figure or []:
        copy, sep, image = pair.partition("=")
        if not sep or not copy.strip() or not image.strip():
            raise UserFixableError(f"--figure {pair}: write COPY=IMAGE (the name of a small copy in summary/, and "
                                   "the image it was copied from, relative to the Runbook folder)")
        figures[copy.strip()] = image.strip()
    dry = tools.is_dry_run()
    res = convert.run(spec, folder, figures=figures or None, dry_run=dry)
    c = res["counts"]
    for w in res["warnings"]:
        cli.echo(f"WARNING\t{w}")
    cli.echo(("would write" if dry else "wrote") + f": {res['claims']}\n" + ("would write" if dry else "wrote")
             + f": {res['notebook']}")
    cli.echo(f"{c['numbers']} numbers in {c['number_cells']} cells, {c['claims']} claims, {c['figures']} figures, "
             f"{c['flows']} flows, {c['tables']} tables, {c['judgements']} Judgement files, {c['sections']} sections, "
             f"{c['questions']} questions; {c['copies']} small copies in summary/")
    for line in res["next"]:
        cli.echo(f"next: {line}")
    out = {"runbook": name, "spec": str(res["spec"]), "claims": str(res["claims"]), "notebook": str(res["notebook"]),
           "written": res["written"], "dry_run": res["dry_run"], "counts": c, "needs": res["needs"],
           "warnings": res["warnings"], "next": res["next"], "backup": res.get("backup")}
    if dry:
        out.update(claims_yaml=res["claims_yaml"], cells=res["cells"])
    return out


# ---------------------------------------------------------------- image

def run_image(args):
    from PIL import Image

    from cartoagent.images import write_compact
    if len(args.paths) < 2:
        raise UserFixableError("give SRC DEST, or several SRC files and a destination folder")
    *srcs, dest = [Path(p) for p in args.paths]
    if len(srcs) > 1 or dest.is_dir():
        if not dest.is_dir():
            raise UserFixableError(f"{dest}: with several SRC files the destination must be an existing folder")
        pairs = [(s, dest / (s.stem + ".webp")) for s in srcs]
    else:
        pairs = [(srcs[0], dest)]
    max_bytes = round(args.max_mb * 1024 ** 2) if args.max_mb else None
    # check every pair before writing anything: a half-done copy is worse than none
    missing = [str(s) for s, _ in pairs if not s.is_file()]
    if missing:
        raise UserFixableError("no such image: " + ", ".join(missing))
    for _, d in pairs:
        if d.suffix.lower() not in (".webp", ".png"):
            raise UserFixableError(f"{d}: the destination must end in .webp or .png")
    seen = {}
    for s, d in pairs:
        key = str(d.absolute()).casefold()      # case-insensitive file systems (macOS) count too
        if key in seen:
            raise UserFixableError(f"{seen[key]} and {s} would both be written to {d}: rename one, or copy them "
                                   "one at a time with explicit destinations")
        seen[key] = s
    done = []
    for s, d in pairs:
        if tools.is_dry_run():
            done.append({"src": str(s), "dest": str(d), "dry_run": True})
            continue
        try:
            info = write_compact(s, d, max_bytes=max_bytes)
        except (OSError, ValueError, Image.DecompressionBombError) as e:
            raise UserFixableError(f"cannot convert {s} to {d}: {e}"
                                   + (f" ({len(done)} image(s) already written)" if done else "")) from e
        notes = (["lossy"] if info["lossy"] else []) + (
            ["resized {}x{} -> {}x{} px".format(*info["orig_size"], *info["size"])] if info["resized"] else [])
        cli.echo(f"{d}  {info['orig_bytes'] / 1024:.0f} KB -> {info['bytes'] / 1024:.0f} KB"
                 + (f" ({'; '.join(notes)})" if notes else ""))
        done.append({"src": str(s), "dest": str(d), "bytes": info["bytes"], "orig_bytes": info["orig_bytes"],
                     "lossy": info["lossy"], "resized": info["resized"], "orig_size": info["orig_size"],
                     "size": info["size"]})
        if tools.in_notebook_step():
            # a step of a notebook: one Record for each copy, naming the image it was read from
            tools.write_provenance(str(d.with_suffix("")), kind="image", inputs={"files": _read_entries([s])},
                                   outputs=[d], params={"max_mb": args.max_mb, "lossy": info["lossy"],
                                                        "resized": info["resized"]})
    return {"images": done}


# ---------------------------------------------------------------- argparse (the CLI reference)

_SPEC_HELP = ("report spec YAML (default: <runbook>/summary/report.yaml of the Runbook given by --runbook or "
              "$CARTOAGENT_RUNBOOK)")
_RUNBOOK_HELP = ("Runbook whose Summary this is: its spec defaults to <runbook>/summary/report.yaml, its HTML to "
                 "<runbook>/summary/report.html, and spec paths are relative to the Runbook folder (unless the "
                 "spec sets `base:`). A name or a folder. Default: the Runbook SPEC lies in, else $CARTOAGENT_RUNBOOK, "
                 "else the Runbook the current folder lies in")
_BASE_HELP = ("directory that relative spec paths are relative to when the spec has no `base:` key (default: the "
              "Runbook folder; without a Runbook, the cartoagent checkout, else the spec's own folder)")

_DESCRIPTION = """\
Write, check and build a Runbook's Summary: a LOCAL, self-contained interactive HTML report of one round of
findings, built from a YAML spec. Nothing is uploaded or published.

The spec's top-level keys:

- `title`, `subtitle`, `runbook`, `round`, `date`, `base`, `summary`, `context` (label: value),
  `sections` (list of title + text)
- `numbers`: `ID: {label, tsv, row: {COLUMN: VALUE, ...}, col, format, unit, tol}` or `ID: {label, value}`;
  a number read from a TSV row is re-read at every build, so the report cannot drift from the tables
- `claims`: list of `{id, title, status, statement, evidence, interpretation, caveats, next}`; status is
  supported, partial, not-supported or open; evidence lists `{item: ID}`, `{number: ID}` or `{path: P}`
- `items`: list of `{id, kind, title, path, spec, png, pdf, caption, group, columns, max_rows, provenance,
  wide}`; kind is image, sankey (`spec` JSON and/or `png`), table (a TSV) or text
- `questions` (text, or `{text, claim}`), `commands` (`{title, path}` or `{title, text}`), `provenance`
  (globs of `*.provenance.json` files)

Text fields take a little markdown (`` `code` ``, `**bold**`, `*italic*`, `[text](url)`, lists) and the
references `{{num:ID}}`, `{{item:ID}}` and `{{claim:ID}}`.

A round: `report init --runbook NAME` once, edit summary/report.yaml, `report check`, `report build`;
bump `round:` for the next round and the HTML shows what changed.

A Runbook with a Report notebook keeps its words in summary/claims.yaml instead, and the cells of the notebook
say where each number and figure comes from. Its round: edit claims.yaml, `report export`; when the page is a
DRAFT, read each listed claim again, then `report recheck --claim ID --note "..."` and `report export`.
`report convert` changes a Runbook over from report.yaml. There `report check` (no SPEC) runs the Report
notebook and lists what is pending. `report build` never writes into the summary/ folder of such a Runbook, with
or without a SPEC: its Report is written only by `report export`. The same holds for `report init` and
`report build` in a Runbook that has notebooks and neither file yet: `notebook new --report` starts its Report."""


def register(subparsers):
    sub = cli.add_group(subparsers, "report",
                        help="a Runbook's Summary as a local, self-contained interactive HTML "
                             "(init/check/build/image; export/recheck/convert with a Report notebook)",
                        description=_DESCRIPTION)
    subparsers.choices["report"].formatter_class = argparse.RawDescriptionHelpFormatter   # keep the spec layout

    i = sub.add_parser("init", help="write a starter report spec (default: <runbook>/summary/report.yaml)",
                       description="Write a starter report spec with every section filled by placeholders. The "
                                   "Runbook's title and Dataset Aliases (runbook.yaml) seed the title and context. "
                                   "Refuses to overwrite an existing spec unless --force. Exit 4 when the spec would go "
                                   "into the summary/ folder of a Runbook that has notebooks and no "
                                   "summary/report.yaml or summary/claims.yaml yet: `cartoagent notebook new "
                                   "--report` starts the Report of such a Runbook.")
    i.add_argument("--runbook", type=cli.stripped, default=None, help=_RUNBOOK_HELP.replace("SPEC lies", "--out lies"))
    i.add_argument("--out", "-o", help="spec path to write (default: <runbook>/summary/report.yaml; required "
                                       "without a Runbook)")
    i.add_argument("--title", help="report title (default: '<Runbook title>: findings')")
    i.add_argument("--force", action="store_true", help="overwrite an existing spec")
    i.set_defaults(func=run_init)

    c = sub.add_parser("check", help="check a report spec: paths exist, numbers resolve, references are defined",
                       description="Check a report spec without building: every path exists, every number "
                                   "resolves to exactly one TSV row (and agrees with a value written in the spec), "
                                   "every {{num:}}/{{item:}}/{{claim:}} reference is defined, statuses are valid. "
                                   "Warnings flag honesty problems such as percentages typed into the text instead "
                                   "of read from a table. Exit 4 on errors (or on warnings with --strict). "
                                   "In a Runbook with summary/claims.yaml and no SPEC given, the check is another "
                                   "one: it runs the Report notebook clean (so it rewrites that notebook's run "
                                   "file and stored outputs), lists the warnings and what is pending as `report "
                                   "export` would, and writes no page; --strict then also exits 4 when "
                                   "something is pending.")
    c.add_argument("spec", nargs="?", metavar="SPEC", help=_SPEC_HELP)
    c.add_argument("--runbook", type=cli.stripped, default=None, help=_RUNBOOK_HELP)
    c.add_argument("--base", help=_BASE_HELP)
    c.add_argument("--strict", action="store_true", help="treat warnings as errors (exit 4)")
    c.add_argument("--numbers", action="store_true",
                   help="print every resolved number (id, value, source TSV, row, column)")
    c.set_defaults(func=run_check)

    b = sub.add_parser("build", help="render a report spec to one self-contained HTML file "
                                     "(default: <runbook>/summary/report.html)",
                       description="Check the spec, then render it to a single local HTML file: images embedded "
                                   "(PNGs over 100 KB as lossless WebP, downscaled past --max-px), Sankeys drawn from their JSON, tables sortable and filterable, "
                                   "numbers linked to their source rows, claims with status and evidence, open "
                                   "questions, commands and the provenance of every item. Each build snapshots the "
                                   "round into <html dir>/report/history/ and shows the changes since the previous "
                                   "round. Also writes <html without .html>.report.provenance.json. Never uploads. "
                                   "Exit 4 when the page would go into the summary/ folder of a Runbook that has "
                                   "summary/claims.yaml, or has notebooks and no summary/report.yaml: that Runbook's "
                                   "Report is written only by `report export`, which runs and checks its "
                                   "notebooks. A SPEC may still be built to an --out outside that folder.")
    b.add_argument("spec", nargs="?", metavar="SPEC", help=_SPEC_HELP)
    b.add_argument("--runbook", type=cli.stripped, default=None, help=_RUNBOOK_HELP)
    b.add_argument("--out", "-o", help="output HTML (default: <runbook>/summary/report.html; required when SPEC "
                                       "is not in a Runbook)")
    b.add_argument("--base", help=_BASE_HELP)
    b.add_argument("--history-dir", help="where round snapshots go (default: <html dir>/report/history)")
    b.add_argument("--no-history", action="store_true", help="do not read or write round snapshots")
    b.add_argument("--max-px", type=int, default=2000,
                   help="scale an image's long side down to N px when that makes it smaller (default 2000)")
    b.add_argument("--max-image-mb", type=float, default=2.5,
                   help="shrink each embedded image until <= this many MB (default 2.5)")
    b.add_argument("--warn-mb", type=float, default=rbmod.WARN_BYTES / 1024 ** 2,
                   help="warn when the HTML exceeds this many MB (default 10, the Runbook size warning for "
                        "tracked Summary files)")
    b.add_argument("--no-cdn", action="store_true",
                   help="do not reference plotly.js from the CDN (Sankeys use the built-in SVG renderer, so the "
                        "HTML works offline)")
    b.add_argument("--keep-going", action="store_true",
                   help="render even when the check finds errors (missing items become placeholders)")
    b.set_defaults(func=run_build)

    rb_help = ("the Runbook, by name or folder (default: $CARTOAGENT_RUNBOOK, else the Runbook the current "
               "folder lies in)")
    x = sub.add_parser("export", help="run the Report notebook clean and write the Report, or a Draft report when "
                                      "results changed since the claims were last checked",
                       description="For a Runbook whose words are in summary/claims.yaml. Runs the Report notebook "
                                   "(summary/notebooks/summary.ipynb) clean, only that notebook, and writes one "
                                   "local, self-contained HTML file from what its cells found. When nothing changed "
                                   "since each claim was last checked: summary/results/report.html and a snapshot "
                                   "of the round. Otherwise: summary/results/report.draft.html, marked DRAFT at the "
                                   "top, the bottom and on each claim concerned, and one printed line for each "
                                   "finding (claim, kind, what, was -> now) followed by the commands that clear "
                                   "them. A Draft has its own Record, report.draft.report.provenance.json; the "
                                   "kept report.html gets one line saying newer results exist, and its Record "
                                   "(report.report.provenance.json) is left as it is. The next export with "
                                   "nothing pending removes the Draft and its Record. The export of the Report "
                                   "writes the small copies in summary/ (only when a figure's cell still has the old copy= option) that are "
                                   "missing or whose image changed; a Draft leaves them as the last Report wrote "
                                   "them and writes only one that is missing; a file of that name that no Record "
                                   "shows cartoagent wrote is left as it is, with a warning. A number whose row is gone is shown "
                                   "as MISSING in a Draft; any other failure of the notebook writes no page. "
                                   "Exit code 0 for both pages. Exit code 4 and no page at all, neither the "
                                   "Report nor a Draft, when a notebook that the Report rests on was never run "
                                   "or holds no stored outputs: the message lists them and the command that "
                                   "runs them. Never uploads.")
    x.add_argument("--runbook", type=cli.stripped, default=None, help=rb_help)
    x.add_argument("--out", "-o", help="another place for the Report (default: <runbook>/summary/results/"
                                       "report.html); the Draft report, the Record and the round snapshots go "
                                       "beside it")
    x.add_argument("--strict", action="store_true",
                   help="exit 4 when the page is a Draft report (it is still written): for scripts that must not "
                        "go on with a Draft")
    x.add_argument("--no-cdn", action="store_true",
                   help="do not reference plotly.js from the CDN (Sankeys use the built-in SVG renderer, so the "
                        "HTML works offline)")
    x.add_argument("--max-px", type=int, default=2000,
                   help="scale an image's long side down to N px when that makes it smaller (default 2000)")
    x.add_argument("--max-image-mb", type=float, default=2.5,
                   help="shrink each embedded image until <= this many MB (default 2.5)")
    x.add_argument("--warn-mb", type=float, default=rbmod.WARN_BYTES / 1024 ** 2,
                   help="warn when the HTML exceeds this many MB (default 10, the Runbook size warning for "
                        "tracked Summary files)")
    x.set_defaults(func=run_export)

    r = sub.add_parser("recheck", help="record that a claim was read again after results changed, with a note "
                                       "(takes the Draft mark off at the next export)",
                       description="Record in summary/claims.checked.json that a claim was read again against "
                                   "the results as they are now. Runs no notebook and never changes claims.yaml: "
                                   "change wording or status first, export, then record. A re-check clears only "
                                   "what the last `report export` (or `report check`) listed: when claims.yaml, "
                                   "a number, a figure or a notebook changed since, nothing is stored and the "
                                   "command exits 4 asking for another export. It cannot clear a notebook that "
                                   "is out of date or failing, a Display item that fails its check, or a quoted "
                                   "number that has no row: run or fix those. Each note is shown in the Report "
                                   "beside its claim, with the date and who recorded it. It reads two working "
                                   "files of the last export from the cache, so on a copy of the Runbook that "
                                   "came without its cache it says so and is done on the computer that ran the "
                                   "notebooks.")
    r.add_argument("--runbook", type=cli.stripped, default=None, help=rb_help)
    r.add_argument("--claim", action=_InOrder, metavar="ID",
                   help="a claim that was read again (repeatable; `lead` is the lead text with the sections and "
                        "questions); follow each with its --note")
    r.add_argument("--note", action=_InOrder, metavar="TEXT",
                   help="one or two plain sentences on what changed and why the claim still stands, or why its "
                        "status or wording was changed; goes with the --claim or --removed just before it")
    r.add_argument("--notes", metavar="FILE.yaml", help="a YAML mapping of claim id to note, in place of many "
                                                        "--claim/--note pairs")
    r.add_argument("--all", action="store_true",
                   help="every claim with something pending, with one --note; only when every one of them really "
                        "was read again")
    r.add_argument("--removed", action=_InOrder, metavar="ID",
                   help="a claim that was taken out of claims.yaml on purpose (repeatable); follow each with its "
                        "--note")
    r.add_argument("--by", choices=("agent", "user"), default="agent",
                   help="who read the claim again (default agent). A re-check by the user is stored and shown in "
                        "the Report, and the Draft mark stays until the agent has re-checked")
    r.set_defaults(func=run_recheck, typed=[])

    v = sub.add_parser("convert", help="change a Runbook over from summary/report.yaml to claims.yaml and a "
                                       "Report notebook",
                       description="Read a Runbook's summary/report.yaml and write summary/claims.yaml (everything "
                                   "a person wrote: title, lead text, claims with their status, sections, "
                                   "questions, the title and caption of each figure) and the Report notebook "
                                   "summary/notebooks/summary.ipynb (one cell for each table of numbers, figure, "
                                   "flow and table, saying where it comes from). report.yaml is left as it is. "
                                   "When the notebook that is already there holds cells that are not carried "
                                   "over, summary/ is first copied to a new folder under backups/ (listed by "
                                   "`cartoagent notebook backup --list`) and the result names that folder. "
                                   "Nothing is written when a part cannot be converted; the message names each. "
                                   "With the global --dry-run nothing is written and the JSON result holds the "
                                   "text of both files. Afterwards the page is written by `report export`.")
    v.add_argument("spec", nargs="?", metavar="SPEC", help="the report.yaml to convert (default: "
                                                           "<runbook>/summary/report.yaml)")
    v.add_argument("--runbook", type=cli.stripped, default=None,
                   help="the Runbook (default: the Runbook SPEC lies in, else $CARTOAGENT_RUNBOOK)")
    v.add_argument("--figure", action="append", metavar="COPY=IMAGE",
                   help="for a small copy in summary/ that the report shows (repeatable): the image it was copied "
                        "from, relative to the Runbook folder. Default: read from the notebook in "
                        "summary/notebooks/ and from the Record `report image` wrote beside the copy")
    v.set_defaults(func=run_convert)

    m = sub.add_parser("image", help="copy plots or maps into a Summary as compact images (lossless WebP)",
                       description="Copy images into a Runbook's Summary in a compact format: a .webp destination "
                                   "is written as lossless WebP (every pixel kept; usually 40-60%% smaller than "
                                   "the PNG), a .png destination as the PNG as it is or an optimized PNG, whichever "
                                   "is smaller. Only an image over --max-mb is changed further: a .webp becomes "
                                   "lossy WebP (quality 90) and then smaller, a .png is downscaled (still "
                                   "lossless). WebP holds at most 16383 px per side, so a larger image is "
                                   "downscaled for a .webp. A downscaled image is reported (resized, orig_size). "
                                   "With several SRC files the destination is a folder and each is written as "
                                   "<folder>/<stem>.webp; every SRC must exist and the stems must differ, or "
                                   "nothing is written.")
    m.add_argument("paths", nargs="+", metavar="PATH", help="SRC [SRC ...] DEST")
    m.add_argument("--max-mb", type=float, default=2.5,
                   help="size limit per image in MB (default 2.5; 0 = none): a .webp over it is written as lossy "
                        "WebP (quality 90), then downscaled until it fits; a .png over it is downscaled, still "
                        "lossless")
    m.set_defaults(func=run_image)
