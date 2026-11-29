"""`cartoagent bookmark write|check|read|script` over cartoagent-lite's bookmark_file (ADR 0022, step 7).

All offline: the toy Catalog of helpers.catalogs is served at s3://toy-bucket/data/single/ by the `bucket` fixture
(a patched urlopen that answers with whole files, so cartoagent's fetcher cuts range reads itself), and lite's
own `write` reads the same folder through its `folder_fetcher`. Nothing is uploaded and no browser is started.
"""

import json
from pathlib import Path

import pytest
import yaml

from cartoagent import cli, lite as _lite, names as nmod
from helpers.cartoscope import BUCKET, HOST, S3_CATALOG, bucket  # noqa: F401  (fixture)

LITE = _lite.load("bookmark_file")
MINIYAML = _lite.load("miniyaml")

ROIS = {"type": "FeatureCollection", "features": [
    {"type": "Feature", "properties": {"title": "a", "color": "#FF0000"},
     "geometry": {"type": "Polygon", "coordinates": [[[10, 10], [30, 10], [30, 20], [10, 20], [10, 10]]]}},
    {"type": "Feature", "properties": {"title": "b", "color": "#00AAFF"},
     "geometry": {"type": "Polygon", "coordinates": [[[50, 25], [70, 25], [70, 40], [50, 40], [50, 25]]]}}]}


def settings_text(dataset, rois="rois.geojson", names=None):
    lines = ["title: Toy view", "description: two boxes over the factor map", f"dataset: {dataset}", "layers:",
             "  - kind: background", "    id: sge",
             "  - kind: factor", "    id: t12-f3", "    mode: raster"]
    if names:
        lines.append(f"    names: {names}")
    lines += ["  - kind: gene", "    id: NPHS1", '    color: "#FF00FF"',
              "rois:", f"  - file: {rois}", "view:", "  fit: rois"]
    return "\n".join(lines) + "\n"


def make_settings(folder, dataset=S3_CATALOG, names=None, name="toy.bookmark.yaml"):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "rois.geojson").write_text(json.dumps(ROIS))
    p = folder / name
    p.write_text(settings_text(dataset, names=names))
    return p


@pytest.fixture
def run(capsys):
    """Run `cartoagent --json ARGS` in-process: (exit code, payload)."""
    def _run(*args):
        with pytest.raises(SystemExit) as e:
            cli.main(["--json", *[str(a) for a in args]])
        out = capsys.readouterr().out.strip().splitlines()
        assert len(out) == 1, out
        return e.value.code, json.loads(out[0])
    return _run


@pytest.fixture
def toy(bucket, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.delenv(LITE.SITE_ENV, raising=False)
    monkeypatch.chdir(tmp_path)
    return bucket


def lite_write(settings, out, root, **kw):
    """lite's own write over the same bucket folder (its folder_fetcher; no cartoagent code)."""
    return LITE.write(str(settings), out=str(out), fetcher=LITE.folder_fetcher(str(root), HOST.rstrip("/")), **kw)


def runbook(workspace, datasets, names=None):
    base = workspace
    rb = base / "personal" / "rb"
    (rb / "common" / "01-look").mkdir(parents=True)
    meta = {"name": "rb", "title": "rb", "datasets": datasets}
    if names:
        meta["names"] = names
    (rb / "runbook.yaml").write_text(yaml.safe_dump(meta))
    return rb


# ---------------------------------------------------------------- write

def test_write_by_address_is_lite_bytes_and_records(toy, tmp_path, run):
    s = make_settings(tmp_path / "a")
    code, res = run("bookmark", "write", s)
    assert code == 0, res.get("message")
    out = tmp_path / "a" / "toy.bookmark.json"
    assert res["result"]["out"] == str(out)
    ref = lite_write(make_settings(tmp_path / "b"), tmp_path / "b" / "toy.bookmark.json", toy["root"])
    assert out.read_bytes() == (tmp_path / "b" / "toy.bookmark.json").read_bytes()
    assert res["result"]["sha256"] == ref["sha256"]
    rec = json.loads((tmp_path / "a" / "toy.bookmark.provenance.json").read_text())
    assert rec["inputs"]["settings"]["file"] == str(s) and rec["inputs"]["settings"]["sha256"]
    assert [r["file"] for r in rec["inputs"]["roi_files"]] == [str(tmp_path / "a" / "rois.geojson")]
    assert rec["inputs"]["roi_files"][0]["sha256"]
    assert rec["inputs"]["catalog_address"] == S3_CATALOG
    assert rec["inputs"]["catalog"]["url"] == HOST + "data/single/catalog.yaml"
    assert rec["inputs"]["catalog"]["sha256"]
    assert rec["inputs"]["names"] == {"t12-f3": {"from": "catalog"}}
    assert rec["outputs"] == [str(out)]
    book = json.loads(out.read_text())
    assert book["dataset"]["uri"].endswith("toy-bucket/data/single")
    assert "savedAt" not in book


def test_write_by_alias_gives_the_same_bytes(toy, workspace, tmp_path, run):
    rb = runbook(workspace, {"kid": S3_CATALOG})
    s = make_settings(rb / "common" / "01-look", dataset="kid")
    code, res = run("bookmark", "write", s, "-o", rb / "common" / "01-look" / "results" / "toy.bookmark.json")
    assert code == 0, res.get("message")
    ref = make_settings(tmp_path / "ref", dataset=S3_CATALOG)
    code2, _ = run("bookmark", "write", ref, "-d", S3_CATALOG)
    assert code2 == 0
    book = json.loads((rb / "common" / "01-look" / "results" / "toy.bookmark.json").read_text())
    other = json.loads((tmp_path / "ref" / "toy.bookmark.json").read_text())
    # everything CartoScope reads is the same; made_with records the settings as written (dataset: kid)
    book.pop("made_with"), other.pop("made_with")
    assert book == other
    assert (rb / "common" / "01-look" / "results" / "toy.bookmark.provenance.json").is_file()


def test_dry_run_writes_nothing(toy, tmp_path, run):
    s = make_settings(tmp_path / "a")
    code, res = run("--dry-run", "bookmark", "write", s)
    assert code == 0, res.get("message")
    assert res["result"]["dry_run"] is True
    assert not (tmp_path / "a" / "toy.bookmark.json").exists()
    assert not list((tmp_path / "a").glob("*.provenance.json"))


def test_local_dataset_exits_4(toy, tmp_path, run):
    s = make_settings(tmp_path / "a", dataset=str(toy["single"] / "catalog.yaml"))
    code, res = run("bookmark", "write", s)
    assert code == 4
    assert "local folder" in res["message"]
    assert not (tmp_path / "a" / "toy.bookmark.json").exists()


def test_runbook_names_go_in_with_upload_source_and_drafts_only_when_asked(toy, workspace, tmp_path, run):
    rb = runbook(workspace, {"kid": S3_CATALOG}, names={"kid": {"t12-f3": "names/kid.t12-f3.tsv"}})
    nmod.write_table([{"K": 0, "name": "Podocyte", "status": "approved"},
                      {"K": 1, "name": "LoopOfHenle", "status": "draft"}], rb / "names" / "kid.t12-f3.tsv")
    s = make_settings(rb / "common" / "01-look", dataset="kid")
    out = rb / "common" / "01-look" / "results" / "toy.bookmark.json"
    code, res = run("bookmark", "write", s, "-o", out)
    assert code == 0, res.get("message")
    factor = next(a for a in json.loads(out.read_text())["assets"] if a.get("factorId") == "t12-f3")
    alias = {p["id"]: p["alias"] for p in factor["properties"]}
    assert alias["0"] == "Podocyte"                      # approved row of the Runbook's Names table
    assert alias["1"] == ""                              # draft row left out (the toy Catalog has no manual alias)
    assert factor["alias_source"] == LITE.GIVEN_ALIAS_SOURCE
    rec = json.loads((rb / "common" / "01-look" / "results" / "toy.bookmark.provenance.json").read_text())
    assert rec["inputs"]["names"]["t12-f3"]["from"] == "runbook"
    # check picks the names up the same way: clean
    code, res = run("bookmark", "check", out, "--settings", s)
    assert code == 0, res.get("message")
    code, res = run("bookmark", "write", s, "-o", out, "--draft-names")
    assert code == 0, res.get("message")
    factor = next(a for a in json.loads(out.read_text())["assets"] if a.get("factorId") == "t12-f3")
    assert {p["id"]: p["alias"] for p in factor["properties"]}["1"] == "LoopOfHenle"


def test_s3_region_does_not_change_a_link(toy, tmp_path, run, monkeypatch):
    s = make_settings(tmp_path / "a")
    assert run("bookmark", "write", s)[0] == 0
    plain = (tmp_path / "a" / "toy.bookmark.json").read_bytes()
    monkeypatch.setenv("CARTOAGENT_S3_REGION", "us-east-2")
    from cartoagent import dataset as D
    real = D.urllib.request.urlopen

    def regional(url, timeout=None):     # the regional host serves the same files
        u = getattr(url, "full_url", url)
        u = u.replace(f"{BUCKET}.s3.us-east-2.amazonaws.com", f"{BUCKET}.s3.amazonaws.com")
        if hasattr(url, "full_url"):
            url.full_url = u
            return real(url, timeout=timeout)
        return real(u, timeout=timeout)
    monkeypatch.setattr(D.urllib.request, "urlopen", regional)
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache2"))
    assert run("bookmark", "write", s)[0] == 0
    assert (tmp_path / "a" / "toy.bookmark.json").read_bytes() == plain
    assert b"us-east-2" not in plain


def test_fetch_error_is_exit_5(toy, tmp_path, run, monkeypatch):
    s = make_settings(tmp_path / "a")
    from cartoagent import dataset as D
    real = D.urllib.request.urlopen

    def broken(url, timeout=None):
        u = getattr(url, "full_url", url)
        if u.endswith("-rgb.tsv"):
            raise D.urllib.error.HTTPError(u, 500, "Server Error", None, None)
        return real(url, timeout=timeout)
    monkeypatch.setattr(D.urllib.request, "urlopen", broken)
    code, res = run("bookmark", "write", s)
    assert code == 5, res
    assert not (tmp_path / "a" / "toy.bookmark.json").exists()


def test_settings_error_is_exit_4_with_lite_sentence(toy, tmp_path, run):
    s = make_settings(tmp_path / "a")
    s.write_text(s.read_text().replace('    color: "#FF00FF"\n', ""))
    code, res = run("bookmark", "write", s)
    assert code == 4
    assert "NPHS1" in res["message"] and "color" in res["message"]


# ---------------------------------------------------------------- check

def _written(toy, tmp_path, run):
    s = make_settings(tmp_path / "a")
    assert run("bookmark", "write", s)[0] == 0
    return s, tmp_path / "a" / "toy.bookmark.json"


def _edit(path, fn):
    book = json.loads(path.read_text())
    fn(book)
    path.write_text(json.dumps(book))


def _roi(book, title):
    return next(a for a in book["assets"] if a.get("title") == title and a.get("assetType") not in
                ("factor", "gene", "background", "orientation", "bookmark_metadata"))


def test_check_clean_then_each_change_exits_4(toy, tmp_path, run):
    s, out = _written(toy, tmp_path, run)
    code, res = run("bookmark", "check", out, "--settings", s)
    assert code == 0, res.get("message")
    assert res["result"]["ok"] is True
    assert not [r for r in res["result"]["rows"] if r["severity"] != "note"]

    cases = {
        "moved ROI": (lambda b: _shift_roi(b, "a", 5.0), {"roi"}),
        "changed link": (lambda b: _change_link(b), {"gene"}),
        "changed Dataset": (lambda b: _change_dataset(b), {"dataset"}),
    }
    for what, (fn, checks) in cases.items():
        copy = tmp_path / f"{what.replace(' ', '_')}.json"
        copy.write_text(out.read_text())
        _edit(copy, fn)
        code, res = run("bookmark", "check", copy, "--settings", s)
        assert code == 4, (what, res)
        rows = res["result"]["rows"]
        bad = {r["check"] for r in rows if r["severity"] in ("differs", "refused")}
        assert checks <= bad, (what, rows)
        assert res["message"].startswith("The Bookmark differs from the analysis"), res["message"]


def _shift_roi(book, title, dx):
    text = json.dumps(_roi(book, title))
    a = json.loads(text)

    def walk(x):
        if isinstance(x, list) and len(x) == 2 and all(isinstance(v, (int, float)) for v in x):
            return [x[0] + dx, x[1]]
        if isinstance(x, list):
            return [walk(v) for v in x]
        if isinstance(x, dict):
            return {k: walk(v) if k == "coordinates" or isinstance(v, (dict, list)) else v for k, v in x.items()}
        return x
    new = walk(a)
    i = next(i for i, x in enumerate(book["assets"]) if x is _roi(book, title))
    book["assets"][i] = new


def _change_link(book):
    gene = next(a for a in book["assets"] if a.get("assetType") == "gene")
    text = json.dumps(gene).replace("genes_bin1.pmtiles", "genes_bin2.pmtiles")
    i = book["assets"].index(gene)
    book["assets"][i] = json.loads(text)


def _change_dataset(book):
    book["dataset"]["uri"] = book["dataset"]["uri"].replace("data/single", "data/other")
    book["dataset"]["catalogId"] = "other"


def test_check_renamed_factor_differs(toy, tmp_path, run):
    s, out = _written(toy, tmp_path, run)

    def rename(book):
        f = next(a for a in book["assets"] if a.get("factorId") == "t12-f3")
        props = f["properties"]
        first = props[0] if isinstance(props, list) else next(iter(props.values()))
        first["alias"] = "SomethingElse"
    _edit(out, rename)
    code, res = run("bookmark", "check", out, "--settings", s)
    assert code == 4, res
    assert any("SomethingElse" in (r.get("sentence") or "") for r in res["result"]["rows"])


def test_check_report_files_and_record(toy, tmp_path, run):
    s, out = _written(toy, tmp_path, run)
    code, res = run("bookmark", "check", out, "--settings", s, "--report", tmp_path / "rep" / "toy")
    assert code == 0, res.get("message")
    tsv = tmp_path / "rep" / "toy.check.tsv"
    assert tsv.is_file()
    assert tsv.read_text().split("\n", 1)[0].split("\t") == ["severity", "check", "layer", "item", "bookmark",
                                                               "analysis", "sentence"]
    rec = json.loads((tmp_path / "rep" / "toy.check.provenance.json").read_text())
    assert rec["inputs"]["bookmark"]["sha256"] and rec["outputs"] == [str(tsv)]
    # without --report: no file, no Record
    code, _ = run("bookmark", "check", out, "--settings", s)
    assert code == 0
    assert sorted(p.name for p in (tmp_path / "rep").iterdir()) == ["toy.check.provenance.json", "toy.check.tsv"]


def test_check_with_dataset_and_rois(toy, tmp_path, run):
    _, out = _written(toy, tmp_path, run)
    code, res = run("bookmark", "check", out, "-d", S3_CATALOG, "--rois", tmp_path / "a" / "rois.geojson")
    assert code == 0, res.get("message")
    assert res["result"]["skipped"]


def test_check_settings_with_alias(toy, workspace, tmp_path, run):
    rb = runbook(workspace, {"kid": S3_CATALOG})
    s = make_settings(rb / "common" / "01-look", dataset="kid")
    assert run("bookmark", "write", s)[0] == 0
    before = sorted(p.name for p in s.parent.iterdir())
    code, res = run("bookmark", "check", s.with_name("toy.bookmark.json"), "--settings", s)
    assert code == 0, res.get("message")
    assert sorted(p.name for p in s.parent.iterdir()) == before


# ---------------------------------------------------------------- read

def test_read_outputs_record_and_colors_table(toy, tmp_path, run):
    _, out = _written(toy, tmp_path, run)
    code, res = run("bookmark", "read", out, "-o", tmp_path / "back" / "toy")
    assert code == 0, res.get("message")
    r = res["result"]
    for p in r["outputs"]:
        assert Path(p).is_file(), p
    rec = json.loads((tmp_path / "back" / "toy.read.provenance.json").read_text())
    assert rec["inputs"]["bookmark"]["sha256"]
    assert sorted(rec["outputs"]) == sorted(r["outputs"])
    settings = tmp_path / "back" / "toy.settings.yaml"
    text = settings.read_text()
    assert yaml.safe_load(text) == MINIYAML.load(text)
    from cartoagent import colors as colmod
    for layer, path in (r.get("colors") or {}).items():
        df = colmod.read_layer_colors(path, layer)
        assert len(df) == 3
    assert r.get("colors"), r
    # the ROI file it wrote is accepted by write/check again
    code, res = run("bookmark", "check", out, "-d", S3_CATALOG, "--rois", tmp_path / "back" / "toy.rois.geojson")
    assert code == 0, res.get("message")


def test_colors_table_from_read_is_accepted(toy, tmp_path, run):
    _, out = _written(toy, tmp_path, run)
    assert run("bookmark", "read", out, "-o", tmp_path / "back" / "toy")[0] == 0
    table = next((tmp_path / "back").glob("toy.*.colors.tsv"))
    s2 = make_settings(tmp_path / "c")
    code, res = run("bookmark", "write", s2, "--colors", f"t12-f3:{table}")
    assert code == 0, res.get("message")


# ---------------------------------------------------------------- script

def test_script_upload_and_download_under_playwright_folder(toy, tmp_path, run):
    _, out = _written(toy, tmp_path, run)
    code, res = run("bookmark", "script", "upload", out)
    assert code == 0, res.get("message")
    folder = tmp_path / ".playwright-mcp" / "bookmark"
    script = Path(res["result"]["script"])
    assert folder in script.parents and script.is_file()
    assert "__CFG__" not in script.read_text()
    assert any(p.suffix == ".json" for p in folder.iterdir())
    assert not list(folder.glob("*.provenance.json"))
    code, res = run("bookmark", "script", "download", "--title", "Toy view", "--name", "dl")
    assert code == 0, res.get("message")
    script = Path(res["result"]["script"])
    assert (tmp_path / ".playwright-mcp" / "dl") in script.parents
    assert "Toy_view.bookmark.json" in script.read_text()
    code, res = run("bookmark", "script", "upload", out, "--name", "../x")
    assert code == 4


# ---------------------------------------------------------------- lite's IgAN fixture (a real Catalog cut, offline)

IGAN_KEY = ("data/batch=2026_05/xenium-geo-public-dataset-collection/"
            "xenium-human-kidney-igan-bull2024-20260615-sc")
IGAN_HOST = "https://cartostore.s3.amazonaws.com/"


@pytest.fixture
def igan(tmp_path, monkeypatch):
    """lite's IgAN fixture folder served at its public address by a patched urlopen that answers every read,
    range reads included, with the whole file (so cartoagent's fetcher must cut the range itself)."""
    import io
    import urllib.error
    from cartoagent import dataset as D
    fixtures = Path(_lite.folder()) / "tests" / "fixtures" / "bookmark"
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_S3_REGION", LITE.SITE_ENV):
        monkeypatch.delenv(v, raising=False)
    seen = []

    def urlopen(url, timeout=None):
        u = getattr(url, "full_url", url)
        seen.append((u, dict(getattr(url, "headers", {}) or {})))
        prefix = IGAN_HOST + IGAN_KEY + "/"
        p = fixtures / "igan" / u[len(prefix):] if u.startswith(prefix) else None
        if p is None or not p.is_file():
            raise urllib.error.HTTPError(u, 404, "Not Found", None, None)
        return io.BytesIO(p.read_bytes())
    monkeypatch.setattr(D.urllib.request, "urlopen", urlopen)
    work = tmp_path / "igan"
    work.mkdir()
    for f in ("igan.yaml", "infiltrates.geojson", "names3.tsv", "colors3.tsv"):
        (work / f).write_bytes((fixtures / "settings" / f).read_bytes())
    monkeypatch.chdir(tmp_path)
    return {"fixtures": fixtures, "work": work, "seen": seen}


def test_igan_write_matches_lite_and_range_reads_are_cut(igan, tmp_path, run):
    s = igan["work"] / "igan.yaml"
    code, res = run("bookmark", "write", s, "--names", f"t12-f48:{igan['work'] / 'names3.tsv'}",
                    "--colors", f"t12-f48:{igan['work'] / 'colors3.tsv'}")
    assert code == 0, res.get("message")
    ours = (igan["work"] / "igan.bookmark.json").read_bytes()
    ranged = [h for _, h in igan["seen"] if any(k.lower() == "range" for k in h)]
    assert ranged, "the pixel table's header was read with a range request"
    ref = LITE.write(str(s), out=str(tmp_path / "ref.bookmark.json"),
                     fetcher=LITE.folder_fetcher(str(igan["fixtures"] / "igan"), IGAN_HOST + IGAN_KEY),
                     names={"t12-f48": LITE.read_names(str(igan["work"] / "names3.tsv"))},
                     colors={"t12-f48": LITE.read_colors(str(igan["work"] / "colors3.tsv"))})
    assert ours == (tmp_path / "ref.bookmark.json").read_bytes()
    book = json.loads(ours)
    factor = next(a for a in book["assets"] if a.get("factorId") == "t12-f48")
    assert factor["hasK2"] is True
    assert {p["id"]: p["alias"] for p in factor["properties"]}["13"] == "T cells"
    assert "RAW_PIXEL" in factor["toggledOptions"]
    # the same names and colours make a clean check; without them the names differ
    code, res = run("bookmark", "check", igan["work"] / "igan.bookmark.json", "--settings", s,
                    "--names", f"t12-f48:{igan['work'] / 'names3.tsv'}",
                    "--colors", f"t12-f48:{igan['work'] / 'colors3.tsv'}")
    assert code == 0, res.get("message")
    code, res = run("bookmark", "check", igan["work"] / "igan.bookmark.json", "--settings", s)
    assert code == 4
    assert any(r["check"] in ("names", "colours", "colors") for r in res["result"]["rows"])
