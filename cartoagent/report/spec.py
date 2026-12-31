"""Report spec (YAML): load, normalise, resolve paths and numbers, and check.

A spec lists the findings of one round of an analysis (a Runbook's Summary): claims (each with an
honest status and its evidence), named numbers read from TSV rows, gallery items (images, Sankey JSON
specs, TSV tables, text), open questions, commands and provenance globs. The format is described in
`cartoagent report --help` and the report skill.

Paths are relative to `base`: the spec's `base:` key (relative to the spec file), else the
`--base` option, else the cartoagent checkout (`paths.home()`), else the spec's own directory.
"""

import csv
import glob
import gzip
import io
import json
import logging
import re
from pathlib import Path

import yaml

from cartoagent import paths
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

STATUSES = ("supported", "partial", "not-supported", "open")
_STATUS_ALIASES = {
    "supported": "supported", "yes": "supported", "true": "supported",
    "partial": "partial", "partly": "partial", "partially": "partial", "mixed": "partial",
    "not-supported": "not-supported", "not supported": "not-supported", "not_supported": "not-supported",
    "unsupported": "not-supported", "no": "not-supported", "false": "not-supported", "refuted": "not-supported",
    "open": "open", "pending": "open", "todo": "open", "untested": "open", "unknown": "open",
}
ITEM_KINDS = ("image", "sankey", "table", "text")
# The optional parts of the page (the same keys in report.yaml and in claims.yaml; `page_part_problems`):
#   kicker        one line above the title (topic, tissue, method)
#   key_counts    [{value, label}]: the few counts that size the study, in a row under the lead
#   source        one line under them (a citation or a link), Markdown
#   introduction  {question, approach, follows}, each Markdown
#   terms         {term: meaning} or [{term, meaning}]: a fold at the end of the introduction
#   limits        [Markdown]: "What these results do not show", for the whole page
# of a claim (`claim_part_problems`):
#   glance        one sentence for the row of the claim in the strip at the top
#   strength      solid | suggestive | exploratory: how far to trust it, beside the status
#   figure        the id of an item: shown at full width under the statement
#   look          what to look at in that figure, Markdown (the line under it)
#   crop          "0-0.55": the part of the figure's width that is shown; a click opens all of it
# and of an entry of questions: `prompt` (a request to paste to the agent) and `settles` (what it would settle).
PAGE_KEYS = ("kicker", "key_counts", "source", "introduction", "terms", "limits")
INTRO_KEYS = ("question", "approach", "follows")
CLAIM_PAGE_KEYS = ("glance", "strength", "figure", "look", "crop")
QUESTION_PAGE_KEYS = ("prompt", "settles")
STRENGTHS = ("solid", "suggestive", "exploratory")
TOP_KEYS = {"title", "subtitle", "runbook", "use_case", "round", "date", "base", "summary", "context", "sections",
            "numbers", "claims", "items", "questions", "commands", "provenance", "notes", *PAGE_KEYS}
CLAIM_KEYS = {"id", "title", "status", "statement", "evidence", "interpretation", "caveats", "next",
              *CLAIM_PAGE_KEYS}
QUESTION_KEYS = ("id", "text", "claim", "context", *QUESTION_PAGE_KEYS)
ITEM_KEYS = {"id", "kind", "title", "short", "path", "png", "pdf", "spec", "caption", "group", "columns",
             "max_rows", "text", "provenance", "wide"}
NUMBER_KEYS = {"label", "value", "tsv", "row", "col", "format", "unit", "tol", "note"}
REF_RE = re.compile(r"\{\{\s*(num|item|claim)\s*:\s*([A-Za-z0-9_.\-]+)\s*\}\}")
ID_RE = re.compile(r"^[A-Za-z0-9_.\-]+$")


class Problems:
    """Collects errors (the spec cannot be built as written) and warnings (honesty/hygiene)."""

    def __init__(self):
        self.errors, self.warnings = [], []

    def error(self, msg):
        self.errors.append(msg)

    def warn(self, msg):
        self.warnings.append(msg)


class Spec:
    """A loaded, normalised spec. `raw` keeps the YAML as written (snapshotted into history)."""

    def __init__(self, path, raw, base):
        self.path = Path(path)
        self.raw = raw
        self.base = Path(base)
        self.title = str(raw.get("title") or self.path.stem)
        self.subtitle = raw.get("subtitle")
        self.runbook = raw.get("runbook") or raw.get("use_case")   # use_case: the earlier spelling
        self.round = raw.get("round")
        self.date = str(raw["date"]) if raw.get("date") is not None else None
        self.summary = raw.get("summary")
        self.context = raw.get("context") or {}
        self.sections = _as_list(raw.get("sections"))
        self.notes = raw.get("notes")
        self.numbers = {}       # id -> dict (as written, plus id)
        self.claims = []        # list of dicts
        self.items = []         # list of dicts
        self.questions = []     # list of dicts {id, text, claim}
        self.commands = []      # list of dicts {title, path | text}
        self.provenance = [str(g) for g in _as_list(raw.get("provenance"))]
        # the optional parts of the page, in one form (`page_parts`); empty when the file has none
        parts = page_parts(raw)
        self.kicker, self.key_counts, self.source = parts["kicker"], parts["key_counts"], parts["source"]
        self.introduction, self.terms, self.limits = parts["introduction"], parts["terms"], parts["limits"]

    def resolve(self, p):
        """Absolute Path of a spec path (relative to base)."""
        p = Path(str(p)).expanduser()
        return p if p.is_absolute() else (self.base / p)

    def item(self, iid):
        return next((it for it in self.items if it["id"] == iid), None)


def _as_list(v):
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def _slug(s, used):
    base = re.sub(r"[^A-Za-z0-9]+", "-", str(s)).strip("-").lower()[:40] or "x"
    out, i = base, 2
    while out in used:
        out, i = f"{base}-{i}", i + 1
    used.add(out)
    return out


def normalize_status(s):
    key = str(s if s is not None else "open").strip().lower()
    return _STATUS_ALIASES.get(key)


# ------------------------------------------------------------------ the optional parts of the page

def _line(v):
    """A value as one line of text, or None when it is empty."""
    if v is None or isinstance(v, (dict, list)):
        return None
    return " ".join(str(v).split()) or None


def parse_crop(text):
    """"0-0.55" as (0.0, 0.55): the part of a figure's width to show. None when it is not two numbers from 0 to
    1 with the second above the first."""
    m = re.match(r"^\s*([0-9.]+)\s*(?:-|\u2013|to|,|\s)\s*([0-9.]+)\s*$", str(text if text is not None else ""))
    try:
        a, b = float(m.group(1)), float(m.group(2))
    except (AttributeError, ValueError):
        return None
    return (a, b) if 0 <= a < b <= 1 else None


def normalize_strength(s):
    key = str(s if s is not None else "").strip().lower()
    return key if key in STRENGTHS else None


def _terms(v):
    """`terms:` as [{"term", "meaning"}]: from a mapping term: meaning or a list of {term, meaning}."""
    if isinstance(v, dict):
        v = [{"term": k, "meaning": m} for k, m in v.items()]
    out = []
    for t in v if isinstance(v, list) else []:
        if isinstance(t, dict) and t.get("term") is not None and t.get("meaning") is not None:
            out.append({"term": str(t["term"]), "meaning": str(t["meaning"])})
    return out


def page_parts(raw):
    """The optional parts of the page (PAGE_KEYS) of a report.yaml or claims.yaml in one form, whatever is
    wrong with them (`page_part_problems` names that): kicker and source as text or None; key_counts as
    [{"value", "label"}] (both text); introduction as {question, approach, follows} with text or None; terms as
    [{"term", "meaning"}]; limits as a list of text."""
    raw = raw if isinstance(raw, dict) else {}
    counts = []
    for c in raw.get("key_counts") if isinstance(raw.get("key_counts"), list) else []:
        if isinstance(c, dict) and c.get("value") is not None and c.get("label") is not None:
            counts.append({"value": str(c["value"]), "label": str(c["label"])})
    intro = raw.get("introduction") if isinstance(raw.get("introduction"), dict) else {}
    limits = raw.get("limits")
    limits = [limits] if isinstance(limits, str) else limits if isinstance(limits, list) else []
    return {"kicker": _line(raw.get("kicker")), "key_counts": counts,
            "source": str(raw["source"]).strip() if isinstance(raw.get("source"), str) and raw["source"].strip()
            else None,
            "introduction": {k: (str(intro[k]) if isinstance(intro.get(k), str) and intro[k].strip() else None)
                             for k in INTRO_KEYS},
            "terms": _terms(raw.get("terms")),
            "limits": [str(x) for x in limits if isinstance(x, (str, int, float)) and str(x).strip()]}


def page_part_problems(obj):
    """What is wrong with the optional parts of the page in a report.yaml or claims.yaml (as read from the
    file), as plain lines; empty when they have their shape or are not there."""
    out = []
    for k in ("kicker", "source"):
        if obj.get(k) is not None and not isinstance(obj[k], str):
            out.append(f"{k} must be one line of text")
    kc = obj.get("key_counts")
    if kc is not None and not isinstance(kc, list):
        out.append("key_counts must be a list of {value, label}")
        kc = []
    for i, c in enumerate(kc or []):
        if not isinstance(c, dict) or c.get("value") is None or c.get("label") is None:
            out.append(f"key_counts[{i}] needs a value and a label, such as {{value: 10, label: donors}}")
            continue
        out += [f"key_counts[{i}]: unknown key '{k}'" for k in c if k not in ("value", "label")]
    intro = obj.get("introduction")
    if intro is not None and not isinstance(intro, dict):
        out.append(f"introduction must be a mapping with {', '.join(INTRO_KEYS)}")
        intro = {}
    for k, v in (intro or {}).items():
        if k not in INTRO_KEYS:
            out.append(f"introduction: unknown key '{k}'; known: {', '.join(INTRO_KEYS)}")
        elif v is not None and not isinstance(v, str):
            out.append(f"introduction.{k} must be text")
    terms = obj.get("terms")
    if terms is not None and not isinstance(terms, (dict, list)):
        out.append("terms must be a mapping term: meaning, or a list of {term, meaning}")
    elif isinstance(terms, list):
        for i, t in enumerate(terms):
            if not isinstance(t, dict) or t.get("term") is None or t.get("meaning") is None:
                out.append(f"terms[{i}] needs a term and a meaning")
            else:
                out += [f"terms[{i}]: unknown key '{k}'" for k in t if k not in ("term", "meaning")]
    elif isinstance(terms, dict):
        out += [f"terms: the meaning of '{k}' must be text" for k, v in terms.items()
                if isinstance(v, (dict, list)) or v is None]
    limits = obj.get("limits")
    if limits is not None and not isinstance(limits, (list, str)):
        out.append("limits must be a list of text")
    elif isinstance(limits, list):
        out += [f"limits[{i}] must be text" for i, x in enumerate(limits) if isinstance(x, (dict, list)) or x is None]
    return out


def claim_part_problems(where, c):
    """What is wrong with the optional keys of one claim (CLAIM_PAGE_KEYS), as plain lines."""
    out = []
    for k in ("glance", "look"):
        if c.get(k) is not None and not isinstance(c[k], str):
            out.append(f"{where}: {k} must be text")
    if c.get("strength") is not None and normalize_strength(c["strength"]) is None:
        out.append(f"{where}: strength {c['strength']!r} is not one of {', '.join(STRENGTHS)}")
    if c.get("figure") is not None and (not isinstance(c["figure"], str) or not ID_RE.match(c["figure"])):
        out.append(f"{where}: figure must be the id of one figure, got {c['figure']!r}")
    if c.get("crop") is not None and parse_crop(c["crop"]) is None:
        out.append(f"{where}: crop {c['crop']!r} is not two numbers from 0 to 1, such as \"0-0.55\"")
    for k in ("look", "crop"):
        if c.get(k) is not None and c.get("figure") is None:
            out.append(f"{where}: {k} is given but no figure (figure: the id of the figure to show)")
    return out


def question_part_problems(where, q):
    """What is wrong with the optional keys of one entry of questions (prompt, settles), as plain lines."""
    return [f"{where}: {k} must be text" for k in QUESTION_PAGE_KEYS
            if q.get(k) is not None and not isinstance(q[k], str)]


def load_spec(path, base=None, problems=None):
    """Read and normalise a spec. Structural errors go to `problems` (or raise when None)."""
    path = Path(path)
    if not path.exists():
        raise UserFixableError(f"report spec not found: {path}")
    try:
        raw = yaml.safe_load(path.read_text()) or {}
    except yaml.YAMLError as e:
        raise UserFixableError(f"cannot parse {path}: {e}") from e
    if not isinstance(raw, dict):
        raise UserFixableError(f"{path}: the spec must be a YAML mapping")
    own = problems is None
    pr = problems or Problems()
    if raw.get("base") is not None:
        b = Path(str(raw["base"])).expanduser()
        base = b if b.is_absolute() else (path.parent / b)
    elif base is None:
        base = paths.home() or path.parent
    spec = Spec(path, raw, Path(base).resolve())
    for k in sorted(set(raw) - TOP_KEYS):
        pr.warn(f"unknown top-level key '{k}' (ignored); known: {', '.join(sorted(TOP_KEYS))}")
    if spec.round is not None and not isinstance(spec.round, int):
        pr.error(f"round must be an integer, got {spec.round!r}")
    for line in page_part_problems(raw):
        pr.error(line)
    _load_numbers(spec, raw.get("numbers"), pr)
    _load_items(spec, raw.get("items"), pr)
    _load_claims(spec, raw.get("claims"), pr)
    _load_questions(spec, raw.get("questions"), pr)
    _load_commands(spec, raw.get("commands"), pr)
    if not isinstance(spec.context, dict):
        pr.error("context must be a mapping of label: value")
        spec.context = {}
    for i, s in enumerate(spec.sections):
        if not isinstance(s, dict) or "title" not in s:
            pr.error(f"sections[{i}] needs a title (and text)")
    if own and pr.errors:
        raise UserFixableError(f"{path}: " + "; ".join(pr.errors))
    return spec


def _load_numbers(spec, numbers, pr):
    if numbers is None:
        return
    if not isinstance(numbers, dict):
        pr.error("numbers must be a mapping id -> {label, tsv, row, col} or a literal value")
        return
    for nid, n in numbers.items():
        nid = str(nid)
        if not ID_RE.match(nid):
            pr.error(f"number id '{nid}' must match [A-Za-z0-9_.-]+")
        if not isinstance(n, dict):
            n = {"value": n}
        for k in sorted(set(n) - NUMBER_KEYS):
            pr.warn(f"number {nid}: unknown key '{k}'")
        n = dict(n, id=nid)
        n.setdefault("label", nid)
        if "tsv" in n and "col" not in n:
            pr.error(f"number {nid}: 'tsv' needs 'col' (and 'row' unless the table has one row)")
        if "tsv" not in n and "value" not in n:
            pr.error(f"number {nid}: give 'value' or 'tsv' + 'row' + 'col'")
        spec.numbers[nid] = n


def _load_items(spec, items, pr):
    used = set()
    for i, it in enumerate(_as_list(items)):
        if isinstance(it, str):
            it = {"path": it}
        if not isinstance(it, dict):
            pr.error(f"items[{i}] must be a mapping or a path")
            continue
        it = dict(it)
        for k in sorted(set(it) - ITEM_KEYS):
            pr.warn(f"items[{i}]: unknown key '{k}'")
        kind = it.get("kind") or _guess_kind(it)
        if kind not in ITEM_KINDS:
            pr.error(f"items[{i}]: kind '{kind}' is not one of {', '.join(ITEM_KINDS)}")
            continue
        it["kind"] = kind
        iid = str(it.get("id") or _slug(Path(str(it.get("path") or it.get("spec") or f"item{i}")).name, used))
        if iid in {x["id"] for x in spec.items}:
            pr.error(f"duplicate item id '{iid}'")
        used.add(iid)
        it["id"] = iid
        it.setdefault("title", Path(str(it.get("path") or it.get("spec") or iid)).name)
        if kind in ("image", "table") and not it.get("path"):
            pr.error(f"item {iid}: kind {kind} needs 'path'")
        if kind == "sankey" and not (it.get("spec") or it.get("png")):
            pr.error(f"item {iid}: kind sankey needs 'spec' (JSON) and/or 'png'")
        if kind == "text" and not it.get("text"):
            pr.error(f"item {iid}: kind text needs 'text'")
        spec.items.append(it)


def _guess_kind(it):
    if it.get("spec"):
        return "sankey"
    if it.get("text") and not it.get("path"):
        return "text"
    p = str(it.get("path") or "").lower()
    if p.endswith((".tsv", ".tsv.gz", ".txt", ".csv")):
        return "table"
    return "image"


def _load_claims(spec, claims, pr):
    used = set()
    for i, c in enumerate(_as_list(claims)):
        if not isinstance(c, dict):
            pr.error(f"claims[{i}] must be a mapping")
            continue
        c = dict(c)
        for k in sorted(set(c) - CLAIM_KEYS):
            pr.warn(f"claims[{i}]: unknown key '{k}'")
        cid = str(c.get("id") or _slug(c.get("title") or f"claim{i + 1}", used))
        if cid in used and c.get("id"):
            pr.error(f"duplicate claim id '{cid}'")
        used.add(cid)
        c["id"] = cid
        if not c.get("title"):
            pr.error(f"claim {cid}: needs a title")
            c["title"] = cid
        st = normalize_status(c.get("status"))
        if st is None:
            pr.error(f"claim {cid}: status '{c.get('status')}' is not one of {', '.join(STATUSES)}")
            st = "open"
        if c.get("status") is None:
            pr.warn(f"claim {cid}: no status given; shown as 'open'")
        c["status"] = st
        ev = []
        for j, e in enumerate(_as_list(c.get("evidence"))):
            if isinstance(e, str):
                e = {"text": e}
            if not isinstance(e, dict) or not ({"item", "number", "text", "path"} & set(e)):
                pr.error(f"claim {cid}: evidence[{j}] needs one of item/number/text/path")
                continue
            ev.append(e)
        c["evidence"] = ev
        if st in ("supported", "partial", "not-supported") and not any(("item" in e or "number" in e) for e in ev):
            pr.warn(f"claim {cid}: status '{st}' but no item/number evidence")
        c["caveats"] = [str(x) for x in _as_list(c.get("caveats"))]
        c["next"] = [str(x) for x in _as_list(c.get("next"))]
        for line in claim_part_problems(f"claim {cid}", c):
            pr.error(line)
        if "strength" in c:
            c["strength"] = normalize_strength(c["strength"])
        spec.claims.append(c)


def _load_questions(spec, qs, pr):
    for i, q in enumerate(_as_list(qs)):
        if isinstance(q, str):
            q = {"text": q}
        if not isinstance(q, dict) or not q.get("text"):
            pr.error(f"questions[{i}] needs text")
            continue
        q = dict(q)
        q.setdefault("id", f"q{i + 1}")
        for line in question_part_problems(f"question {q['id']}", q):
            pr.error(line)
        spec.questions.append(q)


def _load_commands(spec, cmds, pr):
    for i, c in enumerate(_as_list(cmds)):
        if isinstance(c, str):
            c = {"path": c}
        if not isinstance(c, dict) or not (c.get("path") or c.get("text")):
            pr.error(f"commands[{i}] needs 'path' or 'text'")
            continue
        c = dict(c)
        c.setdefault("title", Path(str(c.get("path"))).name if c.get("path") else f"commands {i + 1}")
        spec.commands.append(c)


# ------------------------------------------------------------------ TSV and numbers

def _open_text(path):
    path = str(path)
    if path.endswith(".gz"):
        return io.TextIOWrapper(gzip.open(path, "rb"))
    return open(path)


def read_header(path):
    """Column names of a TSV (a leading '#' of punkst headers is stripped)."""
    with _open_text(path) as fh:
        cols = fh.readline().rstrip("\n").split("\t")
    if cols and cols[0].startswith("#"):
        cols[0] = cols[0][1:]
    return cols


class TableCache:
    """Read each TSV once as (header, rows of strings). Header '#' is stripped (read_header)."""

    def __init__(self):
        self._t = {}

    def get(self, path):
        path = Path(path)
        key = str(path.resolve())
        if key not in self._t:
            header = read_header(path)
            with _open_text(path) as fh:
                rd = csv.reader(fh, delimiter="\t", quoting=csv.QUOTE_NONE)
                next(rd, None)
                rows = [r + [""] * (len(header) - len(r)) if len(r) < len(header) else r for r in rd]
            self._t[key] = (header, rows)
        return self._t[key]


def _num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def _cell_eq(cell, want):
    if str(cell) == str(want):
        return True
    a, b = _num(cell), _num(want)
    return a is not None and b is not None and a == b


def find_rows(header, rows, row):
    """Row indices (0-based, data rows) matching `row` (dict col->value, or an int index)."""
    if row is None:
        return list(range(len(rows)))
    if isinstance(row, int) and not isinstance(row, bool):
        return [row] if 0 <= row < len(rows) else []
    if not isinstance(row, dict):
        raise ValueError(f"row must be a mapping column: value or a 0-based index, got {row!r}")
    missing = [c for c in row if c not in header]
    if missing:
        raise ValueError(f"row filter columns not in the table: {', '.join(missing)}")
    idx = [header.index(c) for c in row]
    want = list(row.values())
    return [i for i, r in enumerate(rows) if all(_cell_eq(r[j], w) for j, w in zip(idx, want))]


def format_value(v, fmt=None, unit=None):
    if fmt and isinstance(v, (int, float)):
        f = str(fmt)
        try:
            s = f.format(v) if "{" in f else format(v, f)
        except (ValueError, TypeError):
            s = str(v)
    elif isinstance(v, float):
        s = f"{v:,.0f}" if abs(v) >= 1000 and v == int(v) else f"{v:.4g}"
    elif isinstance(v, int) and not isinstance(v, bool):
        s = f"{v:,}"
    else:
        s = str(v)
    return f"{s} {unit}" if unit else s


def resolve_numbers(spec, tables, pr):
    """Resolve every number to {value, display, source}; source = {tsv, row_index, col} or None."""
    out = {}
    for nid, n in spec.numbers.items():
        rec = {"id": nid, "label": str(n.get("label")), "note": n.get("note"), "source": None,
               "value": n.get("value"), "display": None, "error": None}
        if "tsv" in n:
            p = spec.resolve(n["tsv"])
            try:
                if not p.exists():
                    raise ValueError(f"table not found: {n['tsv']}")
                header, rows = tables.get(p)
                col = str(n.get("col"))
                if col not in header:
                    raise ValueError(f"column '{col}' not in {n['tsv']} (columns: {', '.join(header)})")
                hits = find_rows(header, rows, n.get("row"))
                if len(hits) != 1:
                    raise ValueError(f"row filter {n.get('row')!r} matches {len(hits)} rows of {n['tsv']} "
                                     "(need exactly 1)")
                cell = rows[hits[0]][header.index(col)]
                val = _num(cell)
                val = cell if val is None else (int(val) if re.fullmatch(r"-?\d+", cell.strip()) else val)
                if "value" in n and n["value"] is not None:
                    _compare_written(nid, n, val, pr)
                rec["value"] = val
                rec["source"] = {"tsv": str(n["tsv"]), "row_index": hits[0], "col": col}
            except ValueError as e:
                rec["error"] = str(e)
                pr.error(f"number {nid}: {e}")
        else:
            pr.warn(f"number {nid}: literal value with no source table (cannot be checked)")
        rec["display"] = format_value(rec["value"], n.get("format"), n.get("unit")) if rec["error"] is None \
            else "MISSING"
        out[nid] = rec
    return out


def _compare_written(nid, n, val, pr):
    w = n["value"]
    a, b = _num(w), _num(val)
    if a is None or b is None:
        if str(w) != str(val):
            pr.error(f"number {nid}: spec says {w!r} but the table has {val!r}")
        return
    tol = float(n.get("tol", 0.005))
    if abs(a - b) > tol * max(abs(a), abs(b), 1e-12):
        pr.error(f"number {nid}: spec says {w} but the table has {val} (tol {tol:g} relative)")


# ------------------------------------------------------------------ check

def text_fields(spec):
    """(where, text) pairs of every Markdown-lite field that may hold {{num:..}} refs."""
    yield "summary", spec.summary
    yield "source", getattr(spec, "source", None)
    for k in getattr(spec, "key_counts", None) or []:
        yield "key_counts", k["value"]
        yield "key_counts", k["label"]
    for k, v in (getattr(spec, "introduction", None) or {}).items():
        yield f"introduction.{k}", v
    for t in getattr(spec, "terms", None) or []:
        yield f"terms {t['term']}", t["meaning"]
    for x in getattr(spec, "limits", None) or []:
        yield "limits", x
    for s in spec.sections:
        if isinstance(s, dict):
            yield f"section {s.get('title')}", s.get("text")
    for c in spec.claims:
        for k in ("statement", "interpretation", "glance", "look"):
            yield f"claim {c['id']}.{k}", c.get(k)
        for x in c["caveats"] + c["next"]:
            yield f"claim {c['id']}", x
        for e in c["evidence"]:
            yield f"claim {c['id']}.evidence", e.get("text") or e.get("note")
    for it in spec.items:
        yield f"item {it['id']}", it.get("caption")
        yield f"item {it['id']}", it.get("text")
    for q in spec.questions:
        yield f"question {q['id']}", q.get("text")
        yield f"question {q['id']}", q.get("settles")
    yield "notes", spec.notes


def check_spec(spec, pr, tables=None):
    """Check paths, references and numbers. Returns the resolved numbers."""
    tables = tables or TableCache()
    item_ids = {it["id"] for it in spec.items}
    claim_ids = {c["id"] for c in spec.claims}
    for it in spec.items:
        for key in ("path", "png", "pdf", "spec", "provenance"):
            if it.get(key) and not spec.resolve(it[key]).exists():
                pr.error(f"item {it['id']}: {key} not found: {it[key]}")
        if it["kind"] == "sankey" and it.get("spec") and spec.resolve(it["spec"]).exists():
            from cartoagent.report.sankey import load_sankey
            try:
                load_sankey(spec.resolve(it["spec"]))
            except ValueError as e:
                pr.error(f"item {it['id']}: bad Sankey spec {it['spec']}: {e}")
        if it["kind"] == "table" and it.get("path") and spec.resolve(it["path"]).exists():
            header, _ = tables.get(spec.resolve(it["path"]))
            bad = [c for c in _as_list(it.get("columns")) if c not in header]
            if bad:
                pr.error(f"item {it['id']}: columns not in table: {', '.join(bad)}")
    for c in spec.claims:
        for e in c["evidence"]:
            if "item" in e and str(e["item"]) not in item_ids:
                pr.error(f"claim {c['id']}: evidence item '{e['item']}' is not in items")
            if "number" in e and str(e["number"]) not in spec.numbers:
                pr.error(f"claim {c['id']}: evidence number '{e['number']}' is not in numbers")
            if "path" in e and not spec.resolve(e["path"]).exists():
                pr.error(f"claim {c['id']}: evidence path not found: {e['path']}")
        if c.get("figure") is not None:
            it = spec.item(str(c["figure"]))
            if it is None:
                pr.error(f"claim {c['id']}: figure '{c['figure']}' is not in items")
            elif not (it["kind"] == "image" or (it["kind"] == "sankey" and it.get("png"))):
                pr.warn(f"claim {c['id']}: figure '{c['figure']}' is a {it['kind']} with no image, so it is not "
                        "shown under the claim; name a figure that is an image")
    for q in spec.questions:
        if q.get("claim") and str(q["claim"]) not in claim_ids:
            pr.error(f"question {q['id']}: claim '{q['claim']}' is not in claims")
    for cmd in spec.commands:
        if cmd.get("path") and not spec.resolve(cmd["path"]).exists():
            pr.error(f"commands: file not found: {cmd['path']}")
    for g in spec.provenance:
        if not glob.glob(str(spec.resolve(g)), recursive=True):
            pr.warn(f"provenance glob matches nothing: {g}")
    for where, text in text_fields(spec):
        for kind, rid in REF_RE.findall(str(text or "")):
            ok = {"num": spec.numbers, "item": item_ids, "claim": claim_ids}[kind]
            if rid not in ok:
                pr.error(f"{where}: reference {{{{{kind}:{rid}}}}} is not defined")
    _warn_typed_percentages(spec, pr)
    _warn_draft_names(spec, pr)
    _warn_display_items(spec, pr)
    _note_captions(spec, pr)
    nums = resolve_numbers(spec, tables, pr)
    return nums


AUTHOR_NOTE = "note for the author"
_LEANS_ON_ANOTHER = re.compile(r"^\W*(as above|as the)\b", re.I)


def _note_captions(spec, pr):
    """A caption that begins "As above" or "As the ..." leans on another figure. A note for the author among
    the warnings; it changes nothing else."""
    for it in spec.items:
        for w in check_caption_alone(it["id"], it.get("caption")):
            pr.warn(w)


def check_caption_alone(item_id, caption):
    """The check of one caption: a list with one note for the author when `caption` begins "As above" or "As
    the", else an empty list. A figure can be opened alone (enlarged, or from another page), and then the
    figure such a caption points to is not on the screen."""
    m = _LEANS_ON_ANOTHER.match(str(caption or ""))
    if not m:
        return []
    return [f'{AUTHOR_NOTE}: item {item_id}: its caption begins "{m.group(1)}", which points to another figure; '
            "a figure can be opened alone, so say in the caption itself what it shows"]


_TYPED_PCT = re.compile(r"(?<![\w.{])\d+(?:\.\d+)?\s?%")


def _warn_typed_percentages(spec, pr):
    """Results belong in numbers: (read from TSV rows). Warn about percentages typed into the
    summary, claim statements and questions (outside `code`); thresholds/quotes may be fine."""
    fields = [("summary", spec.summary)] + [(f"claim {c['id']}.statement", c.get("statement")) for c in spec.claims] \
        + [(f"question {q['id']}", q.get("text")) for q in spec.questions]
    for where, text in fields:
        for w in check_typed_percentages(where, text):
            pr.warn(w)


def check_typed_percentages(where, text):
    """The typed-percentage check for one text: a list with one warning when `text` holds a percentage typed
    outside `code` and outside a {{num:..}} reference, else an empty list. `where` is the start of the warning,
    e.g. "summary", "claim c1.statement", "question q1"."""
    t = re.sub(r"`[^`]*`", "", REF_RE.sub("", str(text or "")))
    hits = _TYPED_PCT.findall(t)
    if not hits:
        return []
    return [f"{where}: typed percentage(s) {', '.join(dict.fromkeys(h.replace(' ', '') for h in hits))}; "
            "if a result, cite it as {{num:<id>}} from a TSV row"]


def _item_provenance(spec, it):
    """The provenance JSON of an image item: its `provenance:` file, else the one that made its image
    (render.find_provenance, the lookup the HTML Summary uses)."""
    if it.get("provenance"):
        return [spec.resolve(it["provenance"])]
    from cartoagent.report.render import find_provenance
    out = []
    for key in ("path", "png", "pdf"):
        if it.get(key):
            f = find_provenance(spec.resolve(it[key]))
            if f is not None and Path(f).is_file():
                out.append(Path(f))
    return list(dict.fromkeys(out))


def _used_draft_names(prov):
    """True when a provenance record says draft names were applied (a plot's params.names_note, or any layer's
    draft_used in the names summary that every command records)."""
    if (prov.get("params") or {}).get("names_note") == "draft names":
        return True
    for layers in (prov.get("names") or {}).values():
        if isinstance(layers, dict) and any(isinstance(v, dict) and v.get("draft_used") for v in layers.values()):
            return True
    return False


def _warn_draft_names(spec, pr):
    """An image item drawn with draft names (--draft-names) must say "draft names" in its caption or title."""
    for it in spec.items:
        if it.get("kind") != "image":
            continue
        if "draft names" in f"{it.get('title') or ''} {it.get('caption') or ''}".lower():
            continue                                 # said already: do not look for the Records
        for w in check_draft_names(it["id"], it.get("title"), it.get("caption"), _item_provenance(spec, it)):
            pr.warn(w)


def check_draft_names(item_id, title, caption, records):
    """The draft-names check for one image: `records` are the Record files that say how the image was made. A
    list with one warning when one of them says draft names were used and neither `title` nor `caption` says
    "draft names", else an empty list. A Record that cannot be read is passed over."""
    if "draft names" in f"{title or ''} {caption or ''}".lower():
        return []
    for f in records or ():
        try:
            prov = json.loads(Path(f).read_text())
        except (OSError, ValueError):
            continue
        if isinstance(prov, dict) and _used_draft_names(prov):
            return [f"item {item_id}: drawn with draft names ({Path(f).name}) but its caption does not say "
                    "\"draft names\""]
    return []


def _warn_display_items(spec, pr):
    """In a Runbook, every image a Summary shows should be a display item (`cartoagent figures add`), and every
    display item verified. Warnings only."""
    base = Path(spec.base)
    if not (base / "runbook.yaml").is_file():
        return
    from cartoagent import items as I
    items = I.list_items(base)
    for it in spec.items:
        img = it.get("path") if it.get("kind") == "image" else it.get("png")     # e.g. a Sankey's static image
        if not img:
            continue
        for w in check_display_item(base, it["id"], spec.resolve(img), shown=img, items=items):
            pr.warn(w)


def check_display_item(base, item_id, image, shown=None, items=None):
    """The Display-item check for one image a page shows. `base` is the Runbook folder, `image` the image file,
    `shown` the path as the warning prints it (default: relative to `base`), `items` what
    `cartoagent.items.list_items(base)` gave (read here when None). A list with one warning when the image is
    not a display item, was drawn again after it became one, or its display item is not verified; an empty
    list otherwise, and when `base` is not a Runbook or the image is not there."""
    base, p = Path(base), Path(image)
    if not (base / "runbook.yaml").is_file() or not p.is_file():
        return []
    from cartoagent import items as I
    if items is None:
        items = I.list_items(base)
    if shown is None:
        try:
            shown = p.resolve().relative_to(base.resolve()).as_posix()
        except ValueError:
            shown = str(p)
    d = I.item_for_image(base, p, items)
    if d is None:
        return [f"item {item_id}: {shown} is not a display item; make it one with `cartoagent figures add "
                "<its source image>` so that it can be rebuilt without an agent"]
    if not I.image_matches(d, p):
        if d.get("format_version") == 2:        # an item made by its own notebook: check it, then take it
            how = (f"compare the two (`cartoagent figures verify {d['name']}`), then take the new image "
                   f"(`cartoagent figures accept {d['name']}`)")
        else:
            how = (f"add it again (`{I._cmd('remove', d)}`, then `cartoagent figures add "
                   f"{(d.get('source') or {}).get('image')} --name {d['name']}`)")
        return [f"item {item_id}: {shown} was drawn again after it became display item {d['name']}, so the "
                f"item keeps an older image; {how} or restore the image"]
    if d.get("status") != "verified":
        return [f"item {item_id}: display item {d['name']} is {d.get('status', 'unchecked')} "
                f"(`{I._cmd('verify', d)}`)"]
    return []


LEAD_WORDS = 110          # advised: the answer at the top of the page in about this many words
MANY_CLAIMS = 6           # advised: with more claims than this, each says how far to trust it (`strength:`)
_WORD = re.compile(r"[\w'\u2019-]+")


def writing_advice(spec, prompt_saved=False):
    """Advice on the words of a Report, as notes for the author (never an error): what a reader who was not
    there needs and the page does not have. `prompt_saved`: the Runbook has a summary of its prompt, which
    stands in for the question of the introduction. Each line says what to add and where."""
    out = []
    file = Path(spec.path).name
    intro = getattr(spec, "introduction", None) or {}
    if not intro.get("question") and not prompt_saved:
        out.append(f"{AUTHOR_NOTE}: the page does not say what was asked. Add `introduction:` with `question:` "
                   f"to {file} (the background a newcomer needs, then the question), or summarize the saved "
                   "prompt under `prompt:` in runbook.yaml")
    if not getattr(spec, "limits", None):
        out.append(f"{AUTHOR_NOTE}: the page does not say what the results do not show. Add `limits:` to {file} "
                   "(a short list: sample size, what was not tested, names not yet reviewed)")
    text = re.sub(r"[*`]", "", REF_RE.sub("1", str(spec.summary or "")))
    n = len(_WORD.findall(text))
    if n > LEAD_WORDS:
        out.append(f"{AUTHOR_NOTE}: the lead text has {n} words. It is the answer at the top of the page and "
                   f"reads best in about {LEAD_WORDS}: keep the main results and leave the rest to the claims")
    bare = [c["id"] for c in spec.claims if not c.get("strength")]
    if len(spec.claims) > MANY_CLAIMS and bare:
        out.append(f"{AUTHOR_NOTE}: the page has {len(spec.claims)} claims and {len(bare)} of them have no "
                   f"`strength:` ({', '.join(STRENGTHS)}). With this many, say for each how far to trust it, "
                   "so that a reader can tell the main results from the tentative ones")
    return out


def files_read(spec, build=False):
    """The files `report check` reads for this spec, as absolute paths, each once: the spec, the table of every
    number, every table item, every Sankey spec, the Record that says how an image item was made and, in a
    Runbook, the images themselves (they are compared with the kept images of the display items). With `build`,
    also what `report build` reads on top: every image (they are embedded), the files under `commands:` and
    the Records matched by `provenance:`. Only files that exist are listed. Not listed: the `item.json` of
    display items and the snapshots of earlier rounds, which the commands that read them also write."""
    out = [Path(spec.path)]
    for n in spec.numbers.values():
        if isinstance(n, dict) and n.get("tsv"):
            out.append(spec.resolve(n["tsv"]))
    in_runbook = (Path(spec.base) / "runbook.yaml").is_file()
    for it in spec.items:
        kind = it.get("kind")
        if kind == "table" and it.get("path"):
            out.append(spec.resolve(it["path"]))
        if kind == "sankey" and it.get("spec"):
            out.append(spec.resolve(it["spec"]))
        img = it.get("path") if kind == "image" else it.get("png")
        if img and (build or in_runbook):
            out.append(spec.resolve(img))
        if kind == "image" or (build and kind == "sankey"):
            out += _item_provenance(spec, it)
    if build:
        out += [spec.resolve(c["path"]) for c in spec.commands if c.get("path")]
        for g in spec.provenance:
            out += [Path(f) for f in sorted(glob.glob(str(spec.resolve(g)), recursive=True))]
    seen = {}
    for p in out:
        p = Path(p)
        if p.is_file():
            seen.setdefault(str(p.resolve()), None)
    return list(seen)


def check(path, base=None):
    """Load + check a spec file. Returns (spec, numbers, problems); spec is None on load errors."""
    pr = Problems()
    spec = load_spec(path, base=base, problems=pr)
    nums = check_spec(spec, pr)
    return spec, nums, pr


def dumps_json_for_html(obj):
    """JSON safe to embed inside <script type="application/json">."""
    return (json.dumps(obj, ensure_ascii=False, default=str)
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))
