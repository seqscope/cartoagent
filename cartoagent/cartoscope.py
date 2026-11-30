"""CartoScope sessions from the command line: launch URLs, ROI staging, Playwright scripts, a loopback file server.

Nothing here contacts CartoScope or uploads anything. The functions write local files that a person, or an agent
driving the Playwright MCP browser in the user's own session, then uses:

- `launch_url` / `browser_target`: https://<host>/dataset?uri=<Catalog folder>, the zero-ROI session a review
  starts from (the URL the CartoScope dataset card's "Copy link to launch dataset" gives). CartoScope reads only
  public buckets, so the Access mode decides (ADR 0010): a remote Catalog launches itself; a local Dataset (a Run
  directory, a local Catalog, or fic/ paired with a public Catalog) launches its verified public copy, with a
  warning that the session shows the public copy while the analysis reads local files; without a verified public copy
  the command exits 4 and names the headless equivalents. Local Catalogs are never served on loopback (the
  loopback server has no HTTP Range support, which PMTiles reads need). In a public copy session only layers the public
  copy holds can be added (`parse_layer` refuses local-only layers: further decodes, models only in fic/).
- `stage_rois`: one CartoScope-native ROI object per file (`per_roi/NN_<title>.geojson`; the Upload input takes many
  files at once, but each file must hold ONE object, never an array), with the Dataset's catalogId and zoomLevel
  (CartoScope refuses a file whose catalogId differs from the loaded Dataset: "Mismatch dataset id"), plus
  `stage_rois.js` (`window._roiUploadData = [...]`, for the one-ROI-per-call DataTransfer fallback of
  `_cartoRoiIo.uploadRois`), `manifest.json` (titles, sha256, bytes) and a copy of the browser modules
  (`js/*.js`, package data `cartoagent/js/cartoscope/`). Titles must be unique: a bookmark restores ROIs as
  `roi-bookmark-<title>`, so two ROIs with one title share a React key and their layer rows multiply on every
  re-render. A file over 400 KB is flagged: one bookmark save stores the whole session in one 400 KB item.
- `review_session_config` / `render_template`: the Playwright script that opens the launch URL, adds layers bottom-up
  (draw order = add order, latest on top), uploads the staged ROIs, adds gene groups over them with pinned colours
  and frames the first ROI. It ends there and returns {ready: true}; it never saves a bookmark.
- `save_bookmark_config`: the separate script that saves the current session as an Unlisted bookmark, run only after
  the user approved that one bookmark; it refuses when Save is disabled (a guest session) and checks the restore in a
  fresh page.
- `make_server`: a loopback-only static file server for one directory, with CORS and Private Network Access headers,
  so a CartoScope page can fetch staged files from http://127.0.0.1.

The Playwright MCP runner reads files only under its allowed roots (the project's `.playwright-mcp/`), so the
rendered scripts name files relative to the directory the runner was started in (the repository root), and
`copy_to_playwright` puts a staged set there.
"""

import datetime as _dt
import hashlib
import http.server
import json
import logging
import os
import re
import shutil
import urllib.parse
from pathlib import Path

from cartoagent import paths
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

DEFAULT_HOST = "https://main.cartoscope.app"   # CONVENTION: the production build; --host test.cartoscope.app
PLAYWRIGHT_ROOT = ".playwright-mcp"            # the folder the Playwright MCP runner may read
BOOKMARK_ITEM_KB = 400.0                       # PHYSICAL: one bookmark save is one DynamoDB item (400 KB)
DEFAULT_SERVE_PORT = 8766                      # CONVENTION
JS_DIR = paths.PACKAGE_DIR / "js" / "cartoscope"          # browser modules (fiber.js, ui.js, roi_io.js, ...)
TEMPLATE_DIR = paths.PACKAGE_DIR / "js" / "playwright"    # review_session.js, save_bookmark.js
CFG_TOKEN = "__CFG__"
FIBER_JS = "fiber.js"                          # defines window._cartoFiber (findMapDraw, findShapeArray, gridApi)
# factor-set rows carry a mode combobox with these values (CartoScope build of 2026-09-05)
FACTOR_MODES = ("CELLS", "BOUNDARIES", "RAW_PIXEL", "RASTER", "CELL&BOUND")
_HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


# ---------------------------------------------------------------- URLs

def normalize_host(host=None):
    """'main.cartoscope.app' / 'https://test.cartoscope.app/' -> 'https://<host>' (no path, no trailing slash)."""
    h = str(host or DEFAULT_HOST).strip()
    if not re.match(r"^https?://", h, re.I):
        h = "https://" + h
    u = urllib.parse.urlparse(h)
    if not u.hostname:
        raise UserFixableError(f"--host {host!r} is not a host name (e.g. main.cartoscope.app)")
    return f"{u.scheme.lower()}://{u.netloc}"


#: What a person can do without the browser (skills/cartoscope-roi-geojson reference/cartoagent.md "Headless first"), named in the exit-4
#: message of a local Dataset that has no verified public copy.
HEADLESS = (
    ("factor composition of an ROI (ROI Stats > Factor)", ("cartoagent composition -r ROI.geojson",)),
    ("genes enriched in an ROI (ROI Stats > Gene)", ("cartoagent genes enrich -r ROI.geojson",)),
    ("two ROIs compared (Comparison)", ("cartoagent markers --compare -r A -r B", "cartoagent de region -r A -r B")),
    ("Comparison > Conditional counts", ("cartoagent pseudobulk --hard --long -r A -r B",)),
    ("a map or a figure", ("cartoagent draw ...",)),
    ("ROIs to upload later, to a session of a public copy", ("cartoagent cartoscope stage -r ROI.geojson -o DIR",)),
)


def _access(ds):
    """ds.access, or a minimal one for a Dataset-like object without it (remote when it has a CartoScope uri)."""
    a = getattr(ds, "access", None)
    if a:
        return a
    remote = ds.cartoscope_uri() is not None
    return {"mode": "remote" if remote else "local-catalog", "launch_from": "self" if remote else None,
            "public_copy": None, "public_copy_problem": None}


def _public_copy_summary(public_copy):
    """The parts of a public copy dict worth recording (manifests, provenance, results)."""
    if not public_copy:
        return None
    keep = ("id", "catalog_url", "sample_catalog_url", "sample", "matched_by", "checks")
    return {k: public_copy.get(k) for k in keep if k in public_copy}


def no_browser_message(ds, problem=None):
    """Exit-4 text for a local Dataset with no verified public copy: why, how to supply one, the headless rows."""
    a = _access(ds)
    why = problem or a.get("public_copy_problem") or "no public copy known"
    rows = "; ".join(f"{what}: " + " or ".join(f"`{c}`" for c in cmds) for what, cmds in HEADLESS)
    where = {"local-run": "a cartloader Run directory", "local-fic": "FICTURE2 output with no cartl/ Catalog"
             }.get(a["mode"], "a Catalog")
    return (f"{ds.name}/{ds.sample} is read from this machine ({where}; {a['mode']}) and no public copy of it (the "
            f"same Dataset deployed online) was found, so CartoScope cannot show it ({why}). CartoScope opens only "
            "Catalogs in a public bucket, and a local Catalog is not served from this machine. To use the public "
            "copy, give a Runbook Alias with `local:` and `public: <CartoStore id or s3:// Catalog URL>` (it is "
            "checked: same id, models, area and Catalog checksum). Commands that do the same without a browser: "
            f"{rows}")


def _browser_dataset(ds, a):
    """The Dataset whose Catalog the CartoScope page opens: ds itself (remote; local-fic, whose Catalog of record
    is the public copy), or the opened public copy of a local-run / local-catalog (cached on ds)."""
    if a["mode"] in ("remote", "local-fic") or not hasattr(ds, "_open_public_copy"):
        return ds
    cached = ds.__dict__.get("_cartoscope_public_copy_ds")
    if cached is None:
        cached = ds._open_public_copy(a["public_copy"]["catalog_url"])
        if cached is None:   # public_copy() accepted only remote Catalogs; this guards a changed cache
            raise UserFixableError(f"{ds.name}/{ds.sample}: the public copy {a['public_copy']['catalog_url']} is not "
                                   "a Catalog in a public bucket")
        ds.__dict__["_cartoscope_public_copy_ds"] = cached
    return cached


def browser_target(ds, host=None, quiet=False):
    """Where a CartoScope session of this Dataset comes from (design: input-aware cartoagent, section 3):

    {launch_url, host, access_mode, launch_from ('self' | 'public_copy'), public_copy (summary or None), catalog_id (the
    catalogId the page shows and staged ROIs must carry), dataset (the Dataset whose Catalog the page opens),
    local_catalog_id}.

    remote: the Catalog itself. local-fic: the public copy is its Catalog of record, so its own Launch URL.
    local-run / local-catalog: the verified public copy's Launch URL (ds.public_copy(): Alias public:, metainfo
    source, CartoStore index; checked on id, models, bbox and sha256); none -> exit 4 with the headless
    equivalents. For every local Dataset the public copy's model tables are then compared with the local ones
    (ds.check_public_copy_models; recorded in public_copy.checks.model_values): a difference exits 4. A public copy
    launch logs a warning that the session shows the public copy."""
    from cartoagent import roi as R
    a = _access(ds)
    mode = a["mode"]
    if mode in ("local-run", "local-catalog") and hasattr(ds, "public_copy"):
        ds.public_copy()          # lazy lookup; updates ds.access
        a = _access(ds)
    if mode == "remote":
        uri = ds.cartoscope_uri()
    elif mode == "local-fic":
        uri = ds.cartoscope_uri() if a.get("public_copy") else None
    else:
        uri = (a.get("public_copy") or {}).get("cartoscope_uri")
    if uri is not None and mode != "remote" and hasattr(ds, "check_public_copy_models"):
        ds.check_public_copy_models()    # the public copy's model tables must equal the local ones (exit 4 otherwise)
    if uri is None:
        err = UserFixableError(no_browser_message(ds))
        err.result = {"access_mode": mode, "public_copy_problem": a.get("public_copy_problem"),
                      "headless": [{"want": w, "use": list(c)} for w, c in HEADLESS]}
        raise err
    bds = _browser_dataset(ds, a) if mode != "remote" else ds
    public_copy = _public_copy_summary(a.get("public_copy")) if mode != "remote" else None
    local_cid = R.catalog_id(ds)
    cid = R.catalog_id(bds) if bds is not ds else local_cid
    if mode != "remote" and not quiet:
        from cartoagent.dataset import found_through
        log.warning("Launch URL of the public copy %s (the same Dataset online, found through %s): the analysis "
                    "reads the files on this machine, the browser shows the public Catalog, so only layers it holds "
                    "can be added", (public_copy or {}).get("id"),
                    found_through((public_copy or {}).get("matched_by")))
    if mode != "remote" and local_cid and cid and local_cid != cid and not quiet:
        log.warning("%s/%s: the local Catalog id %s differs from the public copy's catalogId %s; staged ROIs carry "
                    "the public one (CartoScope refuses a mismatch)", ds.name, ds.sample, local_cid, cid)
    return {"launch_url": f"{normalize_host(host)}/dataset?uri={uri}", "host": normalize_host(host),
            "access_mode": mode, "launch_from": "self" if mode == "remote" else "public_copy",
            "public_copy": public_copy,
            "catalog_id": cid, "local_catalog_id": local_cid, "dataset": bds}


def launch_url(ds, host=None):
    """https://<host>/dataset?uri=<Catalog folder> of the Dataset's Sample, or of its verified public copy for a
    local Dataset (browser_target); a local Dataset without one exits 4 naming the headless equivalents."""
    return browser_target(ds, host)["launch_url"]


def bookmark_id(ref):
    """A Bookmark id from an id or a bookmark link (…/dataset?bookmark=<id>)."""
    s = str(ref).strip()
    if re.match(r"^https?://", s, re.I):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(s).query)
        ids = [v.strip() for v in q.get("bookmark", []) if v.strip()]
        if not ids:
            raise UserFixableError(f"{s} carries no bookmark= id")
        s = ids[0]
    if not re.match(r"^[A-Za-z0-9_-]+$", s):
        raise UserFixableError(f"{ref!r} is not a bookmark id")
    return s


def bookmark_url(ref, host=None):
    """https://<host>/dataset?bookmark=<id>."""
    return f"{normalize_host(host)}/dataset?bookmark={urllib.parse.quote(bookmark_id(ref), safe='')}"


# ---------------------------------------------------------------- staging

def safe_name(title):
    """A file-name part for a ROI title ('grp/OCB_01' -> 'grp_OCB_01')."""
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", str(title)).strip("._")
    return s or "roi"


def check_color(color, what="--color"):
    if color is None:
        return None
    c = str(color).strip()
    if not c.startswith("#"):
        c = "#" + c
    if not _HEX_RE.match(c):
        raise UserFixableError(f"{what} {color!r} is not a #RRGGBB colour")
    return c.upper()


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def js_files(js_dir=None):
    """The browser modules shipped as package data (sorted), or [] when none are installed."""
    d = Path(js_dir) if js_dir is not None else JS_DIR
    return sorted(p for p in d.glob("*.js") if p.is_file()) if d.is_dir() else []


def _props(r):
    """Scalar feature properties carried into the staged object (wrapper keys dropped)."""
    skip = {"color", "catalogId", "zoomLevel", "title", "name", "expectedLoadingOption", "status", "id",
            "geom", "zoom", "dataset", "catalog_id"}   # the last four would collide with roi_doc's arguments
    return {k: v for k, v in r.props.items() if k not in skip and isinstance(v, (str, int, float, bool))}


def stage_rois(ds, roi_paths, out_dir, group=None, color=None, zoom=None, js_dir=None):
    """Write the upload set for CartoScope (see the module docstring). Returns a summary dict."""
    from cartoagent import roi as R
    if not roi_paths:
        raise UserFixableError("no ROI file given (-r ROI.geojson, repeatable)")
    color = check_color(color)
    if group is not None:
        group = str(group).strip().strip("/")
        if not group or re.search(r"\s", group):
            raise UserFixableError(f"--group {group!r}: give a short token without spaces (e.g. pv0904)")
    rois = []
    for p in roi_paths:
        rois += [(Path(p), r) for r in R.load_rois(p)]
    titles = [f"{group}/{r.name}" if group else r.name for _, r in rois]
    seen, dups = {}, []
    for (src, _), t in zip(rois, titles):
        if t in seen and t not in dups:
            dups.append(t)
        seen.setdefault(t, []).append(str(src))
    if dups:
        err = UserFixableError("duplicate ROI title(s): " + ", ".join(f"{t} ({', '.join(seen[t])})" for t in dups)
                               + ". A bookmark keys ROIs by title, so rename them (cartoagent roi rename) or use "
                                 "--group to tell sets apart")
        err.result = {"duplicates": {t: seen[t] for t in dups}}
        raise err
    try:   # a local Dataset without a verified public copy still stages (for a later upload by hand)
        tgt, no_browser = browser_target(ds), None
    except UserFixableError as e:
        tgt, no_browser = None, (getattr(e, "result", None) or {}).get("public_copy_problem") or str(e)
        log.warning("%s/%s: no CartoScope launch URL (%s); the set is staged with the local catalogId and can be "
                    "uploaded only to a session of a public copy with that id", ds.name, ds.sample,
                    _access(ds).get("public_copy_problem") or "local Catalog")
    cid = tgt["catalog_id"] if tgt else R.catalog_id(ds)
    if not cid:
        log.warning("%s/%s: the Catalog has no id; the staged ROIs carry an empty catalogId, which CartoScope "
                    "refuses", ds.name, ds.sample)
    z = R.roi_zoom(ds, zoom)
    out = Path(out_dir)
    per = out / "per_roi"
    per.mkdir(parents=True, exist_ok=True)
    for old in per.glob("*.geojson"):   # a re-stage replaces the set; stale files would be uploaded by hand
        old.unlink()
    width = max(2, len(str(len(rois) - 1)))
    docs, items, big = [], [], []
    for i, ((src, r), title) in enumerate(zip(rois, titles)):
        doc = R.roi_doc(r.geom, title, color or r.color, catalog_id=cid, zoom=z, dataset=ds, **_props(r))
        f = per / f"{i:0{width}d}_{safe_name(title)}.geojson"
        f.write_text(json.dumps(doc, separators=(",", ":")) + "\n")
        size = f.stat().st_size
        if size > BOOKMARK_ITEM_KB * 1000:
            big.append(title)
            log.warning("ROI %s: %s is %.0f KB, over the %g KB a bookmark item holds; simplify or split it "
                        "(cartoagent roi pack)", title, f.name, size / 1000, BOOKMARK_ITEM_KB)
        docs.append(doc)
        items.append({"n": i, "title": title, "source_name": r.name, "source": str(src), "file": f"per_roi/{f.name}",
                      "sha256": _sha256(f), "bytes": size, "color": doc["color"],
                      "area_um2": round(float(r.geom.area), 2)})
    stage_js = out / "stage_rois.js"
    stage_js.write_text("window._roiUploadData = " + json.dumps(docs, separators=(",", ":")) + ";\n")
    jsd = out / "js"
    copied = []
    srcs = js_files(js_dir)
    if srcs:
        jsd.mkdir(exist_ok=True)
        for s in srcs:
            shutil.copy2(s, jsd / s.name)
            copied.append(f"js/{s.name}")
    else:
        log.warning("no browser modules in %s: the staged set has no js/; the Playwright scripts need js/%s",
                    js_dir or JS_DIR, FIBER_JS)
    url = tgt["launch_url"] if tgt else None
    a = _access(ds)
    browser = {"catalog": getattr(ds, "catalog_url", None), "sample_catalog": _sample_catalog(ds),
               "access_mode": a["mode"], "launch_from": tgt["launch_from"] if tgt else None,
               "public_copy": tgt["public_copy"] if tgt else None, "no_browser": no_browser}
    manifest = {
        "dataset": ds.name, "dataset_id": getattr(ds, "id", None), "sample": ds.sample, "catalog_id": cid,
        "zoom": z, "group": group, "launch_url": url, **browser,
        "created": _dt.datetime.now().isoformat(timespec="seconds"),
        "rois": items, "stage_js": {"file": "stage_rois.js", "sha256": _sha256(stage_js),
                                    "bytes": stage_js.stat().st_size},
        "js": [{"file": c, "sha256": _sha256(out / c)} for c in copied],
        "over_limit": big,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    return {"dir": str(out), "n": len(items), "titles": titles, "catalog_id": cid, "zoom": z, "group": group,
            "files": [str(out / it["file"]) for it in items], "stage_js": str(stage_js),
            "manifest": str(out / "manifest.json"), "js": [str(out / c) for c in copied], "over_limit": big,
            "launch_url": url, **browser}


def _sample_catalog(ds):
    try:
        return str(ds.sample_catalog_url())
    except Exception as e:   # noqa: BLE001 - a record field only
        log.debug("sample catalog lookup failed: %s", e)
        return None


def read_manifest(stage_dir):
    p = Path(stage_dir) / "manifest.json"
    if not p.is_file():
        raise UserFixableError(f"{stage_dir}: no manifest.json; stage the ROIs first (cartoagent cartoscope stage)")
    try:
        man = json.loads(p.read_text())
    except json.JSONDecodeError as e:
        raise UserFixableError(f"{p}: not JSON ({e})") from e
    missing = [it["file"] for it in man.get("rois", []) if not (Path(stage_dir) / it["file"]).is_file()]
    if missing:
        raise UserFixableError(f"{stage_dir}: staged files missing: {', '.join(missing[:5])}; stage again")
    return man


def copy_to_playwright(stage_dir, name, root=None):
    """Copy a staged set to <root>/.playwright-mcp/<name> (root: the current directory, where the Playwright MCP
    runner runs). Returns the target; the same folder is left as it is."""
    if not re.match(r"^[A-Za-z0-9._-]+$", str(name)) or str(name) in (".", ".."):
        raise UserFixableError(f"--playwright {name!r}: use letters, digits, '.', '_' and '-'")
    src = Path(stage_dir).resolve()
    dst = (Path(root) if root else Path.cwd()) / PLAYWRIGHT_ROOT / name
    dres = dst.resolve()
    if dres == src:
        return dst
    if dres in src.parents or src in dres.parents:
        raise UserFixableError(f"--playwright {name!r}: {dst} and the staged set {src} lie inside one another; "
                               f"stage to a folder outside {dst} or pick another --playwright name")
    if dst.exists():
        if not (dst / "manifest.json").is_file():
            raise UserFixableError(f"{dst} exists and is not a staged set (no manifest.json); pick another name")
        shutil.rmtree(dst)
    shutil.copytree(src, dst)
    return dst


# ---------------------------------------------------------------- review-session configuration

def _parse_opts(spec, what):
    """'KIND:NAME[,key=value|flag ...]' -> (kind, name, {opts}). `label=` takes the rest of the string."""
    head, sep, rest = str(spec).partition(",")
    kind, colon, name = head.partition(":")
    if not colon or not name.strip():
        raise UserFixableError(f"{what} {spec!r}: expected KIND:NAME[,options] (e.g. bg:dapi or "
                               "factor:t18-f192,mode=RAW_PIXEL,subset=42+48,hide)")
    opts = {}
    while rest:
        if rest.startswith("label="):
            opts["label"] = rest[len("label="):]
            break
        item, _, rest = rest.partition(",")
        k, eq, v = item.partition("=")
        k = k.strip()
        if k:
            opts[k] = v.strip() if eq else True
    return kind.strip().lower(), name.strip(), opts


def _float(v, key, spec, lo, hi):
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise UserFixableError(f"{spec!r}: {key}={v!r} is not a number") from None
    if not lo <= x <= hi:
        raise UserFixableError(f"{spec!r}: {key}={x:g} is outside {lo:g}..{hi:g}")
    return x


def _local_only_layer(spec, name, ds, page_ds, what):
    """Exit 4 for a layer the CartoScope page cannot have: a local-only entry of ds (a further decode '<m>-<decode>'
    or a model only in fic/), or one the public copy lacks (checks.models.local_only)."""
    a = _access(ds)
    public_copy = a.get("public_copy") or {}
    where = (f"the public copy {public_copy.get('id')} the browser opens" if a.get("launch_from") == "public_copy"
             else f"{page_ds.name}/{page_ds.sample}")
    raise UserFixableError(f"--layers-under {spec!r}: {what} '{name}' is local only (in the local files, not in "
                           f"{where}); the browser shows only the public Catalog's layers. Draw it headlessly "
                           "(cartoagent draw ...) instead")


def _entry_flag(ds, mid, key):
    """ds.entry(mid)[key] as a bool; False for an unknown model or a Dataset-like object without entries."""
    try:
        return bool((ds.entry(mid) or {}).get(key))
    except Exception:   # noqa: BLE001 - a flag lookup only; unknown models are reported by the caller
        return False


def parse_layer(spec, ds=None, page_ds=None):
    """One --layers-under SPEC -> a CFG layer, checked against the Dataset when given.

    bg:NAME                       a background raster (a basemap key of the Catalog: dapi, hne, sge ...);
    factor:MODEL                  a factor-set layer of a Model of the Sample;
    options: mode=CELLS|BOUNDARIES|RAW_PIXEL|RASTER|CELL&BOUND, radius=R, opacity=O, subset=K1+K2 (needs
    mode=RAW_PIXEL; the Factor-drawer solo set), hide, label=TEXT (the exact Load-dialog text; the rest of SPEC).

    page_ds: the Dataset whose Catalog the page opens (browser_target()["dataset"]), when it is not ds: the
    public copy of a local Dataset. Layers are then checked against the public copy, and a local-only layer (an entry
    marked local_only, a model in the public copy check's local_only list, a background only the local Catalog has) is
    refused with exit 4. A local_only entry of ds is refused in every case (local-fic, whose page_ds is ds)."""
    page_ds = page_ds if page_ds is not None else ds
    kind, name, o = _parse_opts(spec, "--layers-under")
    known = {"mode", "radius", "opacity", "subset", "hide", "label"}
    bad = sorted(set(o) - known)
    if bad:
        raise UserFixableError(f"--layers-under {spec!r}: unknown option(s) {', '.join(bad)} "
                               f"(known: {', '.join(sorted(known))})")
    L = {"kind": kind, "name": name}
    if kind == "bg":
        if ds is not None:
            names = page_ds.basemap_names()
            hit = [b for b in names if b.lower() == name.lower()]
            if not hit:
                if page_ds is not ds and any(b.lower() == name.lower() for b in ds.basemap_names()):
                    _local_only_layer(spec, name, ds, page_ds, "background")
                raise UserFixableError(f"--layers-under {spec!r}: no background '{name}' in "
                                       f"{page_ds.name}/{page_ds.sample}; backgrounds: {', '.join(names) or '(none)'}")
            L["name"] = hit[0]
        L["match"] = {"exact": o.get("label"), "contains": L["name"]}
        if any(k in o for k in ("mode", "subset")):
            raise UserFixableError(f"--layers-under {spec!r}: mode and subset apply to factor layers only")
    elif kind == "factor":
        from cartoagent.dataset import canonical_model_id
        raw = name
        n_factors = None
        if ds is not None:
            mid = canonical_model_id(name[:-5] if name.endswith("-cell") else name)
            local = {m["id"]: m for m in ds.models()}
            public_local_only = ((_access(ds).get("public_copy") or {}).get("checks", {}).get("models") or {}
                               ).get("local_only") or []
            if mid in local and (_entry_flag(ds, mid, "local_only") or mid in public_local_only):
                _local_only_layer(spec, name, ds, page_ds, "model")
            ents = {m["id"]: m for m in page_ds.models()} if page_ds is not ds else local
            if mid not in ents:
                if mid in local:
                    _local_only_layer(spec, name, ds, page_ds, "model")
                raise UserFixableError(f"--layers-under {spec!r}: no model '{name}' in {page_ds.name}/"
                                       f"{page_ds.sample}; models: "
                                       f"{', '.join(m for m in ents if not _entry_flag(page_ds, m, 'local_only')) or '(none)'}")
            e = page_ds.entry(mid)
            raw = str((e.get("cat") or {}).get("id") or mid)
            n_factors = ents[mid].get("n_factors")
            L["name"] = mid
            L["display_name"] = ents[mid].get("display_name")
        L["match"] = {"exact": o.get("label"), "id": raw,
                      "ids": sorted({raw, raw.replace("_", "-"), raw.replace("-", "_")})}
        if "mode" in o:
            mode = str(o["mode"]).upper()
            if mode not in FACTOR_MODES:
                raise UserFixableError(f"--layers-under {spec!r}: mode {o['mode']!r}; one of {', '.join(FACTOR_MODES)}")
            L["mode"] = mode
        if "subset" in o:
            try:
                ks = [int(x) for x in str(o["subset"]).replace(",", "+").split("+") if x.strip()]
            except ValueError:
                raise UserFixableError(f"--layers-under {spec!r}: subset= takes factor numbers K1+K2+...") from None
            if not ks:
                raise UserFixableError(f"--layers-under {spec!r}: subset= is empty")
            if L.get("mode") != "RAW_PIXEL":
                raise UserFixableError(f"--layers-under {spec!r}: subset= needs mode=RAW_PIXEL (the only mode whose "
                                       "Factor-drawer solo works)")
            if n_factors:
                out = [k for k in ks if not 0 <= k < int(n_factors)]
                if out:
                    raise UserFixableError(f"--layers-under {spec!r}: factor(s) {out} outside 0..{int(n_factors) - 1}")
            L["factorSubset"] = list(dict.fromkeys(ks))
    else:
        raise UserFixableError(f"--layers-under {spec!r}: kind '{kind}' is not bg or factor (gene groups go in "
                               "--genes-over)")
    if "radius" in o:
        L["radius"] = _float(o["radius"], "radius", spec, 0.0, 100.0)
    if "opacity" in o:
        L["opacity"] = _float(o["opacity"], "opacity", spec, 0.0, 1.0)
    if o.get("hide") is True:
        L["hide"] = True
    return L


_GENE_RE = re.compile(r"^(?:(?P<group>[^=]+)=)?(?P<genes>[^=:]+?)(?::(?P<color>#?[0-9A-Fa-f]{6}))?$")


def parse_gene_group(spec, radius=None, ds=None):
    """'GROUP=G1+G2:#hex' (GROUP and the colour optional) -> a CFG gene layer; genes checked against the Dataset's
    gene list when it has one."""
    m = _GENE_RE.match(str(spec).strip())
    if not m:
        raise UserFixableError(f"--genes-over {spec!r}: expected GROUP=G1+G2:#RRGGBB (e.g. 'Osteoclast=Ctsk+Acp5:"
                               "#FFE598')")
    genes = [g.strip() for g in m.group("genes").split("+") if g.strip()]
    if not genes:
        raise UserFixableError(f"--genes-over {spec!r}: no genes")
    group = (m.group("group") or "").strip() or "+".join(genes)
    L = {"kind": "gene", "genes": genes, "group": group}
    if m.group("color"):
        L["color"] = check_color(m.group("color"), f"--genes-over {spec!r}:")
    if radius is not None:
        L["radius"] = float(radius)
    if ds is not None:
        if getattr(ds, "_gene_bins", None) is not None:
            ds.gene_bins(genes)   # unknown genes exit 4 with suggestions
        else:
            log.warning("%s/%s: the Catalog lists no genes; gene group %s not checked", ds.name, ds.sample, group)
    return L


def _rel(path, base):
    """`path` relative to `base` when it lies inside it, else absolute (with a warning)."""
    p, b = Path(path).resolve(), Path(base).resolve()
    try:
        return p.relative_to(b).as_posix()
    except ValueError:
        log.warning("%s is outside %s: the script names it by its absolute path, and the Playwright MCP runner "
                    "reads only under its allowed roots (stage with --playwright NAME)", p, b)
        return p.as_posix()


def find_title(manifest, title):
    """The staged title for `title` (exact, or with the manifest's group prefix)."""
    titles = [it["title"] for it in manifest.get("rois", [])]
    if title in titles:
        return title
    g = manifest.get("group")
    if g and f"{g}/{title}" in titles:
        return f"{g}/{title}"
    raise UserFixableError(f"--first-roi {title!r} is not a staged title; titles: {', '.join(titles[:12])}"
                           + (" ..." if len(titles) > 12 else ""))


def review_session_config(ds, stage_dir, layers_under, genes_over, first_roi, zoom=20, host=None, roi_opacity=0.3,
                          gene_radius=0.6, base=None):
    """The CFG of js/playwright/review_session.js (checked against the Dataset and the staged set)."""
    man = read_manifest(stage_dir)
    tgt = browser_target(ds, host)   # exit 4 for a local Dataset without a verified public copy
    cid = tgt["catalog_id"]
    if man.get("catalog_id") != cid:
        raise UserFixableError(f"{stage_dir} was staged for catalogId {man.get('catalog_id')!r}, the page of "
                               f"{'the public copy' if tgt['launch_from'] == 'public_copy' else 'the Dataset'} shows "
                               f"{cid!r} (CartoScope refuses a mismatch); stage again with this Dataset")
    page_ds = tgt["dataset"]
    fiber = Path(stage_dir) / "js" / FIBER_JS
    if not fiber.is_file():
        raise UserFixableError(f"{stage_dir}: no js/{FIBER_JS}; the browser modules (package data "
                               "cartoagent/js/cartoscope/) were missing at staging time; install them and stage again")
    base = Path(base) if base else Path.cwd()
    if PLAYWRIGHT_ROOT not in Path(stage_dir).resolve().parts:
        log.warning("%s is not under %s/: the Playwright MCP runner may not read it (stage with --playwright NAME)",
                    stage_dir, PLAYWRIGHT_ROOT)
    under = [parse_layer(s, ds, page_ds) for s in layers_under or []]
    over = [parse_gene_group(s, gene_radius, page_ds) for s in genes_over or []]
    groups = [g["group"] for g in over]
    if len(set(groups)) != len(groups):
        raise UserFixableError(f"--genes-over: group names must be unique ({', '.join(groups)})")
    if roi_opacity is not None and not 0 <= float(roi_opacity) <= 1:
        raise UserFixableError(f"--roi-opacity {roi_opacity}: give a value in 0..1")
    return {
        "launchUrl": tgt["launch_url"],
        "catalogId": cid,
        "fiberJs": _rel(fiber, base),
        "roiDir": _rel(Path(stage_dir) / "per_roi", base),
        "roiFiles": [Path(it["file"]).name for it in man["rois"]],
        "roiTitles": [it["title"] for it in man["rois"]],
        "group": man.get("group"),
        "firstRoi": find_title(man, first_roi),
        "zoom": float(zoom),
        "layersUnderRois": under,
        "roiOpacity": None if roi_opacity is None else float(roi_opacity),
        "layersOverRois": over,
    }


def save_bookmark_config(title, description, fiber_js=None, base=None):
    """The CFG of js/playwright/save_bookmark.js. Bookmarks cartoagent saves are always Unlisted."""
    title, description = str(title or "").strip(), str(description or "").strip()
    if not title:
        raise UserFixableError("--title is empty")
    if not description:
        raise UserFixableError("--description is empty: say what the bookmark shows (layers, ROIs, first ROI)")
    cfg = {"title": title, "description": description, "visibility": "Unlisted", "fiberJs": None}
    if fiber_js is not None:
        if not Path(fiber_js).is_file():
            raise UserFixableError(f"{fiber_js}: not found (the staged js/{FIBER_JS})")
        cfg["fiberJs"] = _rel(fiber_js, Path(base) if base else Path.cwd())
    return cfg


def render_template(name, cfg, template_dir=None):
    """The template `name` with its one __CFG__ token replaced by the JSON of `cfg`."""
    p = Path(template_dir or TEMPLATE_DIR) / name
    if not p.is_file():
        raise UserFixableError(f"template {p} is missing from the cartoagent package")
    text = p.read_text()
    if text.count(CFG_TOKEN) != 1:
        raise UserFixableError(f"template {p}: expected exactly one {CFG_TOKEN}")
    return text.replace(CFG_TOKEN, json.dumps(cfg, indent=1, ensure_ascii=False))


# ---------------------------------------------------------------- loopback server

LOOPBACK = "127.0.0.1"


def _handler(root):
    root = Path(root).resolve()

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(root), **kw)

        def end_headers(self):
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "*")
            self.send_header("Access-Control-Allow-Private-Network", "true")
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def do_OPTIONS(self):   # noqa: N802 - http.server naming
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _inside(self):
            raw = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
            if any(part == ".." for part in re.split(r"[/\\]+", raw)):
                return False
            target = Path(self.translate_path(self.path)).resolve()
            return target == root or root in target.parents

        def send_head(self):
            if not self._inside():
                self.send_error(403, "outside the served directory")
                return None
            return super().send_head()

        def list_directory(self, path):
            self.send_error(403, "directory listing is off")
            return None

        def log_message(self, fmt, *args):
            log.debug("serve: " + fmt, *args)

    return Handler


def make_server(directory, port=DEFAULT_SERVE_PORT):
    """A ThreadingHTTPServer on 127.0.0.1:<port> (0 = any free port) serving only `directory`."""
    d = Path(directory)
    if not d.is_dir():
        raise UserFixableError(f"{directory}: not a directory")
    try:
        return http.server.ThreadingHTTPServer((LOOPBACK, int(port)), _handler(d))
    except OSError as e:
        raise UserFixableError(f"cannot listen on {LOOPBACK}:{port} ({e}); pick another --port") from e


def runbook_stage_dir(runbook_name, name):
    """<Runbook>/cache/cartoscope/<name>."""
    from cartoagent import runbook as rb
    _, folder = rb.find(runbook_name)
    return folder / "cache" / "cartoscope" / name


def env_runbook(arg):
    return arg or os.environ.get("CARTOAGENT_RUNBOOK") or None
