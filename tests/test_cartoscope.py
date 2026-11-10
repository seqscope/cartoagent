"""`cartoagent cartoscope url|stage|script|serve` and cartoagent.cartoscope, offline.

A synthetic single-sample Catalog is served for https://toy-bucket.s3.amazonaws.com/<key> by a patched urlopen
(as in test_dataset_links.py), so the Dataset has an s3:// Catalog and a CartoScope launch URL. The browser modules
come from a temporary package-data folder. No browser, no network, no CartoScope.

Local Datasets (ADR 0010) use the synthetic Run directory tests/data/run (helpers/run.py) with its public copy seeded
into the download cache (offline): local-run with and without a verified public copy, local-catalog, local-fic and
remote; local-only layers refused in a public copy session; the alias-upload catalogId check with a stubbed bookmark
read.
"""

import http.client
import json
import shutil
import subprocess
import threading
import urllib.parse
from pathlib import Path

import pytest
import yaml

from cartoagent import cartoscope as C, dataset as D, roi as R
from cartoagent.dataset import open_dataset
from cartoagent.errors import UserFixableError

from helpers import run as RUN
from helpers.cartoscope import BUCKET, HOST, S3_CATALOG, bucket  # noqa: F401  (fixture)
from helpers.cartoscope import script_cfg as _cfg
from helpers.catalogs import make_single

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


def test_url_local_catalog_with_public_copy_by_index(bucket, run_json):
    """A local copy of a deployed Catalog (same id in the CartoStore index, same models and bbox) launches its
    public copy, with a warning that the browser shows the public copy."""
    code, out = run_json("cartoscope", "url", "-d", str(bucket["single"]))
    assert code == 0, out
    r = out["result"]
    enc = urllib.parse.quote(f"s3/{BUCKET}/data/single", safe="")
    assert r["url"] == f"https://main.cartoscope.app/dataset?uri={enc}"
    assert r["access_mode"] == "local-catalog" and r["launch_from"] == "public_copy" and r["catalog_id"] == "toy-single"
    assert r["public_copy"]["matched_by"] == "index-id" and r["public_copy"]["id"] == "toy-single"
    assert any("public copy toy-single" in w and "files on this machine" in w
               and "found through the CartoStore index" in w for w in out["warnings"])


def test_url_local_catalog_exits_4(bucket, tmp_path, run_json):
    other = make_single(tmp_path / "other", id_="toy-other")   # not in the index, no metainfo source
    code, out = run_json("cartoscope", "url", "-d", str(other))
    assert code == 4, out
    msg = out["message"]
    assert "local-catalog" in msg and "no public copy" in msg and "without a browser" in msg
    assert "cartoagent composition" in msg and "public:" in msg and "cartoscope stage" in msg
    assert out["result"]["access_mode"] == "local-catalog" and out["result"]["headless"]


def test_url_bookmark_needs_no_launch_url(bucket, tmp_path, run_json):
    other = make_single(tmp_path / "other", id_="toy-other")
    code, out = run_json("cartoscope", "url", "-d", str(other), "--bookmark", "ab-12")
    assert code == 0, out
    r = out["result"]
    assert r["bookmark_url"] == "https://main.cartoscope.app/dataset?bookmark=ab-12"
    assert r["url"] is None and r["launch_from"] is None and "no public copy" in r["no_browser"]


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
    # a local Catalog with no verified public copy has no launch URL
    other = make_single(tmp_path / "other", id_="toy-other")
    code, out = run_json("cartoscope", "script", "review-session", "-d", str(other), "--rois", str(stage),
                         "--first-roi", "A", "-o", str(stage / "s.js"))
    assert code == 4 and "without a browser" in out["message"]
    assert not (stage / "s.js").exists()


def test_review_session_local_copy_uses_public_copy(bucket, jsdir, tmp_path, monkeypatch, run_json):
    stage = _staged(tmp_path, monkeypatch)   # staged from the s3:// Catalog: catalogId toy-single
    code, out = run_json("cartoscope", "script", "review-session", "-d", str(bucket["single"]), "--rois", str(stage),
                         "--layers-under", "bg:dapi", "--layers-under", "factor:t12-f3",
                         "--first-roi", "A", "-o", str(stage / "s.js"))
    assert code == 0, out
    r = out["result"]
    assert r["launch_from"] == "public_copy" and r["access_mode"] == "local-catalog"
    assert r["cfg"]["launchUrl"].endswith(urllib.parse.quote(f"s3/{BUCKET}/data/single", safe=""))
    prov = json.loads((stage / "s.js.provenance.json").read_text())
    assert prov["inputs"]["dataset"]["input_kind"] == "local-catalog"
    assert prov["inputs"]["dataset"]["public_copy"]["id"] == "toy-single"


# ---------------------------------------------------------------- local Run directories (ADR 0010)

@pytest.fixture
def runenv(tmp_path, monkeypatch, jsdir):
    """Offline, an isolated cache, an empty CartoStore index, not in Lambda, and a copy of tests/data/run."""
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    (tmp_path / "noindex").mkdir()
    monkeypatch.setenv("CARTOAGENT_INDEX_URL", str(tmp_path / "noindex"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_LAMBDA", "AWS_LAMBDA_FUNCTION_NAME", "AWS_LAMBDA_RUNTIME_API",
              "CARTOAGENT_S3_REGION", "CARTOAGENT_APPSYNC_ENDPOINT", "CARTOAGENT_COGNITO_IDENTITY_POOL"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.chdir(tmp_path)
    D._read_metainfo.cache_clear()   # the public copy's metainfo is keyed by its (shared) s3:// folder
    yield RUN.copy_run(tmp_path)
    D._read_metainfo.cache_clear()


PUBLIC_COPY_URI = urllib.parse.quote("s3/toybucket/toy-collection/toy-run", safe="")


def test_run_dir_public_copy_launch_url(runenv, run_json):
    RUN.seed_public_copy(runenv.parent / "cache", runenv)
    code, out = run_json("cartoscope", "url", "-d", str(runenv))
    assert code == 0, out
    r = out["result"]
    assert r["url"] == f"https://main.cartoscope.app/dataset?uri={PUBLIC_COPY_URI}"
    assert r["access_mode"] == "local-run" and r["launch_from"] == "public_copy" and r["catalog_id"] == "toy-run"
    t = r["public_copy"]
    assert t["matched_by"] == "metainfo" and t["checks"]["sha256"]["ok"] and "cartoscope_uri" not in t
    assert any("public copy toy-run" in w for w in out["warnings"])


def _mt(rows, cols=("0", "1", "2")):
    """A model table (genes x factors) as model_value_checks takes it."""
    import pandas as pd
    return pd.DataFrame([r[1:] for r in rows], index=[r[0] for r in rows], columns=list(cols), dtype=float)


def test_model_value_checks_synthetic():
    """Same genes (any order), same number of factors, values within the file-rounding tolerance: ok; a gene, a
    factor or a value off: refused, naming the model and the difference; a missing table: not compared."""
    base = _mt([("NPHS1", 5.0, 1.0, 0.0), ("UMOD", 0.0, 9.123, 1.0)])
    ok, probs = D.model_value_checks({"m": base}, {"m": _mt([("UMOD", 0.0, 9.1234, 1.0), ("NPHS1", 5.0, 1.0, 0.0)])})
    assert ok["ok"] is True and not probs and ok["models"]["m"]["n_differ"] == 0
    assert ok["models"]["m"]["max_abs_diff"] == pytest.approx(4e-4) and ok["atol"] == D.PUBLIC_COPY_MODEL_ATOL
    big = _mt([("NPHS1", 123456.789, 1.0, 0.0), ("UMOD", 0.0, 9.0, 1.0)])
    ok, _ = D.model_value_checks({"m": big}, {"m": _mt([("NPHS1", 123456.8, 1.0, 0.0), ("UMOD", 0.0, 9.0, 1.0)])})
    assert ok["ok"] is True                           # float32 printing of a large value: within the relative part
    res, probs = D.model_value_checks({"m": base}, {"m": _mt([("NPHS1", 5.0, 1.0, 0.0), ("UMOD", 0.0, 9.2, 1.0)])})
    assert res["ok"] is False and res["models"]["m"]["worst"] == {"gene": "UMOD", "factor": "1", "local": 9.123,
                                                                   "public_copy": 9.2}
    assert probs == ["model m: 1 of 6 values differ by more than 0.001 + 1e-06 x value (largest: gene UMOD, factor "
                     "1: 9.123 here, 9.2 in the public copy)"]
    res, probs = D.model_value_checks({"m": base}, {"m": _mt([("NPHS1", 5.0, 1.0, 0.0), ("PODXL", 0.0, 9.1, 1.0)])})
    assert res["ok"] is False and "1 gene(s) only in the local table (UMOD)" in probs[0]
    assert "1 gene(s) only in the public copy (PODXL)" in probs[0]
    res, probs = D.model_value_checks({"m": base}, {"m": _mt([("NPHS1", 5.0, 1.0), ("UMOD", 0.0, 9.1)], ("0", "1"))})
    assert res["ok"] is False and probs == ["model m: 3 factors in the local table, 2 in the public copy"]
    res, probs = D.model_value_checks({"m": base, "n": None}, {"m": base, "n": base})
    assert res["ok"] is True and res["models"]["n"] == {"ok": None, "reason": "no model table in the local data"}
    res, _ = D.model_value_checks({"n": base}, {"n": None})
    assert res["ok"] is None


def test_run_dir_public_copy_model_mismatch_exits_4(runenv, run_json, tmp_path):
    """A public copy whose model table differs from the local FICTURE2 one is refused for the browser (exit 4,
    naming the model and the difference); the check runs only when the browser is asked for."""
    RUN.seed_public_copy(runenv.parent / "cache", runenv,
                  tables={"t12-f3-model.tsv": "gene\t0\t1\t2\nNPHS1\t5\t1\t0\nUMOD\t0\t9.5\t1\n"})
    ds = open_dataset(str(runenv))
    assert ds.public_copy() is not None and "model_values" not in ds.access["public_copy"]["checks"]   # info's lookup
    code, out = run_json("cartoscope", "url", "-d", str(runenv))
    assert code == 4, out
    assert "model t12-f3: 1 of 6 values differ" in out["message"] and "gene UMOD, factor 1: 9 here, 9.5" in \
        out["message"]
    mv = out["result"]["model_values"]
    assert mv["ok"] is False and mv["models"]["t12-f3"]["local_table"] == "fic" and mv["models"]["seg"]["ok"]
    # stage still writes the ROI set, without a Launch URL, and records why
    code, out = run_json("cartoscope", "stage", "-d", str(runenv), "-r", str(_rois(tmp_path)), "-o",
                         str(tmp_path / "st"))
    assert code == 0, out
    man = json.loads((tmp_path / "st" / "manifest.json").read_text())
    assert man["launch_url"] is None and "model tables do not match" in man["no_browser"]


def test_run_dir_public_copy_models_checked_and_recorded(runenv, run_json):
    RUN.seed_public_copy(runenv.parent / "cache", runenv)
    code, out = run_json("cartoscope", "url", "-d", str(runenv))
    assert code == 0, out
    mv = out["result"]["public_copy"]["checks"]["model_values"]
    assert mv["ok"] is True and set(mv["models"]) == {"t12-f3", "seg"} and mv["problems"] == []
    assert all(r["ok"] and r["local_table"] == "fic" and r["n_differ"] == 0 for r in mv["models"].values())


def test_run_dir_public_copy_without_model_tables_exits_4(runenv, run_json):
    RUN.seed_public_copy(runenv.parent / "cache", runenv, tables={"t12-f3-model.tsv": None, "seg-pseudobulk.tsv": None})
    code, out = run_json("cartoscope", "url", "-d", str(runenv))
    assert code == 4 and "no model table could be compared" in out["message"]


def test_run_dir_without_public_copy_exits_4(runenv, run_json):
    code, out = run_json("cartoscope", "url", "-d", str(runenv))   # offline, no index, public copy not cached
    assert code == 4 and "local-run" in out["message"] and "without a browser" in out["message"]
    assert out["result"]["public_copy_problem"]


def test_run_dir_public_copy_check_failure_exits_4(runenv, run_json):
    RUN.seed_public_copy(runenv.parent / "cache", runenv,
                         size={"xmin": "5", "ymin": "0.1", "xmax": "99.6", "ymax": "49.7"})
    code, out = run_json("cartoscope", "url", "-d", str(runenv))
    # the failed check is named, never a silent launch
    assert code == 4 and "outside the public copy" in out["message"]


def test_run_dir_layers_refused_when_local_only(runenv, tmp_path, run_json):
    RUN.seed_public_copy(runenv.parent / "cache", runenv)
    rois = _rois(tmp_path)
    code, out = run_json("cartoscope", "stage", "-d", str(runenv), "-r", str(rois), "--playwright", "rr")
    assert code == 0, out
    stage = Path(".playwright-mcp") / "rr"
    base = ("cartoscope", "script", "review-session", "-d", str(runenv), "--rois", str(stage), "--first-roi", "A",
            "-o", str(stage / "s.js"))
    # t12-f3-res1: a further decode of the FICTURE2 output, a Layer of the local files only
    code, out = run_json(*base, "--layers-under", "factor:t12-f3-res1")
    assert code == 4 and "local only" in out["message"] and "public copy toy-run" in out["message"]
    code, out = run_json(*base, "--layers-under", "factor:t12-f3,mode=RAW_PIXEL,subset=0+2")
    assert code == 0, out
    cfg = _cfg((stage / "s.js").read_text())
    assert cfg["catalogId"] == "toy-run" and cfg["launchUrl"].endswith(PUBLIC_COPY_URI)
    assert cfg["layersUnderRois"][0]["match"]["id"] == "t12-f3"


def test_run_dir_public_copy_lacking_a_model(runenv, tmp_path, monkeypatch):
    """A model the local Catalog has and the public copy lacks is refused (checked against the public copy, not the
    local)."""
    meta = runenv / "cartl" / "samples" / "rep1" / "metainfo.yaml"
    m = yaml.safe_load(meta.read_text())
    m.pop("source")                       # found by index id instead, so the public copy's catalog may differ
    meta.write_text(yaml.safe_dump(m))
    cat = yaml.safe_load((runenv / "cartl" / "samples" / "rep1" / "catalog.yaml").read_text())
    cat["assets"]["factors"] = [f for f in cat["assets"]["factors"] if f["id"] != "seg"]
    RUN.seed_public_copy(tmp_path / "cache", runenv, catalog_text=yaml.safe_dump(cat))
    monkeypatch.setenv("CARTOAGENT_INDEX_URL", str(RUN.write_index(tmp_path / "metadb")))
    ds = open_dataset(str(runenv))
    tgt = C.browser_target(ds)
    assert tgt["launch_from"] == "public_copy" and tgt["public_copy"]["matched_by"] == "index-id"
    assert "seg" in tgt["public_copy"]["checks"]["models"]["local_only"]
    with pytest.raises(UserFixableError, match="local only"):
        C.parse_layer("factor:seg,mode=CELLS", ds, tgt["dataset"])
    assert C.parse_layer("factor:t12-f3", ds, tgt["dataset"])["name"] == "t12-f3"
    with pytest.raises(UserFixableError, match="no model 'nope'"):
        C.parse_layer("factor:nope", ds, tgt["dataset"])


def test_run_dir_stage_records_access(runenv, tmp_path, run_json):
    RUN.seed_public_copy(runenv.parent / "cache", runenv)
    out_dir = tmp_path / "st"
    code, out = run_json("cartoscope", "stage", "-d", str(runenv), "-r", str(_rois(tmp_path)), "-o", str(out_dir))
    assert code == 0, out
    man = json.loads((out_dir / "manifest.json").read_text())
    assert man["access_mode"] == "local-run" and man["launch_from"] == "public_copy" and man["catalog_id"] == "toy-run"
    assert man["catalog"].endswith("cartl/samples/rep1/catalog.yaml") and man["public_copy"]["id"] == "toy-run"
    assert man["launch_url"].endswith(PUBLIC_COPY_URI)
    prov = json.loads((out_dir / "stage.provenance.json").read_text())
    d = prov["inputs"]["dataset"]
    assert d["input_kind"] == "local-run" and d["catalog"] == "cartl/samples/rep1/catalog.yaml"
    assert d["public_copy"]["id"] == "toy-run" and prov["params"]["launch_from"] == "public_copy"


def test_run_dir_stage_without_public_copy(runenv, tmp_path, run_json):
    out_dir = tmp_path / "st"
    code, out = run_json("cartoscope", "stage", "-d", str(runenv), "-r", str(_rois(tmp_path)), "-o", str(out_dir))
    assert code == 0, out   # staged for a later upload by hand
    man = json.loads((out_dir / "manifest.json").read_text())
    assert man["launch_url"] is None and man["access_mode"] == "local-run" and man["public_copy"] is None
    assert man["catalog_id"] == "toy-run" and man["no_browser"]
    assert any("no CartoScope launch URL" in w for w in out["warnings"])


def test_local_fic_launches_its_catalog_of_record(runenv):
    RUN.seed_public_copy(runenv.parent / "cache", runenv)
    shutil.rmtree(runenv / "cartl" / "samples")       # fic/ only: the public copy is the Catalog of record
    res = D.resolve_ref(str(runenv), public=RUN.PUBLIC_COPY_URL)
    ds = D.Dataset(None, res["catalog"], run=res["run"])
    assert "model_values" not in ds.access["public_copy"]["checks"]   # opening for analysis does not check models
    tgt = C.browser_target(ds, "test.cartoscope.app")
    assert tgt["access_mode"] == "local-fic" and tgt["launch_from"] == "public_copy" and tgt["dataset"] is ds
    assert tgt["public_copy"]["checks"]["model_values"]["ok"] is True
    assert tgt["launch_url"] == f"https://test.cartoscope.app/dataset?uri={PUBLIC_COPY_URI}"
    assert tgt["public_copy"]["matched_by"] == "alias" and tgt["catalog_id"] == "toy-run"
    with pytest.raises(UserFixableError, match="local only"):
        C.parse_layer("factor:t12-f3-res1", ds)
    assert C.parse_layer("factor:t12-f3", ds)["name"] == "t12-f3"


def test_remote_launch_unchanged(runenv):
    RUN.seed_public_copy(runenv.parent / "cache", runenv)
    ds = open_dataset(RUN.PUBLIC_COPY_URL)
    tgt = C.browser_target(ds)
    assert tgt["access_mode"] == "remote" and tgt["launch_from"] == "self" and tgt["public_copy"] is None
    assert C.launch_url(ds) == f"https://main.cartoscope.app/dataset?uri={PUBLIC_COPY_URI}"


def test_no_loopback_serving_of_a_catalog():
    """CartoScope reads a Catalog by HTTP Range requests; the loopback server has none, so a local Catalog is never
    offered through it: browser_target has no loopback branch."""
    import inspect
    src = inspect.getsource(C.browser_target)
    assert "127.0.0.1" not in src and "make_server" not in src and "LOOPBACK" not in src


# ---------------------------------------------------------------- alias-upload: the Bookmark's Dataset

NAMES_HEADER = "K\tname\tstatus\tevidence_top_genes\tevidence_source\tnote\n"


def _names_table(path):
    path.write_text(NAMES_HEADER + "".join(f"{k}\tN{k}\tapproved\tG1\tmarkers\t\n" for k in range(3)))
    return path


def _alias_args(table, out, model="t12-f3", dataset=S3_CATALOG):
    return ("cartoscope", "script", "alias-upload", "-d", dataset, "-m", model, "--aliases", str(table),
            "--bookmark", "https://main.cartoscope.app/dataset?bookmark=bk-1", "--layers", model, "-o", str(out))


@pytest.fixture
def appsync(monkeypatch):
    """The bookmark read 'configured', with getBookmark answering from `book` (no network)."""
    from cartoagent import bookmark as B
    book = {"dataset": {"catalogId": "toy-single"}}
    calls = []
    monkeypatch.setattr(B, "config_status", lambda path=None: {"configured": True})
    monkeypatch.setattr(B, "load_config", lambda path=None: {"endpoint": "x", "identity_pool_id": "us-east-1:x"})

    def get_bookmark(bid, config=None, creds=None):
        calls.append(bid)
        return book
    monkeypatch.setattr(B, "get_bookmark", get_bookmark)
    return {"book": book, "calls": calls}


def test_alias_upload_checks_bookmark_catalog_id(bucket, jsdir, tmp_path, monkeypatch, appsync, run_json):
    monkeypatch.chdir(tmp_path)
    t = _names_table(tmp_path / "n.tsv")
    code, out = run_json(*_alias_args(t, ".playwright-mcp/al/a.js"))
    assert code == 0, out
    chk = out["result"]["bookmark_dataset"]
    assert chk["checked"] and chk["catalog_id"] == "toy-single" and appsync["calls"] == ["bk-1"]
    appsync["book"]["dataset"]["catalogId"] = "someone-else"
    code, out = run_json(*_alias_args(t, ".playwright-mcp/al/b.js"))
    assert code == 4 and "someone-else" in out["message"] and "toy-single" in out["message"]
    assert not Path(".playwright-mcp/al/b.js").exists()


def test_alias_upload_unchecked_without_appsync(bucket, jsdir, tmp_path, monkeypatch, run_json):
    from cartoagent import bookmark as B
    monkeypatch.setattr(B, "config_status", lambda path=None: {"configured": False})
    monkeypatch.setattr(B, "get_bookmark", lambda *a, **k: pytest.fail("no bookmark read when not configured"))
    monkeypatch.chdir(tmp_path)
    code, out = run_json(*_alias_args(_names_table(tmp_path / "n.tsv"), ".playwright-mcp/al/a.js"))
    assert code == 0, out
    chk = out["result"]["bookmark_dataset"]
    assert chk["checked"] is False and "Dataset ID: toy-single" in chk["note"]
    assert any("not checked" in w for w in out["warnings"])


def test_alias_upload_refuses_local_only_model(runenv, tmp_path, run_json):
    RUN.seed_public_copy(runenv.parent / "cache", runenv)
    code, out = run_json(*_alias_args(_names_table(tmp_path / "n.tsv"), ".playwright-mcp/al/a.js",
                                      model="t12-f3-res1", dataset=str(runenv)))
    assert code == 4 and "local only" in out["message"]


def test_alias_upload_refuses_model_the_public_copy_lacks_without_appsync(runenv, tmp_path, monkeypatch, run_json):
    """A local Catalog model the verified public copy lacks is refused even when the bookmark read is not configured
    (the lazy public copy lookup used to run only for the bookmark check)."""
    from cartoagent import bookmark as B
    monkeypatch.setattr(B, "config_status", lambda path=None: {"configured": False})
    cat = (runenv / "cartl" / "samples" / "rep1" / "catalog.yaml").read_text()
    public_copy = cat[:cat.index("  - id: seg")]                     # the public copy has t12-f3 only
    RUN.seed_public_copy(runenv.parent / "cache", runenv, catalog_text=public_copy)
    import hashlib
    meta = runenv / "cartl" / "samples" / "rep1" / "metainfo.yaml"
    m = yaml.safe_load(meta.read_text())
    m["source"]["sha256"] = hashlib.sha256(public_copy.encode()).hexdigest()   # the local copy came from that build
    meta.write_text(yaml.safe_dump(m))
    code, out = run_json(*_alias_args(_names_table(tmp_path / "n.tsv"), ".playwright-mcp/al/a.js",
                                      model="seg", dataset=str(runenv)))
    assert code == 4 and "local only" in out["message"], out


SWAPPED_MODEL = "gene\t0\t1\t2\nNPHS1\t1\t5\t0\nUMOD\t9\t0\t1\n"   # factors 0 and 1 of the local table swapped


def test_alias_upload_refuses_public_copy_with_other_models(runenv, tmp_path, monkeypatch, run_json):
    """The alias upload checks the public copy's model tables like `cartoscope url`, with or without the bookmark
    read: a public copy whose factor 0 is the local factor 1 would get the wrong names (exit 4, nothing written)."""
    from cartoagent import bookmark as B
    monkeypatch.setattr(B, "config_status", lambda path=None: {"configured": False})
    RUN.seed_public_copy(runenv.parent / "cache", runenv, tables={"t12-f3-model.tsv": SWAPPED_MODEL})
    code, out = run_json(*_alias_args(_names_table(tmp_path / "n.tsv"), ".playwright-mcp/al/a.js",
                                      dataset=str(runenv)))
    assert code == 4 and "model t12-f3" in out["message"] and "values differ" in out["message"], out
    assert not Path(".playwright-mcp/al/a.js").exists() and not Path(".playwright-mcp/al/a.alias.tsv").exists()
    RUN.seed_public_copy(runenv.parent / "cache", runenv)          # the matching public copy: rendered
    code, out = run_json(*_alias_args(_names_table(tmp_path / "n.tsv"), ".playwright-mcp/al/b.js",
                                      dataset=str(runenv)))
    assert code == 0, out


def test_local_fic_analysis_checks_public_copy_models(runenv):
    """local-fic: the factor tables come from the public copy and the decodes from fic/, so reading a model, DE or
    info table first checks the public copy's model tables (exit 4 on a difference); opening alone does not."""
    RUN.seed_public_copy(runenv.parent / "cache", runenv, tables={"t12-f3-model.tsv": SWAPPED_MODEL})
    shutil.rmtree(runenv / "cartl" / "samples")
    res = D.resolve_ref(str(runenv), public=RUN.PUBLIC_COPY_URL)
    ds = D.Dataset(None, res["catalog"], run=res["run"])
    assert ds.access["mode"] == "local-fic" and "model_values" not in ds.access["public_copy"]["checks"]
    assert ds.pixel_decode("t12-f3") is not None                     # the local decode alone: no check needed
    with pytest.raises(UserFixableError, match="factor numbers would not match: model t12-f3"):
        ds.table_path("t12-f3", "model")
    assert ds.access["public_copy"]["checks"]["model_values"]["ok"] is False


def test_local_fic_analysis_reads_matching_public_copy(runenv):
    RUN.seed_public_copy(runenv.parent / "cache", runenv)
    shutil.rmtree(runenv / "cartl" / "samples")
    res = D.resolve_ref(str(runenv), public=RUN.PUBLIC_COPY_URL)
    ds = D.Dataset(None, res["catalog"], run=res["run"])
    assert ds.table_path("t12-f3", "model") is not None
    assert ds.access["public_copy"]["checks"]["model_values"]["ok"] is True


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
