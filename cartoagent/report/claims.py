"""The words of a Report and the record of its re-checks.

`summary/claims.yaml` holds everything a person wrote: the title, the lead text, the context, the claims with
their status, the sections, the questions, and the title, caption and group of each figure. It names no file
and no number source; the cells of the Report notebook do that. `summary/claims.checked.json` holds, per
claim, what the claim rested on each time it was re-checked. Both are Judgement files: no run writes them.
The shapes are written in `cartoagent.report.shapes`.

    load(path, problems=None)            claims.yaml as a dict, checked and brought to one form
    quoted(claims, claim_id)             the numbers, figures and claims a claim (or the lead text) quotes
    unmatched(claims, numbers, figures)  quoted ids that no cell gives, and `figures:` entries for no cell
    load_checked(root)                   claims.checked.json, or an empty one
    judgement_basis(root, record)        the files a Judgement was made from, with their hashes as they are now
    record_check(root, claim, ...)       adds one re-check entry for a claim
    record_removed(root, claim, ...)     notes that a claim was taken out on purpose

Nothing here runs a notebook, reads a result table or writes a page.
"""

import json
import os
from pathlib import Path

import yaml

from cartoagent.errors import UserFixableError
from cartoagent.report import shapes
from cartoagent.report.spec import REF_RE, STATUSES, normalize_status

_REF_KEY = {"num": "numbers", "item": "figures", "claim": "claims"}


# ------------------------------------------------------------------------------------------------ claims.yaml

def _as_list(v):
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def _text_list(v):
    return [str(x) for x in _as_list(v)]


def load(path, problems=None):
    """claims.yaml as a dict with every key of shapes.CLAIMS_KEYS (the shape is in the module text of
    `shapes`). Each claim has id, title, status (one of STATUSES; the accepted spellings of report.yaml are
    brought to these), statement, evidence (a list of dicts), interpretation, caveats and next (lists of
    text). Questions are dicts {id, text, claim}; figures are {id: {title, short, caption, group}} (`short`:
    how a sentence names the figure, "the infiltrate dot plot").

    What is wrong with the file goes to `problems` (a spec.Problems) as errors; with `problems` None it raises
    UserFixableError naming every problem. A claim that is supported, partial or not supported and cites no
    figure and no number gets today's warning."""
    path = Path(path)
    if not path.is_file():
        raise UserFixableError(f"the words file of the Report was not found: {path}")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise UserFixableError(f"cannot read {path}: {e}") from e
    if raw is None:
        raw = {}
    found = shapes.claims_problems(raw)
    if not isinstance(raw, dict):
        raise UserFixableError(f"{path}: {found[0]}")
    out = _normalise(raw)
    warnings = []
    ids = {c["id"] for c in out["claims"]}
    for cid in [c["id"] for c in out["claims"]] + [shapes.LEAD_ID]:
        for other in quoted(out, cid)["claims"]:
            if other not in ids:
                found.append(f"{_where(cid)}: {{{{claim:{other}}}}} names a claim that is not in claims")
    for c in out["claims"]:
        if c["status"] != "open" and not any(("item" in e or "number" in e) for e in c["evidence"]):
            warnings.append(f"claim {c['id']}: status '{c['status']}' but no item/number evidence")
    if problems is None:
        if found:
            raise UserFixableError(f"{path} cannot be used as written:\n  " + "\n  ".join(found))
        return out
    for line in found:
        problems.error(line)
    for line in warnings:
        problems.warn(line)
    return out


def _where(claim_id):
    return "the lead text, sections and questions" if claim_id == shapes.LEAD_ID else f"claim {claim_id}"


def _normalise(raw):
    """The content of claims.yaml in one form, whatever was wrong with it (the problems are found apart)."""
    out = {k: raw.get(k) for k in shapes.CLAIMS_KEYS}
    for k in ("title", "subtitle", "date", "lead"):
        if out[k] is not None:
            out[k] = str(out[k])
    out["context"] = dict(raw["context"]) if isinstance(raw.get("context"), dict) else {}
    out["sections"] = [dict(s) for s in _as_list(raw.get("sections")) if isinstance(s, dict)]
    out["claims"] = []
    seen = set()
    for i, c in enumerate(_as_list(raw.get("claims"))):
        if not isinstance(c, dict) or not isinstance(c.get("id"), str) or c["id"] in seen:
            continue                                        # named by the shape check
        seen.add(c["id"])
        n = {k: c.get(k) for k in shapes.CLAIM_KEYS}
        n["title"] = str(c.get("title") or c["id"])
        n["status"] = normalize_status(c.get("status")) or "open"
        ev = []
        for e in _as_list(c.get("evidence")):
            if isinstance(e, str):
                e = {"text": e}
            if isinstance(e, dict) and ({"item", "number", "text"} & set(e)):
                ev.append({k: v for k, v in e.items() if k in shapes.EVIDENCE_KEYS})
        n["evidence"] = ev
        n["caveats"] = _text_list(c.get("caveats"))
        n["next"] = _text_list(c.get("next"))
        out["claims"].append(n)
    out["questions"] = []
    for i, q in enumerate(_as_list(raw.get("questions"))):
        if isinstance(q, str):
            q = {"text": q}
        if not isinstance(q, dict) or not q.get("text"):
            continue
        out["questions"].append({"id": str(q.get("id") or f"q{i + 1}"), "text": str(q["text"]),
                                 "claim": str(q["claim"]) if q.get("claim") is not None else None})
    out["steps"] = [{"notebook": str(st["notebook"]),
                     "result": str(st["result"]) if st.get("result") is not None else None}
                    for st in _as_list(raw.get("steps")) if isinstance(st, dict) and st.get("notebook")]
    out["figures"] = {}
    figs = raw.get("figures") if isinstance(raw.get("figures"), dict) else {}
    for fid, words in figs.items():
        words = words if isinstance(words, dict) else {}
        n = {k: words.get(k) for k in ("title", "caption", "group")}
        if words.get("short"):
            n["short"] = str(words["short"])
        if "wide" in words:
            n["wide"] = bool(words["wide"])
        out["figures"][str(fid)] = n
    return out


def claim(claims, claim_id):
    """The claim with this id in what `load` gave, or None."""
    return next((c for c in claims.get("claims") or [] if c.get("id") == claim_id), None)


def quoted(claims, claim_id):
    """What a claim quotes, as {"numbers": [ids], "figures": [ids], "claims": [ids]}: every {{num:ID}},
    {{item:ID}} and {{claim:ID}} in its statement, interpretation, caveats, next and evidence notes, plus its
    evidence entries. With `claim_id` shapes.LEAD_ID the same for the lead text, the sections and the
    questions. Each id once, in the order met."""
    out = {"numbers": [], "figures": [], "claims": []}
    if claim_id == shapes.LEAD_ID:
        texts = [claims.get("lead")]
        for s in claims.get("sections") or []:
            texts += [s.get("title"), s.get("text")]
        texts += [q.get("text") for q in claims.get("questions") or []]
    else:
        c = claim(claims, claim_id)
        if c is None:
            raise KeyError(f"no claim '{claim_id}' in claims.yaml")
        texts = [c.get("statement"), c.get("interpretation")] + list(c.get("caveats") or []) \
            + list(c.get("next") or [])
        for e in c.get("evidence") or []:
            texts += [e.get("text"), e.get("note")]
            if e.get("number") is not None:
                out["numbers"].append(str(e["number"]))
            if e.get("item") is not None:
                out["figures"].append(str(e["item"]))
    for t in texts:
        if isinstance(t, str):
            for kind, rid in REF_RE.findall(t):
                out[_REF_KEY[kind]].append(rid)
    return {k: list(dict.fromkeys(v)) for k, v in out.items()}


def unmatched(claims, numbers, figures, claim_id=None):
    """Where the words and the cells of the Report notebook do not agree, as plain lines (empty: they agree).
    `numbers` and `figures` are the ids the cells give (numbers; figures, flows and tables shown in full).

    Named: a number or figure that a claim, or the lead text, quotes and no cell gives; an entry under
    `figures:` for an id that no cell gives. With `claim_id` (a claim id or shapes.LEAD_ID) only what that one
    quotes is looked at, and the `figures:` entries are left alone."""
    numbers, figures = {str(x) for x in numbers or ()}, {str(x) for x in figures or ()}
    ids = [claim_id] if claim_id is not None else [c["id"] for c in claims.get("claims") or []] + [shapes.LEAD_ID]
    out = []
    for cid in ids:
        q = quoted(claims, cid)
        for nid in q["numbers"]:
            if nid not in numbers:
                out.append(f"{_where(cid)}: number '{nid}' is quoted but no cell of the Report notebook gives "
                           f"it (nb.number(\"{nid}\", ...))")
        for fid in q["figures"]:
            if fid not in figures:
                out.append(f"{_where(cid)}: figure '{fid}' is quoted but no cell of the Report notebook gives "
                           "it (nb.figure, nb.sankey or nb.data_table)")
    if claim_id is None:
        for fid in claims.get("figures") or {}:
            if fid not in figures:
                out.append(f"figures {fid}: claims.yaml has words for it but no cell of the Report notebook "
                           "gives a figure, flow or table with this id")
    return out


# ------------------------------------------------------------------------------------------------ the checks file

def load_checked(root):
    """claims.checked.json of the Runbook `root` as a dict, or `shapes.empty_checked()` when there is none.
    A file that does not have the shape raises UserFixableError: it is never written over."""
    path = shapes.files(root)["checked"]
    if not path.is_file():
        return shapes.empty_checked()
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise UserFixableError(f"cannot read {path}: {e}") from e
    found = shapes.checked_problems(obj)
    if found:
        raise UserFixableError(f"{path} does not have the shape of a record of re-checks:\n  "
                               + "\n  ".join(found[:20])
                               + "\nIt is written only by `cartoagent report recheck`; `git diff` shows what "
                                 "changed in it.")
    return obj


def _write_checked(root, obj):
    found = shapes.checked_problems(obj)
    if found:
        raise UserFixableError("the re-check was not stored:\n  " + "\n  ".join(found[:20]))
    path = shapes.files(root)["checked"]
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


def _who(claim_id, note, by, now):
    found = shapes._id_problem("claim", claim_id)
    if not isinstance(note, str) or not note.strip():
        found.append(f"claim {claim_id}: a note is required: one or two plain sentences on what changed and "
                     "why the claim still stands, or why its status or wording was changed")
    if by not in shapes.BY:
        found.append(f"'by' is {by!r}, not one of {', '.join(shapes.BY)}")
    if not isinstance(now, str) or not now:
        found.append("the date of the re-check must be text")
    if found:
        raise UserFixableError("the re-check was not stored: " + "; ".join(found))
    return note.strip()


def _tool():
    from cartoagent import __version__, tools
    commit = tools.git_commit()
    return f"cartoagent {__version__}" + (f" ({commit})" if commit else "")


def judgement_basis(root, record, state=None):
    """The files a Judgement was made from, as [{"path", "sha256"}] with the hash each file has NOW: every
    input that the Judgement's Record (`record`, relative to the Runbook) stores with a sha256, the same
    inputs `status.judgements_older` compares. A file that is not on disk, or lies outside the Runbook, is
    left out: nothing can be stored for it, so a claim resting on it keeps its finding. An empty list when
    there is no Record or it cannot be read. `state`: what `cartoagent.notebook.status.load(root)` gave."""
    if not record:
        return []
    from cartoagent.notebook import layout, status
    root = Path(root).resolve()
    rp = root / record
    try:
        rec = json.loads(rp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(rec, dict):
        return []
    st = state or status.load(root)
    out, seen = [], set()
    for _, text, _, _ in status._basis(rec.get("inputs")):
        src = status._record_file(st, rec, rp.parent, text)
        if src is None:
            continue
        rel = layout.rel_to_root(root, src)
        if rel in seen or rel.startswith("/") or (len(rel) > 1 and rel[1] == ":"):
            continue
        seen.add(rel)
        from cartoagent import tools
        sha = tools.sha256_file(src)
        if sha:
            out.append({"path": rel, "sha256": sha})
    return out


def record_check(root, claim, note, by, now, state, cleared, key, tool=None, runbook=None):
    """Adds one entry for the claim `claim` (an id, or shapes.LEAD_ID) to claims.checked.json and returns it.

    `state` is what the claim rests on now: {"status", "wording_sha256", "numbers", "figures", "judgements"}
    (shapes.STATE_KEYS). A Judgement given without "basis" gets the basis files of its Record with their
    present hashes (`judgement_basis`); one given with "basis" is stored as given. `cleared` is the list of
    findings this re-check answers (their message is dropped); `key` the pending key the findings had in the
    last export; `now` the date as text; `by` "agent" or "user". Older entries are kept, oldest first. An
    entry by the user is stored and shown on the page but takes no Draft mark off (shapes.CLEARS_DRAFT), so
    its `cleared` list is stored empty whatever was given.

    Raises UserFixableError, and stores nothing, when the note is empty, `by` is not known, the state does not
    have its shape, or a finding is of a kind no re-check can clear (shapes.NOT_CLEARABLE)."""
    note = _who(claim, note, by, now)
    if isinstance(state, dict) and isinstance(state.get("judgements"), list):
        judgements, st = [], None
        for j in state["judgements"]:
            if isinstance(j, dict) and j.get("basis") is None and "path" in j and "sha256" in j:
                if j.get("record") and st is None:
                    from cartoagent.notebook import status
                    st = status.load(root)
                j = dict(j, record=j.get("record"), basis=judgement_basis(root, j.get("record"), st))
            judgements.append(j)
        state = dict(state, judgements=judgements)
    found = shapes.state_problems(state)
    stuck = [f for f in cleared or [] if isinstance(f, dict) and f.get("kind") in shapes.NOT_CLEARABLE]
    if stuck:
        found.append("a re-check cannot clear " + ", ".join(sorted({f"'{f['kind']}' ({f.get('what')})"
                                                                     for f in stuck}))
                     + ": run or fix the notebook, or reword the claim, then export again")
    if not isinstance(key, str) or not key:
        found.append("no key of the findings (it comes from the last `cartoagent report export`)")
    if found:
        raise UserFixableError(f"the re-check of claim {claim} was not stored: " + "; ".join(found))
    checked = load_checked(root)
    judgements = [{"path": j["path"], "sha256": j["sha256"], "record": j["record"],
                   "basis": [dict(b) for b in j["basis"]]} for j in state["judgements"]]
    entry = {"date": now, "by": by, "note": note,
             "status": state["status"], "wording_sha256": state["wording_sha256"],
             "numbers": {str(k): dict(v) for k, v in state["numbers"].items()},
             "figures": {str(k): dict(v) for k, v in state["figures"].items()},
             "judgements": judgements,
             # a check by the user is stored and shown, and clears nothing
             "cleared": [shapes.cleared(f) for f in cleared or []] if by in shapes.CLEARS_DRAFT else [],
             "pending_key": key,
             "tool": tool or _tool()}
    if runbook:                             # the Runbook the re-check was made in (`runbook check` compares it)
        entry["runbook"] = str(runbook)
    checked["claims"].setdefault(claim, {"checks": []})["checks"].append(entry)
    _write_checked(root, checked)
    return entry


def record_removed(root, claim, note, by, now):
    """Notes in claims.checked.json that the claim `claim` was taken out of claims.yaml on purpose, and
    returns the entry {"id", "date", "by", "note"}. The claim's earlier re-checks stay as its history. An entry
    by the user is stored but does not clear the finding `claim-removed` (`shapes.removed_ids(checked)`)."""
    note = _who(claim, note, by, now)
    checked = load_checked(root)
    entry = {"id": claim, "date": now, "by": by, "note": note}
    checked["removed"].append(entry)
    _write_checked(root, checked)
    return entry


__all__ = ["STATUSES", "load", "claim", "quoted", "unmatched", "load_checked", "judgement_basis", "record_check",
           "record_removed"]
