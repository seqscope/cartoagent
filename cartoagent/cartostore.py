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

The search and lookup rules themselves are cartoagent-lite's (cartoagent_lite.cartostore.Index, ADR 0022), which
reads the two files with its own small Parquet reader. This module keeps what only cartoagent has: the cache, the
offline switch, DataFrame results and cartoagent's exit codes.
"""

import contextlib
import logging
import os
import time
from pathlib import Path

import pandas as pd

from cartoagent import lite
from cartoagent.dataset import _join, fetch, is_remote, offline, remote_cache_path
from cartoagent.errors import AmbiguousError, UserFixableError

log = logging.getLogger("cartoagent")

INDEX_URL = "https://cartostore.s3.amazonaws.com/metadb/"
MAX_AGE_HOURS = 24
SEARCH_FIELDS = ("id", "name", "tissue", "disease", "platform", "organism", "description")
FILTERS = ("tissue", "platform", "organism", "disease")

_TABLES = {}   # (local path, mtime) -> (columns, rows, names of the columns that hold lists or structs)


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


def _table(name, refresh=False):
    """(columns, rows, nested columns) of an index file, read once per file version."""
    p = _index_file(name, refresh=refresh)
    key = (str(p), p.stat().st_mtime)
    if key not in _TABLES:
        try:
            cols, rows = lite.load("parquet_read", needs=("read_rows",)).read_rows(p.read_bytes(), str(p))
        except lite.LiteMissing:
            raise
        except Exception as e:   # a corrupt or partial file fails in several ways
            raise UserFixableError(f"cannot read the CartoStore index {p}: {e}") from e
        nested = {c for r in rows for c, v in r.items() if isinstance(v, (list, dict))}
        _TABLES[key] = (cols, rows, nested)
    return _TABLES[key]


def _index(refresh=False):
    """cartoagent-lite's Index over the two cached files (each read when first needed)."""
    cs = lite.load("cartostore", needs=("Index",))
    return cs.Index(lambda: _table("datasets.parquet", refresh)[:2], lambda: _table("collections.parquet", refresh)[:2],
                    note=lambda m: log.info("%s", m),
                    collections_hint="List them with `cartoagent datasets collections`")


@contextlib.contextmanager
def _errors():
    """cartoagent-lite's errors as cartoagent's: a name that fits several rows asks the user (exit 3), anything
    else the user can fix is exit 4."""
    cs = lite.load("cartostore", needs=("StoreError", "AmbiguousName"))
    try:
        yield
    except cs.AmbiguousName as e:
        raise AmbiguousError(str(e), choices=e.choices) from None
    except cs.StoreError as e:
        raise UserFixableError(str(e)) from None


def _row(row, name):
    """An Index row as a DataFrame row was: a missing text is NaN (a missing list or struct stays None)."""
    nested = _table(name)[2]
    return {k: (float("nan") if v is None and k not in nested else v) for k, v in row.items()}


def datasets(refresh=False):
    """All Datasets (one row each), with `parent`: the Multi-sample dataset a Sample belongs to, else ''."""
    ix = _index(refresh)
    return pd.DataFrame(ix.datasets(), columns=ix.dataset_columns)


def collections(refresh=False):
    """All rows of collections.parquet: Collections and Multi-sample datasets (non-empty `multisample`), with
    `id` = `collection`."""
    ix = _index(refresh)
    return pd.DataFrame(ix.collections(), columns=ix.collection_columns)


def multisample_datasets(refresh=False):
    """Rows of collections.parquet that are Multi-sample datasets (rows with a multi-catalog.yaml URL)."""
    ix = _index(refresh)
    return pd.DataFrame(ix.multisample_datasets(), columns=ix.collection_columns)


def search(text=None, tissue=None, platform=None, organism=None, disease=None, collection=None,
           multisample=None, limit=None):
    """Datasets matching every given filter (case-insensitive substrings). `text`: each word must occur in
    one of SEARCH_FIELDS. `collection`: a Collection or Multi-sample dataset the Dataset belongs to, by id or by
    display name (find_collection; exit 3 when the name is ambiguous).
    `multisample`: True = only Samples of Multi-sample datasets, False = only the others."""
    ix = _index()
    with _errors():
        rows = ix.search(text, tissue=tissue, platform=platform, organism=organism, disease=disease,
                         collection=collection, multisample=multisample, limit=limit)
    return pd.DataFrame(rows, columns=ix.dataset_columns)


def lookup(id_):
    """('dataset' | 'multisample' | 'collection', row dict) for an id, or None."""
    hit = _index().lookup(id_)
    if hit is None:
        return None
    kind, row = hit
    return kind, _row(row, "datasets.parquet" if kind == "dataset" else "collections.parquet")


def parent_multisample(row):
    """{id, multi_catalog, sample} of the Multi-sample dataset a Dataset row is a Sample of, or None.
    `sample` is its key in multi-catalog.yaml when the id follows '<multi id>-<key>', else its id."""
    return _index().parent_multisample(row)


def catalog_url(id_):
    """Catalog URL of a Dataset or Multi-sample dataset id, or None (also for a Collection)."""
    return _index().catalog_url(id_)


def find_collection(name, refresh=False):
    """collections.parquet row (dict, with `id`) of the Collection or Multi-sample dataset named `name`: its
    display name or id, compared exactly with case, '+' and spacing ignored (a CartoScope gallery link carries
    the name as `collections=mouse+brain+collection+...`).

    Exactly one exact match is returned (a near-duplicate such as '<name> (v0)' is logged, not used). Several
    exact matches, or none but near-duplicates or names containing it, raise AmbiguousError (exit 3) with the
    candidate ids; nothing close raises UserFixableError."""
    with _errors():
        return _row(_index(refresh).find_collection(name), "collections.parquet")


def collection_id(name_or_id):
    """The id of a Collection or Multi-sample dataset given by id (as is) or by display name (find_collection)."""
    with _errors():
        return _index().collection_id(name_or_id)


def collection_members(row, platform=None):
    """Member Dataset ids of a collections row, optionally only those whose platform contains `platform`."""
    return _index().collection_members(row, platform)


def lookup_uri(uri):
    """('dataset' | 'multisample', row) whose Catalog folder is `uri` (s3:// or https://, a folder or its catalog
    file): a Dataset row by `uri`, else a Multi-sample dataset row whose multi-catalog.yaml lies in it; or None."""
    hit = _index().lookup_uri(uri)
    if hit is None:
        return None
    kind, row = hit
    return kind, _row(row, "datasets.parquet" if kind == "dataset" else "collections.parquet")


def close_matches(id_, n=5):
    """Ids from the index that resemble `id_` (substring hits first, then difflib)."""
    try:
        return _index().close_matches(id_, n=n)
    except UserFixableError:
        return []
