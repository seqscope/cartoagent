"""`cartoagent report export | recheck | convert`, and `report check` / `report build` in a Runbook whose words
are in summary/claims.yaml (the command; the library is covered by test_report_export.py, test_report_changes.py
and test_report_convert.py).

The Runbook is the fixture of tests/helpers/summary.py, put into the personal folder of a Workspace so that
`--runbook toy` finds it. Nothing is replaced: the Report notebook runs in a real session with the real cell
helper, and the findings come from the real cartoagent.report.changes. No network.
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

EXPORT_AGAIN = "report export --runbook toy` again"
NOTE = "Read again against the tiles table; the numbers are the ones quoted and the claim stands."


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


def checked(fx):
    path = shapes.files(fx.root)["checked"]
    return json.loads(path.read_text()) if path.is_file() else None


def set_status(fx, claim_id, status):
    words = yaml.safe_load(fx.claims.read_text())
    next(c for c in words["claims"] if c["id"] == claim_id)["status"] = status
    fx.claims.write_text(yaml.safe_dump(words, sort_keys=False, allow_unicode=True))


def lines_of(err):
    return [line.rstrip() for line in err.splitlines()]


# ------------------------------------------------------------------------------------------------ help

@pytest.mark.parametrize("sub", ["export", "recheck", "convert"])
def test_help(sub, capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["report", sub, "--help"])
    assert e.value.code == 0
    text = capsys.readouterr().out
    assert "--runbook" in text and "claims.yaml" in text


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
    for sub in ("export", "recheck"):
        args = ["--claim", "c1", "--note", NOTE] if sub == "recheck" else []
        code, res, _ = run("report", sub, "--runbook", "rb-one", *args)
        assert code == 4 and "report build" in res["message"] and "report convert" in res["message"], sub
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
    assert not report.exists() and not shapes.files(fx.root)["pending"].exists()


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
    for sub in (["export"], ["recheck", "--all", "--note", NOTE], ["convert"]):
        code, res, _ = run("report", *sub)
        assert code == 4 and "--runbook" in res["message"], sub


# ------------------------------------------------------------------------------------------------ recheck, no export

def test_recheck_with_no_export_before_it_stores_nothing(fx, run):
    before = tree(fx.root)
    code, res, _ = run("report", "recheck", "--runbook", "toy", "--claim", "c_size", "--note", NOTE)
    assert code == 4 and EXPORT_AGAIN in res["message"] and "nothing was stored" in res["message"]
    code, res, _ = run("report", "recheck", "--runbook", "toy")
    assert code == 4 and "--claim ID --note" in res["message"]
    assert tree(fx.root) == before and checked(fx) is None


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

def test_export_draft_recheck_export_then_a_status_changed_by_hand(fx, run, session):
    f = shapes.files(fx.root)

    # the first export: nothing was ever checked, so a Draft; --strict exits 4 after writing it
    code, res, err = run("report", "export", "--runbook", "toy", "--strict")
    assert code == 4 and "--strict" in res["message"]
    # the error starts with what it is about, the Draft
    assert res["message"].startswith(f"DRAFT report: {f['draft']}  (3 of 3 claims marked)")
    assert f["draft"].is_file() and f["pending"].is_file() and not f["html"].exists()
    shown = json.loads(f["pending"].read_text())
    assert shapes.pending_problems(shown) == []
    assert all([x["kind"] for x in c["findings"]] == ["never-checked"] for c in shown["claims"].values())
    assert list(shown["claims"]) == ["c_size", "c_red", "c_names", shapes.LEAD_ID]

    # a note is required, and each claim has its own
    kept = tree(fx.root)
    for args, said in ((["--claim", "c_size"], "has no note"),
                       (["--claim", "c_size", "--claim", "c_red", "--note", NOTE], "has no note"),
                       (["--note", NOTE], "no --claim"),
                       (["--claim", "c_size", "--note", "  "], "empty"),
                       (["--claim", "c_nope", "--note", NOTE], "no such claim"),
                       (["--removed", "c_size", "--note", NOTE], "taken out"),
                       (["--all"], "--all needs one --note")):
        code, res, _ = run("report", "recheck", "--runbook", "toy", *args)
        assert code == 4 and said in res["message"], (args, res["message"])
    assert tree(fx.root) == kept and checked(fx) is None

    # two commands after one export; no notebook is run (nothing but the record of re-checks changes)
    code, res, err = run("report", "recheck", "--runbook", "toy", "--claim", "c_size", "--note", NOTE)
    assert code == 0, res
    r = res["result"]
    assert r["file"] == str(f["checked"]) and r["by"] == "agent" and r["next"] == [
        "cartoagent report export --runbook toy"]
    assert [(c["claim"], c["by"], c["note"], c["status"]) for c in r["checked"]] == [
        ("c_size", "agent", NOTE, "supported")]
    assert r["checked"][0]["cleared"] == [{"kind": "never-checked", "what": "c_size", "was": None, "now": None}]
    assert "c_size  re-checked by the agent: never-checked  c_size" in lines_of(err)
    # the entry names the Runbook it was recorded in, so that a copy of the file elsewhere can be told
    assert json.loads(f["checked"].read_text())["claims"]["c_size"]["checks"][-1]["runbook"] == "toy"
    notes = fx.root / "notes.yaml"
    notes.write_text(yaml.safe_dump({"c_names": "Names table read again; still open."}))
    code, res, _ = run("report", "recheck", "--runbook", "toy", "--claim", "c_red", "--note", "Shares read again.",
                       "--claim", shapes.LEAD_ID, "--note", "Lead read again.", "--notes", notes)
    assert code == 0, res
    assert [c["claim"] for c in res["result"]["checked"]] == ["c_red", shapes.LEAD_ID, "c_names"]
    notes.unlink()
    assert tree(fx.root, skip=("summary/claims.checked.json",)) == kept
    stored = checked(fx)
    assert shapes.checked_problems(stored) == [] and list(stored["claims"]) == ["c_size", "c_red", "lead", "c_names"]
    entry = stored["claims"]["c_red"]["checks"][-1]
    assert entry["pending_key"] == shown["claims"]["c_red"]["key"] and entry["status"] == "partial"
    assert set(entry["numbers"]) == {"share_a", "red_a", "red_b"} and "flow" in entry["figures"]

    # a claim already re-checked has other findings now than the export showed
    code, res, _ = run("report", "recheck", "--runbook", "toy", "--claim", "c_size", "--note", NOTE)
    assert code == 4 and EXPORT_AGAIN in res["message"] and checked(fx) == stored

    # the next export is unmarked, and shows each note with who recorded it
    code, res, err = run("report", "export", "--runbook", "toy")
    assert code == 0, res
    r = res["result"]
    assert r["is_draft"] is False and r["draft"] is None and r["html"] == str(f["html"]) and r["next"] == []
    assert r["round"] == 1 and r["size_mb"] > 0 and isinstance(r["warnings"], list)
    assert r["pending"] == {"claims": {cid: [] for cid in shown["claims"]}, "report": []}
    out = lines_of(err)
    # the lines that matter are the last ones: the page, its round (no word about a round that is not kept)
    at = out.index(f"Report written: {f['html']}")
    assert out[at - 1] == "" and out[at + 1].strip().startswith("round 1; ") and "previous" not in out[at + 1]
    assert out[at + 2].startswith("Next: open it") and at + 3 == len(out)
    assert f["html"].is_file() and not f["draft"].exists()
    page = f["html"].read_text()
    assert NOTE in page and "Shares read again." in page and "DRAFT" not in page

    # a status changed by hand after the export: the re-check is refused until an export has shown it
    set_status(fx, "c_red", "supported")
    code, res, _ = run("report", "recheck", "--runbook", "toy", "--claim", "c_red", "--note", NOTE)
    assert code == 4 and EXPORT_AGAIN in res["message"] and "claims.yaml was changed" in res["message"]
    assert checked(fx) == stored

    code, res, err = run("report", "export", "--runbook", "toy")
    assert code == 0, res
    r = res["result"]
    assert r["is_draft"] is True and r["draft"] == str(f["draft"]) and r["html"] == str(f["html"])
    assert [(x["kind"], x["was"], x["now"]) for x in r["pending"]["claims"]["c_red"]] == [
        ("status-by-hand", "partial", "supported")]
    assert r["next"] == ['cartoagent report recheck --runbook toy --claim c_red --note "..."    '
                         '(after reading each claim again)']
    out = lines_of(err)
    at = out.index(f"DRAFT report written: {f['draft']} (the last Report is kept at {f['html']})")
    assert out[at - 1] == "" and out[at + 1].strip().startswith("1 of 3 Claims marked")
    last = out[at:]
    # what to do next is what the guide says: the agent reads the marked Claims again, or the user records
    # their own reading, which is stored and shown and does not turn the Draft into the Report
    assert any('"read the marked claims again and export the Report"' in line for line in last)
    assert any(line.strip() == 'cartoagent report recheck --claim c_red --by user --note "what I changed; the '
               'conclusion is unchanged" --runbook toy' for line in last)
    assert any("does not turn the Draft into the Report" in line for line in last)
    # no re-check line that a person would copy and that records the reading in the agent's name
    assert not [line for line in out if "report recheck" in line and "--by user" not in line]
    assert any(ln.strip().startswith("- The status of Claim ") and "is 'supported' and was 'partial'" in ln for ln in out)
    assert "c_red  status-by-hand" not in "\n".join(out)             # the ids and kinds are in --json
    assert "Newer results exist" in f["html"].read_text()

    # the user's re-check is stored and shown, and the Draft stays
    code, res, err = run("report", "recheck", "--runbook", "toy", "--claim", "c_red", "--note", "I agree.",
                         "--by", "user")
    assert code == 0, res
    assert res["result"]["checked"][0]["by"] == "user" and res["result"]["checked"][0]["cleared"] == []
    assert "does not turn the Draft into the Report: the Draft mark stays until the agent has re-checked" in err
    assert 'Ask the agent: "read the marked claims again and export the Report"' in err
    assert "without --by user" not in err          # no line that sends a person to record it in the agent's name
    assert checked(fx)["claims"]["c_red"]["checks"][-1]["by"] == "user"
    code, res, err = run("report", "export", "--runbook", "toy")
    assert code == 0 and res["result"]["is_draft"] is True
    assert any(ln.strip().startswith("- The status of Claim ") and "is 'supported' and was 'partial'" in ln for ln in lines_of(err))

    # `report check` here: the same findings, no page written; --strict exits 4 while something is pending
    pages = {k: v for k, v in tree(fx.root).items() if k.startswith("summary/results/")}
    code, res, err = run("report", "check", "--runbook", "toy", "--numbers")
    assert code == 0, res
    r = res["result"]
    assert r["is_draft"] is True and r["draft"] is None and r["n_numbers"] == len(S.NUMBERS)
    assert [x["kind"] for x in r["pending"]["claims"]["c_red"]] == ["status-by-hand"]
    assert [n["id"] for n in r["numbers"]] == list(S.NUMBERS)
    out = lines_of(err)
    assert sum(line.startswith("NUMBER\t") for line in out) == len(S.NUMBERS)
    assert any(line.startswith(f"NUMBER\tsize_a\t") and NB.TILE_TABLE in line for line in out)
    assert any(ln.strip().startswith("- The status of Claim ") and "is 'supported' and was 'partial'" in ln for ln in out) and "No page was written" in err
    assert {k: v for k, v in tree(fx.root).items() if k.startswith("summary/results/")} == pages
    assert "by the user" in f["draft"].read_text() and "I agree." in f["draft"].read_text()
    code, res, _ = run("report", "check", "--runbook", "toy", "--strict")
    assert code == 4 and "--strict" in res["message"]

    # the agent's re-check after that check, then the Report again
    code, res, _ = run("report", "recheck", "--runbook", "toy", "--all", "--note", "Status raised on purpose.")
    assert code == 0 and [c["claim"] for c in res["result"]["checked"]] == ["c_red"]
    code, res, _ = run("report", "export", "--runbook", "toy", "--strict")
    assert code == 0 and res["result"]["is_draft"] is False and not f["draft"].exists()
    assert "Newer results exist" not in f["html"].read_text()
    code, res, err = run("report", "recheck", "--runbook", "toy", "--all", "--note", NOTE)
    assert code == 0 and res["result"]["checked"] == [] and "Nothing is pending" in err


def test_recheck_cannot_clear_a_missing_number_or_a_file_changed_by_hand(fx, run, session):
    f = shapes.files(fx.root)
    table = fx.root / NB.TILE_TABLE
    rows = table.read_text().splitlines()
    table.write_text("\n".join(r for r in rows if not r.startswith("b\t")) + "\n")      # the row of red_b is gone
    code, res, err = run("report", "export", "--runbook", "toy")
    assert code == 0, res
    r = res["result"]
    assert r["is_draft"] is True and f["draft"].is_file() and "MISSING" in f["draft"].read_text()
    kinds = {cid: {x["kind"] for x in fs} for cid, fs in r["pending"]["claims"].items()}
    assert "number-gone" in kinds["c_red"] and "not-clean" in kinds["c_size"]
    # the command as printed runs something: alone, --out-of-date only lists and exits 3
    assert any(line.strip() == "cartoagent notebook run --out-of-date --all --runbook toy"
               for line in lines_of(err))
    kept = tree(fx.root)
    code, res, _ = run("report", "recheck", "--runbook", "toy", "--claim", "c_red", "--note", NOTE)
    assert code == 4 and "cannot clear" in res["message"] and "red_b" in res["message"]
    assert "nothing was stored" in res["message"]
    code, res, _ = run("report", "recheck", "--runbook", "toy", "--claim", "c_size", "--note", NOTE)
    assert code == 4 and "cannot clear" in res["message"]
    assert "`cartoagent notebook run --out-of-date --all --runbook toy`" in res["message"]
    code, res, _ = run("report", "recheck", "--runbook", "toy", "--all", "--note", NOTE)
    assert code == 4 and "nothing was stored" in res["message"]
    assert tree(fx.root) == kept and checked(fx) is None
    # `report check` exits 4 for a number that cannot be read
    code, res, _ = run("report", "check", "--runbook", "toy")
    assert code == 4 and "red_b" in res["message"]


def test_a_number_changed_after_the_export_cannot_be_recorded_as_checked(fx, run, session):
    code, res, _ = run("report", "export", "--runbook", "toy")
    assert code == 0 and res["result"]["is_draft"] is True
    table = fx.root / S.FLOW_TABLE
    text = table.read_text()
    share = next(line.split("\t") for line in text.splitlines() if line.startswith("a\t"))
    table.write_text(text.replace("\t".join(share), "\t".join(share[:-1] + ["0.912345"])))
    assert table.read_text() != text
    kept = tree(fx.root)
    code, res, _ = run("report", "recheck", "--runbook", "toy", "--claim", "c_red", "--note", NOTE)
    assert code == 4 and EXPORT_AGAIN in res["message"]
    assert tree(fx.root) == kept and checked(fx) is None


def test_a_claim_taken_out_is_noted_with_removed(fx, run, session):
    f = shapes.files(fx.root)
    assert run("report", "export", "--runbook", "toy")[0] == 0
    code, res, _ = run("report", "recheck", "--runbook", "toy", "--all", "--note", NOTE)
    assert code == 0 and len(res["result"]["checked"]) == 4
    code, res, _ = run("report", "export", "--runbook", "toy")
    assert code == 0 and res["result"]["is_draft"] is False

    # c_names is taken out of the words and of the Report notebook
    words = yaml.safe_load(fx.claims.read_text())
    words["claims"] = [c for c in words["claims"] if c["id"] != "c_names"]
    fx.claims.write_text(yaml.safe_dump(words, sort_keys=False, allow_unicode=True))
    NB.write_nb(fx.notebook, [c for i, c in enumerate(S.SUMMARY_CELLS)
                              if i not in (S.CELL_JUDGEMENT, S.CELL_CLAIMS[2])])
    code, res, err = run("report", "export", "--runbook", "toy")
    assert code == 0, res
    r = res["result"]
    assert [(x["kind"], x["what"]) for x in r["pending"]["report"]] == [("claim-removed", "c_names")]
    assert 'cartoagent report recheck --runbook toy --removed c_names --note "..."' in r["next"]
    said = lines_of(err)
    assert "The whole Report:" in said and any(ln.strip().startswith("- Claim c_names has stored re-checks") for ln in said)

    code, res, _ = run("report", "recheck", "--runbook", "toy", "--removed", "c_names", "--note", "Dropped.",
                       "--by", "user")
    assert code == 0 and res["result"]["removed"][0]["by"] == "user"
    code, res, _ = run("report", "export", "--runbook", "toy")
    assert code == 0 and [x["kind"] for x in res["result"]["pending"]["report"]] == ["claim-removed"]

    code, res, err = run("report", "recheck", "--runbook", "toy", "--removed", "c_names", "--note",
                         "The names are settled elsewhere; the claim was dropped on purpose.")
    assert code == 0, res
    assert [(e["id"], e["by"]) for e in res["result"]["removed"]] == [("c_names", "agent")]
    assert "c_names  noted by the agent as taken out on purpose" in lines_of(err)
    assert [e["by"] for e in checked(fx)["removed"]] == ["user", "agent"]
    code, res, _ = run("report", "export", "--runbook", "toy")
    assert code == 0 and res["result"]["is_draft"] is False and f["html"].is_file() and not f["draft"].exists()
