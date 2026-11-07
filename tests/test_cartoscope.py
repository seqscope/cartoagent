"""`cartoagent cartoscope url|stage|script|serve` and cartoagent.cartoscope, offline.

A synthetic single-sample Catalog is served for https://toy-bucket.s3.amazonaws.com/<key> by a patched urlopen
(as in test_dataset_links.py), so the Dataset has an s3:// Catalog and a CartoScope launch URL. The browser modules
come from a temporary package-data folder. No browser, no network, no CartoScope.
"""

import http.client
import json
import shutil
import subprocess
import threading
import urllib.parse
from pathlib import Path

import pytest

from cartoagent import cartoscope as C, dataset as D, roi as R
from cartoagent.dataset import open_dataset
from cartoagent.errors import UserFixableError

from helpers.cartoscope import BUCKET, HOST, S3_CATALOG, bucket  # noqa: F401  (fixture)
from helpers.cartoscope import script_cfg as _cfg

TEMPLATES = Path(C.__file__).parent / "js" / "playwright"


@pytest.fixture
def jsdir(tmp_path, monkeypatch):
    """A temporary package-data folder of browser modules."""
    d = tmp_path / "pkgjs"
    d.mkdir()
    (d / "fiber.js").write_text("window._cartoFiber = {};\n")
    (d / "roi_io.js").write_text("window._cartoRoiIo = {};\n")
    monkeypatch.setattr(C, "JS_DIR", d)
    return d


def _rois(tmp_path, names=("A", "B"), stem="rois"):
    feats = [{"type": "Feature", "properties": {"title": n, "color": "#112233", "cell": f"c{i}"},
              "geometry": {"type": "Polygon",
                           "coordinates": [[[10 + 20 * i, 10], [25 + 20 * i, 10], [25 + 20 * i, 30], [10 + 20 * i, 10]]]}}
             for i, n in enumerate(names)]
    p = tmp_path / f"{stem}.geojson"
    p.write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    return p


# ---------------------------------------------------------------- url

def test_url_for_an_s3_catalog(bucket, run_json):
    code, out = run_json("cartoscope", "url", "-d", S3_CATALOG)
    assert code == 0, out
    enc = urllib.parse.quote(f"s3/{BUCKET}/data/single", safe="")
    assert out["result"]["url"] == f"https://main.cartoscope.app/dataset?uri={enc}"
    code, out = run_json("cartoscope", "url", "-d", S3_CATALOG, "--host", "test.cartoscope.app",
                         "--bookmark", "https://test.cartoscope.app/dataset?bookmark=ab-12")
    assert code == 0, out
    assert out["result"]["url"].startswith("https://test.cartoscope.app/dataset?uri=")
    assert out["result"]["bookmark_url"] == "https://test.cartoscope.app/dataset?bookmark=ab-12"
    # the launch URL opens the same Catalog again
    assert D.parse_cartoscope_link(out["result"]["url"])["url"] == f"s3://{BUCKET}/data/single"


def test_url_local_catalog_exits_4(bucket, run_json):
    code, out = run_json("cartoscope", "url", "-d", str(bucket["single"]))
    assert code == 4 and "local" in out["message"]


def test_bookmark_id_and_host():
    assert C.bookmark_id("abc-1") == "abc-1"
    with pytest.raises(UserFixableError):
        C.bookmark_id("https://main.cartoscope.app/dataset?uri=x")
    assert C.normalize_host("main.cartoscope.app/") == "https://main.cartoscope.app"


# ---------------------------------------------------------------- stage

def test_stage_writes_one_object_per_file(bucket, jsdir, tmp_path, run_json):
    rois = _rois(tmp_path)
    out = tmp_path / "stage"
    code, res = run_json("cartoscope", "stage", "-d", S3_CATALOG, "-r", str(rois), "--group", "pv01",
                         "--zoom", "17", "-o", str(out))
    assert code == 0, res
    files = sorted((out / "per_roi").glob("*.geojson"))
    assert [f.name for f in files] == ["00_pv01_A.geojson", "01_pv01_B.geojson"]
    for f, title in zip(files, ("pv01/A", "pv01/B")):
        doc = json.loads(f.read_text())
        assert isinstance(doc, dict)                       # one object, never an array
        assert doc["catalogId"] == "toy-single" and doc["zoomLevel"] == 17 and doc["title"] == title
        assert doc["color"] == "#112233"
        for poly in doc["geometry"]["geometry"]["coordinates"]:
            ring = poly[0]
            assert ring[0] == ring[-1] and len(ring) >= 4  # closed rings
        assert R.load_roi(f).name == title                 # cartoagent reads it back
    man = json.loads((out / "manifest.json").read_text())
    assert [r["title"] for r in man["rois"]] == ["pv01/A", "pv01/B"]
    import hashlib
    for r in man["rois"]:
        b = (out / r["file"]).read_bytes()
        assert r["sha256"] == hashlib.sha256(b).hexdigest() and r["bytes"] == len(b)
    assert man["catalog_id"] == "toy-single" and man["group"] == "pv01" and man["launch_url"].startswith("https://")
    stage_js = (out / "stage_rois.js").read_text()
    assert stage_js.startswith("window._roiUploadData = [") and stage_js.rstrip().endswith("];")
    assert len(json.loads(stage_js.split("=", 1)[1].rstrip().rstrip(";"))) == 2
    assert sorted(p.name for p in (out / "js").glob("*.js")) == ["fiber.js", "roi_io.js"]
    assert (out / "stage.provenance.json").is_file()


def test_stage_zoom_from_catalog_default(bucket, jsdir, tmp_path):
    ds = open_dataset(S3_CATALOG)
    res = C.stage_rois(ds, [_rois(tmp_path)], tmp_path / "s", color="ff0000")
    doc = json.loads(Path(res["files"][0]).read_text())
    assert doc["zoomLevel"] == R.DEFAULT_ZOOM and doc["color"] == "#FF0000" and doc["title"] == "A"


def test_stage_duplicate_titles_exit_4(bucket, jsdir, tmp_path, run_json):
    a, b = _rois(tmp_path, ("A", "B"), "one"), _rois(tmp_path, ("B", "C"), "two")
    code, out = run_json("cartoscope", "stage", "-d", S3_CATALOG, "-r", str(a), "-r", str(b),
                         "-o", str(tmp_path / "s"))
    assert code == 4 and "duplicate" in out["message"] and "B" in out["result"]["duplicates"]
    assert not (tmp_path / "s" / "manifest.json").exists()


def test_stage_large_file_warns(bucket, jsdir, tmp_path, monkeypatch, run_json):
    monkeypatch.setattr(C, "BOOKMARK_ITEM_KB", 0.1)
    code, out = run_json("cartoscope", "stage", "-d", S3_CATALOG, "-r", str(_rois(tmp_path)),
                         "-o", str(tmp_path / "s"))
    assert code == 0 and out["result"]["over_limit"] == ["A", "B"]
    assert any("KB" in w for w in out["warnings"])


def test_stage_playwright_copy_and_runbook_default(bucket, jsdir, tmp_path, monkeypatch, checkout, run_json):
    monkeypatch.chdir(tmp_path)
    rb = checkout.parent / "ws" / "personal" / "toy-review"
    rb.mkdir(parents=True)
    (rb / "runbook.yaml").write_text("name: toy-review\n")
    code, out = run_json("cartoscope", "stage", "-d", S3_CATALOG, "-r", str(_rois(tmp_path)),
                         "--runbook", "toy-review", "--playwright", "rev1")
    assert code == 0, out
    assert Path(out["result"]["dir"]) == rb / "cache" / "cartoscope" / "rev1"
    pw = tmp_path / ".playwright-mcp" / "rev1"
    assert Path(out["result"]["playwright_dir"]).resolve() == pw.resolve()
    assert (pw / "manifest.json").is_file() and (pw / "js" / "fiber.js").is_file()
    assert len(list((pw / "per_roi").glob("*.geojson"))) == 2


def test_stage_needs_an_output(bucket, jsdir, tmp_path, run_json):
    code, out = run_json("cartoscope", "stage", "-d", S3_CATALOG, "-r", str(_rois(tmp_path)))
    assert code == 4


# ---------------------------------------------------------------- scripts

def _staged(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    ds = open_dataset(S3_CATALOG)
    C.stage_rois(ds, [_rois(tmp_path)], tmp_path / ".playwright-mcp" / "rev", group="g1")
    return Path(".playwright-mcp") / "rev"


def _node_check(path):
    node = shutil.which("node")
    if node is None:
        return
    r = subprocess.run([node, "--check", str(path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_review_session_render(bucket, jsdir, tmp_path, monkeypatch, run_json):
    stage = _staged(tmp_path, monkeypatch)
    out = stage / "session.js"
    code, res = run_json("cartoscope", "script", "review-session", "-d", S3_CATALOG, "--rois", str(stage),
                         "--layers-under", "bg:dapi",
                         "--layers-under", "factor:t12-f3,mode=RAW_PIXEL,subset=0+2,hide",
                         "--layers-under", "factor:seg,mode=CELLS,radius=0.6",
                         "--genes-over", "Podo=NPHS1:#007fff", "--genes-over", "UMOD",
                         "--first-roi", "B", "-o", str(out))
    assert code == 0, res
    text = out.read_text()
    cfg = _cfg(text)
    assert cfg["catalogId"] == "toy-single" and cfg["firstRoi"] == "g1/B" and cfg["zoom"] == 20
    assert cfg["launchUrl"].startswith("https://main.cartoscope.app/dataset?uri=")
    assert cfg["fiberJs"] == ".playwright-mcp/rev/js/fiber.js" and cfg["roiDir"] == ".playwright-mcp/rev/per_roi"
    assert cfg["roiFiles"] == ["00_g1_A.geojson", "01_g1_B.geojson"]
    under = cfg["layersUnderRois"]
    assert under[0]["kind"] == "bg" and under[0]["match"]["contains"] == "dapi"
    assert under[1]["mode"] == "RAW_PIXEL" and under[1]["factorSubset"] == [0, 2] and under[1]["hide"] is True
    assert under[1]["match"]["id"] == "t12-f3"
    assert under[2]["radius"] == 0.6 and under[2]["mode"] == "CELLS"
    over = cfg["layersOverRois"]
    assert over[0] == {"kind": "gene", "genes": ["NPHS1"], "group": "Podo", "color": "#007FFF", "radius": 0.6}
    assert over[1]["group"] == "UMOD" and "color" not in over[1]
    # nothing machine- or dataset-specific in the script beyond CFG; it never saves a bookmark
    assert str(Path.home()) not in text and "/Users/" not in text and str(tmp_path) not in text
    assert "Save and share" not in text and "Create" not in text
    assert "return { ready: true" in text
    _node_check(out)


def test_review_session_checks_layers(bucket, jsdir, tmp_path, monkeypatch, run_json):
    stage = _staged(tmp_path, monkeypatch)
    base = ("cartoscope", "script", "review-session", "-d", S3_CATALOG, "--rois", str(stage), "--first-roi", "A",
            "-o", str(stage / "s.js"))
    for bad in (["--layers-under", "factor:t99-f9"], ["--layers-under", "bg:hne"],
                ["--layers-under", "factor:t12-f3,mode=PIXELS"], ["--layers-under", "factor:t12-f3,subset=1"],
                ["--layers-under", "factor:t12-f3,mode=RAW_PIXEL,subset=7"], ["--genes-over", "X=NOPE1"],
                ["--layers-under", "gene:NPHS1"]):
        code, out = run_json(*base, *bad)
        assert code == 4, (bad, out)
    code, out = run_json(*base[:-4], "--first-roi", "Z", "-o", str(stage / "s.js"))
    assert code == 4 and "first-roi" in out["message"]


def test_review_session_local_catalog_exits_4(bucket, jsdir, tmp_path, monkeypatch, run_json):
    stage = _staged(tmp_path, monkeypatch)
    # same catalogId, but a local Catalog has no launch URL
    code, out = run_json("cartoscope", "script", "review-session", "-d", str(bucket["single"]), "--rois", str(stage),
                         "--first-roi", "A", "-o", str(stage / "s.js"))
    assert code == 4


def test_label_option_takes_the_rest():
    L = C.parse_layer("factor:t18-f192,mode=CELLS,label=t18-f192: FICTURE, 192 factors")
    assert L["match"]["exact"] == "t18-f192: FICTURE, 192 factors" and L["mode"] == "CELLS"


def test_save_bookmark_render(tmp_path, jsdir, bucket, monkeypatch, run_json):
    stage = _staged(tmp_path, monkeypatch)
    out = tmp_path / "save.js"
    code, res = run_json("cartoscope", "script", "save-bookmark", "--title", "review 1",
                         "--description", "two ROIs", "--rois", str(stage), "-o", str(out))
    assert code == 0, res
    text = out.read_text()
    cfg = _cfg(text)
    assert cfg == {"title": "review 1", "description": "two ROIs", "visibility": "Unlisted",
                   "fiberJs": ".playwright-mcp/rev/js/fiber.js"}
    assert "Save is disabled" in text and "isDisabled" in text   # refuses a guest session
    assert "restoreOk" in text and str(Path.home()) not in text
    _node_check(out)
    code, res = run_json("cartoscope", "script", "save-bookmark", "--title", "t", "--description", "d",
                         "--public", "-o", str(tmp_path / "pub.js"))
    assert code == 4 and "Unlisted" in res["message"] and not (tmp_path / "pub.js").exists()


def test_save_bookmark_snapshot_survives_no_shape_array():
    """findShapeArray() throws while ROIs are not (yet) on the page: the snapshot counts 0 instead of failing, so
    the restore wait loop runs and a session without ROIs can be saved."""
    text = (TEMPLATES / "save_bookmark.js").read_text()
    start = text.index("const snapshot = (p) =>")
    snippet = text[start:text.index("\n  });\n", start) + len("\n  });\n")]
    assert "try { roiN = window._cartoFiber.findShapeArray().length; } catch" in snippet
    node = shutil.which("node")
    if node is None:
        return
    js = ("const window = {_cartoFiber: {findMapDraw: () => ({map: {getStyle: () => ({layers: ["
          "{id: 'l-gene-Abc-0123456789abcdef0123456789', paint: {'circle-color': '#ff0000'}},"
          "{id: 'l-factor-m1-0123456789abcdef0123456789', layout: {visibility: 'none'}, paint: {}}]})}}),"
          "findShapeArray: () => { throw new Error('no shape array found'); }}};\n" + snippet +
          "snapshot({evaluate: async (f) => f()}).then(r => console.log(JSON.stringify(r)));\n")
    r = subprocess.run([node, "-e", js], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == {"roiN": 0, "genePaint": ["Abc:#FF0000"],
                                    "factorLayers": [{"id": "l-factor-m1", "vis": "none"}]}


def test_playwright_copy_refuses_nested_folders(tmp_path):
    outer = tmp_path / C.PLAYWRIGHT_ROOT / "rev1"
    inner = outer / "sub"
    inner.mkdir(parents=True)
    (outer / "manifest.json").write_text("{}")
    (inner / "manifest.json").write_text("{}")
    with pytest.raises(UserFixableError, match="inside one another"):
        C.copy_to_playwright(inner, "rev1", root=tmp_path)
    assert (inner / "manifest.json").is_file()
    with pytest.raises(UserFixableError, match="inside one another"):
        C.copy_to_playwright(tmp_path / C.PLAYWRIGHT_ROOT, "rev1", root=tmp_path)
    assert (outer / "manifest.json").is_file()


@pytest.mark.parametrize("cmd", [("url",), ("stage",), ("script", "review-session")])
def test_names_options_hidden(cmd, capsys):
    from cartoagent import cli
    with pytest.raises(SystemExit):
        cli.main(["cartoscope", *cmd, "--help"])
    out = capsys.readouterr().out
    assert "--dataset" in out and "--names" not in out and "--draft-names" not in out


def test_templates_are_generic():
    for name in ("review_session.js", "save_bookmark.js", "alias_upload.js"):
        text = (TEMPLATES / name).read_text()
        assert text.count(C.CFG_TOKEN) == 1
        for bad in ("/Users/", "/home/", "s3%2F", "s3/", "cartostore", "xenium", "pv0904", "t18-f192", "Col10a1",
                    "test.cartoscope.app", "main.cartoscope.app"):
            assert bad.lower() not in text.lower(), (name, bad)
        _node_check(TEMPLATES / name)


# ---------------------------------------------------------------- serve

@pytest.fixture
def server(tmp_path):
    d = tmp_path / "served"
    d.mkdir()
    (d / "a.json").write_text('{"ok": 1}')
    (tmp_path / "secret.txt").write_text("no")
    srv = C.make_server(d, 0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield srv
    srv.shutdown()
    srv.server_close()


def _get(srv, path, method="GET"):
    conn = http.client.HTTPConnection(*srv.server_address[:2], timeout=5)
    conn.putrequest(method, path, skip_accept_encoding=True)
    conn.endheaders()
    r = conn.getresponse()
    body = r.read()
    conn.close()
    return r, body


def test_serve_loopback_headers(server):
    assert server.server_address[0] == "127.0.0.1"
    r, body = _get(server, "/a.json")
    assert r.status == 200 and json.loads(body) == {"ok": 1}
    assert r.getheader("Access-Control-Allow-Origin") == "*"
    assert r.getheader("Access-Control-Allow-Private-Network") == "true"
    r, _ = _get(server, "/a.json", "OPTIONS")
    assert r.status == 204 and r.getheader("Access-Control-Allow-Private-Network") == "true"


def test_serve_refuses_traversal(server):
    for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/..%2fsecret.txt", "/"):
        r, body = _get(server, path)
        assert r.status == 403, (path, r.status)
        assert b"no" != body
