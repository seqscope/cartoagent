"""Names tables: a Runbook's own names for the labels (Factors) of one Model, with a label status per row.

    names/<alias>.<model>.tsv            K  name  status  evidence_top_genes  evidence_source  note
    names/<alias>.<sample>.<model>.tsv   the same, for a per-Sample cell model of a Multi-sample dataset

A Model fitted jointly on a Multi-sample dataset has one Sample-independent table (its Factors mean the same in
every Sample); a Model fitted on one Sample alone keeps a per-Sample table.

- status is draft, approved or rejected (any letter case: the earlier analysis wrote DRAFT). Older 5-column tables without
  evidence_source are read as is.
- runbook.yaml wires the tables in: `names: {<alias>: {<model>: names/<alias>.<model>.tsv}}`. A key
  '<alias>/<sample>' holds the tables of per-Sample cell models (their cluster K differ between Samples); a model
  key '<cm>' also covers the layer '<cm>-cell' (the same clusters), and '<cm>-cell' covers '<cm>'.
- A name reaches outputs by this precedence (resolve()): --names LAYER:TSV > the Runbook's approved rows (draft rows
  only with --draft-names) > the Catalog's manual alias > the Catalog's AI alias (alias_ai, DRAFT by nature) > K.
  Rejected rows never apply. A row applied from a Names table keeps its status, so outputs can say "draft names".

`approve` and `reject` edit only the rows they name: every other line of the file stays byte for byte.
The matching labels store (cartoagent.labels) sits beside the table: names/<alias>.<model>.labels.json.
"""

import datetime as _dt
import logging
import os
import re
from pathlib import Path

import pandas as pd

from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

COLUMNS = ("K", "name", "status", "evidence_top_genes", "evidence_source", "note")
REQUIRED = ("K", "name", "status")
STATUSES = ("draft", "approved", "rejected")
# label sources, in increasing precedence (resolve())
SOURCES = ("K", "alias_ai", "catalog_alias", "runbook", "override")
SOURCE_HELP = {"K": "no name: the label number", "alias_ai": "Catalog AI alias (cartloader annotate_bulk_de_with_ai; "
               "DRAFT)", "catalog_alias": "Catalog manual alias", "runbook": "the Runbook's Names table",
               "override": "--names LAYER:TSV"}
EXPORT_FORMATS = {
    # CartoScope's Upload Alias input (the alias TSV validated by the earlier alias upload)
    "cartoscope-alias": ("index", "alias"),
    # cartloader's manual alias table (the Catalog `alias` key, e.g. <model>-alias.tsv)
    "cartloader-alias": ("Name", "Alias"),
}


# ---------------------------------------------------------------- ids

def _model_of(layer):
    """Model id of a layer id (any spelling): 'xeniumranger-cell' -> 'xeniumranger', 't12_f48' -> 't12-f48'."""
    from cartoagent.dataset import canonical_layer_id
    lid = canonical_layer_id(layer)
    return lid[:-len("-cell")] if lid.endswith("-cell") else lid


def table_filename(alias, model, sample=None):
    """'<alias>.<model>.tsv', or '<alias>.<sample>.<model>.tsv' for a per-Sample cell model."""
    return f"{alias}.{sample}.{_model_of(model)}.tsv" if sample else f"{alias}.{_model_of(model)}.tsv"


def store_path(table):
    """The labels store beside a Names table: names/<stem>.labels.json."""
    t = Path(table)
    return t.with_name(t.name[:-len(".tsv")] + ".labels.json" if t.name.endswith(".tsv") else t.name + ".labels.json")


def notes_path(store):
    """The notes file beside a labels store: names/<stem>.notes.json."""
    s = Path(store)
    stem = s.name[:-len(".labels.json")] if s.name.endswith(".labels.json") else s.stem
    return s.with_name(stem + ".notes.json")


# ---------------------------------------------------------------- reading

def _split(line):
    return line.rstrip("\r\n").split("\t")


def parse(path):
    """(rows, problems) of a Names table. rows: [{K, name, status, evidence_top_genes, evidence_source, note, line}]
    with K an int (None when not an integer) and status lowercased; problems: [(line or None, message)]: missing
    columns, a K that is not an integer >= 0, a duplicate K, an unknown status. Blank and '#' lines are skipped."""
    p = Path(path)
    try:
        lines = p.read_text(encoding="utf-8").splitlines()
    except OSError as e:
        raise UserFixableError(f"cannot read the Names table {p}: {e}") from e
    problems, rows = [], []
    body = [(i, ln) for i, ln in enumerate(lines, 1) if ln.strip() and not ln.startswith("#")]
    if not body:
        return rows, [(None, "empty: no header line")]
    hline, header = body[0][0], [h.strip() for h in _split(body[0][1])]
    miss = [c for c in REQUIRED if c not in header]
    if miss:
        return rows, [(hline, f"missing column(s) {', '.join(miss)}; a Names table has {' '.join(COLUMNS)}")]
    idx = {c: header.index(c) for c in header}
    seen = {}
    for i, ln in body[1:]:
        f = _split(ln)
        f += [""] * (len(header) - len(f))
        row = {c: (f[idx[c]].strip() if c in idx else "") for c in COLUMNS}
        row.update({c: f[j].strip() for c, j in idx.items() if c not in row})
        k = row["K"]
        row["K"] = int(k) if re.fullmatch(r"\d+", k) else None
        if row["K"] is None:
            problems.append((i, f"K {k!r} is not an integer >= 0"))
        elif row["K"] in seen:
            problems.append((i, f"duplicate K {row['K']} (first on line {seen[row['K']]})"))
        else:
            seen[row["K"]] = i
        st = row["status"].lower()
        if st not in STATUSES:
            problems.append((i, f"status {row['status']!r} is not one of {', '.join(STATUSES)}"))
        row["status"] = st
        row["line"] = i
        rows.append(row)
    return rows, problems


def read_table(path):
    """A Names table as a DataFrame (columns COLUMNS plus any extra ones, K int, status lowercase). Raises
    UserFixableError (exit 4) on missing columns, a bad K, a duplicate K or an unknown status."""
    rows, problems = parse(path)
    if problems:
        raise UserFixableError(f"Names table {path}: " + "; ".join(
            (f"line {ln}: {m}" if ln else m) for ln, m in problems[:8]))
    df = pd.DataFrame(rows, columns=list(COLUMNS) + sorted({c for r in rows for c in r} - set(COLUMNS) - {"line"}))
    df["K"] = df["K"].astype(int) if len(df) else df["K"]
    return df.reset_index(drop=True)


def applied_rows(path, draft=False):
    """{K: (name, status)} of the rows a Names table contributes: approved rows, plus draft rows when `draft`;
    rejected rows and empty names never."""
    df = read_table(path)
    keep = ("approved", "draft") if draft else ("approved",)
    return {int(r.K): (str(r.name), r.status) for r in df.itertuples(index=False)
            if r.status in keep and str(r.name).strip()}


def write_table(rows, path):
    """Write a new Names table (COLUMNS order; extra keys after them). rows: DataFrame or list of dicts. Existing
    tables are edited with approve / reject / propose instead, which keep other rows byte for byte."""
    df = pd.DataFrame(rows)
    for c in COLUMNS:
        if c not in df.columns:
            df[c] = ""
    extra = [c for c in df.columns if c not in COLUMNS and c != "line"]
    df = df[list(COLUMNS) + extra].fillna("")
    bad = sorted(set(df["status"].astype(str).str.lower()) - set(STATUSES))
    if bad:
        raise UserFixableError(f"status must be one of {', '.join(STATUSES)}, got {', '.join(bad)}")
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    text = "\t".join(df.columns) + "\n" + "".join(
        "\t".join(_cell(v) for v in r) + "\n" for r in df.itertuples(index=False))
    _atomic_write(p, text)
    return p


def _cell(v):
    return str(v).replace("\t", " ").replace("\n", " ").strip()


def _atomic_write(p, text):
    tmp = p.with_name(f"{p.name}.tmp{os.getpid()}")
    tmp.write_bytes(text.encode("utf-8"))          # bytes: line endings are written exactly as given
    os.replace(tmp, p)


def _raw(p):
    """The text of a file with its line endings kept (read_text would turn CRLF into LF)."""
    try:
        return Path(p).read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise UserFixableError(f"cannot read the Names table {p}: {e}") from e


def _eol(text):
    """The line ending a file uses: CRLF when its first line ends with one, else LF."""
    i = text.find("\n")
    return "\r\n" if i > 0 and text[i - 1] == "\r" else "\n"


# ---------------------------------------------------------------- editing single rows

def _edit_rows(path, ks, fn):
    """Apply fn(fields dict) -> fields dict to the rows whose K is in `ks`; every other line stays byte for byte.
    Returns the K actually edited."""
    p = Path(path)
    rows, problems = parse(p)
    if problems:
        raise UserFixableError(f"Names table {p}: fix it first: " + "; ".join(
            (f"line {ln}: {m}" if ln else m) for ln, m in problems[:8]))
    lines = _raw(p).splitlines(keepends=True)
    body = [i for i, ln in enumerate(lines) if ln.strip() and not ln.startswith("#")]
    header = [h.strip() for h in _split(lines[body[0]])]
    by_line = {r["line"]: r for r in rows}
    done = []
    for i in body[1:]:
        r = by_line.get(i + 1)
        if r is None or r["K"] not in ks:
            continue
        f = _split(lines[i])
        f += [""] * (len(header) - len(f))
        cur = {c: f[j] for j, c in enumerate(header)}
        new = fn(dict(cur))
        if new is None:
            continue
        end = "\r\n" if lines[i].endswith("\r\n") else ("\n" if lines[i].endswith("\n") else "")
        lines[i] = "\t".join(_cell(new.get(c, "")) if new.get(c) != cur.get(c) else cur.get(c, "")
                             for c in header) + end
        done.append(r["K"])
    if done:
        _atomic_write(p, "".join(lines))
    return done


def _append_note(note, text):
    note = (note or "").strip()
    return f"{note}; {text}" if note else text


def _parse_ks(ks):
    if isinstance(ks, str):
        out = []
        for part in ks.split(","):
            part = part.strip()
            if not part:
                continue
            m = re.fullmatch(r"(\d+)-(\d+)", part)
            if m:
                out += list(range(int(m.group(1)), int(m.group(2)) + 1))
            elif part.isdigit():
                out.append(int(part))
            else:
                raise UserFixableError(f"--k expects a comma list of label numbers (e.g. 0,3,5 or 2-4), got {part!r}")
        return out
    return [int(k) for k in ks]


def set_status(path, ks, status, by, note=None, today=None):
    """Set `status` (approved | rejected) on the rows K in `ks`, appending '<status> <date> by <who>[: note]' to
    their note. ks: list of K or 'all' (every draft row). Rows not named are never touched. Rows already in that
    status, rows not in the table and (for approve) rows with an empty name refuse with exit 4 before anything is
    written. Returns {K: name} of the edited rows."""
    ks, names = plan_status(path, ks, status, by)
    date = today or _dt.date.today().isoformat()
    stamp = f"{status} {date} by {str(by).strip()}" + (f": {note.strip()}" if note and note.strip() else "")

    def fn(f):
        f["status"] = status
        if "note" in f:
            f["note"] = _append_note(f.get("note"), stamp)
        return f
    if "note" not in _header(path):
        log.warning("%s has no note column: the decision is recorded in the labels store only", path)
    _edit_rows(path, set(ks), fn)
    return names


def plan_status(path, ks, status, by, recorded=None):
    """The checks of set_status without writing: ([K], {K: name}) or UserFixableError. recorded: {K: label} the
    labels store holds (approve with a store). When given, a row that is already approved but missing from the
    store, or recorded there under another name, is accepted: the caller records it in the store and leaves the
    row as it is (approvals made by hand, or with --no-store). A row approved and recorded with its name refuses."""
    if status not in ("approved", "rejected"):
        raise UserFixableError(f"status must be approved or rejected, got {status!r}")
    if not str(by or "").strip():
        raise UserFixableError("--by is required: who decided (the user's name)")
    rows, problems = parse(path)
    if problems:
        raise UserFixableError(f"Names table {path}: fix it first: " + "; ".join(
            (f"line {ln}: {m}" if ln else m) for ln, m in problems[:8]))
    have = {r["K"]: r for r in rows}
    if ks == "all":
        ks = [r["K"] for r in rows if r["status"] == "draft"]
        if not ks:
            raise UserFixableError(f"{path}: no draft rows to {status[:-1]}")
    ks = list(dict.fromkeys(_parse_ks(ks)))
    if not ks:
        raise UserFixableError("no rows given: pass --k K[,K..]" + (" or --all" if status == "approved" else ""))
    errs = []
    for k in ks:
        r = have.get(k)
        if r is None:
            errs.append(f"K {k} is not in the table")
        elif r["status"] == status:
            if recorded is None:
                errs.append(f"K {k} is already {status}")
            elif str(recorded.get(str(k)) or "").strip() == r["name"].strip():
                errs.append(f"K {k} is already {status} and recorded in the labels store")
        elif status == "approved" and not r["name"].strip():
            errs.append(f"K {k} has no name")
    if errs:
        raise UserFixableError(f"{path}: " + "; ".join(errs))
    return ks, {k: have[k]["name"] for k in ks}


def _header(path):
    for ln in _raw(path).splitlines():
        if ln.strip() and not ln.startswith("#"):
            return [h.strip() for h in _split(ln)]
    return []


def propose(path, proposals, source="", today=None):
    """Merge proposed names into a Names table (created when missing) with status draft. proposals: {K: name or
    {name, evidence_top_genes, evidence_source, note}}. Draft rows are replaced, new K are appended; an approved
    or rejected row is never overwritten: a differing proposal goes into its note. Other rows stay byte for byte.
    Returns {"added": [K], "updated": [K], "kept": [K]}."""
    p = Path(path)
    props = {int(k): ({"name": v} if isinstance(v, str) else dict(v)) for k, v in proposals.items()}
    if not p.exists():
        write_table([{"K": k, "status": "draft", **{c: v.get(c, "") for c in COLUMNS if c not in ("K", "status")}}
                     for k, v in sorted(props.items())], p)
        return {"added": sorted(props), "updated": [], "kept": []}
    rows, _ = parse(p)
    have = {r["K"]: r for r in rows}
    out = {"added": [], "updated": [], "kept": []}
    date = today or _dt.date.today().isoformat()

    def fn(f):
        k = int(f["K"])
        v = props[k]
        if have[k]["status"] == "draft":
            for c in COLUMNS:
                if c in v and c in f and c not in ("K", "status"):
                    f[c] = str(v[c])
            out["updated"].append(k)
            return f
        out["kept"].append(k)
        if v.get("name") and v["name"].strip() != have[k]["name"].strip() and "note" in f:
            f["note"] = _append_note(f.get("note"), f"proposed {date}{' by ' + source if source else ''}: {v['name']}")
            return f
        return None
    _edit_rows(p, set(props) & set(have), fn)
    new = sorted(set(props) - set(have))
    if new:
        header = _header(p)
        text = _raw(p)
        eol = _eol(text)
        if text and not text.endswith("\n"):
            text += eol
        for k in new:
            v = dict(props[k], K=k, status="draft")
            text += "\t".join(_cell(v.get(c, "")) for c in header) + eol
        _atomic_write(p, text)
        out["added"] = new
    return out


# ---------------------------------------------------------------- export

def export(path, fmt, out, draft=False):
    """Write a local alias file from a Names table: approved rows (draft rows too with `draft`); rejected rows and
    empty names are left out. fmt: 'cartoscope-alias' (index alias) or 'cartloader-alias' (Name Alias). Nothing is
    uploaded. Returns {out, format, rows, left_out: [K]}."""
    if fmt not in EXPORT_FORMATS:
        raise UserFixableError(f"--format must be one of {', '.join(EXPORT_FORMATS)}, got {fmt!r}")
    df = read_table(path)
    use = applied_rows(path, draft=draft)
    left = sorted(int(k) for k in df["K"] if int(k) not in use)
    kc, vc = EXPORT_FORMATS[fmt]
    o = Path(out)
    o.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(o, f"{kc}\t{vc}\n" + "".join(f"{k}\t{_cell(use[k][0])}\n" for k in sorted(use)))
    if left:
        log.warning("%s: K %s left out of %s (not approved%s)", path, ",".join(map(str, left)), o,
                    "" if draft else "; --draft adds draft rows")
    return {"out": str(o), "format": fmt, "rows": len(use), "left_out": left,
            "draft_rows": sorted(k for k, (_, s) in use.items() if s == "draft")}


# ---------------------------------------------------------------- runbook.yaml `names:`

def parse_names_map(meta, folder=None):
    """({key: {model: Path}}, problems) from runbook.yaml `names:`. key: an Alias or '<alias>/<sample>'; model ids
    are canonical ('-cell' kept as written); paths are relative to the Runbook folder."""
    raw = (meta or {}).get("names")
    if raw in (None, {}):
        return {}, []
    if not isinstance(raw, dict):
        return {}, ["names must map Alias -> {model: names/<alias>.<model>.tsv}"]
    from cartoagent.dataset import canonical_layer_id
    out, problems = {}, []
    for key, models in raw.items():
        if not isinstance(models, dict):
            problems.append(f"names.{key} must map model -> names/<alias>.<model>.tsv")
            continue
        for m, rel in models.items():
            if not isinstance(rel, str) or not rel.strip():
                problems.append(f"names.{key}.{m}: expected a path to a Names table")
                continue
            p = Path(os.path.expanduser(rel.strip()))
            if folder is not None and not p.is_absolute():
                p = Path(folder) / p
            out.setdefault(str(key), {})[canonical_layer_id(str(m))] = p
    return out, problems


def lookup(names_map, keys, sample, layer, per_sample=False):
    """Path of the Names table for `layer` under the first matching key, or None. keys: the Dataset's Alias and
    id; '<key>/<sample>' is tried first. per_sample: the layer belongs to a per-Sample cell model, so only the
    '<key>/<sample>' entries apply."""
    if not names_map:
        return None
    mid = _model_of(layer)
    cands = [f"{k}/{sample}" for k in keys if k and sample] + ([] if per_sample else [k for k in keys if k])
    for key in cands:
        for m, p in (names_map.get(key) or {}).items():
            if _model_of(m) == mid:
                return p
    if per_sample:
        for key in keys:
            if key and any(_model_of(m) == mid for m in (names_map.get(key) or {})):
                log.warning("runbook names: %s/%s is a per-Sample cell model; its Names table must be keyed "
                            "'%s/%s' in runbook.yaml names: (the '%s' entry is not applied)", key, mid, key, sample,
                            key)
                break
    return None


def parse_overrides(items):
    """--names LAYER:TSV items -> {model id: Path}. A later item for the same model wins."""
    out = {}
    for it in items or []:
        if isinstance(it, (tuple, list)):
            layer, path = it
        else:
            layer, sep, path = str(it).partition(":")
            if not sep or not layer.strip() or not path.strip():
                raise UserFixableError(f"--names expects LAYER:TSV (e.g. t12-f48:names/kid.t12-f48.tsv), got {it!r}")
        p = Path(os.path.expanduser(str(path).strip()))
        if not p.is_file():
            raise UserFixableError(f"--names {it}: no such file {p}")
        out[_model_of(str(layer).strip())] = p
    return out


# ---------------------------------------------------------------- resolving names

def resolve(ds, layer=None, overrides=None, draft=False):
    """{K: (name, source, status)} for every K of a layer. Sources in order of precedence: 'override' (--names),
    'runbook' (the Runbook's Names table; approved rows, draft rows only with `draft`), 'catalog_alias' (manual
    alias, status 'published'), 'alias_ai' (AI alias, status 'draft'), 'K' (status None). overrides: {layer: TSV}
    or --names items."""
    lid = layer or ds.model
    if lid is None:
        ds.entry(None)   # several models: AmbiguousError with the choices
    mid = _model_of(lid)
    n = ds.n_factors(mid)
    out = {k: (str(k), "K", None) for k in range(n)}
    cat = ds.catalog_aliases(mid)
    for k, v in cat["alias_ai"].items():
        if 0 <= k < n:
            out[k] = (v, "alias_ai", "draft")
    for k, v in cat["alias"].items():
        if 0 <= k < n:
            out[k] = (v, "catalog_alias", "published")
    tables = []
    rb = runbook_table(ds, lid)
    if rb is not None:
        tables.append((rb, "runbook"))
    ov = overrides if isinstance(overrides, dict) else parse_overrides(overrides)
    ov = {_model_of(k): Path(v) for k, v in (ov or {}).items()}
    if mid in ov:
        tables.append((ov[mid], "override"))
    for path, source in tables:
        if not Path(path).is_file():
            raise UserFixableError(f"{ds.name}: the Names table for {mid} ({source}) is missing: {path}")
        rows = applied_rows(path, draft=draft)
        extra = sorted(k for k in rows if not 0 <= k < n)
        if extra:
            log.warning("%s: K %s not in %s (K = %d); ignored", path, ",".join(map(str, extra)), mid, n)
        for k, (name, status) in rows.items():
            if 0 <= k < n:
                out[k] = (name, source, status)
    return out


def runbook_table(ds, layer):
    """Path of the active Runbook's Names table for a layer of `ds`, or None."""
    nm = getattr(ds, "runbook_names", None)
    if not nm:
        return None
    return lookup(nm, [getattr(ds, "alias", None), getattr(ds, "id", None)], getattr(ds, "sample", None), layer,
                  per_sample=is_per_sample(ds, layer))


def is_joint(ds, layer):
    """True for a Model fitted jointly on the Samples of a Multi-sample dataset: its Factors mean the same in every
    Sample, so its Names table and labels store are Sample-independent. A Model of a single-sample Dataset, or a
    per-Sample cell model, is not joint."""
    try:
        return bool(ds.is_multi_sample) and not is_per_sample(ds, layer)
    except Exception:   # noqa: BLE001 - an unknown model is reported by the caller
        return False


def is_per_sample(ds, layer):
    """True for a cell or square model of a Multi-sample dataset fitted per Sample (no multi-sample entry)."""
    try:
        if not ds.is_multi_sample:
            return False
        e = ds.entry(_model_of(layer))
    except Exception:   # noqa: BLE001 - an unknown model is reported by the caller
        return False
    return e["kind"] in ("cell", "square") and (e["cat"] or {}).get("analysis_type") != "multi-sample"


def summarize(resolved, tables=None):
    """{source_counts, draft_used, n} of one resolve() result."""
    counts = {}
    for _, src, _ in resolved.values():
        counts[src] = counts.get(src, 0) + 1
    draft = sorted(k for k, (_, src, st) in resolved.items() if src in ("runbook", "override") and st == "draft")
    out = {"source_counts": counts, "draft_used": bool(draft), "n": len(resolved)}
    if draft:
        out["draft_k"] = draft
    if tables:
        out["tables"] = [str(t) for t in tables]
    return out


# ---------------------------------------------------------------- locating a table in its Runbook

def locate(path):
    """{folder, meta, alias, sample, model, key} of a Names table: from the runbook.yaml `names:` entry pointing
    at it (folder = the Runbook folder above names/), else from its file name <alias>[.<sample>].<model>.tsv."""
    from cartoagent import runbook as rbmod
    p = Path(path).resolve()
    stem = p.name[:-len(".labels.json")] if p.name.endswith(".labels.json") else p.stem
    folder = p.parent.parent if p.parent.name == "names" else p.parent
    meta = {}
    if (folder / "runbook.yaml").is_file():
        meta = rbmod.load_meta(folder)
    nm, _ = parse_names_map(meta, folder)
    table = p if p.suffix == ".tsv" else p.with_name(stem + ".tsv")
    for key, models in nm.items():
        for m, tp in models.items():
            if Path(tp).resolve() == table:
                alias, _, sample = key.partition("/")
                return {"folder": folder, "meta": meta, "alias": alias, "sample": sample or None,
                        "model": _model_of(m), "key": key}
    parts = stem.split(".")
    if len(parts) < 2:
        raise UserFixableError(f"{p}: cannot tell the Dataset and model: name it <alias>.<model>.tsv or wire it in "
                               "runbook.yaml names:")
    return {"folder": folder, "meta": meta, "alias": parts[0], "sample": ".".join(parts[1:-1]) or None,
            "model": _model_of(parts[-1]), "key": parts[0]}


def open_located(loc):
    """The Dataset a located Names table belongs to (its Alias in the Runbook's `datasets:`).

    A table without a Sample on a Multi-sample dataset is the table of a jointly fitted Model: its Factors mean the
    same in every Sample, so its shared tables are read through the first Sample and no Sample is asked for. A
    Model fitted per Sample (a per-Sample cell model) needs a per-Sample table; one without a Sample exits 4."""
    from cartoagent import dataset as D
    from cartoagent import runbook as rbmod
    from cartoagent.errors import AmbiguousError
    ds_map = (loc["meta"] or {}).get("datasets") or {}
    entry = ds_map.get(loc["alias"]) if isinstance(ds_map, dict) else None
    if isinstance(entry, dict) and entry.get("local"):    # local: when it exists on this machine, else public:
        ref = D._alias_target(loc["alias"], entry, loc["folder"])[0]
    else:
        ref = rbmod.alias_ref(entry)
    if ref is None:
        raise UserFixableError(f"'{loc['alias']}' is not an Alias in {loc['folder'] / 'runbook.yaml'} datasets:")
    res = D.resolve_ref(str(ref).strip(), base=loc["folder"])

    def _open(sample):
        return D.Dataset(loc["alias"], res["catalog"], sample=sample, alias=loc["alias"], dataset_id=res["id"],
                         index_row=res["row"], parent=res["parent"], runbook=Path(loc["folder"]).name,
                         runbook_dir=loc["folder"])
    try:
        return _open(loc["sample"])
    except AmbiguousError as e:
        if loc["sample"] or not getattr(e, "needs_sample", False) or not e.choices:
            raise
        ds = _open(e.choices[0])
    model = loc.get("model")
    if model and is_per_sample(ds, model):
        raise UserFixableError(
            f"{model} of '{loc['alias']}' is fitted per Sample, so its Names table needs a Sample: name it "
            f"{loc['alias']}.<sample>.{model}.tsv or wire it under '{loc['alias']}/<sample>' in runbook.yaml names: "
            f"(Samples: {', '.join(ds.samples)})")
    return ds


def ensure_store(path, ds=None):
    """The labels store matching a Names table (or the store path itself), checked against the current build and
    created when missing. The build key and factor ids come from the Dataset (`ds`, else the Runbook Alias the
    table belongs to), so its Catalog must be readable. A store of another build that holds labels refuses (exit
    4): the model was refitted or the Dataset changed, so its ids may mean other factors. A store without factor
    labels is seeded with one pass holding the table's approved rows (source 'existing approved rows'), so
    approvals made before the store existed are recorded. Returns (store path, store dict)."""
    from cartoagent import labels as L
    p = Path(path)
    sp = p if p.name.endswith(".labels.json") else store_path(p)
    loc = locate(sp)
    ds = ds if ds is not None else open_located(loc)
    model = loc["model"]
    build = L.build_key(ds, model)
    ids = [str(k) for k in range(ds.n_factors(model))]
    st = L.load(sp) if sp.is_file() else None
    if st is not None:
        L.load(sp, build=build)            # refuses a store of another build that holds labels
    if st is None or st.get("build") != build or (st.get("ids") or {}).get("factor") != ids:
        st = L.init(sp, build, {"factor": ids}, name=_stem_of(sp))
        log.info("labels store %s: build %s, K = %d", sp, build, len(ids))
    table = sp.with_name(_stem_of(sp) + ".tsv")
    if not L.current(st, "factor") and table.is_file():
        st = _seed_store(sp, st, table, build)
    return sp, st


def _seed_store(sp, st, table, build):
    """Record the approved rows of a Names table in a store that has no factor labels yet (one pass)."""
    from cartoagent import labels as L
    rows, problems = parse(table)
    if problems:
        raise UserFixableError(f"Names table {table}: fix it first: " + "; ".join(
            (f"line {ln}: {m}" if ln else m) for ln, m in problems[:8]))
    valid = L.valid_ids(st).get("factor", set())
    keep = [r for r in rows if r["status"] == "approved" and r["name"].strip()]
    out = [r["K"] for r in keep if str(r["K"]) not in valid]
    if out:
        log.warning("%s: approved K %s not in the model; not recorded in %s", table, _ranges(out), sp.name)
    seed = {str(r["K"]): {"label": r["name"], "confidence": "approved", "evidence": r.get("note", "")}
            for r in keep if str(r["K"]) in valid}
    if not seed:
        return st
    n = L.next_pass(st)
    L.merge(sp, {"factor": seed}, n, source=f"existing approved rows of {table.name}", build=build)
    log.info("labels store %s: pass %d records the %d row(s) already approved in %s", sp, n, len(seed), table.name)
    return L.load(sp)


def _stem_of(sp):
    n = Path(sp).name
    return n[:-len(".labels.json")] if n.endswith(".labels.json") else Path(sp).stem


# ---------------------------------------------------------------- checks

def check_runbook(folder, meta=None, coverage=True, store=False):
    """Check the Names tables of a Runbook folder. Returns (issues, drafts): issues [(level, rel path, message,
    line)], drafts [{table, K, name}]. Checks: every `names:` path exists; columns, K and status values; no
    duplicate K; every K of the model covered (when the Catalog can be read; else a warning); tables in names/
    not wired in runbook.yaml (warning); with `store`: approved rows agree with the labels store, and the store is
    of the current build (when the Catalog can be read and `coverage` is on; else a warning). An approved row the
    store does not hold is a warning (record it with `names approve`); a store label that differs is an error."""
    from cartoagent import runbook as rbmod
    folder = Path(folder)
    meta = rbmod.load_meta(folder) if meta is None else meta
    issues, drafts = [], []

    def rel(p):
        try:
            return str(Path(p).resolve().relative_to(folder.resolve()))
        except ValueError:
            return str(p)
    opened = {}

    def open_ds(alias, sample, model):
        """(Dataset, None) or (None, reason): one open per Alias and Sample."""
        key = (alias, sample)
        if key not in opened:
            try:
                opened[key] = (open_located({"folder": folder, "meta": meta, "alias": alias, "sample": sample,
                                             "model": model}), None)
            except Exception as e:   # noqa: BLE001 - offline, an unreachable Catalog or a bad Alias: say so
                opened[key] = (None, e)
        return opened[key]
    nm, probs = parse_names_map(meta, folder)
    for m in probs:
        issues.append(("error", "runbook.yaml", m, None))
    wired = set()
    datasets = meta.get("datasets") if isinstance(meta.get("datasets"), dict) else {}
    for key, models in nm.items():
        alias, _, sample = key.partition("/")
        if alias not in datasets:
            issues.append(("error", "runbook.yaml", f"names: '{alias}' is not an Alias in datasets:", None))
        for model, path in models.items():
            wired.add(Path(path).resolve())
            if not Path(path).is_file():
                issues.append(("error", "runbook.yaml", f"names.{key}.{model}: missing file {rel(path)}", None))
                continue
            rows = _check_table(path, rel(path), issues)
            if rows is None:
                continue
            drafts += [{"table": rel(path), "K": r["K"], "name": r["name"]} for r in rows if r["status"] == "draft"]
            ds = err = None
            if coverage and alias in datasets:
                ds, err = open_ds(alias, sample or None, model)
                _check_coverage(ds, err, model, rows, rel(path), issues)
            if store:
                why = err or ("--no-coverage: the Catalog is not read" if not coverage
                              else f"'{alias}' is not an Alias in datasets:")
                _check_store(path, rows, rel(path), issues, ds, model, None if ds is not None else why)
    ndir = folder / "names"
    if ndir.is_dir():
        for p in sorted(ndir.glob("*.tsv")):
            if p.resolve() in wired:
                continue
            issues.append(("warning", rel(p), "not wired in runbook.yaml names: (no output uses it)", None))
            rows = _check_table(p, rel(p), issues)
            if rows:
                drafts += [{"table": rel(p), "K": r["K"], "name": r["name"]} for r in rows if r["status"] == "draft"]
    return issues, drafts


def _check_table(path, relp, issues):
    rows, problems = parse(path)
    for ln, m in problems:
        issues.append(("error", relp, m, ln))
    if any(m.startswith(("missing column", "empty")) for _, m in problems):
        return None
    for r in rows:
        if r["status"] == "approved" and not r["name"].strip():
            issues.append(("error", relp, f"K {r['K']} is approved with an empty name", r["line"]))
    return [r for r in rows if r["K"] is not None]


def _check_coverage(ds, err, model, rows, relp, issues):
    try:
        if ds is None:
            raise err
        n = ds.n_factors(model)
    except Exception as e:   # noqa: BLE001 - offline, an unreachable Catalog or a bad Alias: say so, do not fail
        issues.append(("warning", relp, f"K coverage not checked: cannot read the Catalog ({e})", None))
        return
    ks = {r["K"] for r in rows}
    missing = sorted(set(range(n)) - ks)
    extra = sorted(ks - set(range(n)))
    if missing:
        issues.append(("error", relp, f"K not covered: {_ranges(missing)} ({model} has K = {n}); add a row for "
                                      "every label (status draft for the ones not yet named)", None))
    if extra:
        issues.append(("error", relp, f"K {_ranges(extra)} not in {model} (K = {n})", None))


def _check_store(path, rows, relp, issues, ds=None, model=None, why_no_ds=None):
    from cartoagent import labels as L
    sp = store_path(path)
    approved = [r for r in rows if r["status"] == "approved"]
    if not sp.is_file():
        if approved:
            issues.append(("warning", relp, f"{len(approved)} approved row(s) but no labels store {sp.name}: "
                                            "approvals made by hand are not recorded yet (the next `names approve` "
                                            "records them)", None))
        return
    try:
        st = L.load(sp)
    except UserFixableError as e:
        issues.append(("error", str(sp.name), str(e), None))
        return
    if ds is not None:
        try:
            cur = L.build_key(ds, model)
        except Exception as e:   # noqa: BLE001 - an unreadable model matrix: say so, do not fail
            cur, why_no_ds = None, e
        if cur is not None and st.get("build") != cur:
            issues.append(("error", sp.name, f"build {st.get('build')!r} is not the current build {cur!r} of "
                                             f"{model}: the model was refitted or the Dataset changed, so its label "
                                             "ids may mean other factors. Move the file away (keep it as a record) "
                                             "and approve or annotate again", None))
    if ds is None or cur is None:
        issues.append(("warning", sp.name, f"build not checked against the Catalog ({why_no_ds})", None))
    lab = (st.get("labels") or {}).get("factor") or {}
    unrecorded = []
    for r in approved:
        e = lab.get(str(r["K"])) or {}
        if not e.get("label"):
            unrecorded.append(r["K"])
        elif e["label"].strip() != r["name"].strip():
            issues.append(("error", relp, f"K {r['K']} is approved as '{r['name']}' but the labels store says "
                                          f"'{e['label']}' (pass {e.get('pass')}); `names approve --k {r['K']}` "
                                          "records the table's name if the user confirms it", r["line"]))
    if unrecorded:
        issues.append(("warning", relp, f"K {_ranges(unrecorded)} approved but not in the labels store {sp.name} "
                                        f"(approved by hand or with --no-store): `names approve --k "
                                        f"{','.join(map(str, unrecorded))}` records them", None))
    for r in rows:
        e = lab.get(str(r["K"])) or {}
        if e.get("stale"):
            issues.append(("warning", relp, f"K {r['K']}: the labels store marks this label stale", r["line"]))


def _ranges(ks):
    ks = sorted(ks)
    out, i = [], 0
    while i < len(ks):
        j = i
        while j + 1 < len(ks) and ks[j + 1] == ks[j] + 1:
            j += 1
        out.append(str(ks[i]) if i == j else f"{ks[i]}-{ks[j]}")
        i = j + 1
    return ",".join(out)
