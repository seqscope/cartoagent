"""Labels store: every naming pass over the labels of one Model, kept beside its Names table.

    names/<alias>.<model>.labels.json = {
      "name":   "<alias>.<model>",
      "build":  "<16 hex>",                      # build_key(): what a label id points through
      "partitions": {"<layer>": "<16 hex>"},     # region kinds: the partition each region_<layer> id is cut from
      "ids":    {kind: [id, ...]},               # the ids a pass may name, per kind
      "passes": [{pass, independent, source, by, date, file}],
      "labels": {kind: {id: {label, confidence, evidence, pass, prev, history, checks, stale}}}}

Kinds: factor (a label K of the Model), region_<layer> (a region of a partition), domain (a fine domain).
history holds every merged pass, oldest first; checks holds independent checks, which never change the label; prev
is the label before the last relabel; stale marks a label whose meaning moved (a dependent of a combined or split
program) until a later pass sets it again.

The build key is a hash of the Dataset id, the Sample, the model id and the sha256 of the published model matrix
(and, for a region kind, of its partition file): a pass made against another build refuses, because its ids would
land on other factors or regions. merge() refuses unknown kinds or ids, empty labels and another name or build;
pass numbers must increase (independent checks are numbered on their own). Nothing is written when a merge refuses.

Notes (<stem>.notes.json): a person's own label and comment per item ({label, comment, t}); merge_notes() keeps,
per item, the note with the later t. `names merge STORE --labels <stem>.notes.json` turns their labels into a pass.

Ported from carto-ops cartoops/annotview.py (merge_labels, merge_notes, note_time, _load_labels, _build_id,
valid_ids, _strict, _dump); see PROVENANCE.tsv.
"""

import datetime as _dt
import hashlib
import json
import logging
import math
import os
import re
from pathlib import Path

from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

FIXED_KINDS = ("factor", "domain")
REGION_PREFIX = "region_"
NOTE_FIELDS = ("label", "comment", "t")
NOTE_MAX = 20000                 # characters per label or comment


def kind_ok(kind):
    return kind in FIXED_KINDS or (isinstance(kind, str) and kind.startswith(REGION_PREFIX)
                                   and len(kind) > len(REGION_PREFIX))


# ---------------------------------------------------------------- build keys

def file_sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def build_key(ds, model=None):
    """Build key of a Model's labels: sha256 over the Dataset id, the Sample, the model id and the contents of the
    published model matrix (cluster pseudobulk for a cell model), first 16 hex digits. A refit model gets another
    key. Without a model matrix the number of labels stands in (logged).

    A Model fitted jointly on a Multi-sample dataset (names.is_joint) has one key for every Sample: the Sample is
    left out and the Dataset id is the Multi-sample dataset's, however the Sample was opened. A per-Sample model and
    a single-sample Dataset keep the Sample in the key."""
    from cartoagent import names as N
    from cartoagent.dataset import canonical_layer_id
    lid = canonical_layer_id(model) if model else ds.model
    mid = ds.entry(lid[:-5] if lid and lid.endswith("-cell") else lid)["id"]
    joint = N.is_joint(ds, mid)
    ds_id = ((getattr(ds, "parent", None) or {}).get("id") or ds.id) if joint else ds.id
    h = hashlib.sha256()
    for part in (str(ds_id), "<joint>" if joint else str(ds.sample), mid):
        h.update(part.encode() + b"\0")
    p = ds.table_path(mid, "model")
    if p is not None:
        h.update(file_sha(p).encode())
    else:
        log.warning("%s/%s %s: no model matrix in the Catalog; the labels build key uses K only", ds.name,
                    ds.sample, mid)
        h.update(f"K={ds.n_factors(mid)}".encode())
    return h.hexdigest()[:16]


def partition_key(path):
    """Build key of a partition (a region file: GeoJSON, TSV ...): sha256 of its contents, 16 hex digits."""
    return file_sha(path)[:16]


# ---------------------------------------------------------------- JSON I/O (strict)

def _strict(v, where="$"):
    """JSON-safe (numpy to Python, sets to sorted lists), but a NaN / inf REFUSES instead of becoming null."""
    try:
        import numpy as np
    except ImportError:   # pragma: no cover
        np = None
    if isinstance(v, dict):
        return {str(k): _strict(x, f"{where}.{k}") for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_strict(x, f"{where}[{i}]") for i, x in enumerate(v)]
    if isinstance(v, (set, frozenset)):
        return sorted(_strict(x, where) for x in v)
    if np is not None:
        if isinstance(v, np.ndarray):
            return _strict(v.tolist(), where)
        if isinstance(v, np.generic):
            v = v.item()
    if isinstance(v, Path):
        return str(v)
    if isinstance(v, float) and not math.isfinite(v):
        raise UserFixableError(f"{where}: {v} is not finite (refused, not written as null)")
    return v


def _dump(path, obj):
    """Write JSON atomically (temp file + rename); a non-finite number refuses before anything is written."""
    txt = json.dumps(_strict(obj), allow_nan=False, indent=1, ensure_ascii=False)
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.tmp{os.getpid()}")
    try:
        tmp.write_text(txt + "\n", encoding="utf-8")
        os.replace(tmp, p)
    finally:
        tmp.unlink(missing_ok=True)
    return p


def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise UserFixableError(f"cannot read {path}: {e}") from e


# ---------------------------------------------------------------- the store

def _has_labels(labels):
    """True when any entry carries a label, history or checks (all are tied to ids)."""
    return any(isinstance(e, dict) and (e.get("label") or e.get("history") or e.get("checks"))
               for kind in (labels or {}).values() if isinstance(kind, dict) for e in kind.values())


def load(path, name=None, build=None):
    """The labels store at `path` (a new empty one when missing and `build` is given). A store of another build
    that holds labels refuses (exit 4): its ids would land on other factors or regions."""
    p = Path(path)
    if not p.is_file():
        if build is None:
            raise UserFixableError(f"{p}: no labels store (it is created by `names approve`, `annotate apply` "
                                   "or `labels.init`)")
        return {"name": name or _stem(p), "build": build, "partitions": {}, "ids": {}, "passes": [], "labels": {}}
    L = _read_json(p)
    if not isinstance(L, dict) or not isinstance(L.get("labels"), dict):
        raise UserFixableError(f"{p}: not a labels store ({{'name', 'build', 'labels'}})")
    if build is not None and L.get("build") != build and _has_labels(L["labels"]):
        raise UserFixableError(f"{p}: holds labels of build {L.get('build')!r}, not this build {build!r}: the model "
                               "was refitted or the Dataset changed, so label ids may mean other factors. Move the "
                               "file away (keep it as a record) and annotate again")
    L.setdefault("name", name or _stem(p))
    L.setdefault("partitions", {})
    L.setdefault("ids", {})
    L.setdefault("passes", [])
    if build is not None:
        L["build"] = build
    return L


def _load_same_build(path, build):
    """The store at `path`, which must be of `build` (a store of another build refuses even without labels: its
    ids may be another model's)."""
    L = load(path)
    if L.get("build") != build:
        raise UserFixableError(f"{path}: build {L.get('build')!r}, not the current build {build!r}: the model was "
                               "refitted or the Dataset changed, so label ids may mean other factors. Move the "
                               "file away (keep it as a record) and annotate again")
    return L


def _stem(p):
    n = Path(p).name
    return n[:-len(".labels.json")] if n.endswith(".labels.json") else Path(p).stem


def init(path, build, ids, name=None, partitions=None):
    """Create the store (or extend an existing one of the same build) with the ids each kind may name.
    ids: {kind: iterable of ids}; partitions: {layer: partition_key} for region_<layer> kinds. A region kind whose
    partition changed refuses while it holds labels. Returns the store dict (written)."""
    L = load(path, name=name, build=build)
    errs = [k for k in ids if not kind_ok(k)]
    if errs:
        raise UserFixableError(f"unknown kind(s) {errs}: allowed factor, domain, region_<layer>")
    for layer, key in (partitions or {}).items():
        kind = REGION_PREFIX + layer
        old = L["partitions"].get(layer)
        if old is not None and old != key and _has_labels({kind: L["labels"].get(kind) or {}}):
            raise UserFixableError(f"{path}: {kind} holds labels of partition {old!r}, not {key!r}: the regions "
                                   "changed. Move the file away (keep it as a record) and label the regions again")
        L["partitions"][layer] = key
    for kind, v in ids.items():
        L["ids"][kind] = sorted({str(i) for i in v}, key=_id_order)
    _dump(path, L)
    return L


def _id_order(s):
    return (0, int(s), "") if re.fullmatch(r"-?\d+", s) else (1, 0, s)


def valid_ids(store):
    """{kind: set of id strings} a pass may name."""
    return {k: {str(i) for i in v} for k, v in (store.get("ids") or {}).items()}


def last_pass(store, independent=False):
    """Highest pass number recorded (independent checks are counted on their own); 0 when none."""
    n = 0
    for p in store.get("passes") or []:
        if bool(p.get("independent")) == bool(independent):
            n = max(n, int(p.get("pass") or 0))
    key = "checks" if independent else "history"
    for kind in (store.get("labels") or {}).values():
        for e in (kind or {}).values():
            for s in (e or {}).get(key) or []:
                n = max(n, int(s.get("pass") or 0))
    return n


def next_pass(store, independent=False):
    return last_pass(store, independent) + 1


def _items_from(src, store, where):
    """{kind: {id: entry}} from a labels document, a notes document or a bare {kind: {id: entry}}."""
    if not isinstance(src, dict):
        raise UserFixableError(f"{where}: a JSON object")
    if "labels" in src or "notes" in src:
        for k in ("name", "build"):
            want = store.get(k)
            if src.get(k) is not None and want is not None and src[k] != want:
                raise UserFixableError(f"{where}: {k} {src[k]!r}, this store is {want!r}")
        if "labels" in src:
            return src["labels"]
        notes = src["notes"] if isinstance(src["notes"], dict) else {}
        items = {k: {i: e["label"] for i, e in ent.items() if isinstance(e, dict) and str(e.get("label") or "").strip()}
                 for k, ent in notes.items() if isinstance(ent, dict)}
        return {k: v for k, v in items.items() if v}
    return src


def merge(store_path, labels, pass_n, independent=False, by=None, source=None, today=None, build=None):
    """Merge a pass into the labels store. labels: a path or a dict: {"labels": {kind: {id: entry}}} with optional
    "name" and "build" (both must match), a notes document ({"notes": {kind: {id: {label, comment, t}}}}: its
    non-empty labels), or a bare {kind: {id: entry}}; entry = a label string or {label, confidence, evidence}.
    Every merge appends {pass, label, confidence, evidence[, by, date]} to the entry's history; a relabelled id
    keeps its previous label as prev; stale is cleared. independent=True records the pass under checks and leaves
    label, pass and prev as they are. Unknown kinds or ids, empty labels, another name or build, and a pass number
    that does not increase refuse (exit 4) and nothing is written. build: the current build key of the Dataset
    (build_key()); when given, a store of another build refuses too, even when the incoming file names no build.
    Returns {kind: "labelled / ids"}."""
    if isinstance(pass_n, bool) or not isinstance(pass_n, int) or pass_n < 1:
        raise UserFixableError(f"pass must be an integer >= 1, got {pass_n!r}")
    sp = Path(store_path)
    store = load(sp) if build is None else _load_same_build(sp, build)
    where = str(labels) if isinstance(labels, (str, Path)) else "labels"
    src = _read_json(labels) if isinstance(labels, (str, Path)) else labels
    items = _items_from(src, store, where)
    if not isinstance(items, dict) or not items:
        raise UserFixableError(f"{where}: no labels to merge")
    last = last_pass(store, independent)
    if pass_n <= last:
        what = "independent check" if independent else "pass"
        raise UserFixableError(f"{where}: {what} {pass_n} does not increase: the store already has {what} {last} "
                               f"(use {last + 1})")
    valid = valid_ids(store)
    errs = []
    for kind, ent in items.items():
        if kind not in valid:
            errs.append(f"unknown kind {kind!r} (allowed {sorted(valid)})")
            continue
        if not isinstance(ent, dict):
            errs.append(f"{kind}: an object of id -> label")
            continue
        bad = [i for i in ent if str(i) not in valid[kind]]
        if bad:
            errs.append(f"{kind}: unknown ids {bad[:6]}")
        for i, e in ent.items():
            lab = e if isinstance(e, str) else e.get("label") if isinstance(e, dict) else None
            if not isinstance(lab, str) or not lab.strip():
                errs.append(f"{kind} {i}: empty or missing label")
    if errs:
        raise UserFixableError(f"{where}: " + "; ".join(errs))
    date = today or _dt.date.today().isoformat()
    cov = {}
    for kind, ent in items.items():
        cur = store["labels"].setdefault(kind, {})
        for i, e in ent.items():
            e = {"label": e} if isinstance(e, str) else e
            c = cur.setdefault(str(i), {})
            step = {"pass": pass_n, "label": e["label"].strip(), "confidence": str(e.get("confidence", "")),
                    "evidence": str(e.get("evidence", ""))}
            if by:
                step["by"] = str(by)
                step["date"] = date
            if independent:
                c.setdefault("checks", []).append(step)
                continue
            if c.get("label") and c["label"] != step["label"]:
                c["prev"] = c["label"]
            c.setdefault("history", []).append(step)
            c.update(label=step["label"], confidence=step["confidence"], evidence=step["evidence"], stale=False,
                     **{"pass": pass_n})
        cov[kind] = f"{sum(1 for v in cur.values() if v.get('label'))} / {len(valid[kind])}"
    rec = {"pass": pass_n, "independent": bool(independent), "source": source or "", "date": date}
    if by:
        rec["by"] = str(by)
    if isinstance(labels, (str, Path)):
        rec["file"] = Path(labels).name
    store["passes"].append(rec)
    _dump(sp, store)
    log.info("merged %s %d into %s: %s", "independent check" if independent else "pass", pass_n, sp, cov)
    return cov


def mark_stale(store_path, kind, ids, reason=""):
    """Mark labels whose meaning moved (e.g. dependents of a combined or split program) stale; a later pass that
    sets them clears it. Unknown ids refuse. Returns the ids marked."""
    sp = Path(store_path)
    store = load(sp)
    valid = valid_ids(store)
    if kind not in valid:
        raise UserFixableError(f"{sp}: unknown kind {kind!r}")
    ids = [str(i) for i in ids]
    bad = [i for i in ids if i not in valid[kind]]
    if bad:
        raise UserFixableError(f"{sp}: {kind}: unknown ids {bad[:6]}")
    cur = store["labels"].setdefault(kind, {})
    for i in ids:
        e = cur.setdefault(i, {})
        e["stale"] = True
        if reason:
            e["stale_reason"] = reason
    _dump(sp, store)
    return ids


def current(store, kind="factor"):
    """{id: label} of the current labels of one kind."""
    return {i: e["label"] for i, e in ((store.get("labels") or {}).get(kind) or {}).items()
            if isinstance(e, dict) and e.get("label")}


# ---------------------------------------------------------------- notes

def note_time(t):
    """The UTC datetime of a note's `t`: ISO 8601 with a date and time (a `Z` or an offset; no zone = UTC).
    Else UserFixableError."""
    if not isinstance(t, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d(:\d\d(\.\d+)?)?(Z|[+-]\d\d:\d\d)?", t):
        raise UserFixableError(f"t {t!r} is not an ISO 8601 date and time")
    v = _dt.datetime.fromisoformat(t.replace("Z", "+00:00"))
    return (v if v.tzinfo else v.replace(tzinfo=_dt.timezone.utc)).astimezone(_dt.timezone.utc)


def merge_notes(store_path, incoming, notes_file=None):
    """Merge a person's page notes into <stem>.notes.json = {"name", "build", "notes": {kind: {id: {label, comment,
    t}}}}. Per entry the later t (compared as UTC times) wins, so two open pages never undo each other. Another
    name or build, unknown kinds or ids, other fields, non-strings, a t that is not a date and time, over-long text
    and a notes file that is not a notes document refuse (exit 4) and nothing is written. Returns the document."""
    from cartoagent.names import notes_path
    sp = Path(store_path)
    store = load(sp)
    if not isinstance(incoming, dict) or not isinstance(incoming.get("notes"), dict):
        raise UserFixableError('notes: {"name", "build", "notes": {kind: {id: {label, comment, t}}}}')
    for k in ("name", "build"):
        if incoming.get(k) != store.get(k):
            raise UserFixableError(f"notes: {k} {incoming.get(k)!r}, this store is {store.get(k)!r}")
    valid, errs = valid_ids(store), []
    for kind, ent in incoming["notes"].items():
        if kind not in valid or not isinstance(ent, dict):
            errs.append(f"unknown kind {kind!r}")
            continue
        for i, e in ent.items():
            if str(i) not in valid[kind]:
                errs.append(f"{kind}: unknown id {i!r}")
            elif not isinstance(e, dict) or set(e) - set(NOTE_FIELDS) or not isinstance(e.get("t"), str) or \
                    any(not isinstance(e.get(f, ""), str) or len(e.get(f, "")) > NOTE_MAX for f in NOTE_FIELDS):
                errs.append(f"{kind} {i}: an entry is {{label, comment, t}} strings, t required, text <= {NOTE_MAX} "
                            "chars")
            else:
                try:
                    note_time(e["t"])
                except UserFixableError as x:
                    errs.append(f"{kind} {i}: {x}")
    if errs:
        raise UserFixableError("notes: " + "; ".join(errs[:8]))
    p = Path(notes_file) if notes_file else notes_path(sp)
    cur = {"name": store["name"], "build": store["build"], "notes": {}}
    if p.is_file():
        old = _read_json(p)
        if not isinstance(old, dict) or not isinstance(old.get("notes", {}), dict):
            raise UserFixableError(f"{p}: not a notes file ({{'name', 'build', 'notes'}}): move it away")
        if old.get("build") != store["build"]:
            raise UserFixableError(f"{p}: notes of build {old.get('build')!r}, not {store['build']!r}: move it away "
                                   "(keep it as a record)")
        cur["notes"] = old.get("notes", {})

    def when(e):
        try:
            return note_time(e.get("t"))
        except (UserFixableError, AttributeError):
            return None                           # a stored entry without a valid time loses to any timed edit
    for kind, ent in incoming["notes"].items():
        have = cur["notes"].setdefault(kind, {})
        for i, e in ent.items():
            prev = when(have[str(i)]) if isinstance(have.get(str(i)), dict) else None
            if prev is None or note_time(e["t"]) >= prev:
                have[str(i)] = {f: e.get(f, "") for f in NOTE_FIELDS}
    _dump(p, cur)
    return cur
