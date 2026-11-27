"""The `cartoagent notebook` commands (status, run, show, graph, new, backup), through `--json`: the payloads,
the exit codes 0 / 3 / 4, and what a run changes on disk. The first part needs no session (run files come from
`write_runfile`); the tests at the end start one and need the notebook extra. No network, no Dataset.
"""

import json
import textwrap

import pytest

from cartoagent import notebook as NBK
from cartoagent.notebook import backup as B
from cartoagent.notebook import layout
from helpers import notebooks as NB

TILES = "common/01-tiles/notebooks/01-tiles.ipynb"
LOOSE = "common/02-loose/notebooks/02-loose.ipynb"
PANEL = "items/01-panel/notebooks/01-panel.ipynb"
DECL = "from cartoagent.nb import notebook\n\nnb = notebook(needs=[], makes=[])"
STOP_SCRIPT = textwrap.dedent('''\
    """Stop the way a cartoagent command does when it needs a decision."""
    import json
    import sys

    print(json.dumps({"ok": False, "command": "info", "exit_code": 3, "error": "AmbiguousError",
                      "message": "the Dataset has 2 Samples: say which one", "choices": ["--sample a", "--sample b"]}))
    sys.exit(3)
    ''')


def _isolate(monkeypatch, workspace):
    monkeypatch.chdir(workspace)
    for name in (NBK.ENV_CLEAN_RUN, NBK.ENV_NOTEBOOK, "JPY_SESSION_NAME", "CARTOAGENT_RUNBOOK"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def fx(checkout, workspace, monkeypatch):
    """The small notebook Runbook with every result and run file written without a session (all up to date), as
    a personal Runbook of an isolated Workspace."""
    _isolate(monkeypatch, workspace)
    return NB.fixture_runbook(workspace / "personal", made=True)


@pytest.fixture
def unrun(checkout, workspace, monkeypatch):
    """The same Runbook, never run; for the tests that start a session."""
    pytest.importorskip("nbclient")
    pytest.importorskip("ipykernel")
    _isolate(monkeypatch, workspace)
    return NB.fixture_runbook(workspace / "personal", made=False)


def edit_tiles_step(fx):
    """Change the step cell of the tiles notebook (another size), so what it made is no longer current. As in
    an editor, the outputs of the last run stay in the file: the notebook is out of date, not without outputs."""
    cells = list(NB.TILES_CELLS)
    cells[NB.TILES_STEP] = cells[NB.TILES_STEP].replace("size=SIZE", "size=SIZE + 1")
    NB.store_outputs(NB.write_nb(fx.tiles_nb, cells))


# ================================================================ status

def test_status_payload_and_the_ways_to_name_the_runbook(fx, run_json, monkeypatch):
    code, out = run_json("notebook", "status", "--runbook", str(fx.root))
    assert code == 0 and out["ok"] is True and out["command"] == "notebook status"
    st = out["result"]
    assert NBK.status_problems(st) == []
    assert st["runbook"] == "toy" and st["clean"] is True and st["out_of_date"] == []
    assert [n["notebook"] for n in st["notebooks"]] == [TILES, LOOSE, PANEL]
    assert [n["primary"] for n in st["notebooks"]] == ["up-to-date"] * 3
    assert st["run_order"] == [TILES, LOOSE, PANEL]
    by = {n["notebook"]: n for n in st["notebooks"]}
    assert by[LOOSE]["exploration"] is True and by[TILES]["required"] is True
    assert by[TILES]["needed_by"] == [PANEL]
    assert {r["path"]: r["category"] for r in st["results"]}[NB.TILE_TABLE] == "up-to-date"
    # by name (a personal Runbook of the Workspace), by $CARTOAGENT_RUNBOOK, and from a folder inside it
    assert run_json("notebook", "status", "--runbook", "toy")[1]["result"] == st
    monkeypatch.setenv("CARTOAGENT_RUNBOOK", "toy")
    assert run_json("notebook", "status")[1]["result"] == st
    monkeypatch.delenv("CARTOAGENT_RUNBOOK")
    code, out = run_json("notebook", "status")
    assert code == 4 and "--runbook" in out["message"]
    monkeypatch.chdir(fx.panel / "notebooks")
    assert run_json("notebook", "status")[1]["result"] == st
    # named notebooks: a unit name or a path; only their rows and the results of their units
    code, out = run_json("notebook", "status", "01-panel", "--runbook", str(fx.root))
    assert code == 0 and [n["notebook"] for n in out["result"]["notebooks"]] == [PANEL]
    assert all(r["path"].startswith("items/01-panel/") for r in out["result"]["results"])
    code, out = run_json("notebook", "status", "no-such", "--runbook", str(fx.root))
    assert code == 4 and "no notebook 'no-such'" in out["message"]
    # the Runbook folder (or its name) where a notebook is expected: the message says to use --runbook
    for text in (str(fx.root), fx.root.name):
        code, out = run_json("notebook", "status", text, "--runbook", str(fx.root))
        assert code == 4 and "is a Runbook, not a notebook" in out["message"] and "--runbook" in out["message"]
        assert "Its notebooks" not in out["message"]


def test_status_strict_exits_4_when_not_clean(fx, run_json, capsys):
    root = str(fx.root)
    assert run_json("notebook", "status", "--strict", "--runbook", root)[0] == 0
    edit_tiles_step(fx)
    code, out = run_json("notebook", "status", "--runbook", root)
    assert code == 0 and out["result"]["clean"] is False
    assert out["result"]["out_of_date"] == [TILES, PANEL]
    by = {n["notebook"]: n for n in out["result"]["notebooks"]}
    assert by[TILES]["primary"] == "edited" and by[PANEL]["out_of_date"] is True
    code, out = run_json("notebook", "status", "--strict", "--runbook", root)
    assert code == 4 and out["error"] == "UserFixableError" and TILES in out["message"]
    assert out["result"]["clean"] is False and NBK.status_problems(out["result"]) == []
    # an exploration notebook never makes the Runbook not clean; --strict stays about the whole Runbook
    code, out = run_json("notebook", "status", "02-loose", "--strict", "--runbook", root)
    assert code == 4 and [n["notebook"] for n in out["result"]["notebooks"]] == [LOOSE]


def _status_text(capsys, *args):
    from cartoagent import cli
    capsys.readouterr()
    with pytest.raises(SystemExit) as e:
        cli.main(["notebook", "status", *args])
    return e.value.code, capsys.readouterr().out


def test_status_of_a_notebook_never_run_says_so_and_is_not_ready_to_hand_over(checkout, workspace, monkeypatch,
                                                                              run_json, capsys):
    """A notebook written and never run is not "edited since its results were made": it has none. The last
    line and `hand_over` say that the Runbook is not ready; plain status still exits 0, --strict 4."""
    _isolate(monkeypatch, workspace)
    fx = NB.fixture_runbook(workspace / "personal", made=False)
    code, text = _status_text(capsys, "--runbook", "toy")
    assert code == 0
    assert f"  {TILES}: never run [out of date]" in text and f"  {PANEL}: never run [out of date]" in text
    assert "edited since its results were made" not in text
    assert ("      this notebook was never run as a whole, so its file holds no outputs (4 code cells). Run: "
            "cartoagent notebook run 01-tiles --runbook toy") in text
    assert "has not been run yet" not in text               # one sentence for one cause
    # a notebook that nothing reads is never run too, and counts: no notebook may stay without outputs
    assert f"  {LOOSE}: never run [out of date; exploration: nothing reads it]" in text
    assert "may stay" not in text
    assert text.rstrip().splitlines()[-1] == (
        "Not ready to hand over: 3 notebooks do not hold the outputs of a run. Run: cartoagent notebook run --out-of-date --all "
        "--runbook toy")
    code, out = run_json("notebook", "status", "--runbook", "toy")
    assert code == 0 and NBK.status_problems(out["result"]) == []
    hand = out["result"]["hand_over"]
    assert hand["ready"] is False and hand["no_outputs"] == [TILES, LOOSE, PANEL]   # the exploration one too
    assert hand["never_run"] == [TILES, LOOSE, PANEL]
    assert hand["command"] == "cartoagent notebook run --out-of-date --all --runbook toy"
    assert hand["why"][TILES].startswith("this notebook was never run as a whole, so its file holds no outputs")
    assert [n["primary"] for n in out["result"]["notebooks"]] == ["edited"] * 3            # the keys stay
    code, out = run_json("notebook", "status", "--strict", "--runbook", "toy")
    assert code == 4 and out["result"]["hand_over"]["ready"] is False
    # the graph uses the same words
    code, out = run_json("notebook", "graph", "--runbook", "toy")
    assert {n["state_text"] for n in out["result"]["nodes"]} == {"never run"}, out
    assert fx.tiles_nb.is_file()


def test_status_up_to_date_without_stored_outputs_is_not_ready_to_hand_over(fx, run_json, capsys):
    root = str(fx.root)
    code, out = run_json("notebook", "status", "--runbook", root)
    assert out["result"]["hand_over"] == {"ready": True, "no_outputs": [], "never_run": [], "why": {},
                                          "run_elsewhere": {}, "command": None}
    code, text = _status_text(capsys, "--runbook", root)
    assert "hand over" not in text and text.rstrip().endswith("Nothing to run: every notebook is up to date.")
    # outputs cleared in an editor: the code is as it was, so nothing is out of date, and the file shows nothing
    NB.clear_outputs(fx.tiles_nb)
    code, out = run_json("notebook", "status", "--runbook", root)
    st = out["result"]
    assert code == 0 and st["clean"] is True and st["out_of_date"] == []
    assert st["hand_over"]["ready"] is False and st["hand_over"]["no_outputs"] == [TILES]
    assert st["hand_over"]["never_run"] == []           # a run of the whole notebook is on record
    # always the one command: it also runs a notebook that is up to date and holds no outputs
    one = "cartoagent notebook run --out-of-date --all --runbook toy"
    assert st["hand_over"]["command"] == one
    code, text = _status_text(capsys, "--runbook", root)
    assert code == 0 and "Nothing to run" not in text
    assert f"  {TILES}: up to date" in text
    assert ("      cells 1, 2, 3, 4 hold no stored output. This happens when cells were run one at a time, when a cell was added after the last run, when "
            "the notebook was run with --no-save, or when the outputs were cleared in an editor. Run the whole "
            "notebook: cartoagent notebook run 01-tiles --runbook toy") in text
    assert text.rstrip().splitlines()[-1] == f"Not ready to hand over: 1 notebook does not hold the outputs of a run. Run: {one}"
    # --strict: exit 4 for this too; and it is about the whole Runbook whatever notebook is named
    for names in ([], ["01-panel"]):
        code, out = run_json("notebook", "status", "--strict", *names, "--runbook", root)
        assert code == 4 and out["error"] == "UserFixableError"
        assert out["message"] == (f"the Runbook toy is not ready to hand over: 1 notebook does not hold the outputs of a run "
                                  f"({TILES}). Run: {one}")
        assert out["result"]["hand_over"]["no_outputs"] == [TILES]
    # a notebook that nothing reads counts in the same way
    NB.clear_outputs(fx.loose_nb)
    code, out = run_json("notebook", "status", "--strict", "--runbook", root)
    assert code == 4 and out["result"]["hand_over"]["no_outputs"] == [TILES, LOOSE]
    assert out["result"]["hand_over"]["command"] == one


def test_status_gives_a_run_with_no_save_its_own_reason(fx, run_json, capsys):
    """The run is on record, its outputs are not in the file: said so, not as "no run on record"."""
    root = str(fx.root)
    rf = fx.tiles_nb.with_name("01-tiles.run.json")
    obj = json.loads(rf.read_text())
    obj["clean"]["outputs_saved"] = False
    rf.write_text(json.dumps(obj))
    code, text = _status_text(capsys, "--runbook", root)
    assert code == 0
    assert ("      the last run of this notebook did not store its outputs (it was run with --no-save, or the "
            "file was changed while it ran), so the file shows older outputs. Run: cartoagent notebook run "
            "01-tiles --runbook toy") in text
    assert "no run of the whole notebook is on record" not in text
    code, out = run_json("notebook", "status", "--strict", "--runbook", root)
    assert code == 4 and out["result"]["hand_over"]["no_outputs"] == [TILES]


def test_status_of_an_edited_notebook_is_out_of_date_and_not_without_outputs(fx, run_json, capsys):
    """Run as a whole, all outputs in the file, then edited: "out of date", which --strict refuses as not
    clean. It is never said to hold no outputs."""
    root = str(fx.root)
    edit_tiles_step(fx)
    code, out = run_json("notebook", "status", "--runbook", root)
    assert out["result"]["hand_over"] == {"ready": True, "no_outputs": [], "never_run": [], "why": {},
                                          "run_elsewhere": {}, "command": None}
    code, text = _status_text(capsys, "--runbook", root)
    assert "hold the outputs" not in text and "no outputs" not in text and "hand over" not in text
    assert f"  {TILES}: notebook edited since its results were made [out of date]" in text
    code, out = run_json("notebook", "status", "--strict", "--runbook", root)
    assert code == 4 and out["message"].startswith("the Runbook toy is not clean: ")
    # an exploration notebook may stay out of date: said so, in words that are true of it
    fx2 = NB.fixture_runbook(fx.root.parent, made=True, name="toy2")
    NB.store_outputs(NB.write_nb(fx2.loose_nb, [NB.LOOSE_CELLS[0], NB.LOOSE_CELLS[1].replace("n=3", "n=4")]))
    code, text = _status_text(capsys, "--strict", "--runbook", str(fx2.root))
    assert code == 0 and text.rstrip().splitlines()[-1] == (
        "Nothing has to be run: every notebook that another notebook or the Report reads is up to date. (A "
        "notebook marked \"exploration: nothing reads it\" may stay out of date: its file still holds the outputs "
        "of its last run.)")


def test_status_calls_a_notebook_never_run_when_only_single_cells_were_tried(fx, capsys):
    """Step entries in the run file from cells run on their own, no numbered cell, no run of the whole
    notebook: the label is "never run", whatever the status of its own code says."""
    NB.write_runfile(fx.tiles_nb, [{"cell": NB.TILES_STEP, "command": "python scripts/tiles.py",
                                    "record": "common/01-tiles/results/tiles.provenance.json",
                                    "reads": ["common/01-tiles/scripts/tiles.py"],
                                    "writes": [NB.TILE_A, NB.TILE_B, NB.TILE_TABLE]}], clean=False)
    NB.clear_outputs(fx.tiles_nb)
    code, text = _status_text(capsys, "--runbook", str(fx.root))
    line = next(x for x in text.splitlines() if x.startswith(f"  {TILES}:"))
    assert line.startswith(f"  {TILES}: never run"), line
    assert "edited since its results were made" not in text


def test_status_text_has_one_line_per_notebook_and_per_file(fx, capsys):
    from cartoagent import cli
    edit_tiles_step(fx)
    (fx.tiles / "results" / "stray.txt").write_text("x\n")
    with pytest.raises(SystemExit) as e:
        cli.main(["notebook", "status", "--files", "--runbook", str(fx.root)])
    text = capsys.readouterr().out
    assert e.value.code == 0
    first, second = text.splitlines()[:2]
    # counted as the Front page counts, with the folder the answer is about
    assert first == "Runbook toy: 0 of 2 notebooks up to date (1 more that nothing reads)"
    assert second == f"Runbook folder: {fx.root}"
    assert ": clean" not in text and "not clean" not in text
    assert f"  {TILES}: notebook edited since its results were made [out of date]" in text
    assert f"  {LOOSE}: up to date [exploration: nothing reads it]" in text
    assert "common/01-tiles/results/stray.txt: a result no notebook makes" in text
    assert "cartoagent notebook run --out-of-date --all" in text


def test_status_says_each_state_in_plain_words_with_the_command(fx, run_json, capsys):
    """The words a person reads hold no key of the JSON (`not-run-clean`, `needs-not-ready`, `declared_not_read`,
    `run clean: no`); each reason is a sentence and, where there is something to do, gives the command."""
    pytest.importorskip("nbclient")
    pytest.importorskip("ipykernel")
    from cartoagent import cli
    from cartoagent.commands._notebook import status as ST
    root = str(fx.root)
    code, out = run_json("notebook", "run", "--all", "--runbook", root)
    assert code == 0, out
    with pytest.raises(SystemExit):
        cli.main(["notebook", "status", "--runbook", root])
    text = capsys.readouterr().out
    assert "that counts" not in text
    assert text.rstrip().endswith("Nothing to run. The lines above say what else needs a look.")   # the item
    assert ST.lines({"runbook": "r", "clean": True, "out_of_date": [], "rules": [], "results": [], "notes": [],
                     "notebooks": [{"notebook": "a.ipynb", "primary": "up-to-date", "out_of_date": False,
                                    "exploration": False, "why": []}]}) == \
        ["Runbook r: 1 of 1 notebook up to date", "  a.ipynb: up to date",
         "Nothing to run: every notebook is up to date."]
    # notes that ask nothing of the reader are counted; --files prints each, and none sends the reader to edit
    quiet = {"runbook": "r", "clean": True, "out_of_date": [], "rules": [], "results": [], "notebooks": [],
             "notes": [{"note": "declared_not_read", "notebook": "s.ipynb", "path": "x.provenance.json"},
                       {"note": "declared_not_read", "notebook": "s.ipynb", "path": "y.provenance.json"}]}
    assert "  2 notes that need no action (nothing is wrong with the results; --files shows them)" in ST.lines(quiet)
    assert not [ln for ln in ST.lines(quiet) if "x.provenance.json" in ln]
    full = [ln for ln in ST.lines(quiet, files=True) if "x.provenance.json" in ln]
    assert len(full) == 1 and "nothing has to be done" in full[0] and "correct it" not in full[0]

    # one cell run on its own: its notebook and the reader of what it makes
    code, out = run_json("notebook", "run", "01-tiles", "--cells", str(NB.TILES_STEP), "--runbook", root)
    assert code == 0, out
    code, out = run_json("notebook", "status", "--runbook", root)
    by = {n["notebook"]: n for n in out["result"]["notebooks"]}
    assert {y["detail"] for y in by[TILES]["why"]} == {"not-run-clean"}            # the JSON keeps its keys
    assert "needs-not-ready" in {y["detail"] for y in by[PANEL]["why"]}
    with pytest.raises(SystemExit):
        cli.main(["notebook", "status", "--runbook", root])
    text = capsys.readouterr().out
    for key in ("not-run-clean", "needs-not-ready", "declared_not_read", "run clean", "up to date [out of date]"):
        assert key not in text, key
    assert f"  {TILES}: {ST.NOT_WHOLE} [out of date]" in text
    # the command names the notebook the short way (the unit has one notebook), as the pages do
    assert (f"      cell {NB.TILES_STEP} was run on its own (a try), so what it made does not count yet. To make "
            "it count, run the whole notebook: cartoagent notebook run 01-tiles --runbook toy") in text
    assert ST.state_text({"primary": "up-to-date", "out_of_date": True, "run_clean": True,
                          "why": [{"detail": "needs-not-ready"}]}) == ST.READS_BEHIND
    assert "To compare them: cartoagent figures verify 01-panel --runbook toy" in text
    assert (f"      it reads {NB.TILE_A}, which is not ready: it was made by a cell run on its own, not by a run "
            f"of the whole notebook (made by {TILES})") in text
    # the Runbook was given by its path; its name leads to the same folder, so the commands use the name
    assert text.rstrip().endswith("to run them: cartoagent notebook run --out-of-date --all --runbook toy")

    # every reason and every note has its sentence
    said = ST._why_text({"detail": "not-run-clean", "cells": [3, 7]}, "nb.ipynb", " --runbook x")
    assert said.startswith("cells 3, 7 were run on their own") and said.endswith("notebook run nb.ipynb --runbook x")
    assert ST._why_text({"category": "edited", "detail": "never_run"}, "nb.ipynb").startswith(
        "this notebook has not been run yet. To run it: cartoagent notebook run nb.ipynb")
    assert ST._why_text({"category": "edited", "detail": "step-edited", "cell": 4}) == \
        "cell 4 was edited after its results were made"
    assert ST._why_text({"category": "edited", "detail": "cell-above-changed", "cell": 9, "above": [7],
                         "changed": [7]}) == "cell 9 has not been run since cell 7 changed; it was not edited"
    assert ST._why_text({"category": "input-changed", "detail": "changed", "path": "a.tsv"}) == \
        "it reads a.tsv, which has changed since the results were made"
    assert "needs list in its first code cell does not name" in ST._why_text(
        {"category": "undeclared", "detail": "read-not-declared", "path": "a.tsv"})
    assert ST._why_text({"category": "fails", "detail": "step", "cell": 2, "message": "no such file"}) == \
        "cell 2 stopped: no such file"
    assert ST._why_text({"category": "edited", "detail": "code-changed", "message": "the code is not the code"}) == \
        "the code is not the code"
    note = ST._note_text({"note": "declared_not_read", "notebook": "nb.ipynb", "path": "a.tsv"})
    assert note.startswith("nb.ipynb lists a.tsv among the files it needs, but its last run did not read it. "
                           "Nothing is wrong with the results")
    assert "Nothing is out of date" in ST._note_text({"note": "tool_changed", "notebook": "nb.ipynb"})


# ================================================================ run: what is decided before anything runs

def test_many_reasons_about_single_files_are_one_sentence_with_the_command():
    """The third walk: after a try in one notebook the Report notebook got 20 lines, one for each file. They
    are one sentence now, with a count, the notebook to run first and the command; --files says each one."""
    from cartoagent.commands._notebook import status as ST
    maker = "common/07-flows/notebooks/07-flows.ipynb"
    why = [{"category": "input-changed", "path": f"common/07-flows/results/f{i}.json", "detail": "changed"}
           for i in range(2)]
    why += [{"detail": "needs-not-ready", "path": f"common/07-flows/results/f{i}.png", "reason": "not-run-clean",
             "notebook": maker} for i in range(3)]
    why += [{"detail": "needs-not-ready", "path": f"common/07-flows/results/g{i}.png", "reason": "step-edited",
             "notebook": maker, "cause": "cell-above-changed", "cell": 9, "above": [7], "changed": [7]}
            for i in range(2)]
    why.append({"detail": "needs-not-ready", "path": "common/07-flows/results/f0.json", "reason": "not-run-clean",
                "notebook": maker})                                     # a file named twice is counted once
    row = {"notebook": "summary/notebooks/summary.ipynb", "why": why}
    short = {maker: "07-flows"}.get
    assert ST.why_lines(row, " --runbook toy", short=lambda n: short(n, n)) == [
        "7 of the files it reads are not ready or were made again: 07-flows has to be run as a whole first "
        "(--files lists the files). To bring everything up to date: cartoagent notebook run --out-of-date --all "
        "--runbook toy"]
    full = ST.why_lines(row, " --runbook toy", files=True)
    assert len(full) == 8 and full[0] == \
        "it reads common/07-flows/results/f0.json, which has changed since the results were made"
    assert full[5] == (f"it reads common/07-flows/results/g0.png, which is not ready: {ST.WAITS_WORDS} "
                       f"(made by {maker})")
    assert not [ln for ln in full if "edited" in ln]
    # up to three such reasons are said one by one; other reasons are never folded
    few = {"notebook": "a.ipynb", "why": why[:3] + [{"detail": "not-run-clean", "cells": [3]}]}
    assert len(ST.why_lines(few)) == 4
    # files that changed with no notebook behind them: the notebook's own command
    hand = {"notebook": "summary/notebooks/summary.ipynb",
            "why": [{"category": "input-changed", "path": f"names/n{i}.tsv", "detail": "changed"} for i in range(4)]}
    assert ST.why_lines(hand, " --runbook toy", short=lambda n: "summary") == [
        "4 of the files it reads have changed since its results were made (--files lists them). To bring it up "
        "to date: cartoagent notebook run summary --runbook toy"]


def test_the_line_of_a_result_file_has_words_not_keys():
    """--files said "up to date (not-run-clean)" and "(step-edited)" for a file whose cell nobody edited."""
    from cartoagent.commands._notebook import status as ST
    from cartoagent.notebook import status as S
    nb = "common/07-flows/notebooks/07-flows.ipynb"
    assert ST.result_line({"path": "a.png", "category": "up-to-date", "made_by": nb}) == f"a.png: up to date; made by {nb}"
    tried = ST.result_line({"path": "a.png", "category": "up-to-date", "detail": "not-run-clean", "made_by": nb})
    assert tried == f"a.png: not ready: {ST.FILE_WORDS['not-run-clean']}; made by {nb}"
    waits = ST.result_line({"path": "b.png", "category": "edited", "detail": "step-edited", "made_by": nb,
                            "cause": S.ABOVE_CHANGED})
    assert waits == f"b.png: not ready: {ST.WAITS_WORDS}; made by {nb}" and "edited" not in waits
    edited = ST.result_line({"path": "b.png", "category": "edited", "detail": "step-edited", "made_by": nb})
    assert "the cell that makes it was edited" in edited
    for line in (tried, waits, edited):
        assert "not-run-clean" not in line and "step-edited" not in line


def test_what_a_run_prints_while_it_goes():
    """Two lines for each cell were 91 lines for two notebooks. Now: one line for each cell (its end) where the
    output is not a terminal, one line for each notebook in a terminal, and both lines only with -v / --json."""
    import io
    from cartoagent.commands._notebook import run as R
    start = "common/01-tiles 01-tiles.ipynb [1/2] cell 1: from cartoagent.nb import notebook"
    lines = [start, start + "  ok 0 s",
             "common/01-tiles 01-tiles.ipynb [2/2] cell 3: nb.script(...)",
             "common/01-tiles 01-tiles.ipynb [2/2] cell 3: nb.script(...)  failed 2 s"]

    def said(full, terminal):
        out = io.StringIO()
        out.isatty = lambda: terminal
        progress = R.Progress(full=full, stream=out)
        for line in lines:
            progress(line)
        progress.close()
        return progress, out.getvalue()

    progress, text = said(False, False)
    assert text.splitlines() == [lines[1], lines[3]] and progress.said
    assert said(True, True)[1].splitlines() == lines                      # -v: as it was, also in a terminal
    progress, text = said(False, True)
    assert text.count("\n") == 1 and text.endswith(lines[3] + "\n")       # one line, written over; the end stays
    assert text.count("\r\x1b[2K") == 4
    quiet = R.Progress(stream=io.StringIO())
    quiet.close()
    assert quiet.said is False and quiet.stream.getvalue() == ""


def test_the_result_lines_come_last_after_an_empty_line(fx, run_json, capsys):
    pytest.importorskip("nbclient")
    pytest.importorskip("ipykernel")
    from cartoagent import cli
    with pytest.raises(SystemExit) as e:
        cli.main(["notebook", "run", "01-tiles", "--runbook", str(fx.root)])
    got = capsys.readouterr()
    assert e.value.code == 0
    out = got.out.splitlines()
    assert out[0] == "" and out[1].startswith(f"ran {TILES}: ") and len(out) == 2
    cells = [ln for ln in got.err.splitlines() if ln.startswith("common/01-tiles 01-tiles.ipynb [")]
    assert cells and all(ln.endswith(" s") and "  ok " in ln for ln in cells)       # one line for each cell
    assert len(cells) == len({ln.split("]")[0] for ln in cells})
    # --json: the result is as it was, and the full form goes to stderr
    code, res = run_json("notebook", "run", "01-tiles", "--runbook", str(fx.root))
    assert code == 0 and res["result"]["ran"][0]["notebook"] == TILES
    assert set(res["result"]) == {"ran", "failed", "skipped", "warnings", "out_of_date", "image_differs"}


def test_run_out_of_date_alone_asks(fx, run_json):
    root = str(fx.root)
    code, out = run_json("notebook", "run", "--out-of-date", "--runbook", root)
    assert code == 0 and out["result"]["ran"] == [] and out["result"]["message"] == "nothing is out of date"
    edit_tiles_step(fx)
    code, out = run_json("notebook", "run", "--out-of-date", "--runbook", root)
    assert code == 3 and out["error"] == "AmbiguousError"
    assert out["choices"] == ["notebook run --out-of-date --all", "notebook run --out-of-date NOTEBOOK ..."]
    assert TILES in out["message"] and PANEL in out["message"] and "about 1 s" in out["message"]
    assert [r["notebook"] for r in out["result"]["out_of_date"]] == [TILES, PANEL]
    assert out["result"]["out_of_date"][0]["seconds"] == 1
    # nothing ran
    assert NB.read_runfile(fx.tiles_nb)["last_failure"] is None


def test_named_run_with_a_stale_need_exits_4_and_lists_it(fx, run_json):
    before = fx.panel_nb.read_bytes()
    edit_tiles_step(fx)
    code, out = run_json("notebook", "run", "items/01-panel", "--runbook", str(fx.root))
    assert code == 4 and out["error"] == "UserFixableError"
    assert "nothing was run" in out["message"] and NB.TILE_A in out["message"] and "step-edited" in out["message"]
    rerun = out["result"]["rerun"]
    assert [r["notebook"] for r in rerun] == [TILES]
    assert rerun[0]["command"] == f"cartoagent notebook run {TILES}"
    assert {f["path"] for f in rerun[0]["files"]} == {NB.TILE_A, NB.TILE_B}
    assert {f["reason"] for f in rerun[0]["files"]} == {"step-edited"}
    assert out["result"]["command"] == f"cartoagent notebook run {TILES} {PANEL}"
    assert fx.panel_nb.read_bytes() == before
    # a needed file that no notebook makes and that is gone: named as a problem
    fx2 = fx.root / "common" / "03-hand"
    NB.write_nb(fx2 / "notebooks" / "03-hand.ipynb",
                ['from cartoagent.nb import notebook\n\nnb = notebook(needs=["../../hand/table.tsv"], makes=[])',
                 'nb.step("info", out="cache/x")'])
    code, out = run_json("notebook", "run", "03-hand", "--runbook", str(fx.root))
    assert code == 4 and out["result"]["rerun"] == [] and out["result"]["command"] is None
    assert [(p["path"], p["reason"]) for p in out["result"]["problems"]] == [("hand/table.tsv", "missing")]


def test_run_refuses_a_broken_layout_rule_and_wrong_options(fx, run_json):
    root = str(fx.root)
    NB.write_nb(fx.root / "items" / "02-other" / "notebooks" / "02-other.ipynb",
                ['from cartoagent.nb import notebook\n\n'
                 'nb = notebook(needs=["../01-panel/results/panel.panel.png"], makes=[])'])
    code, out = run_json("notebook", "run", "02-other", "--runbook", root)
    assert code == 4 and "item-reads-item" in out["message"]
    assert [r["rule"] for r in out["result"]["rules"]] == ["item-reads-item"]
    for argv in (["01-tiles", "01-panel", "--cells", "3"], ["01-tiles", "--cells", "3", "--all"],
                 ["01-tiles", "--all"], []):
        code, out = run_json("notebook", "run", *argv, "--runbook", root)
        assert code == 2 and out["error"] == "UsageError", argv
    code, out = run_json("notebook", "run", "01-tiles", "--cells", "three", "--runbook", root)
    assert code == 4 and "--cells takes cell numbers" in out["message"]


def test_dry_run_says_what_would_run_and_changes_nothing(fx, run_json):
    (layout.cache_dir(fx.tiles) / "work.tmp").write_text("x")
    code, out = run_json("--dry-run", "notebook", "run", "--all", "--runbook", str(fx.root))
    assert code == 0 and out["result"]["would_run"] == [TILES, PANEL]
    assert out["result"]["would_empty"] == ["cache/common/01-tiles/", "cache/items/01-panel/"]
    assert out["result"]["skipped"] == [{"notebook": LOOSE, "reason": "exploration: nothing reads it"}]
    assert (fx.tiles / "cache" / "work.tmp").is_file()


def test_a_runbook_without_notebooks_is_refused(checkout, workspace, monkeypatch, run_json):
    _isolate(monkeypatch, workspace)
    old = workspace / "personal" / "old-one"
    (old / "results").mkdir(parents=True)
    (old / "runbook.yaml").write_text("name: old-one\n")
    for sub in (["status"], ["run", "--all"], ["graph"]):
        code, out = run_json("notebook", *sub, "--runbook", str(old))
        assert code == 4 and "not in the notebook layout" in out["message"], sub


# ================================================================ show

def test_show_prints_cells_with_their_kind(fx, run_json, capsys):
    root = str(fx.root)
    code, out = run_json("notebook", "show", "01-tiles", "--runbook", root)
    assert code == 0 and out["result"]["notebook"] == TILES
    cells = out["result"]["cells"]
    assert [(c["index"], c["type"], c["kind"]) for c in cells] == [
        (0, "markdown", "text"), (1, "code", "declaration"), (2, "code", "constants"), (3, "code", "step"),
        (4, "code", "step")]
    assert all(set(c) == {"index", "id", "type", "kind", "source"} for c in cells)
    assert cells[3]["source"] == NB.TILES_CELLS[3] and cells[3]["id"] == "c3"
    code, out = run_json("notebook", "show", str(fx.tiles_nb), "--cells", "3,2")
    assert code == 0 and [c["index"] for c in out["result"]["cells"]] == [2, 3]
    code, out = run_json("notebook", "show", "01-tiles", "--cells", "9", "--runbook", root)
    assert code == 4 and "no cell 9" in out["message"]
    # stored outputs: text is shown and cut at 2 000 characters, an image is only named
    long = "y" * 2500
    NB.write_nb(fx.loose_nb, [DECL, {"cell_type": "code", "source": ["print(1)"], "outputs": [
        {"output_type": "stream", "name": "stdout", "text": ["one\n", "two\n"]},
        {"output_type": "display_data", "metadata": {}, "data": {"image/png": "AAAA", "text/plain": long}},
        {"output_type": "error", "ename": "ValueError", "evalue": "bad", "traceback": []}]}])
    code, out = run_json("notebook", "show", "02-loose", "--outputs", "--runbook", root)
    outs = out["result"]["cells"][1]["outputs"]
    assert outs == [{"type": "stdout", "text": "one\ntwo\n"}, {"type": "image", "mime": "image/png"},
                    {"type": "text", "text": "y" * 2000, "cut": True}, {"type": "error", "text": "ValueError: bad"}]
    assert "outputs" not in run_json("notebook", "show", "02-loose", "--runbook", root)[1]["result"]["cells"][1]
    from cartoagent import cli
    with pytest.raises(SystemExit):
        cli.main(["notebook", "show", "02-loose", "--outputs", "--runbook", root])
    text = capsys.readouterr().out
    assert "[0] declaration\n" in text and "[1] free\n" in text
    assert "-- output (image image/png, not printed)" in text and "AAAA" not in text
    assert "cut at 2 000 characters" in text


# ================================================================ graph

def test_graph_in_each_format(fx, run_json, tmp_path, capsys):
    root = str(fx.root)
    code, out = run_json("notebook", "graph", "--runbook", root)
    g = out["result"]
    assert code == 0 and set(g) == {"nodes", "edges", "run_order", "rules"}
    assert [(n["notebook"], n["kind"], n["required"], n["exploration"], n["state"]) for n in g["nodes"]] == [
        (TILES, "common", True, False, "up-to-date"), (LOOSE, "common", False, True, "up-to-date"),
        (PANEL, "items", True, False, "up-to-date")]
    assert g["edges"] == [{"from": TILES, "to": PANEL,
                           "files": ["../../common/01-tiles/results/tiles.a.png",
                                     "../../common/01-tiles/results/tiles.b.png"]}]
    assert g["run_order"] == [TILES, LOOSE, PANEL] and g["rules"] == []
    for fmt, marks in (("dot", ["digraph notebooks {", "n0 -> n2", 'label="01-tiles\\nup to date"']),
                       ("mermaid", ["graph LR", "n0 -->|2 file(s)| n2"]),
                       ("text", [f"  1. {TILES} (common; required; up to date)", f"  {TILES} -> {PANEL}: "]),
                       ("json", ['"run_order"'])):
        dest = tmp_path / "out" / f"graph.{fmt}"
        code, out = run_json("notebook", "graph", "--format", fmt, "-o", str(dest), "--runbook", root)
        assert code == 0 and out["result"]["out"] == str(dest)
        text = dest.read_text()
        assert all(m in text for m in marks), (fmt, text)
    assert json.loads((tmp_path / "out" / "graph.json").read_text())["edges"] == g["edges"]
    from cartoagent import cli
    with pytest.raises(SystemExit):
        cli.main(["notebook", "graph", "--format", "mermaid", "--runbook", root])
    assert capsys.readouterr().out.startswith("graph LR\n")


# ================================================================ new

def test_new_makes_a_unit_with_a_starter_notebook(fx, run_json):
    root = str(fx.root)
    code, out = run_json("notebook", "new", "--common", "regions", "--title", "Regions of the slide",
                         "--runbook", root)
    assert code == 0
    assert out["result"]["unit"] == "common/03-regions"
    assert out["result"]["notebook"] == "common/03-regions/notebooks/03-regions.ipynb"
    unit = fx.root / "common" / "03-regions"
    assert sorted(p.name for p in unit.iterdir()) == ["cache", "notebooks", "results", "scripts"]
    # cache is a link to the unit's folder in the one cache directory of the Runbook
    assert (unit / "cache").is_symlink() and (unit / "cache").readlink().as_posix() == "../../cache/common/03-regions"
    assert (fx.root / "cache" / "common" / "03-regions").is_dir()
    code, shown = run_json("notebook", "show", "03-regions", "--runbook", root)
    cells = shown["result"]["cells"]
    assert [(c["type"], c["kind"]) for c in cells] == [("markdown", "text"), ("code", "declaration")]
    assert cells[0]["source"].startswith("# Regions of the slide\n")
    from cartoagent.notebook import parse
    decl = parse.declaration(unit / "notebooks" / "03-regions.ipynb")
    assert decl.ok and decl.needs == [] and decl.makes == [] and decl.var == "nb"
    # the new notebook is an exploration notebook that was never run; the Runbook stays clean
    code, st = run_json("notebook", "status", "--runbook", root)
    row = {n["notebook"]: n for n in st["result"]["notebooks"]}[out["result"]["notebook"]]
    assert row["exploration"] is True and row["primary"] == "edited" and st["result"]["clean"] is True
    # an item, the Report notebook, a name with its own number
    code, out = run_json("notebook", "new", "--item", "glom_05-panel", "--runbook", root)
    assert code == 0 and out["result"] == {
        "unit": "items/02-glom_05-panel", "notebook": "items/02-glom_05-panel/notebooks/02-glom_05-panel.ipynb",
        "path": str(fx.root / "items/02-glom_05-panel/notebooks/02-glom_05-panel.ipynb")}
    code, out = run_json("notebook", "new", "--common", "07-late", "--runbook", root)
    assert code == 0 and out["result"]["unit"] == "common/07-late"
    code, out = run_json("notebook", "new", "--common", "after", "--runbook", root)
    assert out["result"]["unit"] == "common/08-after"
    code, out = run_json("notebook", "new", "--report", "--runbook", root)
    assert code == 0 and out["result"]["notebook"] == "summary/notebooks/summary.ipynb"
    # refused: a name that is there (with any number), the Report notebook twice, a bad name, two kinds at once
    for argv in (["--common", "regions"], ["--common", "01-tiles"], ["--common", "09-tiles"],
                 ["--item", "panel"], ["--report"], ["--common", "a/b"], ["--item", "../x"]):
        code, out = run_json("notebook", "new", *argv, "--runbook", root)
        assert code == 4, argv
    assert run_json("notebook", "new", "--common", "x", "--report", "--runbook", root)[0] == 2
    assert run_json("notebook", "new", "--runbook", root)[0] == 2
    assert not (fx.root / "common" / "09-tiles").exists()


def _first_note(root, rel):
    return "".join(json.loads((root / rel).read_text())["cells"][0]["source"])


def test_emptying_a_cache_keeps_the_link_and_an_items_rebuilt_files(fx):
    from cartoagent.commands._notebook import run as R
    real = layout.cache_dir(fx.panel)
    (real / "maps").mkdir()
    (real / "maps" / "a.png").write_text("x")
    (real / "rebuilt").mkdir()
    (real / "rebuilt" / "kept.png").write_text("y")
    assert R.empty_cache(fx.panel, "items") == 1
    assert (fx.panel / "cache").is_symlink() and real.is_dir() and not (real / "maps").exists()
    assert (fx.panel / "cache" / "rebuilt" / "kept.png").read_text() == "y"
    assert R._cache_shown(fx.root, "items/01-panel") == "cache/items/01-panel/"
    # a unit still in the old layout (a real folder <unit>/cache with something in it) is emptied in place
    old = fx.tiles / "cache"
    if old.is_symlink():
        old.unlink()
    (old / "logs").mkdir(parents=True, exist_ok=True)
    (old / "logs" / "x.log").write_text("z")
    assert R._cache_shown(fx.root, "common/01-tiles") == "common/01-tiles/cache/"
    assert R.empty_cache(fx.tiles, "common") == 1
    assert old.is_dir() and not old.is_symlink() and list(old.iterdir()) == []


def test_new_names_no_page_for_the_browser_in_the_first_note(fx, run_json):
    """A new notebook names no page for the web browser (a notebook links only to notebooks); an item names
    `figures accept`; a shared-step or item notebook has the rule for the note above a step."""
    from cartoagent.notebook import write as W
    root = str(fx.root)
    made = {}
    for kind, argv in (("common", ["--common", "regions"]), ("item", ["--item", "glom-panel"]),
                       ("report", ["--report"])):
        code, out = run_json("notebook", "new", *argv, "--runbook", root)
        assert code == 0, out
        made[kind] = out["result"]["notebook"]
    assert made == {"common": "common/03-regions/notebooks/03-regions.ipynb",
                    "item": "items/02-glom-panel/notebooks/02-glom-panel.ipynb",
                    "report": "summary/notebooks/summary.ipynb"}
    notes = {kind: _first_note(fx.root, rel) for kind, rel in made.items()}
    for kind, note in notes.items():
        own = made[kind][:-len(".ipynb")] + ".html"
        for page in ("index.html", "guide.html", own, "Pages of this Runbook"):
            assert page not in note, (kind, page)
        # no link to a page, no path that climbs out of the unit, nothing of this computer, no date
        assert "](" not in note and "../" not in note and "<a " not in note
        for bad in ("/Users/", "/private/", "/home/", "http", root, "20"):
            assert bad not in note, (kind, bad)
    # an item: the kept image, and the two commands with the item's own name
    assert "cartoagent figures verify 02-glom-panel" in notes["item"]
    assert "cartoagent figures accept 02-glom-panel" in notes["item"] and "cache/rebuilt/" in notes["item"]
    assert "figures accept" not in notes["common"] and "figures accept" not in notes["report"]
    # the rule for the note above a step, with one example, where steps are written
    for kind in ("common", "item"):
        assert W.STEP_NOTE_RULE in notes[kind] and W.STEP_EXAMPLES["plot dotplot"] in notes[kind]
        assert "{{" not in notes[kind] and "}}" not in notes[kind]
    assert W.STEP_NOTE_RULE not in notes["report"]
    assert notes["common"].startswith("# regions\n") and notes["report"].startswith("# Report\n")
    # the new notebook still reads as before: a text cell, then the needs / makes cell
    code, shown = run_json("notebook", "show", "03-regions", "--runbook", root)
    assert [(c["type"], c["kind"]) for c in shown["result"]["cells"]] == [("markdown", "text"),
                                                                          ("code", "declaration")]


def test_the_words_for_notes_and_one_example_for_each_short_code_step():
    from cartoagent.notebook import write as W
    assert not hasattr(W, "page_of") and not hasattr(W, "pages_note")     # a notebook names no page for the browser
    assert set(W.STEP_EXAMPLES) == {"plot dotplot", "sankey", "plot panel"}
    for command, text in W.STEP_EXAMPLES.items():
        assert W.step_example(command) == text and text.endswith(".") and "\n" not in text
        for word in command.split():
            assert word in W.STEP_NOTE_RULE
    assert W.step_example("plot  dotplot") == W.STEP_EXAMPLES["plot dotplot"]
    assert W.step_example("draw factors") is None
    assert "rows=" in W.step_example("plot dotplot") and "layers=" in W.step_example("sankey")
    assert "legend=" in W.step_example("plot panel")
    # a note written with the writer holds the words as they are
    nb = W.notebook([W.note("# T\n\n" + W.accept_note("01-p")), W.declaration()])
    text = "".join(nb["cells"][0]["source"])
    assert "figures accept 01-p" in text and ".html" not in text


def test_a_note_given_the_lines_leaves_the_notebook_up_to_date(fx, run_json):
    """A note is no part of what the status compares: the first note of a notebook that is up to date gets more
    lines, the note above its step gets an example sentence, and nothing becomes out of date."""
    from cartoagent.notebook import hashing
    from cartoagent.notebook import write as W
    root = str(fx.root)

    def state():
        code, st = run_json("notebook", "status", "--runbook", root)
        assert code == 0
        return ({n["notebook"]: (n["primary"], n["categories"]) for n in st["result"]["notebooks"]},
                st["result"]["clean"])

    before, sha = state(), {p: hashing.code_sha256(p) for p in (fx.tiles_nb, fx.panel_nb)}
    cells_before = {p: [(r["cell_sha256"], r["context_sha256"]) for r in hashing.cells(p) if r["type"] == "code"]
                    for p in (fx.tiles_nb, fx.panel_nb)}
    assert before[0][TILES][0] == "up-to-date" and before[0][PANEL][0] == "up-to-date"
    tiles = list(NB.TILES_CELLS)
    tiles[0] = ("md", tiles[0][1] + "\n\nMore words for the reader.")
    tiles.insert(NB.TILES_STEP, ("md", "## The tiles\n\n" + W.step_example("plot panel")))
    NB.write_nb(fx.tiles_nb, tiles)
    panel = list(NB.PANEL_CELLS)
    panel[0] = ("md", panel[0][1] + "\n\n" + W.accept_note("01-panel"))
    NB.write_nb(fx.panel_nb, panel)
    assert "More words" in _first_note(fx.root, TILES) and "figures accept" in _first_note(fx.root, PANEL)
    assert state() == before
    assert {p: hashing.code_sha256(p) for p in (fx.tiles_nb, fx.panel_nb)} == sha
    assert {p: [(r["cell_sha256"], r["context_sha256"]) for r in hashing.cells(p) if r["type"] == "code"]
            for p in (fx.tiles_nb, fx.panel_nb)} == cells_before


def _clean_run_in_process(notebook, monkeypatch):
    """Run the code cells of a Report notebook as plain Python the way a Clean run does (no session), and
    close its run file."""
    from cartoagent.notebook import hashing, runfile
    monkeypatch.setenv(NBK.ENV_CLEAN_RUN, "1")
    monkeypatch.setenv(NBK.ENV_NOTEBOOK, str(notebook))
    ns = {}
    for row in hashing.cells(notebook):
        if row["type"] != "code":
            continue
        if "nb" in ns:
            ns["nb"]._cell(row["index"])
        exec(row["source"], ns)                        # noqa: S102 - the starter's own cells
    runfile.finish_clean(notebook, {"ok": True, "date": NB.CLEAN_DATE,
                                    "code_sha256": hashing.code_sha256(notebook), "seconds": 1,
                                    "cartoagent": {"version": NB.__version__, "commit": None}})
    monkeypatch.delenv(NBK.ENV_CLEAN_RUN)
    monkeypatch.delenv(NBK.ENV_NOTEBOOK)


def test_new_report_writes_the_cell_forms_and_a_starter_of_the_words(fx, run_json, monkeypatch, capsys):
    import yaml
    from cartoagent.notebook import hashing, parse
    from cartoagent.report import claims as C
    from cartoagent.report import shapes
    root = str(fx.root)
    assert shapes.route(fx.root) is None
    code, out = run_json("notebook", "new", "--report", "--runbook", root)
    res = out["result"]
    assert code == 0 and res == {"unit": "summary", "notebook": "summary/notebooks/summary.ipynb",
                                 "path": str(fx.root / "summary/notebooks/summary.ipynb"),
                                 "claims": "summary/claims.yaml", "claims_written": True}
    f = shapes.files(fx.root)
    assert shapes.route(fx.root) == "report"
    # the words file: it has the shape of claims.yaml, and the keys still to fill in are comments
    text = f["claims"].read_text()
    raw = yaml.safe_load(text)
    assert shapes.claims_problems(raw) == [] and set(raw) == {"title", "round", "lead"}
    assert raw["title"] == "toy: findings" and raw["round"] == 1
    words = C.load(f["claims"])
    assert words["claims"] == [] and words["lead"].strip()
    for key in ("context", "claims", "sections", "questions", "figures", "steps"):
        assert f"# {key}:" in text
    assert "{{num:ID}}" in text and "cartoagent report export" in text
    # the two rules of the words, where they are applied, and the result line of a step as an example
    assert "# Each claim answers one question of the prompt; add nothing the prompt did not ask." in text
    assert "#   - notebook: common/01-what/notebooks/01-what.ipynb\n#     result: \"" in text
    example = text[text.index("# context:"):]                # the keys shown as comments, taken as written
    filled = yaml.safe_load("\n".join(line[2:] for line in example.splitlines() if not line.startswith("#   #")))
    assert shapes.claims_problems(filled) == []              # the commented example has the shape of the file
    assert filled["steps"] == [{"notebook": "common/01-what/notebooks/01-what.ipynb",
                                "result": "what this step found, in one line, with {{num:n_first}}"}]
    first = json.loads(f["notebook"].read_text())["cells"][0]["source"]
    assert "This notebook builds the Report." in "".join(first) and "Notes like this one" not in "".join(first)
    # the notebook: claims.yaml on the needs list, no Free cell code, the cell forms shown in a note
    decl = parse.declaration(f["notebook"])
    assert decl.ok and decl.needs == ["claims.yaml"] and decl.makes == [] and decl.var == "nb"
    rows = hashing.cells(f["notebook"])
    assert [r["type"] for r in rows] == ["markdown", "code", "markdown", "code"]
    assert rows[3]["source"] == "nb.lead()" and rows[3]["kind"] == "step" and rows[3]["records"]
    assert parse.free_cells(f["notebook"]) == []
    note = rows[2]["source"]
    assert "copy=" not in note and "WebP" not in note          # the small copies are no longer asked for
    for form in ("nb.number(", "nb.figure(", "item=", "nb.sankey(", "nb.data_table(", "nb.judgement(",
                 "nb.claim(", "nb.lead()", "{{num:n_first}}", '{"layer": "a"}', "item.json", ".caption.md"):
        assert form in note, form
    assert "{{{{" not in note and "{{{{" not in text
    # it runs as it is: the lead is collected, and the notebook reads nothing it does not declare
    _clean_run_in_process(f["notebook"], monkeypatch)
    shown = capsys.readouterr().out                  # what the cells showed
    assert "toy: findings" in shown and "saved file; to change it, ask the agent" in shown
    got = json.loads(f["collected"].read_text())
    assert shapes.collected_problems(got) == [] and got["lead"] is True and got["clean"] is True
    assert got["errors"] == [] and got["claims"] == [] and got["numbers"] == {}
    code, st = run_json("notebook", "status", "--runbook", root)
    row = {n["notebook"]: n for n in st["result"]["notebooks"]}["summary/notebooks/summary.ipynb"]
    assert row["primary"] == "up-to-date" and "undeclared" not in row["categories"], row


def test_new_report_keeps_words_that_are_there_and_refuses_a_report_yaml(fx, run_json):
    summ = fx.root / "summary"
    summ.mkdir()
    (summ / "claims.yaml").write_text("title: mine\n")
    code, out = run_json("notebook", "new", "--report", "--title", "Findings", "--runbook", str(fx.root))
    assert code == 0 and out["result"]["claims_written"] is False
    assert (summ / "claims.yaml").read_text() == "title: mine\n"
    assert "# Findings" in json.loads((summ / "notebooks" / "summary.ipynb").read_text())["cells"][0]["source"][0]
    # a Runbook whose page is built from report.yaml is not moved to the Report by a starter
    (summ / "notebooks" / "summary.ipynb").unlink()
    (summ / "claims.yaml").unlink()
    (summ / "report.yaml").write_text("title: old\n")
    code, out = run_json("notebook", "new", "--report", "--runbook", str(fx.root))
    assert code == 4 and "report convert" in out["message"]
    assert not (summ / "claims.yaml").exists() and not (summ / "notebooks" / "summary.ipynb").exists()


def test_the_needs_list_the_starter_describes_covers_what_the_cells_read(tmp_path, workspace, monkeypatch):
    """The note of the starter says which files each cell form reads and that a pattern covers a folder. With
    those patterns as the needs list, a Report notebook with every cell form reads nothing undeclared."""
    from cartoagent.commands._notebook import new
    from cartoagent.notebook import status
    from helpers import summary as S
    _isolate(monkeypatch, workspace)
    sfx = S.fixture_summary(tmp_path)
    needs = ["claims.yaml", "../common/01-tiles/results/*", "../common/03-flow/results/*",
             "../items/01-panel/item.json", "../items/01-panel/results/*", "../names/*"]
    for n in needs[1:]:
        shape = n.replace("01-tiles", "01-what").replace("03-flow", "01-what").replace("01-panel", "01-name")
        assert shape in new.REPORT_FORMS or n == "../names/*", n
    cells = list(S.SUMMARY_CELLS)
    cells[1] = S._declaration(needs)
    NB.write_nb(sfx.notebook, cells)
    _clean_run_in_process(sfx.notebook, monkeypatch)
    row = {n["notebook"]: n for n in status.judge(sfx.root)["notebooks"]}[sfx.rel(sfx.notebook)]
    assert "undeclared" not in row["categories"] and row["primary"] == "up-to-date", row


# ================================================================ backup

def test_backup_and_restore_round_trip(fx, run_json):
    root = str(fx.root)
    (fx.tiles / "cache" / "work.tmp").write_text("scratch")
    (fx.panel / "item.json").write_text('{"name": "01-panel"}\n')
    kept = {p.relative_to(fx.root).as_posix(): p.read_bytes()
            for u in (fx.tiles, fx.panel) for p in u.rglob("*") if p.is_file() and "cache" not in p.parts}
    code, out = run_json("notebook", "backup", "01-tiles", "items/01-panel", "--label", "before repair!",
                         "--reason", "the tiles are wrong", "--runbook", root)
    assert code == 0
    res = out["result"]
    assert res["units"] == ["common/01-tiles", "items/01-panel"] and res["files"] == len(kept)
    assert res["bytes"] == sum(len(b) for b in kept.values())
    assert res["backup"].startswith("backups/") and res["backup"].endswith("-before-repair")
    folder = fx.root / res["backup"]
    info = json.loads((folder / "backup.json").read_text())
    assert info["format"] == "cartoagent notebook backup" and info["reason"] == "the tiles are wrong"
    assert {f["path"] for f in info["files"]} == set(kept)
    assert (folder / "items/01-panel/item.json").is_file() and (folder / NB.TILE_A).is_file()
    assert not (folder / "common/01-tiles/cache").exists() and not (folder / "common/02-loose").exists()
    # the copies do not change the state of the Runbook
    assert run_json("notebook", "status", "--runbook", root)[1]["result"]["clean"] is True

    # a "repair": a result changed, one deleted, a file added, the notebook edited
    (fx.root / NB.TILE_TABLE).write_text("changed by hand\n")
    (fx.root / NB.TILE_A).unlink()
    (fx.tiles / "results" / "extra.txt").write_text("new\n")
    edit_tiles_step(fx)
    (fx.panel / "item.json").unlink()
    code, out = run_json("notebook", "backup", "--list", "--runbook", root)
    assert code == 0 and [b["stamp"] for b in out["result"]["backups"]] == [res["stamp"]]
    assert out["result"]["backups"][0]["label"] == "before-repair"

    code, out = run_json("notebook", "backup", "--restore", res["stamp"][:17], "--runbook", root)
    assert code == 0
    back = out["result"]
    assert back["restored"] == res["backup"] and back["units"] == res["units"] and back["files"] == len(kept)
    now = {p.relative_to(fx.root).as_posix(): p.read_bytes()
           for u in (fx.tiles, fx.panel) for p in u.rglob("*") if p.is_file() and "cache" not in p.parts}
    assert now == kept
    assert (fx.tiles / "cache" / "work.tmp").read_text() == "scratch"          # cache/ is left as it is
    assert run_json("notebook", "status", "--runbook", root)[1]["result"]["clean"] is True
    # the state before the restore was copied first, so the restore can be undone
    before = fx.root / back["backup"]
    assert back["backup"].endswith("-before-restore") and before != folder
    assert (before / "common/01-tiles/results/extra.txt").read_text() == "new\n"
    assert not (before / NB.TILE_A).exists()
    assert len(B.list_backups(fx.root)) == 2

    # one unit of a backup; names that fit nothing; a backup that was changed is not put back
    code, out = run_json("notebook", "backup", "--restore", res["stamp"], "01-panel", "--runbook", root)
    assert code == 0 and out["result"]["units"] == ["items/01-panel"]
    assert run_json("notebook", "backup", "--restore", "1999", "--runbook", root)[0] == 4
    assert run_json("notebook", "backup", "--restore", res["stamp"], "02-loose", "--runbook", root)[0] == 4
    assert run_json("notebook", "backup", "no-such-unit", "--runbook", root)[0] == 4
    assert run_json("notebook", "backup", "--runbook", root)[0] == 2
    (folder / NB.TILE_TABLE).write_text("damaged\n")
    (fx.root / NB.TILE_TABLE).write_text("mine\n")
    count = len(B.list_backups(fx.root))
    code, out = run_json("notebook", "backup", "--restore", res["stamp"], "--runbook", root)
    assert code == 4 and out["result"]["damaged"] == [NB.TILE_TABLE]
    assert (fx.root / NB.TILE_TABLE).read_text() == "mine\n" and len(B.list_backups(fx.root)) == count


def test_restore_puts_back_a_unit_that_lost_its_notebooks_or_is_gone(fx, run_json):
    import shutil
    root = str(fx.root)
    assert run_json("notebook", "new", "--report", "--runbook", root)[0] == 0
    summary_nb = fx.root / "summary" / "notebooks" / "summary.ipynb"
    panel_bytes, summary_bytes = fx.panel_nb.read_bytes(), summary_nb.read_bytes()
    code, out = run_json("notebook", "backup", "items/01-panel", "summary", "01-tiles", "--runbook", root)
    assert code == 0 and out["result"]["units"] == ["common/01-tiles", "items/01-panel", "summary"]
    stamp = out["result"]["stamp"]
    status = run_json("notebook", "status", "--runbook", root)[1]["result"]
    # a repair that went badly: both notebooks/ folders deleted (the folders are no units any more), and a
    # whole unit folder gone
    shutil.rmtree(fx.panel / "notebooks")
    shutil.rmtree(fx.root / "summary" / "notebooks")
    shutil.rmtree(fx.tiles)
    (fx.panel / "results" / "left.txt").write_text("left by the repair\n")
    code, out = run_json("notebook", "backup", "--restore", stamp, "--runbook", root)
    assert code == 0, out
    assert out["result"]["units"] == ["common/01-tiles", "items/01-panel", "summary"]
    assert fx.panel_nb.read_bytes() == panel_bytes and summary_nb.read_bytes() == summary_bytes
    assert fx.tiles_nb.is_file() and (fx.root / NB.TILE_A).is_file() and (fx.tiles / "cache").is_dir()
    assert (fx.tiles / "cache").is_symlink()                    # the unit that was gone gets its link again
    assert not (fx.panel / "results" / "left.txt").exists()
    # what was left of the two folders was copied first; the unit that was gone is not in that copy
    before = fx.root / out["result"]["backup"]
    assert json.loads((before / "backup.json").read_text())["units"] == ["items/01-panel", "summary"]
    assert (before / "items/01-panel/results/left.txt").read_text() == "left by the repair\n"
    assert not (before / "items/01-panel/notebooks").exists()
    assert run_json("notebook", "status", "--runbook", root)[1]["result"] == status


def test_restore_keeps_a_linked_results_folder_a_link(fx, run_json, tmp_path):
    root = str(fx.root)
    store = tmp_path / "big-disk" / "tiles-results"
    store.parent.mkdir()
    (fx.tiles / "results").rename(store)
    (fx.tiles / "results").symlink_to(store, target_is_directory=True)
    kept = {p.name: p.read_bytes() for p in store.iterdir()}
    assert run_json("notebook", "status", "--runbook", root)[1]["result"]["clean"] is True
    code, out = run_json("notebook", "backup", "01-tiles", "--runbook", root)
    assert code == 0 and (fx.root / out["result"]["backup"] / NB.TILE_A).is_file()
    (store / "tiles.tsv").write_text("changed by hand\n")
    (store / "tiles.a.png").unlink()
    (store / "extra").mkdir()
    (store / "extra" / "x.txt").write_text("new\n")
    code, back = run_json("notebook", "backup", "--restore", out["result"]["stamp"], "--runbook", root)
    assert code == 0, back
    assert (fx.tiles / "results").is_symlink() and (fx.tiles / "results").resolve() == store.resolve()
    assert {p.name: p.read_bytes() for p in store.iterdir()} == kept
    assert (fx.root / back["result"]["backup"] / "common/01-tiles/results/extra/x.txt").read_text() == "new\n"
    assert run_json("notebook", "status", "--runbook", root)[1]["result"]["clean"] is True


# ================================================================ --dry-run; a Runbook of the earlier layout

def test_dry_run_of_new_graph_and_backup_writes_nothing(fx, run_json, tmp_path):
    root = str(fx.root)
    code, out = run_json("--dry-run", "notebook", "new", "--common", "dry", "--runbook", root)
    assert code == 0 and out["result"] == {
        "unit": "common/03-dry", "notebook": "common/03-dry/notebooks/03-dry.ipynb", "would_create": True,
        "warnings": []}
    assert not (fx.root / "common" / "03-dry").exists()
    assert run_json("--dry-run", "notebook", "new", "--report", "--runbook", root)[0] == 0
    assert not (fx.root / "summary").exists()
    assert run_json("--dry-run", "notebook", "new", "--common", "tiles", "--runbook", root)[0] == 4
    dest = tmp_path / "out" / "graph.dot"
    code, out = run_json("--dry-run", "notebook", "graph", "--format", "dot", "-o", str(dest), "--runbook", root)
    assert code == 0 and out["result"]["would_write"] == str(dest) and not dest.parent.exists()
    code, out = run_json("--dry-run", "notebook", "backup", "01-tiles", "--runbook", root)
    assert code == 0 and out["result"] == {"would_copy": ["common/01-tiles"]}
    assert not (fx.root / "backups").exists()
    assert run_json("notebook", "backup", "01-tiles", "--runbook", root)[0] == 0
    stamp = B.list_backups(fx.root)[0]["stamp"]
    (fx.root / NB.TILE_TABLE).write_text("mine\n")
    code, out = run_json("--dry-run", "notebook", "backup", "--restore", stamp, "--runbook", root)
    assert code == 0 and out["result"]["would_restore"] == f"backups/{stamp}"
    assert (fx.root / NB.TILE_TABLE).read_text() == "mine\n" and len(B.list_backups(fx.root)) == 1


def test_new_in_a_runbook_of_the_earlier_layout(checkout, workspace, monkeypatch, run_json):
    from cartoagent.notebook import layout
    _isolate(monkeypatch, workspace)
    old = workspace / "personal" / "old-one"
    (old / "items" / "01-fig").mkdir(parents=True)
    (old / "items" / "01-fig" / "item.json").write_text('{"name": "01-fig"}\n')
    (old / "runbook.yaml").write_text("name: old-one\n")
    # a name an Item folder of the earlier layout has is refused, with or without its number
    for name in ("fig", "01-fig", "05-fig"):
        code, out = run_json("notebook", "new", "--item", name, "--runbook", str(old))
        assert code == 4 and "items/01-fig is already there" in out["message"], name
    assert not layout.is_notebook_layout(old)
    # another name is made, numbered after the old folder, and the result says what changed
    code, out = run_json("notebook", "new", "--item", "panel", "--runbook", str(old))
    assert code == 0 and out["result"]["unit"] == "items/02-panel"
    assert len(out["result"]["warnings"]) == 1
    assert "counts as one from now on" in out["result"]["warnings"][0] and "items/01-fig" in out["result"]["warnings"][0]
    assert layout.is_notebook_layout(old)
    code, out = run_json("notebook", "new", "--common", "regions", "--runbook", str(old))
    assert code == 0 and "warnings" not in out["result"]


def test_out_of_date_all_with_a_maker_result_changed_by_hand(fx, run_json):
    """A reader is out of date because a file it reads was changed by hand; its maker is not on the out-of-date
    list. Nothing runs (exit 4) and the maker is named."""
    root = str(fx.root)
    (fx.root / NB.TILE_A).write_bytes(b"changed by hand")
    before = fx.panel_nb.read_bytes()
    assert run_json("notebook", "status", "--runbook", root)[1]["result"]["out_of_date"] == [PANEL]
    code, out = run_json("notebook", "run", "--out-of-date", "--all", "--runbook", root)
    assert code == 4 and out["error"] == "UserFixableError" and "nothing was run" in out["message"]
    assert out["result"]["rerun"] == [{"notebook": TILES, "command": f"cartoagent notebook run {TILES}",
                                       "files": [{"path": NB.TILE_A, "reason": "changed-by-hand"}]}]
    assert out["result"]["command"] == f"cartoagent notebook run {TILES} {PANEL}"
    assert fx.panel_nb.read_bytes() == before and NB.read_runfile(fx.panel_nb)["last_failure"] is None


# ================================================================ run: with a session

def test_run_all_then_out_of_date_all_remakes_a_deleted_result(unrun, run_json):
    fx, root = unrun, str(unrun.root)
    junk = {u: layout.cache_dir(u) / "old" / "work.tmp" for u in (fx.tiles, fx.loose, fx.panel)}
    for p in junk.values():
        p.parent.mkdir(parents=True)
        p.write_text("x")
    (fx.panel / "cache" / "rebuilt").mkdir()                    # through the unit's link
    (fx.panel / "cache" / "rebuilt" / "kept.png").write_text("the last rebuild")
    loose_before = {p: p.read_bytes() for p in fx.loose.rglob("*") if p.is_file()}

    code, out = run_json("notebook", "run", "--all", "--runbook", root)
    assert code == 0, out
    res = out["result"]
    assert [r["notebook"] for r in res["ran"]] == [TILES, PANEL] and res["failed"] == []
    assert all(r["ok"] and r["clean"] for r in res["ran"])
    assert res["skipped"] == [{"notebook": LOOSE, "reason": "exploration: nothing reads it"}]
    assert res["emptied"] == ["cache/common/01-tiles/", "cache/items/01-panel/"] and res["out_of_date"] == []
    step = res["ran"][1]["steps"][0]
    assert step["command"] == "cartoagent plot panel" and step["exit_code"] == 0 and step["cell_index"] == 2
    assert step["log"].startswith("cache/items/01-panel/logs/") and (fx.root / step["log"]).is_file()
    assert (fx.tiles / "cache").is_symlink() and (fx.panel / "cache").is_symlink()     # emptied, the links stay
    # the caches of the units that ran were emptied first (an item's cache/rebuilt/ is kept); the exploration
    # unit is exactly as it was
    assert not junk[fx.tiles].exists() and not junk[fx.panel].exists()
    assert (fx.panel / "cache" / "rebuilt" / "kept.png").read_text() == "the last rebuild"
    assert {p: p.read_bytes() for p in fx.loose.rglob("*") if p.is_file()} == loose_before
    assert all((fx.root / p).is_file() for p in (NB.TILE_A, NB.TILE_B, NB.TILE_TABLE))
    # ... which leaves it never run: not ready to hand over. The one command runs it, although nothing reads
    # it, and runs nothing else
    code, st = run_json("notebook", "status", "--strict", "--runbook", root)
    assert code == 4 and st["result"]["hand_over"]["no_outputs"] == [LOOSE]
    code, out = run_json("notebook", "run", "--out-of-date", "--runbook", root)
    assert code == 3 and out["result"]["no_outputs"] == [LOOSE]
    assert out["message"].startswith("1 notebook(s) are out of date or do not hold the outputs of a run made in "
                                     f"this Runbook, in the order of a run: {LOOSE} (")
    code, out = run_json("notebook", "run", "--out-of-date", "--all", "--runbook", root)
    assert code == 0, out
    assert [r["notebook"] for r in out["result"]["ran"]] == [LOOSE] and out["result"]["skipped"] == []
    assert out["result"]["no_outputs"] == []
    # an item notebook goes through the item flow: its image is in cache/rebuilt/, its results/ stays as it was
    assert (fx.panel / "cache" / "rebuilt" / "panel.panel.png").is_file()
    assert not (fx.root / NB.PANEL_PNG).exists()
    writes = [w["path"] for s in NB.read_runfile(fx.panel_nb)["steps"] for w in s["writes"]]
    assert writes and all(w.startswith("cache/items/01-panel/rebuilt/") for w in writes)
    code, st = run_json("notebook", "status", "--strict", "01-tiles", "01-panel", "--runbook", root)
    assert code == 0 and [n["run_clean"] for n in st["result"]["notebooks"]] == [True, True]

    # a clean run by name does not empty cache/
    logs = sorted(p.name for p in (fx.tiles / "cache" / "logs").iterdir())
    code, out = run_json("notebook", "run", "01-tiles", "--runbook", root)
    assert code == 0 and "emptied" not in out["result"]
    assert sorted(p.name for p in (fx.tiles / "cache" / "logs").iterdir()) == logs

    # a deleted result: --out-of-date alone asks, --out-of-date --all makes it again
    tile = (fx.root / NB.TILE_A).read_bytes()
    (fx.root / NB.TILE_A).unlink()
    code, out = run_json("notebook", "run", "--out-of-date", "--runbook", root)
    assert code == 3 and [r["notebook"] for r in out["result"]["out_of_date"]] == [TILES, PANEL]
    code, out = run_json("notebook", "run", "--out-of-date", "01-panel", "--runbook", root)
    assert code == 4 and [r["notebook"] for r in out["result"]["rerun"]] == [TILES]
    code, out = run_json("notebook", "run", "--out-of-date", "--all", "--runbook", root)
    assert code == 0, out
    assert [r["notebook"] for r in out["result"]["ran"]] == [TILES, PANEL] and out["result"]["out_of_date"] == []
    assert "emptied" not in out["result"]
    assert (fx.root / NB.TILE_A).read_bytes() == tile
    # now nothing is out of date: a named notebook is passed over
    code, out = run_json("notebook", "run", "--out-of-date", "01-tiles", "--runbook", root)
    assert code == 0 and out["result"]["ran"] == []
    assert out["result"]["skipped"] == [{"notebook": TILES, "reason": "not out of date"}]


def test_out_of_date_all_also_runs_what_the_run_itself_put_out_of_date(unrun, run_json, monkeypatch):
    """A reader that is not on the list when the run starts, and is out of date once its maker has run, runs
    in the same call: one `--out-of-date --all` leaves nothing out of date."""
    from cartoagent.commands._notebook import run as run_cmd
    fx, root = unrun, str(unrun.root)
    assert run_json("notebook", "run", "--all", "--runbook", root)[0] == 0
    edit_tiles_step(fx)                                # the tiles will be made again, with another size
    real, calls = run_cmd.S.judge, []

    def judge(folder, *a, **k):
        state = real(folder, *a, **k)
        calls.append(list(state["out_of_date"]))
        if len(calls) == 1:                            # as when the reader only reads a file that is written again
            state = dict(state, out_of_date=[n for n in state["out_of_date"] if n != PANEL])
        return state

    monkeypatch.setattr(run_cmd.S, "judge", judge)
    code, out = run_json("notebook", "run", "--out-of-date", "--all", "--runbook", root)
    assert code == 0, out
    assert calls[0] == [TILES, PANEL] and calls[1] == [PANEL]
    # (the notebook that nothing reads was never run: the same call runs it, in its place in the order)
    assert [r["notebook"] for r in out["result"]["ran"]] == [TILES, LOOSE, PANEL]
    assert out["result"]["out_of_date"] == [] and out["result"]["no_outputs"] == []
    monkeypatch.undo()
    assert run_json("notebook", "status", "--runbook", root)[1]["result"]["out_of_date"] == []


def test_chosen_cells_are_not_a_clean_run(unrun, run_json):
    fx, root = unrun, str(unrun.root)
    code, out = run_json("notebook", "run", "01-tiles", "--cells", str(NB.TILES_STEP), "--runbook", root)
    assert code == 0, out
    ran = out["result"]["ran"]
    assert len(ran) == 1 and ran[0]["clean"] is False and ran[0]["cell_indexes"] == [1, 2, NB.TILES_STEP]
    rf = NB.read_runfile(fx.tiles_nb)
    assert [s["clean"] for s in rf["steps"]] == [False] and rf["clean"] is None
    assert (fx.root / NB.TILE_TABLE).is_file()
    assert out["result"]["out_of_date"] == [TILES, PANEL]            # not yet run clean
    # the everyday route goes on with a file that is "run clean: no", and says so
    code, out = run_json("notebook", "run", "01-panel", "--cells", str(NB.PANEL_STEP), "--runbook", root)
    assert code == 0, out
    assert any(NB.TILE_A in w and "not-run-clean" in w for w in out["warnings"] + out["result"]["warnings"])
    # an item's step writes to its cache/rebuilt/, also when only chosen cells run: never into results/
    assert (fx.panel / "cache" / "rebuilt" / "panel.panel.png").is_file()
    assert not (fx.root / NB.PANEL_PNG).exists()
    writes = [w["path"] for s in NB.read_runfile(fx.panel_nb)["steps"] for w in s["writes"]]
    assert writes and all(w.startswith("cache/items/01-panel/rebuilt/") for w in writes)
    # a clean run of the reader is refused until its maker was run clean
    code, out = run_json("notebook", "run", "01-panel", "--runbook", root)
    assert code == 4 and [r["notebook"] for r in out["result"]["rerun"]] == [TILES]
    assert {f["reason"] for f in out["result"]["rerun"][0]["files"]} == {"not-run-clean"}


def test_failures_set_the_exit_code(unrun, run_json):
    fx, root = unrun, str(unrun.root)
    (fx.loose / "scripts" / "stop.py").write_text(STOP_SCRIPT)
    NB.write_nb(fx.loose_nb, [DECL, 'nb.script("scripts/stop.py", out="cache/x")'])
    NB.write_nb(fx.tiles_nb, NB.TILES_CELLS[:2] + ["rows = [1, 2]\nrows[5]"])
    # a step that needs a decision: exit 3 with its choices
    code, out = run_json("notebook", "run", "02-loose", "--runbook", root)
    assert code == 3 and out["error"] == "AmbiguousError" and out["choices"] == ["--sample a", "--sample b"]
    assert out["message"].startswith(f"{LOOSE} cell 1: the Dataset has 2 Samples: say which one")
    assert [(f["notebook"], f["kind"], f["exit_code"]) for f in out["result"]["failed"]] == [(LOOSE, "stop", 3)]
    # Python code that fails: exit 4; the run stops there ...
    code, out = run_json("notebook", "run", "01-tiles", "02-loose", "--runbook", root)
    assert code == 4 and "IndexError" in out["message"]
    assert [f["notebook"] for f in out["result"]["failed"]] == [TILES] and out["result"]["ran"] == []
    assert out["result"]["skipped"] == [{"notebook": LOOSE, "reason": "not run: an earlier notebook failed"}]
    # ... or goes on with --keep-going; the exit code is that of the first failure, and a notebook that needs
    # one that failed is not run
    NB.write_nb(fx.loose_nb, [DECL, "X = 1"])
    code, out = run_json("notebook", "run", "01-tiles", "02-loose", "01-panel", "--keep-going", "--runbook", root)
    assert code == 4
    assert [r["notebook"] for r in out["result"]["ran"]] == [LOOSE]
    assert [f["notebook"] for f in out["result"]["failed"]] == [TILES]
    assert out["result"]["skipped"] == [
        {"notebook": PANEL, "reason": f"not run: it needs {TILES}, which was not run through"}]
    # two failures with different codes: the first one's code wins (a decision, exit 3, then Python code, exit 4)
    (fx.tiles / "scripts" / "stop.py").write_text(STOP_SCRIPT)
    NB.write_nb(fx.tiles_nb, [DECL, 'nb.script("scripts/stop.py", out="cache/x")'])
    NB.write_nb(fx.loose_nb, [DECL, "rows = [1, 2]\nrows[5]"])
    code, out = run_json("notebook", "run", "01-tiles", "02-loose", "--keep-going", "--runbook", root)
    assert code == 3 and out["error"] == "AmbiguousError" and out["choices"] == ["--sample a", "--sample b"]
    assert [(f["notebook"], f["exit_code"]) for f in out["result"]["failed"]] == [(TILES, 3), (LOOSE, 4)]
    # a step whose tool failed: exit 5
    (fx.loose / "scripts" / "stop.py").write_text(STOP_SCRIPT.replace('"exit_code": 3', '"exit_code": 5')
                                                  .replace("AmbiguousError", "ToolFailure")
                                                  .replace(', "choices": ["--sample a", "--sample b"]', "")
                                                  .replace("sys.exit(3)", "sys.exit(5)"))
    NB.write_nb(fx.loose_nb, [DECL, 'nb.script("scripts/stop.py", out="cache/x")'])
    code, out = run_json("notebook", "run", "02-loose", "--runbook", root)
    assert code == 5 and out["error"] == "ToolFailure", out
    assert [(f["notebook"], f["kind"], f["exit_code"]) for f in out["result"]["failed"]] == [(LOOSE, "step", 5)]


def test_no_save_out_of_date_by_name_and_a_kept_image(unrun, run_json):
    fx, root = unrun, str(unrun.root)
    before = fx.tiles_nb.read_bytes()
    code, out = run_json("notebook", "run", "01-tiles", "--no-save", "--timeout", "600", "--runbook", root)
    assert code == 0, out
    assert fx.tiles_nb.read_bytes() == before                        # the outputs were not written back
    rf = NB.read_runfile(fx.tiles_nb)
    assert rf["clean"]["ok"] is True and [s["clean"] for s in rf["steps"]] == [True]
    # ... which the run file says, so the run is not taken for one whose outputs are stored
    assert rf["clean"]["outputs_saved"] is False
    hand = run_json("notebook", "status", "01-tiles", "--runbook", root)[1]["result"]["hand_over"]
    assert hand["ready"] is False and TILES in hand["no_outputs"]
    assert hand["why"][TILES].startswith("the last run of this notebook did not store its outputs (it was run "
                                         "with --no-save, or the file was changed while it ran), so the file "
                                         "shows no outputs. Run: ")
    assert (fx.root / NB.TILE_A).is_file()
    # the one command runs it again, although nothing about it is out of date, and the outputs are stored
    assert TILES not in run_json("notebook", "status", "--runbook", root)[1]["result"]["out_of_date"]
    code, out = run_json("notebook", "run", "--out-of-date", "--all", "--runbook", root)
    assert code == 0 and TILES in [r["notebook"] for r in out["result"]["ran"]], out
    assert out["result"]["no_outputs"] == []
    assert run_json("notebook", "status", "--strict", "--runbook", root)[0] == 0
    # outputs cleared in an editor, the notebook otherwise up to date: the same command, and only that notebook
    NB.clear_outputs(fx.tiles_nb)
    code, out = run_json("notebook", "run", "--out-of-date", "--all", "--runbook", root)
    assert code == 0 and [r["notebook"] for r in out["result"]["ran"]] == [TILES], out
    assert run_json("notebook", "status", "--strict", "--runbook", root)[0] == 0
    # --out-of-date with names runs those of them that are out of date
    table = (fx.root / NB.TILE_TABLE).read_bytes()
    edit_tiles_step(fx)
    code, out = run_json("notebook", "run", "--out-of-date", "01-tiles", "--runbook", root)
    assert code == 0, out
    assert [r["notebook"] for r in out["result"]["ran"]] == [TILES] and out["result"]["skipped"] == []
    assert (fx.root / NB.TILE_TABLE).read_bytes() != table and "emptied" not in out["result"]
    # an item with a kept image (item.json): a clean run goes through the item flow, so the kept image stays
    # as it was and the new image is in cache/rebuilt/
    code, out = run_json("notebook", "run", "01-panel", "--runbook", root)
    assert code == 0 and not any("kept image" in w for w in out["result"]["warnings"])
    (fx.panel / "item.json").write_text('{"name": "01-panel"}\n')
    (fx.root / NB.PANEL_PNG).write_bytes(b"the kept image")
    code, out = run_json("notebook", "run", "01-panel", "--runbook", root)
    assert code == 0, out
    assert not any("kept image" in w for w in out["result"]["warnings"])
    assert (fx.root / NB.PANEL_PNG).read_bytes() == b"the kept image"
    assert (fx.panel / "cache" / "rebuilt" / "panel.panel.png").stat().st_size > 100
    assert sorted(p.name for p in (fx.panel / "results").iterdir()) == ["panel.panel.png"]
    # chosen cells are not a clean run, but they too leave the kept image as it was: the step writes to
    # cache/rebuilt/
    (fx.panel / "cache" / "rebuilt" / "panel.panel.png").unlink()
    code, out = run_json("notebook", "run", "01-panel", "--cells", str(NB.PANEL_STEP), "--runbook", root)
    assert code == 0, out
    assert not any("kept image" in w for w in out["result"]["warnings"])
    assert (fx.root / NB.PANEL_PNG).read_bytes() == b"the kept image"
    assert (fx.panel / "cache" / "rebuilt" / "panel.panel.png").stat().st_size > 100
    assert sorted(p.name for p in (fx.panel / "results").iterdir()) == ["panel.panel.png"]


def test_a_shell_that_refuses_connections_is_never_an_internal_error(unrun, run_json, monkeypatch, tmp_path):
    """Every command that starts a session: with the kernel asked for, exit code 5 and the key
    NoLocalConnection; left to cartoagent, the notebook runs without a connection."""
    import socket

    from cartoagent.notebook import runner
    from helpers import summary as SM

    def bind(self, address):
        raise PermissionError(1, "Operation not permitted")

    fx, root = unrun, str(unrun.root)
    monkeypatch.setattr(socket.socket, "bind", bind)
    monkeypatch.setenv(runner.ENV_SESSION, "kernel")
    sfx = SM.fixture_summary(tmp_path / "s")
    made = str(NB.fixture_runbook(tmp_path / "m", made=True, name="made").root)      # for the item flow
    for args in (("notebook", "run", "--all", "--runbook", root),
                 ("notebook", "run", "01-tiles", "--cells", str(NB.TILES_STEP), "--runbook", root),
                 ("notebook", "run", "01-panel", "--runbook", made),      # the item flow of figures add / verify
                 ("report", "export", "--runbook", str(sfx.root)),
                 ("report", "check", "--runbook", str(sfx.root))):
        code, out = run_json(*args)
        assert (code, out["error"], out["exit_code"]) == (5, "NoLocalConnection", 5), (args, out)
        assert out["message"].startswith(
            "nothing was run: this shell may not open a local connection, which a notebook session needs (your "
            "coding agent runs its commands in a sandbox). Do not work around it, and do not write the Report or "
            "the notebooks another way. Tell the user to allow local network access for commands in their tool, "
            "or to run this themselves in a terminal: cartoagent notebook run --out-of-date --all --runbook ")
        assert out["result"]["reason"] == "no-local-connection"
    assert NB.read_runfile(fx.tiles_nb) is None and not (sfx.summary / "results" / "report.html").exists()
    # left to cartoagent: the same commands go through, the outputs are stored
    monkeypatch.delenv(runner.ENV_SESSION)
    code, out = run_json("notebook", "run", "--all", "--runbook", root)
    assert code == 0 and [r["notebook"] for r in out["result"]["ran"]] == [TILES, PANEL], out
    code, out = run_json("notebook", "run", "--out-of-date", "--all", "--runbook", root)    # the exploration one
    assert code == 0 and [r["notebook"] for r in out["result"]["ran"]] == [LOOSE], out
    assert run_json("notebook", "status", "--runbook", root)[1]["result"]["hand_over"]["ready"] is True
    code, out = run_json("report", "export", "--runbook", str(sfx.root))
    assert code == 0, out


# ================================================================ a notebook copied from another Runbook

def _name_the_run(notebook, name):
    rf = NB.read_runfile(notebook)
    rf["clean"]["runbook"] = name
    notebook.with_name(notebook.stem + NBK.RUN_SUFFIX).write_text(json.dumps(rf, indent=1) + "\n")


def test_status_says_when_a_notebook_was_run_in_another_runbook(fx, run_json, capsys):
    root = str(fx.root)
    _name_the_run(fx.tiles_nb, "toy")                      # made here: nothing to say
    assert run_json("notebook", "status", "--strict", "--runbook", root)[0] == 0
    _name_the_run(fx.tiles_nb, "compare-models-kidney")
    _name_the_run(fx.loose_nb, "compare-models-kidney")    # also one that nothing reads
    said = ("this notebook was run in another Runbook (compare-models-kidney), so its outputs were not made here. "
            "Run: cartoagent notebook run --out-of-date --all --runbook toy")
    code, out = run_json("notebook", "status", "--runbook", root)
    hand = out["result"]["hand_over"]
    assert code == 0 and hand == {"ready": False, "no_outputs": [], "never_run": [],
                                  "why": {TILES: said, LOOSE: said},
                                  "run_elsewhere": {TILES: "compare-models-kidney", LOOSE: "compare-models-kidney"},
                                  "command": "cartoagent notebook run --out-of-date --all --runbook toy"}
    code, text = _status_text(capsys, "--runbook", root)
    assert f"      {said}" in text and "Nothing to run" not in text
    assert text.rstrip().endswith(
        "Not ready to hand over: 2 notebooks were run in another Runbook (compare-models-kidney), so their outputs "
        "were not made here. Run: cartoagent notebook run --out-of-date --all --runbook toy")
    code, out = run_json("notebook", "status", "--strict", "--runbook", root)
    assert code == 4 and out["message"] == (
        "the Runbook toy is not ready to hand over: 2 notebooks were run in another Runbook "
        f"(compare-models-kidney), so their outputs were not made here ({TILES}, {LOOSE}). "
        "Run: cartoagent notebook run --out-of-date --all --runbook toy")
    # --out-of-date lists them, although nothing about them is out of date
    code, out = run_json("notebook", "run", "--out-of-date", "--runbook", root)
    assert code == 3 and out["result"]["no_outputs"] == [TILES, LOOSE]
    code, out = run_json("--dry-run", "notebook", "run", "--out-of-date", "--all", "--runbook", root)
    assert code == 0 and out["result"]["would_run"] == [TILES, LOOSE]


def test_out_of_date_all_runs_a_notebook_that_was_run_in_another_runbook(unrun, run_json):
    root = str(unrun.root)
    code, out = run_json("notebook", "run", "--all", "--runbook", root)
    assert code == 0, out
    assert NB.read_runfile(unrun.tiles_nb)["clean"]["runbook"] == "toy"     # a run of the whole notebook names it
    _name_the_run(unrun.tiles_nb, "another")
    assert run_json("notebook", "status", "--strict", "--runbook", root)[0] == 4
    # chosen cells are not a run of the whole notebook: the record still names the other Runbook
    code, out = run_json("notebook", "run", "01-tiles", "--cells", str(NB.TILES_STEP), "--runbook", root)
    assert code == 0 and NB.read_runfile(unrun.tiles_nb)["clean"]["runbook"] == "another"
    code, out = run_json("notebook", "run", "--out-of-date", "--all", "--runbook", root)
    assert code == 0 and TILES in [r["notebook"] for r in out["result"]["ran"]]
    assert NB.read_runfile(unrun.tiles_nb)["clean"]["runbook"] == "toy"
    hand = run_json("notebook", "status", "--strict", "--runbook", root)[1]["result"]["hand_over"]
    assert hand["ready"] and hand["run_elsewhere"] == {}


# ================================================================ a file that only an old run record names

def test_a_deleted_file_that_no_needs_list_names_does_not_block_a_run(fx, run_json):
    """The record of the last run says a step read gene_sets.tsv; the file is gone and the needs list does not
    name it (the notebook was changed since). The next run is not refused for it."""
    root = str(fx.root)
    rf = NB.read_runfile(fx.panel_nb)
    rf["steps"][0]["needs"].append({"path": "gene_sets.tsv", "sha256": "0" * 64, "size": 3})
    fx.panel_nb.with_name(fx.panel_nb.stem + NBK.RUN_SUFFIX).write_text(json.dumps(rf, indent=1) + "\n")
    code, out = run_json("--dry-run", "notebook", "run", "items/01-panel", "--runbook", root)
    assert code == 0 and out["result"]["would_run"] == [PANEL], out


def test_a_missing_file_on_the_needs_list_blocks_with_a_way_out(fx, run_json):
    root = str(fx.root)
    nb = json.loads(fx.panel_nb.read_text())
    cell = next(c for c in nb["cells"] if c["cell_type"] == "code" and "needs=[" in "".join(c["source"]))
    cell["source"] = "".join(cell["source"]).replace("needs=[", 'needs=["../../gene_sets.tsv", ', 1)
    fx.panel_nb.write_text(json.dumps(nb, indent=1) + "\n")
    code, out = run_json("--dry-run", "notebook", "run", "items/01-panel", "--runbook", root)
    assert code == 4 and out["message"] == (
        "nothing was run: gene_sets.tsv (missing: it is not there, made by no notebook). A file that is not there "
        "and that no notebook makes: put it back, or, when it is no longer used, take it off the needs list in "
        "the first code cell of 01-panel and run again.")
