"""The words of a Report.

`summary/claims.yaml` holds everything a person or the agent wrote: the title, the lead text, the context, the
claims with their status, the sections, the questions, and the title, caption and group of each figure. It
names no file and no number source; the cells of the Report notebook do that. It is a Judgement file: no run
writes it. The shape is written in `cartoagent.report.shapes`.

    load(path, problems=None)            claims.yaml as a dict, checked and brought to one form
    quoted(claims, claim_id)             the numbers, figures and claims a claim (or the lead text) quotes
    unmatched(claims, numbers, figures)  quoted ids that no cell gives, and `figures:` entries for no cell
    judgement_basis(root, record)        the files a Judgement was made from, with their hashes as they are now

Nothing here runs a notebook, reads a result table or writes a page.
"""

import json
from pathlib import Path

import yaml

from cartoagent.errors import UserFixableError
from cartoagent.report import shapes
from cartoagent.report.spec import (CLAIM_PAGE_KEYS, QUESTION_PAGE_KEYS, REF_RE, STATUSES, normalize_status,
                                    normalize_strength, page_parts)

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

    The optional parts of the page (`cartoagent.report.spec`: PAGE_KEYS) are in the one form `spec.page_parts`
    gives: kicker and source text or None, key_counts [{value, label}], introduction {question, approach,
    follows}, terms [{term, meaning}], limits [text]. A claim holds glance, strength, figure, look or crop, and
    a question prompt or settles, only when the file gives them.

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
    out.update(page_parts(raw))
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
        for k in CLAIM_PAGE_KEYS:                           # only when given: an earlier file gives what it gave
            if c.get(k) is not None:
                n[k] = normalize_strength(c[k]) if k == "strength" else str(c[k])
        out["claims"].append(n)
    out["questions"] = []
    for i, q in enumerate(_as_list(raw.get("questions"))):
        if isinstance(q, str):
            q = {"text": q}
        if not isinstance(q, dict) or not q.get("text"):
            continue
        out["questions"].append({"id": str(q.get("id") or f"q{i + 1}"), "text": str(q["text"]),
                                 "claim": str(q["claim"]) if q.get("claim") is not None else None,
                                 **{k: str(q[k]) for k in QUESTION_PAGE_KEYS if q.get(k) is not None}})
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
    {{item:ID}} and {{claim:ID}} in its statement, interpretation, caveats, next, evidence notes, glance and
    look, plus its evidence entries and the figure shown under it (`figure:`). With `claim_id` shapes.LEAD_ID
    the same for the lead text, the sections, the questions, the introduction, the terms, the limits and the
    source line. Each id once, in the order met."""
    out = {"numbers": [], "figures": [], "claims": []}
    if claim_id == shapes.LEAD_ID:
        texts = [claims.get("lead")]
        for s in claims.get("sections") or []:
            texts += [s.get("title"), s.get("text")]
        for q in claims.get("questions") or []:
            texts += [q.get("text"), q.get("settles")]
        texts += [claims.get("source")] + list((claims.get("introduction") or {}).values())
        for k in claims.get("key_counts") or []:
            texts += [k.get("value"), k.get("label")]
        texts += [t.get("meaning") for t in claims.get("terms") or []] + list(claims.get("limits") or [])
    else:
        c = claim(claims, claim_id)
        if c is None:
            raise KeyError(f"no claim '{claim_id}' in claims.yaml")
        texts = [c.get("statement"), c.get("interpretation")] + list(c.get("caveats") or []) \
            + list(c.get("next") or []) + [c.get("glance"), c.get("look")]
        if c.get("figure") is not None:
            out["figures"].append(str(c["figure"]))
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


# ------------------------------------------------------------------------------------------------ Judgement files

def judgement_basis(root, record, state=None):
    """The files a Judgement was made from, as [{"path", "sha256"}] with the hash each file has NOW: every
    input that the Judgement's Record (`record`, relative to the Runbook) stores with a sha256, the same
    inputs `status.judgements_older` compares. A file that is not on disk, or lies outside the Runbook, is
    left out. An empty list when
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


__all__ = ["STATUSES", "load", "claim", "quoted", "unmatched", "judgement_basis"]
