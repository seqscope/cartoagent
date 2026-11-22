"""Running a notebook in a fresh session (`cartoagent.notebook.runner`): clean runs, chosen cells, the one
output rule, progress lines, the `steps` list, the run file and the failure entry. The tests that start a
session need the notebook extra; steps run as real processes (`plot panel` and small saved scripts need no
Dataset). No network.
"""

import json
import sys
import textwrap

import pytest

from cartoagent import errors
from cartoagent import notebook as NBK
from cartoagent.notebook import hashing, runfile, runner
from cartoagent.notebook import write as nb_write
from helpers import notebooks as NB

DECL = "from cartoagent.nb import notebook\n\nnb = notebook(needs=[], makes=[])"
STOP_SCRIPT = textwrap.dedent('''\
    """Stop the way a cartoagent command does when it needs a decision."""
    import json
    import sys

    print("looking at the samples", file=sys.stderr)
    print(json.dumps({"ok": False, "command": "info", "exit_code": 3, "error": "AmbiguousError",
                      "message": "the Dataset has 2 Samples: say which one", "choices": ["--sample a", "--sample b"]}))
    sys.exit(3)
    ''')
BROKEN_SCRIPT = '"""Fail."""\nimport sys\nprint("cannot read the table", file=sys.stderr)\nsys.exit(5)\n'
# a saved script whose stderr line is different at every run
NOISY_SCRIPT = textwrap.dedent('''\
    """Write a small file and print a line that changes."""
    import argparse
    import sys
    import time
    from pathlib import Path

    from cartoagent import record

    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    print(f"started at {time.time()}", file=sys.stderr)
    out = Path(a.out + ".txt")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("x\\n")
    record.write(a.out, outputs=[out], script=__file__)
    ''')
# cells whose outputs differ at every run, or must never be stored
STDERR_CELL = "import sys, time\nprint(f'now {time.time()}', file=sys.stderr)\nprint('a line that stays')"
WIDGET_CELL = textwrap.dedent("""\
    import time
    from IPython.display import display
    display({"application/vnd.jupyter.widget-view+json": {"model_id": str(time.time()), "version_major": 2,
                                                          "version_minor": 0},
             "text/plain": "Map()"}, raw=True)
    display({"text/plain": f"new (not accepted) {time.time()}"}, raw=True, metadata={"cartoagent": "transient"})""")
# stands in for the process of a step: a command that gives warnings and names, and writes no file
FAKE_COMMAND_CELL = textwrap.dedent("""\
    import json
    from cartoagent import nb as helper

    def process(self, argv, env, log_path, live=None):
        return 0, json.dumps({"ok": True, "result": {}, "warnings": ["draft names applied to 2 factors"],
                              "names": {"kid": {"t12-f48": {"draft_used": True, "table": "names/kid.tsv"}}},
                              "genes_all_kept": {"kid": 12}}), []

    helper.Notebook._process = process""")


@pytest.fixture
def fx(checkout, workspace, monkeypatch):
    """The small notebook Runbook, not yet run, as a personal Runbook of an isolated Workspace."""
    pytest.importorskip("nbclient")
    pytest.importorskip("ipykernel")
    monkeypatch.chdir(workspace)
    for name in (NBK.ENV_CLEAN_RUN, NBK.ENV_NOTEBOOK, "JPY_SESSION_NAME", "CARTOAGENT_RUNBOOK"):
        monkeypatch.delenv(name, raising=False)
    return NB.fixture_runbook(workspace / "personal", made=False)


def cells_of(path):
    """The cells of a notebook file, with each stored output text as one text (the file keeps lists of lines)."""
    cells = json.loads(path.read_text())["cells"]
    for cell in cells:
        for o in cell.get("outputs", []):
            if isinstance(o.get("text"), list):
                o["text"] = "".join(o["text"])
            for kind, value in (o.get("data") or {}).items():
                if isinstance(value, list):
                    o["data"][kind] = "".join(value)
    return cells


def stored_outputs(path):
    """Everything a notebook file stores apart from its cells' code and notes, as one text."""
    nb = json.loads(path.read_text())
    return json.dumps([[c.get("outputs", []) for c in nb["cells"]], nb["metadata"]])


def texts(cell):
    """Every text stored in the outputs of a cell, as one text."""
    out = []
    for o in cell.get("outputs", []):
        out.append("".join(o.get("text", "")) if o["output_type"] == "stream" else json.dumps(o.get("data", {})))
    return "\n".join(out)


def keys(path, index, count=1):
    sha = {r["index"]: r for r in hashing.cells(path)}[index]["cell_sha256"]
    return [hashing.step_key(sha, n) for n in range(count)]


# ---------------------------------------------------------------- the one output rule (no session)

def nb_with_outputs(embed):
    decl = f"from cartoagent.nb import notebook\nnb = notebook(needs=[], makes=[], embed_images={embed})"
    return {"cells": [
        {"cell_type": "markdown", "id": "t", "metadata": {}, "source": "# a note"},
        {"cell_type": "code", "id": "a", "metadata": {}, "execution_count": 1, "source": decl, "outputs": [
            {"output_type": "stream", "name": "stdout", "text": "working folder: common/01-tiles\n"},
            {"output_type": "stream", "name": "stderr", "text": "a warning from a library\n"}]},
        {"cell_type": "code", "id": "b", "metadata": {}, "execution_count": 2, "source": "x", "outputs": [
            {"output_type": "display_data", "metadata": {}, "data": {"text/markdown": "`cartoagent info`"}},
            {"output_type": "display_data", "metadata": {},
             "data": {"application/vnd.jupyter.widget-view+json": {"model_id": "m"}, "text/plain": "Map()"}},
            {"output_type": "display_data", "metadata": {"cartoagent": "transient"}, "data": {"text/plain": "new"}},
            {"output_type": "display_data", "metadata": {"image/png": {"width": 10}}, "data": {"image/png": "AAAA"}},
            {"output_type": "execute_result", "execution_count": 2, "metadata": {},
             "data": {"image/png": "BBBB", "text/plain": "<Figure>"}}]}],
        "metadata": {"widgets": {"state": {}}, "kernelspec": {"name": "python3"}},
        "nbformat": 4, "nbformat_minor": 5}


def test_output_rule_removes_stderr_widgets_transient_displays_and_images():
    nb = runner.clean_outputs(nb_with_outputs(False))
    assert nb["metadata"] == {"kernelspec": {"name": "python3"}}
    assert nb["cells"][1]["outputs"] == [
        {"output_type": "stream", "name": "stdout", "text": "working folder: common/01-tiles\n"}]
    outs = nb["cells"][2]["outputs"]
    assert [o["data"] for o in outs] == [{"text/markdown": "`cartoagent info`"}, {"text/plain": "<Figure>"}]
    assert nb["cells"][0] == {"cell_type": "markdown", "id": "t", "metadata": {}, "source": "# a note"}
    assert nb["cells"][2]["execution_count"] == 2


def test_output_rule_keeps_images_when_the_notebook_says_embed_images():
    outs = runner.clean_outputs(nb_with_outputs(True))["cells"][2]["outputs"]
    assert [sorted(o["data"]) for o in outs] == [["text/markdown"], ["image/png"], ["image/png", "text/plain"]]
    assert outs[1]["metadata"] == {"image/png": {"width": 10}}


def test_missing_extra_is_named(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "nbclient", None)
    with pytest.raises(errors.UserFixableError) as e:
        runner.run_clean(tmp_path / "x.ipynb")
    assert str(e.value) == "install the notebook extra: pip install 'cartoagent[notebook]'"


# ---------------------------------------------------------------- a clean run

def test_clean_run_uses_this_interpreter_and_writes_outputs_back(fx, monkeypatch, tmp_path):
    # a registered python3 kernel that points somewhere else must not be used
    spec = tmp_path / "jupyter" / "kernels" / "python3"
    spec.mkdir(parents=True)
    (spec / "kernel.json").write_text(json.dumps({
        "argv": ["/no/such/python", "-m", "ipykernel_launcher", "-f", "{connection_file}"],
        "display_name": "Python 3", "language": "python"}))
    monkeypatch.setenv("JUPYTER_PATH", str(tmp_path / "jupyter"))
    which = "import os, sys\nprint(sys.executable)\nprint(os.environ['CARTOAGENT_CLEAN_RUN'], " \
            "os.environ['MPLBACKEND'], os.path.basename(os.environ['CARTOAGENT_NOTEBOOK']))"
    NB.write_nb(fx.tiles_nb, NB.TILES_CELLS + [which])
    before = json.loads(fx.tiles_nb.read_text())
    code = hashing.code_sha256(fx.tiles_nb)
    lines = []
    out = runner.run_clean(fx.tiles_nb, progress=lines.append)
    assert out["ok"] is True and out["clean"] is True and out["saved"] is True
    assert out["notebook"] == "common/01-tiles/notebooks/01-tiles.ipynb"
    assert out["cells"] == 5 and out["cell_indexes"] == [1, 2, 3, 4, 5]
    after = json.loads(fx.tiles_nb.read_text())
    after["cells"] = cells_of(fx.tiles_nb)
    # the session is this Python, with the variables of a clean run
    assert texts(after["cells"][5]).splitlines() == [sys.executable, "1 Agg 01-tiles.ipynb"]
    # outputs and counts only: the code and everything else of the file are as before, apart from the description
    # of the Python, which a run puts into its fixed form (so that a save in JupyterLab changes nothing)
    assert hashing.code_sha256(fx.tiles_nb) == code
    assert after["metadata"] == nb_write.describe(dict(before["metadata"]))
    assert [(c["cell_type"], c["id"], c["source"]) for c in after["cells"]] == \
        [(c["cell_type"], c["id"], c["source"]) for c in before["cells"]]
    assert [c.get("execution_count") for c in after["cells"]] == [None, 1, 2, 3, 4, 5]
    assert texts(after["cells"][1]) == "working folder: common/01-tiles\n"
    step = after["cells"][NB.TILES_STEP]["outputs"]
    assert [o["output_type"] for o in step] == ["display_data"]
    assert step[0]["data"]["text/markdown"].startswith(
        "`python scripts/tiles.py --seed 1 --size 24 --out results/tiles`")
    assert "tile  size" in texts(after["cells"][4])
    # the run file: the step, clean, with a clean block; the file the run collected its steps in is gone
    rf = NB.read_runfile(fx.tiles_nb)
    assert NBK.runfile_problems(rf) == []
    assert [s["key"] for s in rf["steps"]] == keys(fx.tiles_nb, NB.TILES_STEP)
    assert rf["steps"][0]["clean"] is True and hashing.is_current(fx.tiles_nb, rf["steps"][0])
    assert rf["clean"]["ok"] is True and rf["clean"]["code_sha256"] == code and rf["last_failure"] is None
    assert not runfile.path_of(fx.tiles_nb, partial=True).exists()
    assert (fx.tiles / "results" / "tiles.a.png").is_file()
    # the steps list
    assert [(s["key"], s["cell_index"], s["command"], s["exit_code"]) for s in out["steps"]] == \
        [(rf["steps"][0]["key"], NB.TILES_STEP, "python scripts/tiles.py", 0)]
    log = out["steps"][0]["log"]
    assert log == "common/01-tiles/cache/logs/" + hashing.log_name(rf["steps"][0]["key"])
    assert (fx.root / log).is_file()
    # one line when each cell starts and one when it ends
    assert len(lines) == 10
    assert lines[4] == 'common/01-tiles 01-tiles.ipynb [3/5] cell 3: nb.script("scripts/tiles.py", seed=SEED, ' \
                       'size=SIZE, out="re ...'
    assert all(end.startswith(start + "  ok ") and end.endswith(" s") for start, end in zip(lines[::2], lines[1::2]))


def test_progress_lines_go_to_stderr(fx, capsys):
    NB.write_nb(fx.loose_nb, [DECL, "A = 1"])
    assert runner.run_clean(fx.loose_nb)["ok"] is True
    err = capsys.readouterr().err.splitlines()
    assert err == ["common/02-loose 02-loose.ipynb [1/2] cell 0: from cartoagent.nb import notebook",
                   "common/02-loose 02-loose.ipynb [1/2] cell 0: from cartoagent.nb import notebook  ok 0 s",
                   "common/02-loose 02-loose.ipynb [2/2] cell 1: A = 1",
                   "common/02-loose 02-loose.ipynb [2/2] cell 1: A = 1  ok 0 s"]


def test_no_save_leaves_the_notebook_file_and_writes_the_run_file(fx):
    before = fx.loose_nb.read_bytes()
    out = runner.run_clean(fx.loose_nb, save=False, progress=lambda line: None)
    assert out["ok"] is True and out["saved"] is False
    assert fx.loose_nb.read_bytes() == before
    rf = NB.read_runfile(fx.loose_nb)
    assert [s["key"] for s in rf["steps"]] == keys(fx.loose_nb, NB.LOOSE_STEP) and rf["clean"]["ok"] is True


def test_two_runs_give_the_same_file(fx):
    (fx.loose / "scripts" / "noisy.py").write_text(NOISY_SCRIPT)
    NB.write_nb(fx.loose_nb, [DECL, 'nb.script("scripts/noisy.py", out="cache/noisy")', STDERR_CELL, WIDGET_CELL])
    quiet = lambda line: None     # noqa: E731
    first = runner.run_clean(fx.loose_nb, progress=quiet)
    assert first["ok"] is True
    one = fx.loose_nb.read_bytes()
    log_one = (fx.root / first["steps"][0]["log"]).read_text()
    second = runner.run_clean(fx.loose_nb, progress=quiet)
    assert second["ok"] is True
    assert fx.loose_nb.read_bytes() == one
    # the changing lines were really there: the step's own line is in its log, and it differs between the runs
    log_two = (fx.root / second["steps"][0]["log"]).read_text()
    assert "started at " in log_one and "started at " in log_two and log_one != log_two
    stored = stored_outputs(fx.loose_nb)
    assert '"stderr"' not in stored and "widget-view" not in stored and "not accepted" not in stored \
        and "now " not in stored and "started at" not in stored and '"widgets"' not in stored
    assert texts(cells_of(fx.loose_nb)[2]) == "a line that stays\n"
    assert cells_of(fx.loose_nb)[3]["outputs"] == []
    # no machine path in the file
    assert str(fx.root) not in one.decode()


def test_python_error_keeps_the_old_run_file_and_sets_last_failure(fx):
    quiet = lambda line: None     # noqa: E731
    assert runner.run_clean(fx.tiles_nb, progress=quiet)["ok"] is True
    good_nb = fx.tiles_nb.read_bytes()
    old = NB.read_runfile(fx.tiles_nb)
    NB.write_nb(fx.tiles_nb, NB.TILES_CELLS + ["rows = [1, 2]\nrows[5]", "AFTER = 1"])
    edited = fx.tiles_nb.read_bytes()
    lines = []
    out = runner.run_clean(fx.tiles_nb, progress=lines.append)
    assert out["ok"] is False and (out["kind"], out["exit_code"], out["cell_index"], out["cell_id"]) == \
        ("python", 4, 5, "c5")
    assert out["message"] == "IndexError: list index out of range" and out["choices"] is None
    assert "rows[5]" in out["traceback"] and "\x1b" not in out["traceback"]
    assert out["cells"] == 4 and [s["cell_index"] for s in out["steps"]] == [NB.TILES_STEP]
    assert lines[-1].startswith("common/01-tiles 01-tiles.ipynb [5/6] cell 5: rows = [1, 2]  failed ")
    # the notebook file is not written, the old steps and clean block stay, the failure is noted
    assert fx.tiles_nb.read_bytes() == edited != good_nb
    rf = NB.read_runfile(fx.tiles_nb)
    assert NBK.runfile_problems(rf) == []
    assert rf["steps"] == old["steps"] and rf["clean"] == old["clean"]
    fail = rf["last_failure"]
    assert {k: fail[k] for k in ("cell_index", "cell_id", "kind", "exit_code", "message", "choices")} == \
        {"cell_index": 5, "cell_id": "c5", "kind": "python", "exit_code": 4,
         "message": "IndexError: list index out of range", "choices": None}
    assert fail["code_sha256"] == hashing.code_sha256(fx.tiles_nb) != old["clean"]["code_sha256"]
    assert not runfile.path_of(fx.tiles_nb, partial=True).exists()


def test_step_that_needs_a_decision_comes_back_with_its_choices(fx):
    (fx.loose / "scripts" / "stop.py").write_text(STOP_SCRIPT)
    NB.write_nb(fx.loose_nb, [DECL, 'nb.script("scripts/stop.py", out="cache/x")', "AFTER = 1"])
    lines = []
    out = runner.run_clean(fx.loose_nb, progress=lines.append)
    assert out["ok"] is False and (out["kind"], out["exit_code"], out["cell_index"]) == ("stop", 3, 1)
    assert out["message"] == "the Dataset has 2 Samples: say which one"
    assert out["choices"] == ["--sample a", "--sample b"]
    key = keys(fx.loose_nb, 1)[0]
    assert out["log"] == "common/02-loose/cache/logs/" + hashing.log_name(key)
    assert "looking at the samples" in (fx.root / out["log"]).read_text()
    assert [(s["key"], s["exit_code"]) for s in out["steps"]] == [(key, 3)]
    assert lines[-1].startswith("common/02-loose 02-loose.ipynb [2/3] cell 1: nb.script(") \
        and "  needs a decision " in lines[-1]
    # never run before: a run file with no steps and the failure
    rf = NB.read_runfile(fx.loose_nb)
    assert NBK.runfile_problems(rf) == []
    assert rf["steps"] == [] and rf["clean"] is None
    assert (rf["last_failure"]["kind"], rf["last_failure"]["exit_code"], rf["last_failure"]["choices"]) == \
        ("stop", 3, ["--sample a", "--sample b"])


def test_failed_step_gives_its_exit_code(fx):
    (fx.loose / "scripts" / "broken.py").write_text(BROKEN_SCRIPT)
    NB.write_nb(fx.loose_nb, [DECL, 'nb.script("scripts/broken.py", out="cache/x")'])
    out = runner.run_clean(fx.loose_nb, progress=lambda line: None)
    assert (out["ok"], out["kind"], out["exit_code"], out["cell_index"]) == (False, "step", 5, 1)
    assert out["message"] == "python scripts/broken.py ended with exit code 5"
    assert "cannot read the table" in (fx.root / out["log"]).read_text()
    assert NB.read_runfile(fx.loose_nb)["last_failure"]["kind"] == "step"


def test_decision_still_comes_through_when_no_step_line_is_found(fx, monkeypatch):
    # the lines of the steps cannot be read: the step the cell helper noted in the partial run file is used
    (fx.loose / "scripts" / "stop.py").write_text(STOP_SCRIPT)
    NB.write_nb(fx.loose_nb, [DECL, 'nb.script("scripts/stop.py", out="cache/x")'])
    monkeypatch.setattr(runner, "_step_lines", lambda path, rel=None: [])
    out = runner.run_clean(fx.loose_nb, progress=lambda line: None)
    assert (out["ok"], out["kind"], out["exit_code"], out["cell_index"]) == (False, "stop", 3, 1)
    assert out["message"] == "the Dataset has 2 Samples: say which one"
    assert out["choices"] == ["--sample a", "--sample b"] and out["steps"] == []
    assert NB.read_runfile(fx.loose_nb)["last_failure"]["choices"] == ["--sample a", "--sample b"]
    assert not runfile.path_of(fx.loose_nb, partial=True).exists()


# a cell that changes the notebook file while the notebook runs, as a save in JupyterLab would
EDIT_CELL = textwrap.dedent("""\
    import json, os
    _p = os.environ["CARTOAGENT_NOTEBOOK"]
    _nb = json.load(open(_p))
    _nb["cells"][{index}]["source"] = {source!r}
    json.dump(_nb, open(_p, "w"), indent=1)""")


def test_code_changed_while_it_ran_writes_nothing(fx):
    quiet = lambda line: None     # noqa: E731
    assert runner.run_clean(fx.tiles_nb, progress=quiet)["ok"] is True
    old = NB.read_runfile(fx.tiles_nb)
    NB.write_nb(fx.tiles_nb, NB.TILES_CELLS + [EDIT_CELL.format(index=2, source="SEED = 1\nSIZE = 30")])
    out = runner.run_clean(fx.tiles_nb, progress=quiet)
    assert (out["ok"], out["kind"], out["exit_code"], out["cell_index"], out["cell_id"]) == \
        (False, "python", 4, None, None)
    assert "was changed while it ran" in out["message"] and "Run it again." in out["message"]
    # the notebook is as the cell left it (no output written back); the old steps and clean block stay
    after = json.loads(fx.tiles_nb.read_text())
    assert after["cells"][2]["source"] == "SEED = 1\nSIZE = 30"
    assert all(c.get("outputs") in (None, []) for c in after["cells"])
    rf = NB.read_runfile(fx.tiles_nb)
    assert NBK.runfile_problems(rf) == []
    assert rf["steps"] == old["steps"] and rf["clean"] == old["clean"]
    assert rf["last_failure"]["cell_index"] is None and rf["last_failure"]["exit_code"] == 4
    assert not runfile.path_of(fx.tiles_nb, partial=True).exists()


def test_note_changed_while_it_ran_is_kept(fx):
    NB.write_nb(fx.tiles_nb, NB.TILES_CELLS + [EDIT_CELL.format(index=0, source="A NOTE WRITTEN BY THE USER")])
    code = hashing.code_sha256(fx.tiles_nb)
    out = runner.run_clean(fx.tiles_nb, progress=lambda line: None)
    assert out["ok"] is True and out["saved"] is False
    assert "was changed while it ran" in out["warning"] and "left as it is" in out["warning"]
    after = json.loads(fx.tiles_nb.read_text())
    assert after["cells"][0]["source"] == "A NOTE WRITTEN BY THE USER"
    assert all(c.get("outputs") in (None, []) for c in after["cells"])
    # the code is the same, so the run file is written
    rf = NB.read_runfile(fx.tiles_nb)
    assert NBK.runfile_problems(rf) == []
    assert [s["key"] for s in rf["steps"]] == keys(fx.tiles_nb, NB.TILES_STEP)
    assert rf["clean"]["ok"] is True and rf["clean"]["code_sha256"] == code and rf["last_failure"] is None
    # an untouched file gives no warning
    NB.write_nb(fx.loose_nb, [DECL, "A = 1"])
    assert "warning" not in runner.run_clean(fx.loose_nb, progress=lambda line: None)


def test_session_that_ends_is_reported(fx):
    NB.write_nb(fx.loose_nb, [DECL, "import os\nos._exit(1)", "AFTER = 1"])
    before = fx.loose_nb.read_bytes()
    out = runner.run_clean(fx.loose_nb, progress=lambda line: None)
    assert (out["ok"], out["kind"], out["exit_code"], out["cell_index"]) == (False, "python", 4, 1)
    assert out["message"] == "the session ended while cell 1 ran"
    assert fx.loose_nb.read_bytes() == before
    fail = NB.read_runfile(fx.loose_nb)["last_failure"]
    assert (fail["cell_index"], fail["message"]) == (1, "the session ended while cell 1 ran")
    assert not runfile.path_of(fx.loose_nb, partial=True).exists()


def test_stop_from_outside_leaves_the_old_run_file(fx):
    quiet = lambda line: None     # noqa: E731
    assert runner.run_clean(fx.tiles_nb, progress=quiet)["ok"] is True
    nb_before, rf_before = fx.tiles_nb.read_bytes(), NB.read_runfile(fx.tiles_nb)
    lines = []

    def stop_at_the_second_cell(line):
        lines.append(line)
        if " [2/" in line:
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        runner.run_clean(fx.tiles_nb, progress=stop_at_the_second_cell)
    assert len(lines) == 3
    assert fx.tiles_nb.read_bytes() == nb_before and NB.read_runfile(fx.tiles_nb) == rf_before
    assert not runfile.path_of(fx.tiles_nb, partial=True).exists()


def test_cell_that_runs_too_long_fails(fx):
    NB.write_nb(fx.loose_nb, [DECL, "import time\ntime.sleep(60)"])
    out = runner.run_clean(fx.loose_nb, timeout=2, progress=lambda line: None)
    assert (out["ok"], out["kind"], out["exit_code"], out["cell_index"]) == (False, "python", 4, 1)
    assert out["message"] == "cell 1 ran longer than 2 s (--timeout)"
    assert NB.read_runfile(fx.loose_nb)["last_failure"]["cell_index"] == 1


def test_unreadable_needs_makes_list_fails_without_a_session(fx):
    NB.write_nb(fx.loose_nb, ["A = 1"])
    out = runner.run_clean(fx.loose_nb, progress=lambda line: None)
    assert (out["ok"], out["exit_code"], out["cells"]) == (False, 4, 0)
    assert "needs / makes list" in out["message"]
    assert NB.read_runfile(fx.loose_nb) is None


def test_steps_list_has_warnings_and_names(fx):
    NB.write_nb(fx.loose_nb, [DECL, FAKE_COMMAND_CELL,
                              'for layer in ["a", "b"]:\n    nb.step("draw factors", "kid", l=layer, out="cache/m")'])
    out = runner.run_clean(fx.loose_nb, progress=lambda line: None)
    assert out["ok"] is True
    key_a, key_b = keys(fx.loose_nb, 2, count=2)
    assert out["steps"] == [
        {"key": key, "cell_index": 2, "command": "cartoagent draw factors", "exit_code": 0,
         "warnings": ["draft names applied to 2 factors"],
         "names": {"kid": {"t12-f48": {"draft_used": True, "table": "names/kid.tsv"}}},
         "genes_all_kept": {"kid": 12}, "log": "common/02-loose/cache/logs/" + hashing.log_name(key)}
        for key in (key_a, key_b)]
    assert "- draft names used" in texts(cells_of(fx.loose_nb)[2])
    # a second run does not repeat the steps of the first
    again = runner.run_clean(fx.loose_nb, progress=lambda line: None)
    assert [s["key"] for s in again["steps"]] == [key_a, key_b]


def test_real_run_file_equals_write_runfile(fx):
    quiet = lambda line: None     # noqa: E731
    for path in fx.notebooks:
        assert runner.run_clean(path, progress=quiet)["ok"] is True
    real = {path: NB.read_runfile(path) for path in fx.notebooks}
    plan = [
        (fx.tiles_nb, {"cell": NB.TILES_STEP, "command": "python scripts/tiles.py",
                       "record": "common/01-tiles/results/tiles.provenance.json",
                       "reads": ["common/01-tiles/scripts/tiles.py"],
                       "writes": [NB.TILE_A, NB.TILE_B, NB.TILE_TABLE,
                                  "common/01-tiles/results/tiles.provenance.json"]}),   # a Record is a write too
        (fx.loose_nb, {"cell": NB.LOOSE_STEP, "command": "python scripts/loose.py",
                       "record": "common/02-loose/results/loose.provenance.json",
                       "reads": ["common/02-loose/scripts/loose.py"],
                       "writes": [NB.LOOSE_TABLE, "common/02-loose/results/loose.provenance.json"]}),
        # `plot panel` names its PDF before its PNG; a step of an item notebook writes to cache/rebuilt/
        (fx.panel_nb, {"cell": NB.PANEL_STEP, "command": "cartoagent plot panel",
                       "record": "items/01-panel/cache/rebuilt/panel.panel.plot.provenance.json",
                       "reads": [NB.TILE_A, NB.TILE_B], "writes": ["items/01-panel/cache/rebuilt/panel.panel.pdf", "items/01-panel/cache/rebuilt/panel.panel.png",
                                  "items/01-panel/cache/rebuilt/panel.panel.plot.provenance.json"]}),
    ]
    for path, step in plan:
        got = real[path]
        clean = got["clean"]
        assert set(clean) == {"ok", "date", "code_sha256", "seconds", "cartoagent"}
        made = NB.write_runfile(path, [step], clean={"date": clean["date"], "seconds": clean["seconds"],
                                                     "cartoagent": clean["cartoagent"]})
        assert got == made
        assert NBK.runfile_problems(got) == []
        assert set(clean["cartoagent"]) == {"version", "commit"}
    assert not (fx.root / NB.PANEL_PNG).exists() and not (fx.root / NB.PANEL_PDF).exists()


# ---------------------------------------------------------------- chosen cells

def test_chosen_cells_run_alone_and_are_not_clean(fx):
    quiet = lambda line: None     # noqa: E731
    (fx.tiles / "scripts" / "noisy.py").write_text(NOISY_SCRIPT)
    cells = NB.TILES_CELLS + [
        'OUT = "cache/noisy"\nnb.script("scripts/noisy.py", out="cache/first")',        # 5: sets a name, has a step
        "import os\nprint('free cell ran')",                                              # 6: free
        'nb.script("scripts/noisy.py", out=OUT)\nprint(SEED, os.sep)',                   # 7: the chosen cell (free)
        'nb.script("scripts/noisy.py", out="cache/last")',                                # 8: below the chosen cell
    ]
    NB.write_nb(fx.tiles_nb, cells)
    assert runner.run_clean(fx.tiles_nb, progress=quiet)["ok"] is True
    clean_nb = cells_of(fx.tiles_nb)
    clean_rf = NB.read_runfile(fx.tiles_nb)
    assert len(clean_rf["steps"]) == 4
    tiles_before = (fx.tiles / "results" / "tiles.a.png").stat().st_mtime_ns
    for name in ("first", "noisy", "last"):
        (fx.tiles / "cache" / f"{name}.txt").unlink()

    lines = []
    out = runner.run_cells(fx.tiles_nb, [7], progress=lines.append)
    assert out["ok"] is True and out["clean"] is False
    # the declaration, the constants and the free cell above, then the chosen cell; no step cell above or below
    assert out["cell_indexes"] == [1, 2, 6, 7] and out["cells"] == 4
    assert [ln for ln in lines if "ok" not in ln.split(":")[-1]][-1].startswith(
        "common/01-tiles 01-tiles.ipynb [4/4] cell 7: nb.script(")
    assert (fx.tiles / "results" / "tiles.a.png").stat().st_mtime_ns == tiles_before
    made = {name: (fx.tiles / "cache" / f"{name}.txt").exists() for name in ("first", "noisy", "last")}
    assert made == {"first": False, "noisy": True, "last": False}      # OUT came from the line that sets it
    key = keys(fx.tiles_nb, 7)[0]
    assert [(s["key"], s["cell_index"]) for s in out["steps"]] == [(key, 7)]
    # the run file: only the chosen cell's entry is replaced, with clean false; the clean block stays
    rf = NB.read_runfile(fx.tiles_nb)
    assert NBK.runfile_problems(rf) == []
    assert rf["clean"] == clean_rf["clean"] and rf["last_failure"] is None
    assert [s["key"] for s in rf["steps"]] == [s["key"] for s in clean_rf["steps"]]
    assert [s["clean"] for s in rf["steps"]] == [True, True, False, True]
    assert rf["steps"][2]["key"] == key and hashing.is_current(fx.tiles_nb, rf["steps"][2])
    assert [s for s in rf["steps"] if s["key"] != key] == [s for s in clean_rf["steps"] if s["key"] != key]
    assert not runfile.path_of(fx.tiles_nb, partial=True).exists()
    # the notebook: new outputs for the cells that ran, the others as they were
    after = cells_of(fx.tiles_nb)
    for i in (3, 4, 5, 8):
        assert after[i] == clean_nb[i]
    assert [after[i]["execution_count"] for i in (1, 2, 6, 7)] == [1, 2, 3, 4]
    assert texts(after[6]) == "free cell ran\n"
    assert "1 /" in texts(after[7]) or "1 \\\\" in texts(after[7])
    md = [o for o in after[7]["outputs"] if o["output_type"] == "display_data"]
    assert len(md) == 1 and md[0]["data"]["text/markdown"].startswith("`python scripts/noisy.py --out cache/noisy`")
    assert "running:" not in json.dumps(after[7]["outputs"]) and '"stderr"' not in stored_outputs(fx.tiles_nb)
    assert hashing.code_sha256(fx.tiles_nb) == clean_rf["clean"]["code_sha256"]


def test_chosen_cell_that_fails_changes_no_file(fx):
    (fx.loose / "scripts" / "broken.py").write_text(BROKEN_SCRIPT)
    NB.write_nb(fx.loose_nb, NB.LOOSE_CELLS + ['nb.script("scripts/broken.py", out="cache/x")'])
    NB.write_runfile(fx.loose_nb, [], clean=True)
    nb_before, rf_before = fx.loose_nb.read_bytes(), NB.read_runfile(fx.loose_nb)
    out = runner.run_cells(fx.loose_nb, [2], progress=lambda line: None)
    assert (out["ok"], out["clean"], out["kind"], out["exit_code"], out["cell_index"]) == (False, False, "step", 5, 2)
    assert fx.loose_nb.read_bytes() == nb_before and NB.read_runfile(fx.loose_nb) == rf_before


def test_chosen_cells_with_no_save_leave_the_notebook_file(fx):
    quiet = lambda line: None     # noqa: E731
    assert runner.run_clean(fx.loose_nb, progress=quiet)["ok"] is True
    before = fx.loose_nb.read_bytes()
    out = runner.run_cells(fx.loose_nb, [NB.LOOSE_STEP], save=False, progress=quiet)
    assert out["ok"] is True and out["clean"] is False and out["saved"] is False and "warning" not in out
    assert fx.loose_nb.read_bytes() == before
    rf = NB.read_runfile(fx.loose_nb)
    assert [s["clean"] for s in rf["steps"]] == [False] and rf["clean"]["ok"] is True


def test_chosen_cells_must_be_code_cells(fx):
    with pytest.raises(errors.UserFixableError) as e:
        runner.run_cells(fx.tiles_nb, [0, 9])
    assert "cell 0, 9 is not a code cell with code. Its code cells: 1, 2, 3, 4" in str(e.value)
    with pytest.raises(errors.UserFixableError):
        runner.run_cells(fx.tiles_nb, [])


def test_a_file_that_is_not_a_runbook_notebook_is_refused(fx, tmp_path):
    loose = NB.write_nb(tmp_path / "x.ipynb", [DECL])
    with pytest.raises(errors.UserFixableError):
        runner.run_clean(loose)


# ------------------------------------------------------------------------------------------------ the Report notebook

def test_clean_run_of_the_report_notebook_goes_ahead_when_a_needed_file_is_not_good_to_read(tmp_path, monkeypatch):
    """`cartoagent report export` makes this run before it judges: a stop here would mean no page instead of a
    Draft. The cells run in a real session with the real cartoagent.report.claims and check functions."""
    pytest.importorskip("nbclient")
    pytest.importorskip("ipykernel")
    from cartoagent.notebook import status
    from cartoagent.report import claims, shapes
    from helpers import summary as SM
    monkeypatch.chdir(tmp_path)
    for name in (NBK.ENV_CLEAN_RUN, NBK.ENV_NOTEBOOK, shapes.ENV_COLLECT, "JPY_SESSION_NAME", "CARTOAGENT_RUNBOOK"):
        monkeypatch.delenv(name, raising=False)
    sfx = SM.fixture_summary(tmp_path)
    report_nb = sfx.rel(sfx.notebook)

    def row():
        judged = status.judge(sfx.root)
        assert NBK.status_problems(judged) == []
        return judged, next(r for r in judged["notebooks"] if r["notebook"] == report_nb)

    out = runner.run_clean(sfx.notebook, progress=lambda line: None)
    assert out["ok"] is True and out["clean"] is True
    judged, r = row()
    assert r["categories"] == ["up-to-date"] and r["out_of_date"] is False and r["run_clean"] is True
    assert judged["clean"] is True
    c = json.loads((sfx.summary / shapes.COLLECTED_FILE).read_text())
    assert shapes.collected_problems(c) == [] and c["clean"] is True and c["errors"] == []
    assert len(c["warnings"]) == 2 and all("is not a display item" in w for w in c["warnings"])
    assert claims.unmatched(claims.load(sfx.claims), c["numbers"], [f["id"] for f in c["figures"]]) == []
    assert str(tmp_path) not in sfx.notebook.read_text()               # no machine path in the stored outputs
    # a result the Report notebook needs is edited by hand: the run goes ahead to the end all the same ...
    table = sfx.root / SM.FLOW_TABLE
    table.write_text(table.read_text().replace("0.", "9."))
    assert status.good_to_read(sfx.root, SM.FLOW_TABLE) == (False, "changed-by-hand")
    out = runner.run_clean(sfx.notebook, progress=lambda line: None)
    assert out["ok"] is True and out["clean"] is True
    assert NB.read_runfile(sfx.notebook)["last_failure"] is None
    # ... and the status then says that what it read is not good to read
    judged, r = row()
    assert r["out_of_date"] is True and judged["clean"] is False
    assert [(y["path"], y["reason"]) for y in r["why"] if y.get("detail") == "needs-not-ready"] == [
        (SM.FLOW_TABLE, "changed-by-hand")]
