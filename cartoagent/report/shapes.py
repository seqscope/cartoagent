"""The shapes the Report route shares: file names, keys, finding kinds, one checker per shape, and the
signatures of the functions that the modules of this route call in each other.

A Runbook is on this route when `summary/claims.yaml` exists (`route`). The words of the Report are in that
file; the cells of the Report notebook (`summary/notebooks/summary.ipynb`) say where each number, figure and
table comes from; a Clean run of the notebook writes down what it found (the collected file), and the export
hands that to today's renderer. Nothing here reads a notebook or writes a page.

Files, all under `<runbook>/summary/` (`files(root)` gives their paths):

    claims.yaml                      the words: CLAIMS_KEYS, checked by `claims_problems`
    cache/summary.collected.json     (cache is the link to <runbook>/cache/summary; `files(root)` gives the real place)
                                     what the cells of the Report notebook found: `collected_problems`
    results/report.html              the Report
    results/report.report.provenance.json    the export's Record of the Report
    results/report/history/          the round snapshots

Files that an earlier version wrote and that are no longer part of the route (ADR 0024):
`results/report.draft.html` with its Record and `cache/report.pending.json` are removed by the next export;
`claims.checked.json` is never read and never written, and a copy left in a Runbook is not a problem.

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

Optional parts of the page, the same keys as in report.yaml (`cartoagent.report.spec`: PAGE_KEYS,
CLAIM_PAGE_KEYS, QUESTION_PAGE_KEYS). A file without them gives the page it always gave.

    kicker: "Kidney · IgA nephropathy · Xenium"            # one line above the title
    key_counts: [{value: 10, label: donors}]                # the few counts that size the study
    source: "Preprint: ..., [doi](https://doi.org/...)"     # one line under them
    introduction:           # each is text; `question` absent: the summary of the saved prompt stands there;
      question: "..."       # `approach` absent: the result lines of `steps`; in `follows`, "Finding 2" is a link
      approach: "..."
      follows: "..."
    terms: {Program: "a group of genes found together ..."}     # or a list of {term, meaning}
    limits: ["**Sample size.** ..."]                        # "What these results do not show"
    claims:
      - glance: "one sentence for the strip at the top"
        strength: solid     # solid | suggestive | exploratory
        figure: inf_dot     # the id of one figure: shown at full width under the statement
        look: "what to look at in it"
        crop: "0-0.55"      # the part of its width that is shown; a click opens the whole figure
    questions: [{text: "...", settles: "what it would settle", prompt: "the request to paste to the agent"}]

The collected file:

    {"format": "cartoagent report collected", "format_version": 1,
     "notebook": "summary/notebooks/summary.ipynb",
     "code_sha256": "...",              # cartoagent.notebook.hashing.code_sha256 of the notebook that wrote it
     "clean": true,                     # whether a Clean run wrote it; false: cells run by hand in an open
                                        # session, which may hold only a part (the export refuses it)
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

A finding (`finding_problems`): something that is not in order behind the Report, which the export prints as
a warning and shows in the warnings block of the page (`cartoagent.report.changes.problems`):

    {"kind": one of KINDS, "what": the id or path it is about, "now": text or null,
     "message": one plain line with the command that fixes it, "claims": [the ids it stands behind]}

`claims` may hold LEAD_ID (the lead text, sections and questions). A finding never stops the page and never
changes its name; `report export --strict` exits 4 when there is one.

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
        problems(root, collected, claims, status, missing=None) -> [finding]
            `collected` the collected file as a dict, `claims` what claims.load gave, `status` what
            cartoagent.notebook.status.judge(root) gave, `missing` what collect.missing_numbers gave.
    cartoagent.report.collect
        to_spec(root) -> (spec, numbers, problems)
            today's spec.Spec, the resolved numbers (the dict render.render takes) and a spec.Problems, from
            the collected file and claims.yaml.
    cartoagent.report.export
        run(root, out=None, strict=False, cdn=True, max_px=2000, max_image_mb=2.5, warn_mb=None,
            build_cmd=None, version=None, git_commit=None, write_page=True) -> dict
            steps 2 to 5 of the export; the dict has html, problems, round, size_mb, warnings.
            `write_page=False` is `report check` on this route (no page, no snapshot, no copies).
    cartoagent.report.convert
        run(spec_path, root, figures=None, dry_run=False) -> dict
            `figures`: {name of a copy in summary/: the image it was copied from}, default read from the
            stand-in notebook's FIGURES list.
"""

from pathlib import Path

from cartoagent.notebook import layout
from cartoagent.report.spec import (CLAIM_PAGE_KEYS, ID_RE, PAGE_KEYS, QUESTION_PAGE_KEYS, STATUSES,
                                    claim_part_problems, normalize_status, page_part_problems,
                                    question_part_problems)

SUMMARY_DIR = "summary"
CLAIMS_FILE = "claims.yaml"
OLD_SPEC_FILE = "report.yaml"
NOTEBOOK_FILE = "notebooks/summary.ipynb"
COLLECTED_NAME = "summary.collected.json"      # in the cache folder of summary/
EMBEDDED_DIR = "embedded"
COLLECTED_FILE = "cache/" + COLLECTED_NAME     # as the cells and messages name it, from summary/
REPORT_HTML = "results/report.html"
RECORD_FILE = "results/report.report.provenance.json"
HISTORY_DIR = "results/report/history"
# written by an earlier version (ADR 0024): the first three are removed by the next export; the last is
# never read or written, and is only named so that a copy left in a Runbook is kept off the docs site
OLD_DRAFT_HTML = "results/report.draft.html"
OLD_DRAFT_RECORD_FILE = "results/report.draft.report.provenance.json"
OLD_PENDING_NAME = "report.pending.json"      # in the cache folder of summary/
OLD_CHECKED_FILE = "claims.checked.json"
SOURCES_FILE = "sources.json"                 # tracked: what made each figure, flow, table and number of the Report
                                              # (its shape is in cartoagent.pages; `report export` writes it)

COLLECTED_FORMAT, COLLECTED_VERSION = "cartoagent report collected", 1

ENV_COLLECT = "CARTOAGENT_REPORT_COLLECT"     # "1": a cell that cannot read its number notes it as missing and goes on

LEAD_ID = "lead"                              # the entry for the lead text, sections and questions
CLAIMS_KEYS = ("title", "subtitle", "round", "date", "lead", "context", "claims", "sections", "questions",
               "figures", "steps", *PAGE_KEYS)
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

KINDS = ("number-gone", "not-clean")
FINDING_KEYS = ("kind", "what", "now", "message", "claims")


# ------------------------------------------------------------------------------------------------ files and route

def files(root):
    """The paths of this route's files in the Runbook `root`, by short name."""
    s = Path(root) / SUMMARY_DIR
    cache = layout.cache_dir(s, make=False)       # the real place of summary/cache; nothing is made here
    return {"summary": s, "cache": cache, "embedded": cache / EMBEDDED_DIR, "claims": s / CLAIMS_FILE, "old_spec": s / OLD_SPEC_FILE,
            "notebook": s / NOTEBOOK_FILE, "collected": cache / COLLECTED_NAME,
            "html": s / REPORT_HTML, "record": s / RECORD_FILE,
            "old_draft": s / OLD_DRAFT_HTML, "old_draft_record": s / OLD_DRAFT_RECORD_FILE,
            "old_pending": cache / OLD_PENDING_NAME, "history": s / HISTORY_DIR, "sources": s / SOURCES_FILE}


def route(root):
    """Which way the Runbook's page is made: "report" (summary/claims.yaml is there: `report export`), "spec"
    (only summary/report.yaml: `report build`), or None (neither)."""
    f = files(root)
    if f["claims"].is_file():
        return "report"
    return "spec" if f["old_spec"].is_file() else None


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
    out += page_part_problems(obj)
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
            if k not in CLAIM_KEYS and k not in CLAIM_PAGE_KEYS:
                out.append(f"{where}: unknown key '{k}'")
        out += claim_part_problems(where, c)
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
            continue
        if q.get("claim") is not None and str(q["claim"]) not in seen:
            out.append(f"questions[{i}]: claim '{q['claim']}' is not in claims")
        out += question_part_problems(f"questions[{i}]", q)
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


def finding_problems(obj, where="finding"):
    """What is wrong with one finding of `changes.problems`."""
    if not isinstance(obj, dict):
        return [f"{where}: must be a mapping"]
    out = [f"{where}: no '{k}'" for k in FINDING_KEYS if k not in obj]
    out += [f"{where}: unknown key '{k}'" for k in obj if k not in FINDING_KEYS]
    if "kind" in obj and obj["kind"] not in KINDS:
        out.append(f"{where}: unknown kind {obj['kind']!r}; known: {', '.join(KINDS)}")
    if "what" in obj and (not _is_text(obj["what"]) or not obj["what"]):
        out.append(f"{where}: 'what' must be text")
    if "now" in obj and not _text_or_none(obj["now"]):
        out.append(f"{where}: 'now' must be text or null")
    if "message" in obj and (not _is_text(obj["message"]) or not obj["message"]):
        out.append(f"{where}: 'message' must be one line of text")
    if "claims" in obj and not (isinstance(obj["claims"], list) and all(map(_is_text, obj["claims"]))):
        out.append(f"{where}: 'claims' must be a list of claim ids")
    return out
