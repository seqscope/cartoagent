"""`cartoagent report export`: from a Clean run of the Report notebook to the Report, or to a Draft report.

    result = run(root)                      root: the Runbook folder
    lines(result)                           what the command prints: one line per finding, then, as the last
                                            lines, the page that was written and what to do next

What `run` does, in this order (steps 2 to 5 of the export; finding the Runbook is the command's part):

  Before anything is run or written: every other required notebook must hold the outputs of its run
  (`need_outputs`). When one was never run, or has cells with no stored output, the export stops with exit
  code 4 and writes no page, neither the Report nor a Draft: a page would rest on results no notebook made. A
  notebook that was run and is out of date is another matter: that is a finding, and makes a Draft. The Report
  notebook itself is judged the same way right after its own run (step 1).

  0. Brings the first cell of the Report notebook up to date (`cartoagent.pages.report_cell`) before the
     notebook is run. (A new Report changes the numbers that cell quotes, so it is brought up to date once
     more with the other pages, before the Record is written: the Record names the notebook as it is on disk.)
  1. Removes `summary/cache/summary.collected.json`, so that nothing of an older run is ever read, and runs
     the Report notebook clean, only that notebook, with $CARTOAGENT_REPORT_COLLECT=1: a number whose table,
     column or row is missing is collected as MISSING and the other cells still run. Any other failure of
     the notebook stops here with the cell's message, and no page is written.
  2. Builds today's spec and numbers from the collected file and claims.yaml (`collect.to_spec`) and runs
     today's checks. An error other than a MISSING number stops here.
  3. Reads the notebook status and asks `changes.pending` what changed since each claim was last checked;
     writes `summary/cache/report.pending.json` (the findings and one key per claim).
  4. Writes `summary/sources.json` (`write_sources`): for each figure, flow, table and number of the Report
     notebook, the file, the notebook and step that made it, the Judgement files it rests on and the claims it
     stands behind. It is a tracked file with no date in it, written before the page (a Report or a Draft) and
     only when its text differs, with the text of each number; the Front page is written from it.
     Nothing pending: writes `summary/results/report.html`, the round snapshot (`round-NNN.json` and
     `round-NNN.spec.yaml`, a copy of claims.yaml) and removes `report.draft.html`. Something pending: writes
     `summary/results/report.draft.html`, no snapshot, and puts the "newer results exist" line at the top of
     the kept `report.html` when there is one.
  5. The small copies in summary/ (`copy=` of a figure's cell). The Report: writes each one that is missing
     or whose image has another hash than the one the last export stored. A Draft: writes only a copy that is
     missing, and leaves every other one as the last Report wrote it, so that the copies show what the
     Report shows, not results that nobody has read again (the Draft's Record repeats the stored row of a
     copy it left alone). Either way a file of that name that no export wrote is left as it is, with a
     warning. Then a Record: `summary/results/report.report.provenance.json` for the Report,
     `summary/results/report.draft.report.provenance.json` for a Draft. A Draft export leaves the Report's
     Record as it is, so that Record always describes the Report on disk; the Draft's Record is removed with
     the Draft. The printed lines name the copies written.

The images of the page are encoded once: `summary/cache/embedded/` keeps each image as the page embeds it,
under the hash of the image file and the size limits, so an export after which no image changed encodes
nothing (`render.embed_image`). An entry no figure of this export used is removed.

A saved file a claim rests on that has no Record of what it was made from is named in one warning and in the
notes of the page (`no_basis_lines`): a change of its evidence cannot be found.

`write_page=False` is `report check` on this route: steps 1 to 3 only (it does run the Report notebook, and
writes the collected file and the pending file).

A number collected as MISSING always makes a Draft: when `changes.pending` names no finding for it, one
`number-gone` finding is added to the findings of the whole Report.

The page is a LOCAL file. Nothing here uploads or publishes.
"""

import datetime as _dt
import importlib
import json
import os
import shlex
from pathlib import Path

from cartoagent import errors, tools
from cartoagent.report import claims as C
from cartoagent.notebook import layout
from cartoagent.report import collect, shapes
from cartoagent.report import history as H

EXPORT_CMD = "cartoagent report export"
CHECK_CMD = "cartoagent report check"            # on this route: the export without its page
OLD_SPEC_LINE = (f"{shapes.SUMMARY_DIR}/{shapes.OLD_SPEC_FILE} is still there; the page is made from "
                 f"{shapes.SUMMARY_DIR}/{shapes.CLAIMS_FILE} and the Report notebook, and the old file is not read")
RUN_OUT_OF_DATE = "cartoagent notebook run --out-of-date --all"      # alone, --out-of-date only lists and exits 3
COPY_TYPES = (".webp", ".png")
EMBED_CACHE = "cache/" + shapes.EMBEDDED_DIR      # under summary/: the images of the page as they were encoded last time


def for_runbook(command, runbook=None):
    """A command to print, with `--runbook X` when it is known how to name the Runbook. `runbook` is the text
    that reaches the folder the command worked on (`cartoagent.runbook.reach`): the name, or a path when the
    name alone would lead to another folder or to none."""
    return f"{command} --runbook {runbook}" if runbook else command


def _reach(root):
    from cartoagent import runbook as rbmod
    return rbmod.reach(root)


def no_basis_lines(root, spec):
    """One plain line (or none) about the saved files a claim rests on that have no Record of what they were
    made from: for them a change of their evidence cannot be found. Printed as a warning and put in the notes
    of the page. A file whose Record a Judgement command wrote elsewhere in the Runbook is not named: `annotate
    apply --names-out` and `annotate verify --merge` are typed in the shell and write their Record beside the
    annotations, not beside the Names table (`changes.records_elsewhere`)."""
    from cartoagent.report import changes
    find = getattr(changes, "no_recorded_basis", None)
    found = find(root, spec.collected, spec.words) if find else {}
    if not found:
        return []
    ids = list(dict.fromkeys(cid for cids in found.values() for cid in cids))
    parts = ["the Summary text" if cid == shapes.LEAD_ID else f"claim {cid}" for cid in ids]
    who = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    names = sorted(found)
    shown = ", ".join(names[:4]) + (f" and {len(names) - 4} more" if len(names) > 4 else "")
    return [f"{len(names)} saved file(s) that {who} rest{'s' if len(parts) == 1 else ''} on have no Record of "
            "what they were made from "
            f"({shown}). A change of such a file itself is found and makes a Draft; a change of the evidence "
            "behind it is not found. Nothing has to be run again for this, and a file written by hand has no "
            "Record. A Names table or a verdicts table gets its Record from the command that writes it, typed in "
            "a terminal and not in a notebook cell (names: `cartoagent annotate apply --names-out`; verdicts: "
            "`cartoagent annotate verify --merge`); keep the Record that command writes beside its other "
            "results."]


def no_basis_short(note, names=None):
    """The note of `no_basis_lines` as three short lines for the terminal: what, why it matters, and that there
    is nothing to do now. None for any other text. A claim is named by its number alone (`names`, see
    `plain_names`). The note itself stays one sentence where it is stored (the warnings file, --json, the notes
    of the page)."""
    import re
    m = re.match(r"(\d+) saved file\(s\) that (.+?) rests? on have no Record of what they were made from "
                 r"\((.+?)\)\. A change of such a file itself", str(note))
    if not m:
        return None
    n, who, files = int(m.group(1)), m.group(2), m.group(3)
    for cid, said in ((names or {}).get("claims") or {}).items():
        number = re.match(r"Claim \d+", str(said))
        if number:
            who = re.sub(rf"\bclaim {re.escape(cid)}(?![\w-])", number.group(0), who)
    first = files.split(", ")[0].split(" and ")[0]
    listed = first if n == 1 else f"{first} and {n - 1} more"
    return [f"{n} saved file{'' if n == 1 else 's'} behind {who} {'has' if n == 1 else 'have'} no Record of what "
            f"{'it was' if n == 1 else 'they were'} made from.",
            "Why it matters: a change of such a file is found and makes a Draft; a change of the evidence behind "
            "it is not found.",
            f"Nothing to do now. The file{'' if n == 1 else 's'}: {listed}."]


# ------------------------------------------------------------------------------------------------ the steps

def check_route(root):
    """Stop (UserFixableError) unless the Runbook `root` is on the Report route and has its Report notebook.
    Returns the plain lines to say before going on (the old spec is still there)."""
    f = shapes.files(root)
    how = shapes.route(root)
    if how == "spec":
        raise errors.UserFixableError(
            "this Runbook's page is built with `cartoagent report build`; `cartoagent report convert` changes "
            "it over to the Report notebook")
    if how is None:
        raise errors.UserFixableError(
            f"this Runbook has no {shapes.SUMMARY_DIR}/{shapes.CLAIMS_FILE}: start its Report with "
            "`cartoagent notebook new --report`")
    if not f["notebook"].is_file():
        raise errors.UserFixableError(
            f"this Runbook has {shapes.SUMMARY_DIR}/{shapes.CLAIMS_FILE} and no Report notebook "
            f"({shapes.SUMMARY_DIR}/{shapes.NOTEBOOK_FILE}); `cartoagent notebook new --report` writes one")
    return [OLD_SPEC_LINE] if f["old_spec"].is_file() else []


def need_outputs(root, report_notebook=False, write_page=True):
    """Stop (UserFixableError, exit code 4) when a notebook of the Runbook does not hold the outputs of its run
    (`cartoagent.runbook.without_outputs`): no page is written then. report_notebook=False: every
    notebook but the Report notebook, asked before that one is run. True: the Report notebook alone, asked
    after its run. write_page=False: asked by `report check`, which writes no page; the message then starts
    with "nothing was checked:" and ends with the check, not the export."""
    from cartoagent import runbook as rbmod
    from cartoagent.notebook import status
    root = Path(root)
    own = (Path(shapes.SUMMARY_DIR) / shapes.NOTEBOOK_FILE).as_posix()
    rows = status.judge(root)["notebooks"]
    name = _reach(root)
    export_cmd = for_runbook(EXPORT_CMD if write_page else CHECK_CMD, name)
    stopped = "no page was written" if write_page else "nothing was checked"
    if report_notebook:
        found = rbmod.without_outputs(root, [r for r in rows if r["notebook"] == own])
        if found:
            raise errors.UserFixableError(
                f"{stopped}: the Report notebook ({own}) was run, but its file does not hold the "
                "outputs of that run. This happens when the file is changed while it runs: save and close it "
                f"in the editor where it is open, then run: {export_cmd}")
        return
    elsewhere = rbmod.run_elsewhere(root, rows)
    if elsewhere:      # copied here with their outputs: nothing shows that the results were made in this Runbook
        raise errors.UserFixableError(
            f"{stopped}: {len(elsewhere)} notebook{'' if len(elsewhere) == 1 else 's'} of this Runbook "
            f"{'was' if len(elsewhere) == 1 else 'were'} run in another Runbook ({elsewhere[0][1]}), so the "
            "outputs and results were not made here: " + ", ".join(rel for rel, _ in elsewhere)
            + ". Run: " + ", then ".join([for_runbook(RUN_OUT_OF_DATE, name), export_cmd]))
    found = rbmod.without_outputs(root, rows, skip=(own,))
    if not found:
        return
    n = len(found)
    if all(st["never_run"] for _, st in found):
        what = "1 notebook was never run" if n == 1 else f"{n} notebooks were never run"
    else:
        what = ("1 notebook does not hold the outputs of its run" if n == 1 else
                f"{n} notebooks were never run or do not hold the outputs of their run")
    # `--out-of-date --all` runs every notebook on this list, also one that is otherwise up to date
    unread = {r["notebook"] for r in rows if r.get("exploration")}
    why = ("and a Runbook is handed over only with every notebook run" if all(rel in unread for rel, _ in found)
           else "so the Report would rest on results no notebook made")
    raise errors.UserFixableError(
        f"{stopped}: {what}, {why}: " + ", ".join(rel for rel, _ in found)
        + ". Run: " + ", then ".join([for_runbook(RUN_OUT_OF_DATE, name), export_cmd]))


def _record_beside(root, rel, hint=None):
    """The Record (a dict) of the file `rel` of the Runbook `root`: the one a cell named (`hint`), else the
    `*.provenance.json` in the file's folder that lists a file of that name among its outputs. None when
    there is none."""
    root = Path(root)
    target = root / rel
    paths = [root / hint] if hint else []
    try:
        paths += sorted(target.parent.glob("*.provenance.json"))
    except OSError:
        pass
    for p in dict.fromkeys(paths):
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict) and any(Path(str(o)).name == target.name for o in rec.get("outputs") or []):
            return rec
    return None


def _script_of(root, rec):
    """The script that a Record says made its outputs, relative to the Runbook when it lies there; None when a
    cartoagent command made them. A script's Record (cartoagent.record.write) has a `script` entry and a
    command line that starts with python; a command's Record has neither."""
    script = rec.get("script") if isinstance(rec.get("script"), dict) else {}
    path = script.get("path")
    argv = [str(a) for a in rec.get("argv") or []]
    if not path and len(argv) > 1 and Path(argv[0]).name.startswith("python") and argv[1].endswith(".py"):
        path = argv[1]
    if not path:
        return None
    root = Path(root).resolve()
    p = Path(str(path))
    for cand in ([p] if p.is_absolute() else [root / p, root / str(rec.get("cwd") or "") / p]):
        try:
            return cand.resolve().relative_to(root).as_posix()
        except (OSError, ValueError):
            continue
    return p.as_posix()


def script_figures(root, collected=None):
    """[(file, script)] for each figure or flow the Report shows that a script drew: the file relative to the
    Runbook, and the script its Record names (`_script_of`). The figures are those of `collected` (the
    collected file of the Report notebook, as a dict); without it, those of summary/sources.json, else of the
    collected file on disk. A figure whose Record is not found is left out: nothing can be said about it."""
    root = Path(root)
    f = shapes.files(root)
    rows = []
    if collected is None:
        try:
            entries = json.loads(f["sources"].read_text(encoding="utf-8")).get("entries") or []
            rows = [(e.get("file"), None) for e in entries
                    if isinstance(e, dict) and e.get("kind") in ("figure", "flow")]
        except (OSError, ValueError, AttributeError):
            try:
                collected = json.loads(f["collected"].read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return []
    if isinstance(collected, dict):
        rows = [(fig.get("path"), fig.get("record")) for fig in collected.get("figures") or []
                if isinstance(fig, dict) and fig.get("kind") != "table"]
    out = []
    for file, hint in rows:
        if not isinstance(file, str) or not file or Path(file).is_absolute():
            continue
        rec = _record_beside(root, file, hint if isinstance(hint, str) else None)
        script = _script_of(root, rec) if rec else None
        if script and (file, script) not in out:
            out.append((file, script))
    return out


def script_figure_text(script):
    """What is said about a figure that the script `script` drew; the figure's file goes in front."""
    return (f"was drawn by the script {script}, not by a cartoagent command. If it is a dot plot, crosstab, "
            "Sankey, composition bar chart or map, draw it with the command instead: cartoagent agents figures "
            "lists them.")


def clean_run(root, timeout=None, progress=None):
    """Remove the collected file, then run the Report notebook clean in "collect what can be collected" mode.
    Returns the collected file as a dict. A run that does not go through raises with the cell's message
    (exit code 3 with the choices when a cell needs a decision, 5 when a tool failed, else 4)."""
    from cartoagent.notebook import runner
    f = shapes.files(root)
    f["collected"].unlink(missing_ok=True)
    before = os.environ.get(shapes.ENV_COLLECT)
    os.environ[shapes.ENV_COLLECT] = "1"
    try:
        res = runner.run_clean(f["notebook"], timeout=timeout, progress=progress)
    finally:
        if before is None:
            os.environ.pop(shapes.ENV_COLLECT, None)
        else:
            os.environ[shapes.ENV_COLLECT] = before
    if not res.get("ok"):
        f["collected"].unlink(missing_ok=True)          # the part a failed run wrote is never read
        cell = res.get("cell_index")
        text = (f"the Report notebook did not run through"
                + (f" (cell {cell})" if cell is not None else "") + f": {res.get('message')}\n"
                "No page was written. Fix the cell (to change what the analysis does, ask the user first), then "
                f"run `{for_runbook(EXPORT_CMD, _reach(root))}` again.")
        code = res.get("exit_code")
        if code == 3:
            raise errors.AmbiguousError(text, choices=res.get("choices"))
        raise (errors.ToolFailure if code == 5 else errors.UserFixableError)(text)
    if not f["collected"].is_file():
        raise errors.UserFixableError(
            "the Report notebook ran and wrote down nothing: it has no cell that says where a number, a figure "
            "or a claim comes from (nb.number, nb.figure, nb.sankey, nb.data_table, nb.claim, nb.lead)")
    collected = collect.read_collected(root)
    if not collected["clean"]:
        raise errors.UserFixableError(f"{shapes.SUMMARY_DIR}/{shapes.COLLECTED_FILE} was not written by a Clean "
                                      f"run; {collect.export_again(root)}")
    return collected


def page_notes(judged):
    """What the notebook status says that is not a substantial change, as plain lines for the page: a new tool
    version, Free cell code, a Judgement whose basis is not where its Record names it, a file kept though it
    cannot be made again."""
    out = []
    changed = [n["notebook"] for n in judged.get("notes") or [] if n.get("note") == "tool_changed"]
    if changed:
        out.append("cartoagent has changed since the last clean run of: " + ", ".join(changed)
                   + ". Nothing is out of date for it.")
    for row in judged.get("notebooks") or []:
        free = row.get("free_cells") or []
        if free and not row.get("exploration"):
            cells = "1 cell" if len(free) == 1 else f"{len(free)} cells"
            out.append(f"{row['notebook']} has {cells} of code that is not a cartoagent command; that code is "
                       "not tested (see \"Notebooks, in the order of a run\" below).")
    for n in judged.get("notes") or []:
        if n.get("note") == "judgement_basis_not_found":
            out.append(f"{n.get('path')}: {n.get('message')}")
        elif n.get("note") == "kept, not reproducible":
            out.append(f"{n.get('path')} is kept though it cannot be made again (kept, not reproducible).")
    return out


def _finding(kind, what, was, now, message):
    return {"kind": kind, "what": what, "was": was, "now": now, "message": message}


def find_pending(root, spec, numbers, judged, checks):
    """What `changes.pending` says, checked against its shape, with one `number-gone` finding added to the
    whole-Report list for a MISSING number that no finding names."""
    from cartoagent.report import changes
    pending = changes.pending(root, spec.collected, spec.words, checks, judged)
    bad = shapes.findings_problems(pending)
    if bad:
        raise RuntimeError("cartoagent.report.changes.pending did not give the findings shape: " + "; ".join(bad[:5]))
    pending = {"claims": {str(k): list(v) for k, v in pending["claims"].items()}, "report": list(pending["report"])}
    named = {f["what"] for fs in list(pending["claims"].values()) + [pending["report"]] for f in fs
             if f["kind"] == "number-gone"}
    for nid, why in collect.missing_numbers(numbers).items():
        if nid not in named:
            pending["report"].append(_finding(
                "number-gone", nid, None, "MISSING",
                f"the number {nid} could not be read ({why}); the page shows MISSING for it"))
    return pending


def write_pending(root, pending, now):
    """Write report.pending.json: the findings, the hashes of the two files they were judged on, and one key
    per claim. Returns (path, the dict written)."""
    f = shapes.files(root)
    claims_sha, collected_sha = tools.sha256_file(f["claims"]), tools.sha256_file(f["collected"])
    obj = {"format": shapes.PENDING_FORMAT, "format_version": shapes.PENDING_VERSION, "date": now,
           "claims_sha256": claims_sha, "collected_sha256": collected_sha,
           "claims": {cid: {"findings": fs, "key": shapes.pending_key(fs, claims_sha, collected_sha)}
                      for cid, fs in pending["claims"].items()},
           "report": pending["report"]}
    bad = shapes.pending_problems(obj)
    if bad:
        raise RuntimeError("the pending file would not have its shape: " + "; ".join(bad[:5]))
    layout.cache_dir(f["summary"])          # makes the cache folder and the link summary/cache
    path = f["pending"]
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path, obj


def is_draft(pending):
    return bool(pending["report"]) or any(pending["claims"].values())


def _stored_copies(records):
    """{name of a copy: its row, with the sha256 its image had} as the Records of the last exports stored it;
    a later Record of the list goes before an earlier one."""
    out = {}
    for record in records:
        try:
            rec = json.loads(Path(record).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        rows = (rec.get("inputs") or {}).get("copies") if isinstance(rec, dict) else None
        out.update({str(r["copy"]): r for r in rows or [] if isinstance(r, dict) and r.get("copy")})
    return out


def write_copies(root, collected, records, max_image_mb, warnings, draft=False):
    """The small copies in summary/: `summary/<copy>` for every figure or flow whose cell says copy=. One
    is written only when it is missing or its image has another hash than the one the last export stored
    (`records`: the Record of the Report, then the Record of the Draft). A file of that name that is there and
    that no export wrote (it is in neither Record, and `report image` left no Record beside it) is left as it
    is, with a warning. draft=True (a Draft export): a copy that is there is never written again, so the
    copies stay the pictures of the last Report; its row is the stored one. Returns (rows for the Record's
    inputs, the copies written now, every copy path)."""
    from cartoagent.images import write_compact
    f = shapes.files(root)
    stored = _stored_copies(records)
    rows, written, every = [], [], []
    for fig in collected["figures"]:
        name = fig.get("copy")
        if not name:
            continue
        image = fig.get("image") if fig["kind"] == "sankey" else fig["path"]
        src, dest = Path(root) / str(image), f["summary"] / name
        if not image or not src.is_file():
            warnings.append(f"item {fig['id']}: the small copy {name} was not written: its image is not there")
            continue
        if dest.suffix.lower() not in COPY_TYPES:
            warnings.append(f"item {fig['id']}: the small copy {name} was not written: its name must end in "
                            ".webp or .png")
            continue
        sha = tools.sha256_file(src)
        if dest.is_file() and name not in stored \
                and not Path(str(dest.with_suffix("")) + ".image.provenance.json").is_file():
            warnings.append(f"item {fig['id']}: {shapes.SUMMARY_DIR}/{name} is there and was not written by "
                            "`cartoagent report export` or `cartoagent report image`, so it was left as it is; "
                            "to have the small copy written, move that file away or give the copy another name")
            continue
        if draft and dest.is_file():
            # the copy of the last Report stays; the Record of the Draft repeats what is known about it
            if name in stored:
                rows.append(stored[name])
                every.append(dest)
            continue
        if not dest.is_file() or (stored.get(name) or {}).get("sha256") != sha:
            try:
                write_compact(src, dest, max_bytes=round(max_image_mb * 1024 ** 2) if max_image_mb else None)
            except (OSError, ValueError) as e:
                warnings.append(f"item {fig['id']}: the small copy {name} was not written: {e}")
                continue
            written.append(dest)
        rows.append({"file": str(src), "copy": name, "sha256": sha, "size": src.stat().st_size})
        every.append(dest)
    return rows, written, every


def write_sources(root, spec, warnings):
    """Write `summary/sources.json`: what made each figure, flow, table and number of the Report (the shape is
    in `cartoagent.pages`; the facts are `spec.sources`, from `collect.source_facts`). The file is tracked, so
    it holds no date, no cell number and no path of this computer, and it is written only when its text
    differs. Returns its path. When the facts do not have the shape, nothing is written, one line is added to
    `warnings`, and the path is returned only when a file of an earlier export is there."""
    from cartoagent import pages
    path = shapes.files(root)["sources"]
    text, bad = collect.sources_text(spec.sources)
    if bad:
        warnings.append(f"{shapes.SUMMARY_DIR}/{shapes.SOURCES_FILE} was not written, so the pages may name an "
                        "older maker for a figure or a table: " + "; ".join(bad[:5]))
        return path if path.is_file() else None
    pages.write_text(path, text)
    return path


def write_pages(root, warnings, before_report=False):
    """Write the pages of the Runbook for a web browser, as the two steps an export needs:

        before_report=True    the Prompt page, before the Report page is written (the Report's top bar links to
                              it and to the Front page)
        before_report=False   every page whose bytes differ (so also the Front page, which links to the Report)
                              and the first cell of the Report notebook, after the Report page is written;
                              each page of an earlier version that is taken away gets one log line

    An export creates the pages of a Runbook that has none yet. Nothing is written with CARTOAGENT_PAGES=off.
    Never raises: a failure is one line added to `warnings`. Returns the pages that the second step will write
    and the first did not (the Front page), for the `pages` key of the Report page's switch; an empty list when
    no page is written."""
    try:
        from cartoagent.pages import FRONT_PAGE, PROMPT_PAGE, write as pages_write
        if not pages_write.pages_wanted():
            return []
        if before_report:
            from cartoagent.pages import prompt_page
            pages_write.write_text(Path(root) / PROMPT_PAGE, prompt_page.page(root))
            return [FRONT_PAGE]
        res = pages_write.write_all(root)
        pages_write.say_removed(res.get("removed"))
        if res["problems"]:
            warnings.append("the pages were not updated: " + "; ".join(res["problems"][:3]))
    except Exception as e:   # noqa: BLE001 - a page never fails an export
        warnings.append(f"the pages were not updated: {type(e).__name__}: {e}")
    return []


def first_cell(root, warnings):
    """Bring the first cell of the Report notebook up to date before the notebook is run (what was found, what
    was asked, the steps: `cartoagent.pages.report_cell`). Only a note changes, so the notebook stays up to
    date. Nothing is written with CARTOAGENT_PAGES=off. Never raises: a failure is one line in `warnings`."""
    try:
        from cartoagent.pages import report_cell, write as pages_write
        if pages_write.pages_wanted():
            report_cell.update(root)
    except Exception as e:   # noqa: BLE001 - a note never fails an export
        warnings.append(f"the first cell of the Report notebook was not updated: {type(e).__name__}: {e}")


def check_lines(root, lines):
    """The check warnings an export reports. In a Runbook with no Display item, the lines that say "this
    figure is not a display item" are left out: there they are true of every figure and nothing is wrong, so
    they are not warnings. A Runbook that has a Display item keeps them (they name the figures that are not
    compared with a kept image). Returns (the lines, whether the Runbook has a Display item)."""
    RD = importlib.import_module("cartoagent.report.render")
    try:
        from cartoagent import items as I
        has_items = bool(I.list_items(Path(root)))
    except Exception:   # noqa: BLE001 - when the items cannot be read, every line is kept
        has_items = True
    if has_items:
        return list(lines), True
    drop = {line for key, found in RD.warning_groups(lines) if key[0] == "not-an-item" for _, _, line in found}
    return [line for line in lines if str(line) not in drop], False


def _kept_date(html, past):
    """The date of the findings a kept Report shows: the date of the newest round snapshot, else the day the
    file was written."""
    if past and past[-1].get("date"):
        return str(past[-1]["date"])
    return _dt.date.fromtimestamp(Path(html).stat().st_mtime).isoformat()


# ------------------------------------------------------------------------------------------------ the export

def run(root, out=None, strict=False, cdn=True, max_px=2000, max_image_mb=2.5, warn_mb=None, build_cmd=None,
        version=None, git_commit=None, write_page=True, timeout=None, progress=None):
    """Export the Report of the Runbook `root` (the module text has the steps). Returns a dict:

        html        the Report (`report.html`), or None when there is none on disk
        draft       the Draft report written now, or None
        is_draft    whether something is pending
        pending     {"claims": {id: [finding]}, "report": [finding]}
        pending_file, round, previous_round, size_mb, warnings, errors (the MISSING numbers), messages,
        record, history_files, copies (written now), n_claims, n_marked, n_items, n_images,
        sources (summary/sources.json; not there with write_page=False)

    out: another place for the Report; the Draft, the Record and the round snapshots then go beside it.
    strict: a Draft raises UserFixableError (exit code 4) after everything was written; its message starts
    with the `DRAFT report:` line, and the warnings are logged first. cdn, max_px,
    max_image_mb, warn_mb: as `report build`. write_page=False: `report check` on this route. timeout: seconds
    for one cell of the Report notebook; progress: a function that gets each progress line of its run."""
    import cartoagent
    from cartoagent import report as R
    from cartoagent.notebook import status
    # the package gives the name `render` to the function, so the module is fetched by its full name
    RD = importlib.import_module("cartoagent.report.render")

    root = Path(root).resolve()
    f = shapes.files(root)
    messages = check_route(root)
    need_outputs(root, write_page=write_page)       # the other notebooks, before anything is run or written
    early = []
    if write_page:
        first_cell(root, early)
    collected = clean_run(root, timeout=timeout, progress=progress)
    need_outputs(root, report_notebook=True, write_page=write_page)     # the Report notebook, after its run

    state = status.load(root)
    spec, numbers, pr = collect.to_spec(root, state=state, collected=collected)
    missing = collect.missing_numbers(numbers)
    expected = {f"number {nid}: {why}" for nid, why in missing.items()}
    other = [e for e in pr.errors if e not in expected]
    if other:
        raise errors.UserFixableError(f"{len(other)} problem(s) with the Report of this Runbook; no page was "
                                      "written:\n  - " + "\n  - ".join(other))

    judged = status.judge(root)
    checks = C.load_checked(root)
    names = plain_names(spec)
    pending = find_pending(root, spec, numbers, judged, checks)
    from cartoagent.report import changes
    # figures that could not be compared because this copy came without its working files: said, not marked
    not_compared = getattr(changes, "not_compared", None)
    uncompared = [_sentence(in_plain_words(line, names))
                  for line in (not_compared(root, spec.collected, spec.words, checks, judged)
                               if not_compared else [])]
    built = R.now_iso()
    checked_lines, has_items = check_lines(root, pr.warnings)
    pending_file, _ = write_pending(root, pending, built)
    draft = is_draft(pending)
    marked = sum(1 for c in spec.claims if pending["claims"].get(c["id"]))

    html = Path(out).resolve() if out else f["html"]
    if html.suffix.lower() not in (".html", ".htm"):
        raise errors.UserFixableError(f"the page must end in .html: {html}")
    draft_path = f["draft"] if not out else html.with_name(html.stem + ".draft.html")
    no_basis = no_basis_lines(root, spec)
    hdir = f["history"] if not out else R.default_history_dir(html)
    past = H.load_snapshots(hdir)
    date = spec.date or _dt.date.today().isoformat()
    snap = H.snapshot(spec, numbers, 0, date)
    rnd = H.choose_round(spec.round, snap, past)
    snap["round"] = rnd
    prev = H.previous(past, rnd)
    warnings = checked_lines + no_basis + uncompared + early
    result = {"html": str(html) if html.is_file() else None, "draft": None, "is_draft": draft, "pending": pending,
              "pending_file": str(pending_file), "round": rnd, "previous_round": prev.get("round") if prev else None,
              "size_mb": None, "warnings": warnings, "errors": sorted(expected), "messages": messages,
              "record": None, "history_files": [], "copies": [], "n_claims": len(spec.claims), "n_marked": marked,
              "n_items": len(spec.items), "n_images": None, "runbook": state.name,
              "n_kinds": _counts(spec),
              "runbook_arg": _reach(root), "history_dir": str(hdir),
              "what_changed": changed_lines(pending, names, _reach(root)), "names": names,
              "check_warnings": checked_lines + [f"ERROR: {e}" for e in pr.errors]}
    try:        # a hint, printed with the result; it is not counted among the warnings of the page
        result["script_figures"] = [f"{file} {script_figure_text(script)}"
                                    for file, script in script_figures(root, collected)]
    except Exception:   # noqa: BLE001 - a hint never fails an export
        result["script_figures"] = []
    if not write_page:
        return result

    # the facts file first, so that every page written after it can read it
    sources = write_sources(root, spec, warnings)
    result["sources"] = str(sources) if sources else None
    # then the Prompt page, so that the link the Report page makes to it leads somewhere. The Front page is
    # written last (it links to the Report); the Report page is told that it will be there.
    front_coming = write_pages(root, warnings, before_report=True)

    diff = H.diff(prev, snap)
    shown_hist = sorted([s for s in past if s.get("round") != rnd] + [snap], key=lambda s: s.get("round", 0))
    page_path = draft_path if draft else html
    build_warnings = []
    embedded = {"dir": layout.cache_dir(f["summary"]) / shapes.EMBEDDED_DIR, "used": set()}
    info = {"out": page_path, "embed_cache": embedded, "tables": spec.tables, "warnings": build_warnings, "diff": diff,
            "history": shown_hist, "history_enabled": True, "history_dir": hdir, "round": rnd, "date": date,
            "built": built, "max_px": int(max_px), "max_image_bytes": int(max_image_mb * 1e6), "cdn": cdn,
            "build_cmd": build_cmd or EXPORT_CMD,
            "version": version if version is not None else cartoagent.__version__,
            "git_commit": git_commit if git_commit is not None else tools.git_commit(),
            "check_warnings": checked_lines + [f"ERROR: {e}" for e in pr.errors],
            "report": {"draft": draft, "pending": pending, "checks": checks, "figures": spec.made_by,
                       "display_items": has_items,
                       "table_files": spec.made_by_file, "notebooks": spec.notebooks, "notes": page_notes(judged) + no_basis + uncompared,
                       "pages": front_coming}}
    # two passes, as `report build`: the first measures the embedded images for the provenance line
    page, img_bytes = RD.render(spec, numbers, dict(info, log=False))
    n_images = page.count('id="img-')
    info.update(n_images=n_images, img_mb=img_bytes / 1e6)
    build_warnings.clear()
    page, img_bytes = RD.render(spec, numbers, info)
    RD.drop_unused_embedded(embedded)
    page_path.parent.mkdir(parents=True, exist_ok=True)
    page_path.write_text(page, encoding="utf-8")
    size_mb = page_path.stat().st_size / 1e6
    limit = R.WARN_MB if warn_mb is None else warn_mb
    if size_mb > limit:
        build_warnings.append(f"{page_path.name} is {size_mb:.1f} MB (> {limit:g} MB): too big to e-mail; lower "
                              "--max-px or --max-image-mb, or show fewer large figures")
    hist_files = []
    # the Report's Record always describes the Report on disk; a Draft has its own Record, removed with it
    report_record = Path(str(html.with_suffix("")) + ".report.provenance.json")
    draft_record = Path(str(draft_path.with_suffix("")) + ".report.provenance.json")
    stored_in = [p for p in (report_record, draft_record) if p.is_file()]
    if draft:
        if html.is_file():
            try:
                RD.put_newer_results(html, _kept_date(html, past), draft=draft_path.name)
            except ValueError as e:
                build_warnings.append(f"{html.name} is not a page written by `{EXPORT_CMD}` ({e}), so the line "
                                      "saying that newer results exist was not put at its top; it was left as "
                                      "it is")
    else:
        hist_files = H.save(hdir, snap, spec.path)
        draft_path.unlink(missing_ok=True)
    # the Front page and the first cell of the Report notebook: they show the findings of the Report that was
    # just written (its round is saved above). Before the Record, which stores the checksum of the notebook.
    write_pages(root, warnings)

    copy_rows, copies, every_copy = write_copies(root, collected, stored_in, max_image_mb, build_warnings,
                                                 draft=draft)
    if not draft:
        draft_record.unlink(missing_ok=True)
    warnings += build_warnings
    from cartoagent.report.spec import files_read
    read = [Path(p) for p in files_read(spec, build=True)]
    read += [p for p in (f["checked"], f["notebook"]) if p.is_file()]
    record = tools.write_provenance(
        str(page_path.with_suffix("")), kind="report",
        inputs={"claims": str(f["claims"]), "collected": {"file": str(f["collected"])},
                "files": [{"file": str(p)} for p in dict.fromkeys(read)], "copies": copy_rows},
        outputs=[page_path] + hist_files + every_copy + ([sources] if sources else []),
        params={"runbook": state.name, "round": rnd, "previous_round": result["previous_round"],
                "draft": draft,
                "pending": {"claims": {cid: [shapes.cleared(x) for x in fs]
                                       for cid, fs in pending["claims"].items() if fs},
                            "report": [shapes.cleared(x) for x in pending["report"]]},
                "size_mb": round(size_mb, 2), "max_px": max_px, "max_image_mb": max_image_mb, "cdn": cdn},
        notes={"warnings": warnings, "errors": sorted(expected)},
        relative_to=root, argv=shlex.split(build_cmd) if build_cmd else shlex.split(EXPORT_CMD))
    result.update(html=str(html) if html.is_file() else None, draft=str(draft_path) if draft else None,
                  size_mb=size_mb, record=str(record) if record else None,
                  history_files=[str(p) for p in hist_files], copies=[str(p) for p in copies], n_images=n_images,
                  diff_changes=diff["n_changes"] if diff else None)
    if strict and draft:
        # the error starts with the Draft line; a notice about something else (the old report.yaml) is a warning
        import logging
        for w in warnings + messages:
            logging.getLogger("cartoagent").warning("%s", w)
        raise errors.UserFixableError("\n".join(brief_lines(dict(result, messages=[])))
                                      + "\n(--strict: a Draft report is an error)")
    return result


# ------------------------------------------------------------------------------------------------ what to print

def _sentence(text):
    return text[:1].upper() + text[1:]


def plain_names(spec):
    """How the pages name what a finding names by its id: {"claims": {id: 'Claim 5 "its title"'}, "figures":
    {id: its title}, "numbers": {id: its label}} (only where there is a title or a label that is not the id)."""
    claims, figures, numbers = {}, {}, {}
    for i, c in enumerate(spec.claims or [], 1):
        title = " ".join(str(c.get("title") or "").split())
        # a title that is itself a quotation is not put in quotes a second time
        claims[str(c.get("id"))] = (f"Claim {i}" if not title else
                                    f"Claim {i} ({title})" if '"' in title else f'Claim {i} "{title}"')
    for it in spec.items or []:
        fid = str(getattr(it, "id", None) if not isinstance(it, dict) else it.get("id"))
        title = getattr(it, "title", None) if not isinstance(it, dict) else it.get("title")
        title = " ".join(str(title or "").split())
        if title and title != fid:
            figures[fid] = title
    for nid, n in (spec.numbers or {}).items():
        label = " ".join(str((n or {}).get("label") or "").split())
        if label and label != str(nid):
            numbers[str(nid)] = label
    return {"claims": claims, "figures": figures, "numbers": numbers}


def in_plain_words(message, names, runbook=None):
    """A finding's sentence with each id replaced by the words the pages use for it: `claim c_k31` becomes
    `Claim 5 "its title"`, `the figure glom_maps` becomes `the figure "its title"`, `the number n` becomes
    `the number "its label"`. `runbook`: how a command names the Runbook; each command the sentence gives
    between backticks then names it, so that it can be typed as printed."""
    import re
    text = str(message)
    if runbook:
        text = re.sub(r"`(cartoagent [^`]*)`",
                      lambda m: f"`{m.group(1) if '--runbook' in m.group(1) else for_runbook(m.group(1), runbook)}`",
                      text)
    for word, table in (("claim", names.get("claims") or {}), ("the figure", names.get("figures") or {}),
                        ("the number", names.get("numbers") or {})):
        for key in sorted(table, key=len, reverse=True):
            said = table[key] if word == "claim" else f'{word} "{table[key]}"'
            text = re.sub(rf"\b{re.escape(word)} {re.escape(key)}(?![\w-])", lambda m, s=said: s, text)
    return text


def changed_lines(pending, names, runbook=None):
    """What changed, for a person: under each marked Claim, by the number and title the pages give it, one
    sentence for each finding, with titles in place of ids. The ids, kinds and hashes are in the result
    (`pending`) and in the pending file."""
    out = []
    groups = [(cid, fs) for cid, fs in pending["claims"].items() if fs] + \
        ([(None, pending["report"])] if pending["report"] else [])
    for cid, fs in groups:
        if cid is None:
            out.append("The whole Report:")
        elif cid == shapes.LEAD_ID:
            out.append("The Summary text:")
        else:
            out.append(f"{(names.get('claims') or {}).get(cid) or 'Claim ' + cid}:")
        for f in fs:
            text = in_plain_words(f.get("message") or finding_line(cid or "(whole Report)", f), names, runbook)
            out.append("  - " + text[:1].upper() + text[1:] + ("" if text.endswith(".") else "."))
    return out


def finding_line(claim_id, f):
    """`c_inf  number-changed  inf_t48  0.412 -> 0.398`"""
    line = f"{claim_id}  {f.get('kind')}  {f.get('what')}"
    if f.get("was") is not None or f.get("now") is not None:
        line += f"  {f.get('was') if f.get('was') is not None else '(none)'} -> " \
                f"{f.get('now') if f.get('now') is not None else '(none)'}"
    return line


def next_commands(pending, runbook=None):
    """The commands that take the Draft mark off, in the order to run them. `runbook`: the Runbook's name,
    written into each command so that it can be run as printed."""
    every = [(cid, x) for cid, fs in pending["claims"].items() for x in fs] + \
        [(None, x) for x in pending["report"]]
    export_cmd = for_runbook(EXPORT_CMD, runbook)
    recheck = for_runbook("cartoagent report recheck", runbook)
    out = []
    if any(x["kind"] == "not-clean" for _, x in every):
        out.append(f"{for_runbook(RUN_OUT_OF_DATE, runbook)}    (then `{export_cmd}` again)")
    gone = sorted({x["what"] for _, x in every if x["kind"] == "number-gone"})
    if gone:
        out.append("reword the claims that cite " + ", ".join(gone) + f" or bring the number back, then "
                   f"`{export_cmd}` again")
    removed = [x["what"] for _, x in every if x["kind"] == "claim-removed"]
    for cid in removed:
        out.append(f'{recheck} --removed {cid} --note "..."')
    claims = [cid for cid, fs in pending["claims"].items()
              if fs and all(x["kind"] not in shapes.NOT_CLEARABLE for x in fs)]
    if claims:
        out.append(recheck + " " + " ".join(f'--claim {cid} --note "..."' for cid in claims)
                   + "    (after reading each claim again)")
    return out


ASK_AGENT = "read the marked claims again and export the Report"
USER_NOTE = "what I changed; the conclusion is unchanged"
USER_READING = ("A reading by the user is stored and shown on the page, but it does not turn the Draft into the "
                "Report: for that the agent reads the Claim too.")
WARNING_EXAMPLES = 3


def brief_lines(result):
    """The short form: the page, one line per finding, then the commands. It is the message of a Draft under
    --strict (it starts with the `DRAFT report:` line)."""
    pending = result["pending"]
    out = list(result.get("messages") or [])
    copies = ", ".join(Path(p).name for p in result.get("copies") or [])
    if not result["is_draft"]:
        out.append(f"Report: {result['html']}" if result.get("html") and result.get("size_mb") is not None
                   else "Nothing pending: the Report can be exported")
        if copies:
            out.append(f"Small copies written in {shapes.SUMMARY_DIR}/: {copies}")
        return out
    head = f"DRAFT report: {result['draft']}" if result.get("draft") else "Something is pending: a Draft report"
    out.append(f"{head}  ({result['n_marked']} of {result['n_claims']} claims marked)")
    if copies:
        out.append(f"Small copies written in {shapes.SUMMARY_DIR}/, from results that have not "
                   f"been re-checked: {copies}")
    for cid, fs in pending["claims"].items():
        out += [finding_line(cid, x) for x in fs]
    out += [finding_line("(whole Report)", x) for x in pending["report"]]
    nxt = next_commands(pending, result.get("runbook_arg") or result.get("runbook"))
    if nxt:
        out.append("Next:")
        out += [f"  {c}" for c in nxt]
    return out


def warning_summary(warnings, full_list=None, examples=WARNING_EXAMPLES, check=None, names=None, runbook=None):
    """The warnings of an export as a short text, counted and worded as the Report page does at its top.

    check: the check warnings (what the page counts as "N check warnings of K kinds"; default: every
    warning). Every other warning is a note, printed whole after them (the page shows those under "note(s)").
    For each kind its count, the page's sentence and at most `examples` of its lines, a figure by its title
    (`names`, see `plain_names`). full_list: the file that holds every warning. runbook: how a command names
    the Runbook (see `for_runbook`)."""
    RD = importlib.import_module("cartoagent.report.render")
    warnings = list(dict.fromkeys(str(w) for w in warnings or []))
    if not warnings:
        return []
    check = warnings if check is None else list(dict.fromkeys(str(w) for w in check))
    notes = [w for w in warnings if w not in check]
    titles = (names or {}).get("figures") or {}

    def figure(fid, file=None):
        said = f'"{titles[fid]}"' if fid in titles else f"figure {fid}"
        return f"{said} ({file})" if file else said

    def few(rows):
        return rows[:examples] + ([f"... and {len(rows) - examples} more"] if len(rows) > examples else [])

    out = []
    if check:
        n, k = RD.count_warnings(check)
        head = f"{n} check warning{'' if n == 1 else 's'}" + (f" of {k} kinds" if k > 1 and n > k else "")
        out.append(f"{head} (none of them stopped the page; the page lists them at its top):")
        for key, found in RD.warning_groups(check):
            m = len(found)
            if m == 1 or key[0] == "one":
                out += [f"  - {in_plain_words(line, names or {}, runbook)}" for _, _, line in found]
            elif key[0] == "not-an-item":
                add = for_runbook(f"cartoagent figures add {found[0][1]}", runbook)
                out.append(f"  - {m} {RD.NOT_ITEMS} To make the first one a Display item: {add}")
                out += [f"      {row}" for row in few([figure(i, d) for i, d, _ in found])]
            elif key[0] == "caption":
                out.append(f"  - {m} {RD.CAPTIONS_LEAN}")
                out += [f"      {row}" for row in few([f'{figure(i)}: begins "{d}"' for i, d, _ in found])]
            else:
                out.append(f"  - {m} {key[2]}s, each with this warning: {key[3]}")
                out += [f"      {row}" for row in few([str(i) for i, _, _ in found])]
    if notes:
        out.append(f"{len(notes)} note{'' if len(notes) == 1 else 's'}:")
        for w in notes:
            short = no_basis_short(w, names or {})
            if short:
                out += [f"  - {short[0]}"] + [f"    {line}" for line in short[1:]]
            else:
                out.append(f"  - {in_plain_words(w, names or {}, runbook)}")
    if full_list:
        out.append(f"Every warning in full: {full_list}")
    return out


def round_text(result):
    """`round 2 (previous round kept at ...; 3 changes since)`: the round of a Report. The part in brackets is
    there only when a previous round is kept."""
    text = f"round {result.get('round')}"
    prev = result.get("previous_round")
    if prev is not None:
        kept = f"round {prev}"
        if result.get("history_dir"):
            kept = str(Path(result["history_dir"]) / f"round-{int(prev):03d}.json")
        n = result.get("diff_changes")
        since = "" if n is None else f"; {n} change{'s' if n != 1 else ''} since"
        text += f" (previous round kept at {kept}{since})"
    return text


def next_steps(pending, runbook=None):
    """What a person does about a Draft report, as plain lines in the order to do them. `runbook`: how a
    command names the Runbook (see `for_runbook`). No line here is a re-check to copy without `--by user`: a
    re-check in the agent's name is the agent's to record, after it has read the Claim."""
    every = [(cid, x) for cid, fs in pending["claims"].items() for x in fs] + \
        [(None, x) for x in pending["report"]]
    export_cmd = for_runbook(EXPORT_CMD, runbook)
    out = []
    if any(x["kind"] == "not-clean" for _, x in every):
        out += ["First bring the results up to date, then export again:",
                f"    {for_runbook(RUN_OUT_OF_DATE, runbook)}",
                f"    {export_cmd}"]
    gone = sorted({x["what"] for _, x in every if x["kind"] == "number-gone"})
    if gone:
        out += ["A number the Report quotes could not be read (" + ", ".join(gone) + "). Ask the agent to bring "
                "it back or to reword the Claims that quote it, then export again:",
                f"    {export_cmd}"]
    removed = [x["what"] for _, x in every if x["kind"] == "claim-removed"]
    if removed:
        ids = ", ".join(removed)
        out += [f"A Claim that was in the last Report is gone from claims.yaml ({ids}). If that was on purpose, "
                "ask the agent:",
                f"    \"{'claim ' + ids + ' was' if len(removed) == 1 else 'claims ' + ids + ' were'} taken out "
                "on purpose; note it and export the Report\""]
    claims = [cid for cid, fs in pending["claims"].items()
              if fs and all(x["kind"] not in shapes.NOT_CLEARABLE for x in fs)]
    if claims:
        recheck = "cartoagent report recheck"
        out += ["To turn the Draft into the Report, ask the agent:",
                f"    \"{ASK_AGENT}\"",
                "If you are the agent: hand this over as a Draft. Read the marked claims again only when the user "
                "asks for the Report, one claim at a time, and tell the user that the re-checks are your own.",
                "You can record your own reading of a marked Claim as well:",
                "    " + for_runbook(f'{recheck} --claim {claims[0]} --by user --note "{USER_NOTE}"', runbook)]
        if len(claims) > 1:
            out.append("    (one such line for each marked Claim: " + ", ".join(claims) + ")")
        out.append(f"  {USER_READING}")
    return out


def _counts(spec):
    """{"figures", "tables"} as the Front page counts them: a flow is a figure, and a table that only numbers
    of the Report read is a table too."""
    figures = sum(1 for it in spec.items if it.get("kind") in ("image", "sankey"))
    listed = {str(it.get("path")) for it in spec.items if it.get("kind") == "table"}
    read = {str(e.get("file")) for e in getattr(spec, "sources", None) or []
            if isinstance(e, dict) and e.get("kind") == "table file"}
    return {"figures": figures, "tables": len(listed | read)}


def shown_text(result):
    """What the page shows, counted and worded as on the Front page: "17 figures, 11 tables"; when the kinds
    are not known, "22 figures and tables"."""
    kinds = result.get("n_kinds")
    if not isinstance(kinds, dict) or not kinds:
        return f"{result.get('n_items')} figures and tables"
    return ", ".join(f"{kinds[k]} {k[:-1] if kinds[k] == 1 else k}" for k in ("figures", "tables") if kinds.get(k)) \
        or "no figure or table"


def result_lines(result):
    """The last lines of `cartoagent report export`: which page was written, and what to do next."""
    arg = result.get("runbook_arg") or result.get("runbook")
    if not result["is_draft"]:
        if not (result.get("html") and result.get("size_mb") is not None):
            return ["Nothing pending: the Report can be exported"]
        out = [f"Report written: {result['html']}"]
        size = f"; {result['size_mb']:.1f} MB" if result.get("size_mb") is not None else ""
        out.append(f"  {round_text(result)}; {result.get('n_claims')} Claims, {shown_text(result)}{size}")
        out.append("Next: open it in a web browser (double-click the file, or follow the first link of the "
                   "Front page, index.html in the Runbook folder).")
        return out
    marked = f"{result['n_marked']} of {result['n_claims']} Claims marked"
    if not result.get("draft"):
        out = [f"Something is pending: a Draft report would be written ({marked})"]
    else:
        kept = (f"the last Report is kept at {result['html']}" if result.get("html")
                else "there is no Report yet")
        out = [f"DRAFT report written: {result['draft']} ({kept})",
               f"  {marked}: each has to be read again (\"What changed\" above says why; the Draft page "
               "says it under each marked Claim)."]
    steps = next_steps(result["pending"], arg)
    if steps:
        out.append("What to do next:")
        out += [f"  {line}" for line in steps]
    return out


def lines(result):
    """What `cartoagent report export` prints for a result of `run`, after its warnings: the notices, one line
    per finding, the small copies, then an empty line and the lines that matter (`result_lines`), so that the
    page written and what to do next are always the last lines."""
    pending = result["pending"]
    out = list(result.get("messages") or [])
    copies = ", ".join(Path(p).name for p in result.get("copies") or [])
    if result["is_draft"]:
        found = result.get("what_changed")
        if found is None:                       # a result made without the titles: the short form with ids
            found = [finding_line(cid, x) for cid, fs in pending["claims"].items() for x in fs]
            found += [finding_line("(whole Report)", x) for x in pending["report"]]
        if found:
            out.append("What changed since each Claim was last read:")
            out += found
    if copies:
        out.append(f"Small copies written in {shapes.SUMMARY_DIR}/"
                   + (", from results that have not been re-checked" if result["is_draft"] else "") + f": {copies}")
    out += [f"Warning: {line}" for line in result.get("script_figures") or []]
    return out + [""] + result_lines(result)


__all__ = ["run", "lines", "check_route", "clean_run", "find_pending", "write_pending", "write_copies",
           "page_notes", "next_commands", "finding_line", "is_draft", "EXPORT_CMD", "RUN_OUT_OF_DATE",
           "for_runbook", "no_basis_lines", "no_basis_short", "write_sources", "write_pages", "brief_lines",
           "result_lines", "next_steps", "warning_summary", "round_text", "changed_lines", "in_plain_words", "plain_names",
           "need_outputs", "script_figures", "script_figure_text"]
