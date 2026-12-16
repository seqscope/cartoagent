"""cartoagent.report.changes: finding what is not in order behind a Report from disk (the warnings of an export,
ADR 0024), on the fixture of tests/helpers/summary.py.

The Report notebook's cells run as plain Python in a Clean run (no kernel), with the real cell helper, the real
cartoagent.report.claims and the real notebook status; nothing is replaced. `export` stands for the part of
`cartoagent report export` that removes the collected file and runs the Report notebook. A result that "its
notebook made again" is written by the test, and the stored hashes are brought in line (`remake`).
"""

import json

import pytest
import yaml

from cartoagent import nb as nbmod
from cartoagent import notebook as NBK
from cartoagent.notebook import hashing, runfile, status
from cartoagent.report import changes, collect, shapes
from cartoagent.report import claims as C
from helpers import notebooks as NB
from helpers import summary as S

SUMMARY_NB = "summary/notebooks/summary.ipynb"
FLOW_NB = "common/03-flow/notebooks/03-flow.ipynb"


# ------------------------------------------------------------------------------------------------ helpers

def export(fx):
    """What the export does before it looks for changes: remove the collected file and run the Report notebook
    in a Clean run that collects what can be collected."""
    mp = fx.mp
    (fx.summary / shapes.COLLECTED_FILE).unlink(missing_ok=True)
    mp.setenv(NBK.ENV_CLEAN_RUN, "1")
    mp.setenv(NBK.ENV_NOTEBOOK, str(fx.notebook))
    ns = {}
    for row in hashing.cells(fx.notebook):
        if row["type"] != "code":
            continue
        if "nb" in ns:
            ns["nb"]._cell(row["index"])
        exec(row["source"], ns)                        # noqa: S102 - the fixture's own cells
    runfile.finish_clean(fx.notebook, {"ok": True, "date": NB.CLEAN_DATE,
                                       "code_sha256": hashing.code_sha256(fx.notebook), "seconds": 1,
                                       "cartoagent": {"version": NB.__version__, "commit": None}})
    mp.delenv(NBK.ENV_CLEAN_RUN)
    return collected(fx)


def collected(fx):
    return json.loads((fx.summary / shapes.COLLECTED_FILE).read_text(encoding="utf-8"))


def find(fx, missing=None):
    found = changes.problems(fx.root, collected(fx), C.load(fx.claims), status.judge(fx.root), missing)
    for f in found:
        assert shapes.finding_problems(f) == [], f
    return found


def about(found, what):
    return [f for f in found if f["what"] == what]


def remake(fx, *rels):
    """These files were made again by their notebooks: bring the stored hashes of the run files, Records and
    item.json in line."""
    S.rehash(fx.root, rels)


def set_share(fx, text):
    """Write tile a's share in the flow table; returns the text that was there."""
    table = fx.root / S.FLOW_TABLE
    lines = table.read_text().splitlines()
    at = next(i for i, ln in enumerate(lines) if ln.startswith("a\t"))
    cells = lines[at].split("\t")
    was, cells[2] = cells[2], text
    lines[at] = "\t".join(cells)
    table.write_text("\n".join(lines) + "\n")
    return was


def edit_claims(fx, change):
    words = yaml.safe_load(fx.claims.read_text())
    change(words)
    fx.claims.write_text(yaml.safe_dump(words, sort_keys=False, allow_unicode=True))


def claim_of(words, cid):
    return next(c for c in words["claims"] if c["id"] == cid)


@pytest.fixture
def fx(tmp_path, monkeypatch):
    """The Runbook on the Report route, its Report notebook run once in a Clean run."""
    monkeypatch.chdir(tmp_path)                        # the helper changes the working folder: put it back after
    for name in (NBK.ENV_CLEAN_RUN, "JPY_SESSION_NAME", "CARTOAGENT_RUNBOOK"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(shapes.ENV_COLLECT, "1")
    monkeypatch.setattr(nbmod, "_display", lambda bundle, metadata=None, display_id=None, update=False: display_id)
    fx = S.fixture_summary(tmp_path)
    fx.mp = monkeypatch
    export(fx)
    return fx


# ------------------------------------------------------------------------------------------------ nothing to say

def test_a_runbook_in_order_has_nothing_to_warn_about(fx):
    assert find(fx) == []
    assert changes.__all__ == ["problems", "no_recorded_basis", "records_elsewhere"]
    for gone in ("pending", "state", "data_sha256", "not_compared"):
        assert not hasattr(changes, gone), gone


def test_the_record_of_re_checks_an_earlier_version_kept_is_never_read(fx):
    """summary/claims.checked.json: a file left in a Runbook is ignored, whatever it holds, and is not touched."""
    left = fx.summary / shapes.OLD_CHECKED_FILE
    for text in ("not JSON at all", json.dumps({"format": "cartoagent claim checks", "claims": {
            "c_gone": {"checks": [{"by": "agent", "runbook": "another"}]}}, "removed": []})):
        left.write_text(text)
        export(fx)
        assert find(fx) == [] and left.read_text() == text
    assert not hasattr(C, "load_checked") and not hasattr(C, "record_check")
    assert "checked" not in shapes.files(fx.root)


def test_rewording_a_claim_or_changing_its_status_is_no_warning_after_the_export(fx):
    """The agent writes the claims, wording and status included. Until the Report notebook has run again it is
    out of date, which the export itself cures; after it nothing is said."""
    def change(w):
        w["figures"]["panel"]["caption"] = "Both tiles, a on the left."
        size = claim_of(w, "c_size")
        size["title"] = "Both tiles are of one size"
        size["status"] = "partial"
        size["statement"] = "REWORDED. " + size["statement"]
        w["claims"].reverse()
        w["lead"] = "Of the red signal of the two tiles, tile a has {{num:share_a}}. See {{item:panel}}.\n"

    edit_claims(fx, change)
    stale = find(fx)                                   # the Report notebook reads claims.yaml: run it again
    assert [(f["kind"], f["what"], f["claims"]) for f in stale] == [("not-clean", SUMMARY_NB, [])]
    export(fx)
    assert find(fx) == []


def test_new_tool_version_and_exploration_notebook_are_not_findings(fx):
    path = runfile.path_of(fx.notebook)
    run = json.loads(path.read_text())
    run["clean"]["cartoagent"] = {"version": "0.0.0-older", "commit": None}
    path.write_text(json.dumps(run, indent=1) + "\n")
    NB.write_nb(fx.base.loose_nb, list(NB.LOOSE_CELLS) + ['nb.table("results/loose.tsv")\nprint("looked")'])
    judged = status.judge(fx.root)
    assert any(n.get("note") == "tool_changed" for n in judged["notes"])
    loose = next(r for r in judged["notebooks"] if r["notebook"] == fx.rel(fx.base.loose_nb))
    assert loose["exploration"] is True
    assert find(fx) == []



# ------------------------------------------------------------------------------------------------ a number

def test_number_whose_row_is_gone(fx):
    table = fx.root / S.FLOW_TABLE
    table.write_text("".join(ln for ln in table.read_text().splitlines(keepends=True) if not ln.startswith("a\t")))
    remake(fx, S.FLOW_TABLE)
    c = export(fx)
    assert c["numbers"]["share_a"]["display"] == "MISSING"
    spec, numbers, _ = collect.to_spec(fx.root, collected=c)
    missing = collect.missing_numbers(numbers)
    assert list(missing) == ["share_a"]
    found = find(fx, missing)
    (f,) = [x for x in found if x["kind"] == "number-gone"]
    assert f["what"] == "share_a" and f["now"] == "MISSING" and found[0] is f
    assert f["claims"] == ["c_red", shapes.LEAD_ID]                      # every text that quotes it
    assert "could not be read" in f["message"] and "the page shows MISSING for it" in f["message"]
    assert "reword what quotes it, then export again" in f["message"]
    # the Report notebook collected a missing number: it did not run clean
    assert [(x["kind"], x["claims"]) for x in about(found, SUMMARY_NB)] == [("not-clean", [])]
    # without the list of missing numbers nothing is said about the number
    assert [x for x in find(fx) if x["kind"] == "number-gone"] == []


# ------------------------------------------------------------------------------------------------ not clean

def test_file_changed_by_hand_is_named_with_the_claims_that_read_it(fx):
    table = fx.root / NB.TILE_TABLE
    lines = table.read_text().splitlines()
    cells = lines[1].split("\t")
    assert cells[0] == "a"
    cells[1], cells[2] = "99", str(int(cells[2]) + 1000)       # size_a and red_a as displayed both change
    lines[1] = "\t".join(cells)
    table.write_text("\n".join(lines) + "\n")
    c = export(fx)
    assert c["numbers"]["size_a"]["display"] == "99"
    found = find(fx)
    assert found and {f["kind"] for f in found} == {"not-clean"}
    (by_hand,) = about(found, NB.TILE_TABLE)
    assert "was changed by hand after its notebook made it" in by_hand["message"] and by_hand["now"] == "changed by hand"
    assert "run `cartoagent notebook run common/01-tiles/notebooks/01-tiles.ipynb` to make it again, then export " \
        "again" in by_hand["message"]
    assert "c_size" in by_hand["claims"]
    (flow,) = about(found, FLOW_NB)                             # the flow notebook reads the edited table
    assert "c_red" in flow["claims"] and flow["now"] == "is out of date"
    assert [f["claims"] for f in about(found, SUMMARY_NB)] == [[]]
    assert len({(f["kind"], f["what"], f["now"]) for f in found}) == len(found)        # each thing once


def test_notebook_out_of_date_names_the_claims_it_reaches(fx):
    cells = list(S.FLOW_CELLS)
    cells[S.FLOW_STEP] = cells[S.FLOW_STEP].replace('out="results/flow"', 'out="results/flow" ')
    NB.write_nb(fx.flow_nb, cells)                     # the step cell was edited and not run again
    found = find(fx)
    (flow,) = about(found, FLOW_NB)
    assert flow["kind"] == "not-clean" and flow["claims"] == ["c_red", shapes.LEAD_ID]
    assert flow["message"] == (f"the notebook {FLOW_NB} is out of date; run `cartoagent notebook run {FLOW_NB}` "
                               "(see `cartoagent notebook status`), then export again")
    assert [f["claims"] for f in about(found, SUMMARY_NB)] == [[]]       # it reads what the flow notebook makes
    # the files the flow notebook makes are not named a second time: the line about the notebook covers them
    assert not [f for f in found if f["what"].startswith("common/03-flow/results/")]


def test_display_item_that_is_not_verified(fx):
    path = fx.root / S.PANEL_ITEM
    item = json.loads(path.read_text())
    item["status"] = "unchecked"
    path.write_text(json.dumps(item, indent=2) + "\n")
    export(fx)
    (f,) = find(fx)
    assert (f["kind"], f["what"], f["now"]) == ("not-clean", "items/01-panel", "unchecked")
    assert f["claims"] == ["c_size", shapes.LEAD_ID]
    assert "run `cartoagent figures verify 01-panel`, then export again" in f["message"]


def test_a_file_below_a_changed_cell_is_never_said_to_come_from_an_edited_step():
    """The status gives `cause: "cell-above-changed"` for a file whose own cell nobody edited; the finding must
    not say that its step was edited."""
    nb = "common/01-tiles/notebooks/01-tiles.ipynb"
    rows = [{"path": "common/01-tiles/results/a.png", "detail": "step-edited", "made_by": nb,
             "cause": status.ABOVE_CHANGED, "cell": 9, "above": [7], "changed": [7]},
            {"path": "common/01-tiles/results/b.png", "detail": "step-edited", "made_by": nb}]
    _, not_good = changes._not_clean(None, {"results": rows})
    reason, maker, waits = not_good["common/01-tiles/results/a.png"]
    assert (reason, maker) == ("step-edited", nb) and "edited" not in waits["message"] + str(waits["now"])
    assert "has not been run since a cell above it changed" in waits["message"]
    assert f"run `cartoagent notebook run {nb}` to make it again, then export again" in waits["message"]
    _, _, edited = not_good["common/01-tiles/results/b.png"]
    assert "was made by a step that was edited since" in edited["message"]



# ------------------------------------------------------------------------------------------------ Judgement files

def test_a_judgement_older_than_its_basis_is_a_note_of_the_page_not_a_warning(fx):
    from cartoagent.report import export as E
    was = set_share(fx, "0.000000")
    set_share(fx, was[:-1] + ("1" if was[-1] != "1" else "2"))
    remake(fx, S.FLOW_TABLE)                           # the basis of the names table changes
    export(fx)
    assert find(fx) == []
    judged = status.judge(fx.root)
    (note,) = [n for n in E.page_notes(judged) if n.startswith(S.NAMES)]
    assert "older than what it was made from" in note and S.FLOW_TABLE in note


def test_a_judgement_with_no_record_of_its_basis_is_named(fx):
    """Without the Record of the command that made a Judgement file, a change of its evidence cannot be found:
    `no_recorded_basis` names the file and the claims that rest on it, and the export says so."""
    from cartoagent.report import export as E
    c = export(fx)
    words = C.load(fx.claims)
    assert changes.no_recorded_basis(fx.root, c, words) == {}             # the fixture's names table has its Record
    (fx.root / S.NAMES_RECORD).unlink()
    c = export(fx)
    assert changes.no_recorded_basis(fx.root, c, words) == {S.NAMES: ["c_names"]}
    spec = type("Spec", (), {"collected": collected(fx), "words": words})
    (line,) = E.no_basis_lines(fx.root, spec)
    assert line.startswith("1 saved file(s) that claim c_names rests on have no Record of what they were made from")
    assert S.NAMES in line and "nothing can say when the evidence" in line and "annotate apply --names-out" in line
    assert "Draft" not in line


def test_a_record_written_elsewhere_in_the_runbook_counts(fx):
    """`annotate apply --names-out` is typed in the shell, in the folder above the Runbook, and writes its Record
    beside the annotations: the folder of the Names table holds none, and the paths of the Record start at the
    folder the command was typed in. The Names table still has a Record of what it was made from, so the
    export does not say it has none."""
    import json
    from cartoagent.report import export as E
    words = C.load(fx.claims)
    rec = json.loads((fx.root / S.NAMES_RECORD).read_text())
    (fx.root / S.NAMES_RECORD).unlink()
    c = export(fx)
    assert [j["record"] for j in c["judgements"] if j["path"] == S.NAMES] == [None]     # none beside the table
    assert changes.no_recorded_basis(fx.root, c, words) == {S.NAMES: ["c_names"]}
    above = f"personal/{fx.root.name}/"
    rec.update(cwd=str(fx.root.parent.parent), outputs=[above + S.NAMES],
               inputs={"evidence": above + S.FLOW_TABLE, "evidence_sha256": rec["inputs"]["evidence_sha256"]})
    elsewhere = "common/annotate.annotations.provenance.json"
    (fx.root / elsewhere).write_text(json.dumps(rec))
    assert changes.records_elsewhere(fx.root) == {S.NAMES: elsewhere}
    assert changes.no_recorded_basis(fx.root, c, words) == {}
    spec = type("Spec", (), {"collected": c, "words": words})
    assert E.no_basis_lines(fx.root, spec) == []
    # a Record of a command that writes no Judgement, or one that stores no input with its hash, does not count
    (fx.root / elsewhere).write_text(json.dumps(dict(rec, argv=["cartoagent", "composition"])))
    assert changes.no_recorded_basis(fx.root, c, words) == {S.NAMES: ["c_names"]}
    (fx.root / elsewhere).write_text(json.dumps(dict(rec, inputs={"evidence": above + S.FLOW_TABLE})))
    assert changes.no_recorded_basis(fx.root, c, words) == {S.NAMES: ["c_names"]}


def test_the_note_about_a_file_with_no_record_can_be_followed(fx):
    """What remains of the note says that nothing has to be run again, and names commands that are typed in a
    terminal: it never sends the reader to a notebook, which refuses those commands."""
    from cartoagent.report import export as E
    words = C.load(fx.claims)
    (fx.root / S.NAMES_RECORD).unlink()
    spec = type("Spec", (), {"collected": export(fx), "words": words})
    (line,) = E.no_basis_lines(fx.root, spec)
    assert line.endswith(
        "So nothing can say when the evidence behind such a file has changed since it was written. Nothing has to "
        "be run again for this, and a file written by hand has no Record. A Names table or "
        "a verdicts table gets its Record from the command that writes it, typed in a terminal and not in a "
        "notebook cell (names: `cartoagent annotate apply --names-out`; verdicts: `cartoagent annotate verify "
        "--merge`); keep the Record that command writes beside its other results.")
    assert "run its notebook" not in line and "notebook run" not in line
    assert E.no_basis_short(line)[2] == f"Nothing to do now. The file: {S.NAMES}."
