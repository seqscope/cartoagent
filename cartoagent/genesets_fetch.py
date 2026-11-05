"""Download public MSigDB gene-set files (GMT, gene symbols) for `cartoagent genesets fetch msigdb`.

MSigDB publishes every release as plain GMT files over HTTPS, without credentials, under

    https://data.broadinstitute.org/gsea-msigdb/msigdb/release/<version>/<stem>.v<version>.symbols.gmt

where <version> is '<year>.<n>.Hs' (human) or '<year>.<n>.Mm' (mouse) since 2022, and '6.x' / '7.x' (human only,
no species suffix) before. A collection code such as H, C2:CP:REACTOME or M5:GO:BP maps to a file stem (h.all,
c2.cp.reactome, m5.go.bp); ALL is the whole release (msigdb.v<version>.symbols.gmt).

docs/adr/0008: public downloads without credentials are allowed, cached locally under the cartoagent cache, and
carry a licence note in the outputs that use them. Nothing is uploaded. The files are written to --out unchanged, so
`cartoagent genesets ora --sets FILE` reads them like any GMT file; a manifest (msigdb.sources.json) beside them
records, per file, the URL, release, species, collection, sha256 and download time, and the licence note.

Cache: a file already in --out whose sha256 matches the manifest is not downloaded again; otherwise a matching copy
in <cache>/msigdb/<version>/ is copied; otherwise the file is downloaded (to the cache first). --refresh downloads
again. With CARTOAGENT_OFFLINE set, only cached files are used.

Source: carto-ops-custom scripts/islet_enrich.py read MSigDB 7.5.1 from the msigdbr R package's data file, parsed
once to a JSON cache (msigdb()). cartoagent reads the release's own GMT files instead (no R, no pyreadr), keeps the
same collection codes (H, C2:CP:REACTOME, C5:GO:BP ...) and the same cache-once rule.
"""

import datetime as _dt
import hashlib
import json
import logging
import os
import re
import shutil
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from cartoagent.errors import ToolFailure, UserFixableError

log = logging.getLogger("cartoagent")

BASE_URL = "https://data.broadinstitute.org/gsea-msigdb/msigdb/release"
LICENCE_URL = "https://www.gsea-msigdb.org/gsea/msigdb_license_terms.jsp"
MANIFEST = "msigdb.sources.json"
SPECIES = {"human": "Hs", "mouse": "Mm"}
TIMEOUT = 120

# What the MSigDB licence page said when this module was written (read 2026-11-05 from LICENCE_URL). The terms can
# change: the note tells the user to check the current page, and cartoagent does not enforce them.
LICENCE_CHECKED = "2026-11-05"
LICENCE_NOTE = (
    "MSigDB licence (as stated on " + LICENCE_URL + " on " + LICENCE_CHECKED + "; check the current terms there "
    "before you use or share these files): MSigDB v6.0 to v7.5.1 and v2022.1 and later are distributed under the "
    "Creative Commons Attribution 4.0 International licence (copyright Broad Institute, MIT and the Regents of the "
    "University of California), so cite MSigDB when you use them. Some gene sets carry further restrictions: sets "
    "named KEGG_MEDICUS_* (C2) are under CC BY-SA 4.0 (Kanehisa Laboratories); sets named KEGG_* without MEDICUS "
    "(C2 KEGG_LEGACY) follow Kanehisa Laboratories' academic and commercial licensing policies; sets named "
    "BIOCARTA_* (C2, M2) are subject to BioCarta's disclaimer. cartoagent does not check how you use them.")


# ---------------------------------------------------------------- names

def version_id(release, species):
    """The MSigDB version folder: '2026.2' + human -> '2026.2.Hs'; '2026.2.Mm' kept (species must agree);
    '7.5.1' (human only) kept."""
    rel = str(release or "").strip()
    if species not in SPECIES:
        raise UserFixableError(f"--species must be human or mouse, got {species!r}")
    code = SPECIES[species]
    m = re.fullmatch(r"(\d{4}\.\d+)(?:\.(Hs|Mm))?", rel)
    if m:
        if m.group(2) and m.group(2) != code:
            raise UserFixableError(f"--release {rel} is the {'mouse' if m.group(2) == 'Mm' else 'human'} release, "
                                   f"but --species is {species}")
        if int(rel[:4]) < 2022:
            raise UserFixableError(f"--release {rel}: releases named by year start at 2022.1")
        return f"{m.group(1)}.{code}"
    m = re.fullmatch(r"(6|7)\.\d+(\.\d+)?", rel)
    if m:
        if species != "human":
            raise UserFixableError(f"--release {rel}: MSigDB releases before 2022.1 hold human gene sets only")
        return rel
    raise UserFixableError(f"--release {rel!r}: give an MSigDB release such as 2026.2 (or 2026.2.Hs / 2026.2.Mm, or "
                           "7.5.1 for an older human release); the list is at " + BASE_URL + "/")


def collection_stem(code, species):
    """File stem of a collection code: H -> h.all, C2:CP:REACTOME -> c2.cp.reactome, MH -> mh.all,
    M5:GO:BP -> m5.go.bp, ALL -> msigdb. A stem given as such (c2.cp.reactome) is kept."""
    c = str(code or "").strip()
    if not c:
        raise UserFixableError("--collections: empty collection code")
    if c.upper() == "ALL":
        return "msigdb"
    if re.fullmatch(r"[a-z0-9_]+(\.[a-z0-9_]+)+", c):
        stem = c
    elif re.fullmatch(r"[A-Za-z0-9_]+(:[A-Za-z0-9_]+)*", c):
        parts = c.lower().split(":")
        stem = ".".join(parts) if len(parts) > 1 else f"{parts[0]}.all"
    else:
        raise UserFixableError(f"--collections {c!r}: give MSigDB codes such as H, C2:CP:REACTOME, C5:GO:BP "
                               "(human) or MH, M2:CP:REACTOME, M5:GO:BP (mouse)")
    head = stem.split(".", 1)[0]
    if species == "mouse" and not head.startswith("m"):
        raise UserFixableError(f"--collections {c}: mouse collections are MH, M1, M2, M3, M5, M7, M8 (e.g. "
                               "M2:CP:REACTOME, M5:GO:BP), not the human codes")
    if species == "human" and head.startswith("m"):
        raise UserFixableError(f"--collections {c}: {head.upper()} is a mouse collection; use --species mouse")
    return stem


def file_name(stem, version):
    return f"{stem}.v{version}.symbols.gmt"


def file_url(base, version, fname):
    return f"{base.rstrip('/')}/{version}/{fname}"


def check_base(base):
    """--base-url must be https (http only for a local test server)."""
    u = urllib.parse.urlparse(str(base))
    if u.scheme == "https" or (u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1", "::1")):
        return str(base).rstrip("/")
    raise UserFixableError(f"--base-url {base}: MSigDB files are downloaded over https only")


# ---------------------------------------------------------------- files and manifest

def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_manifest(folder):
    """The manifest of a folder ({} when absent): {"source", "licence", "files": {fname: {...}}}."""
    p = Path(folder) / MANIFEST
    if not p.is_file():
        return {}
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise UserFixableError(f"cannot read {p}: {e}") from e
    return doc if isinstance(doc, dict) else {}


def write_manifest(folder, entries):
    """Merge `entries` {fname: record} into the folder's manifest and write it (other files' rows are kept)."""
    folder = Path(folder)
    doc = read_manifest(folder)
    files = dict(doc.get("files") or {})
    files.update(entries)
    doc = {"source": "MSigDB (Molecular Signatures Database)", "licence": LICENCE_NOTE, "licence_url": LICENCE_URL,
           "files": dict(sorted(files.items()))}
    p = folder / MANIFEST
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, p)
    return p


def _matches(folder, fname):
    """The manifest record of folder/fname when the file is there and its sha256 matches the record, else None."""
    p = Path(folder) / fname
    rec = (read_manifest(folder).get("files") or {}).get(fname)
    if p.is_file() and rec and rec.get("sha256") == sha256(p):
        return rec
    return None


def source_of(path):
    """The manifest record of a gene-set file written by `genesets fetch` ({} when it has none), with
    `modified: true` when the file no longer matches its recorded sha256. Used by `genesets ora` provenance."""
    p = Path(path)
    rec = (read_manifest(p.parent).get("files") or {}).get(p.name)
    if not rec:
        return {}
    out = dict(rec)
    out["modified"] = p.is_file() and sha256(p) != rec.get("sha256")
    out["licence"] = LICENCE_NOTE
    return out


def check_gmt(path):
    """Number of gene sets in a downloaded GMT (exit 5 when it is not a GMT file, e.g. an HTML error page)."""
    n = 0
    with open(path, encoding="utf-8", errors="replace") as fh:
        for i, line in enumerate(fh, 1):
            if not line.strip():
                continue
            if line.lstrip().startswith("<") or len(line.rstrip("\n").split("\t")) < 3:
                raise ToolFailure(f"{path}: line {i} is not a GMT line (name<TAB>description<TAB>genes): the server "
                                  "did not return a gene-set file")
            n += 1
    if not n:
        raise ToolFailure(f"{path}: empty gene-set file")
    return n


def _opener(url, timeout):
    return urllib.request.urlopen(url, timeout=timeout)   # noqa: S310 (https checked in check_base)


def download(url, dest, timeout=TIMEOUT, opener=None):
    """Download url to dest (atomically). A missing file (HTTP 404) exits 4; other failures exit 5."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    try:
        with (opener or _opener)(url, timeout) as r, open(tmp, "wb") as fh:
            shutil.copyfileobj(r, fh)
    except urllib.error.HTTPError as e:
        tmp.unlink(missing_ok=True)
        if e.code == 404:
            raise UserFixableError(f"{url}: not found (HTTP 404): check the release and collection code against the "
                                   f"release folder {url.rsplit('/', 1)[0]}/") from e
        raise ToolFailure(f"{url}: HTTP {e.code} {e.reason}") from e
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        tmp.unlink(missing_ok=True)
        raise ToolFailure(f"{url}: download failed ({getattr(e, 'reason', e)})") from e
    os.replace(tmp, dest)
    return dest


# ---------------------------------------------------------------- fetch

def fetch(release, collections, species, out, base_url=BASE_URL, cache=None, refresh=False, offline=False,
          opener=None, dry_run=False):
    """Fetch MSigDB GMT files into `out`. Returns a list of records {collection, file, url, release, species,
    sha256, bytes, n_sets, status (present | cache | downloaded | would download)}."""
    version = version_id(release, species)
    base = check_base(base_url)
    codes = [c.strip() for c in (collections if isinstance(collections, (list, tuple)) else
                                 str(collections).split(",")) if c and c.strip()]
    if not codes:
        raise UserFixableError("--collections: give at least one collection code (e.g. H,C2:CP:REACTOME)")
    pairs = {}
    for c in codes:                                   # one file per stem (H and h.all are the same file)
        pairs.setdefault(collection_stem(c, species), c)
    out = Path(out)
    cache_dir = Path(cache) / "msigdb" / version if cache is not None else None
    recs, new_out, new_cache = [], {}, {}
    for stem, code in pairs.items():
        fname = file_name(stem, version)
        url = file_url(base, version, fname)
        rec = None if refresh else _matches(out, fname)
        status = "present"
        if rec is None and not refresh and cache_dir is not None:
            crec = _matches(cache_dir, fname)
            if crec is not None:
                status, rec = "cache", dict(crec)
                if not dry_run:
                    out.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(cache_dir / fname, out / fname)
                    new_out[fname] = rec
        if rec is None:
            if offline:
                raise UserFixableError(f"CARTOAGENT_OFFLINE is set and {fname} is not cached")
            if dry_run:
                recs.append({"collection": code, "file": str(out / fname), "url": url, "release": version,
                             "species": species, "status": "would download"})
                continue
            target = (cache_dir or out) / fname
            log.info("downloading %s", url)
            download(url, target, opener=opener)
            try:
                n = check_gmt(target)
            except ToolFailure:
                target.unlink(missing_ok=True)       # never leave a bad file where the cache would find it
                raise
            rec = {"collection": code, "stem": stem, "url": url, "release": version, "species": species,
                   "sha256": sha256(target), "bytes": target.stat().st_size, "n_sets": n,
                   "downloaded": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")}
            if cache_dir is not None:
                new_cache[fname] = rec
                out.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(target, out / fname)
            new_out[fname] = rec
            status = "downloaded"
        recs.append(dict(rec, collection=code, file=str(out / fname), status=status))
    if new_cache:
        write_manifest(cache_dir, new_cache)
    if new_out:
        write_manifest(out, new_out)
    return recs
