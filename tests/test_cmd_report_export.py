"""`cartoagent report export | convert`, and `report check` / `report build` in a Runbook whose words
are in summary/claims.yaml (the command; the library is covered by test_report_export.py, test_report_changes.py
and test_report_convert.py).

The Runbook is the fixture of tests/helpers/summary.py, put into the personal folder of a Workspace so that
`--runbook toy` finds it. Nothing is replaced: the Report notebook runs in a real session with the real cell
helper, and the warnings come from the real cartoagent.report.changes. No network.
"""

import hashlib
import json

import pytest
import yaml

from cartoagent import cli
from cartoagent import notebook as NBK
from cartoagent.report import shapes
from helpers import notebooks as NB
from helpers import summary as S



@pytest.fixture
def run(capsys):
    """Run `cartoagent --json ARGS` in-process: (exit code, the JSON payload, what was printed for a person)."""
    def _run(*args):
        with pytest.raises(SystemExit) as e:
            cli.main(["--json", *[str(a) for a in args]])
        cap = capsys.readouterr()
        out = cap.out.strip().splitlines()
        assert len(out) == 1, f"--json must print exactly one line on stdout, got: {out}"
        return e.value.code, json.loads(out[0]), cap.err
    return _run


@pytest.fixture
def quiet_env(workspace, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for name in (NBK.ENV_CLEAN_RUN, NBK.ENV_NOTEBOOK, shapes.ENV_COLLECT, "JPY_SESSION_NAME", "CARTOAGENT_RUNBOOK"):
        monkeypatch.delenv(name, raising=False)
    return workspace


@pytest.fixture
def fx(quiet_env):
    """The Runbook `toy` on the Report route, its Report notebook not yet run (no session needed to make it)."""
    return S.fixture_summary(quiet_env / "personal")


@pytest.fixture
def session():
    pytest.importorskip("nbclient")
    pytest.importorskip("ipykernel")


def tree(folder, skip=()):
    """{relative path: sha256} of every file under a folder."""
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file() and p.relative_to(folder).as_posix() not in skip}


def set_status(fx, claim_id, status):
    words = yaml.safe_load(fx.claims.read_text())
    next(c for c in words["claims"] if c["id"] == claim_id)["status"] = status
    fx.claims.write_text(yaml.safe_dump(words, sort_keys=False, allow_unicode=True))


def lines_of(err):
    return [line.rstrip() for line in err.splitlines()]


# ------------------------------------------------------------------------------------------------ help

@pytest.mark.parametrize("sub", ["export", "convert"])
def test_help(sub, capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["report", sub, "--help"])
    assert e.value.code == 0
    text = capsys.readouterr().out
    assert "--runbook" in text and "claims.yaml" in text


def test_there_is_no_recheck_command_and_the_help_asks_for_no_approval(capsys):
    """ADR 0024: `report export` always writes the Report. `report recheck` is gone, and nothing in the help of
    the group speaks of a Draft report, of reading claims again, or of an approval."""
    with pytest.raises(SystemExit) as e:
        cli.main(["report", "recheck", "--runbook", "toy", "--all", "--note", "x"])
    assert e.value.code == 2 and "invalid choice: 'recheck'" in capsys.readouterr().err
    said = ""
    for args in (["report", "--help"], ["report", "export", "--help"], ["report", "check", "--help"]):
        with pytest.raises(SystemExit):
            cli.main(args)
        said += " ".join(capsys.readouterr().out.split()) + " "
    low = said.lower()
    for word in ("recheck", "re-check", "draft report", "is a draft", "pending", "claims.checked.json", "approve"):
        assert word not in low, word
    assert "nothing waits for an approval" in low
    # --strict has an honest meaning, said in its help
    assert ("--strict exit 4 when the export warns that something behind the Report is not in order" in said
            and "The page is still written." in said)


# ------------------------------------------------------------------------------------------------ the route

def test_old_layout_runbook_behaves_as_before_and_export_names_convert(checkout, run):
    code, res, _ = run("runbook", "new", "rb-one", "--dataset", "kid=some-dataset-id")
    assert code == 0, res
    from helpers import earlier_layout
    folder = earlier_layout.make(checkout.parent / "ws" / "personal" / "rb-one")
    # neither file: export says how to start a Report
    code, res, _ = run("report", "export", "--runbook", "rb-one")
    assert code == 4 and "notebook new --report" in res["message"]
    spec = folder / "summary" / "report.yaml"
    spec.parent.mkdir(exist_ok=True)
    spec.write_text(yaml.safe_dump({"title": "rb: findings", "round": 1, "date": "2026-11-03",
                                    "summary": "Nothing yet.",
                                    "claims": [{"id": "c1", "title": "A claim", "status": "open",
                                                "statement": "Open."}]}))
    code, res, _ = run("report", "check", "--runbook", "rb-one")
    assert code == 0 and res["result"]["spec"] == str(spec) and res["result"]["n_claims"] == 1
    code, res, _ = run("report", "build", "--runbook", "rb-one")
    assert code == 0 and res["result"]["html"] == str(folder / "summary" / "report.html")
    assert (folder / "summary" / "report.html").is_file() and not (folder / "summary" / "results").exists()
    code, res, _ = run("report", "export", "--runbook", "rb-one")
    assert code == 4 and "report build" in res["message"] and "report convert" in res["message"]
    assert not (folder / "summary" / "cache").exists() and not (folder / "summary" / "claims.checked.json").exists()


def test_stand_in_runbook_behaves_as_before_and_export_names_convert(quiet_env, run):
    old = S.fixture_spec(quiet_env / "personal")
    code, res, _ = run("report", "check", "--runbook", "toy")
    assert code == 0 and res["result"]["spec"] == str(old.spec) and res["result"]["n_numbers"] == len(S.NUMBERS)
    assert "pending" not in res["result"]
    code, res, _ = run("report", "build", "--runbook", "toy")
    assert code == 0 and res["result"]["html"] == str(old.summary / "report.html")
    assert (old.summary / "report.html").is_file()
    before = tree(old.root)
    code, res, _ = run("report", "export", "--runbook", "toy")
    assert code == 4 and "report build" in res["message"] and "cartoagent report convert" in res["message"]
    assert tree(old.root) == before


ONLY_EXPORT = ("nothing was written: the Report of this Runbook is written only by `cartoagent report export "
               "--runbook toy`, which runs its notebooks and checks every number against them. Run that command; "
               "if it stops, tell the user what it says.")
FROM_NOTEBOOKS = ("nothing was written: this Runbook has notebooks, so its Report is written from them by "
                  "`cartoagent report export --runbook toy`, which runs them and checks every number against them. "
                  "A page of `cartoagent report {command}` would check no notebook. Start the Report with "
                  "`cartoagent notebook new --report --runbook toy`, then run `cartoagent report export --runbook "
                  "toy`.")


def test_converted_runbook_build_never_writes_into_its_summary_folder(fx, run, tmp_path):
    before = tree(fx.root)
    code, res, _ = run("report", "build", "--runbook", "toy")
    assert code == 4 and res["message"] == ONLY_EXPORT
    assert tree(fx.root) == before
    # a report.yaml given by path is still checked as a spec, also inside this Runbook
    spec = fx.summary / "report.yaml"
    spec.write_text(yaml.safe_dump(S.spec_dict(), sort_keys=False, allow_unicode=True))
    code, res, _ = run("report", "check", spec)
    assert code == 0 and res["result"]["spec"] == str(spec) and "pending" not in res["result"]
    # building it is refused wherever in summary/ the page would go: by default, at the place of the Report,
    # under another name, and with a spec that lies outside the Runbook
    before = tree(fx.root)
    outside = tmp_path / "elsewhere" / "local-render.yaml"
    outside.parent.mkdir()
    outside.write_text(yaml.safe_dump(dict(S.spec_dict(), base=str(fx.root)), sort_keys=False, allow_unicode=True))
    report = shapes.files(fx.root)["html"]
    for args in ([spec], [spec, "--out", report], [spec, "--runbook", "toy", "--out", fx.summary / "results" / "x.html"],
                 [outside, "--out", report], [outside, "--runbook", "toy"]):
        code, res, _ = run("report", "build", *args)
        assert code == 4 and res["message"] == ONLY_EXPORT, args
        assert "anyway" not in res["message"] and "--out" not in res["message"]     # no way around is named
    assert tree(fx.root) == before and not report.exists()
    # outside the Runbook's summary/ the spec is built as before
    page = tmp_path / "elsewhere" / "page.html"
    code, res, _ = run("report", "build", spec, "--out", page)
    assert code == 0 and res["result"]["html"] == str(page) and page.is_file()
    assert not report.exists() and not shapes.files(fx.root)["old_pending"].exists()


def test_runbook_with_notebooks_and_no_claims_file_gets_no_page_from_init_or_build(fx, run, tmp_path):
    """Notebooks and neither summary/claims.yaml nor summary/report.yaml: `report init` and `report build` would
    make a page that checks no notebook, so both stop and name the command that starts the Report."""
    shapes.files(fx.root)["claims"].unlink()
    assert shapes.route(fx.root) is None
    spec = fx.summary / "report.yaml"
    before = tree(fx.root)
    for args in (["init", "--runbook", "toy"], ["init", "--out", spec], ["init", "--runbook", "toy", "--force"]):
        code, res, _ = run("report", *args)
        assert code == 4 and res["message"] == FROM_NOTEBOOKS.format(command="init"), args
    code, res, _ = run("report", "build", "--runbook", "toy")
    assert code == 4 and res["message"] == FROM_NOTEBOOKS.format(command="build")
    outside = tmp_path / "elsewhere" / "local-render.yaml"
    outside.parent.mkdir()
    outside.write_text(yaml.safe_dump(dict(S.spec_dict(), base=str(fx.root)), sort_keys=False, allow_unicode=True))
    for args in ([outside, "--runbook", "toy"], [outside, "--out", fx.summary / "report.html"],
                 [outside, "--out", fx.summary / "results" / "x.html"]):
        code, res, _ = run("report", "build", *args)
        assert code == 4 and res["message"] == FROM_NOTEBOOKS.format(command="build"), args
    assert tree(fx.root) == before and not spec.exists()
    # a spec outside the Runbook's summary/ is written, checked and built outside it as before
    own = tmp_path / "elsewhere" / "report.yaml"
    code, res, _ = run("report", "init", "--out", own)
    assert code == 0 and own.is_file()
    code, res, _ = run("report", "check", outside)
    assert code == 0 and res["result"]["spec"] == str(outside)
    page = tmp_path / "elsewhere" / "page.html"
    code, res, _ = run("report", "build", outside, "--out", page)
    assert code == 0 and res["result"]["html"] == str(page) and page.is_file()
    assert tree(fx.root) == before


def test_check_with_a_notebook_that_was_never_run_says_nothing_was_checked(fx, run):
    panel = fx.root / "items/01-panel/notebooks/01-panel.ipynb"
    S.NB.clear_outputs(panel)
    panel.with_name("01-panel.run.json").unlink()
    before = tree(fx.root)
    code, res, _ = run("report", "check", "--runbook", "toy")
    assert code == 4 and res["message"] == (
        "nothing was checked: 1 notebook was never run, so the Report would rest on results no notebook made: "
        "items/01-panel/notebooks/01-panel.ipynb. Run: cartoagent notebook run --out-of-date --all --runbook toy, "
        "then cartoagent report check --runbook toy")
    assert tree(fx.root) == before


def test_export_with_a_notebook_that_was_never_run_exits_4_and_writes_no_page(fx, run):
    panel = fx.root / "items/01-panel/notebooks/01-panel.ipynb"
    S.NB.clear_outputs(panel)
    panel.with_name("01-panel.run.json").unlink()
    before = tree(fx.root)
    code, res, _ = run("report", "export", "--runbook", "toy")
    assert code == 4 and res["message"] == (
        "no page was written: 1 notebook was never run, so the Report would rest on results no notebook made: "
        "items/01-panel/notebooks/01-panel.ipynb. Run: cartoagent notebook run --out-of-date --all --runbook toy, "
        "then cartoagent report export --runbook toy")
    assert tree(fx.root) == before


def test_export_needs_a_runbook(checkout, run, monkeypatch):
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    for sub in (["export"], ["convert"]):
        code, res, _ = run("report", *sub)
        assert code == 4 and "--runbook" in res["message"], sub


# ------------------------------------------------------------------------------------------------ convert

def test_convert_writes_the_two_files_and_a_dry_run_writes_nothing(quiet_env, run):
    old = S.fixture_spec(quiet_env / "personal")
    before = tree(old.root)
    code, res, err = run("--dry-run", "report", "convert", "--runbook", "toy")
    assert code == 0, res
    r = res["result"]
    assert r["written"] is False and r["dry_run"] is True and tree(old.root) == before
    assert shapes.claims_problems(yaml.safe_load(r["claims_yaml"])) == [] and r["cells"]
    assert r["counts"]["numbers"] == len(S.NUMBERS) and r["counts"]["claims"] == len(S.CLAIMS)
    assert "would write" in err

    code, res, err = run("report", "convert", "--runbook", "toy")
    assert code == 0, res
    r = res["result"]
    f = shapes.files(old.root)
    assert r["written"] is True and r["claims"] == str(f["claims"]) and r["notebook"] == str(f["notebook"])
    assert "claims_yaml" not in r and f["claims"].is_file() and shapes.route(old.root) == "report"
    after = tree(old.root)
    assert after["summary/report.yaml"] == before["summary/report.yaml"]
    assert {k for k in after if after[k] != before.get(k)} == {"summary/claims.yaml",
                                                               "summary/notebooks/summary.ipynb"}
    assert "report export" in err and f"{len(S.NUMBERS)} numbers" in err
    # now on the Report route: build names export, and a second convert is refused
    code, res, _ = run("report", "build", "--runbook", "toy")
    assert code == 4 and "cartoagent report export" in res["message"]
    code, res, _ = run("report", "convert", "--runbook", "toy")
    assert code == 4 and "already" in res["message"]
    code, res, _ = run("report", "convert", "--runbook", "toy", "--figure", "no-equals-sign")
    assert code == 4 and "COPY=IMAGE" in res["message"]


# ------------------------------------------------------------------------------------------------ export and recheck

def test_the_first_export_writes_the_report_and_every_later_one_updates_it(fx, run, session):
    f = shapes.files(fx.root)

    # the first export: the Report, with nothing to do before or after it; --strict has nothing to object to
    code, res, err = run("report", "export", "--runbook", "toy", "--strict")
    assert code == 0, res
    r = res["result"]
    assert r["html"] == str(f["html"]) and f["html"].is_file() and r["problems"] == [] and r["round"] == 1
    assert not {"draft", "is_draft", "pending", "pending_file", "n_marked", "next", "next_steps"} & set(r)
    assert not f["old_draft"].exists() and not f["old_pending"].exists()
    assert not (fx.summary / "claims.checked.json").exists()
    said = lines_of(err)
    assert f"Report written: {f['html']}" in said and said[-1].startswith("Next: open it in a web browser")
    low = err.lower()
    for word in ("draft", "recheck", "re-check", "read again", "approv", "do not quote"):
        assert word not in low, word
    page = f["html"].read_text()
    assert "<title>toy: findings</title>" in page and "Not checked yet" not in page

    # the agent changes a claim, status and wording, and exports: the Report is updated at once, the command
    # says what changed, and the page shows it under Changes
    words = yaml.safe_load(fx.claims.read_text())
    words.pop("round", None)                  # no round named: an export with other content is a new round
    fx.claims.write_text(yaml.safe_dump(words, sort_keys=False, allow_unicode=True))
    code, res, _ = run("report", "export", "--runbook", "toy")
    assert code == 0 and res["result"]["round"] == 1 and res["result"]["what_changed"] == []
    set_status(fx, "c_red", "supported")
    words = yaml.safe_load(fx.claims.read_text())
    next(c for c in words["claims"] if c["id"] == "c_red")["statement"] += " It is about half."
    fx.claims.write_text(yaml.safe_dump(words, sort_keys=False, allow_unicode=True))
    code, res, err = run("report", "export", "--runbook", "toy")
    assert code == 0, res
    r = res["result"]
    assert r["html"] == str(f["html"]) and r["round"] == 2 and r["previous_round"] == 1 and r["problems"] == []
    assert len(r["what_changed"]) == 2 and "status partial -> supported" in r["what_changed"][0]
    assert "the statement was reworded" in r["what_changed"][1]
    said = lines_of(err)
    at = said.index("What changed since round 1:")
    assert said[at + 1:at + 3] == r["what_changed"] and at < said.index(f"Report written: {f['html']}")
    page = f["html"].read_text()
    assert "It is about half." in page and "Compared with round 1" in page and "status was Partial" in page
    # the same export once more: the same round, nothing changed since
    code, res, _ = run("report", "export", "--runbook", "toy")
    assert code == 0 and res["result"]["round"] == 2
    # `report check`: no page, and no error
    before = f["html"].read_bytes()
    code, res, err = run("report", "check", "--runbook", "toy")
    assert code == 0 and res["result"]["n_numbers"] == len(S.NUMBERS) and f["html"].read_bytes() == before
    assert "No page was written" in err and "findings pending" not in err


def test_a_missing_number_and_a_file_changed_by_hand_are_warnings_and_strict_exits_4(fx, run, session):
    f = shapes.files(fx.root)
    # what an earlier version left in the Runbook
    f["old_draft"].parent.mkdir(parents=True, exist_ok=True)
    f["old_draft"].write_text("<html>an old Draft report</html>")
    f["old_draft_record"].write_text("{}")
    left = fx.summary / "claims.checked.json"
    left.write_text(json.dumps({"format": "cartoagent claim checks", "format_version": 1, "removed": [],
                                "claims": {"c_size": {"checks": [{"by": "agent", "runbook": "another-runbook"}]}}}))
    table = fx.root / NB.TILE_TABLE
    rows = table.read_text().splitlines()
    table.write_text("\n".join(r for r in rows if not r.startswith("b\t")) + "\n")      # the row of red_b is gone
    code, res, err = run("report", "export", "--runbook", "toy")
    assert code == 0, res
    r = res["result"]
    # the page is the Report, with MISSING in it; the Draft of the earlier version is gone
    assert r["html"] == str(f["html"]) and "MISSING" in f["html"].read_text()
    assert not f["old_draft"].exists() and not f["old_draft_record"].exists()
    assert json.loads(left.read_text())["claims"]["c_size"]["checks"][0]["runbook"] == "another-runbook"
    kinds = {(p["kind"], p["what"]) for p in r["problems"]}
    assert ("number-gone", "red_b") in kinds and ("not-clean", NB.TILE_TABLE) in kinds
    gone = next(p for p in r["problems"] if p["kind"] == "number-gone")
    assert "c_red" in gone["claims"]
    # each warning is printed with the command that fixes it, typed as printed
    assert "could not be read" in err and "the page shows MISSING for it" in err
    assert "was changed by hand after its notebook made it" in err
    assert "cartoagent notebook run common/01-tiles/notebooks/01-tiles.ipynb --runbook toy" in err
    said = lines_of(err)
    assert f"Report written: {f['html']}" in said
    assert any("of the warnings above say" in line and "is not in order" in line for line in said)
    page = f["html"].read_text()
    warns = page[page.index('<div class="warns"'):page.index('<section id="claims">')]
    assert "could not be read" in warns and "changed by hand" in warns
    # `runbook check` says nothing about the record of re-checks an earlier version kept
    code, res, _ = run("runbook", "check", "toy")
    text = json.dumps(res)
    assert "claims.checked.json" not in text and "another-runbook" not in text

    # --strict: the same files, then exit code 4 with the page and the list
    f["html"].unlink()
    code, res, err = run("report", "export", "--runbook", "toy", "--strict")
    assert code == 4 and res["message"].startswith(f"Report written: {f['html']}")
    # the page was written: the usual lines are printed before the message
    assert "\n  round " in err
    assert "4 things behind it are not in order:" in res["message"]
    assert 'The number "tile b, red sum" could not be read' in res["message"]
    assert f"\n  - {NB.TILE_TABLE} was changed by hand after its notebook made it; run `cartoagent" in res["message"]
    assert res["message"].endswith("(--strict: the page was written; the exit code is 4 because of the above)")
    assert f["html"].is_file()
    # `report check` exits 4 for a number that cannot be read
    code, res, _ = run("report", "check", "--runbook", "toy")
    assert code == 4 and "number red_b" in res["message"]
