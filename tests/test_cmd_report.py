"""`cartoagent report init | check | build` (the command; the library is covered by test_report_lib.py).
Offline: a fake checkout with a Private Runbook and synthetic results."""

import json
import os

import pytest
import yaml
from PIL import Image

from cartoagent import cli

TSV = ("roi\tlayer\tK\tname\tfraction\tcoverage\nbox\tt12-f48\t0\tPodocyte\t0.25\t0.98\n"
       "box\tt12-f48\t1\tTubule\t0.75\t0.98\n")


@pytest.fixture
def rb(checkout, run_json):
    """A Private Runbook `rb` with one image (+ provenance) and one TSV under results/."""
    code, res = run_json("runbook", "new", "rb-one", "--dataset", "kid=some-dataset-id")
    assert code == 0, res
    from helpers import earlier_layout               # these tests are about a Runbook of the earlier layout
    folder = earlier_layout.make(checkout.parent / "ws" / "personal" / "rb-one")
    r = folder / "results"
    r.mkdir()
    Image.new("RGB", (60, 40), (30, 120, 200)).save(r / "box.composition.png")
    (r / "box.composition.plot.provenance.json").write_text(json.dumps(
        {"argv": ["cartoagent", "composition", "-d", "kid"], "time": "2026-11-03T00:00:00"}))
    (r / "box.composition.tsv").write_text(TSV)
    return folder


def spec_dict(**over):
    d = {
        "title": "rb: findings", "runbook": "rb-one", "round": 1, "date": "2026-11-03",
        "summary": "Tubule makes up {{num:tub}} of the box. See {{item:comp}}.",
        "context": {"Dataset kid": "`some-dataset-id`"},
        "numbers": {"tub": {"label": "Tubule share", "tsv": "results/box.composition.tsv",
                            "row": {"roi": "box", "K": 1}, "col": "fraction", "format": ".0%"}},
        "claims": [{"id": "c1", "title": "Tubule dominates", "status": "supported",
                    "statement": "Share {{num:tub}}.", "evidence": [{"item": "comp"}, {"number": "tub"}]}],
        "items": [{"id": "comp", "kind": "image", "title": "Composition", "path": "results/box.composition.png"},
                  {"id": "tbl", "kind": "table", "path": "results/box.composition.tsv"}],
        "questions": ["Which ROI next?"],
        "commands": [{"title": "run.sh", "path": "run.sh"}],
        "provenance": ["results/**/*.provenance.json"],
    }
    d.update(over)
    return d


def write(path, d):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(d, sort_keys=False))
    return path


# ------------------------------------------------------------------ help

@pytest.mark.parametrize("sub", [[], ["init"], ["check"], ["build"]])
def test_help_renders(sub, capsys):
    code, _ = cli.invoke(["report", *sub, "--help"])
    assert code == 0
    assert "Runbook" in capsys.readouterr().out


# ------------------------------------------------------------------ init

def test_init_writes_runbook_summary_spec(rb, run_json):
    code, res = run_json("report", "init", "--runbook", "rb-one")
    assert code == 0, res
    spec = rb / "summary" / "report.yaml"
    assert res["result"]["spec"] == str(spec) and res["result"]["runbook"] == "rb-one"
    d = yaml.safe_load(spec.read_text())
    assert d["runbook"] == "rb-one" and d["base"] == ".." and d["claims"][0]["status"] == "open"
    assert d["context"]["Dataset kid"] == "`some-dataset-id`"
    assert d["title"].endswith(": findings")
    code, res = run_json("report", "init", "--runbook", "rb-one")
    assert code == 4 and "exists" in res["message"]
    code, _ = run_json("report", "init", "--runbook", "rb-one", "--force", "--title", "New title")
    assert code == 0 and yaml.safe_load(spec.read_text())["title"] == "New title"
    # the starter spec has placeholders: check fails with exit 4 and names them
    code, res = run_json("report", "check", "--runbook", "rb-one")
    assert code == 4 and "not found" in res["message"]


def test_init_without_runbook(tmp_path, run_json, monkeypatch):
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    code, res = run_json("report", "init")
    assert code == 4 and "--runbook" in res["message"]
    out = tmp_path / "spec" / "report.yaml"
    code, res = run_json("report", "init", "-o", str(out))
    assert code == 0 and yaml.safe_load(out.read_text())["base"] == "."
    code, res = run_json("report", "init", "-o", str(tmp_path / "report.txt"))
    assert code == 4


# ------------------------------------------------------------------ check

def test_check_defaults_to_runbook_and_resolves_numbers(rb, run_json, capsys):
    write(rb / "summary" / "report.yaml", spec_dict())     # no base: key -> paths relative to the Runbook
    code, res = run_json("report", "check", "--runbook", "rb-one", "--numbers")
    assert code == 0, res
    r = res["result"]
    assert r["errors"] == [] and r["n_claims"] == 1 and r["n_items"] == 2 and r["base"] == str(rb.resolve())
    assert r["numbers"][0]["display"] == "75%"
    assert r["numbers"][0]["source"] == {"tsv": "results/box.composition.tsv", "row_index": 1, "col": "fraction"}
    code, _ = cli.invoke(["report", "check", "--runbook", "rb-one", "--numbers"])   # human text on stdout
    assert code == 0
    assert "NUMBER\ttub\t75%\tresults/box.composition.tsv\trow 2\tfraction" in capsys.readouterr().out


def test_check_errors_and_strict(rb, run_json):
    d = spec_dict(summary="Typed 45% here.")
    d["items"][0]["path"] = "results/none.png"
    write(rb / "summary" / "report.yaml", d)
    code, res = run_json("report", "check", "--runbook", "rb-one")
    assert code == 4 and "path not found" in res["message"]
    d["items"][0]["path"] = "results/box.composition.png"
    write(rb / "summary" / "report.yaml", d)
    code, res = run_json("report", "check", "--runbook", "rb-one")
    assert code == 0 and any("typed percentage" in w for w in res["result"]["warnings"])
    code, res = run_json("report", "check", "--runbook", "rb-one", "--strict")
    assert code == 4 and "--strict" in res["message"]


def test_check_and_image_write_a_record_only_as_a_step_of_a_notebook(rb, run_json, monkeypatch):
    write(rb / "summary" / "report.yaml", spec_dict())
    image = rb / "results" / "box.composition.png"
    code, res = run_json("report", "check", "--runbook", "rb-one")
    assert code == 0, res
    code, res = run_json("report", "image", str(image), str(rb / "summary" / "box.webp"))
    assert code == 0, res
    assert not list((rb / "summary").glob("*.provenance.json"))            # outside a notebook: as before
    monkeypatch.setenv("CARTOAGENT_RECORD_ROOT", str(rb))                  # what cartoagent.nb sets for a step
    code, res = run_json("report", "check", "--runbook", "rb-one")
    assert code == 0, res
    rec = json.loads((rb / "summary" / "report.check.provenance.json").read_text())
    read = [f["file"] for f in rec["inputs"]["files"]]
    assert read[0] == "summary/report.yaml" and "results/box.composition.tsv" in read
    assert "results/box.composition.png" in read          # in a Runbook the image is compared with display items
    assert all(f.get("sha256") for f in rec["inputs"]["files"]) and rec["outputs"] == []
    code, res = run_json("report", "image", str(image), str(rb / "summary" / "box.webp"))
    assert code == 0, res
    rec = json.loads((rb / "summary" / "box.image.provenance.json").read_text())
    assert [f["file"] for f in rec["inputs"]["files"]] == ["results/box.composition.png"]
    assert rec["outputs"] == ["summary/box.webp"]


def test_check_needs_a_spec(checkout, run_json, monkeypatch):
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    code, res = run_json("report", "check")
    assert code == 4 and "--runbook" in res["message"]
    code, res = run_json("runbook", "new", "empty")
    code, res = run_json("report", "check", "--runbook", "empty")
    assert code == 4 and "report init" in res["message"]
    code, res = run_json("report", "check", "--runbook", "nope")
    assert code == 4


# ------------------------------------------------------------------ build

def test_build_default_summary_and_rounds(rb, run_json, monkeypatch):
    spec = write(rb / "summary" / "report.yaml", spec_dict())
    code, res = run_json("report", "build", "--runbook", "rb-one", "--no-cdn")
    assert code == 0, res
    r = res["result"]
    html = rb / "summary" / "report.html"
    assert r["html"] == str(html) and html.is_file() and r["round"] == 1 and r["previous_round"] is None
    assert r["n_images"] == 1 and r["errors"] == []
    page = html.read_text()
    assert "Tubule dominates" in page and "data:image/png;base64," in page and "75%" in page
    assert "cdn.plot.ly" not in page and "Which ROI next?" in page
    prov = rb / "summary" / "report.report.provenance.json"
    assert r["provenance"] == str(prov)
    p = json.loads(prov.read_text())
    # the page and its record both show the command that was invoked, not the host process's (pytest's) arguments
    invoked = ["cartoagent", "--json", "report", "build", "--runbook", "rb-one", "--no-cdn"]
    assert p["argv"] == invoked and "cartoagent --json report build --runbook rb-one --no-cdn" in page
    # tracked in the Summary: paths are relative to the Runbook folder, so `runbook check --public` passes
    assert p["inputs"]["spec"] == "summary/report.yaml" and p["params"]["runbook"] == "rb-one"
    assert "summary/report.html" in p["outputs"] and (p["cwd"] is None or not os.path.isabs(p["cwd"]))
    assert str(rb.resolve()) not in prov.read_text() and str(rb) not in page
    # every file the build read, each with its sha256: the spec, the table, the image, the Record of the image
    read = {f["file"]: f for f in p["inputs"]["files"]}
    assert list(read)[0] == "summary/report.yaml" and all(f.get("sha256") for f in read.values())
    assert {"results/box.composition.tsv", "results/box.composition.png", "run.sh",
            "results/box.composition.plot.provenance.json"} <= set(read)
    assert not list((rb / "summary").glob("*.check.provenance.json"))      # `report check` wrote none here
    from cartoagent import runbook as RB
    issues = [i for i in RB.check(rb, public=True).issues
              if i.path.startswith("summary") and i.level == "error"]
    assert issues == [], issues
    hist = rb / "summary" / "report" / "history"
    assert (hist / "round-001.json").is_file() and (hist / "round-001.spec.yaml").is_file()

    # round 2 with a changed number: the diff is against round 1
    (rb / "results" / "box.composition.tsv").write_text(TSV.replace("0.75", "0.70"))
    write(spec, spec_dict(round=2))
    code, res = run_json("report", "build", "--runbook", "rb-one", "--no-cdn")
    assert code == 0, res
    assert res["result"]["round"] == 2 and res["result"]["previous_round"] == 1
    assert res["result"]["diff_changes"] >= 1


def test_a_table_made_by_a_notebook_is_linked_where_it_lies(rb, run_json):
    """A table under common/<group>/results/ is linked from the page; a table elsewhere outside summary/ is
    named, not linked, as before."""
    made = rb / "common" / "01-tables" / "results" / "box.composition.tsv"
    made.parent.mkdir(parents=True)
    made.write_text(TSV)
    d = spec_dict()
    d["items"].append({"id": "made", "kind": "table", "path": "common/01-tables/results/box.composition.tsv"})
    write(rb / "summary" / "report.yaml", d)
    code, res = run_json("report", "build", "--runbook", "rb-one", "--no-cdn")
    assert code == 0, res
    page = (rb / "summary" / "report.html").read_text()
    assert '<a href="../common/01-tables/results/box.composition.tsv" class="note-local">local file</a>' in page
    assert '<code class="note-local">results/box.composition.tsv</code>' in page
    # `report build` keeps its rule with the pages of the Runbook there: no link to the Front page, the Runbook
    # guide or a Notebook page, no "made by" line, and its section names as they were
    for rel in ("index.html", "guide.html", "common/01-tables/notebooks/01-tables.html"):
        (rb / rel).parent.mkdir(parents=True, exist_ok=True)
        (rb / rel).write_text("<!doctype html><title>a page</title>\n")
    code, res = run_json("report", "build", "--runbook", "rb-one", "--no-cdn")
    assert code == 0, res
    again = (rb / "summary" / "report.html").read_text()
    for text in ("index.html", "guide.html", "01-tables.html", "made by", "rb-page", "copybtn",
                 "Notebooks, in the order of a run"):
        assert text not in again, text
    assert "<h2>Display items</h2>" in again and "<h2>Commands</h2>" in again


def test_build_infers_runbook_from_spec_path(rb, run_json, monkeypatch):
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    spec = write(rb / "summary" / "report.yaml", spec_dict())
    code, res = run_json("report", "build", str(spec), "--no-history", "--no-cdn")
    assert code == 0, res
    assert res["result"]["html"] == str(rb / "summary" / "report.html") and res["result"]["runbook"] == "rb-one"
    assert res["result"]["history_files"] == []
    assert not (rb / "summary" / "report" / "history").exists()


def test_build_env_runbook(rb, run_json, monkeypatch):
    write(rb / "summary" / "report.yaml", spec_dict())
    monkeypatch.setenv("CARTOAGENT_RUNBOOK", "rb-one")
    code, res = run_json("report", "build", "--no-cdn")
    assert code == 0 and res["result"]["runbook"] == "rb-one"


def test_build_outside_runbook_needs_out(tmp_path, run_json, monkeypatch):
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    r = tmp_path / "work" / "results"
    r.mkdir(parents=True)
    Image.new("RGB", (20, 20), (0, 0, 0)).save(r / "box.composition.png")
    (r / "box.composition.tsv").write_text(TSV)
    spec = write(tmp_path / "work" / "report.yaml", spec_dict(base=".", commands=[], provenance=[]))
    code, res = run_json("report", "build", str(spec))
    assert code == 4 and "--out" in res["message"]
    code, res = run_json("report", "build", str(spec), "-o", str(tmp_path / "out" / "r.txt"))
    assert code == 4 and ".html" in res["message"]
    out = tmp_path / "out" / "r.html"
    code, res = run_json("report", "build", str(spec), "-o", str(out), "--no-cdn")
    assert code == 0, res
    assert out.is_file() and (tmp_path / "out" / "r.report.provenance.json").is_file()
    assert (tmp_path / "out" / "report" / "history" / "round-001.json").is_file()


def test_build_refuses_errors_unless_keep_going(rb, run_json):
    d = spec_dict()
    d["items"][0]["path"] = "results/none.png"
    write(rb / "summary" / "report.yaml", d)
    code, res = run_json("report", "build", "--runbook", "rb-one", "--no-cdn")
    assert code == 4 and "--keep-going" in res["message"]
    assert not (rb / "summary" / "report.html").exists()
    code, res = run_json("report", "build", "--runbook", "rb-one", "--no-cdn", "--keep-going")
    assert code == 0 and res["result"]["errors"] and res["warnings"]


def test_build_warns_when_large(rb, run_json):
    write(rb / "summary" / "report.yaml", spec_dict())
    code, res = run_json("report", "build", "--runbook", "rb-one", "--no-cdn", "--warn-mb", "0.000001")
    assert code == 0 and any("MB" in w for w in res["warnings"])


def test_dry_run_writes_no_provenance(rb, run_json):
    write(rb / "summary" / "report.yaml", spec_dict())
    code, res = run_json("--dry-run", "report", "build", "--runbook", "rb-one", "--no-cdn")
    assert code == 0 and res["result"]["provenance"] is None
