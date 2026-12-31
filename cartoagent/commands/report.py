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

  cartoagent report export  --runbook NAME      # run the Report notebook clean and write the Report
  cartoagent report convert --runbook NAME      # from summary/report.yaml to claims.yaml and the Report notebook

There `report check` with no SPEC runs the Report notebook and lists the warnings without writing a page, and
`report build` stops and names `report export` whenever its page would go into that Runbook's summary/. A
Runbook that has notebooks and neither `summary/claims.yaml` nor `summary/report.yaml` is kept the same way:
`init` and `build` write nothing into its summary/ and name `notebook new --report`. `report check SPEC`, a
page built outside a Runbook's summary/, a Runbook without notebooks, and a Runbook that still has its
`summary/report.yaml` (until `report convert`) are what they were.

Ported from the earlier `report` command (see PROVENANCE.tsv); `--use-case` became `--runbook`.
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
# The title is the question that was asked, understandable alone; `summary:` is the answer. Write for a
# scientist who was not in the session, in the plain past tense of a paper's Results.
title: {title}
# subtitle: "One sentence: what was compared with what."
# kicker: "Topic · tissue · method"          # one line above the title
runbook: {name}
round: 1                       # bump each round; the build diffs against the previous round
# date: YYYY-MM-DD             # default: today
base: {base}
summary: |
  The answer to the question of the title, in one short paragraph (about 110 words): what was found, with
  **the key phrases** in bold. No list of the steps; the introduction and the claims carry the rest.
# key_counts:                  # the few counts that size the study, under the summary
#   - {{value: 10, label: donors}}
# source: "The study or the data this is about, with a [link](https://...)"
# introduction:                # for a reader who was not in the session
#   question: "The background a newcomer needs, then the question that was asked."
#   approach: "The data, then the steps taken, as prose."
#   follows: "The story of the findings, in order (Finding 1 ... becomes a link to the first claim)."
# terms:                       # words a biologist outside the group would not know; a fold in the introduction
#   Program: "a group of genes found together ..."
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
    title: "A heading that states the result"
    status: open               # supported | partial | not-supported | open
    # strength: suggestive     # optional: solid | suggestive | exploratory (how far to trust it)
    # glance: "One full sentence for the strip at the top of the page."
    # figure: composition      # optional: this item is shown at full width under the statement
    # look: "What to look at in that figure."
    # crop: "0-0.55"           # show this part of the figure's width; a click opens all of it
    statement: "What the evidence says, in two to four sentences, with numbers like {{{{num:example_cov}}}}."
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
# limits:                      # what these results do not show, for the whole page
#   - "**Sample size.** ..."
questions:                     # shown as Next steps
  - "What the user must decide next."
  # - text: "The open question, in one line."
  #   settles: "What an answer would settle."
  #   prompt: "The request to paste to the agent, as it would be typed."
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


# ---------------------------------------------------------------- the Report route: export, check, convert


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
    keys = ("html", "problems", "what_changed", "changed_since", "round", "previous_round", "warnings", "errors",
            "record", "history_files", "copies", "n_claims", "n_items", "n_images", "script_figures")
    out = {k: res.get(k) for k in keys}
    out.update(runbook=name, size_mb=round(res["size_mb"], 3) if res.get("size_mb") is not None else None,
               warnings_file=res.get("warnings_file"))
    return out


def run_export(args):
    from cartoagent.report import export as E
    name, folder = _need_runbook(args, near=args.out)
    quiet = not (cli.json_mode() or args.verbose)
    ran = []                # the progress lines of the Report notebook's run: one line for a person, all with -v
    started = time.monotonic()
    try:
        # --strict is applied below, after the usual lines are printed: the page is written either way
        res = E.run(folder, out=args.out, strict=False, cdn=not args.no_cdn, max_px=args.max_px,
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
    if args.strict and res["problems"]:
        raise UserFixableError(E.strict_text(res))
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
    cli.echo(f"{folder / SUMMARY_DIR / 'claims.yaml'}: {res['n_claims']} claims, {res['n_items']} items, "
             f"{len(nums)} numbers; {len(res['errors'])} errors, {len(res['warnings'])} warnings, "
             f"{len(res['problems'])} of them about results that are not in order. No page was written (`{E.EXPORT_CMD}{_opt(folder, name)}` writes it).")
    # a "note for the author" is advice on the words: it stops nothing, also under --strict
    counted = [w for w in res["warnings"] if w not in (res.get("advice") or [])]
    if res["errors"] or (args.strict and counted):
        raise UserFixableError(
            f"the Report of Runbook {name} has {len(res['errors'])} error(s)"
            + (f" and {len(counted)} warning(s) (--strict)"
               if args.strict else "")
            + (":\n  - " + "\n  - ".join(res["errors"]) if res["errors"] else ""))
    out = _export_result(res, name)
    out.update(numbers=nums, n_numbers=len(nums), claims=str(folder / SUMMARY_DIR / "claims.yaml"))
    return out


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
- optional, for a reader who was not in the session (the same keys in claims.yaml): `kicker` (one line above
  the title), `key_counts` (list of `{value, label}`), `source` (one line), `introduction` (`{question,
  approach, follows}`), `terms` (term: meaning), `limits` (list of text: what the results do not show); in a
  claim `glance` (one sentence for the strip at the top), `strength` (solid, suggestive or exploratory),
  `figure` (the id of an item, shown at full width under the statement) with `look` (what to look at) and
  `crop` (such as "0-0.55": the part of its width to show); in a question `prompt` (a request to paste to the
  agent, shown with a Copy button) and `settles` (what it would settle)

The page keeps one order: summary, introduction, claims, sections, items, tables, limits, next steps
(`questions`), then changes, commands and provenance.

Text fields take a little markdown (`` `code` ``, `**bold**`, `*italic*`, `[text](url)`, lists) and the
references `{{num:ID}}`, `{{item:ID}}` and `{{claim:ID}}`.

A round: `report init --runbook NAME` once, edit summary/report.yaml, `report check`, `report build`;
bump `round:` for the next round and the HTML shows what changed.

A Runbook with a Report notebook keeps its words in summary/claims.yaml instead, and the cells of the notebook
say where each number and figure comes from. Its round: edit claims.yaml, `report export`. The export always
writes the Report; it prints what changed since the last export, and warns when something behind the Report is
not in order (a notebook out of date, a number that cannot be read), with the command that fixes it.
`report convert` changes a Runbook over from report.yaml. There `report check` (no SPEC) runs the Report
notebook and lists the warnings. `report build` never writes into the summary/ folder of such a Runbook, with
or without a SPEC: its Report is written only by `report export`. The same holds for `report init` and
`report build` in a Runbook that has notebooks and neither file yet: `notebook new --report` starts its Report."""


def register(subparsers):
    sub = cli.add_group(subparsers, "report",
                        help="a Runbook's Summary as a local, self-contained interactive HTML "
                             "(init/check/build/image; export/convert with a Report notebook)",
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
                                   "file and stored outputs), lists the warnings as `report "
                                   "export` would, and writes no page.")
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
    x = sub.add_parser("export", help="run the Report notebook clean and write the Report",
                       description="For a Runbook whose words are in summary/claims.yaml. Runs the Report notebook "
                                   "(summary/notebooks/summary.ipynb) clean, only that notebook, and writes one "
                                   "local, self-contained HTML file from what its cells found: "
                                   "summary/results/report.html, with its Record "
                                   "(report.report.provenance.json), a snapshot of the round, and the Front page "
                                   "and Prompt page of the Runbook. The page is always the Report: nothing waits "
                                   "for an approval. The command prints what changed since the last export "
                                   "(numbers that moved, claims that are new or whose status or words changed); "
                                   "the page shows the changes since the round before under Changes. It warns, in "
                                   "the terminal and at the "
                                   "top of the page, when something behind the Report is not in order, and names "
                                   "the command that fixes it: a notebook that is out of date or fails, a Display "
                                   "item that fails its check, a table or image changed by hand, a number whose "
                                   "row is gone (shown as MISSING). Any other failure of the notebook writes no "
                                   "page. The small copies in summary/ (only when a figure's cell still has the "
                                   "old copy= option) are written when missing or when their image changed; a "
                                   "file of that name that no Record shows cartoagent wrote is left as it is, "
                                   "with a warning. A report.draft.html left by an earlier version is removed. "
                                   "Exit code 0 when the page was written. Exit code 4 and no page when a "
                                   "notebook that the Report rests on was never run or holds no stored outputs: "
                                   "the message lists them and the command that runs them. Never uploads.")
    x.add_argument("--runbook", type=cli.stripped, default=None, help=rb_help)
    x.add_argument("--out", "-o", help="another place for the Report (default: <runbook>/summary/results/"
                                       "report.html); the Record and the round snapshots go beside it")
    x.add_argument("--strict", action="store_true",
                   help="exit 4 when the export warns that something behind the Report is not in order (a "
                        "notebook out of date or failing, a Display item failing its check, a table or image "
                        "changed by hand, a number that cannot be read). The page is still written. For "
                        "scripts that must not go on with such a Report")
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
