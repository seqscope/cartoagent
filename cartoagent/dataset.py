"""Dataset resolver: Runbook Alias | local Catalog | Catalog URL | CartoStore id -> concrete files.

    ds = open_dataset("xenium-human-kidney-igan-bull2024-20260516")              # CartoStore Dataset id
    ds = open_dataset("xenium-human-kidney-igan-healthy-multisample-20260717", sample="igan")
    ds = open_dataset("kidney", runbook="kidney-first-look")                      # Alias of a Runbook
    ds = open_dataset("path/to/catalog-dir")                                      # local Catalog

A reference resolves in this order (docs/adr/0001-public-catalogs-only.md; glossary in CONTEXT.md):
  (a) an Alias in the `datasets:` map of the active Runbook (--runbook, $CARTOAGENT_RUNBOOK, or the Runbook
      folder an --out path lies in); its value is resolved by (b)-(e), a relative path against the Runbook folder;
  (b) a local catalog.yaml / multi-catalog.yaml, or a directory holding one;
  (c) an s3:// or https:// URL of such a file, or of a folder (catalog.yaml, then multi-catalog.yaml, by GET:
      buckets may refuse listing, so nothing is ever listed);
  (d) a CartoStore Dataset id (its index row: uri + '/' + yaml);
  (e) a CartoStore Multi-sample dataset id (collections row with a `multisample` multi-catalog.yaml URL);
  (f) a CartoScope link (parse_cartoscope_link): a dataset link `https://<host>/dataset?uri=<Sample folder>`
      (percent-encoded or plain; `s3/bucket/key` is s3://bucket/key) resolves to that folder's Catalog, through
      its CartoStore id when the index lists the folder; a gallery link `.../datasets?collections=<name>`
      and/or `?platform=<p>` resolves through the CartoStore collections table by exact name (near-duplicates
      such as '(v0)' and several matches ask the user, exit 3), and opens the Multi-sample dataset it names, or
      the one member Dataset left after the platform filter (several ask, exit 3);
  a CartoStore Collection id (independent Datasets) asks the user to pick one (exit 3); anything else is
  an error with close matches from the index.

Runbook settings (runbook.yaml; cartoagent.runbook.dataset_entries): an Alias may be a mapping
{ref: <reference>, expansion: E, samples: {<Sample key>: {field: value, basis: ...}}}; top-level `organism:` and
`tissue:` map '<alias>' or '<alias>/<sample>' to text. Dataset.expansion is the Expansion factor (runbook.yaml >
cartoagent/data/expansion.tsv by Dataset id, then platform > 1); sample_metadata() reads the Sample sheet.

A Multi-sample dataset needs a Sample (`sample=`: its key in multi-catalog.yaml or its own Dataset id).
Every file is found through the Catalog. PMTiles are returned as Path or URL (s3:// form for S3; punkst
reads it as is, pmpoint and go-pmtiles need `to_https()`); small YAML/JSON/TSV files are fetched anonymously
over HTTPS and cached under <cache>/remote/<bucket>/<key> (downloaded again after MAX_AGE_HOURS).
CARTOAGENT_OFFLINE=1 forbids network access, also by the tools reading remote PMTiles (require_online);
cached files and extracts still work.

Label names (factor_names): --names LAYER:TSV > the active Runbook's approved Names tables (runbook.yaml `names:`;
draft rows only with --draft-names) > the Catalog's manual alias > its AI alias > K (cartoagent.names). The
command line sets --names / --draft-names for every Dataset a command opens (configure_session, called by
cli.invoke); names_summary() reports where each layer's names came from.
"""

import difflib
import functools
import http.client
import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd
import yaml

from cartoagent import paths
from cartoagent.errors import AmbiguousError, UsageError, UserFixableError
from cartoagent.tsv import read_tsv

log = logging.getLogger("cartoagent")

CATALOG_NAMES = ("catalog.yaml", "multi-catalog.yaml")   # folder probe order
MAX_GENE_BINS = 10   # more bins than this -> use genes_all.pmtiles
MAX_AGE_HOURS = 24   # cached remote files (catalogs, tables) older than this are downloaded again


# ---------------------------------------------------------------- ids

def canonical_model_id(model):
    """t12_f48 / t12-f48 / t12-f48-pixel / t12_f48_pixel -> t12-f48."""
    if model is None:
        return None
    m = str(model).strip().replace("_", "-")
    return m[:-len("-pixel")] if m.endswith("-pixel") else m


def canonical_layer_id(layer):
    """Like canonical_model_id but keeps a '-cell' suffix (xeniumranger_cell -> xeniumranger-cell)."""
    s = str(layer).strip().replace("_", "-")
    if s.endswith("-cell"):
        return canonical_model_id(s[:-len("-cell")]) + "-cell"
    return canonical_model_id(s)


# ---------------------------------------------------------------- remote I/O

def is_remote(ref):
    return str(ref).startswith(("s3://", "http://", "https://"))


def to_s3(url):
    """https://<bucket>.s3[.<region>].amazonaws.com/<key> -> s3://<bucket>/<key>; others unchanged."""
    m = re.match(r"https?://([^./]+)\.s3[.-](?:[a-z0-9-]+\.)?amazonaws\.com/(.*)", str(url))
    return f"s3://{m.group(1)}/{m.group(2)}" if m else str(url)


def to_https(url):
    """s3://<bucket>/<key> -> https://<bucket>.s3.amazonaws.com/<key> (regional host when CARTOAGENT_S3_REGION
    is set); other refs unchanged. pmpoint and go-pmtiles need this form; punkst reads s3:// directly."""
    url = str(url)
    if not url.startswith("s3://"):
        return url
    bucket, _, key = url[5:].partition("/")
    region = os.environ.get("CARTOAGENT_S3_REGION", "").strip()
    host = f"{bucket}.s3.{region}.amazonaws.com" if region else f"{bucket}.s3.amazonaws.com"
    return f"https://{host}/{key}"


# ---------------------------------------------------------------- CartoScope links

CARTOSCOPE_HOST_RE = re.compile(r"(^|\.)carto-?scope\.(app|org)$", re.I)
_EMBEDDED_URL_RE = re.compile(r"(s3://[^\s\"'&#?]+|https?://[^\s\"'&#?]*\.s3[.-][^\s\"'&#?]*amazonaws\.com/"
                              r"[^\s\"'&#?]+)")


def _unquote_all(s, rounds=3):
    """Percent-decode until stable (links are sometimes encoded twice)."""
    for _ in range(rounds):
        s2 = urllib.parse.unquote(s)
        if s2 == s:
            break
        s = s2
    return s


def cartoscope_uri_to_url(uri):
    """A CartoScope `uri=` value (percent-encoded or plain) -> s3:// or https:// URL of the Catalog folder:
    's3/bucket/key' (CartoScope's own form) and 's3://bucket/key' -> s3://bucket/key; an S3 https URL -> s3://."""
    s = _unquote_all(str(uri).strip()).strip()
    m = re.match(r"^s3:?/+(.*)$", s)
    if m:
        s = "s3://" + m.group(1)
    elif not re.match(r"^https?://", s):
        raise UserFixableError(f"CartoScope uri '{uri}' is neither s3/<bucket>/<key> nor an s3:// or https:// URL")
    return to_s3(s).rstrip("/")


def _raw_query_value(query, key):
    """The first non-empty `key=` value of a raw query string, NOT decoded: a literal '+' in an S3 key stays '+'
    (parse_qs would turn it into a space). cartoscope_uri_to_url percent-decodes it afterwards."""
    for part in query.split("&"):
        k, sep, v = part.partition("=")
        if sep and urllib.parse.unquote(k).strip() == key and v.strip():
            return v.strip()
    return None


def parse_cartoscope_link(ref):
    """None when `ref` is not a CartoScope link, else a dict with `kind`:
      'uri'      a dataset link (`/dataset?uri=...`): `url` = the Catalog folder (s3:// or https://);
      'gallery'  a gallery link (`/datasets?collections=<name>` and/or `platform=<p>`): `collection`, `platform`;
      'bookmark' a Bookmark link (`?bookmark=<id>` and no uri=, collections= or platform=; when the link also
                 names a Dataset, the bookmark part is ignored and logged): `bookmark`;
    plus `host`. A link is CartoScope's when its host is *.cartoscope.app or *.carto-scope.org, or when it is an
    http(s) URL whose path ends in /dataset or /datasets and carries uri=, collections= or platform=."""
    s = str(ref).strip()
    if not re.match(r"^https?://", s, re.I):
        return None
    u = urllib.parse.urlparse(s)
    host = (u.hostname or "").lower()
    q = urllib.parse.parse_qs(u.query, keep_blank_values=False)
    known = {"uri", "collections", "collection", "platform", "bookmark"}
    ours = bool(CARTOSCOPE_HOST_RE.search(host)) or (
        u.path.rstrip("/").endswith(("/dataset", "/datasets")) and bool(known & set(q)))
    if not ours:
        return None

    def one(*keys):
        for k in keys:
            v = [x.strip() for x in q.get(k, []) if x.strip()]
            if v:
                return v[0]
        return None

    out = {"host": host, "link": s}
    uri = _raw_query_value(u.query, "uri")
    coll, plat = one("collections", "collection"), one("platform")
    if one("bookmark") and (uri or coll or plat):
        log.info("CartoScope link %s: the bookmark= part is ignored; the link's %s names the Dataset", s,
                 "uri=" if uri else "gallery filter")
    if uri:
        return dict(out, kind="uri", url=cartoscope_uri_to_url(uri))
    if coll or plat:
        return dict(out, kind="gallery", collection=coll, platform=plat)
    if one("bookmark"):
        return dict(out, kind="bookmark", bookmark=one("bookmark"))
    m = _EMBEDDED_URL_RE.search(_unquote_all(s))   # a Catalog URL anywhere in the link (ms_init.py fallback)
    if m and not CARTOSCOPE_HOST_RE.search(urllib.parse.urlparse(m.group(1)).hostname or ""):
        return dict(out, kind="uri", url=to_s3(m.group(1)).rstrip("/"))
    raise UserFixableError(f"CartoScope link {s} names no Dataset (no uri=, collections= or platform=): copy the "
                           "dataset link from the CartoScope dataset card, or give the CartoStore id")


def _join(base, name):
    base = str(base)
    if is_remote(base):
        return base.rstrip("/") + "/" + str(name)
    return str(Path(base) / name)


def _parent(ref):
    ref = str(ref)
    return ref.rsplit("/", 1)[0] if is_remote(ref) else str(Path(ref).parent)


def offline():
    return os.environ.get("CARTOAGENT_OFFLINE", "") not in ("", "0")


def remote_cache_path(url):
    """<cache>/remote/<bucket>/<key> for S3 URLs (either form), <cache>/remote/<host>/<path> otherwise."""
    s3 = to_s3(url)
    key = s3[5:] if s3.startswith("s3://") else re.sub(r"^https?://", "", s3)
    parts = [p for p in key.split("?", 1)[0].split("/") if p not in ("", ".")]
    if ".." in parts:
        raise UserFixableError(f"refusing to cache {url}: '..' in the path")
    return paths.cache_dir().joinpath("remote", *parts)


def require_online(ref):
    """Raise UserFixableError when CARTOAGENT_OFFLINE is set and `ref` is remote: called just before an external
    tool (punkst, pmpoint, go-pmtiles) would read a remote PMTiles archive (cached extracts still work)."""
    if offline() and is_remote(ref):
        raise UserFixableError(f"CARTOAGENT_OFFLINE is set and {ref} is a remote PMTiles archive (this extract is "
                               "not cached)")


def _age_hours(p):
    try:
        return (time.time() - p.stat().st_mtime) / 3600.0
    except OSError:
        return None


def fetch(ref, cached_only=False, refresh=False, missing_ok=False):
    """Local path for `ref`: local files as is; remote files downloaded into <cache>/remote/ (anonymous HTTPS,
    atomic rename of a per-writer temp file). A cached copy older than MAX_AGE_HOURS is downloaded again (a
    Dataset redeployed in place); offline, or when that download fails, the cached copy is used with a warning.
    Returns None when `cached_only` and the file is not cached yet, or when `missing_ok` and the server says
    it does not exist (HTTP 404, or 403 from a bucket that refuses listing). `refresh` downloads again even if
    cached."""
    if not is_remote(ref):
        return Path(ref)
    dest = remote_cache_path(ref)
    age = _age_hours(dest)
    if age is not None and (cached_only or (not refresh and age <= MAX_AGE_HOURS)):
        return dest
    if cached_only:
        return None
    if offline():
        if age is not None:
            log.debug("offline: using the cached %s (%.0f h old)", ref, age)
            return dest
        raise UserFixableError(f"CARTOAGENT_OFFLINE is set and {ref} is not cached")
    try:
        return _download(ref, dest, missing_ok)
    except UserFixableError as e:
        if age is None:
            raise
        log.warning("%s; using the cached copy (%.0f h old)", e, age)
        return dest


def _download(ref, dest, missing_ok):
    url = to_https(ref)
    log.debug("GET %s", url)
    try:
        with urllib.request.urlopen(url, timeout=60) as r:
            data = r.read()
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):
            if missing_ok:
                return None
            raise UserFixableError(f"cannot fetch {ref}: HTTP {e.code} (missing, or not public)") from e
        raise UserFixableError(f"cannot fetch {ref}: HTTP {e.code}") from e
    except (OSError, http.client.HTTPException) as e:   # HTTPException: e.g. IncompleteRead (truncated body)
        raise UserFixableError(f"cannot fetch {ref}: {e!r}") from e
    # a temp name per writer: parallel commands fetching the same file never share one; os.replace is atomic,
    # so the last finished writer wins and no reader sees a partial file
    tmp = dest.with_name(f"{dest.name}.part{os.getpid()}-{threading.get_ident()}")
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_bytes(data)
        os.replace(tmp, dest)
    except OSError as e:
        tmp.unlink(missing_ok=True)
        raise UserFixableError(f"cannot cache {ref} at {dest}: {e}") from e
    return dest


def load_yaml(ref):
    p = fetch(ref)
    try:
        return yaml.safe_load(p.read_text())
    except (OSError, yaml.YAMLError) as e:
        raise UserFixableError(f"cannot read {ref}: {e}") from e


def load_json(ref):
    p = fetch(ref)
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError) as e:
        raise UserFixableError(f"cannot read {ref}: {e}") from e


def clean_ai_alias(v):
    """Repair catalog AI aliases that carry a leaked field name: 'aliasKidneyFibroblastPericyte' ->
    'KidneyFibroblastPericyte'; a bare 'alias' (no name generated) -> '' (the factor falls back to K)."""
    v = str(v).strip()
    if v.lower() == "alias":
        return ""
    m = re.match(r"^alias(?=[A-Z0-9])", v)
    return v[m.end():] if m else v


def _cat_get(entry, key):
    """Nested catalog value: key 'pmtiles.hex' -> entry['pmtiles']['hex']."""
    v = entry
    for k in key.split("."):
        if not isinstance(v, dict):
            return None
        v = v.get(k)
    return v


def _factor_list(cat):
    f = (cat or {}).get("assets", {}).get("factors") or []
    if isinstance(f, dict):  # multi-catalog root: dict keyed by id
        return [dict(v, id=k) for k, v in f.items()]
    return list(f)


# Model families (cartloader model families; see the info command). The family decides how labels are read
# and the default annotation mode. `kind` in Dataset.models() is the family.
LDA_ID_RE = re.compile(r"^t\d+-f\d+$")
MODEL_FAMILIES = {
    "lda": {"what": "pixel-level LDA (t{w}-f{n}), learned without segmentation",
            "read_as": "transcriptional programs (may coincide with cell types; can be subcellular, state or "
                       "disease programs)",
            "default_mode": "either"},
    "cell": {"what": "Leiden (or other graph-based) clusters of segmented cells (layers <prefix> and <prefix>-cell)",
             "read_as": "cell types (mixed clusters are common)",
             "default_mode": "cell_type"},
    "square": {"what": "SpaceRanger/binned clusters of fixed-size square bins (layer <prefix>-cell: each molecule "
                       "takes its square's cluster)",
               "read_as": "cell types (mixtures at bin boundaries)",
               "default_mode": "cell_type"},
    "external": {"what": "external model (e.g. scRNA clusters projected onto the data) or method",
                 "read_as": "cell types or programs, depending on the source (check it; ask the user)",
                 "default_mode": "either"},
}
KIND_ALIASES = {"projected": "external"}   # older spelling
# families whose labels belong to polygons (segmented cells, square bins): layer '<id>-cell'
CELL_LIKE = ("cell", "square")


def normalize_kind(kind):
    """Model kind/family with old spellings mapped ('projected' -> 'external')."""
    return KIND_ALIASES.get(kind, kind)


def model_family(mid, cat_entry=None, is_cell=False):
    """'lda' (t{w}-f{n}: pixel-level LDA programs), 'cell' (Leiden clusters of segmented cells: an entry
    with cells_id or kind 'cell'), 'square' (clusters of fixed-size square bins, e.g. SpaceRanger
    sq016/sq008: an entry with square_id or kind 'square') or 'external' (anything else: scres*, ...)."""
    e = cat_entry or {}
    if e.get("square_id") or e.get("kind") == "square":
        return "square"
    if is_cell or e.get("cells_id") or e.get("kind") == "cell":
        return "cell"
    mid = canonical_model_id(mid) or ""
    if mid.endswith("-cell"):
        return "cell"
    return "lda" if LDA_ID_RE.match(mid) else "external"


# ---------------------------------------------------------------- Expansion factor

EXPANSION_TABLE = Path(__file__).resolve().parent / "data" / "expansion.tsv"
# platform names or Dataset ids that look like an expansion assay (warn when such a Dataset is not listed)
EXPANSION_LIKE_RE = re.compile(r"(expan|exseq|\bexm\b|seq-?scope-?x|-x$)", re.I)


@functools.lru_cache(maxsize=None)
def expansion_table(path=None):
    """{('platform' | 'dataset', key lower case): (factor, source)} from cartoagent/data/expansion.tsv
    (columns kind key factor source); {} when the file is missing."""
    p = Path(path) if path else EXPANSION_TABLE
    if not p.is_file():
        log.debug("no expansion table at %s", p)
        return {}
    df = read_tsv(p, dtype=str, keep_default_na=False, na_values=[])
    out = {}
    for r in df.itertuples(index=False):
        kind, key = str(r.kind).strip().lower(), str(r.key).strip().lower()
        if kind not in ("platform", "dataset") or not key:
            raise UserFixableError(f"{p}: kind must be platform or dataset and key non-empty (row {r})")
        try:
            f = float(r.factor)
        except ValueError:
            raise UserFixableError(f"{p}: factor of {key} is not a number: {r.factor!r}") from None
        if not f > 0:
            raise UserFixableError(f"{p}: factor of {key} must be > 0")
        out[(kind, key)] = (f, str(getattr(r, "source", "") or "").strip())
    return out


def looks_like_expansion(*names):
    """True when a platform name or Dataset id looks like an expansion assay (e.g. Seq-Scope-X, ExSeq)."""
    return any(n and EXPANSION_LIKE_RE.search(str(n)) for n in names)


# ---------------------------------------------------------------- command session (names)

# Set by cli.invoke from --names / --draft-names (cli.add_dataset_args) for every Dataset the command opens, and
# the Datasets opened, for the names summary in the --json result and the provenance. Reset per command.
_SESSION = {"names": [], "draft": False, "opened": []}
_MAX_OPENED = 64


def configure_session(names=None, draft=False):
    """--names LAYER:TSV items and the --draft-names flag for every Dataset opened from now on (until reset)."""
    _SESSION["names"] = list(names or [])
    _SESSION["draft"] = bool(draft)
    _SESSION["opened"] = []


def reset_session():
    configure_session()


def session_names_summary():
    """{'<dataset name>[/<sample>]': names_summary()} of the Datasets opened in this command whose label names
    were read; {} when none."""
    out = {}
    for ds in _SESSION["opened"]:
        s = ds.names_summary()
        if s:
            key = ds.name if not ds.is_multi_sample else f"{ds.name}/{ds.sample}"
            out.setdefault(key, {}).update(s)
    return out


# ---------------------------------------------------------------- resolving a reference

def runbook_aliases(runbook=None, out=None, with_names=False):
    """(aliases {alias: ref}, runbook name, runbook folder) of the active Runbook, or ({}, None, None).
    The Runbook is `runbook`, else $CARTOAGENT_RUNBOOK, else the one an `out` path lies in
    (private/runbooks/<name>/... or runbooks/<name>/...). with_names=True adds a fourth item: the runbook.yaml
    `names:` map {alias or '<alias>/<sample>': {model: Path of the Names table}} ({} without one)."""
    from cartoagent import runbook as rbmod
    name = (runbook or os.environ.get("CARTOAGENT_RUNBOOK") or "").strip() or None
    folder = None
    if name:
        _, folder = rbmod.find(name)
    elif out:
        p = Path(os.path.expanduser(str(out))).absolute()
        for root in rbmod.roots().values():
            if root is None:
                continue
            try:
                rel = p.relative_to(root.absolute())
            except ValueError:
                continue
            if len(rel.parts) > 1 and (root / rel.parts[0] / "runbook.yaml").is_file():
                name, folder = rel.parts[0], root / rel.parts[0]
                break
        if folder is None:   # a relative --out outside the checkout's cwd: match the path pattern
            m = re.search(r"(?:^|/)(private/runbooks|runbooks)/([^/]+)/", str(out))
            if m:
                try:
                    _, folder = rbmod.find(m.group(2), "private" if m.group(1).startswith("private") else "public")
                    name = m.group(2)
                except UserFixableError:
                    folder = None
    if folder is None:
        return ({}, None, None, {}) if with_names else ({}, None, None)
    meta = rbmod.load_meta(folder)
    entries, probs = rbmod.dataset_entries(meta)
    errors = [m for level, m in probs if level == "error"]
    if errors:
        raise UserFixableError(f"{Path(folder) / 'runbook.yaml'}: " + "; ".join(errors))
    aliases = {a: e["ref"] for a, e in entries.items() if e["ref"]}
    if not with_names:
        return aliases, name, Path(folder)
    from cartoagent import names as nmod
    nm, problems = nmod.parse_names_map(meta, folder)
    if problems:
        raise UserFixableError(f"{folder / 'runbook.yaml'}: " + "; ".join(problems))
    return aliases, name, Path(folder), nm


def _local_catalog(p):
    """A local catalog file, or the catalog.yaml / multi-catalog.yaml in a directory."""
    if p.is_file():
        return str(p.resolve())
    for fn in CATALOG_NAMES:
        if (p / fn).is_file():
            return str((p / fn).resolve())
    raise UserFixableError(f"{p}: no {' or '.join(CATALOG_NAMES)} in this directory")


def _remote_catalog(url):
    """A remote catalog file URL as is; for a folder URL the first of CATALOG_NAMES that exists (by GET)."""
    url = to_s3(url)
    if url.split("?", 1)[0].endswith((".yaml", ".yml")):
        return url
    for fn in CATALOG_NAMES:   # cached first: a 403/404 is never cached, so offline the probe must not GET
        ref = _join(url, fn)
        if fetch(ref, cached_only=True) is not None:
            return ref
    for fn in CATALOG_NAMES:
        ref = _join(url, fn)
        if fetch(ref, missing_ok=True) is not None:
            return ref
    raise UserFixableError(f"{url}: no {' or '.join(CATALOG_NAMES)} found there (buckets are never listed; "
                           "give the catalog file URL)")


def resolve_ref(ref, base=None):
    """Catalog of a reference (no Alias): {catalog, id, kind, row, parent}.
    kind: 'path' | 'url' | 'dataset' | 'multisample'; row: the CartoStore index row (dict) or None;
    parent: {id, multi_catalog, sample} when the reference is a Sample of a known Multi-sample dataset."""
    ref = str(ref).strip()
    link = parse_cartoscope_link(ref)
    if link is not None:
        return _resolve_link(link)
    if is_remote(ref):
        return {"catalog": _remote_catalog(ref), "id": None, "kind": "url", "row": None, "parent": None}
    p = Path(os.path.expanduser(ref))
    if base is not None and not p.is_absolute():
        p = Path(base) / p
    if p.exists():
        return {"catalog": _local_catalog(p), "id": None, "kind": "path", "row": None, "parent": None}
    if ref.endswith((".yaml", ".yml")) or "/" in ref:
        raise UserFixableError(f"catalog not found: {p}")
    from cartoagent import cartostore
    hit = cartostore.lookup(ref)
    if hit is None:
        close = cartostore.close_matches(ref)
        raise UserFixableError(f"unknown dataset '{ref}': not a Runbook Alias, a local Catalog, a Catalog URL or a "
                               "CartoStore id" + (f" (did you mean {', '.join(close)}?)" if close else "")
                               + ". Search with `cartoagent datasets search TEXT`")
    kind, row = hit
    if kind == "collection":
        members = [str(x) for x in (row.get("datasets") if row.get("datasets") is not None else [])]
        raise AmbiguousError(f"'{ref}' is a Collection of independent Datasets; pick one", choices=members)
    if kind == "multisample":
        return {"catalog": to_s3(row["multisample"]), "id": ref, "kind": kind, "row": row, "parent": None}
    uri = str(row["uri"]).rstrip("/")
    return {"catalog": _join(uri, row.get("yaml") or "catalog.yaml"), "id": ref, "kind": kind, "row": row,
            "parent": cartostore.parent_multisample(row)}


def _resolve_link(link):
    """resolve_ref() of a parsed CartoScope link (parse_cartoscope_link)."""
    from cartoagent import cartostore
    if link["kind"] == "bookmark":
        raise UserFixableError(f"{link['link']} is a CartoScope Bookmark (a saved view), not a Dataset link: open "
                               "the Dataset it shows by its dataset link (`/dataset?uri=...`) or its CartoStore id")
    if link["kind"] == "uri":
        url = link["url"]
        try:
            hit = cartostore.lookup_uri(url)
        except UserFixableError as e:   # index unreachable (offline, not cached): read the folder directly
            log.debug("CartoStore index not used for %s: %s", url, e)
            hit = None
        if hit is not None:
            log.info("CartoScope link -> CartoStore %s %s", hit[0], hit[1]["id"])
            return resolve_ref(str(hit[1]["id"]))
        return {"catalog": _remote_catalog(url), "id": None, "kind": "url", "row": None, "parent": None}
    coll, plat = link.get("collection"), link.get("platform")
    if coll:
        row = cartostore.find_collection(coll)
        if row.get("multisample"):
            if plat:
                log.info("platform=%s ignored: '%s' is one Multi-sample dataset", plat, row["id"])
            return resolve_ref(str(row["id"]))
        members = cartostore.collection_members(row, plat)
        where = f"Collection {row['id']}" + (f" with platform '{plat}'" if plat else "")
    else:
        members = [str(i) for i in cartostore.search(platform=plat)["id"]]
        where = f"platform '{plat}'"
    if len(members) == 1:
        log.info("CartoScope link -> the one Dataset of %s: %s", where, members[0])
        return resolve_ref(members[0])
    if not members:
        raise UserFixableError(f"no Dataset in {where} (cartoagent datasets search)")
    hint = " ".join(["cartoagent datasets search"] + ([f"--collection {row['id']}"] if coll else [])
                    + ([f"--platform {plat}"] if plat else []))
    raise AmbiguousError(f"{where} holds {len(members)} independent Datasets; pick one ({hint})", choices=members)


def open_dataset(spec, sample=None, model=None, runbook=None, out=None, remote=None, names=None, draft_names=None):
    """Resolve `spec` (Runbook Alias, local Catalog, Catalog URL or CartoStore id; see the module docstring).
    `remote` is accepted for miniagent compatibility and ignored: every Catalog is read where it lives.
    names: --names LAYER:TSV items (or {layer: TSV}); draft_names: apply draft rows of Names tables. None takes
    the command's settings (configure_session)."""
    spec = str(spec).strip()          # zsh: D="-d ds"; .. $D passes ' ds' (no word splitting)
    sample = sample.strip() if isinstance(sample, str) else sample
    aliases, rb_name, rb_dir, names_map = runbook_aliases(runbook, out, with_names=True)
    alias = None
    if spec in aliases:
        alias = spec
        log.info("dataset %s: Alias in runbook %s -> %s", alias, rb_name, aliases[spec])
        res = resolve_ref(aliases[spec], base=rb_dir)
    else:
        try:
            res = resolve_ref(spec)
        except UserFixableError as e:
            if aliases:
                raise UserFixableError(f"{e} Aliases of runbook {rb_name}: {', '.join(aliases)}") from e
            raise
    from cartoagent import names as nmod
    ds = Dataset(alias or res["id"], res["catalog"], sample=sample, model=model, alias=alias,
                 dataset_id=res["id"], index_row=res["row"], parent=res["parent"], runbook=rb_name,
                 runbook_dir=rb_dir, runbook_names=names_map,
                 name_overrides=nmod.parse_overrides(_SESSION["names"] if names is None else
                                                     (list(names.items()) if isinstance(names, dict) else names)),
                 draft_names=_SESSION["draft"] if draft_names is None else draft_names)
    unknown = [m for m in ds.name_overrides if m not in ds._entries()]
    if unknown:
        log.warning("--names: %s not a model of %s/%s (models: %s); ignored for this Dataset", ", ".join(unknown),
                    ds.name, ds.sample, ", ".join(ds._entries()))
    _SESSION["opened"] = (_SESSION["opened"] + [ds])[-_MAX_OPENED:]
    return ds


def open_from_args(args, **kw):
    """open_dataset() with the options of cli.add_dataset_args (dataset, sample, model, runbook, out)."""
    ref = getattr(args, "dataset", None) or getattr(args, "dataset_pos", None)
    if not ref:
        raise UsageError("no dataset given: pass a Dataset (CartoStore id, Alias, Catalog path or URL)")
    kw.setdefault("sample", getattr(args, "sample", None))
    kw.setdefault("model", getattr(args, "model", None))
    kw.setdefault("runbook", getattr(args, "runbook", None))
    kw.setdefault("out", getattr(args, "out", None))
    if getattr(args, "names", None):
        kw.setdefault("names", args.names)
    if getattr(args, "draft_names", None) is not None:
        kw.setdefault("draft_names", bool(args.draft_names))
    ds = open_dataset(ref, **kw)
    cm = getattr(args, "cell_model", None)
    if cm:   # a cell (segmentation) model, or a square-bin model whose squares serve as cells
        cm = canonical_model_id(cm)
        ok = [mid for mid, e in ds._entries().items() if e["kind"] in ("cell", "square")]
        if cm not in ok:
            raise UserFixableError(f"{ds.name}/{ds.sample}: no cell or square model '{cm}'; cell and square "
                                   f"models: {', '.join(ok) or '(none)'}")
        ds.cell_model = cm
    return ds


# ---------------------------------------------------------------- dataset

class Dataset:
    """A Catalog (+ Sample + model). For a Multi-sample dataset, `sample` picks one Sample's catalog.yaml;
    `samples` lists the keys of its multi-catalog.yaml."""

    # Catalogs carry no config-defined layers or decodes (a miniagent registry feature); kept empty so ported
    # callers need no special case.
    extra_layers = {}
    extra_decodes = {}

    def __init__(self, name, catalog, sample=None, model=None, alias=None, dataset_id=None, index_row=None,
                 parent=None, runbook=None, runbook_dir=None, runbook_names=None, name_overrides=None,
                 draft_names=False):
        self.alias = alias
        self.runbook = runbook
        self.runbook_dir = Path(runbook_dir) if runbook_dir else None
        self.runbook_names = dict(runbook_names or {})   # runbook.yaml `names:` (cartoagent.names.parse_names_map)
        self.name_overrides = dict(name_overrides or {})  # --names: {model id: Names table}
        self.draft_names = bool(draft_names)             # --draft-names
        self._names = {}                                 # layer id -> names.resolve() result
        self.catalog_url = str(catalog)
        self.remote = is_remote(self.catalog_url)
        self._row = index_row or {}
        self.parent = parent
        root = load_yaml(self.catalog_url)
        if not isinstance(root, dict):
            raise UserFixableError(f"{self.catalog_url}: not a catalog (expected a mapping)")
        self._root = root
        self.id = dataset_id or root.get("id") or Path(_parent(self.catalog_url)).name
        self.name = name or self.id   # the Alias, else the Dataset id
        desc = self._row.get("description")
        self.description = desc if isinstance(desc, str) and desc.strip() else (self._row.get("name") or None)
        self._multi_root = bool(root.get("samples"))
        if self._multi_root:
            self.samples = [str(s) for s in root["samples"]]
        else:
            self.samples = [parent["sample"] if parent else self.id]
        self.sample = self._pick_sample(sample)
        self.default_model = None
        self.model = canonical_model_id(model)
        if self.model is None:
            lda = [m for m, e in self._entries().items() if e["kind"] not in CELL_LIKE]
            self.model = lda[0] if len(lda) == 1 else None
        if self.model is not None:
            self._entry(self.model)  # validate
        # like the LDA model: a default only when there is exactly one cell model; with several (e.g. cartloader
        # and xeniumranger) the choice is scientific, so cell_entry() asks (AmbiguousError)
        self.cell_models = [m for m, e in self._entries().items() if e["kind"] == "cell"]
        self.cell_model = self.cell_models[0] if len(self.cell_models) == 1 else None

    def __repr__(self):
        return (f"Dataset({self.name!r}, sample={self.sample!r}, model={self.model!r}, "
                f"{'remote' if self.remote else 'local'})")

    # ------------------------------------------------ samples / catalogs

    def _sample_rel(self, key):
        return str(self._root["samples"][key])

    def _index_members(self):
        """Member Dataset ids of this Multi-sample dataset's CartoStore index row ([] without one)."""
        m = self._row.get("datasets")
        return [str(x) for x in m] if m is not None and not isinstance(m, str) else []

    def sample_id(self, key=None):
        """Dataset id of a Sample: its CartoStore id '<multi id>-<key>' when the index lists it as a member,
        else the folder of its catalog.yaml (which may differ, e.g. a multi-catalog redeployed under a later
        date); for a single catalog, the Dataset id."""
        if not self._multi_root:
            return self.id
        key = key or self.sample
        if f"{self.id}-{key}" in self._index_members():
            return f"{self.id}-{key}"
        return self._folder_id(key)

    def _folder_id(self, key):
        """Folder name of a Sample's catalog.yaml (its id in the Catalog)."""
        parts = self._sample_rel(key).rstrip("/").split("/")
        return parts[-2] if len(parts) > 1 else f"{self.id}-{key}"

    def _pick_sample(self, sample):
        if self._multi_root:
            if sample:
                if sample in self.samples:
                    return sample
                # its own Dataset id: CartoStore '<multi id>-<key>' (cartostore.parent_multisample) or folder name
                hit = [k for k in self.samples if sample in (f"{self.id}-{k}", self._folder_id(k))]
                if hit:
                    return hit[0]
                raise UserFixableError(f"sample '{sample}' not in {self.name}: {', '.join(self.samples)}")
            if len(self.samples) == 1:
                return self.samples[0]
            err = AmbiguousError(f"{self.name} is a Multi-sample dataset with {len(self.samples)} Samples "
                                 f"({', '.join(self.samples)}); pass --sample", choices=self.samples)
            err.needs_sample = True   # lets `info` list the Samples instead of failing
            raise err
        only = self.samples[0]
        if sample and sample not in (only, self.id) and not str(self.id).endswith("-" + sample):
            raise UserFixableError(f"sample '{sample}' not in {self.name}: it has one Sample ({only})")
        return only

    @functools.cached_property
    def is_multi_sample(self):
        """True for a Multi-sample dataset or one of its Samples (catalog de/info are then per-sample pixel
        tables and the fit-level ones are shared_*)."""
        if self._multi_root or self.parent:
            return True
        return any(f.get("analysis_type") == "multi-sample" for f in _factor_list(self._root))

    @functools.cached_property
    def _cat(self):
        """(sample catalog dict, folder) of this Sample."""
        if not self._multi_root:
            return self._root, _parent(self.catalog_url)
        url = _join(_parent(self.catalog_url), self._sample_rel(self.sample))
        data = load_yaml(url)
        if not isinstance(data, dict):
            raise UserFixableError(f"{url}: not a catalog (expected a mapping)")
        return data, _parent(url)

    def catalogs(self):
        """Sample catalogs as (dict, folder): the one this Dataset reads."""
        return [self._cat]

    def _cats(self):
        yield self._cat

    def sample_catalog_url(self):
        """Path or URL of this Sample's catalog.yaml."""
        if not self._multi_root:
            return self.catalog_url
        return _join(_parent(self.catalog_url), self._sample_rel(self.sample))

    def _metainfo(self):
        """metainfo.yaml next to the sample catalog (bbox, totals, display names), or {}."""
        return _read_metainfo(self._cat[1])

    # ------------------------------------------------ models

    @functools.lru_cache(maxsize=None)
    def _entries(self):
        """{model id: entry} with kind (family), decode_id, cells_id (square_id for square models), n_factors,
        display_name, cat (the catalog entry), extra_of (always None: no extra decodes in Catalogs)."""
        out = {}
        cat, folder = self._cat
        meta_f = _read_metainfo(folder).get("factors") or []
        for i, f in enumerate(_factor_list(cat)):
            mid = canonical_model_id(f.get("id") or f.get("model_id"))
            if not mid or mid in out:
                continue
            disp = meta_f[i].get("display_name") if i < len(meta_f) and isinstance(meta_f[i], dict) else None
            out[mid] = {"id": mid, "kind": model_family(mid, f), "decode_id": f.get("decode_id"),
                        "cells_id": f.get("cells_id") or f.get("square_id"), "n_factors": _n_from_id(mid),
                        "display_name": disp, "cat": f, "extra_of": None}
        return out

    def entry(self, model=None):
        """Model entry dict {id, kind, decode_id, cells_id, n_factors, display_name, cat}
        (raises AmbiguousError without a model, UserFixableError for an unknown one)."""
        return self._entry(model)

    def _entry(self, model=None):
        mid = canonical_model_id(model) if model is not None else self.model
        if mid is None:
            ids = list(self._entries())
            raise AmbiguousError(f"{self.name}: several models ({', '.join(ids)}); pass --model", choices=ids)
        e = self._entries().get(mid)
        if e is None:
            raise UserFixableError(f"model '{model or mid}' not in {self.name}/{self.sample}: "
                                   f"{', '.join(self._entries())}")
        return e

    def models(self):
        """[{id, kind (lda|cell|square|external: the model family), n_factors, decode_id, cells_id, display_name,
        layers, read_as, extra_of}]."""
        out = []
        for mid, e in self._entries().items():
            n = e["n_factors"] or self._n_factors_cheap(mid)
            out.append({"id": mid, "kind": e["kind"], "n_factors": n, "decode_id": e["decode_id"],
                        "cells_id": e["cells_id"], "display_name": e["display_name"],
                        "layers": self._model_layers(e), "read_as": MODEL_FAMILIES[e["kind"]]["read_as"],
                        "extra_of": None})
        return out

    def family(self, layer=None):
        """Model family of a model or layer id: 'lda' | 'cell' | 'square' | 'external' ('<cell>-cell' has its
        model's family)."""
        lid = canonical_layer_id(layer) if layer else self.model
        if lid is None:
            self._entry(None)   # raises AmbiguousError
        mid = lid[:-5] if lid.endswith("-cell") else lid
        return normalize_kind(self._entry(mid)["kind"])

    def _model_layers(self, e):
        out = []
        if e["decode_id"]:
            out.append(e["id"])
        if e["kind"] in CELL_LIKE and self._cells_source(e) is not None:
            out.append(e["id"] + "-cell")
        return out

    def _cells_source(self, e):
        """Where the '<id>-cell' labels come from: the cells PMTiles, else the boundaries PMTiles (squares;
        cells of a dataset without per-molecule cell ids), or None."""
        cat = e["cat"] or {}
        if e["kind"] == "square":
            return _cat_get(cat, "pmtiles.boundaries")
        return _cat_get(cat, "pmtiles.cells") or _cat_get(cat, "pmtiles.boundaries")

    def layer_ids(self):
        """Annotation layers per molecule: decodes (model ids) and '<cell>-cell'."""
        out = []
        for m in self.models():
            out += m["layers"]
        return out

    def n_factors(self, layer=None):
        """Number of labels of a model or layer."""
        lid = canonical_layer_id(layer) if layer else self.model
        mid = lid[:-5] if lid and lid.endswith("-cell") else lid
        e = self._entry(mid)
        mid = e["id"]
        if e["n_factors"]:
            return int(e["n_factors"])
        n = self._n_factors_cheap(mid)
        if n is None:
            p = self._table(mid, "rgb")
            n = len(read_tsv(p)) if p is not None else None
        if n is None:  # info may omit empty factors (45 of 48 rows in multisample t12-f48)
            df = self.info(mid)
            n = int(df["Factor"].max()) + 1 if df is not None and "Factor" in df.columns else None
        if n is None:
            raise UserFixableError(f"cannot determine the number of factors of {mid}")
        e["n_factors"] = n
        return n

    def _n_factors_cheap(self, mid):
        """K without network: the id (t{w}-f{K}), or a local/cached color table (one row per factor)."""
        e = self._entry(mid)
        if not e["n_factors"]:
            p = self._table(mid, "rgb", cached_only=True)
            if p is not None:
                e["n_factors"] = len(read_tsv(p))
        return e["n_factors"]

    # ------------------------------------------------ file lookup

    @staticmethod
    def _cat_ref(cat_folder, mid, key):
        cat, folder = cat_folder
        ent = next((f for f in _factor_list(cat)
                    if canonical_model_id(f.get("id") or f.get("model_id")) == mid), None)
        v = _cat_get(ent or {}, key)
        return _join(folder, v) if isinstance(v, str) else None

    def _lookup(self, mid, key, cached_only=False, fetch_it=False):
        """Catalog key of a model ('pmtiles.hex', 'rgb', ...): a local Path, a URL (fetched to a cached Path if
        fetch_it or cached_only), or None."""
        self._entry(mid)
        ref = self._cat_ref(self._cat, mid, key)
        if ref is None:
            return None
        if not is_remote(ref):
            return Path(ref) if Path(ref).exists() else None
        if fetch_it or cached_only:
            try:
                return fetch(ref, cached_only=cached_only)
            except UserFixableError as err:
                log.warning("%s", err)
                return None
        return ref

    def _table(self, mid, what, level="model", cached_only=False):
        """Local path (fetched if remote) of a small per-model table: rgb, info, de, model, alias..."""
        e = self._entry(mid)
        multi = (e["cat"] or {}).get("analysis_type") == "multi-sample" or self.is_multi_sample
        key = what
        if what in ("info", "de"):
            if level == "model":
                key = f"shared_{what}" if multi else what
            elif not multi:
                return None  # single-sample catalogs only hold model-level tables
        elif what == "model" and e["kind"] in CELL_LIKE:
            key = "shared_post" if multi else "post"
        p = self._lookup(e["id"], key, cached_only=cached_only, fetch_it=True)
        if p is None and multi and key.startswith("shared_") and level == "model":
            # Samples whose catalog lacks a shared_* key (e.g. xeniumranger): the per-sample table
            p = self._lookup(e["id"], key[len("shared_"):], cached_only=cached_only, fetch_it=True)
        return p

    def table_path(self, model=None, what="model", level="model"):
        """Path of a per-model table (model | info | de | rgb), the one model_matrix/info/de/colors read, or
        None. For a cell model (e.g. a Leiden clustering of segmented cells) model is the cluster pseudobulk
        (`post`, `shared_post` in a Multi-sample dataset)."""
        return self._table(self._entry(model)["id"], what, level)

    def _sample_asset(self, key):
        """Sample-level catalog asset (e.g. 'assets.sge.all') as Path or URL, or None."""
        for cat, folder in self._cats():
            v = _cat_get(cat, key)
            if isinstance(v, dict) and "default" in v:  # basemap sge: {default: dark, dark: ...}
                v = v.get(v["default"])
            if isinstance(v, str):
                ref = _join(folder, v)
                if is_remote(ref):
                    return ref
                if Path(ref).exists():
                    return Path(ref)
        return None

    # ------------------------------------------------ public assets

    def pixel_decode(self, model=None):
        """Local punkst binary decode prefix: Catalogs publish none (decodes are genes PMTiles columns), so None."""
        self._entry(model)
        return None

    def hex_pmtiles(self, model=None):
        return self._lookup(self._entry(model)["id"], "pmtiles.hex")

    def cell_entry(self, cell_model=None):
        """Entry of `cell_model`, else of the only cell model; AmbiguousError (choices: the cell models) when
        the Sample has several, UserFixableError when it has none."""
        if cell_model is not None:
            return self._entry(cell_model)
        if self.cell_model is not None:
            return self._entry(self.cell_model)
        if self.cell_models:
            raise AmbiguousError(f"{self.name}/{self.sample}: several cell models ({', '.join(self.cell_models)}); "
                                 "pass --cell-model", choices=list(self.cell_models))
        raise UserFixableError(f"{self.name}/{self.sample}: no cell model in the Catalog")

    def cells_pmtiles(self, cell_model=None):
        return self._lookup(self.cell_entry(cell_model)["id"], "pmtiles.cells")

    def boundaries_pmtiles(self, cell_model=None):
        return self._lookup(self.cell_entry(cell_model)["id"], "pmtiles.boundaries")

    def cell_clusters(self, cell_model=None):
        """Local cell -> cluster table: not part of a Catalog (use cells_pmtiles()), so None."""
        self.cell_entry(cell_model)
        return None

    def cell_xy(self, cell_model=None):
        """Local cell centroid table: not part of a Catalog (use cells_pmtiles()), so None."""
        self.cell_entry(cell_model)
        return None

    def basemap_names(self):
        """Basemap raster keys of the sample catalog (sge, dapi, hne, topact_1um ...)."""
        names = []
        for cat, _ in self._cats():
            names += [k for k in (cat.get("assets", {}).get("basemap") or {}) if k not in names]
        return names

    def raster_names(self):
        """Raster PMTiles names usable with raster_pmtiles(): basemaps and model rasters."""
        names = self.basemap_names()
        for cat, _ in self._cats():
            for f in _factor_list(cat):
                mid = canonical_model_id(f.get("id"))
                if _cat_get(f, "pmtiles.raster") and mid not in names:
                    names.append(mid)
        return names

    def raster_pmtiles(self, name):
        """Raster PMTiles by basemap key (dapi, sge, topact_1um ...), model id, or file name."""
        key = str(name)
        for cand in (key, key.replace("-", "_"), key.replace("_", "-")):
            ref = self._sample_asset(f"assets.basemap.{cand}")
            if ref is not None:
                return ref
        if canonical_model_id(key) in self._entries():
            return self._lookup(canonical_model_id(key), "pmtiles.raster")
        if key.endswith(".pmtiles"):
            for _, folder in self._cats():
                ref = _join(folder, key)
                if is_remote(ref) or Path(ref).exists():
                    return ref if is_remote(ref) else Path(ref)
        return None

    # ------------------------------------------------ genes

    @functools.cached_property
    def _gene_bins(self):
        ref = self._sample_asset("assets.sge.counts")
        if ref is None:
            return None
        try:
            rows = load_json(ref)
            for g in rows if isinstance(rows, list) else []:
                if isinstance(g, dict) and "count" not in g and "gn" in g:   # older Catalogs name the count 'gn'
                    g["count"] = g["gn"]
            return pd.DataFrame(rows)[["gene", "count", "bin"]]
        except (KeyError, ValueError, TypeError) as e:
            raise UserFixableError(f"{ref}: not a gene/count/bin table ({e})") from e

    def genes(self):
        """DataFrame gene count bin, sorted by gene."""
        df = self._gene_bins
        if df is None:
            raise UserFixableError(f"{self.name}/{self.sample}: no gene list (assets.sge.counts) in the catalog")
        return df.sort_values("gene").reset_index(drop=True)

    def gene_bins(self, genes):
        """{gene: bin} for the requested genes; unknown genes raise with suggestions."""
        df = self._gene_bins
        if df is None:
            raise UserFixableError(f"{self.name}/{self.sample}: no genes_bin_counts.json in the catalog")
        lut = dict(zip(df["gene"], df["bin"]))
        bad = [g for g in genes if g not in lut]
        if bad:
            hints = {g: difflib.get_close_matches(g, list(lut), n=3) for g in bad}
            raise UserFixableError("unknown gene(s): " + "; ".join(
                f"{g}" + (f" (did you mean {', '.join(h)}?)" if h else "") for g, h in hints.items()))
        return {g: int(lut[g]) for g in genes}

    def genes_pmtiles(self, genes=None, max_bins=MAX_GENE_BINS):
        """genes=None: path/URL of genes_all.pmtiles (None when the catalog has none).
        genes given: {path/URL: [genes]} of the genes_bin<N>.pmtiles listed in assets.sge.bins, or
        {genes_all: genes} when the genes span more than `max_bins` bins or a bin is not listed."""
        all_ref = self._sample_asset("assets.sge.all")
        if genes is None:
            return all_ref
        genes = list(dict.fromkeys(genes))
        bins = self.gene_bins(genes)
        by_bin = {}
        for g, b in bins.items():
            by_bin.setdefault(b, []).append(g)
        if len(by_bin) > max_bins and all_ref is not None:
            log.info("%d genes span %d bins (> %d); using genes_all.pmtiles", len(genes), len(by_bin), max_bins)
            return {all_ref: genes}
        refs = self._gene_bin_refs()
        missing = [b for b in by_bin if b not in refs]
        if missing:
            if all_ref is None:
                raise UserFixableError(f"{self.name}/{self.sample}: the Catalog lists no genes PMTiles for bin(s) "
                                       f"{missing} (assets.sge.bins) and no genes_all.pmtiles")
            log.info("bin(s) %s not in assets.sge.bins; using genes_all.pmtiles", missing)
            return {all_ref: genes}
        return {refs[b]: by_bin[b] for b in sorted(by_bin)}

    def _gene_bin_refs(self):
        """{bin number: Path or URL} of the genes PMTiles listed under assets.sge.bins (every file is found
        through the Catalog). The bin number comes from a 'bin<N>.pmtiles' file name, else the list position."""
        out = {}
        for cat, folder in self._cats():
            bins = _cat_get(cat, "assets.sge.bins")
            for i, v in enumerate(bins if isinstance(bins, list) else []):
                if not isinstance(v, str):
                    continue
                m = re.search(r"bin(\d+)\.pmtiles$", v)
                ref = _join(folder, v)
                if is_remote(ref) or Path(ref).exists():
                    out.setdefault(int(m.group(1)) if m else i + 1, ref if is_remote(ref) else Path(ref))
        return out

    # ------------------------------------------------ names, colors, tables

    def alias_table(self, model, key="alias_ai"):
        """Local path of a model's catalog alias table ('alias_ai' = AI aliases, 'alias' = manual aliases;
        '-cell' layer ids map to their model), fetched and cached when remote; None when the catalog has none."""
        mid = canonical_layer_id(model)
        mid = mid[:-5] if mid.endswith("-cell") else mid
        if key not in ("alias_ai", "alias"):
            raise UserFixableError(f"alias_table: key must be 'alias_ai' or 'alias', not {key!r}")
        return self._lookup(mid, key, fetch_it=True)

    def factor_names(self, layer=None):
        """{K: display name}. Precedence: --names overrides > the Runbook's approved Names table (draft rows only
        with --draft-names) > Catalog manual alias > alias_ai > str(K) (cartoagent.names.resolve)."""
        return {k: v[0] for k, v in self.name_sources(layer).items()}

    def name_sources(self, layer=None):
        """{K: (name, source, status)} of a layer; source is override | runbook | catalog_alias | alias_ai | K and
        status draft | approved (Names tables), published (manual alias), draft (alias_ai) or None (K)."""
        from cartoagent import names as nmod
        lid = canonical_layer_id(layer) if layer else self.model
        if lid is None:
            self._entry(None)   # several models: AmbiguousError
        mid = self._entry(lid[:-5] if lid.endswith("-cell") else lid)["id"]
        lid = mid + "-cell" if lid.endswith("-cell") else mid
        if lid not in self._names:
            res = nmod.resolve(self, lid, overrides=self.name_overrides, draft=self.draft_names)
            self._names[lid] = res
            drafts = sorted(k for k, (_, src, st) in res.items() if src in ("runbook", "override") and st == "draft")
            if drafts:
                log.warning("%s %s: draft names applied for K %s (--draft-names): outputs and captions must say "
                            "'draft names'", self.name, lid, nmod._ranges(drafts))
        return dict(self._names[lid])

    def names_summary(self):
        """{layer: {source_counts, draft_used, n[, draft_k, tables]}} of the layers whose names were read."""
        from cartoagent import names as nmod
        out = {}
        for lid, res in self._names.items():
            tables = [t for t in (nmod.runbook_table(self, lid), self.name_overrides.get(lid[:-5] if
                                  lid.endswith("-cell") else lid)) if t is not None]
            out[lid] = nmod.summarize(res, tables)
        return out

    def catalog_aliases(self, layer=None):
        """{'alias_ai': {K: name}, 'alias': {K: name}} from the Catalog's AI and manual alias tables of a model
        (malformed AI aliases cleaned and logged)."""
        lid = canonical_layer_id(layer) if layer else self.model
        mid = lid[:-5] if lid and lid.endswith("-cell") else lid
        mid = self._entry(mid)["id"]
        cache = self.__dict__.setdefault("_catalog_aliases", {})
        if mid in cache:
            return cache[mid]
        found = {"alias_ai": {}, "alias": {}}
        for key, kcol, vcol in (("alias_ai", "index", "alias"), ("alias", "Name", "Alias")):
            p = self._lookup(mid, key, fetch_it=True)
            if p is None:
                continue
            df = read_tsv(p, dtype=str)
            if df.shape[1] < 2:
                continue
            kc = kcol if kcol in df.columns else df.columns[0]
            vc = vcol if vcol in df.columns else df.columns[1]
            fixed = []
            for k, v in zip(df[kc], df[vc]):
                if pd.notna(v) and str(v).strip() and str(k).lstrip("-").isdigit():
                    v = str(v).strip()
                    if key == "alias_ai":
                        v2 = clean_ai_alias(v)
                        if v2 != v:
                            fixed.append(f"{k}:{v!r}")
                        if not v2:
                            continue
                        v = v2
                    found[key][int(k)] = v
            if fixed:
                log.warning("%s/%s %s: %d malformed AI alias(es) in the catalog cleaned (%s); report upstream",
                            self.name, self.sample, mid, len(fixed), ", ".join(fixed[:5]))
        cache[mid] = found
        return found

    def _raw_colors(self, mid):
        from cartoagent import colors as colmod
        p = self._table(mid, "rgb")
        return colmod.read_color_table(p) if p is not None else None

    def colors(self, layer=None):
        """DataFrame K name hex r g b (0-255) for a model or layer ('-cell' reuses the cell model's colors)."""
        from cartoagent import colors as colmod
        lid = canonical_layer_id(layer) if layer else self.model
        names = self.factor_names(lid)
        n = len(names)
        df = self._raw_colors(self._entry(lid[:-5] if lid and lid.endswith("-cell") else lid)["id"])
        if df is None:
            log.warning("%s: no color table for %s; using a generated palette", self.name, lid)
            df = colmod.generated_table(n)
        df = colmod.fill_missing(df, n)
        df = df[df["K"] < n].copy()
        df["name"] = [names.get(int(k), str(k)) for k in df["K"]]
        return df.reset_index(drop=True)

    def model_matrix(self, model=None):
        """genes x factors DataFrame (index gene, int columns K). Cell models: cluster pseudobulk."""
        mid = self._entry(model)["id"]
        p = self._table(mid, "model")
        if p is None:
            raise UserFixableError(f"no model matrix for {mid}")
        df = read_tsv(p)
        df = df.set_index(df.columns[0])
        df.index.name = "gene"
        df.columns = [int(c) if str(c).lstrip("-").isdigit() else c for c in df.columns]
        return df

    def pixel_pseudobulk(self, model=None):
        """Published per-sample pixel-decode pseudobulk (catalog `post`) as a local path, or None."""
        return self._lookup(self._entry(model)["id"], "post", fetch_it=True)

    def info(self, model=None, level="model"):
        """Published factor info (`Factor RGB Weight PostUMI TopGene_*`) or None.
        level='model' (fit-level) or 'sample' (per-sample pixel decode; Multi-sample datasets)."""
        p = self._table(self._entry(model)["id"], "info", level)
        return read_tsv(p) if p is not None else None

    def de(self, model=None, level="model"):
        """Published DE (`gene factor Chi2 pval FoldChange gene_total log10pval`) or None."""
        p = self._table(self._entry(model)["id"], "de", level)
        return read_tsv(p) if p is not None else None

    def top_genes(self, model=None, n=5, level="model"):
        """{K: [genes]} from published info TopGene_pval (or DE by Chi2 with FoldChange > 1)."""
        info = self.info(model, level)
        if info is not None and "TopGene_pval" in info.columns:
            return {int(k): [g.strip() for g in str(v).split(",") if g.strip()][:n]
                    for k, v in zip(info["Factor"], info["TopGene_pval"]) if str(k).lstrip("-").isdigit()}
        de = self.de(model, level)
        if de is None:
            return {}
        de = de[de["FoldChange"] > 1].sort_values("Chi2", ascending=False)
        return {int(k): list(g["gene"][:n]) for k, g in de.groupby("factor")}

    def bbox(self):
        """(xmin, ymin, xmax, ymax) in um from metainfo.yaml size (else the index row)."""
        size = self._metainfo().get("size") or self._row.get("size") or {}
        if all(k in size for k in ("xmin", "ymin", "xmax", "ymax")):
            return tuple(float(size[k]) for k in ("xmin", "ymin", "xmax", "ymax"))
        raise UserFixableError(f"{self.name}/{self.sample}: no bbox (no metainfo.yaml size)")

    def n_molecules(self):
        """Total molecule (count) of the sample: metainfo N.n_count, else the gene count table; None
        when neither is available."""
        n = (self._metainfo().get("N") or {}).get("n_count")
        if n is None:
            try:
                n = int(self.genes()["count"].sum())
            except (UserFixableError, KeyError):
                return None
        return int(n)

    def molecule_density(self):
        """Mean molecules per µm² over the sample bbox (a lower bound for the tissue density), or None."""
        try:
            n, b = self.n_molecules(), self.bbox()
        except UserFixableError:
            return None
        area = (b[2] - b[0]) * (b[3] - b[1])
        return n / area if n and area > 0 else None

    # ------------------------------------------------ Runbook settings, platform, Expansion factor, links

    @functools.cached_property
    def _runbook_meta(self):
        if self.runbook_dir is None or not (self.runbook_dir / "runbook.yaml").is_file():
            return {}
        from cartoagent import runbook as rbmod
        return rbmod.load_meta(self.runbook_dir)

    def runbook_alias(self):
        """This Dataset's Alias in the active Runbook: the one it was opened by, else the Alias whose reference is
        its Dataset id (or its Multi-sample dataset's id); None outside a Runbook."""
        if self.alias:
            return self.alias
        from cartoagent import runbook as rbmod
        entries, _ = rbmod.dataset_entries(self._runbook_meta)
        ids = {i for i in (self.id, (self.parent or {}).get("id"), self.catalog_url) if i}
        hit = [a for a, e in entries.items() if e["ref"] in ids]
        return hit[0] if hit else None

    def runbook_entry(self):
        """{ref, expansion, samples} of this Dataset's Alias in runbook.yaml ({} outside a Runbook)."""
        alias = self.runbook_alias()
        if alias is None:
            return {}
        from cartoagent import runbook as rbmod
        entries, _ = rbmod.dataset_entries(self._runbook_meta)
        return entries.get(alias) or {}

    @functools.cached_property
    def _sample_row(self):
        """The CartoStore index row of this Sample: the row the Dataset was opened by (a single-sample Dataset),
        else looked up by Sample id or Catalog folder, for a Dataset read from CartoStore or a remote URL only
        (a local Catalog never touches the index); {} when unknown."""
        if self._row and not self._multi_root:
            return self._row
        if not self._row and not self.remote:
            return {}
        from cartoagent import cartostore
        try:
            hit = cartostore.lookup(self.sample_id())
            if hit is None or hit[0] != "dataset":
                hit = cartostore.lookup_uri(_parent(self.sample_catalog_url())) if self.remote else None
        except UserFixableError as e:
            log.debug("no CartoStore row for %s/%s: %s", self.name, self.sample, e)
            return {}
        return hit[1] if hit is not None and hit[0] == "dataset" else {}

    def platform(self):
        """Platform name from the CartoStore index (e.g. Xenium-V1, Seq-Scope-X), or None."""
        for row in (self._sample_row, self._row):
            v = (row or {}).get("platform")
            if isinstance(v, str) and v.strip() and v.strip().lower() != "multiple":
                return v.strip()
        return None

    def _context_value(self, key):
        """(value, source) of organism / tissue: runbook.yaml '<alias>/<sample>', then '<alias>', then the
        CartoStore index row; (None, None) when unknown."""
        alias = self.runbook_alias()
        if alias is not None:
            from cartoagent import runbook as rbmod
            ctx, _ = rbmod.context_entries(self._runbook_meta)
            m = ctx.get(key) or {}
            for k in (f"{alias}/{self.sample}", f"{alias}/{self.sample_id()}", alias):
                if k in m:
                    return m[k], f"runbook.yaml {key}.{k}"
        for row in (self._sample_row, self._row):
            v = (row or {}).get(key)
            if isinstance(v, str) and v.strip() and v.strip().lower() != "multiple":
                return v.strip(), "CartoStore index"
        return None, None

    @property
    def organism(self):
        return self._context_value("organism")[0]

    @property
    def tissue(self):
        return self._context_value("tissue")[0]

    @functools.cached_property
    def expansion_info(self):
        """{factor, source, platform, warning}: the Expansion factor of this Sample (its coordinates are tissue µm
        times the factor). Order: runbook.yaml `expansion:` of its Alias > cartoagent/data/expansion.tsv by Dataset
        id (Sample id, then the Multi-sample dataset id), then by platform > 1. `warning` is set when the platform
        or id looks like an expansion assay but neither is listed."""
        plat = self.platform()
        rb = self.runbook_entry().get("expansion")
        if rb is not None:
            return {"factor": float(rb), "source": f"runbook.yaml (Alias {self.runbook_alias()})",
                    "platform": plat, "warning": None}
        table = expansion_table()
        keys = [("dataset", self.sample_id()), ("dataset", self.id), ("dataset", (self.parent or {}).get("id")),
                ("platform", plat)]
        for kind, key in keys:
            if key and (kind, str(key).lower()) in table:
                f, src = table[(kind, str(key).lower())]
                return {"factor": f, "source": f"expansion.tsv {kind} {key}" + (f": {src}" if src else ""),
                        "platform": plat, "warning": None}
        warning = None
        if looks_like_expansion(plat, self.sample_id(), self.id):
            warning = (f"{self.name}/{self.sample}: the platform ({plat or 'unknown'}) or id looks like an expansion "
                       "assay, but cartoagent/data/expansion.tsv does not list it: scale bars and µm/px assume 1x. "
                       "Set `expansion:` for its Alias in runbook.yaml if its coordinates are expanded")
        return {"factor": 1.0, "source": "default", "platform": plat, "warning": warning}

    @property
    def expansion(self):
        """Expansion factor (1.0 for every Dataset that is not an expansion assay); see expansion_info."""
        info = self.expansion_info
        if info["warning"] and not self.__dict__.get("_expansion_warned"):
            log.warning("%s", info["warning"])
            self.__dict__["_expansion_warned"] = True
        return info["factor"]

    def cartoscope_uri(self):
        """The percent-encoded `uri` of this Sample's Catalog folder for a CartoScope launch URL
        (https://<host>/dataset?uri=<this>): 's3/<bucket>/<key>' as the dataset card copies it, or the https URL
        of a folder outside S3. None for a local Catalog (CartoScope cannot open it)."""
        folder = _parent(self.sample_catalog_url())
        if not is_remote(folder):
            return None
        s3 = to_s3(folder).rstrip("/")
        raw = "s3/" + s3[len("s3://"):] if s3.startswith("s3://") else s3
        return urllib.parse.quote(raw, safe="")

    # ------------------------------------------------ summary

    def describe(self):
        """JSON-able summary used by `cartoagent info`."""
        def s(v):
            return None if v is None else str(v)

        meta = self._metainfo()
        try:
            bbox = list(self.bbox())
        except UserFixableError:
            bbox = None
        n_genes = (meta.get("N") or {}).get("n_genes")
        n_mol = (meta.get("N") or {}).get("n_count")
        if n_genes is None and self._gene_bins is not None:
            n_genes, n_mol = len(self._gene_bins), int(self._gene_bins["count"].sum())
        assets = {"genes_all": s(self.genes_pmtiles()),
                  "n_gene_bins": int(self._gene_bins["bin"].max()) if self._gene_bins is not None else None,
                  "rasters": self.raster_names()}
        if self.model is not None:
            assets["hex_pmtiles"] = s(self.hex_pmtiles())
        if self.cell_model is not None:
            assets.update({"cells_pmtiles": s(self.cells_pmtiles()),
                           "boundaries_pmtiles": s(self.boundaries_pmtiles()),
                           "cell_profiles": s(self.table_path(self.cell_model, "model"))})
        multi = None
        if self._multi_root:
            multi = {"id": self.id, "catalog": self.catalog_url, "sample": self.sample}
        elif self.parent:
            multi = dict(self.parent)
        exp = dict(self.expansion_info)
        if exp["warning"]:
            log.warning("%s", exp["warning"])
        elif exp["factor"] != 1:
            log.info("%s/%s: Expansion factor %gx (%s): scale bars and µm/px are tissue µm", self.name, self.sample,
                     exp["factor"], exp["source"])
        (org, org_src), (tis, tis_src) = self._context_value("organism"), self._context_value("tissue")
        return {
            "name": self.name, "id": self.id, "alias": self.alias, "runbook": self.runbook,
            "description": self.description,
            "mode": "remote" if self.remote else "local", "catalog": self.catalog_url,
            "sample_catalog": self.sample_catalog_url(),
            "multi_sample": self.is_multi_sample, "multi_sample_dataset": multi,
            "samples": self.samples, "sample": self.sample, "sample_id": self.sample_id(),
            "model": self.model, "default_model": self.default_model, "cell_model": self.cell_model,
            "cell_models": list(self.cell_models),
            "models": self.models(), "layers": self.layer_ids(),
            "bbox": bbox, "n_genes": n_genes, "n_molecules": n_mol, "assets": assets,
            "platform": exp.pop("platform"), "expansion": exp,
            "organism": org, "organism_source": org_src, "tissue": tis, "tissue_source": tis_src,
            "cartoscope_uri": self.cartoscope_uri(),
        }


@functools.lru_cache(maxsize=None)
def _read_metainfo(folder):
    ref = _join(folder, "metainfo.yaml")
    if not is_remote(ref) and not Path(ref).exists():
        return {}
    try:
        p = fetch(ref, missing_ok=True)
        return (yaml.safe_load(p.read_text()) or {}) if p is not None else {}
    except (UserFixableError, yaml.YAMLError) as e:
        log.debug("no metainfo.yaml: %s", e)
        return {}


def _n_from_id(mid):
    m = re.fullmatch(r"t\d+-f(\d+)(?:-.*)?", mid or "")
    return int(m.group(1)) if m else None


# ---------------------------------------------------------------- Sample sheet

SHEET_MISSING = ("", "todo", "tbd", "?")   # a value written as one of these counts as not given


def _multi_samples(ds):
    """(multi-catalog root dict, Multi-sample dataset id) of the Multi-sample dataset `ds` is or belongs to, or
    (None, None) for an independent Dataset."""
    if ds._multi_root:
        return ds._root, ds.id
    if ds.parent and ds.parent.get("multi_catalog"):
        root = load_yaml(ds.parent["multi_catalog"])
        if isinstance(root, dict) and root.get("samples"):
            return root, ds.parent.get("id") or root.get("id")
    return None, None


def sheet_samples(ds):
    """(Sample keys, {name: Sample key}) that a Sample sheet of `ds` may name: the keys of its multi-catalog.yaml
    (each also by its Dataset id '<multi id>-<key>' and its Catalog folder name), or the one Sample of an
    independent Dataset (also by its Dataset id). A multi-catalog.yaml whose n_samples disagrees with the Samples
    it lists exits 4."""
    root, mid = _multi_samples(ds)
    if root is None:
        return [ds.sample], {ds.sample: ds.sample, str(ds.id): ds.sample}
    samples = root["samples"]
    if not isinstance(samples, dict):
        raise UserFixableError(f"{mid}: multi-catalog.yaml samples must map key -> catalog path")
    keys = [str(k) for k in samples]
    n = root.get("n_samples")
    if n is not None and str(n).strip().isdigit() and int(n) != len(keys):
        raise UserFixableError(f"{mid}: multi-catalog.yaml says n_samples {n} but lists {len(keys)} Samples")
    lut = {}
    for k in keys:
        parts = str(samples[k]).rstrip("/").split("/")
        for name in (k, f"{mid}-{k}", parts[-2] if len(parts) > 1 else None):
            if name:
                lut.setdefault(str(name), k)
    return keys, lut


def _sheet_rows(ds, sheet):
    """([(name as written, {field: value}, basis)], source label) of the Sample sheet: the TSV `sheet`, else the
    runbook.yaml `samples:` of the Dataset's Alias; ([], None) when there is none."""
    if sheet is not None:
        p = Path(os.path.expanduser(str(sheet)))
        if not p.is_file():
            raise UserFixableError(f"Sample sheet not found: {p}")
        df = read_tsv(p, dtype=str, keep_default_na=False, na_values=[])
        if "sample" not in df.columns:
            raise UserFixableError(f"{p}: a Sample sheet needs a 'sample' column, then one column per field and a "
                                   "'basis' column (where the values came from)")
        rows = []
        for r in df.to_dict("records"):
            name = str(r.pop("sample")).strip()
            basis = str(r.pop("basis", "") or "").strip() or None
            rows.append((name, r, basis))
        return rows, str(p)
    from cartoagent import runbook as rbmod
    s = ds.runbook_entry().get("samples")
    if s is None:
        return [], None
    errors = [m for m in rbmod._check_samples(s) if "no basis" not in m]
    if errors:
        raise UserFixableError(f"runbook.yaml samples of '{ds.runbook_alias()}': " + "; ".join(errors))
    rows = [(str(k), {f: v for f, v in rec.items() if f != "basis"}, rec.get("basis")) for k, rec in s.items()]
    return rows, f"runbook.yaml samples of '{ds.runbook_alias()}'"


def sample_metadata(ds, sheet=None, require=None):
    """The Sample sheet of a Dataset: {Sample key: {field: value, ..., 'basis': text or None}}, in the order of
    multi-catalog.yaml, for the Samples it lists. Values are inferred metadata (patient, organ, condition, ...)
    that the user or the agent wrote down with their basis, never Catalog facts.

    Read from the TSV `sheet` (columns: sample, one per field, basis), else from runbook.yaml (`samples:` of the
    Dataset's Alias); {} when there is none and nothing is required. A row may name a Sample by its key, its
    Dataset id or its Catalog folder. Unknown Samples, a Sample given twice, or a value that is a list or mapping
    exit 4. Values '', TODO, TBD and ? count as not given. `require`: field name(s) that every Sample of the
    Dataset must have (e.g. the grouping field of a comparison); when one lacks it, AmbiguousError (exit 3) whose
    choices are the fields every Sample has, or UserFixableError (exit 4) when no field is given for every Sample."""
    from cartoagent import runbook as rbmod
    require = [require] if isinstance(require, str) else list(require or [])
    keys, lut = sheet_samples(ds)
    rows, source = _sheet_rows(ds, sheet)
    if not rows:
        if require:
            raise UserFixableError(f"{ds.name}: no Sample sheet (needed for {', '.join(require)}): add `samples:` "
                                   "to the Dataset's Alias in runbook.yaml or pass a TSV (sample, fields..., basis)")
        return {}
    unknown = [n for n, _, _ in rows if n not in lut]
    if unknown:
        raise UserFixableError(f"{source}: not a Sample of {ds.name}: {', '.join(unknown)} (Samples: "
                               f"{', '.join(keys)})")
    seen, dups = {}, []
    for n, _, _ in rows:
        k = lut[n]
        if k in seen:
            dups.append(f"{k} ({seen[k]} and {n})" if seen[k] != n else k)
        seen[k] = n
    if dups:
        raise UserFixableError(f"{source}: Sample given more than once: {', '.join(dups)}")
    out = {}
    for n, rec, basis in rows:
        vals = {}
        for f, v in rec.items():
            f = str(f).strip()
            if v is None or (isinstance(v, float) and v != v):
                continue
            if not isinstance(v, rbmod.SAMPLE_SCALARS):
                raise UserFixableError(f"{source}: Sample {n} field '{f}' must be one value, not {type(v).__name__}")
            if isinstance(v, str):
                if v.strip().lower() in SHEET_MISSING:
                    continue
                v = v.strip()
            vals[f] = v
        vals["basis"] = str(basis).strip() if basis is not None and str(basis).strip() else None
        out[lut[n]] = vals
    out = {k: out[k] for k in keys if k in out}
    no_basis = [k for k, v in out.items() if not v["basis"]]
    if no_basis:
        log.warning("%s: no basis for Sample(s) %s: say where each value came from", source, ", ".join(no_basis))
    for field in require:
        lacking = [k for k in keys if field not in out.get(k, {})]
        if lacking:
            have = sorted(f for f in {f for v in out.values() for f in v} - {"basis"}
                          if all(f in out.get(k, {}) for k in keys))
            if not have:
                raise UserFixableError(f"{source}: field '{field}' is missing for Sample(s) {', '.join(lacking)}, "
                                       "and no field is given for every Sample: fill in the Sample sheet for every "
                                       f"Sample of {ds.name} ({', '.join(keys)})")
            raise AmbiguousError(f"{source}: field '{field}' is missing for Sample(s) {', '.join(lacking)}; fill it "
                                 "in, or pick a field every Sample has", choices=have)
    absent = [k for k in keys if k not in out]
    if absent:
        log.info("%s: Sample(s) not in the Sample sheet: %s", source, ", ".join(absent))
    log.info("Sample sheet of %s: %s (%d Samples)", ds.name, source, len(out))
    return out


def sample_groups(ds, field, sheet=None):
    """{Sample key: value of `field`} for every Sample of the Dataset (sample_metadata with require=field)."""
    meta = sample_metadata(ds, sheet=sheet, require=[field])
    keys, _ = sheet_samples(ds)
    return {k: meta[k][field] for k in keys}
