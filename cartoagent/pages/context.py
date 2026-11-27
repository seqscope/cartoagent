"""What the pages of a Runbook read, read once: its notebooks, its prompt, the words and the numbers of its Report.

    Context(root)                    the facts every page writer uses (see the class)
    prompt_of(root, meta=None)       the prompt of a Runbook: files, label, agent, date, summary bullets
    report_round(root)               the newest round of the Report: its words and its numbers, or None
    numbers_of(root, sources=None)   {number id: its text} while the Runbook has no Report yet
    judgement_kinds(paths, names)    of which kinds a list of Judgement files is, in a few words
    replace_refs(text, on_ref)       a text with its {{num:ID}}, {{item:ID}} and {{claim:ID}} replaced
    names_tables(meta)               the Names tables runbook.yaml lists, relative to the Runbook
    datasets_of(meta)                the Datasets runbook.yaml lists: Alias, full address (or id), Samples
    draft_names(root, meta)          whether a Names table of the Runbook holds a name that nobody approved
    draft_on_record(root)            whether the Draft report was written from claims.yaml as it is now
    report_by_export(root)           whether the Report page was written by `cartoagent report export`

Everything here is read from files; nothing is run and nothing is written. A part that cannot be read is
left empty, never an error: a page shows what it has.

The words (claims, sections, figure titles, step results) and the numbers a page quotes always come from the
same export, so a page never shows new words beside old numbers:

    1. When the Report was exported, both come from its newest round: the copy of claims.yaml that
       `report export` saved with it (summary/results/report/history/round-NNN.spec.yaml) and the numbers of
       the same round (round-NNN.json). A Draft report writes no round, so while a Draft waits, and after
       claims.yaml was edited, the pages keep showing what the Report shows.
    2. Before the first Report: the words of summary/claims.yaml as written, and the numbers of
       summary/sources.json (written by every export), then of the working file of the last run of the
       Report notebook (summary/cache/summary.collected.json, never tracked), then of the last re-check of the
       claims (summary/claims.checked.json).

    3. No round on record (no Report yet, or the history folder was deleted) while a Draft report waits: the
       words of summary/claims.yaml and the numbers of summary/sources.json, when claims.yaml is still the
       file the Draft was written from (`draft_on_record`). Both are then those of the export that wrote the
       Draft, and the Front page marks every finding as a draft (`Context.draft_shown`).
    4. A Report page without its round on record while a Draft report waits that was not written from
       claims.yaml as it is now: nothing on record says what either page says, so no words and no numbers
       are shown (`Context.words_unknown`); the pages point to the Report and to the Draft.

A number found in none of them is shown as "(see the Report)"; while the file of the Report notebook does not
hold the outputs of a run, as "(not collected: the Report notebook has not been run)"; and beside a page that
`report export` did not write, as "(not collected: the Report has not been exported)" (`Context.not_found`).

Two more facts are read from tracked files, so every copy of a Runbook gives the same answer:

    - whether the file of each notebook holds the outputs of its run (`cartoagent.notebook.stored`;
      `Context.not_run`, `Context.never_run`). A notebook that was written but never run made none of the
      results, so the Front page says so, and does not show the findings as settled when the notebook is a
      required one (`Context.not_run_required`); nothing in the Report rests on a notebook that nothing reads.
    - whether the page at summary/results/report.html was written by `cartoagent report export`, from its
      Record summary/results/report.report.provenance.json (`report_by_export`). A page that another command
      put there (`cartoagent report build SPEC --out ...`) was checked against no notebook, so the pages do
      not call it the Report.
"""
import datetime as _dt
import json
import posixpath
import re
from pathlib import Path

from cartoagent.notebook import layout, parse, where
from cartoagent.pages import DRAFT_PAGE, REPORT_NOTEBOOK, REPORT_PAGE, read_sources

__all__ = ["Context", "prompt_of", "numbers_of", "report_round", "judgement_kinds", "names_tables", "datasets_of",
           "LOCAL_DATASET", "NO_ADDRESS", "draft_names",
           "draft_on_record", "report_by_export", "replace_refs", "PROMPTS_DIR", "NOT_FOUND", "NOT_COLLECTED",
           "NOT_EXPORTED",
           "REF_RE"]

PROMPTS_DIR = "prompts"
CLAIMS_FILE = "summary/claims.yaml"
CHECKED_FILE = "summary/claims.checked.json"
COLLECTED_NAME = "summary.collected.json"       # in the cache folder of summary/
PENDING_NAME = "report.pending.json"            # never tracked; same place
HISTORY_DIR = "summary/results/report/history"
DRAFT_RECORD_FILE = "summary/results/report.draft.report.provenance.json"   # tracked; written by the export
REPORT_RECORD_FILE = "summary/results/report.report.provenance.json"        # tracked; written with the Report


def _summary_cache(root):
    """The cache folder of summary/ (its real place; nothing is made)."""
    return layout.cache_dir(Path(root) / "summary", make=False)


NOT_FOUND = "(see the Report)"
NOT_COLLECTED = "(not collected: the Report notebook has not been run)"
NOT_EXPORTED = "(not collected: the Report has not been exported)"
# {{num:ID}}, {{item:ID}}, {{claim:ID}}: the same form as cartoagent.report.spec.REF_RE
REF_RE = re.compile(r"\{\{\s*(num|item|claim)\s*:\s*([A-Za-z0-9_.\-]+)\s*\}\}")


# ------------------------------------------------------------------------------------------------ small things

def _yaml(path):
    try:
        import yaml
        obj = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except Exception:                                   # noqa: BLE001  (missing or unreadable: nothing)
        return {}
    return obj if isinstance(obj, dict) else {}


def _json(path):
    try:
        obj = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return obj if isinstance(obj, dict) else {}


def _text(value):
    """A stripped, non-empty text, or None. A number is its digits; a date that YAML read as one (`date:
    2026-11-21` written without quotes) is its day, '2026-11-21'."""
    if isinstance(value, (_dt.date, _dt.datetime)):
        value = value.isoformat()[:10]
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(value)
    return value.strip() if isinstance(value, str) and value.strip() else None


def _meta(root):
    try:
        from cartoagent import runbook
        meta = runbook.load_meta(root)
    except Exception:                                   # noqa: BLE001  (an unreadable runbook.yaml: no facts)
        return {}
    return meta if isinstance(meta, dict) else {}


def _count(n, one, many=None):
    return f"{n} {one if n == 1 else (many or one + 's')}"


def names_tables(meta):
    """The Names tables runbook.yaml lists under `names:`, relative to the Runbook, in the order written."""
    out, todo = [], [(meta or {}).get("names")]
    while todo:
        v = todo.pop(0)
        if isinstance(v, dict):
            todo += list(v.values())
        elif isinstance(v, str) and v.strip() and not v.strip().startswith(("/", "~", "..")):
            n = posixpath.normpath(v.strip())
            if n not in out:
                out.append(n)
    return out


def datasets_of(meta):
    """The Datasets a Runbook examined, from `datasets:` of runbook.yaml, in the order written:

        [{"alias": the Alias, "address": the s3:// or https:// address of its Catalog, or None,
          "id": the reference when it is not an address (a CartoStore id), or None,
          "local": True when runbook.yaml names only a folder of the computer of the analysis,
          "samples": [the Samples runbook.yaml names for the Alias (`samples:`), in the order written]}]

    Only what runbook.yaml says is given: an id is never turned into an address here, and a path of a
    computer is never given (the pages hold none). An Alias with `local:` and `public:` gives its public
    copy. Empty when runbook.yaml names no Dataset or cannot be read."""
    try:
        from cartoagent import runbook
        entries, _ = runbook.dataset_entries(meta or {})
    except Exception:                                   # noqa: BLE001  (an unreadable datasets: nothing)
        return []
    out = []
    for alias, e in entries.items():
        ref = _text(e.get("ref"))
        row = {"alias": str(alias), "address": None, "id": None, "local": False,
               "samples": [str(s) for s in e["samples"]] if isinstance(e.get("samples"), dict) else []}
        if ref and runbook.is_remote_ref(ref):
            row["address"] = ref
        elif ref and not runbook.is_local_ref(ref):
            row["id"] = ref
        elif ref or _text(e.get("local")):
            row["local"] = True
        else:
            continue                                    # an Alias with no reference: nothing to say
        out.append(row)
    return out


LOCAL_DATASET = "a folder on the computer where the analysis was run (runbook.yaml names no public copy)"
NO_ADDRESS = "runbook.yaml gives this id and no address"


def judgement_kinds(paths, names=()):
    """Of which kinds a list of Judgement files is, in a few words: "2 Names tables, 8 files ending in
    .diff.tsv, 4 files ending in .verdicts.tsv". `names`: the Names tables runbook.yaml lists; a table in the
    folder `names/` of the Runbook is one too. Any other file is told by the end of its name (its last two
    parts, so that `a.verdicts.tsv` and `b.verdicts.tsv` are one kind). The Report page uses these words."""
    names = set(names)
    counts = {}
    for p in paths:
        if p in names or str(p).startswith("names/"):
            kind = None
        else:
            parts = posixpath.basename(str(p)).split(".")
            kind = "." + ".".join(parts[-2:]) if len(parts) > 2 else ("." + parts[-1] if len(parts) == 2 else "")
        counts[kind] = counts.get(kind, 0) + 1
    out = []
    if None in counts:
        out.append(_count(counts.pop(None), "Names table"))
    for kind, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        out.append(f"{_count(n, 'file')} ending in {kind}" if kind else _count(n, "file"))
    return ", ".join(out)


def draft_names(root, meta):
    """Whether a Names table of the Runbook (runbook.yaml `names:`) holds a row whose status is `draft`: a name
    the agent wrote that nobody has approved. False when there is no table or none can be read."""
    for rel in names_tables(meta):
        try:
            lines = (Path(root) / rel).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        head = [c.strip().lower() for c in lines[0].split("\t")] if lines else []
        if "status" not in head:
            continue
        at = head.index("status")
        for line in lines[1:]:
            cells = line.split("\t")
            if len(cells) > at and cells[at].strip().lower() == "draft":
                return True
    return False


# ------------------------------------------------------------------------------------------------ the prompt

def _prompt_files(root, value):
    """The prompt files a `prompt: file:` value names that are inside the Runbook, in the order written."""
    out = []
    for v in value if isinstance(value, list) else [value]:
        v = _text(v)
        if not v or v.startswith(("/", "~")):
            continue
        n = posixpath.normpath(v.replace("\\", "/"))
        if n == ".." or n.startswith("../") or n in out:
            continue
        out.append(n)
    return out


def prompt_of(root, meta=None):
    """The prompt of a Runbook, from `prompt:` of runbook.yaml, else from the Markdown files in prompts/:

        {"files": [path relative to the Runbook, in order], "label": text or None, "agent": text or None,
         "date": text or None, "summary": [bullet texts]}

    `prompt:` may be a mapping (file, label, agent, date, summary) or just the path of one file. `file` may be
    a list. Without `prompt:` the files are prompts/*.md by name, with no label and no summary."""
    root = Path(root)
    meta = _meta(root) if meta is None else meta
    value = meta.get("prompt")
    out = {"files": [], "label": None, "agent": None, "date": None, "summary": []}
    if isinstance(value, (str, list)):
        value = {"file": value}
    if isinstance(value, dict):
        out["files"] = _prompt_files(root, value.get("file", value.get("files")))
        for key in ("label", "agent", "date"):
            out[key] = _text(value.get(key))
        bullets = value.get("summary")
        bullets = bullets if isinstance(bullets, list) else [bullets]
        out["summary"] = [t for t in (_text(b) for b in bullets) if t]
    if not out["files"]:
        try:
            found = sorted(p.name for p in (root / PROMPTS_DIR).iterdir()
                           if p.is_file() and p.suffix.lower() == ".md" and not p.name.startswith("."))
        except OSError:
            found = []
        out["files"] = [f"{PROMPTS_DIR}/{n}" for n in found]
    return out


# ------------------------------------------------------------------------------------------------ the numbers

def report_round(root):
    """The newest round of the Report of a Runbook folder, or None when no Report was exported yet:

        {"round": N, "words": the copy of claims.yaml saved with that Report, "numbers": {id: text}}

    A round counts only when both of its files are there and can be read (round-NNN.json and
    round-NNN.spec.yaml), so the words and the numbers are always those of one export."""
    root = Path(root)
    try:
        snaps = sorted(((int(m.group(1)), p) for p in (root / HISTORY_DIR).iterdir()
                        if (m := re.match(r"^round-(\d+)\.json$", p.name))), reverse=True)
    except OSError:
        return None
    for n, path in snaps:
        snap = _json(path)
        words = _yaml(path.with_name(path.name[:-len(".json")] + ".spec.yaml"))
        if not isinstance(snap.get("numbers"), dict) or not words:
            continue
        numbers = {str(nid): str(v["display"]).strip() for nid, v in snap["numbers"].items()
                   if isinstance(v, dict) and _text(v.get("display"))}
        return {"round": n, "words": words, "numbers": numbers}
    return None


def _sha256(path):
    import hashlib
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def draft_on_record(root):
    """Whether the Draft report of a Runbook folder was written from summary/claims.yaml as it is now, so that
    the words of that file and the numbers of summary/sources.json are those of one export. False without a
    Draft report, and after claims.yaml was edited.

    The export stores the checksum of claims.yaml in the Draft's Record (tracked, so the answer is the same on
    every computer). The pages are written during the export, before that Record: then the working file
    summary/cache/report.pending.json, written by the same export before the Draft page, says it."""
    root = Path(root)
    draft = root / DRAFT_PAGE
    if not draft.is_file():
        return False
    now = _sha256(root / CLAIMS_FILE)
    if now is None:
        return False
    inputs = _json(root / DRAFT_RECORD_FILE).get("inputs")
    files = inputs.get("files") if isinstance(inputs, dict) else None
    for e in files if isinstance(files, list) else ():
        if isinstance(e, dict) and e.get("file") == CLAIMS_FILE and e.get("sha256") == now:
            return True
    pending = _summary_cache(root) / PENDING_NAME
    if _json(pending).get("claims_sha256") != now:
        return False
    try:        # `report check` writes the pending file too, and no page: it counts only when the Draft is newer
        return pending.stat().st_mtime_ns <= draft.stat().st_mtime_ns
    except OSError:
        return False


def _record_of_export(record):
    """Whether a Record of the Report page is one `cartoagent report export` wrote. This is the one place that
    decides it (`cartoagent runbook check` asks through `report_by_export` too). The command words are read as
    a pair next to each other: `report build` is never the export, whatever else the line holds (a Runbook
    may itself be named "build" or "export"); otherwise the Record names claims.yaml among its inputs, or its
    command line holds `report export`. (`report build SPEC` names a `spec` instead.)"""
    argv = record.get("argv")
    argv = [str(a) for a in argv] if isinstance(argv, list) else []
    pairs = list(zip(argv, argv[1:]))
    if ("report", "build") in pairs:
        return False
    inputs = record.get("inputs")
    if isinstance(inputs, dict) and "claims" in inputs:
        return True
    return ("report", "export") in pairs


def report_by_export(root):
    """Whether the page at summary/results/report.html of a Runbook folder was written by `cartoagent report
    export`: True or False, read from its Record (tracked, so the answer is the same on every computer); None
    when there is no such page, or no Record that can be read (then nothing says who wrote the page).

    The export writes the pages before its Record. While it does, the Record on the disk may still be that of
    another command; then the working file summary/cache/report.pending.json says it, which the same export
    wrote after that Record and before the Report page."""
    root = Path(root)
    page, record = root / REPORT_PAGE, root / REPORT_RECORD_FILE
    if not page.is_file():
        return None
    rec = _json(record)
    if not rec:
        return None
    if _record_of_export(rec):
        return True
    try:
        pending = (_summary_cache(root) / PENDING_NAME).stat().st_mtime_ns
        return record.stat().st_mtime_ns < pending <= page.stat().st_mtime_ns
    except OSError:
        return False


def _stored(path):
    """`stored.state` of a notebook file, or None when it cannot be read."""
    try:
        from cartoagent.notebook import stored
        return stored.state(path)
    except Exception:                                   # noqa: BLE001  (unreadable: notebook status says so)
        return None


def _without_outputs(root, notebooks):
    """The notebooks whose file is without the outputs of a run, by the one rule every check uses
    (`cartoagent.runbook.without_outputs`); none when it cannot be asked."""
    try:
        from cartoagent import runbook as rbmod
        return [rel for rel, _ in rbmod.without_outputs(root, notebooks)]
    except Exception:                                   # noqa: BLE001  (a page shows what it has)
        return []


def _required(root, notebooks):
    """{notebook: whether it is a required notebook} (`cartoagent.notebook.status.required`: something reads
    what it makes, or it is an Item notebook or the Report notebook). A notebook that cannot be judged counts
    as required."""
    try:
        from cartoagent.notebook import status
        found = status.required(root)
    except Exception:                                   # noqa: BLE001
        found = {}
    return {rel: bool(found.get(rel, True)) for rel in notebooks}


def numbers_of(root, sources=None, only_sources=False):
    """{number id: its text} for a Runbook that has no Report yet (see the module text for the order of the
    sources). With a Report, the numbers are those of `report_round`. `only_sources`: read summary/sources.json
    alone (the numbers of the newest export, for the findings of a Draft report)."""
    root = Path(root)
    sources = read_sources(root) if sources is None else sources
    out = {}
    for e in (sources or {}).get("entries") or []:
        if isinstance(e, dict) and e.get("kind") == "number" and e.get("id") and _text(e.get("display")) \
                and str(e["id"]) not in out:
            out[str(e["id"])] = str(e["display"]).strip()
    if only_sources:
        return out
    collected = _json(_summary_cache(root) / COLLECTED_NAME).get("numbers")
    for nid, n in (collected.items() if isinstance(collected, dict) else ()):
        if str(nid) not in out and isinstance(n, dict) and n.get("error") is None and _text(n.get("display")):
            out[str(nid)] = str(n["display"]).strip()
    checked = _json(root / CHECKED_FILE).get("claims")
    for c in (checked.values() if isinstance(checked, dict) else ()):
        checks = c.get("checks") if isinstance(c, dict) else None
        for entry in checks if isinstance(checks, list) else ():
            nums = entry.get("numbers") if isinstance(entry, dict) else None
            for nid, n in (nums.items() if isinstance(nums, dict) else ()):
                if str(nid) not in out and isinstance(n, dict) and _text(n.get("display")):
                    out[str(nid)] = str(n["display"]).strip()
    return out


# ------------------------------------------------------------------------------------------------ the Runbook

def _runbook_name(root, meta):
    name = meta.get("name")
    return str(name) if isinstance(name, str) and name.strip() else Path(root).resolve().name


def _first_heading(nb):
    """The text of the first Markdown heading of a notebook (any level), without its marks; None without one."""
    for cell in (nb or {}).get("cells", []) if isinstance(nb, dict) else []:
        if not isinstance(cell, dict) or cell.get("cell_type") != "markdown":
            continue
        src = cell.get("source")
        src = "".join(src) if isinstance(src, list) else str(src or "")
        for line in src.splitlines():
            m = re.match(r"^ {0,3}#{1,6}[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$", line)
            if m and m.group(1).strip():
                return re.sub(r"[`*]", "", m.group(1)).strip()
    return None


class Context:
    """The facts of one Runbook that the pages show, read once.

    root       the Runbook folder
    runbook    its name for the commands printed (default: `name:` of runbook.yaml, else the folder name)
    sources    what summary/sources.json holds (default: read from the folder; None when there is none)

    .name, .root, .meta (runbook.yaml)
    .round           the newest round of the Report, or None before the first Report (`report_round`)
    .words           the words the pages show: those saved with that round, else summary/claims.yaml as written
    .draft_shown     True when `.words` and `.numbers` are those of the Draft report (module text, 3): there
                     is no round on record, and the Draft was written from claims.yaml as it is now
    .words_unknown   True when the Report's words are not on record and a Draft waits whose words are not on
                     record either (module text, 4): `.words` and `.numbers` are then empty
    .notebooks       every notebook, relative to the Runbook, in the order of the folders
    .book(nb)        its where.Book; .unit(nb) its folder
    .title(nb)       its first heading, without marks
    .maker(file)     the notebook that makes a file of the Runbook, or None
    .needs(nb)       (datasets, [(file, maker or None)])
    .run_order()     the notebooks with every maker before the notebooks that read it; the Report notebook last
    .report_notebook the Report notebook (summary/notebooks/summary.ipynb) when there is one, else None
    .stored          {notebook: what `cartoagent.notebook.stored.state` says of its file, or None}
    .not_run         the notebooks whose file does not hold the outputs of a run, as
                     `cartoagent.runbook.without_outputs` lists them (the rule notebook status, runbook check
                     and report export use): never run, a code cell without a number, a cell that shows
                     something without its output, or a last run that did not store its outputs. A notebook
                     that was run and edited afterwards still holds its outputs and is not one of them
    .never_run       those of `.not_run` that were never run at all
    .required        {notebook: whether something reads what it makes, or it is an Item notebook or the Report
                     notebook}; the others are exploration notebooks
    .not_run_required  those of `.not_run` that are required: only they make the findings unconfirmed
    .report_by_export  `report_by_export`: False when another command wrote the page where the Report is
    .not_found       what stands in for a number that could not be collected
    .claims          the claims of `.words` that have an id
    .figures         {id: title} of the figures, flows and tables of the Report (`figures:` of the words)
    .figure_short    {id: the short name of a figure for use inside a sentence} (`figures: ID: short:`)
    .claim_titles    {id: title} of the claims
    .steps           {notebook: the `result` text of `steps:` of the words, or None}
    .numbers         {number id: the text the Report shows}, of the same export as `.words`
    .prompt          `prompt_of`
    .links           a links.Links of the Runbook (made when first asked for)"""

    def __init__(self, root, runbook=None, sources=...):
        self.root = Path(root).resolve()
        self.meta = _meta(self.root)
        self.name = str(runbook) if runbook else _runbook_name(self.root, self.meta)
        self.notebooks = [layout.rel_to_root(self.root, p) for p in layout.notebooks(self.root)] \
            if self.root.is_dir() else []
        self._books, self._decl, self._makes, self._writes = {}, {}, {}, {}
        for rel in self.notebooks:
            book = where.Book(self.root, rel)
            self._books[rel] = book
            decl = parse.declaration(book.nb) if book.nb is not None else parse.Declaration(problem="unreadable")
            self._decl[rel] = decl
            unit = book.unit or posixpath.dirname(posixpath.dirname(rel))
            self._makes[rel] = [layout.to_runbook(unit, m) for m in decl.makes if isinstance(m, str)]
            self._writes[rel] = {p for s in book.steps for p in where._written(s)}
        self.report_notebook = REPORT_NOTEBOOK if REPORT_NOTEBOOK in self.notebooks else \
            next((n for n in self.notebooks if self.unit(n) == "summary"), None)
        self.stored = {rel: _stored(self.root / rel) for rel in self.notebooks}
        self.not_run = _without_outputs(self.root, self.notebooks)
        self.never_run = [rel for rel in self.not_run if (self.stored.get(rel) or {}).get("never_run")]
        self.required = _required(self.root, self.notebooks)
        self.not_run_required = [rel for rel in self.not_run if self.required[rel]]
        self.report_by_export = report_by_export(self.root)
        self.not_found = NOT_COLLECTED if self.report_notebook in self.not_run else \
            NOT_EXPORTED if self.report_by_export is False else NOT_FOUND
        self.sources = read_sources(self.root) if sources is ... else sources
        self.round = report_round(self.root)
        self.draft_shown = self.round is None and draft_on_record(self.root)
        self.words_unknown = self.round is None and not self.draft_shown \
            and (self.root / REPORT_PAGE).is_file() and (self.root / DRAFT_PAGE).is_file()
        self.words = self.round["words"] if self.round else \
            {} if self.words_unknown else _yaml(self.root / CLAIMS_FILE)
        claims = self.words.get("claims")
        self.claims = [c for c in claims if isinstance(c, dict) and c.get("id") is not None] \
            if isinstance(claims, list) else []
        self.claim_titles = {str(c["id"]): _text(c.get("title")) for c in self.claims if _text(c.get("title"))}
        figs = self.words.get("figures")
        self.figures = {str(k): _text(v.get("title")) for k, v in figs.items()
                        if isinstance(v, dict) and _text(v.get("title"))} if isinstance(figs, dict) else {}
        self.figure_short = {str(k): _text(v.get("short")) for k, v in figs.items()
                             if isinstance(v, dict) and _text(v.get("short"))} if isinstance(figs, dict) else {}
        steps = self.words.get("steps")
        self.steps = {}
        for st in steps if isinstance(steps, list) else ():
            nb = _text(st.get("notebook")) if isinstance(st, dict) else None
            if nb:
                self.steps[posixpath.normpath(nb)] = _text(st.get("result"))
        self.numbers = dict(self.round["numbers"]) if self.round else \
            {} if self.words_unknown else numbers_of(self.root, self.sources, only_sources=self.draft_shown)
        self.prompt = prompt_of(self.root, self.meta)
        self._links = None

    # -- notebooks

    @property
    def links(self):
        if self._links is None:
            from cartoagent.pages.links import Links
            self._links = Links(self.root)
        return self._links

    def book(self, notebook):
        return self._books[notebook]

    def unit(self, notebook):
        return self._books[notebook].unit or posixpath.dirname(posixpath.dirname(notebook))

    def title(self, notebook):
        book = self._books[notebook]
        return _first_heading(book.nb) or (re.sub(r"[`*]", "", book.title).strip() if book.title else None)

    def maker(self, file):
        """The notebook that makes `file` (a path or a pattern, relative to the Runbook): the one whose run file
        names it, else the one whose makes list covers it. None when no notebook does."""
        for rel in self.notebooks:
            if file in self._writes[rel]:
                return rel
        for rel in self.notebooks:
            if any(layout.covers(m, file) for m in self._makes[rel]):
                return rel
        return None

    def needs(self, notebook):
        """The needs list of a notebook as (datasets, [(entry relative to the Runbook, maker or None)])."""
        decl, unit = self._decl[notebook], self.unit(notebook)
        files = []
        for e in decl.files:
            if isinstance(e, str) and not e.startswith("/"):
                rel = layout.to_runbook(unit, e)
                files.append((rel, self.maker(rel)))
        return list(decl.datasets), files

    def run_order(self):
        """Every notebook, makers before the notebooks that read what they make, otherwise in the order of the
        folders; the Report notebook last (it reads everything). A loop in the needs lists does not stop it:
        the notebooks of a loop keep the order of their folders."""
        rest = [n for n in self.notebooks if n != self.report_notebook]
        before = {n: {m for _, m in self.needs(n)[1] if m and m != n and m in rest} for n in rest}
        out, placed = [], set()
        while len(out) < len(rest):
            ready = next((n for n in rest if n not in placed and before[n] <= placed), None)
            if ready is None:                           # a loop: the first notebook left, by folder
                ready = next(n for n in rest if n not in placed)
            out.append(ready)
            placed.add(ready)
        return out + ([self.report_notebook] if self.report_notebook else [])


def replace_refs(text, on_ref):
    """`text` with every {{num:ID}}, {{item:ID}} and {{claim:ID}} replaced by `on_ref(kind, id)`."""
    return REF_RE.sub(lambda m: str(on_ref(m.group(1), m.group(2))), str(text))
