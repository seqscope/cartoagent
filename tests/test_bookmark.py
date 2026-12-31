"""Opt-in headless CartoScope Bookmark read (cartoagent.bookmark, `roi from-bookmark`, doctor's status line).

Offline: no network, no credentials. The SigV4 expectation is AWS's own published key-derivation example; the
Bookmark fixture mirrors the measured asset shape (options is a JSON string whose `geometry` is a GeoJSON Feature
wrapping a MultiPolygon; cartoagent-lite's docs/appsync_findings.md). Adapted from earlier analysis code by the same
author (not distributed).

The one network test runs only when CARTOAGENT_APPSYNC_ENDPOINT, CARTOAGENT_COGNITO_IDENTITY_POOL and
CARTOAGENT_TEST_BOOKMARK are all set.
"""

import json
import logging
import os
import re
from pathlib import Path

import pytest

from cartoagent import bookmark as B, roi as roimod
from cartoagent.commands import doctor
from cartoagent.errors import ToolFailure, UserFixableError

REPO = Path(__file__).resolve().parents[1]

# AWS SigV4 documentation example (secret / date / region / service -> signing key).
AWS_EXAMPLE_SECRET = "wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY"
AWS_EXAMPLE_KEY_HEX = "f4780e2d9f65fa895f9c67b32ce1baf0b0d8a43505a000a1a9e090d414db404d"

RING = [[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0], [0.0, 0.0]]
FAKE_CFG = {"endpoint": "https://example.appsync-api.eu-west-2.amazonaws.com/graphql",
            "identity_pool_id": "us-east-1:0000-1111"}


def _roi_asset(title, color="#4488ff", dx=0.0, zoom=None):
    ring = [[x + dx, y] for x, y in RING]
    opts = {"color": color, "expectedLoadingOption": "all", "status": "Loading",
            "geometry": {"type": "Feature", "properties": {"id": f"roi-bookmark-{title}"},
                         "geometry": {"type": "MultiPolygon", "coordinates": [[ring]]}}}
    if zoom is not None:
        opts["zoomLevel"] = zoom
    return {"title": title, "assetType": "roi", "options": json.dumps(opts), "toggledOptions": "{}",
            "assetUrls": "{}", "styles": {"color": color, "radius": 2.2, "opacity": 0.8, "visibility": True}}


def _factor_asset(layer="t12-f48"):
    return {"title": layer, "assetType": "factor", "factorId": layer, "options": "{}",
            "factorToggleStates": [False, True, False],
            "properties": [{"id": "0", "color": {"r": 255, "g": 0, "b": 0, "a": 1}, "alias": "Podocyte", "topN": []},
                           {"id": "1", "color": {"r": 0, "g": 128, "b": 255, "a": 1}, "alias": None, "topN": []},
                           {"id": "2", "color": {"r": 1, "g": 2, "b": 3, "a": 1}, "alias": "", "topN": []}]}


def _book(assets=None):
    return {"id": "bm-1", "scope": "PUBLIC", "title": "Glomeruli",
            "description": "test bookmark",
            "dataset": {"catalogId": "cat-xyz", "provider": "cartostore", "yaml": "catalog.yaml",
                        "bucket": "cartostore", "uri": "s3/cartostore/data/demo/sample-a"},
            "owner": "someuser", "ownerEmail": "someone@example.org", "authorId": "auth-123",
            "authorName": "Some Person",
            "viewState": {"lat": 0.01, "lng": 0.02, "zoom": 14, "isFactorDrawerOpen": False},
            "assets": assets if assets is not None else [
                {"title": "bg", "assetType": "bg", "options": "{}"},
                _roi_asset("ROI311"),
                _factor_asset(),
                _roi_asset("ROI312", color="#ff0000", dx=20.0, zoom=17),
            ],
            "createdAt": "2026-03-18T00:00:00Z", "updatedAt": "2026-03-18T00:00:00Z"}


@pytest.fixture
def configured(monkeypatch, tmp_path):
    """Configuration from the environment, and a home without a config file."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv(B.ENV_ENDPOINT, FAKE_CFG["endpoint"])
    monkeypatch.setenv(B.ENV_POOL, FAKE_CFG["identity_pool_id"])


@pytest.fixture
def unconfigured(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv(B.ENV_ENDPOINT, raising=False)
    monkeypatch.delenv(B.ENV_POOL, raising=False)


@pytest.fixture
def no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("network call in an offline test")
    monkeypatch.setattr(B.urllib.request, "urlopen", refuse)
    monkeypatch.setattr(doctor, "_probe", lambda url, timeout=10: refuse())


# ---------------------------------------------------------------- signing (ported)

def test_signing_key_matches_aws_example():
    key = B.signing_key(AWS_EXAMPLE_SECRET, "20120215", "us-east-1", "iam")
    assert key.hex() == AWS_EXAMPLE_KEY_HEX


def test_sigv4_headers_shape():
    creds = {"access_key": "AKIDEXAMPLE", "secret_key": AWS_EXAMPLE_SECRET, "session_token": "TOKEN"}
    h = B.sigv4_headers(creds, "https://example.appsync-api.us-east-1.amazonaws.com/graphql", '{"query":"{x}"}')
    assert h["Authorization"].startswith("AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/")
    # every signed header must actually be sent, or AppSync rejects the signature
    assert "SignedHeaders=content-type;host;x-amz-date;x-amz-security-token" in h["Authorization"]
    assert h["X-Amz-Security-Token"] == "TOKEN"
    assert h["Content-Type"] == "application/json" and re.match(r"^\d{8}T\d{6}Z$", h["X-Amz-Date"])
    assert "/us-east-1/appsync/aws4_request" in h["Authorization"]


def test_sigv4_is_deterministic_for_a_fixed_time():
    import datetime
    creds = {"access_key": "AK", "secret_key": AWS_EXAMPLE_SECRET, "session_token": "T"}
    now = datetime.datetime(2026, 1, 2, 3, 4, 5, tzinfo=datetime.timezone.utc)
    a = B.sigv4_headers(creds, FAKE_CFG["endpoint"], "{}", region="eu-west-2", now=now)
    b = B.sigv4_headers(creds, FAKE_CFG["endpoint"], "{}", region="eu-west-2", now=now)
    c = B.sigv4_headers(creds, FAKE_CFG["endpoint"], "{ }", region="eu-west-2", now=now)
    assert a == b and a["X-Amz-Date"] == "20260102T030405Z"
    assert "20260102/eu-west-2/appsync/aws4_request" in a["Authorization"]
    assert a["Authorization"] != c["Authorization"]          # the payload is signed


def test_guest_credentials_two_unsigned_calls(monkeypatch):
    calls = []

    def fake_post(url, body, headers, timeout=None):
        calls.append((url, json.loads(body), headers))
        if headers["X-Amz-Target"].endswith("GetId"):
            return {"IdentityId": "us-east-1:guest"}
        return {"Credentials": {"AccessKeyId": "AK", "SecretKey": "SK", "SessionToken": "TK"}}

    monkeypatch.setattr(B, "_post_json", fake_post)
    creds = B.guest_credentials("us-east-1:0000-1111")
    assert creds == {"access_key": "AK", "secret_key": "SK", "session_token": "TK"}
    assert [c[2]["X-Amz-Target"] for c in calls] == ["AWSCognitoIdentityService.GetId",
                                                       "AWSCognitoIdentityService.GetCredentialsForIdentity"]
    assert calls[0][0] == "https://cognito-identity.us-east-1.amazonaws.com/"
    assert calls[0][1] == {"IdentityPoolId": "us-east-1:0000-1111"}
    assert calls[1][1] == {"IdentityId": "us-east-1:guest"}
    assert all("Authorization" not in c[2] for c in calls)   # unsigned


# ---------------------------------------------------------------- regions (ported)

def test_region_follows_the_configured_endpoint():
    assert B.region_from_endpoint("https://abc123.appsync-api.eu-west-2.amazonaws.com/graphql") == "eu-west-2"
    assert B.region_from_endpoint("https://abc123.appsync-api.us-east-1.amazonaws.com/graphql") == "us-east-1"
    assert B.region_from_endpoint("https://gql.example.com/graphql") == B.REGION


def test_get_bookmark_takes_its_two_regions_from_two_sources(monkeypatch):
    """Cognito's region is the pool id's prefix; SigV4's is the endpoint's. They need not agree."""
    seen = {}

    def fake_creds(pool, region=None):
        seen["cognito"] = (pool, region)
        return {"access_key": "AK", "secret_key": "SK", "session_token": "TK"}

    def fake_headers(creds, url, payload, region=None):
        seen["sigv4"] = region
        seen["query"] = json.loads(payload)
        return {}

    monkeypatch.setattr(B, "guest_credentials", fake_creds)
    monkeypatch.setattr(B, "sigv4_headers", fake_headers)
    monkeypatch.setattr(B, "_post_json", lambda url, body, headers: {"data": {"getBookmark": {"id": "b1"}}})
    assert B.get_bookmark("b1", config=FAKE_CFG) == {"id": "b1"}
    assert seen["cognito"] == ("us-east-1:0000-1111", "us-east-1")
    assert seen["sigv4"] == "eu-west-2"
    assert seen["query"]["variables"] == {"id": "b1"} and "getBookmark" in seen["query"]["query"]


def test_get_bookmark_query_asks_for_no_personal_fields():
    """The read asks for what the conversion uses and nothing personal (owner, e-mail, author)."""
    words = set(re.findall(r"[A-Za-z_]+", B.GET_BOOKMARK))
    assert not words & set(B.OWNER_FIELDS)
    assert {"title", "description", "scope", "dataset", "viewState", "assets", "options", "properties",
            "createdAt", "updatedAt"} <= words


def test_get_bookmark_null_and_errors(monkeypatch):
    creds = {"access_key": "AK", "secret_key": "SK", "session_token": "TK"}
    monkeypatch.setattr(B, "_post_json", lambda url, body, headers: {"data": {"getBookmark": None}})
    with pytest.raises(UserFixableError, match="no CartoScope Bookmark"):
        B.get_bookmark("nope", config=FAKE_CFG, creds=creds)
    monkeypatch.setattr(B, "_post_json", lambda url, body, headers: {"errors": [{"message": "boom"}]})
    with pytest.raises(ToolFailure, match="boom"):
        B.get_bookmark("x", config=FAKE_CFG, creds=creds)


# ---------------------------------------------------------------- conversion (ported)

def test_bookmark_to_geojson_pass_through():
    book = _book()
    fc = B.bookmark_to_geojson(book)
    assert fc["type"] == "FeatureCollection"
    assert len(fc["features"]) == 2                      # bg and factor assets are not ROIs
    assert [f["properties"]["title"] for f in fc["features"]] == ["ROI311", "ROI312"]
    assert [f["properties"]["name"] for f in fc["features"]] == ["ROI311", "ROI312"]
    assert fc["features"][1]["properties"]["color"] == "#ff0000"
    assert fc["features"][0]["properties"]["id"] == "roi-bookmark-ROI311"   # the Feature's own properties kept
    stored = json.loads(book["assets"][1]["options"])["geometry"]["geometry"]
    assert fc["features"][0]["geometry"] == stored        # unchanged, MultiPolygon nesting included
    assert fc["features"][0]["geometry"]["coordinates"][0][0][1] == [10.0, 0.0]


def test_bookmark_to_geojson_tolerates_bad_assets(caplog):
    book = {"assets": [
        {"title": "ROI-empty", "assetType": "roi", "options": "{}"},
        {"title": "ROI-nogeom", "assetType": "roi",
         "options": json.dumps({"geometry": {"type": "Feature", "properties": {}}})},
        {"title": "ROI-notjson", "assetType": "roi", "options": "{not json"},
        _roi_asset("ROI1"),
    ]}
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        fc = B.bookmark_to_geojson(book)
    assert [f["properties"]["title"] for f in fc["features"]] == ["ROI1"]
    assert "3 of 4 ROI asset(s)" in caplog.text
    _, rep = B.convert_rois(book)
    assert rep["lost"] == 3 and rep["kept"] == 1
    assert rep["lost_titles"] == ["ROI-empty", "ROI-nogeom", "ROI-notjson"]
    assert B.bookmark_to_geojson({"assets": [{"title": "x", "assetType": "roi", "options": "{}"}]})["features"] == []


def test_untitled_roi_gets_a_name_outside_the_roi_n_namespace():
    book = {"assets": [dict(_roi_asset("kept-a"), title=None), _roi_asset("kept-b"),
                       {k: v for k, v in _roi_asset("kept-c").items() if k != "title"}]}
    fc = B.bookmark_to_geojson(book)
    titles = [f["properties"]["title"] for f in fc["features"]]
    assert titles == ["ROI_untitled_0", "kept-b", "ROI_untitled_2"]
    assert [f["properties"]["name"] for f in fc["features"]] == titles
    assert not any(re.fullmatch(r"ROI\d+", t) for t in titles)
    # a fallback never lands on a real title
    clash = {"assets": [dict(_roi_asset("x"), title=None), _roi_asset("ROI_untitled_0")]}
    assert [f["properties"]["title"] for f in B.bookmark_to_geojson(clash)["features"]] == \
        ["ROI_untitled_0_", "ROI_untitled_0"]


def test_duplicate_titles_warn(caplog):
    book = {"assets": [_roi_asset("A"), _roi_asset("A", dx=20), _roi_asset("B", dx=40)]}
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        fc = B.bookmark_to_geojson(book)
    assert len(fc["features"]) == 3
    assert "duplicate ROI title" in caplog.text and "'A': 2" in caplog.text


def test_sanitize_strips_owner_fields_everywhere():
    book = _book()
    book["assets"][0]["owner"] = "nested"
    clean = B.sanitize(book)
    text = json.dumps(clean)
    for k in B.OWNER_FIELDS:
        assert f'"{k}"' not in text
    assert "someone@example.org" not in text and "Some Person" not in text
    assert clean["title"] == "Glomeruli" and len(clean["assets"]) == 4
    assert book["ownerEmail"] == "someone@example.org"       # the input is not modified


def test_layer_colors_and_summary():
    cols = B.layer_colors(_book())
    assert list(cols) == ["t12-f48"]
    rows = cols["t12-f48"]
    assert [(r["K"], r["hex"], r["name"], r["alias"]) for r in rows] == [
        (0, "#ff0000", "0", "Podocyte"), (1, "#0080ff", "1", ""), (2, "#010203", "2", "")]
    s = B.bookmark_summary(_book())
    assert s["assets"] == {"bg": 1, "roi": 2, "factor": 1}
    assert s["rois"] == ["ROI311", "ROI312"]
    assert s["layers"] == [{"layer": "t12-f48", "asset_type": "factor", "n_labels": 3, "pinned": [1]}]
    assert s["view"] == {"x_um": round(0.02 * B.UM_PER_DEGREE, 1), "y_um": round(0.01 * B.UM_PER_DEGREE, 1),
                         "zoom": 14}
    assert not set(B.OWNER_FIELDS) & set(s)


# ---------------------------------------------------------------- references and configuration

@pytest.mark.parametrize("ref,want", [
    ("abc-123_DEF", ("abc-123_DEF", None)),
    ("  abc123 ", ("abc123", None)),
    ("https://main.cartoscope.app/dataset?bookmark=abc123", ("abc123", "main.cartoscope.app")),
    ("https://test.cartoscope.app/dataset?uri=s3%2Fb%2Fk&bookmark=xyz", ("xyz", "test.cartoscope.app")),
    ("https://main.cartoscope.app/#/dataset?bookmark=h1", ("h1", "main.cartoscope.app")),
])
def test_parse_bookmark_ref(ref, want):
    assert B.parse_bookmark_ref(ref) == want


@pytest.mark.parametrize("ref", ["https://main.cartoscope.app/dataset?uri=s3/b/k", "not an id!", "a/b", "",
                                 "https://example.com/dataset?bookmark=abc123",
                                 "https://cartoscope.app.evil.example/dataset?bookmark=abc123"])
def test_parse_bookmark_ref_rejects(ref):
    with pytest.raises(UserFixableError):
        B.parse_bookmark_ref(ref)


def test_load_config_missing_names_env_and_browser_route(unconfigured):
    with pytest.raises(UserFixableError) as e:
        B.load_config()
    msg = str(e.value)
    assert B.ENV_ENDPOINT in msg and B.ENV_POOL in msg and "cartoscope-roi-geojson" in msg
    assert str(B.config_path()) in msg


def test_load_config_from_file_and_env_precedence(unconfigured, monkeypatch):
    p = B.config_path()
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"appsync_endpoint": "https://file.appsync-api.us-west-2.amazonaws.com/graphql",
                             "cognito_identity_pool": "us-west-2:aaaa-bbbb"}))
    assert B.load_config() == {"endpoint": "https://file.appsync-api.us-west-2.amazonaws.com/graphql",
                               "identity_pool_id": "us-west-2:aaaa-bbbb"}
    assert B.config_source() == "file"
    monkeypatch.setenv(B.ENV_POOL, "eu-west-1:cccc")
    assert B.load_config()["identity_pool_id"] == "eu-west-1:cccc"
    assert B.config_source() == "env+file"


def test_load_config_rejects_malformed(unconfigured, monkeypatch):
    monkeypatch.setenv(B.ENV_ENDPOINT, "http://plain.example/graphql")
    monkeypatch.setenv(B.ENV_POOL, "us-east-1:0000")
    with pytest.raises(UserFixableError, match="https://"):
        B.load_config()
    monkeypatch.setenv(B.ENV_ENDPOINT, FAKE_CFG["endpoint"])
    monkeypatch.setenv(B.ENV_POOL, "no-region-prefix")
    with pytest.raises(UserFixableError, match="region"):
        B.load_config()
    st = B.config_status()
    assert st["configured"] is False and st["error"] and "no-region-prefix" not in st["error"]


# ---------------------------------------------------------------- the command

def test_from_bookmark_unconfigured_exits_4(run_json, unconfigured, no_network, tmp_path):
    code, payload = run_json("roi", "from-bookmark", "abc123", "-o", str(tmp_path / "out" / "bm"))
    assert code == 4
    assert "cartoscope-roi-geojson" in payload["message"] and B.ENV_ENDPOINT in payload["message"]
    assert not (tmp_path / "out").exists()


def test_from_bookmark_writes_outputs(run_json, configured, no_network, monkeypatch, tmp_path):
    seen = {}

    def fake_get(bid, config=None, creds=None):
        seen["bid"], seen["config"] = bid, config
        return _book()

    monkeypatch.setattr(B, "get_bookmark", fake_get)
    out = tmp_path / "res" / "bm"
    code, payload = run_json("roi", "from-bookmark", "https://main.cartoscope.app/dataset?bookmark=bm-1",
                             "-o", str(out))
    assert code == 0, payload
    p = payload["result"]
    assert seen["bid"] == "bm-1" and seen["config"]["endpoint"] == FAKE_CFG["endpoint"]
    assert p["dataset"] == "s3://cartostore/data/demo/sample-a"
    assert p["catalog"] == "s3://cartostore/data/demo/sample-a/catalog.yaml"
    assert p["catalog_id"] == "cat-xyz" and p["host"] == "main.cartoscope.app" and p["n_rois"] == 2
    # the FeatureCollection: geometry exactly as stored
    fc = json.loads((tmp_path / "res" / "bm.rois.geojson").read_text())
    assert [f["properties"]["title"] for f in fc["features"]] == ["ROI311", "ROI312"]
    assert fc["features"][0]["geometry"] == json.loads(_roi_asset("ROI311")["options"])["geometry"]["geometry"]
    # per-ROI CartoScope wrappers, readable by cartoagent and carrying the Bookmark's catalogId
    w = json.loads((tmp_path / "res" / "bm.ROI312.geojson").read_text())
    assert w["catalogId"] == "cat-xyz" and w["title"] == "ROI312" and w["color"] == "#ff0000"
    assert w["zoomLevel"] == 17 and w["geometry"]["properties"]["bookmark"] == "bm-1"
    r = roimod.load_roi(tmp_path / "res" / "bm.ROI311.geojson")
    assert r.name == "ROI311" and r.area == pytest.approx(100.0)
    # sanitised record
    text = (tmp_path / "res" / "bm.bookmark.json").read_text()
    rec = json.loads(text)
    assert not set(B.OWNER_FIELDS) & set(rec)
    assert "someone@example.org" not in text and "auth-123" not in text and "Some Person" not in text
    assert rec["id"] == "bm-1" and len(rec["assets"]) == 4
    # colours of the saved view
    tsv = (tmp_path / "res" / "bm.t12-f48.colors.tsv").read_text().splitlines()
    assert tsv[0].split("\t") == ["layer", "K", "name", "hex", "alias"]
    assert tsv[1].split("\t") == ["t12-f48", "0", "0", "#ff0000", "Podocyte"]
    from cartoagent import colors
    t = colors.read_layer_colors(tmp_path / "res" / "bm.t12-f48.colors.tsv", layer="t12-f48")
    assert list(t["hex"]) == ["#ff0000", "#0080ff", "#010203"]
    # provenance: the configuration source, never the endpoint or pool id
    prov_text = (tmp_path / "res" / "bm.rois.provenance.json").read_text()
    prov = json.loads(prov_text)
    assert prov["inputs"]["bookmark"] == "bm-1" and prov["inputs"]["dataset"] == p["dataset"]
    assert len(prov["inputs"]["bookmark_json_sha256"]) == 64
    assert "example.appsync-api" not in prov_text and "0000-1111" not in prov_text
    assert "someone@example.org" not in json.dumps(payload)


def test_from_bookmark_titles_and_prefix(run_json, configured, no_network, monkeypatch, tmp_path):
    monkeypatch.setattr(B, "get_bookmark", lambda bid, config=None, creds=None: _book())
    code, p = run_json("roi", "from-bookmark", "bm-1", "--titles", "ROI312", "-o", str(tmp_path / "a"))
    assert code == 0 and [r["title"] for r in p["result"]["rois"]] == ["ROI312"]
    assert not (tmp_path / "a.ROI311.geojson").exists()
    code, p = run_json("roi", "from-bookmark", "bm-1", "--title-prefix", "ROI31", "-o", str(tmp_path / "b"))
    assert code == 0 and p["result"]["n_rois"] == 2
    code, p = run_json("roi", "from-bookmark", "bm-1", "--titles", "ROI311,nope", "-o", str(tmp_path / "c"))
    assert code == 4 and "nope" in p["message"]
    code, p = run_json("roi", "from-bookmark", "bm-1", "--title-prefix", "zzz", "-o", str(tmp_path / "d"))
    assert code == 4
    assert not list(tmp_path.glob("c.*")) and not list(tmp_path.glob("d.*"))


def test_from_bookmark_duplicates_one_file_per_title(run_json, configured, no_network, monkeypatch, tmp_path):
    book = _book([_roi_asset("A"), _roi_asset("A", dx=20), dict(_roi_asset("x", dx=40), title=None)])
    monkeypatch.setattr(B, "get_bookmark", lambda bid, config=None, creds=None: book)
    code, payload = run_json("roi", "from-bookmark", "bm-1", "-o", str(tmp_path / "o"))
    assert code == 0
    p = payload["result"]
    assert [(r["title"], r["parts"]) for r in p["rois"]] == [("A", 2), ("ROI_untitled_2", 1)]
    assert any("duplicate" in w for w in p["warnings"]) and any("without a title" in w for w in p["warnings"])
    assert len(json.loads((tmp_path / "o.rois.geojson").read_text())["features"]) == 3


def test_from_bookmark_lost_geometry_exits_5_and_writes_nothing(run_json, configured, no_network, monkeypatch,
                                                               tmp_path):
    partial = _book([_roi_asset("good"), {"title": "bad", "assetType": "roi", "options": "{}"}])
    monkeypatch.setattr(B, "get_bookmark", lambda bid, config=None, creds=None: partial)
    out = tmp_path / "res" / "bm"
    code, p = run_json("roi", "from-bookmark", "bm-1", "-o", str(out))
    assert code == 5 and "1/2" in p["message"] and "bad" in p["message"]
    assert not (tmp_path / "res").exists()


def test_from_bookmark_without_rois_exits_4(run_json, configured, no_network, monkeypatch, tmp_path):
    monkeypatch.setattr(B, "get_bookmark", lambda bid, config=None, creds=None: _book([_factor_asset()]))
    code, p = run_json("roi", "from-bookmark", "bm-1", "-o", str(tmp_path / "x"))
    assert code == 4 and "no ROIs" in p["message"]
    assert not list(tmp_path.glob("x.*"))


def test_from_bookmark_bad_reference_exits_4(run_json, configured, no_network, tmp_path):
    code, p = run_json("roi", "from-bookmark", "https://main.cartoscope.app/dataset?uri=s3/b/k",
                       "-o", str(tmp_path / "x"))
    assert code == 4 and "bookmark=" in p["message"]


# ---------------------------------------------------------------- doctor

def test_doctor_reports_bookmark_read_without_network(run_json, unconfigured, no_network, monkeypatch, capsys):
    code, payload = run_json("doctor", "--offline")
    assert code == 0
    p = payload["result"]
    assert p["bookmark_read"]["configured"] is False
    assert set(p["bookmark_read"]["missing"]) == {"endpoint", "identity_pool_id"}
    monkeypatch.setenv(B.ENV_ENDPOINT, FAKE_CFG["endpoint"])
    monkeypatch.setenv(B.ENV_POOL, FAKE_CFG["identity_pool_id"])
    code, payload = run_json("doctor", "--offline")
    p = payload["result"]
    assert code == 0 and p["bookmark_read"]["configured"] is True
    assert p["bookmark_read"]["source"] == {"endpoint": "env", "identity_pool_id": "env"}
    assert FAKE_CFG["endpoint"] not in json.dumps(p)


def test_doctor_text_line(unconfigured, no_network, capsys):
    from cartoagent import cli
    with pytest.raises(SystemExit):
        cli.main(["doctor", "--offline"])
    assert "CartoScope bookmark read: not configured" in capsys.readouterr().out


# ---------------------------------------------------------------- no tenant identifiers in the repository

def test_no_tenant_identifiers_in_repository():
    """No AppSync API id or Cognito identity pool id may ship: they live in the user's environment only."""
    api = re.compile(r"[a-z0-9]{20,}\.appsync-api\.")
    pool = re.compile(r"\b[a-z]{2}-[a-z]+-\d:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")
    hits = []
    for top in ("cartoagent", "tests", "docs", "skills", "runbooks"):
        for f in (REPO / top).rglob("*"):
            if not f.is_file() or f.suffix not in {".py", ".md", ".json", ".yaml", ".yml", ".tsv", ".txt", ".js"}:
                continue
            try:
                text = f.read_text(errors="ignore")
            except OSError:
                continue
            if api.search(text) or pool.search(text):
                hits.append(str(f.relative_to(REPO)))
    assert not hits, f"tenant identifiers found in: {hits}"


# ---------------------------------------------------------------- live read (opt-in)

@pytest.mark.network
@pytest.mark.appsync
@pytest.mark.skipif(not (os.environ.get(B.ENV_ENDPOINT) and os.environ.get(B.ENV_POOL)
                         and os.environ.get("CARTOAGENT_TEST_BOOKMARK")),
                    reason=f"live read: set {B.ENV_ENDPOINT}, {B.ENV_POOL} and CARTOAGENT_TEST_BOOKMARK")
def test_live_bookmark_read():
    bid, _ = B.parse_bookmark_ref(os.environ["CARTOAGENT_TEST_BOOKMARK"])
    book = B.get_bookmark(bid)
    fc, rep = B.convert_rois(book)
    assert book.get("id") == bid
    assert rep["lost"] == 0 and rep["kept"] == rep["roi_assets"]
    for f in fc["features"]:
        assert f["properties"]["title"] and f["geometry"]["type"] in ("Polygon", "MultiPolygon")
