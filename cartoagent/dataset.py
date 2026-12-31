"""Dataset resolver: Runbook Alias | local Catalog | Catalog URL | CartoStore id -> concrete files.

    ds = open_dataset("xenium-human-kidney-igan-bull2024-20260516")              # CartoStore Dataset id
    ds = open_dataset("xenium-human-kidney-igan-healthy-multisample-20260717", sample="igan")
    ds = open_dataset("kidney", runbook="kidney-first-look")                      # Alias of a Runbook
    ds = open_dataset("path/to/catalog-dir")                                      # local Catalog
    ds = open_dataset("path/to/run-dir")                                          # local Run directory

A reference resolves in this order (docs/adr/0001-public-catalogs-only.md, 0010-local-ficture2-route.md; glossary
in CONTEXT.md):
  (a) an Alias in the `datasets:` map of the active Runbook (--runbook, $CARTOAGENT_RUNBOOK, the Runbook
      folder an --out path lies in, or else the Runbook the current folder lies in; a word that is an Alias only
      of other Runbooks is an error that names them); its value is resolved by (b)-(e), a relative path against
      the Runbook folder;
      an Alias with `local:` and `public:` uses the local path when it exists on this machine, else the public
      reference (with a warning), and `public:` names the public copy of the local data;
  (b) a local Run directory (cartoagent.fic.find_run: <dir> with fic/samples/*/ficture.params.json, given as <dir>,
      <dir>/fic, <dir>/cartl, <dir>/cartl/samples/<s> or that folder's catalog.yaml): its cartl/ Catalog
      (Access mode 'local-run'), or, with no cartl/ Catalog, its public copy (Alias public:, metainfo.yaml
      source.catalog, or its id in the CartoStore index; 'local-fic'; none found exits 4);
      a local catalog.yaml / multi-catalog.yaml, or a directory holding one ('local-catalog');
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

Access mode (ds.access, set once when the Dataset opens): 'remote' (s3://, https://, CartoStore id, CartoScope
link: the PMTiles route only, CartoScope from the Catalog itself), 'local-run', 'local-catalog' or 'local-fic'. In a
Run directory the Sample's FICTURE2 output is `ds.fic` (cartoagent.fic.FicSample, None in AWS Lambda) and the hooks
pixel_decode / tiled_prefix / hex_results / cell_clusters / cell_xy return its files; the Catalog serves everything
else. A local Dataset has a CartoScope Launch URL only through a verified public copy (public_copy()).
provenance_record() is the Dataset part of a command's provenance.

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
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd
import yaml

from cartoagent import fic as ficmod
from cartoagent import paths
from cartoagent.errors import AmbiguousError, ToolFailure, UsageError, UserFixableError
from cartoagent.tsv import read_tsv

log = logging.getLogger("cartoagent")

CATALOG_NAMES = ("catalog.yaml", "multi-catalog.yaml")   # folder probe order
MAX_GENE_BINS = 10   # more bins than this -> use genes_all.pmtiles
MAX_AGE_HOURS = 24   # cached remote files (catalogs, tables) older than this are downloaded again
ACCESS_MODES = ("remote", "local-run", "local-catalog", "local-fic")
PUBLIC_COPY_BBOX_TOL_UM = 1.0   # the local bbox may reach at most this far outside a public copy's (rounding
                                # of coord_range vs metainfo size; ADR 0010)
PUBLIC_COPY_BBOX_COVER_FRAC = 0.01   # ... and the public copy's may reach at most this share of its width / height
                                     # (+ the tol) beyond the local one: its metainfo size is rounded up (1.6-1.9 µm
                                     # seen), while a cropped or partial local run is not the same Dataset
# Model tables of local data and of its public copy must agree value by value within these (a file-format
# allowance, not a threshold tuned on data): cartloader and FICTURE2 write model tables with 3 decimals ('%.3f'),
# so a table written again from a reread copy can move by one unit in the last place (PUBLIC_COPY_MODEL_ATOL), and large
# values printed from float32 by at most about 1e-7 of their size (PUBLIC_COPY_MODEL_RTOL covers it). Checked 2026-11-09
# on two Xenium Run directories: fic/<m>.model.tsv, the cartl/ copy and the public copy were identical.
PUBLIC_COPY_MODEL_ATOL = 1e-3
PUBLIC_COPY_MODEL_RTOL = 1e-6
PUBLIC_COPY_MODEL_SHOW = 5   # genes named in a mismatch message
HASH_MAX_BYTES = 32 << 20   # provenance fingerprints: sha256 up to this size, else size and mtime
# Catalog keys a further decode of a Run directory reads from its model: the fit, not the decode
FIT_KEYS = ("rgb", "model", "info", "de", "shared_info", "shared_de", "alias", "alias_ai")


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
    m = _EMBEDDED_URL_RE.search(_unquote_all(s))   # a Catalog URL anywhere in the link (the earlier fallback)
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
        log.warning("%s; using the cached copy (%.0f h old)", getattr(e, "short", e), age)
        return dest


NO_NETWORK_ADVICE = ("Run the command once more. If it fails the same way, no command can read the data from "
                     "here: stop and tell the user to allow network access for commands in their coding tool (or "
                     "to connect this computer to the network); do not copy a cache from another folder. The "
                     "setting for each coding tool is in docs/coding-agents.md of the checkout; a session that is "
                     "already running keeps its setting, so start a new one with the same prompt, word for word.")


class NoNetwork(ToolFailure, UserFixableError):
    """A remote file could not be read because the server could not be reached: its name could not be looked up,
    or the connection was refused, blocked or timed out (a coding agent that runs its commands in a sandbox
    without network access; a machine that is not online). Exit code 5, the code of a failed read; the `error`
    key of the JSON result is this name. It is also a UserFixableError, so that code which goes on without an
    optional remote file (the CartoStore index, a public copy) still does."""


def network_failure(e):
    """In plain words why the server could not be reached, when `e` (raised by urlopen or while reading) is a
    failed name lookup or a failed connection; None for anything else (a truncated body, a bad URL)."""
    if isinstance(e, urllib.error.HTTPError):
        return None
    reason = e.reason if isinstance(e, urllib.error.URLError) else e
    detail = str(reason).strip() or type(reason).__name__
    if isinstance(reason, socket.gaierror):
        return f"the name of the server could not be looked up ({detail})"
    if isinstance(reason, TimeoutError):
        return f"the server did not answer in time ({detail})"
    if isinstance(reason, (ConnectionError, PermissionError)):
        return f"the connection was refused or blocked ({detail})"
    if isinstance(e, urllib.error.URLError):
        return f"the server could not be reached ({detail})"
    return None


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
        why = network_failure(e)
        if why:
            err = NoNetwork(f"cannot read {ref}: {why}. {NO_NETWORK_ADVICE}")
            err.short = f"cannot read {ref}: {why}"     # for the warning when a cached copy is used instead
            raise err from e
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
    sq016/sq008: an entry with square_id or kind 'square') or 'external' (anything else: scres*, ...).
    The rule is cartoagent-lite's (cartoagent_lite.datasets.model_family, ADR 0022)."""
    from cartoagent import lite
    return lite.load("datasets", needs=("model_family",)).model_family(mid, cat_entry, is_cell)


def hexagon_file(cat_entry):
    """(Catalog key, file) of a model's hexagon file from its Catalog entry: the file under pmtiles.hex when the
    Catalog lists one, else under pmtiles.hex_coarse (older Catalogs: hexagons that do not overlap), else (None,
    None); pmtiles.hex_fine (hexagons that overlap) is never used. The rule is cartoagent-lite's
    (cartoagent_lite.datasets.hexagon_file, ADR 0022)."""
    from cartoagent import lite
    return lite.load("datasets", needs=("hexagon_file",)).hexagon_file(cat_entry or {})


def hexagon_stop(cat_entry, mid):
    """The sentence for a model whose only hexagon file has overlapping hexagons (pmtiles.hex_fine), else None
    (cartoagent_lite.datasets.hexagon_stop)."""
    from cartoagent import lite
    return lite.load("datasets", needs=("hexagon_stop",)).hexagon_stop(cat_entry or {}, mid)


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
    (personal/<name>/... or runbooks/<name>/...). with_names=True adds a fourth item: the runbook.yaml
    `names:` map {alias or '<alias>/<sample>': {model: Path of the Names table}} ({} without one)."""
    meta, entries, name, folder = _runbook_context(runbook, out)
    if folder is None:
        return ({}, None, None, {}) if with_names else ({}, None, None)
    aliases = {a: _alias_ref(e) for a, e in entries.items() if _alias_ref(e)}
    if not with_names:
        return aliases, name, Path(folder)
    from cartoagent import names as nmod
    nm, problems = nmod.parse_names_map(meta, folder)
    if problems:
        raise UserFixableError(f"{folder / 'runbook.yaml'}: " + "; ".join(problems))
    return aliases, name, Path(folder), nm


def _alias_ref(e):
    """The reference of an Alias entry: `ref`, else `public`, else `local` (None when it has none)."""
    for k in ("ref", "public", "local"):
        v = e.get(k)
        if v is not None and str(v).strip():
            return str(v).strip()
    return None


def _alias_target(alias, e, rb_dir):
    """(reference to resolve, public copy hint) of an Alias entry: its `local:` path when that exists on this
    machine (the hint is then `public:`, else `ref:`), else `public:` / `ref:` with a warning when a `local:` was
    given; an Alias with only a missing `local:` exits 4."""
    local, pub = e.get("local"), e.get("public") or e.get("ref")
    if local:
        lp = Path(os.path.expanduser(str(local)))
        if not lp.is_absolute() and rb_dir is not None:
            lp = Path(rb_dir) / lp
        if lp.exists():
            hint = str(pub).strip() if pub and str(pub).strip() != str(local).strip() else None
            return str(lp), hint
        if not pub:
            raise UserFixableError(f"Alias '{alias}': local path {lp} not found on this machine and the Alias has no "
                                   "public: reference")
        log.warning("Alias '%s': local path %s not found on this machine; using its public Catalog %s", alias, lp,
                    pub)
    return _alias_ref(e) if not local else str(pub).strip(), None


def _runbook_context(runbook=None, out=None):
    """(runbook.yaml dict, Alias entries {alias: {ref, local, public, ...}}, Runbook name, folder) of the active
    Runbook (see runbook_aliases), or (None, {}, None, None)."""
    name, folder, _ = _active_runbook(runbook, out)
    if folder is None:
        return None, {}, None, None
    from cartoagent import runbook as rbmod
    meta = rbmod.load_meta(folder)
    entries, probs = rbmod.dataset_entries(meta)
    errors = [m for level, m in probs if level == "error"]
    if errors:
        raise UserFixableError(f"{Path(folder) / 'runbook.yaml'}: " + "; ".join(errors))
    return meta, entries, name, Path(folder)


HERE = "here"   # _active_runbook: the Runbook was not named; it is the one the current folder lies in


def _active_runbook(runbook=None, out=None):
    """(name, folder, how) of the active Runbook, or (None, None, None). how: 'given' (--runbook or
    $CARTOAGENT_RUNBOOK), 'out' (the Runbook an --out path lies in) or HERE (none of these: the Runbook the
    current folder lies in). For HERE the name is the one `--runbook` would be given on that Runbook's pages (the
    `name:` of its runbook.yaml, else the name of its folder), so a Record holds the same text either way."""
    from cartoagent import runbook as rbmod
    name = (runbook or os.environ.get("CARTOAGENT_RUNBOOK") or "").strip() or None
    folder, how = None, None
    if name:
        _, folder = rbmod.find(name)
        how = "given"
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
        if folder is None:   # a relative --out written from elsewhere: match the path pattern of a tier
            m = re.search(r"(?:^|/)(personal|runbooks)/([^/]+)/", str(out))
            if m:
                try:
                    _, folder = rbmod.find(m.group(2), "personal" if m.group(1) == "personal" else None)
                    name = m.group(2)
                except UserFixableError:
                    folder = None
        if folder is not None:
            how = "out"
    if folder is None:
        here = rbmod.standing_in()
        # an --out path inside another Runbook folder (a copy that no place cartoagent looks in holds, so the
        # lines above did not find it): the command writes there, so the Runbook the user stands in is not
        # taken for it. No Runbook is active then, as before the current folder counted.
        there = rbmod.runbook_above(out) if out and here is not None else None
        if there is not None and there != Path(here).resolve():
            log.debug("--out lies in the Runbook folder %s and the current folder in %s: neither is used to "
                      "look up Aliases (give --runbook)", there, here)
            here = None
        if here is not None:
            name, folder, how = rbmod._own_name(here) or here.name, here, HERE
    if folder is None:
        return None, None, None
    return name, Path(folder), how


def _local_catalog(p):
    """A local catalog file, or the catalog.yaml / multi-catalog.yaml in a directory."""
    if p.is_file():
        return str(p.resolve())
    for fn in CATALOG_NAMES:
        if (p / fn).is_file():
            return str((p / fn).resolve())
    raise UserFixableError(f"{p}: no catalog.yaml, multi-catalog.yaml or fic/samples here (not a Catalog folder or "
                           "a Run directory)")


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


def resolve_ref(ref, base=None, public=None, sample=None):
    """Catalog of a reference (no Alias): {catalog, id, kind, row, parent[, run]}.
    kind: 'path' | 'url' | 'dataset' | 'multisample' | 'run'; row: the CartoStore index row (dict) or None;
    parent: {id, multi_catalog, sample} when the reference is a Sample of a known Multi-sample dataset.
    kind 'run' (a local Run directory, cartoagent.fic.find_run) adds `run` (see _resolve_run); `public` is the
    public copy hint (an Alias `public:`) and `sample` picks one of several cartl/ Catalogs."""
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
        root = ficmod.find_run(p)
        if root is not None:
            if base is None:
                _refuse_id_shadowed(ref, p)
            return _resolve_run(root, p.absolute(), public=public, sample=sample)
        nested = ficmod.nested_fic(p)
        if nested is not None and not any((p / fn).is_file() for fn in CATALOG_NAMES):
            raise UserFixableError(f"FICTURE2 output is at {nested}/fic; pass -d {nested} (the folder that holds "
                                   "fic/samples)")
        return {"catalog": _local_catalog(p), "id": None, "kind": "path", "row": None, "parent": None}
    if ref.endswith((".yaml", ".yml")) or "/" in ref:
        raise UserFixableError(f"catalog not found: {p}")
    from cartoagent import cartostore
    hit = cartostore.lookup(ref)
    if hit is None:
        close = cartostore.close_matches(ref)
        err = UserFixableError(f"unknown dataset '{ref}': not a Runbook Alias, a local Catalog, a Catalog URL or a "
                               "CartoStore id" + (f" (did you mean {', '.join(close)}?)" if close else "")
                               + ". Search with `cartoagent datasets search TEXT`")
        err.unknown_dataset = ref   # open_dataset: the word may be an Alias of a Runbook that was not named
        raise err
    kind, row = hit
    if kind == "collection":
        members = [str(x) for x in (row.get("datasets") if row.get("datasets") is not None else [])]
        raise AmbiguousError(f"'{ref}' is a Collection of independent Datasets; pick one", choices=members)
    if kind == "multisample":
        return {"catalog": to_s3(row["multisample"]), "id": ref, "kind": kind, "row": row, "parent": None}
    uri = str(row["uri"]).rstrip("/")
    return {"catalog": _join(uri, row.get("yaml") or "catalog.yaml"), "id": ref, "kind": kind, "row": row,
            "parent": cartostore.parent_multisample(row)}


def _refuse_id_shadowed(ref, p):
    """A bare name (no '/', '.', '~') that is both a Run directory under the current folder and a CartoStore id is
    ambiguous: a CartoStore id means the public Catalog (Access mode remote), a folder the local run, and the
    two give different numbers (fic vs pmtiles Route). Exit 3 with an unambiguous spelling of each. An unreadable
    index (offline, not cached) leaves the local folder."""
    if "/" in ref or ref.startswith((".", "~")) or os.sep in ref:
        return
    from cartoagent import cartostore
    try:
        hit = cartostore.lookup(ref)
    except UserFixableError:
        return
    if hit is None or hit[0] not in ("dataset", "multisample"):
        return
    row = hit[1]
    url = (to_s3(row["multisample"]) if hit[0] == "multisample"
           else _join(str(row["uri"]).rstrip("/"), row.get("yaml") or "catalog.yaml"))
    raise AmbiguousError(f"'{ref}' is both a local Run directory ({p.absolute()}) and a CartoStore id: pass "
                         f"./{ref} for the local run (its FICTURE2 output) or the Catalog URL for the public Dataset",
                         choices=[f"./{ref}", url])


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


# ---------------------------------------------------------------- Run directories and public copies

def _sample_folder_key(catalog, root):
    """The cartl Sample folder of a single-sample catalog.yaml, or None for one with no Sample folder
    (cartl/catalog.yaml, <dir>/catalog.yaml)."""
    folder = Path(catalog).resolve().parent
    root = Path(root).resolve()
    return None if folder in (root, root / "cartl") else folder.name


def _multi_sample_map(mroot, fsamples):
    """{multi-catalog Sample key: fic Sample or None}: by the key, else by its catalog folder name."""
    out = {}
    for k, rel in (mroot.get("samples") or {}).items():
        k = str(k)
        hit = ficmod.match_samples([k], fsamples)[k]
        if hit is None:
            parts = str(rel).rstrip("/").split("/")
            if len(parts) > 1:
                hit = ficmod.match_samples([parts[-2]], fsamples)[parts[-2]]
        out[k] = hit
    return out


def _resolve_run(root, p, public=None, sample=None):
    """resolve_ref() of a local Run directory `root` reached through the path `p`. Returns kind 'run' with
    `run` = {root, fic_samples, sample_map {Catalog Sample key ('' for a single-sample Catalog): fic Sample or None},
    catalog_local, multi, public_hint[, public_copy]}.

    The Catalog of record is the cartl/ Catalog (fic.local_catalogs; the one `p` names when it names one; a
    multi-catalog.yaml before single ones; several single Catalogs ask, exit 3, unless `sample` names one). A
    cartl/ without a catalog counts as absent: the Run directory then pairs with its public copy (local-fic,
    _resolve_fic_only). Nothing is synthesized and nothing falls back per asset to a remote Catalog."""
    root = Path(root)
    fsamples = ficmod.fic_samples(root)
    cats, multi = ficmod.local_catalogs(root)
    run = {"root": str(root), "fic_samples": fsamples, "public_hint": public}
    if not cats and multi is None:
        return _resolve_fic_only(root, run, public, sample)
    named = _named_fic_sample(root, p, fsamples)
    if named is not None and sample and str(sample) in fsamples and str(sample) != named:
        raise UserFixableError(f"-d names the FICTURE2 Sample folder fic/samples/{named} but --sample is {sample}: "
                               "pass one of them")
    pick_key = None
    if p.is_file() or any((p / fn).is_file() for fn in CATALOG_NAMES):
        catalog = Path(_local_catalog(p))
    elif named is not None:
        # -d <run>/fic/samples/<s>[/...]: that fic Sample's Catalog, never another one (no fallback)
        catalog, pick_key = _catalog_of_fic_sample(root, named, cats, multi, fsamples)
    elif multi is not None:
        catalog = multi
    elif len(cats) == 1:
        catalog = next(iter(cats.values()))
    else:
        keys = [k for k in cats if k is not None]
        pick = [k for k in keys if sample and (k == sample or k.endswith("-" + str(sample)))]
        if len(pick) != 1:
            raise AmbiguousError(f"{root}: cartl/ holds {len(keys)} Catalogs and no multi-catalog.yaml; point -d at "
                                 "one (cartl/samples/<sample>) or pass --sample", choices=keys)
        catalog = cats[pick[0]]
    catalog = catalog.resolve()
    croot = load_yaml(str(catalog))
    if isinstance(croot, dict) and croot.get("samples"):
        sm = _multi_sample_map(croot, fsamples)
    else:
        key = _sample_folder_key(catalog, root)
        if key is None and sample and sample in fsamples:
            sm = {"": sample}
        else:
            sm = {"": ficmod.match_samples([key], fsamples)[key]}
    run.update(catalog_local=True, sample_map=sm, multi=bool(isinstance(croot, dict) and croot.get("samples")))
    log.info("Run directory %s: Catalog %s, FICTURE2 Sample folders (fic/samples/): %s", root, catalog,
             ", ".join(fsamples))
    out = {"catalog": str(catalog), "id": None, "kind": "run", "row": None, "parent": None, "run": run}
    if pick_key is not None:   # the Multi-sample key of the fic Sample -d named (open_dataset's default --sample)
        out["sample"] = pick_key
    return out


def _named_fic_sample(root, p, fsamples):
    """The fic Sample a path names (<run>/fic/samples/<s> or a file under it), or None."""
    try:
        rel = Path(p).absolute().relative_to(Path(root).absolute() / "fic" / "samples")
    except ValueError:
        return None
    return rel.parts[0] if rel.parts and rel.parts[0] in fsamples else None


def _catalog_of_fic_sample(root, named, cats, multi, fsamples):
    """(catalog Path, Multi-sample key or None) of the cartl Catalog that holds the fic Sample `named`. A Sample
    without its own Catalog exits 4: a partial cartl/ is never completed with another Sample's Catalog or a
    remote one (ADR 0010)."""
    if multi is not None:
        sm = _multi_sample_map(load_yaml(str(multi)) or {}, fsamples)
        keys = [k for k, v in sm.items() if v == named]
        if keys:
            return multi, keys[0]
    else:
        for k, cat in cats.items():
            if (k is None and fsamples == [named]) or (k is not None and
                                                      ficmod.match_samples([k], fsamples)[k] == named):
                return cat, None
    have = [k for k in cats if k is not None]
    raise UserFixableError(f"the FICTURE2 Sample folder fic/samples/{named} has no Catalog in {root}/cartl (Catalogs: "
                           f"{', '.join(have) or 'one with no Sample folder'}); a partial cartl/ is not completed "
                           "with another Sample's or a remote Catalog: build its Catalog into cartl/samples/"
                           f"{named}/, or pick a Sample that has one (-d {root} --sample ...)")


def _metainfo_source(folder):
    """(catalog URL, sha256) of the `source:` a local Catalog copy's metainfo.yaml records, or (None, None)."""
    src = _read_metainfo(str(folder)).get("source")
    if not isinstance(src, dict):
        return None, None
    cat, sha = src.get("catalog"), src.get("sha256")
    return (str(cat).strip() if cat else None), (str(sha).strip().lower() if sha else None)


FOUND_THROUGH = {"alias": "the Runbook Alias public:", "metainfo": "the local metainfo.yaml source",
                 "index-id": "the CartoStore index, same id"}


def found_through(how):
    """How a public copy was found (its matched_by label), in words for messages."""
    return FOUND_THROUGH.get(how, how)


def _public_copy_candidates(hint, meta_src, ids, problems):
    """Public copy candidates [(reference, matched_by)], in order: the Alias `public:` ('alias'), the local
    metainfo.yaml source.catalog ('metainfo'), then each id the CartoStore index lists ('index-id'; looked up
    only when the earlier candidates failed). A failed index read is added to `problems`."""
    seen = set()
    for ref, how in ((hint, "alias"), (meta_src, "metainfo")):
        if ref and str(ref) not in seen:
            seen.add(str(ref))
            yield str(ref), how
    from cartoagent import cartostore
    for i in ids:
        if not i or i in seen:
            continue
        try:
            hit = cartostore.lookup(i)
        except UserFixableError as e:
            problems.append(f"CartoStore index not readable ({e})")
            return
        if hit is not None and hit[0] in ("dataset", "multisample"):
            seen.add(i)
            yield i, "index-id"


def _sha256(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _bbox_diff(a, b):
    return None if a is None or b is None else max(abs(float(x) - float(y)) for x, y in zip(a, b))


def public_copy_checks(local_ids, public_ids, local_models=None, public_models=None, local_bbox=None, public_bbox=None,
                sha256=None, public_catalog=None):
    """(checks, problems) of a public copy candidate. checks: id {ok, local, public_copy}; models {ok, common,
    local_only, public_copy_only}; bbox {ok, max_diff_um, tol_um}; sha256 {ok, expected, actual}. ok None = not checked
    (no bbox on one side, no recorded sha256, models not compared); a public copy is accepted when no check is False.
    The sha256 is the one a local copy's metainfo.yaml records for its source catalog.yaml; it is checked against
    the public copy's catalog file(s) `public_catalog` (a URL or a list: ok when one of them has it) however the public
    copy was found (Alias, metainfo source or CartoStore id), so a redeployed or other build at another URL is
    refused."""
    local_ids = [i for i in dict.fromkeys(local_ids) if i]
    public_ids = [i for i in dict.fromkeys(public_ids) if i]
    checks, problems = {}, []
    ok = bool(set(local_ids) & set(public_ids))
    checks["id"] = {"ok": ok, "local": local_ids, "public_copy": public_ids}
    if not ok:
        problems.append(f"id {', '.join(public_ids) or '?'} is not the local id ({', '.join(local_ids) or '?'})")
    if local_models is not None and public_models is not None:
        common = [m for m in local_models if m in public_models]
        checks["models"] = {"ok": bool(common), "common": common,
                            "local_only": [m for m in local_models if m not in public_models],
                            "public_copy_only": [m for m in public_models if m not in local_models]}
        if not common:
            problems.append(f"no model in common (local {', '.join(local_models)}; "
                            f"public copy {', '.join(public_models)})")
    else:
        checks["models"] = {"ok": None}
    d = _bbox_diff(local_bbox, public_bbox)
    # how far the local bbox reaches outside the public copy's (a public copy's metainfo size may be rounded up to
    # its raster grid, so its far corner can lie beyond the coord_range)
    out = uncovered = None
    if d is not None:
        out = max(public_bbox[0] - local_bbox[0], public_bbox[1] - local_bbox[1], local_bbox[2] - public_bbox[2],
                  local_bbox[3] - public_bbox[3])
        # how far the public copy's reaches beyond the local one, beyond the rounding allowance (a cropped local run)
        w, h = abs(public_bbox[2] - public_bbox[0]), abs(public_bbox[3] - public_bbox[1])
        uncovered = max(local_bbox[0] - public_bbox[0] - PUBLIC_COPY_BBOX_COVER_FRAC * w,
                        local_bbox[1] - public_bbox[1] - PUBLIC_COPY_BBOX_COVER_FRAC * h,
                        public_bbox[2] - local_bbox[2] - PUBLIC_COPY_BBOX_COVER_FRAC * w,
                        public_bbox[3] - local_bbox[3] - PUBLIC_COPY_BBOX_COVER_FRAC * h)
    tol = PUBLIC_COPY_BBOX_TOL_UM
    checks["bbox"] = {"ok": None if d is None else (out <= tol and uncovered <= tol),
                      "max_diff_um": None if d is None else round(d, 4),
                      "max_outside_um": None if out is None else round(out, 4), "tol_um": PUBLIC_COPY_BBOX_TOL_UM,
                      "cover_frac": PUBLIC_COPY_BBOX_COVER_FRAC,
                      "local": list(local_bbox) if local_bbox else None,
                      "public_copy": list(public_bbox) if public_bbox else None}
    if out is not None and out > PUBLIC_COPY_BBOX_TOL_UM:
        problems.append(f"the local bbox {list(local_bbox)} lies {out:.2f} µm outside the public copy's "
                        f"{list(public_bbox)} "
                        f"(> {PUBLIC_COPY_BBOX_TOL_UM:g} µm)")
    if uncovered is not None and uncovered > PUBLIC_COPY_BBOX_TOL_UM:
        problems.append(f"the public copy's bbox {list(public_bbox)} reaches {d:.2f} µm beyond the local "
                        f"{list(local_bbox)} (more than {PUBLIC_COPY_BBOX_COVER_FRAC:.0%} of its size + "
                        f"{PUBLIC_COPY_BBOX_TOL_UM:g} µm: a cropped or partial local run is not the same Dataset)")
    if sha256 and public_catalog:
        cats = [public_catalog] if isinstance(public_catalog, (str, Path)) else list(dict.fromkeys(public_catalog))
        actuals = [_sha256(fetch(c)) for c in cats]
        actual = sha256 if sha256 in actuals else actuals[0]
        checks["sha256"] = {"ok": actual == sha256, "expected": sha256, "actual": actual}
        if actual != sha256:
            problems.append(f"catalog sha256 {actual[:12]}.. differs from the {sha256[:12]}.. the local copy records "
                            "(the public Catalog was redeployed or is another build)")
    else:
        checks["sha256"] = {"ok": None}
    return checks, problems


def read_model_table(path):
    """A model table (genes x factors; first column the gene) as a float DataFrame with string labels."""
    df = read_tsv(path)
    df = df.set_index(df.columns[0])
    df.index = [str(g) for g in df.index]
    df.columns = [str(c).lstrip("#") for c in df.columns]
    return df.apply(pd.to_numeric, errors="coerce")


def _factor_order(cols):
    """Factor columns in numeric order when they are all integers, else as given."""
    cols = list(cols)
    return sorted(cols, key=int) if all(c.lstrip("-").isdigit() for c in cols) else cols


def _some(names, n=PUBLIC_COPY_MODEL_SHOW):
    names = sorted(names)
    return ", ".join(names[:n]) + (f" and {len(names) - n} more" if len(names) > n else "")


def model_value_checks(local, public_copy, atol=PUBLIC_COPY_MODEL_ATOL, rtol=PUBLIC_COPY_MODEL_RTOL):
    """(checks, problems) comparing the model tables of local data and its public copy, model by model.

    local, public_copy: {model id: DataFrame (genes x factors, read_model_table) or None when that side has no table}.
    checks: {ok, atol, rtol, models: {model: {ok, genes_local, genes_public_copy, genes_only_local,
    genes_only_public_copy, factors_local, factors_public_copy, n_values, n_differ, max_abs_diff, max_rel_diff, worst
    {gene, factor, local, public_copy}, reason}}}. A model is ok when both tables have the same genes (in any order),
    the same number of factors and every value within atol + rtol * |public_copy value| (numpy.isclose; factors compared
    in numeric order). ok None: a table was missing on one side (reason). The overall ok is False when any model
    differs, None when no model could be compared."""
    import numpy as np
    out, problems = {}, []
    for mid in sorted(set(local) | set(public_copy)):
        a, b = local.get(mid), public_copy.get(mid)
        if a is None or b is None:
            out[mid] = {"ok": None, "reason": "no model table in the " + ("local data" if a is None else
                                                                           "public copy")}
            continue
        ga, gb = set(a.index), set(b.index)
        r = {"genes_local": len(ga), "genes_public_copy": len(gb),
             "genes_only_local": sorted(ga - gb)[:PUBLIC_COPY_MODEL_SHOW],
             "genes_only_public_copy": sorted(gb - ga)[:PUBLIC_COPY_MODEL_SHOW], "factors_local": a.shape[1],
             "factors_public_copy": b.shape[1]}
        why = []
        if ga != gb:
            if ga - gb:
                why.append(f"{len(ga - gb)} gene(s) only in the local table ({_some(ga - gb)})")
            if gb - ga:
                why.append(f"{len(gb - ga)} gene(s) only in the public copy ({_some(gb - ga)})")
        if a.shape[1] != b.shape[1]:
            why.append(f"{a.shape[1]} factors in the local table, {b.shape[1]} in the public copy")
        if not why:
            ca, cb = _factor_order(a.columns), _factor_order(b.columns)
            genes = list(a.index)
            va = a.loc[genes, ca].to_numpy(dtype=float)
            vb = b.loc[genes, cb].to_numpy(dtype=float)
            close = np.isclose(va, vb, rtol=rtol, atol=atol, equal_nan=True)
            d = np.abs(va - vb)
            d = np.where(np.isnan(d) & close, 0.0, d)
            big = np.maximum(np.abs(va), np.abs(vb))
            rel = np.divide(d, big, out=np.zeros_like(d), where=big > 0)
            n_diff = int((~close).sum())
            r.update(n_values=int(close.size), n_differ=n_diff,
                     max_abs_diff=float(np.nanmax(d)) if d.size else 0.0,
                     max_rel_diff=float(np.nanmax(rel)) if rel.size else 0.0)
            if n_diff:
                i, j = np.unravel_index(int(np.nanargmax(np.where(close, -1.0, d))), d.shape)
                r["worst"] = {"gene": genes[i], "factor": ca[j], "local": float(va[i, j]),
                              "public_copy": float(vb[i, j])}
                why.append(f"{n_diff:,} of {close.size:,} values differ by more than {atol:g} + {rtol:g} x value "
                           f"(largest: gene {genes[i]}, factor {ca[j]}: {va[i, j]:g} here, {vb[i, j]:g} in the "
                           "public copy)")
        r["ok"] = not why
        out[mid] = r
        if why:
            problems.append(f"model {mid}: " + "; ".join(why))
    oks = [r["ok"] for r in out.values() if r["ok"] is not None]
    return {"ok": (all(oks) if oks else None), "atol": atol, "rtol": rtol, "models": out}, problems


def _no_public_copy_message(root, ids, problems):
    return (f"{root}: FICTURE2 output (fic/) but no cartl/ Catalog, and no public Catalog of the same Dataset was "
            "found" + (f" ({'; '.join(problems)})" if problems else "") + ". Supply one: a Runbook Alias with "
            f"`local: {root}` and `public: <CartoStore id or s3:// Catalog URL>`; a cartl/samples/<sample>/"
            "metainfo.yaml whose source.catalog names it; or the Dataset deployed to CartoStore under its id ("
            + (", ".join(ids) or "unknown") + "). No Catalog is synthesized from fic/")


def _resolve_fic_only(root, run, public, sample):
    """resolve_ref() of a Run directory with fic/ and no cartl/ Catalog: its public copy is the Catalog of record
    (Access mode 'local-fic'); without a verified one, exit 4 naming the ways to supply it."""
    fsamples = run["fic_samples"]
    ids = ficmod.id_candidates(root)
    meta_src = meta_sha = None
    for mp in (sorted(root.glob("cartl/samples/*/metainfo.yaml")) + sorted(root.glob("cartl/*/metainfo.yaml"))
               + [root / "cartl" / "metainfo.yaml"]):
        if mp.is_file():
            meta_src, meta_sha = _metainfo_source(mp.parent)
            if meta_src:
                break
    problems = []
    for ref, how in _public_copy_candidates(public, meta_src, ids, problems):
        try:
            res = resolve_ref(ref)
        except (UserFixableError, AmbiguousError) as e:
            problems.append(f"{ref} (from {found_through(how)}): {e}")
            continue
        if not is_remote(res["catalog"]):
            problems.append(f"{ref} (from {found_through(how)}): {res['catalog']} is not a Catalog in a public bucket")
            continue
        troot = load_yaml(res["catalog"])
        if not isinstance(troot, dict):
            problems.append(f"{ref} (from {found_through(how)}): {res['catalog']} is not a catalog")
            continue
        tid = res["id"] or troot.get("id")
        tcats = [res["catalog"]] + [_join(_parent(res["catalog"]), str(rel))
                                    for rel in (troot.get("samples") or {}).values()]
        checks, probs = public_copy_checks(ids, [tid, (res.get("parent") or {}).get("id")], sha256=meta_sha,
                                    public_catalog=tcats if meta_sha else None)
        if probs:
            problems.append(f"{ref} (from {found_through(how)}): " + "; ".join(probs))
            continue
        if troot.get("samples"):
            sm = _multi_sample_map(troot, fsamples)
        elif len(fsamples) == 1:
            sm = {"": fsamples[0]}
        elif sample and sample in fsamples:
            sm = {"": sample}
        else:
            hit = ficmod.match_samples([str(tid)], fsamples)[str(tid)]
            if hit is None:
                raise AmbiguousError(f"{root}: which FICTURE2 Sample folder (fic/samples/) is the public Catalog "
                                     f"{tid}? pass --sample",
                                     choices=fsamples)
            sm = {"": hit}
        run.update(catalog_local=False, sample_map=sm, multi=bool(troot.get("samples")),
                   public_copy={"id": tid, "catalog_url": res["catalog"], "matched_by": how, "checks": checks})
        log.info("Run directory %s has no cartl/ Catalog: the file list and factor tables come from its public "
                 "copy %s (the same Dataset online, found through %s)", root, tid, found_through(how))
        return {"catalog": res["catalog"], "id": res["id"], "kind": "run", "row": res["row"],
                "parent": res["parent"], "run": run}
    raise UserFixableError(_no_public_copy_message(root, ids, problems))


def _detect_run(catalog):
    """The `run` dict of a local catalog that belongs to a Run directory (a Dataset built from a bare catalog
    path, e.g. by names.open_located), or None."""
    p = Path(str(catalog))
    root = ficmod.find_run(p)
    if root is None:
        return None
    try:
        return _resolve_run(root, p.absolute())["run"]
    except (UserFixableError, AmbiguousError) as e:
        log.debug("%s: not opened as a Run directory (%s)", catalog, e)
        return None


def _aliases_for(spec, runbook, out):
    """runbook_aliases(with_names=True) for open_dataset. When no Runbook was named and the one the current
    folder lies in cannot be read (a runbook.yaml with a mistake, or a folder that only happens to hold a file of
    that name), a `spec` that is not one of its Aliases is opened as it was before, with one warning; a `spec`
    that is one of its Aliases gets the error."""
    try:
        return runbook_aliases(runbook, out, with_names=True)
    except UserFixableError as e:
        if _active_runbook(runbook, out)[2] != HERE:
            raise
        try:
            is_alias = spec in runbook_aliases(runbook, out)[0]
        except UserFixableError:
            is_alias = False
        if is_alias:
            raise
        log.warning("the Runbook folder you are in is not used to look up names of Datasets (Aliases): %s", e)
        return {}, None, None, {}


def _warn_other_meaning(spec, target, rb_name):
    """One warning when a word opened as an Alias only because the user stands in that Runbook's folder (no
    Runbook was named) would mean something else outside it: a folder or file of that name in the current
    folder, or a CartoStore id. The Alias is still used; the warning says how to ask for the other one. The
    CartoStore index is looked at only when it is on this computer already (a warning never downloads)."""
    if str(target).strip() == spec:
        return
    use = f"it is read here as the name (Alias) the Runbook {rb_name} gives to a Dataset ({target}), because " \
          "the command was typed inside that Runbook's folder"
    try:
        if Path(spec).exists():
            log.warning("'%s' is also a folder or file in the current folder; %s. For the folder, type ./%s",
                        spec, use, spec)
            return
        from cartoagent import cartostore
        for fn in ("datasets.parquet", "collections.parquet"):
            ref = _join(cartostore.index_url(), fn)
            if is_remote(ref) and not remote_cache_path(ref).is_file():
                return
        hit = cartostore.lookup(spec)
    except Exception as e:   # noqa: BLE001 - only a warning is at stake
        log.debug("other meanings of %s not looked up: %s", spec, e)
        return
    if hit is not None:
        log.warning("'%s' is also a CartoStore id; %s. For the CartoStore Dataset, type the command outside the "
                    "Runbook's folder or give its Catalog URL (cartoagent datasets search %s)", spec, use, spec)


MAX_RUNBOOKS_NAMED = 5   # Runbooks listed when a word is an Alias of other Runbooks


def _runbooks_with_alias(spec, active_dir=None):
    """The Runbooks (other than the active one) that give the Alias `spec` to a Dataset, at most
    MAX_RUNBOOKS_NAMED + 1 of them: [{runbook, location, option}], where `option` is the `--runbook X` that
    reaches that Runbook from the current folder. [] when the word cannot be an Alias or the look fails (this
    only words an error)."""
    if not spec or "/" in spec or os.sep in spec or is_remote(spec):
        return []
    from cartoagent import runbook as rbmod
    try:
        active = Path(active_dir).resolve() if active_dir is not None else None
        found = [r for r in rbmod.with_alias(spec) if Path(r["path"]).resolve() != active]
        return [{"runbook": r["name"], "location": r["location"], "option": rbmod.option(r["path"]).strip(),
                 "folder": str(r["path"])}
                for r in found[:MAX_RUNBOOKS_NAMED + 1]]
    except Exception as e:   # noqa: BLE001 - a hint never replaces the error it words
        log.debug("Runbooks with the Alias %s not listed: %s", spec, e)
        return []


def _alias_elsewhere_message(spec, found, active=None):
    """The 'unknown dataset' message for a word that is an Alias of other Runbooks (`found`, from
    _runbooks_with_alias)."""
    import shlex
    from cartoagent import tools
    # the whole command to type, when a cartoagent command is running and it names no Runbook yet
    line = tools.command_line() if tools._STATE.get("argv") is not None else None
    if line and any(w == "--runbook" or w.startswith("--runbook=") for w in line):
        line = None
    typed = shlex.join(line) if line else None
    head = f"unknown dataset '{spec}'" + (f" in the Runbook {active}" if active else "") + ": "
    shown = found[:MAX_RUNBOOKS_NAMED]
    where = shown[0].get("folder")
    inside = "(or type the command inside that Runbook's folder" + (f", {where}" if where else "") + ")"
    if len(found) == 1:
        r = found[0]
        fix = f"Add the Runbook: {typed} {r['option']}" if typed else f"Give that Runbook: {r['option']}"
        return (f"{head}'{spec}' is a name (Alias) that the Runbook {r['runbook']} gives to a Dataset. "
                f"{fix}   {inside}.")
    more = ", and more" if len(found) > len(shown) else ""
    names = ", ".join(f"{r['runbook']} ({r['location']})" for r in shown) + more
    fix = f"{typed} {shown[0]['option']}" if typed else shown[0]["option"]
    return (f"{head}'{spec}' is a name (Alias) that several Runbooks give to a Dataset, and not always to the "
            f"same one: {names}. Add the Runbook you mean, for example: {fix}   {inside}.")


def open_dataset(spec, sample=None, model=None, runbook=None, out=None, remote=None, names=None, draft_names=None):
    """Resolve `spec` (Runbook Alias, Run directory, local Catalog, Catalog URL or CartoStore id; see the module
    docstring). `remote` is accepted for the earlier compatibility and ignored: the input decides the Access mode.
    names: --names LAYER:TSV items (or {layer: TSV}); draft_names: apply draft rows of Names tables. None takes
    the command's settings (configure_session)."""
    spec = str(spec).strip()          # zsh: D="-d ds"; .. $D passes ' ds' (no word splitting)
    sample = sample.strip() if isinstance(sample, str) else sample
    aliases, rb_name, rb_dir, names_map = _aliases_for(spec, runbook, out)
    alias, hint = None, None
    if spec in aliases:
        alias = spec
        _, entries, _, _ = _runbook_context(runbook, out)
        target, hint = _alias_target(alias, entries.get(alias) or {"ref": aliases[spec]}, rb_dir)
        if _active_runbook(runbook, out)[2] == HERE:
            # no Runbook was named: say, as the other commands do, when the Runbook the user stands in is not
            # the one its name leads to from elsewhere (a copy); otherwise the line below is enough
            from cartoagent import runbook as rbmod
            rbmod.find(rb_name)
            _warn_other_meaning(spec, target, rb_name)
        log.info("dataset %s: Alias in runbook %s -> %s", alias, rb_name, target)
        res = resolve_ref(target, base=rb_dir, public=hint, sample=sample)
    else:
        try:
            res = resolve_ref(spec, sample=sample)
        except UserFixableError as e:
            known = f" Aliases of runbook {rb_name}: {', '.join(aliases)}" if aliases else ""
            if known and not str(e).rstrip().endswith("."):
                known = "." + known
            if getattr(e, "unknown_dataset", None) is not None:
                found = _runbooks_with_alias(spec, rb_dir)
                if found:
                    err = UserFixableError(_alias_elsewhere_message(spec, found, rb_name) + known)
                    err.result = {"alias_of_runbooks": found}   # cli.invoke: `result` of the --json error
                    raise err from e
            if known:
                raise UserFixableError(f"{e}{known}") from e
            raise
    from cartoagent import names as nmod
    if sample is None and res.get("sample"):   # -d <run>/fic/samples/<s> of a Multi-sample Run directory
        sample = res["sample"]
    ds = Dataset(alias or res["id"], res["catalog"], sample=sample, model=model, alias=alias,
                 dataset_id=res["id"], index_row=res["row"], parent=res["parent"], runbook=rb_name,
                 runbook_dir=rb_dir, runbook_names=names_map,
                 name_overrides=nmod.parse_overrides(_SESSION["names"] if names is None else
                                                     (list(names.items()) if isinstance(names, dict) else names)),
                 draft_names=_SESSION["draft"] if draft_names is None else draft_names,
                 run=res.get("run"), public_hint=hint)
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
    `samples` lists the keys of its multi-catalog.yaml.

    In a Run directory (`run`, from resolve_ref kind 'run'; found from a local catalog path when not given;
    run=False never looks) `fic_sample` is the Sample's fic/samples folder (may differ from `sample`, e.g. 'rep1'
    vs the Catalog id) and `fic` its FicSample (None in AWS Lambda or when the Sample has no FICTURE2 output).
    `access` records the Access mode (see _init_access); `public_hint` is an Alias `public:`."""

    # Catalogs carry no config-defined layers or decodes (an earlier registry feature, deferred by ADR 0010); kept
    # empty so ported callers need no special case. A Run directory's own further decodes are entries with extra_of.
    extra_layers = {}
    extra_decodes = {}

    def __init__(self, name, catalog, sample=None, model=None, alias=None, dataset_id=None, index_row=None,
                 parent=None, runbook=None, runbook_dir=None, runbook_names=None, name_overrides=None,
                 draft_names=False, run=None, public_hint=None):
        self.alias = alias
        self.runbook = runbook
        self.runbook_dir = Path(runbook_dir) if runbook_dir else None
        self.runbook_names = dict(runbook_names or {})   # runbook.yaml `names:` (cartoagent.names.parse_names_map)
        self.name_overrides = dict(name_overrides or {})  # --names: {model id: Names table}
        self.draft_names = bool(draft_names)             # --draft-names
        self._names = {}                                 # layer id -> names.resolve() result
        self._hex_said = set()                           # models whose hex_coarse file was said (say_hex_key)
        self.catalog_url = str(catalog)
        self.remote = is_remote(self.catalog_url)
        self._row = index_row or {}
        self.parent = parent
        if run is None and not self.remote:
            run = _detect_run(self.catalog_url)
        self.run = run or None
        self.run_root = Path(self.run["root"]) if self.run else None
        self._public_hint = public_hint or (self.run or {}).get("public_hint")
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
        self._init_fic()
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
        self._init_access()

    def __repr__(self):
        a = self.access
        browser = a["launch_from"] or ("no" if a["public_copy_checked"] else "?")
        return (f"Dataset({self.name!r}, sample={self.sample!r}, model={self.model!r}, mode={a['mode']} "
                f"fic={'yes' if a['fic'] else 'no'} browser={browser})")

    # ------------------------------------------------ Access mode, Run directory, public copy

    def _init_fic(self):
        """fic_sample / fic of the chosen Sample in a Run directory (ADR 0010); a Sample known only from the
        Catalog gets no fic route."""
        self.fic_sample, self.fic, self._fic_reader, self._fic_used = None, None, None, []
        if not self.run:
            return
        key = self.sample if self._multi_root else ""
        name = (self.run.get("sample_map") or {}).get(key)
        if not name:
            return
        self.fic_sample = name
        self._fic_reader = ficmod.FicSample(self.run_root, name)
        if ficmod.route_allowed():
            self.fic = self._fic_reader
        else:
            log.info("%s: AWS Lambda reads Catalogs only; the fic route is off", self.name)

    def _init_access(self):
        """ds.access, set once: {mode (ACCESS_MODES), fic (the fic route is available), fic_root, fic_sample,
        catalog_local, browser (a Launch URL exists), launch_from ('self' | 'public_copy' | None), public_copy (dict |
        None), public_copy_checked (public_copy() ran; always for remote and local-fic), public_copy_problem,
        lambda}."""
        if self.run is None:
            mode = "remote" if self.remote else "local-catalog"
        else:
            mode = "local-run" if self.run.get("catalog_local", True) else "local-fic"
        public_copy = None
        if mode == "local-fic":
            public_copy = dict(self.run.get("public_copy") or {})
            self._check_fic_public_copy(public_copy)
        uri = self.cartoscope_uri() if mode in ("remote", "local-fic") else None
        self.access = {
            "mode": mode, "fic": self.fic is not None,
            "fic_root": str(self.run_root / "fic") if self.run_root else None, "fic_sample": self.fic_sample,
            "catalog_local": not self.remote, "browser": uri is not None,
            "launch_from": None if uri is None else ("self" if mode == "remote" else "public_copy"),
            "public_copy": public_copy, "public_copy_checked": mode in ("remote", "local-fic"),
            "public_copy_problem": None,
            "lambda": not ficmod.route_allowed()}

    def _catalog_bbox(self):
        size = self._metainfo().get("size") or self._row.get("size") or {}
        if all(k in size for k in ("xmin", "ymin", "xmax", "ymax")):
            return tuple(float(size[k]) for k in ("xmin", "ymin", "xmax", "ymax"))
        return None

    def _fic_bbox(self):
        cr = self._fic_reader.coord_range() if self._fic_reader is not None else None
        return tuple(cr[k] for k in ("xmin", "ymin", "xmax", "ymax")) if cr else None

    def _check_fic_public_copy(self, public_copy):
        """local-fic: the public copy (the Catalog of record) must share models with the FICTURE2 output and
        agree on the bbox (public_copy_checks); exit 4 with the difference otherwise."""
        fs = self._fic_reader
        if fs is not None:
            cat_models = [canonical_model_id(f.get("id") or f.get("model_id")) for f in _factor_list(self._cat[0])]
            checks, probs = public_copy_checks([public_copy.get("id")], [public_copy.get("id")], fs.models(),
                                               [m for m in cat_models if m], self._fic_bbox(), self._catalog_bbox())
            public_copy["checks"] = dict(public_copy.get("checks") or {}, models=checks["models"], bbox=checks["bbox"])
            if probs:
                raise UserFixableError(f"{self.run_root}: the public Catalog {public_copy.get('catalog_url')} "
                                       f"(found through {found_through(public_copy.get('matched_by'))}) does not "
                                       "match the local "
                                       "FICTURE2 output: "
                                       + "; ".join(probs))
        public_copy.update(sample=self.sample, sample_catalog_url=self.sample_catalog_url(),
                    cartoscope_uri=self.cartoscope_uri())

    def _local_ids(self):
        return [i for i in dict.fromkeys((self.sample_id(), f"{self.id}-{self.sample}" if self._multi_root else None,
                                          self.id, (self.parent or {}).get("id"))) if i]

    def _open_public_copy(self, ref):
        """The Dataset a public copy reference opens (same Sample), or None when its Catalog is not remote."""
        res = resolve_ref(ref)
        if not is_remote(res["catalog"]):
            return None
        err = None
        for s in dict.fromkeys((self.sample, self.fic_sample, None)):
            try:
                return Dataset(None, res["catalog"], sample=s, dataset_id=res["id"], index_row=res["row"],
                               parent=res["parent"], run=False)
            except UserFixableError as e:
                err = e
        raise err

    def public_copy(self, require=False):
        """The verified public copy of a local Dataset: {id, catalog_url, sample_catalog_url, sample, matched_by
        (alias | metainfo | index-id), checks (public_copy_checks), cartoscope_uri}, or None (also for a remote Dataset,
        which is public itself). Looked up once, on first call: the Alias `public:`, the local metainfo.yaml
        source.catalog, then the Sample id in the CartoStore index (a cached index works offline). Updates
        access (public_copy, browser, launch_from, public_copy_problem). require=True exits 4 with the reasons when
        there is none."""
        a = self.access
        if a["mode"] == "remote":
            return None
        if not a["public_copy_checked"]:
            public_copy, problems = self._find_public_copy()
            uri = (public_copy or {}).get("cartoscope_uri")
            a.update(public_copy=public_copy, public_copy_checked=True, browser=uri is not None,
                     launch_from="public_copy" if uri else None,
                     public_copy_problem=None if public_copy else (
                         "; ".join(problems) or "the Runbook Alias has no public:, metainfo.yaml names no source "
                                                "Catalog, and the id is not in the CartoStore index"))
            if public_copy:
                log.info("%s/%s: public copy %s (the same Dataset online, found through %s)", self.name,
                         self.sample, public_copy["id"], found_through(public_copy["matched_by"]))
        if require and a["public_copy"] is None:
            raise UserFixableError(f"{self.name}/{self.sample} is local ({a['mode']}) and has no verified "
                                   f"public copy: {a['public_copy_problem']}")
        return a["public_copy"]

    def _find_public_copy(self):
        from cartoagent.errors import CartoagentError
        problems = []
        ids = self._local_ids()
        msrc, msha = _metainfo_source(self._cat[1])
        for ref, how in _public_copy_candidates(self._public_hint, msrc, ids, problems):
            try:
                public_copy = self._open_public_copy(ref)
                if public_copy is None:
                    problems.append(f"{ref} (from {found_through(how)}): not a Catalog in a public bucket")
                    continue
                try:
                    tb = public_copy.bbox()
                except UserFixableError:
                    tb = None
                public_models = list(public_copy._entries())
                checks, probs = public_copy_checks(
                    ids, [public_copy.sample_id(), public_copy.id], list(self._entries()), public_models,
                    self._catalog_bbox() or self._fic_bbox(), tb, sha256=msha,
                    public_catalog=[public_copy.sample_catalog_url(), public_copy.catalog_url] if msha else None)
                if self._fic_reader is not None:
                    # local-run: the analysis reads fic/, so the FICTURE2 output itself must match the public copy too
                    # (a cartl/ copied from the public copy always matches it, whatever fic/ holds)
                    fchecks, fprobs = public_copy_checks(ids, ids, self._fic_reader.models(), public_models,
                                                         self._fic_bbox(), tb)
                    checks["fic"] = {"models": fchecks["models"], "bbox": fchecks["bbox"]}
                    probs = probs + [f"FICTURE2 output: {x}" for x in fprobs]
            except CartoagentError as e:
                problems.append(f"{ref} (from {found_through(how)}): {e}")
                continue
            if probs:
                problems.append(f"{ref} (from {found_through(how)}): " + "; ".join(probs))
                continue
            return {"id": public_copy.sample_id(), "catalog_url": public_copy.catalog_url,
                    "sample_catalog_url": public_copy.sample_catalog_url(), "sample": public_copy.sample,
                    "matched_by": how,
                    "checks": checks, "cartoscope_uri": public_copy.cartoscope_uri()}, problems
        return None, problems

    def _local_model_table(self, mid):
        """(path, where) of the local model table of a model: the Run directory's fic/<m>.model.tsv (a cell model's
        cluster pseudobulk), else the local Catalog's model table; (None, None) when neither exists."""
        if self._fic_reader is not None:
            p = self._fic_reader.model_tsv(mid)
            if p is not None:
                return p, "fic"
        if self.access["mode"] in ("local-run", "local-catalog") and mid in self._entries():
            p = self._table(mid, "model")
            if p is not None and not is_remote(p):
                return p, "catalog"
        return None, None

    def check_public_copy_models(self, purpose="browser"):
        """Check that the public copy holds the same models as the local data, value by value
        (model_value_checks: same genes, same number of factors, values within PUBLIC_COPY_MODEL_ATOL /
        PUBLIC_COPY_MODEL_RTOL), for every model both hold. The local table is the Run directory's fic/<m>.model.tsv,
        else the local Catalog's; the public copy's is its Catalog's model table (downloaded). Runs when the browser
        is asked for (cartoscope.browser_target, alias upload; purpose 'browser') and, in local-fic, when an analysis
        command first reads a model, DE or info table of the public copy next to the local decodes (_table; purpose
        'analysis'). The result goes into access['public_copy']['checks']['model_values'] (once per Dataset); a
        difference exits 4 naming the model and how it differs, and the public copy then gives no Launch URL. Returns
        the checks, or None (remote, no public copy)."""
        a = self.access
        public_copy = a.get("public_copy")
        if a["mode"] == "remote" or not public_copy:
            return None
        checks = public_copy.setdefault("checks", {})
        res = checks.get("model_values")
        if res is None:
            tds = self._open_public_copy(public_copy["catalog_url"])
            if tds is None:
                raise UserFixableError(f"{self.name}/{self.sample}: the public copy {public_copy['catalog_url']} "
                                       "is not a Catalog in a public bucket")
            local_models = (self._fic_reader.models() if a["mode"] == "local-fic" and self._fic_reader is not None
                            else [m for m, e in self._entries().items() if not e["extra_of"]])
            public_entries = tds._entries()
            local, remote = {}, {}
            where = {}
            for mid in [m for m in local_models if m in public_entries]:
                lp, where[mid] = self._local_model_table(mid)
                tp = tds.table_path(mid, "model")
                local[mid] = read_model_table(lp) if lp is not None else None
                remote[mid] = read_model_table(tp) if tp is not None else None
            res, probs = model_value_checks(local, remote)
            for mid, r in res["models"].items():
                r["local_table"] = where.get(mid)
            if res["ok"] is None:   # nothing compared: the public copy cannot be shown to hold the same models
                probs = probs + ["no model table could be compared (" + ("; ".join(
                    f"{m}: {r.get('reason')}" for m, r in res["models"].items()) or "no model in common") + ")"]
            res["problems"] = probs
            checks["model_values"] = res
            for mid, r in res["models"].items():
                if r["ok"] is None:
                    log.warning("%s/%s: model %s not compared with the public copy (%s)", self.name, self.sample,
                                mid, r.get("reason"))
            if res["ok"]:
                log.info("%s/%s: the public copy %s has the same model tables (%s; within %g + %g x value)",
                         self.name, self.sample, public_copy.get("id"),
                         ", ".join(m for m, r in res["models"].items() if r["ok"]), res["atol"], res["rtol"])
        if not res["ok"]:
            why = "; ".join(res.get("problems") or [])
            a.update(browser=False, launch_from=None,
                     public_copy_problem=f"the public copy's model tables do not match the local ones: {why}")
            head = (f"{self.name}/{self.sample}: the public copy {public_copy.get('id')} "
                    f"({public_copy.get('catalog_url')}) does not hold the same models as the local data")
            if purpose == "analysis":
                msg = (f"{head}, and this Run directory has no cartl/ Catalog, so the factor tables (model, DE, "
                       "info) would come from the public copy while the factor labels come from the local FICTURE2 "
                       f"output, and factor numbers would not match: {why}. Name the matching public copy with the "
                       "Runbook Alias `public:`, or add the run's own cartl/ Catalog")
            elif a["mode"] == "local-fic":
                msg = (f"{head}, so CartoScope would show other factors: {why}. Name the matching public copy with "
                       "the Runbook Alias `public:`, or add the run's own cartl/ Catalog")
            else:
                msg = (f"{head}, so CartoScope would show other factors: {why}. Use the commands that work without "
                       "a browser, or name the matching public copy with the Runbook Alias `public:`")
            err = UserFixableError(msg)
            err.result = {"access_mode": a["mode"], "public_copy_problem": a["public_copy_problem"],
                          "model_values": res}
            raise err
        return res

    def _use(self, p):
        """Record a fic file (or prefix) a hook returned, for provenance_record(); returns it."""
        if p is not None and str(p) not in self._fic_used:
            self._fic_used.append(str(p))
        return p

    def fic_files_used(self):
        """The fic files and prefixes the hooks returned so far (absolute paths, in order of first use)."""
        return list(self._fic_used)

    def provenance_record(self, route=None, files=None):
        """The Dataset part of a command's provenance (`inputs.dataset`): {input_kind (the Access mode), id,
        sample_id, alias, runbook, sample, fic_sample, run_root, catalog, sample_catalog (relative to run_root in
        a Run directory), route ('fic' | 'pmtiles', the concrete route the command took, never 'auto'; None for a
        command that reads no molecules), fic_files (fic files read: the hooks' plus `files`, relative to
        run_root), fingerprint {path: {sha256} or {size, mtime}}, public_copy, public_copy_checked (False: the public
        copy of a local Dataset was not looked up by this command, so public_copy None does not mean there is none; the
        lookup is lazy to keep analysis offline: `cartoagent info` or `cartoscope url` run it)}. Fingerprints: sha256 of the local
        catalog files, the fic manifests and every fic file up to HASH_MAX_BYTES; size and mtime for .bin, .index,
        tiled molecules and larger files."""
        if route not in (None, "fic", "pmtiles"):
            raise ValueError(f"provenance_record: route must be 'fic', 'pmtiles' or None, not {route!r}")
        root = self.run_root

        def rel(p):
            if p is None:
                return None
            if root is not None and not is_remote(p):
                try:
                    return str(Path(p).resolve().relative_to(root.resolve()))
                except ValueError:
                    pass
            return str(p)

        used = list(dict.fromkeys(self._fic_used + [str(f) for f in (files or [])]))
        if used and self._fic_reader is not None:
            used = [str(p) for p in self._fic_reader.params_files()] + used
            used = list(dict.fromkeys(used))
        fp = {}
        for ref in dict.fromkeys((self.catalog_url, self.sample_catalog_url())):
            if not is_remote(ref) and Path(ref).is_file():
                fp[rel(ref)] = {"sha256": _sha256(ref)}
        for u in used:
            for f in _expand_prefix(u):
                fp[rel(f)] = _fingerprint(f)
        a = self.access
        return {"input_kind": a["mode"], "id": self.id, "sample_id": self.sample_id(), "alias": self.alias,
                "runbook": self.runbook, "sample": self.sample, "fic_sample": self.fic_sample,
                "run_root": str(root) if root else None, "catalog": rel(self.catalog_url),
                "sample_catalog": rel(self.sample_catalog_url()), "route": route,
                "fic_files": [rel(u) for u in used], "fingerprint": fp, "public_copy": a["public_copy"],
                "public_copy_checked": a["public_copy_checked"]}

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
        fic_name = ((self.run or {}).get("sample_map") or {}).get("")
        if sample and sample not in (only, self.id, fic_name) and not str(self.id).endswith("-" + sample):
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
        display_name, cat (the catalog entry), extra_of (the model of a further decode of a Run directory, else
        None), local_only (True for models and decodes only the Run directory's fic/ holds)."""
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
                        "display_name": disp, "cat": f, "extra_of": None, "local_only": False}
        if self.fic is not None:
            self._fic_entries(out)
        return out

    def _fic_entries(self, out):
        """Add the Run directory's models that the Catalog lacks and every further decode_params entry of a model
        (Layer '<model>-<decode>', extra_of the model), both local_only: they have no PMTiles and are not Catalog
        models for Names tables or the Labels store (ADR 0010)."""
        fs = self.fic
        for mid in fs.models():
            decs = self._fic_decodes(mid, out)
            if mid not in out:
                cell = fs.is_cell(mid)
                first = decs[0] if decs else None
                n = None if cell else (fs.train.get(mid) or {}).get("n_factor")
                out[mid] = {"id": mid, "kind": "cell" if cell else model_family(mid),
                            "decode_id": first["decode_id"].replace("_", "-") if first and first["available"] else None,
                            "cells_id": mid if cell else None, "n_factors": int(n) if n else _n_from_id(mid),
                            "display_name": None, "cat": None, "extra_of": None, "local_only": True}
            for d in decs[1:]:
                if d["layer"] in out or not d["available"]:
                    continue
                out[d["layer"]] = dict(out[mid], id=d["layer"], decode_id=d["layer"], cells_id=None, cat=None,
                                       display_name=None, extra_of=mid, local_only=True)

    def _fic_decodes(self, mid, entries=None):
        """FicSample.decodes of a model with the Catalog entry's decode_id as the main decode (the model's
        Layer), so both Routes read the same decode under one Layer id."""
        e = (entries if entries is not None else self._entries()).get(mid) or {}
        return self.fic.decodes(mid, main=e.get("decode_id") if e.get("cat") is not None else None)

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
        layers, read_as, extra_of, local_only}]."""
        out = []
        for mid, e in self._entries().items():
            n = e["n_factors"] or self._n_factors_cheap(mid)
            out.append({"id": mid, "kind": e["kind"], "n_factors": n, "decode_id": e["decode_id"],
                        "cells_id": e["cells_id"], "display_name": e["display_name"],
                        "layers": self._model_layers(e), "read_as": MODEL_FAMILIES[e["kind"]]["read_as"],
                        "extra_of": e["extra_of"], "local_only": e.get("local_only", False)})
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
        e = self._entry(mid)
        if e.get("extra_of") and key in FIT_KEYS:
            mid = e["extra_of"]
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
                return self._fic_table(e, what, level)  # single-sample catalogs only hold model-level tables
        elif what == "model" and e["kind"] in CELL_LIKE:
            key = "shared_post" if multi else "post"
        if e.get("extra_of") and level != "model" and what in ("info", "de"):
            return self._fic_table(e, what, level)   # a further decode's own per-Sample tables
        p = self._lookup(e["id"], key, cached_only=cached_only, fetch_it=True)
        if p is None and multi and key.startswith("shared_") and level == "model":
            # Samples whose catalog lacks a shared_* key (e.g. xeniumranger): the per-sample table
            p = self._lookup(e["id"], key[len("shared_"):], cached_only=cached_only, fetch_it=True)
        if p is None:   # a key the Catalog lacks: the Run directory's FICTURE2 output
            return self._fic_table(e, what, level)
        if what in ("model", "info", "de"):
            self._check_record_tables()
        return p

    def _check_record_tables(self):
        """local-fic: the model, DE and info tables come from the public copy (the Catalog of record) while the
        decodes come from the local FICTURE2 output, so the public copy's model tables must equal the local ones
        before any is used (check_public_copy_models, once per Dataset; exit 4 on a difference)."""
        a = getattr(self, "access", None)
        if a and a.get("mode") == "local-fic" and self._fic_reader is not None and a.get("public_copy"):
            self.check_public_copy_models(purpose="analysis")

    def _fic_table(self, e, what, level):
        """A small table from fic/ (FicSample.table) when the Catalog lacks it, or None; a further decode's
        per-Sample info/de come from its own decode_params entry."""
        if self.fic is None:
            return None
        if e.get("extra_of"):
            if level != "model" and what in ("info", "de"):
                for d in self._fic_decodes(e["extra_of"]):
                    if d["layer"] == e["id"]:
                        p = self.fic.rebase(d["params"].get("info_tsv_path" if what == "info" else "de_tsv_path"))
                        return self._use(p) if p is not None and p.is_file() else None
                return None
            return self._use(self.fic.table(e["extra_of"], what, level))
        return self._use(self.fic.table(e["id"], what, level))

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

    # The fic hooks return a Run directory's files (None without the fic route) and record them for
    # provenance_record(); record=False only checks (e.g. whether the fic route is available).

    def pixel_decode(self, model=None, record=True):
        """Prefix of the punkst binary decode (`<prefix>.bin` + `.index`) of a model or further decode Layer in a
        Run directory's fic/, or None (Catalogs publish none: their decodes are genes PMTiles columns)."""
        e = self._entry(model)
        if self.fic is None:
            return None
        mid = e.get("extra_of") or e["id"]
        decs = self._fic_decodes(mid)
        p = next((d["prefix"] for d in decs if d["layer"] == e["id"] and d["available"]), None)
        return self._use(p) if record else p

    def tiled_prefix(self, record=True):
        """Prefix of the Sample's tiled molecules in fic/ (`<s>.tiled.tsv` + `.index`), or None."""
        p = self.fic.tiled_prefix() if self.fic is not None else None
        return self._use(p) if record else p

    def hex_results(self, model=None, record=True):
        """The Sample's per-hexagon results in fic/ (`<s>.<m>.results.tsv.gz`, theta with x, y), or None."""
        e = self._entry(model)
        p = self.fic.hex_results(e["extra_of"] or e["id"]) if self.fic is not None else None
        return self._use(p) if record else p

    def hex_units(self, width, record=True):
        """{'txt', 'json'} of the Sample's hexagon units at `width` µm in fic/ (`<s>.hex_<N>.txt/.json`), or None.
        Reuse them only when the width the user asked for equals the run's (ADR 0006: the width is never picked
        here)."""
        if self.fic is None:
            return None
        h = self.fic.hex_units(width)
        if h and record:
            self._use(h["txt"])
            self._use(h["json"])
        return h

    def sptsv_prefix(self, cell_model=None, record=True):
        """Prefix of a cell model's cell x gene sparse TSV in fic/ (`<prefix>.tsv` + `.json`), or None."""
        e = self.cell_entry(cell_model)
        p = self.fic.sptsv_prefix(e["id"]) if self.fic is not None else None
        return self._use(p) if record else p

    def hex_key(self, model=None):
        """Catalog key of the model's hexagon file: 'hex', else 'hex_coarse' (never 'hex_fine'; hexagon_file), or
        None."""
        return hexagon_file(self._entry(model)["cat"])[0]

    def hex_pmtiles(self, model=None):
        """The model's hexagon PMTiles (the Catalog's pmtiles.hex, else pmtiles.hex_coarse; hex_key), or None."""
        key = self.hex_key(model)
        return self._lookup(self._entry(model)["id"], f"pmtiles.{key}") if key else None

    def hex_stop(self, model=None):
        """The sentence for a model whose only hexagon file has overlapping hexagons (pmtiles.hex_fine), else None."""
        e = self._entry(model)
        return hexagon_stop(e["cat"], e["id"])

    def say_hex_key(self, model=None):
        """Log once per model, when its hexagons come from the Catalog's hex_coarse file, that they do."""
        mid = self._entry(model)["id"]
        if self.hex_key(mid) == "hex_coarse" and mid not in self._hex_said:
            self._hex_said.add(mid)
            log.info("%s: the Catalog lists no 'hex' file, so the hexagons come from its 'hex_coarse' file "
                     "(hexagons that do not overlap)", mid)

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

    def cell_clusters(self, cell_model=None, record=True):
        """A Run directory's cell -> cluster table (`<s>.<c>.leiden.tsv.gz`: cell_id, cluster), or None (a Catalog
        has none: use cells_pmtiles())."""
        e = self.cell_entry(cell_model)
        p = self.fic.cluster_path(e["id"]) if self.fic is not None else None
        return self._use(p) if record else p

    def cell_xy(self, cell_model=None, record=True):
        """A Run directory's cell centroid table (`<s>.<c>.leiden.xy.tsv.gz`: cell_id, X, Y, cluster), or None."""
        e = self.cell_entry(cell_model)
        p = self.fic.cell_xy(e["id"]) if self.fic is not None else None
        return self._use(p) if record else p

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
        """(xmin, ymin, xmax, ymax) in um from metainfo.yaml size (else the index row, else a Run directory's
        tiled.coord_range.tsv)."""
        b = self._catalog_bbox() or self._fic_bbox()
        if b is not None:
            return b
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

    def capabilities(self):
        """What this input allows: {routes (['fic', 'pmtiles'] or ['pmtiles']), browser ('self' | 'public_copy' |
        False), launch_from, fic_only_ops, local_only_layers}. The browser value is final only after public_copy() ran
        (describe() runs it)."""
        a = self.access
        local_only = [e["id"] for e in self._entries().values() if e.get("local_only")]
        return {"routes": ["fic", "pmtiles"] if a["fic"] else ["pmtiles"],
                "browser": a["launch_from"] or False, "launch_from": a["launch_from"],
                "fic_only_ops": ["de pois units", "sc mex sptsv"] + (["further decode layers"] if any(
                    e.get("extra_of") for e in self._entries().values()) else []) if a["fic"] else [],
                "local_only_layers": local_only}

    def describe(self):
        """JSON-able summary used by `cartoagent info` (looks up the public copy of a local Dataset)."""
        def s(v):
            return None if v is None else str(v)

        if self.access["mode"] != "remote":
            self.public_copy()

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
        if self.fic is not None:   # read through self.fic: describing is not using (provenance_record)
            fic = {"root": str(self.fic.dir), "sample": self.fic_sample, "tiled": s(self.fic.tiled_prefix()),
                   "decodes": {d["layer"]: s(d["prefix"]) for m in self.fic.models() for d in self._fic_decodes(m)
                               if d["available"]}}
            if self.model is not None:
                e = self._entry(self.model)
                fic["hex_results"] = s(self.fic.hex_results(e["extra_of"] or e["id"]))
            assets["fic"] = fic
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
            "mode": self.access["mode"], "access": dict(self.access), "capabilities": self.capabilities(),
            "fic_sample": self.fic_sample, "run_root": s(self.run_root), "catalog": self.catalog_url,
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


_PREFIX_EXTS = (".bin", ".index", ".tsv", ".json")


def _expand_prefix(p):
    """A file as is; a punkst prefix -> its existing '<prefix>.bin/.index/.tsv/.json' files."""
    p = Path(p)
    if p.is_file():
        return [p]
    return [Path(f"{p}{e}") for e in _PREFIX_EXTS if Path(f"{p}{e}").is_file()]


def _fingerprint(f):
    """{sha256} of a small file (manifests, model tables), {size, mtime} of .bin/.index files, tiled molecules and
    anything larger than HASH_MAX_BYTES."""
    f = Path(f)
    st = f.stat()
    big = f.suffix in (".bin", ".index") or ".tiled." in f.name or st.st_size > HASH_MAX_BYTES
    if big:
        return {"size": st.st_size, "mtime": int(st.st_mtime)}
    return {"sha256": _sha256(f)}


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
