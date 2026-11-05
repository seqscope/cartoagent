"""The CartoStore index: datasets.parquet and collections.parquet under metadb/ (glossary: CONTEXT.md).

datasets.parquet, one row per Dataset (a Sample of a Multi-sample dataset is a Dataset too):
  id, name, tissue, disease, platform, organism, source, description, batch, updated, provider, bucket,
  uri (the s3:// Catalog folder), yaml (the catalog file in it), collection (the Collection it was deployed in),
  collections / collection_names (every Collection that lists it), size {xmin ..}, N {n_count, n_genes},
  factors / backgrounds (JSON strings of display names).
collections.parquet, one row per Collection (independent Datasets) or Multi-sample dataset (Samples of one joint
fit); a Multi-sample dataset's row has `multisample` = the s3:// URL of its multi-catalog.yaml, a Collection's
row has it empty:
  collection (the id; copied to `id` here), multisample, name, description, N_datasets, updated,
  organism / tissue / platform / disease / source (display; 'Multiple' when mixed) and *_info (lists),
  datasets (member Dataset ids).

The files are fetched anonymously over HTTPS into <cache>/remote/ and refreshed when older than 24 h (or on
refresh=True); offline (CARTOAGENT_OFFLINE=1) or on a failed refresh the cached copy is used with a warning.
CARTOAGENT_INDEX_URL overrides the base URL (it may also be a local directory).

CartoScope gallery links (`.../datasets?collections=<name>` and `?platform=<p>`) name a Collection by its display
name: find_collection() matches it exactly (case and spacing ignored) against the name and the id, and asks the
user (exit 3) when the name is only close to some (e.g. a '(v0)' near-duplicate) or matches several rows.
lookup_uri() maps the Sample folder of a CartoScope dataset link (`?uri=`) back to its index row.
"""

import difflib
import logging
import os
import re
import time
from pathlib import Path

import pandas as pd

from cartoagent.dataset import _join, fetch, is_remote, offline, remote_cache_path, to_s3
from cartoagent.errors import AmbiguousError, UserFixableError

log = logging.getLogger("cartoagent")

INDEX_URL = "https://cartostore.s3.amazonaws.com/metadb/"
MAX_AGE_HOURS = 24
SEARCH_FIELDS = ("id", "name", "tissue", "disease", "platform", "organism", "description")
FILTERS = ("tissue", "platform", "organism", "disease")

_FRAMES = {}   # (local path, mtime) -> DataFrame


def index_url():
    return (os.environ.get("CARTOAGENT_INDEX_URL") or INDEX_URL).strip()


def _age_hours(path):
    try:
        return (time.time() - Path(path).stat().st_mtime) / 3600
    except OSError:
        return None


def _index_file(name, refresh=False):
    """Local path of an index file: downloaded or refreshed when needed, else the cached copy."""
    ref = _join(index_url(), name)
    if not is_remote(ref):
        if not Path(ref).is_file():
            raise UserFixableError(f"CartoStore index file not found: {ref} (CARTOAGENT_INDEX_URL)")
        return Path(ref)
    dest = remote_cache_path(ref)
    age = _age_hours(dest)
    stale = refresh or age is None or age > MAX_AGE_HOURS
    if not stale:
        return dest
    if offline():
        if age is None:
            raise UserFixableError(f"CARTOAGENT_OFFLINE is set and the CartoStore index ({name}) is not cached")
        log.warning("offline: using the cached CartoStore %s (%.0f h old)", name, age)
        return dest
    try:
        return fetch(ref, refresh=True)
    except UserFixableError as e:
        if age is None:
            raise
        log.warning("%s; using the cached CartoStore %s (%.0f h old)", e, name, age)
        return dest


def _frame(name, refresh=False):
    p = _index_file(name, refresh=refresh)
    key = (str(p), p.stat().st_mtime)
    if key not in _FRAMES:
        try:
            _FRAMES[key] = pd.read_parquet(p)
        except Exception as e:   # pyarrow raises several kinds for a corrupt or partial file
            raise UserFixableError(f"cannot read the CartoStore index {p}: {e}") from e
    return _FRAMES[key].copy()


def _text(v):
    return "" if v is None or (isinstance(v, float) and v != v) else str(v)


def _items(v):
    """A list-valued cell (numpy array, list, None) as a list of str."""
    if v is None or isinstance(v, float):
        return []
    if isinstance(v, str):
        return [v] if v else []
    return [str(x) for x in v]


def datasets(refresh=False):
    """All Datasets (one row each), with `parent`: the Multi-sample dataset a Sample belongs to, else ''."""
    df = _frame("datasets.parquet", refresh)
    multi = set(multisample_datasets(refresh)["id"])
    df["parent"] = [c if c in multi else "" for c in df["collection"].map(_text)]
    return df


def collections(refresh=False):
    """All rows of collections.parquet: Collections and Multi-sample datasets (non-empty `multisample`), with
    `id` = `collection`."""
    df = _frame("collections.parquet", refresh)
    df["id"] = df["collection"]
    df["multisample"] = df["multisample"].map(_text)
    return df


def multisample_datasets(refresh=False):
    """Rows of collections.parquet that are Multi-sample datasets (rows with a multi-catalog.yaml URL)."""
    df = collections(refresh)
    return df[df["multisample"] != ""].reset_index(drop=True)


def _contains(series, needle):
    return series.map(_text).str.lower().str.contains(needle.lower(), regex=False)


def search(text=None, tissue=None, platform=None, organism=None, disease=None, collection=None,
           multisample=None, limit=None):
    """Datasets matching every given filter (case-insensitive substrings). `text`: each word must occur in
    one of SEARCH_FIELDS. `collection`: a Collection or Multi-sample dataset the Dataset belongs to, by id or by
    display name (find_collection; exit 3 when the name is ambiguous).
    `multisample`: True = only Samples of Multi-sample datasets, False = only the others."""
    if collection:
        collection = collection_id(collection)
    df = datasets()
    keep = pd.Series(True, index=df.index)
    for word in (text or "").split():
        hit = pd.Series(False, index=df.index)
        for f in SEARCH_FIELDS:
            if f in df.columns:
                hit |= _contains(df[f], word)
        keep &= hit
    for f, v in zip(FILTERS, (tissue, platform, organism, disease)):
        if v:
            keep &= _contains(df[f], v)
    if collection:
        keep &= pd.Series([collection == _text(c) or collection in _items(cs)
                           for c, cs in zip(df["collection"], df["collections"])], index=df.index)
    if multisample is not None:
        keep &= (df["parent"] != "") if multisample else (df["parent"] == "")
    out = df[keep].reset_index(drop=True)
    return out.head(limit) if limit else out


def lookup(id_):
    """('dataset' | 'multisample' | 'collection', row dict) for an id, or None."""
    id_ = str(id_).strip()
    df = datasets()
    hit = df[df["id"] == id_]
    if len(hit):
        return "dataset", hit.iloc[0].to_dict()
    col = collections()
    hit = col[col["id"] == id_]
    if len(hit):
        row = hit.iloc[0].to_dict()
        return ("multisample" if row["multisample"] else "collection"), row
    return None


def parent_multisample(row):
    """{id, multi_catalog, sample} of the Multi-sample dataset a Dataset row is a Sample of, or None.
    `sample` is its key in multi-catalog.yaml when the id follows '<multi id>-<key>', else its id."""
    parent = _text((row or {}).get("parent")) or _text((row or {}).get("collection"))
    if not parent:
        return None
    ms = multisample_datasets()
    hit = ms[ms["id"] == parent]
    if not len(hit):
        return None
    rid = _text(row.get("id"))
    key = rid[len(parent) + 1:] if rid.startswith(parent + "-") else rid
    return {"id": parent, "multi_catalog": to_s3(hit.iloc[0]["multisample"]), "sample": key}


def catalog_url(id_):
    """Catalog URL of a Dataset or Multi-sample dataset id, or None (also for a Collection)."""
    hit = lookup(id_)
    if hit is None:
        return None
    kind, row = hit
    if kind == "dataset":
        return _join(str(row["uri"]).rstrip("/"), row.get("yaml") or "catalog.yaml")
    return to_s3(row["multisample"]) if kind == "multisample" else None


def _norm_name(v):
    """Display name or id for matching: lower case, '+' and '_' as spaces, runs of spaces collapsed."""
    return re.sub(r"\s+", " ", _text(v).replace("+", " ").replace("_", " ")).strip().lower()


_VERSION_TAG_RE = re.compile(r"\s*[\(\[]\s*(v\d+[\w.]*|old|draft|test|legacy)\s*[\)\]]\s*$|\s+v\d+$|-v\d+$")


def _base_name(v):
    """A normalized name without a trailing version tag ('... (v0)', '... v2', '...-v2')."""
    return _VERSION_TAG_RE.sub("", _norm_name(v)).strip()


def find_collection(name, refresh=False):
    """collections.parquet row (dict, with `id`) of the Collection or Multi-sample dataset named `name`: its
    display name or id, compared exactly with case, '+' and spacing ignored (a CartoScope gallery link carries
    the name as `collections=mouse+brain+collection+...`).

    Exactly one exact match is returned (a near-duplicate such as '<name> (v0)' is logged, not used). Several
    exact matches, or none but near-duplicates or names containing it, raise AmbiguousError (exit 3) with the
    candidate ids; nothing close raises UserFixableError."""
    want = _norm_name(name)
    if not want:
        raise UserFixableError("empty Collection name")
    df = collections(refresh)
    names = [_norm_name(n) for n in df["name"]]
    ids = [_norm_name(i) for i in df["id"]]
    exact = [i for i in range(len(df)) if want in (names[i], ids[i])]
    base = _base_name(want)
    near = [i for i in range(len(df)) if i not in exact and base and
            (base in (_base_name(names[i]), _base_name(ids[i])) or want in names[i] or want in ids[i])]

    def label(i):
        return f"{df['id'].iloc[i]} ({_text(df['name'].iloc[i]).strip()})"

    if len(exact) == 1:
        if near:
            log.info("Collection '%s': exact match %s; near-duplicates not used: %s", name, df["id"].iloc[exact[0]],
                     ", ".join(label(i) for i in near))
        return df.iloc[exact[0]].to_dict()
    if len(exact) > 1:
        raise AmbiguousError(f"Collection name '{name}' matches {len(exact)} rows of the CartoStore index: "
                             + "; ".join(label(i) for i in exact) + ". Pick one by id",
                             choices=[str(df["id"].iloc[i]) for i in exact])
    if near:
        raise AmbiguousError(f"no Collection is named exactly '{name}'; close names: "
                             + "; ".join(label(i) for i in near) + ". Pick one by id",
                             choices=[str(df["id"].iloc[i]) for i in near])
    close = difflib.get_close_matches(want, names + ids, n=5, cutoff=0.6)
    hint = sorted({label(i) for i in range(len(df)) if names[i] in close or ids[i] in close})
    raise UserFixableError(f"no Collection named '{name}' in the CartoStore index"
                           + (f" (close: {'; '.join(hint)})" if hint else "")
                           + ". List them with `cartoagent datasets collections`")


def collection_id(name_or_id):
    """The id of a Collection or Multi-sample dataset given by id (as is) or by display name (find_collection)."""
    v = str(name_or_id).strip()
    if v in set(collections()["id"]):
        return v
    return str(find_collection(v)["id"])


def collection_members(row, platform=None):
    """Member Dataset ids of a collections row, optionally only those whose platform contains `platform`."""
    members = _items(row.get("datasets"))
    if not platform:
        return members
    df = datasets()
    plat = dict(zip(df["id"], df["platform"].map(_text)))
    return [m for m in members if platform.lower() in plat.get(m, "").lower()]


def lookup_uri(uri):
    """('dataset' | 'multisample', row) whose Catalog folder is `uri` (s3:// or https://, a folder or its catalog
    file): a Dataset row by `uri`, else a Multi-sample dataset row whose multi-catalog.yaml lies in it; or None."""
    want = to_s3(str(uri)).split("?", 1)[0].rstrip("/")
    if want.endswith((".yaml", ".yml")):
        want = want.rsplit("/", 1)[0]
    df = datasets()
    hit = df[df["uri"].map(lambda u: to_s3(_text(u)).rstrip("/")) == want]
    if len(hit):
        return "dataset", hit.iloc[0].to_dict()
    ms = multisample_datasets()
    hit = ms[ms["multisample"].map(lambda u: to_s3(u).rsplit("/", 1)[0]) == want]
    if len(hit):
        return "multisample", hit.iloc[0].to_dict()
    return None


def close_matches(id_, n=5):
    """Ids from the index that resemble `id_` (substring hits first, then difflib)."""
    try:
        ids = list(datasets()["id"]) + list(collections()["id"])
    except UserFixableError:
        return []
    low = str(id_).lower()
    sub = [i for i in ids if low and low in i.lower()]
    return list(dict.fromkeys(sub[:n] + difflib.get_close_matches(str(id_), ids, n=n, cutoff=0.6)))[:n]
