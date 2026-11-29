"""The shapes the Report route shares: file names, keys, finding kinds, one checker per shape, and the
signatures of the functions that the modules of this route call in each other.

A Runbook is on this route when `summary/claims.yaml` exists (`route`). The words of the Report are in that
file; the cells of the Report notebook (`summary/notebooks/summary.ipynb`) say where each number, figure and
table comes from; a Clean run of the notebook writes down what it found (the collected file), and the export
hands that to today's renderer. Nothing here reads a notebook or writes a page.

Files, all under `<runbook>/summary/` (`files(root)` gives their paths):

    claims.yaml                      the words: CLAIMS_KEYS, checked by `claims_problems`
    claims.checked.json              the record of re-checks: `checked_problems`
    cache/summary.collected.json     (cache is the link to <runbook>/cache/summary; `files(root)` gives the real place)
                                     what the cells of the Report notebook found: `collected_problems`
    cache/report.pending.json        the findings of the last export and their keys: `pending_problems`
    results/report.html              the Report
    results/report.draft.html        the Draft report
    results/report.report.provenance.json    the export's Record of the Report
    results/report.draft.report.provenance.json    the export's Record of the Draft report; removed with it
    results/report/history/          the round snapshots

Every path stored in these files is relative to the Runbook folder, with `/`.

claims.yaml (same key names as report.yaml wherever the meaning is the same; no path and no number source):

    title: "..."            # also: subtitle, round, date
    lead: |                 # report.yaml's `summary:`
      ... {{num:inf_t48}} ...
    context: {Dataset: "...", Layers: "..."}
    claims:
      - id: c_inf
        title: "..."
        status: supported   # supported | partial | not-supported | open
        statement: "... {{num:inf_t48}} ... {{item:inf_dot}}"
        evidence: [{item: inf_dot, note: "..."}, {number: inf_t48_prog}]
        interpretation: "..."
        caveats: ["..."]
        next: ["..."]
    sections: [{title: "...", text: "..."}]
    questions: [{text: "...", claim: c_names}]
    figures:                # words about figures, tables and flows, by the id the cell gives
      glom_dot: {title: "...", caption: "...", group: "Glomeruli"}
      # optional `short:` is how a sentence names the figure ("the glomeruli dot plot"); {{item:glom_dot}} in
      # a claim is then shown as those words, linked to the figure, instead of the whole title
    steps:                  # one entry per notebook, for the Front page and the first cell of the Report notebook
      - notebook: common/04-scores/notebooks/04-scores.ipynb
        result: "Infiltrate: mean marker F1 {{num:inf_t48}} for t12-f48."    # optional

The collected file:

    {"format": "cartoagent report collected", "format_version": 1,
     "notebook": "summary/notebooks/summary.ipynb",
     "code_sha256": "...",              # cartoagent.notebook.hashing.code_sha256 of the notebook that wrote it
     "clean": true,                     # whether a Clean run wrote it; false: cells run by hand in an open
                                        # session, which may hold only a part (`report recheck` refuses it)
     "run_date": "2026-11-20T10:00:03", # when the session that wrote it made its first entry
     "claims_sha256": "...",            # of claims.yaml as nb.claim / nb.lead read it; null when neither ran
     "numbers": {"inf_t48": NUMBER},    # in the order of their cells
     "figures": [FIGURE],               # figures, flows and tables shown in full, in the order of their cells
     "judgements": [JUDGEMENT],
     "claims": ["c_inf"],               # the ids nb.claim showed, in the order of their cells
     "lead": true,                      # whether nb.lead ran
     "warnings": ["..."],               # what the checks inside the cells said (today's warning texts)
     "errors": ["..."]}                 # cells that failed while "collect what can be collected" was on

    NUMBER     {"id", "label", "note", "value", "display", "error",          # as spec.resolve_numbers gives
                "source": {"tsv", "row_index", "col"} or null,               # null when the number is missing
                "tsv", "row", "col", "format", "unit"}                       # as the cell gave them
               A number whose table, column or row is missing has "error" (one line), "display": "MISSING"
               and "value": null.
    FIGURE     {"id", "kind": "image" | "sankey" | "table",
                "path",            # the image; for a flow its JSON; for a table the table
                "image",           # a flow's image, else null
                "item",            # the name of the Display item, else null
                "copy",            # the name of the small copy the export writes into summary/, else null
                "columns", "max_rows",          # a table
                "record",          # the Record of the step that wrote the file, null when there is none
                "caption",         # the text of the file's .caption.md, null when there is none
                "display_item": {"name", "status"} or null,
                "notebook"}        # the notebook its Record names as the maker, null when not known
               Only id, kind and path are required. A part with an id already there takes its place.
               The cells do not say whether a file was made by Free cell code: a cell sees only that no Record
               was found. The export asks `cartoagent.notebook.status.made_from` (kind 'free-cell-code').
    JUDGEMENT  {"path", "sha256", "record" (or null), "claims": [ids] or null (all claims)}

A finding (`finding_problems`), and what `changes.pending` returns (`findings_problems`):

    {"kind": one of KINDS, "what": the id or path it is about, "was": text or null, "now": text or null,
     "message": one plain line}
    {"claims": {"c_inf": [finding, ...], "lead": [...]}, "report": [finding, ...]}

`claims` has an entry for every claim of claims.yaml and for LEAD_ID (the lead text, sections and questions,
checked like a claim with no status); an empty list means nothing pending. `report` holds the findings that
belong to no claim. NOT_CLEARABLE names the kinds a re-check cannot clear.

The pending file:

    {"format": "cartoagent report pending", "format_version": 1, "date": "...",
     "claims_sha256": "...", "collected_sha256": "...",      # the two files the findings were judged on
     "claims": {"c_inf": {"findings": [finding], "key": "..."}}, "report": [finding]}

`key` is `pending_key(findings, claims_sha256, collected_sha256)`. A re-check of a claim is stored only when
the key worked out again is the key in this file.

claims.checked.json (written only by `cartoagent report recheck`):

    {"format": "cartoagent claim checks", "format_version": 1,
     "claims": {"c_inf": {"checks": [
       {"date": "2026-11-20T10:02:11", "by": "agent", "note": "...",
        "status": "supported", "wording_sha256": "...",
        "numbers": {"inf_t48": {"display": "0.398", "value": 0.3981, "tsv": "common/04-scores/results/x.tsv",
                                "row": {"layer": "t12-f48"}, "col": "mean_f1_cell_types"}},
        "figures": {"inf_dot": {"path": "common/07/results/x.png", "data_sha256": "...", "image_sha256": "..."}},
        "judgements": [{"path": "names/x.tsv", "sha256": "...", "record": "names/x.provenance.json",
                        "basis": [{"path": "common/02/results/x.json", "sha256": "..."}]}],
        "cleared": [{"kind": "number-changed", "what": "inf_t48", "was": "0.412", "now": "0.398"}],
        "pending_key": "...",
        "tool": "cartoagent 0.x (commit)"}]}},
     "removed": [{"id": "c_old", "date": "...", "by": "agent", "note": "..."}]}

Entries are kept oldest first. `by` is one of BY. A re-check recorded by the user is stored and shown on the
page ("checked by the user" with the note) but does not clear the Draft: findings are worked out against the
newest entry whose `by` is in CLEARS_DRAFT (`last_check(checked, claim_id)`), and the page shows the newest
entry of any `by` (`last_check(checked, claim_id, clearing=False)`). The same holds for `removed`: the finding
`claim-removed` is cleared only by an entry whose `by` is in CLEARS_DRAFT (`removed_ids(checked)`). An entry
recorded by the user clears nothing, so its `cleared` list is stored empty.

Signatures (the modules are built side by side; these are fixed here and imported, not re-decided):

    cartoagent.report.claims
        load(path, problems=None) -> dict
            claims.yaml as a dict with every key of CLAIMS_KEYS (missing ones None, or an empty dict or list):
            claims with id, title, status (one of STATUSES; today's accepted spellings are brought to these),
            statement, evidence (list of dicts), interpretation, caveats and next (lists of text); questions as
            dicts {id, text, claim}; figures as {id: {title, caption, group}}. Problems of the file go to
            `problems` (a spec.Problems) or, when None, raise UserFixableError.
        quoted(claims, claim_id) -> {"numbers": [ids], "figures": [ids], "claims": [ids]}
            what a claim quotes: every {{num:}}, {{item:}} and {{claim:}} in its statement, interpretation,
            caveats, next and evidence notes, plus its evidence entries; `claim_id` LEAD_ID gives the same for
            the lead text, sections and questions. Each id once, in the order met.
        load_checked(root) -> dict
            claims.checked.json, or `empty_checked()` when there is none.
        record_check(root, claim, note, by, now, state, cleared, key) -> the entry written
            adds one entry for the claim `claim` (an id) to claims.checked.json. `state` is {"status",
            "wording_sha256", "numbers", "figures", "judgements"} as in the shape above; `cleared` a list of
            findings without their message; `key` the pending key; `now` the date as text.
        record_removed(root, claim, note, by, now) -> the entry written
    cartoagent.report.spec (each returns a list of warning texts, today's wording; check_spec calls them too)
        check_typed_percentages(where, text) -> [text]
            `where` is the start of the warning, e.g. "claim c_inf.statement", "summary", "question q1".
        check_draft_names(item_id, title, caption, records) -> [text]
            `records`: the Record files of the image; warns when one says draft names were used and neither
            title nor caption says "draft names".
        check_display_item(base, item_id, image, shown=None, items=None) -> [text]
            `base` the Runbook folder, `image` the image file, `shown` the path as the warning prints it
            (default: relative to `base`), `items` the list `cartoagent.items.list_items(base)` gave.
    cartoagent.report.changes
        pending(root, collected, claims, checks, status) -> {"claims": {...}, "report": [...]}
            `collected` the collected file as a dict, `claims` what claims.load gave, `checks` what
            claims.load_checked gave, `status` what cartoagent.notebook.status.judge(root) gave.
    cartoagent.report.collect
        to_spec(root) -> (spec, numbers, problems)
            today's spec.Spec, the resolved numbers (the dict render.render takes) and a spec.Problems, from
            the collected file and claims.yaml.
    cartoagent.report.export
        run(root, out=None, strict=False, cdn=True, max_px=2000, max_image_mb=2.5, warn_mb=None,
            build_cmd=None, version=None, git_commit=None, write_page=True) -> dict
            steps 2 to 5 of the export; the dict has html, draft, pending, round, size_mb, warnings.
            `write_page=False` is `report check` on this route (no page, no snapshot, no copies).
    cartoagent.report.convert
        run(spec_path, root, figures=None, dry_run=False) -> dict
            `figures`: {name of a copy in summary/: the image it was copied from}, default read from the
            stand-in notebook's FIGURES list.
"""

import hashlib
import json
from pathlib import Path

from cartoagent.notebook import layout
from cartoagent.report.spec import ID_RE, STATUSES, normalize_status

SUMMARY_DIR = "summary"
CLAIMS_FILE = "claims.yaml"
CHECKED_FILE = "claims.checked.json"
OLD_SPEC_FILE = "report.yaml"
NOTEBOOK_FILE = "notebooks/summary.ipynb"
COLLECTED_NAME = "summary.collected.json"      # in the cache folder of summary/
PENDING_NAME = "report.pending.json"
EMBEDDED_DIR = "embedded"
COLLECTED_FILE = "cache/" + COLLECTED_NAME     # as the cells and messages name it, from summary/
PENDING_FILE = "cache/" + PENDING_NAME
REPORT_HTML = "results/report.html"
DRAFT_HTML = "results/report.draft.html"
RECORD_FILE = "results/report.report.provenance.json"
DRAFT_RECORD_FILE = "results/report.draft.report.provenance.json"
HISTORY_DIR = "results/report/history"
SOURCES_FILE = "sources.json"                 # tracked: what made each figure, flow, table and number of the Report
                                              # (its shape is in cartoagent.pages; `report export` writes it)

COLLECTED_FORMAT, COLLECTED_VERSION = "cartoagent report collected", 1
PENDING_FORMAT, PENDING_VERSION = "cartoagent report pending", 1
CHECKED_FORMAT, CHECKED_VERSION = "cartoagent claim checks", 1

ENV_COLLECT = "CARTOAGENT_REPORT_COLLECT"     # "1": a cell that cannot read its number notes it as missing and goes on

LEAD_ID = "lead"                              # the entry for the lead text, sections and questions
CLAIMS_KEYS = ("title", "subtitle", "round", "date", "lead", "context", "claims", "sections", "questions",
               "figures", "steps")
STEP_KEYS = ("notebook", "result")
CLAIM_KEYS = ("id", "title", "status", "statement", "evidence", "interpretation", "caveats", "next")
EVIDENCE_KEYS = ("item", "number", "text", "note")
FIGURE_WORD_KEYS = ("title", "short", "caption", "group", "wide")
OLD_SPEC_ONLY = ("numbers", "items", "commands", "provenance", "base", "summary")   # keys of report.yaml only

FIGURE_KINDS = ("image", "sankey", "table")
NUMBER_KEYS = ("id", "label", "note", "value", "display", "error", "source", "tsv", "row", "col", "format", "unit")
FIGURE_KEYS = ("id", "kind", "path", "image", "item", "copy", "columns", "max_rows", "record", "caption",
               "display_item", "notebook")
JUDGEMENT_KEYS = ("path", "sha256", "record", "claims")
COLLECTED_KEYS = ("format", "format_version", "notebook", "code_sha256", "clean", "run_date", "claims_sha256",
                  "numbers", "figures", "judgements", "claims", "lead", "warnings", "errors")

KINDS = ("number-changed", "number-gone", "number-source-changed", "quotes-changed",       # 1 a quoted number
         "figure-data-changed",                                                           # 2 a figure's data
         "judgement-older", "judgement-changed",                                          # 3 a Judgement
         "status-by-hand", "never-checked", "claim-removed",                              # 4 a status
         "not-clean")                                                                     # 5 the notebooks
NOT_CLEARABLE = ("not-clean", "number-gone")
FINDING_KEYS = ("kind", "what", "was", "now", "message")
CLEARED_KEYS = ("kind", "what", "was", "now")

BY = ("agent", "user")
CLEARS_DRAFT = ("agent",)                     # whose re-check takes the Draft mark off a claim
# `runbook`: the name of the Runbook the re-check was recorded in (entries written before it was kept have none)
CHECK_OPTIONAL_KEYS = ("runbook",)
CHECK_KEYS = ("date", "by", "note", "status", "wording_sha256", "numbers", "figures", "judgements", "cleared",
              "pending_key", "tool")
STATE_KEYS = ("status", "wording_sha256", "numbers", "figures", "judgements")
CHECKED_NUMBER_KEYS = ("display", "value", "tsv", "row", "col")
CHECKED_FIGURE_KEYS = ("path", "data_sha256", "image_sha256")


# ------------------------------------------------------------------------------------------------ files and route

def files(root):
    """The paths of this route's files in the Runbook `root`, by short name."""
    s = Path(root) / SUMMARY_DIR
    cache = layout.cache_dir(s, make=False)       # the real place of summary/cache; nothing is made here
    return {"summary": s, "cache": cache, "embedded": cache / EMBEDDED_DIR, "claims": s / CLAIMS_FILE, "checked": s / CHECKED_FILE, "old_spec": s / OLD_SPEC_FILE,
            "notebook": s / NOTEBOOK_FILE, "collected": cache / COLLECTED_NAME, "pending": cache / PENDING_NAME,
            "html": s / REPORT_HTML, "draft": s / DRAFT_HTML, "record": s / RECORD_FILE,
            "draft_record": s / DRAFT_RECORD_FILE, "history": s / HISTORY_DIR, "sources": s / SOURCES_FILE}


def route(root):
    """Which way the Runbook's page is made: "report" (summary/claims.yaml is there: `report export`), "spec"
    (only summary/report.yaml: `report build`), or None (neither)."""
    f = files(root)
    if f["claims"].is_file():
        return "report"
    return "spec" if f["old_spec"].is_file() else None


# ------------------------------------------------------------------------------------------------ small shared code

def empty_checked():
    return {"format": CHECKED_FORMAT, "format_version": CHECKED_VERSION, "claims": {}, "removed": []}


def last_check(checked, claim_id, clearing=True):
    """The newest entry of a claim in claims.checked.json, or None. With `clearing` (what findings are worked
    out against) only entries whose `by` is in CLEARS_DRAFT count; without it (what the page shows) any."""
    entries = ((checked or {}).get("claims") or {}).get(claim_id, {}).get("checks") or []
    for e in reversed(entries):
        if not clearing or e.get("by") in CLEARS_DRAFT:
            return e
    return None


def removed_ids(checked, clearing=True):
    """The ids of the claims noted in claims.checked.json as taken out on purpose. With `clearing` (what the
    finding `claim-removed` is worked out against) only entries whose `by` is in CLEARS_DRAFT count; without it
    (what the page shows) any. Each id once, in the order noted."""
    out = []
    for e in (checked or {}).get("removed") or []:
        if isinstance(e, dict) and e.get("id") not in out and (not clearing or e.get("by") in CLEARS_DRAFT):
            out.append(e.get("id"))
    return out


def _canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def wording_sha256(claim):
    """The hash of a claim's words as claims.load gives them (every key of CLAIM_KEYS but the status)."""
    words = {k: claim.get(k) for k in CLAIM_KEYS if k != "status" and claim.get(k) not in (None, "", [])}
    return hashlib.sha256(_canonical(words).encode("utf-8")).hexdigest()


def pending_key(findings, claims_sha256, collected_sha256):
    """The short key of one claim's findings: it changes when the findings, claims.yaml or the collected file
    change. The order of the findings does not matter."""
    rows = sorted(_canonical({k: f.get(k) for k in CLEARED_KEYS}) for f in findings or [])
    text = _canonical([rows, claims_sha256, collected_sha256])
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def cleared(finding):
    """A finding as stored under `cleared` of a check entry (no message)."""
    return {k: finding.get(k) for k in CLEARED_KEYS}


# ------------------------------------------------------------------------------------------------ checkers

def _is_text(x):
    return isinstance(x, str)


def _is_sha(x):
    return isinstance(x, str) and len(x) == 64 and all(c in "0123456789abcdef" for c in x)


def _text_or_none(x):
    return x is None or isinstance(x, str)


def _id_problem(where, x):
    if x is None:
        return [f"{where}: no id"]
    if not isinstance(x, str) or not ID_RE.match(x):
        return [f"{where}: id {x!r} must match [A-Za-z0-9_.-]+"]
    return []


def _rel_problem(where, x):
    if not isinstance(x, str) or not x:
        return [f"{where}: not a path"]
    if x.startswith("/") or "\\" in x or (len(x) > 1 and x[1] == ":"):
        return [f"{where}: {x!r} must be relative to the Runbook folder, with /"]
    return []


def claims_problems(obj):
    """What is wrong with the content of a claims.yaml (as read from the file), as a list of plain lines;
    empty when it has the shape above. It does not know the cells: an id used and not defined by a cell is
    found by nb.claim and nb.lead."""
    if not isinstance(obj, dict):
        return ["claims.yaml must be a mapping"]
    out = []
    for k in obj:
        if k in OLD_SPEC_ONLY:
            out.append(f"key '{k}' belongs to report.yaml, not to claims.yaml"
                       + (" (the lead text is `lead:`)" if k == "summary" else
                          " (the cells of the Report notebook say where numbers and figures come from)"))
        elif k not in CLAIMS_KEYS:
            out.append(f"unknown key '{k}'; known: {', '.join(CLAIMS_KEYS)}")
    if obj.get("round") is not None and (not isinstance(obj["round"], int) or isinstance(obj["round"], bool)):
        out.append(f"round must be a whole number, got {obj['round']!r}")
    if obj.get("lead") is not None and not _is_text(obj["lead"]):
        out.append("lead must be text")
    if obj.get("context") is not None and not isinstance(obj["context"], dict):
        out.append("context must be a mapping of label: value")
    claims = obj.get("claims")
    if claims is not None and not isinstance(claims, list):
        out.append("claims must be a list")
        claims = []
    seen = set()
    for i, c in enumerate(claims or []):
        if not isinstance(c, dict):
            out.append(f"claims[{i}] must be a mapping")
            continue
        where = f"claim {c['id']}" if isinstance(c.get("id"), str) else f"claims[{i}]"
        out += _id_problem(where, c.get("id"))
        if c.get("id") == LEAD_ID:
            out.append(f"{where}: the id '{LEAD_ID}' is kept for the lead text")
        if isinstance(c.get("id"), str):
            if c["id"] in seen:
                out.append(f"{where}: id used twice")
            seen.add(c["id"])
        for k in c:
            if k not in CLAIM_KEYS:
                out.append(f"{where}: unknown key '{k}'")
        if not c.get("title"):
            out.append(f"{where}: no title")
        if c.get("status") is None:
            out.append(f"{where}: no status (one of {', '.join(STATUSES)})")
        elif normalize_status(c["status"]) is None:
            out.append(f"{where}: status {c['status']!r} is not one of {', '.join(STATUSES)}")
        ev = c.get("evidence")
        if ev is not None and not isinstance(ev, list):
            out.append(f"{where}: evidence must be a list")
            ev = []
        for j, e in enumerate(ev or []):
            if isinstance(e, str):
                continue
            if not isinstance(e, dict) or not ({"item", "number", "text"} & set(e)):
                out.append(f"{where}: evidence[{j}] needs one of item, number, text")
                continue
            if "path" in e:
                out.append(f"{where}: evidence[{j}] names a file; in claims.yaml a file is cited by the id its "
                           "cell gives (nb.data_table, nb.judgement, nb.figure)")
            for k in e:
                if k not in EVIDENCE_KEYS and k != "path":
                    out.append(f"{where}: evidence[{j}]: unknown key '{k}'")
        for k in ("caveats", "next"):
            if c.get(k) is not None and not isinstance(c[k], (list, str)):
                out.append(f"{where}: {k} must be a list of text")
    for i, s in enumerate(obj.get("sections") or [] if isinstance(obj.get("sections"), (list, type(None))) else []):
        if not isinstance(s, dict) or not s.get("title"):
            out.append(f"sections[{i}] needs a title (and text)")
    if obj.get("sections") is not None and not isinstance(obj["sections"], list):
        out.append("sections must be a list")
    qs = obj.get("questions")
    if qs is not None and not isinstance(qs, list):
        out.append("questions must be a list")
        qs = []
    for i, q in enumerate(qs or []):
        if isinstance(q, str) and q:
            continue
        if not isinstance(q, dict) or not q.get("text"):
            out.append(f"questions[{i}] needs text")
        elif q.get("claim") is not None and str(q["claim"]) not in seen:
            out.append(f"questions[{i}]: claim '{q['claim']}' is not in claims")
    steps = obj.get("steps")
    if steps is not None and not isinstance(steps, list):
        out.append("steps must be a list of {notebook, result}")
        steps = []
    for i, st in enumerate(steps or []):
        if not isinstance(st, dict) or not st.get("notebook"):
            out.append(f"steps[{i}] needs a notebook (its path from the Runbook folder)")
            continue
        out += _rel_problem(f"steps[{i}].notebook", st["notebook"])
        if isinstance(st["notebook"], str) and not st["notebook"].endswith(".ipynb"):
            out.append(f"steps[{i}].notebook: {st['notebook']!r} is not a notebook file (.ipynb)")
        if st.get("result") is not None and not _is_text(st["result"]):
            out.append(f"steps[{i}].result must be text")
        for k in st:
            if k not in STEP_KEYS:
                out.append(f"steps[{i}]: unknown key '{k}'")
    figs = obj.get("figures")
    if figs is not None and not isinstance(figs, dict):
        out.append("figures must be a mapping id: {title, caption, group}")
        figs = {}
    for fid, words in (figs or {}).items():
        out += _id_problem(f"figures {fid}", fid)
        if words is not None and not isinstance(words, dict):
            out.append(f"figures {fid}: must be a mapping (title, short, caption, group)")
            continue
        for k in words or {}:
            if k not in FIGURE_WORD_KEYS:
                out.append(f"figures {fid}: unknown key '{k}'"
                           + (" (the cell of the figure names its file)" if k in ("path", "png", "pdf", "spec",
                                                                                  "kind") else ""))
    return out


def finding_problems(obj, where="finding", keys=FINDING_KEYS):
    """What is wrong with one finding."""
    if not isinstance(obj, dict):
        return [f"{where}: must be a mapping"]
    out = [f"{where}: no '{k}'" for k in keys if k not in obj]
    out += [f"{where}: unknown key '{k}'" for k in obj if k not in keys]
    if "kind" in obj and obj["kind"] not in KINDS:
        out.append(f"{where}: unknown kind {obj['kind']!r}; known: {', '.join(KINDS)}")
    if "what" in obj and (not _is_text(obj["what"]) or not obj["what"]):
        out.append(f"{where}: 'what' must be text")
    for k in ("was", "now"):
        if k in obj and not _text_or_none(obj[k]):
            out.append(f"{where}: '{k}' must be text or null")
    if "message" in keys and "message" in obj and (not _is_text(obj["message"]) or not obj["message"]):
        out.append(f"{where}: 'message' must be one line of text")
    return out


def _finding_list(value, where, keys=FINDING_KEYS):
    if not isinstance(value, list):
        return [f"{where}: must be a list"]
    out = []
    for i, f in enumerate(value):
        out += finding_problems(f, f"{where}[{i}]", keys)
    return out


def findings_problems(obj):
    """What is wrong with the result of changes.pending."""
    if not isinstance(obj, dict):
        return ["the findings must be a mapping with 'claims' and 'report'"]
    out = [f"no '{k}'" for k in ("claims", "report") if k not in obj]
    out += [f"unknown key '{k}'" for k in obj if k not in ("claims", "report")]
    if "claims" in obj:
        if not isinstance(obj["claims"], dict):
            out.append("claims: must be a mapping id: list of findings")
        else:
            for cid, fs in obj["claims"].items():
                out += _finding_list(fs, f"claims.{cid}")
    if "report" in obj:
        out += _finding_list(obj["report"], "report")
    return out


def pending_problems(obj):
    """What is wrong with the content of report.pending.json."""
    if not isinstance(obj, dict):
        return ["the pending file must be a mapping"]
    keys = ("format", "format_version", "date", "claims_sha256", "collected_sha256", "claims", "report")
    out = [f"no '{k}'" for k in keys if k not in obj]
    out += [f"unknown key '{k}'" for k in obj if k not in keys]
    if obj.get("format", PENDING_FORMAT) != PENDING_FORMAT:
        out.append(f"format is {obj.get('format')!r}, not {PENDING_FORMAT!r}")
    if "format_version" in obj and obj["format_version"] != PENDING_VERSION:
        out.append(f"format_version is {obj['format_version']!r}, not {PENDING_VERSION}")
    if "date" in obj and not _is_text(obj["date"]):
        out.append("date: must be text")
    for k in ("claims_sha256", "collected_sha256"):
        if k in obj and not _is_sha(obj[k]):
            out.append(f"{k}: not a sha256")
    if "claims" in obj:
        if not isinstance(obj["claims"], dict):
            out.append("claims: must be a mapping id: {findings, key}")
        else:
            for cid, c in obj["claims"].items():
                if not isinstance(c, dict) or set(c) != {"findings", "key"}:
                    out.append(f"claims.{cid}: must have 'findings' and 'key' and nothing else")
                    continue
                out += _finding_list(c["findings"], f"claims.{cid}.findings")
                if not _is_text(c["key"]) or not c["key"]:
                    out.append(f"claims.{cid}.key: must be text")
    if "report" in obj:
        out += _finding_list(obj["report"], "report")
    return out


def _number_problems(nid, n):
    where = f"numbers.{nid}"
    if not isinstance(n, dict):
        return [f"{where}: must be a mapping"]
    out = [f"{where}: no '{k}'" for k in ("id", "label", "value", "display", "error", "source", "tsv", "col")
           if k not in n]
    out += [f"{where}: unknown key '{k}'" for k in n if k not in NUMBER_KEYS]
    if "id" in n and n["id"] != nid:
        out.append(f"{where}: its id is {n['id']!r}")
    out += _id_problem(where, nid)
    if "tsv" in n:
        out += _rel_problem(f"{where}.tsv", n["tsv"])
    if "display" in n and not _is_text(n["display"]):
        out.append(f"{where}: 'display' must be text")
    if "error" in n and not _text_or_none(n["error"]):
        out.append(f"{where}: 'error' must be text or null")
    src = n.get("source")
    if n.get("error") is None and "source" in n and "error" in n:
        if not isinstance(src, dict) or set(src) != {"tsv", "row_index", "col"} or \
                not isinstance(src.get("row_index"), int) or isinstance(src.get("row_index"), bool):
            out.append(f"{where}: 'source' must be {{tsv, row_index, col}}")
    elif n.get("error") is not None:
        if src is not None:
            out.append(f"{where}: a missing number has no 'source'")
        if n.get("display") != "MISSING":
            out.append(f"{where}: a missing number is displayed as MISSING")
    if n.get("row") is not None and not isinstance(n["row"], (dict, int)):
        out.append(f"{where}: 'row' must be a mapping column: value, a row number or null")
    return out


def _figure_problems(i, f):
    where = f"figures[{i}]"
    if not isinstance(f, dict):
        return [f"{where}: must be a mapping"]
    if isinstance(f.get("id"), str):
        where = f"figures {f['id']}"
    out = _id_problem(where, f.get("id"))
    out += [f"{where}: unknown key '{k}'" for k in f if k not in FIGURE_KEYS]
    if f.get("kind") not in FIGURE_KINDS:
        out.append(f"{where}: kind {f.get('kind')!r} is not one of {', '.join(FIGURE_KINDS)}")
    out += _rel_problem(f"{where}.path", f.get("path"))
    for k in ("image", "record", "notebook"):
        if f.get(k) is not None:
            out += _rel_problem(f"{where}.{k}", f[k])
    for k in ("item", "copy", "caption"):
        if not _text_or_none(f.get(k)):
            out.append(f"{where}: '{k}' must be text or null")
    if f.get("copy") and ("/" in f["copy"] or "\\" in f["copy"]):
        out.append(f"{where}: 'copy' is a file name, not a path")
    if f.get("columns") is not None and not (isinstance(f["columns"], list) and all(map(_is_text, f["columns"]))):
        out.append(f"{where}: 'columns' must be a list of column names")
    if f.get("max_rows") is not None and (not isinstance(f["max_rows"], int) or isinstance(f["max_rows"], bool)):
        out.append(f"{where}: 'max_rows' must be a whole number")
    d = f.get("display_item")
    if d is not None and not (isinstance(d, dict) and _is_text(d.get("name")) and _is_text(d.get("status"))):
        out.append(f"{where}: 'display_item' must be {{name, status}} or null")
    return out


def collected_problems(obj):
    """What is wrong with the content of summary.collected.json."""
    if not isinstance(obj, dict):
        return ["the collected file must be a mapping"]
    out = [f"no '{k}'" for k in COLLECTED_KEYS if k not in obj]
    out += [f"unknown key '{k}'" for k in obj if k not in COLLECTED_KEYS]
    if obj.get("format", COLLECTED_FORMAT) != COLLECTED_FORMAT:
        out.append(f"format is {obj.get('format')!r}, not {COLLECTED_FORMAT!r}")
    if "format_version" in obj and obj["format_version"] != COLLECTED_VERSION:
        out.append(f"format_version is {obj['format_version']!r}, not {COLLECTED_VERSION}")
    if "notebook" in obj:
        out += _rel_problem("notebook", obj["notebook"])
    if "code_sha256" in obj and not _is_sha(obj["code_sha256"]):
        out.append("code_sha256: not a sha256")
    if "clean" in obj and not isinstance(obj["clean"], bool):
        out.append("clean: must be true or false")
    if "run_date" in obj and not _is_text(obj["run_date"]):
        out.append("run_date: must be text")
    if obj.get("claims_sha256") is not None and not _is_sha(obj["claims_sha256"]):
        out.append("claims_sha256: not a sha256 (or null)")
    if "numbers" in obj:
        if not isinstance(obj["numbers"], dict):
            out.append("numbers: must be a mapping id: number")
        else:
            for nid, n in obj["numbers"].items():
                out += _number_problems(nid, n)
    if "figures" in obj:
        if not isinstance(obj["figures"], list):
            out.append("figures: must be a list")
        else:
            ids = [f.get("id") for f in obj["figures"] if isinstance(f, dict)]
            out += [f"figures {i}: id used twice" for i in sorted({i for i in ids if ids.count(i) > 1}, key=str)]
            for i, f in enumerate(obj["figures"]):
                out += _figure_problems(i, f)
    if "judgements" in obj:
        if not isinstance(obj["judgements"], list):
            out.append("judgements: must be a list")
        else:
            for i, j in enumerate(obj["judgements"]):
                where = f"judgements[{i}]"
                if not isinstance(j, dict):
                    out.append(f"{where}: must be a mapping")
                    continue
                out += [f"{where}: no '{k}'" for k in JUDGEMENT_KEYS if k not in j]
                out += [f"{where}: unknown key '{k}'" for k in j if k not in JUDGEMENT_KEYS]
                out += _rel_problem(f"{where}.path", j.get("path"))
                if "sha256" in j and not _is_sha(j["sha256"]):
                    out.append(f"{where}.sha256: not a sha256")
                if j.get("record") is not None:
                    out += _rel_problem(f"{where}.record", j["record"])
                if j.get("claims") is not None and not (isinstance(j["claims"], list)
                                                        and all(map(_is_text, j["claims"]))):
                    out.append(f"{where}.claims: must be a list of claim ids or null")
    if "claims" in obj and not (isinstance(obj["claims"], list) and all(map(_is_text, obj["claims"]))):
        out.append("claims: must be a list of claim ids")
    if "lead" in obj and not isinstance(obj["lead"], bool):
        out.append("lead: must be true or false")
    for k in ("warnings", "errors"):
        if k in obj and not (isinstance(obj[k], list) and all(map(_is_text, obj[k]))):
            out.append(f"{k}: must be a list of text")
    return out


def state_problems(obj, where="state"):
    """What is wrong with the state of a claim at a check: the part of a check entry that
    claims.record_check is given (STATE_KEYS)."""
    if not isinstance(obj, dict):
        return [f"{where}: must be a mapping"]
    out = [f"{where}: no '{k}'" for k in STATE_KEYS if k not in obj]
    if "status" in obj and obj["status"] is not None and obj["status"] not in STATUSES:
        out.append(f"{where}: status {obj['status']!r} is not one of {', '.join(STATUSES)}")
    if "wording_sha256" in obj and not _is_sha(obj["wording_sha256"]):
        out.append(f"{where}.wording_sha256: not a sha256")
    nums = obj.get("numbers", {})
    if not isinstance(nums, dict):
        out.append(f"{where}.numbers: must be a mapping id: number")
        nums = {}
    for nid, n in nums.items():
        w = f"{where}.numbers.{nid}"
        if not isinstance(n, dict):
            out.append(f"{w}: must be a mapping")
            continue
        out += [f"{w}: no '{k}'" for k in CHECKED_NUMBER_KEYS if k not in n]
        out += [f"{w}: unknown key '{k}'" for k in n if k not in CHECKED_NUMBER_KEYS]
        if "display" in n and not _is_text(n["display"]):
            out.append(f"{w}: 'display' must be text")
        if "tsv" in n:
            out += _rel_problem(f"{w}.tsv", n["tsv"])
    figs = obj.get("figures", {})
    if not isinstance(figs, dict):
        out.append(f"{where}.figures: must be a mapping id: figure")
        figs = {}
    for fid, f in figs.items():
        w = f"{where}.figures.{fid}"
        if not isinstance(f, dict):
            out.append(f"{w}: must be a mapping")
            continue
        out += [f"{w}: no '{k}'" for k in CHECKED_FIGURE_KEYS if k not in f]
        out += [f"{w}: unknown key '{k}'" for k in f if k not in CHECKED_FIGURE_KEYS]
        out += _rel_problem(f"{w}.path", f.get("path"))
        for k in ("data_sha256", "image_sha256"):
            if f.get(k) is not None and not _is_sha(f[k]):
                out.append(f"{w}.{k}: not a sha256 (or null)")
    js = obj.get("judgements", [])
    if not isinstance(js, list):
        out.append(f"{where}.judgements: must be a list")
        js = []
    for i, j in enumerate(js):
        w = f"{where}.judgements[{i}]"
        if not isinstance(j, dict):
            out.append(f"{w}: must be a mapping")
            continue
        out += [f"{w}: no '{k}'" for k in ("path", "sha256", "record", "basis") if k not in j]
        out += _rel_problem(f"{w}.path", j.get("path"))
        if "sha256" in j and not _is_sha(j["sha256"]):
            out.append(f"{w}.sha256: not a sha256")
        if j.get("record") is not None:
            out += _rel_problem(f"{w}.record", j["record"])
        basis = j.get("basis", [])
        if not isinstance(basis, list):
            out.append(f"{w}.basis: must be a list")
            basis = []
        for k, b in enumerate(basis):
            if not isinstance(b, dict) or set(b) != {"path", "sha256"}:
                out.append(f"{w}.basis[{k}]: must be {{path, sha256}}")
                continue
            out += _rel_problem(f"{w}.basis[{k}].path", b["path"])
            if not _is_sha(b["sha256"]):
                out.append(f"{w}.basis[{k}].sha256: not a sha256")
    return out


def checked_problems(obj):
    """What is wrong with the content of claims.checked.json."""
    if not isinstance(obj, dict):
        return ["claims.checked.json must be a mapping"]
    keys = ("format", "format_version", "claims", "removed")
    out = [f"no '{k}'" for k in keys if k not in obj]
    out += [f"unknown key '{k}'" for k in obj if k not in keys]
    if obj.get("format", CHECKED_FORMAT) != CHECKED_FORMAT:
        out.append(f"format is {obj.get('format')!r}, not {CHECKED_FORMAT!r}")
    if "format_version" in obj and obj["format_version"] != CHECKED_VERSION:
        out.append(f"format_version is {obj['format_version']!r}, not {CHECKED_VERSION}")
    claims = obj.get("claims", {})
    if not isinstance(claims, dict):
        out.append("claims: must be a mapping id: {checks}")
        claims = {}
    for cid, c in claims.items():
        out += _id_problem(f"claims.{cid}", cid)
        if not isinstance(c, dict) or not isinstance(c.get("checks"), list):
            out.append(f"claims.{cid}: must have a list 'checks'")
            continue
        for i, e in enumerate(c["checks"]):
            where = f"claims.{cid}.checks[{i}]"
            if not isinstance(e, dict):
                out.append(f"{where}: must be a mapping")
                continue
            out += [f"{where}: no '{k}'" for k in CHECK_KEYS if k not in e]
            out += [f"{where}: unknown key '{k}'" for k in e if k not in CHECK_KEYS + CHECK_OPTIONAL_KEYS]
            out += _who_problems(where, e)
            out += state_problems(e, where)
            if "cleared" in e:
                out += _finding_list(e["cleared"], f"{where}.cleared", CLEARED_KEYS)
            for k in ("pending_key", "tool") + CHECK_OPTIONAL_KEYS:
                if k in e and not _is_text(e[k]):
                    out.append(f"{where}: '{k}' must be text")
    removed = obj.get("removed", [])
    if not isinstance(removed, list):
        out.append("removed: must be a list")
        removed = []
    for i, r in enumerate(removed):
        where = f"removed[{i}]"
        if not isinstance(r, dict):
            out.append(f"{where}: must be a mapping")
            continue
        out += [f"{where}: no '{k}'" for k in ("id", "date", "by", "note") if k not in r]
        out += [f"{where}: unknown key '{k}'" for k in r if k not in ("id", "date", "by", "note")]
        out += _id_problem(where, r.get("id"))
        out += _who_problems(where, r)
    return out


def _who_problems(where, e):
    out = []
    if "date" in e and (not _is_text(e["date"]) or not e["date"]):
        out.append(f"{where}: 'date' must be text")
    if "by" in e and e["by"] not in BY:
        out.append(f"{where}: 'by' is {e['by']!r}, not one of {', '.join(BY)}")
    if "note" in e and (not _is_text(e["note"]) or not e["note"].strip()):
        out.append(f"{where}: a note is required")
    return out
