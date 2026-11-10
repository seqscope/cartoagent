"""`cartoagent cartoscope script alias-upload`: the alias-upload Playwright script rendered from a Names table.

Offline: a toy Catalog served as s3:// (t12-f3 with K = 3 from its id, seg with K = 2 from its colour table),
synthetic Names tables, no browser. node --check runs on the rendered script when node is installed. A local Catalog
with no public copy is refused (no session can be checked to hold its factors).
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from cartoagent import cartoscope as C
from cartoagent.commands import cartoscope as CC
from helpers.cartoscope import S3_CATALOG, bucket  # noqa: F401
from helpers.catalogs import make_single

TEMPLATE = Path(C.__file__).parent / "js" / "playwright" / "alias_upload.js"
BOOKMARK = "https://test.cartoscope.app/dataset?bookmark=ab12-cd34"
HEADER = "K\tname\tstatus\tevidence_top_genes\tevidence_source\tnote\n"


@pytest.fixture
def jsdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    js = tmp_path / "pkgjs"
    js.mkdir()
    (js / "fiber.js").write_text("window._cartoFiber = {};\n")
    monkeypatch.setattr(C, "JS_DIR", js)
    return js


@pytest.fixture
def toy(bucket, jsdir):   # noqa: F811 - the fixture imported above
    return S3_CATALOG


@pytest.fixture(autouse=True)
def _no_appsync(monkeypatch):
    from cartoagent import bookmark as B
    monkeypatch.setattr(B, "config_status", lambda path=None: {"configured": False})


def test_local_catalog_without_public_copy_refused(tmp_path, monkeypatch, jsdir, run_json):
    """Names of local data go only into a session of its verified public copy: none here, so exit 4 and no files."""
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("CARTOAGENT_OFFLINE", "1")
    (tmp_path / "noindex").mkdir()
    monkeypatch.setenv("CARTOAGENT_INDEX_URL", str(tmp_path / "noindex"))
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    local = make_single(tmp_path / "cat", id_="toy-single")
    t = _names(tmp_path / "ok.tsv", [(0, "A", "approved"), (1, "B", "approved"), (2, "C", "approved")])
    code, res = _run(run_json, local, t)
    assert code == 4 and "no public copy" in res["message"], res
    assert not Path(".playwright-mcp/al/alias.js").exists()


def _names(path, rows):
    Path(path).write_text(HEADER + "".join(f"{k}\t{n}\t{s}\tG1,G2\tmarkers\t\n" for k, n, s in rows))
    return Path(path)


def _want(text):
    head = text.split("const want = ", 1)[1]
    return json.JSONDecoder().raw_decode(head)[0]


def _cfg(text):
    head = text.split("const CFG = ", 1)[1]
    return json.JSONDecoder().raw_decode(head)[0]


def _node_check(path):
    node = shutil.which("node")
    if node is None:
        return
    r = subprocess.run([node, "--check", str(path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def _run(run_json, toy, table, *extra, model="t12-f3", out=".playwright-mcp/al/alias.js"):
    return run_json("cartoscope", "script", "alias-upload", "-d", str(toy), "-m", model, "--aliases", str(table),
                    "--bookmark", BOOKMARK, "--layers", f"{model}-pixel,{model}", "-o", out, *extra)


def test_render_builds_want_from_the_table(toy, tmp_path, run_json):
    t = _names(tmp_path / "toy.t12-f3.tsv", [(0, "Podocyte", "approved"), (1, "Thick limb", "approved"),
                                             (2, "Proximal tubule", "APPROVED")])
    code, res = _run(run_json, toy, t)
    assert code == 0, res
    out = Path(".playwright-mcp/al/alias.js")
    text = out.read_text()
    assert _want(text) == {"0": "Podocyte", "1": "Thick limb", "2": "Proximal tubule"}
    cfg = _cfg(text)
    assert cfg["nFactors"] == 3 and cfg["model"] == "t12-f3" and cfg["mode"] == "upload"
    assert cfg["layers"] == ["t12-f3-pixel", "t12-f3"] and cfg["bookmark"] == BOOKMARK
    assert cfg["aliasFile"] == ".playwright-mcp/al/alias.alias.tsv"
    assert cfg["fiberJs"] == ".playwright-mcp/al/js/fiber.js" and cfg["backupDir"] == ".playwright-mcp/al"
    assert cfg["draftNames"] is False and cfg["roiCount"] is None and len(cfg["runKey"]) == 12
    # the alias file CartoScope's Upload Alias takes: index, alias, one row per Factor
    assert (Path(cfg["aliasFile"])).read_text() == "index\talias\n0\tPodocyte\n1\tThick limb\n2\tProximal tubule\n"
    assert Path(cfg["fiberJs"]).is_file()
    assert Path(".playwright-mcp/al/alias.js.provenance.json").is_file()
    # no token left, nothing machine-specific, and it never saves a Bookmark
    assert "__CFG__" not in text and "__WANT__" not in text
    assert str(tmp_path) not in text and "/Users/" not in text
    assert "Save and share" not in text and "^Create$" not in text
    assert "ready: true" in text
    _node_check(out)


def test_count_comes_from_the_model(toy, tmp_path, run_json):
    """seg has K = 2 (its colour table): a 3-row table has one row too many; a 2-row table fits."""
    three = _names(tmp_path / "three.tsv", [(0, "A", "approved"), (1, "B", "approved"), (2, "C", "approved")])
    code, res = _run(run_json, toy, three, model="seg")
    assert code == 4 and "K = 2" in res["message"] and "not in the Model" in res["message"]
    two = _names(tmp_path / "two.tsv", [(0, "A", "approved"), (1, "B", "approved")])
    code, res = _run(run_json, toy, two, model="seg")
    assert code == 0, res
    assert res["result"]["n_factors"] == 2 and _cfg(Path(res["result"]["script"]).read_text())["nFactors"] == 2


@pytest.mark.parametrize("rows, words", [
    ([(0, "A", "approved"), (1, "B", "approved")], "no row for K 2"),
    ([(0, "A", "approved"), (1, "B", "approved"), (2, "C", "approved"), (3, "D", "approved")], "K 3 not in"),
    ([(0, "A", "approved"), (1, "", "approved"), (2, "C", "approved")], "empty name for K 1"),
    ([(0, "A", "approved"), (1, "B", "rejected"), (2, "C", "approved")], "rejected name for K 1"),
])
def test_missing_extra_empty_or_rejected_refused(toy, tmp_path, run_json, rows, words):
    code, res = _run(run_json, toy, _names(tmp_path / "bad.tsv", rows))
    assert code == 4 and words in res["message"], res
    assert not Path(".playwright-mcp/al/alias.js").exists()


def test_draft_refused_unless_allowed(toy, tmp_path, run_json):
    t = _names(tmp_path / "d.tsv", [(0, "A", "approved"), (1, "B", "draft"), (2, "C", "DRAFT")])
    code, res = _run(run_json, toy, t)
    assert code == 4 and "draft" in res["message"] and "1-2" in res["message"]
    assert not Path(".playwright-mcp/al/alias.js").exists()
    code, res = _run(run_json, toy, t, "--allow-draft")
    assert code == 0, res
    assert res["result"]["draft_k"] == [1, 2] and res["result"]["draft_names"] is True
    assert _cfg(Path(res["result"]["script"]).read_text())["draftNames"] is True


def test_check_mode_and_bookmark_host(toy, tmp_path, run_json):
    t = _names(tmp_path / "ok.tsv", [(0, "A", "approved"), (1, "B", "approved"), (2, "C", "approved")])
    code, res = _run(run_json, toy, t, "--check-only", "--roi-count", "37")
    assert code == 0, res
    cfg = _cfg(Path(res["result"]["script"]).read_text())
    assert cfg["mode"] == "check" and cfg["roiCount"] == 37
    # the check mode reads --roi-count too: a saved Bookmark that lost ROIs is not ok
    check = TEMPLATE.read_text().split("const checkLayers", 1)[1].split("if (CFG.mode === 'check')", 1)[0]
    assert "CFG.roiCount" in check and "roiOk &&" in check
    # a Bookmark link keeps its host; another --host is refused (Bookmarks do not cross domains)
    code, res = _run(run_json, toy, t, "--host", "main.cartoscope.app")
    assert code == 4 and "cross domains" in res["message"]
    # an id takes --host, default main
    code, res = run_json("cartoscope", "script", "alias-upload", "-d", str(toy), "-m", "t12-f3", "--aliases", str(t),
                         "--bookmark", "ab12", "--layers", "t12-f3", "-o", ".playwright-mcp/al/x.js")
    assert code == 0 and res["result"]["bookmark"] == "https://main.cartoscope.app/dataset?bookmark=ab12"


def test_layers_checked(toy, tmp_path, run_json):
    t = _names(tmp_path / "ok.tsv", [(0, "A", "approved"), (1, "B", "approved"), (2, "C", "approved")])
    code, res = run_json("cartoscope", "script", "alias-upload", "-d", str(toy), "-m", "t12-f3", "--aliases", str(t),
                         "--bookmark", BOOKMARK, "--layers", "t12-f3,t12-f3", "-o", ".playwright-mcp/al/x.js")
    assert code == 4 and "twice" in res["message"]


def test_render_is_one_pass(tmp_path):
    """A name that holds a token is written as it is, not substituted again."""
    text = CC.render_alias_upload({"nFactors": 1}, {"0": "__CFG__ and __WANT__"})
    assert _want(text) == {"0": "__CFG__ and __WANT__"} and _cfg(text) == {"nFactors": 1}


def test_template_is_generic():
    text = TEMPLATE.read_text()
    assert text.count("__CFG__") == 1 and text.count("__WANT__") == 1
    for bad in ("/Users/", "/home/", "s3/", "cartostore", "192", "t18-f", "test.cartoscope.app",
                "main.cartoscope.app", "save and share"):
        assert bad not in text.lower(), bad
    assert "^Create$" not in text and "Save and share" not in text   # the save is save_bookmark.js
    _node_check(TEMPLATE)


@pytest.mark.parametrize("cmd", [("script", "alias-upload")])
def test_names_options_hidden(cmd, capsys):
    from cartoagent import cli
    with pytest.raises(SystemExit):
        cli.main(["cartoscope", *cmd, "--help"])
    out = capsys.readouterr().out
    assert "--aliases" in out and "--names" not in out and "--draft-names" not in out
