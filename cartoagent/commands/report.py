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

Ported from miniagent's `ma report` (see PROVENANCE.tsv); `--use-case` became `--runbook`.
"""

import argparse
import json
import logging
import os
import shlex
import sys
from pathlib import Path

from cartoagent import __version__, cli, tools
from cartoagent import runbook as rbmod
from cartoagent.errors import UserFixableError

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
    path) lies in, else $CARTOAGENT_RUNBOOK; (None, None) when there is none."""
    if args.runbook:
        return args.runbook, rbmod.find(args.runbook)[1]
    if near:
        name, folder = _runbook_of(near)
        if folder is not None:
            return name, folder
    env = (os.environ.get("CARTOAGENT_RUNBOOK") or "").strip()
    if env:
        return env, rbmod.find(env)[1]
    return None, None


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
        raise UserFixableError(f"{spec} not found: write it with `cartoagent report init --runbook {name}`")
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
    meta = rbmod.load_meta(folder) if folder is not None else {}
    title = args.title or (f"{meta.get('title') or name}: findings" if folder is not None else
                           f"{out.parent.name}: findings")
    base = os.path.relpath(folder.absolute(), out.parent.absolute()) if folder is not None else "."
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(TEMPLATE.format(title=json.dumps(title), name=json.dumps(name) if name else "null",
                                   base=json.dumps(base), context=_context_lines(meta, folder)),
                   encoding="utf-8")
    cli.echo(f"{out}\nnext: edit it (claims, numbers, items), then `cartoagent report check"
             + (f" --runbook {name}`" if name else f" {out}`"))
    return {"spec": str(out), "runbook": name, "runbook_path": str(folder) if folder is not None else None}


# ---------------------------------------------------------------- check

def run_check(args):
    from cartoagent import report as R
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
    res = R.build(spec_path, out, base=_base(args, folder), history_dir=args.history_dir,
                  history=not args.no_history, max_px=args.max_px, max_image_mb=args.max_image_mb,
                  warn_mb=args.warn_mb, cdn=not args.no_cdn, keep_going=args.keep_going,
                  build_cmd=shlex.join(["cartoagent"] + sys.argv[1:]), version=__version__,
                  git_commit=tools.git_commit())
    for w in res["warnings"]:
        log.warning("%s", w)
    for e in res["errors"]:
        log.warning("rendered with a placeholder (--keep-going): %s", e)
    prev = res["previous_round"]
    changes = res["diff_changes"]
    prov = tools.write_provenance(str(out.with_suffix("")), kind="report", inputs={"spec": str(spec_path)},
                                  outputs=[out] + res["history_files"],
                                  params={"runbook": name, "round": res["round"], "previous_round": prev,
                                          "size_mb": round(res["size_mb"], 2), "max_px": args.max_px,
                                          "max_image_mb": args.max_image_mb, "history": not args.no_history,
                                          "cdn": not args.no_cdn, "keep_going": args.keep_going},
                                  notes={"warnings": res["warnings"], "errors": res["errors"]},
                                  relative_to=folder)    # tracked in the Runbook's Summary: no machine paths
    cli.echo(f"round {res['round']}"
             + (f" (previous: {prev}; {changes} change(s))" if prev is not None else " (no previous round)")
             + f"; {res['n_claims']} claims, {res['n_items']} items, {res['n_images']} images; "
               f"{res['size_mb']:.1f} MB")
    for o in [out] + res["history_files"] + ([prov] if prov else []):
        cli.echo(str(o))
    return {"html": str(out), "spec": str(spec_path), "runbook": name, "round": res["round"],
            "previous_round": prev, "diff_changes": changes, "n_claims": res["n_claims"],
            "n_items": res["n_items"], "n_images": res["n_images"], "size_mb": round(res["size_mb"], 3),
            "history_files": [str(p) for p in res["history_files"]], "provenance": str(prov) if prov else None,
            "errors": list(res["errors"])}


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
    return {"images": done}


# ---------------------------------------------------------------- argparse (the CLI reference)

_SPEC_HELP = ("report spec YAML (default: <runbook>/summary/report.yaml of the Runbook given by --runbook or "
              "$CARTOAGENT_RUNBOOK)")
_RUNBOOK_HELP = ("Runbook whose Summary this is: its spec defaults to <runbook>/summary/report.yaml, its HTML to "
                 "<runbook>/summary/report.html, and spec paths are relative to the Runbook folder (unless the "
                 "spec sets `base:`). Default: the Runbook SPEC lies in, else $CARTOAGENT_RUNBOOK")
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
bump `round:` for the next round and the HTML shows what changed."""


def register(subparsers):
    sub = cli.add_group(subparsers, "report",
                        help="a Runbook's Summary as a local, self-contained interactive HTML "
                             "(init/check/build/image)",
                        description=_DESCRIPTION)
    subparsers.choices["report"].formatter_class = argparse.RawDescriptionHelpFormatter   # keep the spec layout

    i = sub.add_parser("init", help="write a starter report spec (default: <runbook>/summary/report.yaml)",
                       description="Write a starter report spec with every section filled by placeholders. The "
                                   "Runbook's title and Dataset Aliases (runbook.yaml) seed the title and context. "
                                   "Refuses to overwrite an existing spec unless --force.")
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
                                   "of read from a table. Exit 4 on errors (or on warnings with --strict).")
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
                                   "round. Also writes <html without .html>.report.provenance.json. Never uploads.")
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
