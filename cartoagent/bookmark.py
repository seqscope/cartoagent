"""Headless read of a saved CartoScope Bookmark (opt-in): Bookmark id -> ROI GeoJSON, layer colours, record.

A CartoScope Bookmark is a saved view: the Dataset it shows, the view state, the layers and their colours, and
every ROI of the session. CartoScope stores it in its AppSync GraphQL API, and one `getBookmark(id)` query returns
all of it, ROI geometries included (no second fetch). This module reads that query without a browser.

Opt-in and inert by default. The read needs two values, the AppSync endpoint and the Cognito identity pool id that
CartoScope uses. They are visible to any CartoScope visitor (the page's network log and app configuration), but
they identify CartoScope's own cloud stack, so they never ship in this repository. Give them as

    CARTOAGENT_APPSYNC_ENDPOINT      https://<api-id>.appsync-api.<region>.amazonaws.com/graphql
    CARTOAGENT_COGNITO_IDENTITY_POOL <region>:<uuid>

or in ~/.config/cartoagent/cartoscope.json as {"appsync_endpoint": ..., "cognito_identity_pool": ...}. Without
them every read exits 4 and says so; the fallback is the browser route (the cartoscope-roi-geojson skill: open the
Bookmark link and export its ROIs).

Authentication (measured; cartoagent-lite's docs/appsync_findings.md): reads go through the Cognito identity
pool's guest (unauthenticated) role, the same one every CartoScope page visitor gets. Two unsigned JSON calls
(GetId, GetCredentialsForIdentity) return short-lived credentials; each GraphQL POST is then signed with AWS
Signature Version 4. No login, no user AWS credentials, stdlib only (urllib, hmac, hashlib). An Unlisted
Bookmark is readable by anyone who has its id: Unlisted means "not listed", not "private".

Writes (createBookmark, updateBookmark, deleteBookmark) need a personal CartoScope login token and are NOT
implemented here; Bookmark saves stay in the browser, approved one at a time.

Conversion (bookmark_to_geojson): each `roi` asset's `options` (a JSON string) holds `geometry`, already a GeoJSON
Feature wrapping a MultiPolygon, so the conversion passes the geometry through unchanged and only names it:
`properties.title` (+ `name`, the same value) is the asset title, `color` the asset colour. An ROI without a
title is named `ROI_untitled_<n>`, outside CartoScope's own `ROI<n>` auto-names, so it cannot merge with a real
ROI downstream (cartoagent merges ROIs that share a name). ROI assets whose geometry is missing are counted
("lost geometry"): a loss means the asset schema moved, and callers must refuse a partial result.
"""

import copy
import datetime
import hashlib
import hmac
import json
import logging
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from cartoagent.errors import ToolFailure, UserFixableError

log = logging.getLogger("cartoagent")

ENV_ENDPOINT = "CARTOAGENT_APPSYNC_ENDPOINT"
ENV_POOL = "CARTOAGENT_COGNITO_IDENTITY_POOL"
#: config key -> (environment variable, keys accepted in the config file, first one preferred)
CONFIG = {"endpoint": (ENV_ENDPOINT, ("appsync_endpoint", "endpoint")),
          "identity_pool_id": (ENV_POOL, ("cognito_identity_pool", "identity_pool_id"))}

#: Fallback signing region for an endpoint host that does not name one (a proxy, a custom domain). The AppSync
#: region comes from the endpoint host (region_from_endpoint); Cognito's from the pool id's prefix.
REGION = "us-east-1"
TIMEOUT = 30

#: Personal fields of a Bookmark record. GET_BOOKMARK does not ask for them; sanitize() still removes them from
#: every copy cartoagent writes, in case a record from elsewhere carries them.
OWNER_FIELDS = ("owner", "ownerEmail", "authorId", "authorName")
UNTITLED_PREFIX = "ROI_untitled_"
#: CartoScope places Catalog µm on a web map as degrees: 1 degree = 111319.49 µm (earlier analysis code by the
#: same author, not distributed); used only to report the saved view centre in µm.
UM_PER_DEGREE = 111319.49

#: getBookmark, the CartoScope frontend's own query text (measured 2026-08-11) without the personal fields
#: (OWNER_FIELDS): nothing cartoagent does needs them, so it does not ask for them.
GET_BOOKMARK = """query ($id: ID!) { getBookmark(id: $id) {
  id scope dataset { catalogId provider yaml bucket uri }
  title description
  viewState { lat lng zoom isFactorDrawerOpen }
  assets { title assetType factorId options toggledOptions assetUrls
           properties { id color { r g b a } alias topN }
           styles { color radius opacity visibility }
           interactionMode factorToggleStates alias_source hasK2 }
  createdAt updatedAt } }"""

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_POOL_RE = re.compile(r"^[a-z]{2}(-[a-z]+)+-\d+:[0-9a-fA-F-]+$")


# ---------------------------------------------------------------- configuration

def config_path():
    """~/.config/cartoagent/cartoscope.json (the user's own, outside every repository)."""
    return Path.home() / ".config" / "cartoagent" / "cartoscope.json"


def _read_file(path):
    """The config file as a dict, {} when absent. A file that is not a JSON object raises UserFixableError."""
    p = Path(path)
    if not p.is_file():
        return {}
    try:
        doc = json.loads(p.read_text())
    except (OSError, json.JSONDecodeError) as e:
        raise UserFixableError(f"{p}: not readable as JSON ({e})") from e
    if not isinstance(doc, dict):
        raise UserFixableError(f"{p}: expected a JSON object with appsync_endpoint and cognito_identity_pool")
    return doc


def _resolve(path=None):
    """(config dict with None for missing values, {key: 'env'|'file'|None})."""
    path = config_path() if path is None else Path(path)
    cfg, src = {}, {}
    disk = None
    for key, (env, file_keys) in CONFIG.items():
        v = (os.environ.get(env) or "").strip()
        if v:
            cfg[key], src[key] = v, "env"
            continue
        if disk is None:
            disk = _read_file(path)
        v = next((str(disk[k]).strip() for k in file_keys if disk.get(k)), "")
        cfg[key], src[key] = (v, "file") if v else (None, None)
    return cfg, src


def not_configured_message(missing, path=None):
    path = config_path() if path is None else Path(path)
    envs = ", ".join(CONFIG[k][0] for k in missing)
    return (f"CartoScope bookmark read is not configured (missing {envs}). It is opt-in: set "
            f"{ENV_ENDPOINT} (the AppSync GraphQL URL CartoScope calls, https://<api-id>.appsync-api.<region>"
            f".amazonaws.com/graphql) and {ENV_POOL} (its Cognito identity pool id, '<region>:<uuid>'), or write "
            f'them to {path} as {{"appsync_endpoint": "...", "cognito_identity_pool": "..."}}. Both values '
            "appear in any CartoScope page's network log; keep them out of every repository. Without them, use "
            "the browser route instead (cartoscope-roi-geojson skill): open the Bookmark link in CartoScope, export "
            "its ROIs, and pass the exported file to the roi commands")


def _check(cfg):
    ep, pool = cfg["endpoint"], cfg["identity_pool_id"]
    if not ep.startswith("https://") or not urllib.parse.urlparse(ep).netloc:
        raise UserFixableError(f"{ENV_ENDPOINT}: expected an https:// GraphQL URL (the value is not shown)")
    if not _POOL_RE.match(pool):
        raise UserFixableError(f"{ENV_POOL}: expected '<region>:<uuid>' (e.g. us-east-1:...), got a value "
                               "without a region prefix")
    return cfg


def config_status(path=None):
    """Whether the bookmark read is configured, without any network call and without revealing the values:
    {configured, source: {endpoint, identity_pool_id: 'env'|'file'|None}, missing, file, error}."""
    path = config_path() if path is None else Path(path)
    rep = {"configured": False, "source": {}, "missing": [], "file": str(path), "error": None}
    try:
        cfg, src = _resolve(path)
        rep["source"] = src
        rep["missing"] = [k for k, v in cfg.items() if not v]
        if not rep["missing"]:
            _check(cfg)
            rep["configured"] = True
    except UserFixableError as e:
        rep["error"] = str(e)
    return rep


def load_config(path=None):
    """{'endpoint', 'identity_pool_id'}: environment first, then ~/.config/cartoagent/cartoscope.json. Exits 4
    (UserFixableError) with instructions and the browser fallback when a value is missing or malformed."""
    cfg, _ = _resolve(path)
    missing = [k for k, v in cfg.items() if not v]
    if missing:
        raise UserFixableError(not_configured_message(missing, path))
    return _check(cfg)


def config_source(path=None):
    """'env', 'file' or 'env+file': where the configuration came from (recorded in provenance; never the values)."""
    _, src = _resolve(path)
    vals = sorted({v for v in src.values() if v})
    return "+".join(vals) or None


# ---------------------------------------------------------------- references

def parse_bookmark_ref(ref):
    """A Bookmark id or a CartoScope link carrying `bookmark=<id>` -> (id, host or None).

    Exit 4 for a link on another host than CartoScope's (*.cartoscope.app, *.carto-scope.org), a link without
    `bookmark=`, or an id with characters a Bookmark id never has."""
    from cartoagent.dataset import CARTOSCOPE_HOST_RE
    s = str(ref).strip()
    host = None
    if re.match(r"^https?://", s, re.I):
        u = urllib.parse.urlparse(s)
        host = (u.hostname or "").lower() or None
        if not host or not CARTOSCOPE_HOST_RE.search(host):
            raise UserFixableError(f"{s} is not a CartoScope link (host {host or 'missing'}): a Bookmark link is on "
                                   "a CartoScope host such as main.cartoscope.app; or give the Bookmark id itself")
        q = urllib.parse.parse_qs(u.query) or urllib.parse.parse_qs(urllib.parse.urlparse(u.fragment).query)
        vals = [v.strip() for v in q.get("bookmark", []) if v.strip()]
        if not vals:
            raise UserFixableError(f"{s} carries no bookmark=<id>: give the Bookmark link CartoScope shares "
                                   "(…/dataset?bookmark=<id>) or the id itself")
        s = vals[0]
    if not _ID_RE.match(s):
        raise UserFixableError(f"{ref!r} is not a CartoScope Bookmark id or link (ids are letters, digits, '-' "
                               "and '_')")
    return s, host


def region_from_endpoint(endpoint, default=REGION):
    """`<id>.appsync-api.<region>.amazonaws.com` -> `<region>`; `default` for any other host (a proxy, a custom
    domain). The signing scope must follow the endpoint: a wrong region fails as an opaque signature mismatch."""
    parts = urllib.parse.urlparse(endpoint).netloc.split(".")
    if len(parts) >= 5 and parts[1] == "appsync-api":
        return parts[2]
    return default


# ---------------------------------------------------------------- network (guest read)

def _post_json(url, body, headers, timeout=TIMEOUT):
    req = urllib.request.Request(url, data=body.encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode(errors="replace")[:300]
        except Exception:   # noqa: BLE001 - the status line is enough
            pass
        raise ToolFailure(f"CartoScope API request failed: HTTP {e.code} from {urllib.parse.urlparse(url).netloc}"
                          + (f": {detail}" if detail else "")) from e
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise ToolFailure(f"CartoScope API not reachable ({getattr(e, 'reason', e)}); the browser route "
                          "(cartoscope-roi-geojson skill) is the fallback") from e


def guest_credentials(identity_pool_id, region=None):
    """Temporary guest credentials of the Cognito identity pool: {access_key, secret_key, session_token}.

    Two unsigned JSON calls (GetId, then GetCredentialsForIdentity), the unauthenticated role every page visitor
    gets. `region` is Cognito's own region, the pool id's prefix ('us-east-1:<uuid>'), not the AppSync region.
    The response field is `SecretKey` here, not `SecretAccessKey` as elsewhere in AWS."""
    region = region or identity_pool_id.split(":")[0]
    url = f"https://cognito-identity.{region}.amazonaws.com/"
    hdr = {"Content-Type": "application/x-amz-json-1.1"}
    ident = _post_json(url, json.dumps({"IdentityPoolId": identity_pool_id}),
                       dict(hdr, **{"X-Amz-Target": "AWSCognitoIdentityService.GetId"}))
    creds = _post_json(url, json.dumps({"IdentityId": ident["IdentityId"]}),
                       dict(hdr, **{"X-Amz-Target": "AWSCognitoIdentityService.GetCredentialsForIdentity"}))
    c = creds["Credentials"]
    return {"access_key": c["AccessKeyId"], "secret_key": c["SecretKey"], "session_token": c["SessionToken"]}


def _hmac(key, msg):
    return hmac.new(key, msg.encode(), hashlib.sha256).digest()


def signing_key(secret_key, datestamp, region, service):
    """SigV4 derived signing key: HMAC chain AWS4<secret> -> date -> region -> service -> 'aws4_request'."""
    k = _hmac(("AWS4" + secret_key).encode(), datestamp)
    for part in (region, service, "aws4_request"):
        k = _hmac(k, part)
    return k


def sigv4_headers(creds, url, payload, region=REGION, service="appsync", now=None):
    """SigV4 headers for a JSON POST to `url`. Signed: content-type, host, x-amz-date, x-amz-security-token (every
    signed header is also sent; AppSync rejects the signature otherwise)."""
    parts = urllib.parse.urlparse(url)
    host, path = parts.netloc, parts.path or "/"
    now = now or datetime.datetime.now(datetime.timezone.utc)
    amzdate = now.strftime("%Y%m%dT%H%M%SZ")
    datestamp = now.strftime("%Y%m%d")
    signed_headers = "content-type;host;x-amz-date;x-amz-security-token"
    canonical_headers = (f"content-type:application/json\nhost:{host}\nx-amz-date:{amzdate}\n"
                         f"x-amz-security-token:{creds['session_token']}\n")
    canonical_request = "\n".join(["POST", path, "", canonical_headers, signed_headers,
                                   hashlib.sha256(payload.encode()).hexdigest()])
    scope = f"{datestamp}/{region}/{service}/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", amzdate, scope,
                         hashlib.sha256(canonical_request.encode()).hexdigest()])
    signature = hmac.new(signing_key(creds["secret_key"], datestamp, region, service),
                         to_sign.encode(), hashlib.sha256).hexdigest()
    return {
        "Content-Type": "application/json",
        "X-Amz-Date": amzdate,
        "X-Amz-Security-Token": creds["session_token"],
        "Authorization": (f"AWS4-HMAC-SHA256 Credential={creds['access_key']}/{scope}, "
                          f"SignedHeaders={signed_headers}, Signature={signature}"),
    }


def get_bookmark(bookmark_id, config=None, creds=None):
    """The full Bookmark record (dataset pointer, view state, layers, ROIs), read as a guest.

    Exit 4 when the API returns no Bookmark for the id (wrong id, or not readable by the guest role); exit 5 when it
    returns GraphQL errors or cannot be reached."""
    cfg = config or load_config()
    # Two resources, two regions: Cognito lives in the region the pool id names as its prefix; the SigV4 scope is
    # AppSync's own region, read off the endpoint host.
    creds = creds or guest_credentials(cfg["identity_pool_id"], region=cfg["identity_pool_id"].split(":")[0])
    payload = json.dumps({"query": GET_BOOKMARK, "variables": {"id": bookmark_id}})
    headers = sigv4_headers(creds, cfg["endpoint"], payload, region=region_from_endpoint(cfg["endpoint"]))
    out = _post_json(cfg["endpoint"], payload, headers)
    if out.get("errors"):
        raise ToolFailure("getBookmark failed: %s" % json.dumps(out["errors"])[:400])
    book = (out.get("data") or {}).get("getBookmark")
    if book is None:
        raise UserFixableError(f"no CartoScope Bookmark {bookmark_id!r} (wrong id, a Bookmark of another CartoScope "
                               "deployment than the configured endpoint, or not readable as a guest)")
    return book


# ---------------------------------------------------------------- conversion

def _options(asset):
    """An asset's `options` as a dict ({} when absent; None when it is a string that is not JSON)."""
    opts = asset.get("options")
    if isinstance(opts, str):
        try:
            opts = json.loads(opts)
        except json.JSONDecodeError:
            return None
    return opts if isinstance(opts, dict) else ({} if opts is None else None)


def roi_assets(bookmark):
    return [a for a in (bookmark.get("assets") or []) if isinstance(a, dict) and a.get("assetType") == "roi"]


def convert_rois(bookmark):
    """(FeatureCollection, report) for the Bookmark's ROI assets; see bookmark_to_geojson.

    report: roi_assets (count), kept, lost (count), lost_titles, untitled (names given), duplicates ({title: n}),
    zoom ({title: zoomLevel} when an asset states one)."""
    assets = roi_assets(bookmark)
    real = {a.get("title") for a in assets if a.get("title")}
    features, lost_titles, untitled, zoom = [], [], [], {}
    for asset in assets:
        opts = _options(asset)
        feat = (opts or {}).get("geometry")
        if not isinstance(feat, dict) or not feat.get("geometry"):
            lost_titles.append(asset.get("title"))
            continue
        props = dict(feat.get("properties") or {})
        title = asset.get("title")
        if not title:   # never `title: None` (a present key defeats readers' fallbacks); never `ROI<n>`
            title = f"{UNTITLED_PREFIX}{len(features)}"
            while title in real:
                title += "_"
            untitled.append(title)
        props["title"] = title
        props["name"] = title            # the same value, for readers that look for `name`
        color = opts.get("color") or (asset.get("styles") or {}).get("color")
        if color:
            props["color"] = color
        if opts.get("zoomLevel") is not None:
            zoom[title] = opts["zoomLevel"]
        features.append({"type": "Feature", "properties": props, "geometry": feat["geometry"]})
    counts = {}
    for f in features:
        t = f["properties"]["title"]
        counts[t] = counts.get(t, 0) + 1
    report = {"roi_assets": len(assets), "kept": len(features), "lost": len(lost_titles),
              "lost_titles": [t if t else None for t in lost_titles], "untitled": untitled,
              "duplicates": {t: n for t, n in counts.items() if n > 1}, "zoom": zoom}
    return {"type": "FeatureCollection", "features": features}, report


def bookmark_to_geojson(bookmark):
    """The Bookmark's ROI assets as a GeoJSON FeatureCollection, geometry passed through unchanged.

    Non-ROI assets (backgrounds, factor layers, metadata) are skipped. Each Feature keeps the geometry Feature's own
    properties plus `title`, `name` (same value) and `color`. Lost geometry and duplicate titles are logged as
    warnings here; callers that write files use convert_rois and refuse a loss."""
    fc, rep = convert_rois(bookmark)
    if rep["lost"]:
        log.warning("%d of %d ROI asset(s) had no options.geometry and were skipped (%d kept); if that is all of "
                    "them, the CartoScope asset schema moved", rep["lost"], rep["roi_assets"], rep["kept"])
    if rep["duplicates"]:
        log.warning("duplicate ROI title(s) %s: cartoagent merges ROIs that share a title into one region; rename "
                    "them in CartoScope (or select with --titles) before trusting per-ROI numbers", rep["duplicates"])
    return fc


def sanitize(bookmark):
    """A deep copy with the personal fields (OWNER_FIELDS: owner, ownerEmail, authorId, authorName) removed at
    every level."""
    def strip(v):
        if isinstance(v, dict):
            return {k: strip(x) for k, x in v.items() if k not in OWNER_FIELDS}
        if isinstance(v, list):
            return [strip(x) for x in v]
        return v
    return strip(copy.deepcopy(bookmark))


def _hex(color):
    try:
        r, g, b = (int(round(float(color[c]))) for c in ("r", "g", "b"))
    except (TypeError, KeyError, ValueError):
        return None
    return "#{:02x}{:02x}{:02x}".format(*(max(0, min(255, v)) for v in (r, g, b)))


def layer_colors(bookmark):
    """{layer: [{layer, K, name, hex, alias}]} from the factor-layer assets: the colour each label had in the saved
    view. layer = the asset's factorId (else its title); name = str(K) (a viewer alias is a user label, not an
    approved name, so it goes to `alias`). The first asset of a layer wins; labels without a colour are skipped."""
    out = {}
    for a in bookmark.get("assets") or []:
        if not isinstance(a, dict) or not a.get("properties"):
            continue
        layer = str(a.get("factorId") or a.get("title") or "").strip()
        if not layer:
            continue
        if layer in out:
            log.warning("bookmark has several assets for layer %s; the first one's colours are used", layer)
            continue
        rows = []
        for p in a["properties"]:
            hx = _hex((p or {}).get("color") or {})
            try:
                k = int(p.get("id"))
            except (TypeError, ValueError):
                continue
            if hx is None:
                continue
            rows.append({"layer": layer, "K": k, "name": str(k), "hex": hx, "alias": p.get("alias") or ""})
        if rows:
            out[layer] = sorted(rows, key=lambda r: r["K"])
    return out


def bookmark_summary(bookmark):
    """What the Bookmark holds, without owner fields: id, title, description, scope, dataset, created/updated,
    view (centre in µm and zoom), asset counts by type, ROI titles, factor layers (labels, pinned labels)."""
    types = {}
    for a in bookmark.get("assets") or []:
        if isinstance(a, dict):
            t = a.get("assetType") or "?"
            types[t] = types.get(t, 0) + 1
    vs = bookmark.get("viewState") or {}
    view = None
    if vs.get("lng") is not None and vs.get("lat") is not None:
        view = {"x_um": round(float(vs["lng"]) * UM_PER_DEGREE, 1), "y_um": round(float(vs["lat"]) * UM_PER_DEGREE, 1),
                "zoom": vs.get("zoom")}
    layers = []
    for a in bookmark.get("assets") or []:
        if isinstance(a, dict) and a.get("properties"):
            pinned = [i for i, v in enumerate(a.get("factorToggleStates") or []) if v]
            layers.append({"layer": a.get("factorId") or a.get("title"), "asset_type": a.get("assetType"),
                           "n_labels": len(a["properties"]), "pinned": pinned})
    return {"id": bookmark.get("id"), "title": bookmark.get("title"), "description": bookmark.get("description"),
            "scope": bookmark.get("scope"), "dataset": dict(bookmark.get("dataset") or {}),
            "created": bookmark.get("createdAt"), "updated": bookmark.get("updatedAt"), "view": view,
            "assets": types, "rois": [a.get("title") for a in roi_assets(bookmark)], "layers": layers}
