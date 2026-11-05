"""Round history for `cartoagent report`: one snapshot per round, and the diff against the previous round.

`<history_dir>/round-NNN.json` holds the resolved claims (id, title, status, statement), numbers
(label, value, display), item ids and questions of that round; `round-NNN.spec.yaml` is the spec as
written. Rebuilding the same round overwrites its snapshot. The diff baseline is the latest
snapshot with a smaller round number.
"""

import json
import re
import shutil
from pathlib import Path

_SNAP_RE = re.compile(r"^round-(\d+)\.json$")


def snapshot(spec, numbers, round_no, date):
    return {
        "round": round_no,
        "date": date,
        "title": spec.title,
        "claims": [{"id": c["id"], "title": c["title"], "status": c["status"],
                    "statement": str(c.get("statement") or "").strip()} for c in spec.claims],
        "numbers": {k: {"label": v["label"], "value": v["value"], "display": v["display"]}
                    for k, v in numbers.items()},
        "items": {it["id"]: str(it.get("title") or "") for it in spec.items},
        "questions": [str(q["text"]).strip() for q in spec.questions],
    }


def list_snapshots(history_dir):
    """[(round, path)] sorted by round."""
    d = Path(history_dir)
    if not d.is_dir():
        return []
    out = []
    for p in d.iterdir():
        m = _SNAP_RE.match(p.name)
        if m:
            out.append((int(m.group(1)), p))
    return sorted(out)


def load_snapshots(history_dir):
    snaps = []
    for _, p in list_snapshots(history_dir):
        try:
            snaps.append(json.loads(p.read_text()))
        except (OSError, json.JSONDecodeError):
            continue
    return snaps


def _content(s):
    return {k: s.get(k) for k in ("title", "claims", "numbers", "items", "questions")}


def choose_round(spec_round, snap, history):
    """The spec's round if given; else the latest round when nothing changed, else latest + 1."""
    if spec_round is not None:
        return int(spec_round)
    if not history:
        return 1
    latest = history[-1]
    same = json.dumps(_content(latest), sort_keys=True, default=str) == \
        json.dumps(_content(dict(snap, round=latest["round"])), sort_keys=True, default=str)
    return latest["round"] if same else latest["round"] + 1


def previous(history, round_no):
    prior = [s for s in history if s.get("round", 0) < round_no]
    return prior[-1] if prior else None


def save(history_dir, snap, spec_path):
    d = Path(history_dir)
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"round-{snap['round']:03d}.json"
    p.write_text(json.dumps(snap, indent=2, default=str) + "\n")
    sp = d / f"round-{snap['round']:03d}.spec.yaml"
    shutil.copyfile(spec_path, sp)
    return [p, sp]


def _numeric(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def diff(prev, cur):
    """Structured diff of two snapshots (prev may be None)."""
    if prev is None:
        return None
    pc = {c["id"]: c for c in prev.get("claims", [])}
    cc = {c["id"]: c for c in cur.get("claims", [])}
    d = {"from_round": prev.get("round"), "from_date": prev.get("date"),
         "claims_added": [cc[k] for k in cc if k not in pc],
         "claims_removed": [pc[k] for k in pc if k not in cc],
         "status_changed": [], "statement_changed": [], "title_changed": [],
         "numbers_added": [], "numbers_removed": [], "numbers_changed": [],
         "items_added": [], "items_removed": [], "questions_added": [], "questions_removed": []}
    for k in cc:
        if k not in pc:
            continue
        a, b = pc[k], cc[k]
        if a.get("status") != b.get("status"):
            d["status_changed"].append({"id": k, "title": b["title"], "from": a.get("status"), "to": b["status"]})
        if a.get("statement", "") != b.get("statement", ""):
            d["statement_changed"].append({"id": k, "title": b["title"], "from": a.get("statement", ""),
                                           "to": b.get("statement", "")})
        if a.get("title") != b.get("title"):
            d["title_changed"].append({"id": k, "from": a.get("title"), "to": b.get("title")})
    pn, cn = prev.get("numbers", {}), cur.get("numbers", {})
    for k, v in cn.items():
        if k not in pn:
            d["numbers_added"].append(dict(v, id=k))
        elif str(pn[k].get("value")) != str(v.get("value")):
            a, b = _numeric(pn[k].get("value")), _numeric(v.get("value"))
            d["numbers_changed"].append(dict(id=k, label=v.get("label"), from_display=pn[k].get("display"),
                                             to_display=v.get("display"),
                                             delta=(b - a) if a is not None and b is not None else None))
    d["numbers_removed"] = [dict(v, id=k) for k, v in pn.items() if k not in cn]
    pi, ci = prev.get("items", {}), cur.get("items", {})
    d["items_added"] = [{"id": k, "title": v} for k, v in ci.items() if k not in pi]
    d["items_removed"] = [{"id": k, "title": v} for k, v in pi.items() if k not in ci]
    pq, cq = prev.get("questions", []), cur.get("questions", [])
    d["questions_added"] = [q for q in cq if q not in pq]
    d["questions_removed"] = [q for q in pq if q not in cq]
    d["n_changes"] = sum(len(v) for k, v in d.items() if isinstance(v, list))
    return d
