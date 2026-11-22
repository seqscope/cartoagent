"""The pages of a Runbook that a person opens in a web browser, and the facts file beside them.

Two pages are written by cartoagent, never by hand, at the Runbook root:

    index.html                       the Front page: the answer, what was asked, the findings, the steps
    prompt.html                      the Prompt page: the prompt(s) the analysis answers, word for word

The third page of the set, summary/results/report.html (the Report), is written by `cartoagent report export`.
These pages link only to each other and to result files. The notebooks are the other side: a notebook links
only to notebooks, and a page never links to a notebook (a browser shows an .ipynb file as raw text). The
Report notebook's first cell lists the steps (`cartoagent.pages.report_cell`).

This module holds what every page writer shares, so that they only import it:

    the file names                   FRONT_PAGE, PROMPT_PAGE, REPORT_PAGE, SOURCES_FILE
    STATUS_LABEL                     the status of a claim in words, the same on every page
    written_by_cartoagent(path)      whether a file begins as every page cartoagent writes does
    write_text(path, text)           write a file only when its bytes differ
    the shape of summary/sources.json    source_entry, sources_object, sources_text, check_sources, read_sources,
                                     entries_of

and the modules beside it:

    cartoagent.pages.context         the notebooks of a Runbook read once, the prompt, the numbers of the Report
    cartoagent.pages.front_page      index.html
    cartoagent.pages.prompt_page     prompt.html
    cartoagent.pages.report_cell     the first cell of the Report notebook
    cartoagent.pages.write           writing all of them, and telling which are behind
    cartoagent.pages.markdown        the small Markdown converter (everything escaped; a fixed set of forms)
    cartoagent.pages.links           whether a local link is made, how it is written, and a link as a plain path
    cartoagent.pages.style           the shared style, top bar, copy control and foot

Files of earlier versions: guide.html (GUIDE_PAGE), a page beside each notebook and cache/status.js
(STATUS_FILE). `write.write_all` takes one away only when its first bytes show that cartoagent wrote it
(`written_by_cartoagent`); a file of the same name that someone else put there is left as it is.

The rules the pages keep:

    1. A page for the browser links to pages for the browser and to result files, never to an .ipynb file.
    2. Tracked pages and summary/sources.json hold no date of writing, no machine path and no status of this
       copy, so the same commit gives the same bytes on every computer.
    3. Whether a link to a file is made depends only on the tracking rules (`links.Links.decide`).
    4. Nothing is loaded from the internet. A page is complete with scripts turned off.

Only the Python standard library and the base of cartoagent are needed here.
"""
import json
import os
import re
from pathlib import Path

FRONT_PAGE = "index.html"
PROMPT_PAGE = "prompt.html"
REPORT_PAGE = "summary/results/report.html"
DRAFT_PAGE = "summary/results/report.draft.html"
REPORT_NOTEBOOK = "summary/notebooks/summary.ipynb"
SOURCES_FILE = "summary/sources.json"       # tracked; written by `report export`
GUIDE_PAGE = "guide.html"                   # of earlier versions: taken away by `write.write_all`
STATUS_FILE = "cache/status.js"             # of earlier versions (never tracked): taken away by `write.write_all`
PAGE_MARK = "<!-- Written by cartoagent (cartoagent runbook index "     # how every page cartoagent writes begins
STATUS_MARK = "window.RUNBOOK_STATUS"                                   # how the status file began
# The status of a claim in the words the Front page and the Report both show.
STATUS_LABEL = {"supported": "Supported", "partial": "Partial", "not-supported": "Not supported", "open": "Open"}


def written_by_cartoagent(path):
    """Whether the file at `path` is a page (or the status file) that cartoagent wrote: every page it writes
    begins with PAGE_MARK, and the status file of earlier versions began with STATUS_MARK. Only the first bytes
    are read. False for a file that is not there or cannot be read."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(200).lstrip(b"\xef\xbb\xbf \t\r\n")
    except OSError:
        return False
    return head.startswith((PAGE_MARK.encode(), STATUS_MARK.encode()))


def write_text(path, text):
    """Write `text` to `path` only when the bytes differ, through a temporary file beside it. Returns whether the
    file was written."""
    path = Path(path)
    data = text.encode("utf-8")
    try:
        if path.is_file() and path.read_bytes() == data:
            return False
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    tmp.write_bytes(data)
    tmp.replace(path)
    return True


# ---------------------------------------------------------------- summary/sources.json
#
# {"version": 1,
#  "entries": [
#    {"id": "inf_dotplot", "kind": "figure", "file": "common/05-flows-dotplots/results/infiltrate.dotplot.png",
#     "notebook": "common/05-flows-dotplots/notebooks/05-flows-dotplots.ipynb", "step": "<the key the Record holds>",
#     "command": "plot dotplot", "item": null, "made": "step", "rests_on": [], "claims": ["c_inf"]},
#    {"id": "inf_t48", "kind": "number", "file": "common/04-scores/results/infiltrate.summary.tsv", "row": 2,
#     "column": "mean_f1_cell_types", ...},
#    {"id": null, "kind": "table file", "file": "common/04-scores/results/infiltrate.summary.tsv", ...}]}
#
# One entry for each figure, flow, table and number id of the Report, and one (kind "table file", no id) for each
# table file a number reads. Every path is relative to the Runbook. No date, no cell number, no heading, no
# machine path: where a step is in its notebook now is worked out when a page is written. A number also holds
# "display", the text the Report shows for it ("0.467"; null when it could not be read), so that the Front page
# quotes the same values as the Report from a tracked file.
#
# The "row" of a number is the row of data counted from 1: the line under the header of the table is row 1 (line 2
# of the file). It is the same number the cell of the Report notebook prints ("row 64, column value"), the Report
# page prints and `cartoagent notebook made-by` prints, so a reader who follows it lands on the same row. A number
# that could not be read has row -1.

SOURCES_VERSION = 1
SOURCE_KINDS = ("figure", "flow", "table", "number", "table file")
MADE = ("step", "item", "free cell code", "no notebook")   # how the file came to be
SOURCE_KEYS = ("id", "kind", "file", "row", "column", "display", "notebook", "step", "command", "item", "made",
               "rests_on", "claims")
_ABSOLUTE = re.compile(r"^(/|~|[A-Za-z]:[\\/])")


def source_entry(kind, file, id=None, notebook=None, step=None, command=None, item=None, made=None, rests_on=(),
                 claims=(), row=None, column=None, display=None):
    """One entry of summary/sources.json.

    kind      one of SOURCE_KINDS
    file      the file shown or read, relative to the Runbook
    id        the id the Report uses for it (None for a "table file")
    row, column   for a number: the row and the column of `file` it is read from
    display   for a number: the text the Report shows for it, or None
    notebook  the notebook that made `file`, relative to the Runbook, or None
    step      the key the Record of `file` holds for its step, or None
    command   the command the step ran ("plot dotplot"), or None
    item      the name of the Display item, when the file is one
    made      one of MADE; left out, it is "item" with an item, "step" with a notebook, else "no notebook"
    rests_on  the Judgement files and Names tables found behind a table or a number (relative to the Runbook)
    claims    the ids of the claims it stands behind"""
    if made is None:
        made = "item" if item else "step" if notebook else "no notebook"
    e = {"id": id, "kind": kind, "file": Path(file).as_posix() if file is not None else None}
    if kind == "number":
        e["row"], e["column"] = row, column
        e["display"] = None if display is None else str(display)
    e.update({"notebook": Path(notebook).as_posix() if notebook else None, "step": step, "command": command,
              "item": item, "made": made, "rests_on": sorted({Path(x).as_posix() for x in rests_on}),
              "claims": list(dict.fromkeys(claims))})
    return e


def _entry_order(e):
    kind = SOURCE_KINDS.index(e["kind"]) if e.get("kind") in SOURCE_KINDS else len(SOURCE_KINDS)
    return (kind, str(e.get("id") or ""), str(e.get("file") or ""))


def sources_object(entries):
    """The whole of summary/sources.json from its entries, in a fixed order (by kind, then id, then file)."""
    return {"version": SOURCES_VERSION, "entries": sorted(entries, key=_entry_order)}


def check_sources(obj):
    """The problems of a sources object, as a list of sentences (empty when it has the shape above)."""
    if not isinstance(obj, dict) or not isinstance(obj.get("entries"), list):
        return ["the file must hold an object with a list named 'entries'"]
    out = []
    if obj.get("version") != SOURCES_VERSION:
        out.append(f"version is {obj.get('version')!r}; this cartoagent reads version {SOURCES_VERSION}")
    seen = set()
    for n, e in enumerate(obj["entries"]):
        if not isinstance(e, dict):
            out.append(f"entry {n}: not an object")
            continue
        what = f"entry {n} ({e.get('id') or e.get('file')})"
        extra = sorted(set(e) - set(SOURCE_KEYS))
        if extra:
            out.append(f"{what}: keys that are not part of the file: {', '.join(extra)}")
        if e.get("kind") not in SOURCE_KINDS:
            out.append(f"{what}: kind is {e.get('kind')!r}; it must be one of {', '.join(SOURCE_KINDS)}")
        if e.get("made") not in MADE:
            out.append(f"{what}: made is {e.get('made')!r}; it must be one of {', '.join(MADE)}")
        if (e.get("id") is None) != (e.get("kind") == "table file"):
            out.append(f"{what}: every entry has an id, except a 'table file', which has none")
        if e.get("kind") == "number" and (e.get("row") is None or not e.get("column")):
            out.append(f"{what}: a number names the row and the column it is read from")
        paths = [e.get("file"), e.get("notebook"), *(e.get("rests_on") or [])]
        for p in paths:
            if p is not None and (not isinstance(p, str) or _ABSOLUTE.match(p) or ".." in p.split("/")):
                out.append(f"{what}: {p!r} is not a path inside the Runbook, written from the Runbook folder")
        key = (e.get("kind"), e.get("id"), e.get("file") if e.get("id") is None else None)
        if key in seen:
            out.append(f"{what}: listed twice")
        seen.add(key)
    return out


def sources_text(obj):
    """The text of summary/sources.json: the same bytes for the same facts."""
    return json.dumps(sources_object(obj["entries"]), indent=1, ensure_ascii=False) + "\n"


def read_sources(root):
    """summary/sources.json of a Runbook folder, or None when the file is not there or cannot be read (it is
    written by `report export`; a Runbook without a Report has none)."""
    try:
        obj = json.loads((Path(root) / SOURCES_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return obj if isinstance(obj, dict) and isinstance(obj.get("entries"), list) else None


def table_file_id(file):
    """The id the Report page gives the table it adds for a table file that only numbers read (a "table file"
    entry, which has no id of its own): its place on that page is `item-<this id>`. `file`: relative to the
    Runbook. The Report page makes the same id from the same path (cartoagent/report/render.py)."""
    return "src-" + re.sub(r"[^A-Za-z0-9]+", "-", str(file)).strip("-").lower()


def entries_of(sources, id=None, file=None, kind=None, notebook=None):
    """The entries of a sources object (or None) that match everything given: the id, the file, the kind, the
    notebook. An id may belong to more than one kind (a figure and a number may share one)."""
    out = []
    for e in (sources or {}).get("entries") or []:
        if isinstance(e, dict) and all(want is None or e.get(key) == want for key, want in
                                       (("id", id), ("file", file), ("kind", kind), ("notebook", notebook))):
            out.append(e)
    return out
