"""A notebook that was opened or saved in JupyterLab: what cartoagent writes into a notebook so that JupyterLab
changes as little as it can, that such a save never makes a notebook out of date, and that the next `notebook
run` puts the description of the Python behind the notebook back to its one fixed form.

What JupyterLab does was found by a real test (JupyterLab 4.6.6, started as `notebook open` starts it, driven in
a browser): a moment after a notebook opens, JupyterLab writes the full description of the Python it started
into the notebook, with the Python version of this computer, and marks the notebook as not saved unless the
file already held exactly that, version included. A save then writes what `lab_save` below writes. No test
here starts JupyterLab; the tests of a run start a notebook session and need the notebook extra.
"""

import copy
import json

import pytest

from cartoagent import notebook as NBK
from cartoagent.notebook import hashing, write
from cartoagent.notebook import status as S
from helpers import notebooks as NB

TILES = "common/01-tiles/notebooks/01-tiles.ipynb"
# what JupyterLab 4 on this kind of computer writes on a save: the last entry differs between computers
LAB_KERNELSPEC = {"display_name": "Python 3 (ipykernel)", "language": "python", "name": "python3"}
LAB_LANGUAGE_INFO = {"codemirror_mode": {"name": "ipython", "version": 3}, "file_extension": ".py",
                     "mimetype": "text/x-python", "name": "python", "nbconvert_exporter": "python",
                     "pygments_lexer": "ipython3", "version": "3.12.14"}


def lab_save(path, ids=False, counts=True):
    """Stand in for a save in JupyterLab that changed no code and no note: the description of this computer's
    Python in the notebook's metadata; with `counts`, other numbers beside the cells (as after running cells
    by hand in another order); with `ids`, new cell ids and an entry in each code cell's own metadata. The
    file is laid out as JupyterLab lays it out."""
    nb = json.loads(path.read_text(encoding="utf-8"))
    nb["metadata"]["kernelspec"] = copy.deepcopy(LAB_KERNELSPEC)
    nb["metadata"]["language_info"] = copy.deepcopy(LAB_LANGUAGE_INFO)
    for i, cell in enumerate(nb["cells"]):
        if ids:
            cell["id"] = f"0f3a9c1e-{i:04d}-4b6d-9a2e-5c7d8e9f0a1b"
        if counts and cell["cell_type"] == "code":
            cell["execution_count"] = 40 + i
            if ids:                 # a setting of one cell, made in JupyterLab's side panel: kept by a later run
                cell["metadata"] = {"tags": [], "editable": True}
            for out in cell.get("outputs") or []:
                if "execution_count" in out:
                    out["execution_count"] = 40 + i
    path.write_text(json.dumps(nb, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    return nb


def rows(root):
    return {r["notebook"]: r for r in S.judge(root)["notebooks"]}


@pytest.fixture
def env(checkout, workspace, monkeypatch):
    monkeypatch.chdir(workspace)
    for name in (NBK.ENV_CLEAN_RUN, NBK.ENV_NOTEBOOK, "JPY_SESSION_NAME", "CARTOAGENT_RUNBOOK"):
        monkeypatch.delenv(name, raising=False)
    return workspace


# ---------------------------------------------------------------- what cartoagent writes

def test_a_written_notebook_names_the_python_as_jupyterlab_does_without_a_version():
    nb = write.notebook([write.note("# A"), write.declaration(), write.show("results/a.png")])
    assert nb["metadata"]["kernelspec"] == LAB_KERNELSPEC
    assert nb["metadata"]["kernelspec"]["display_name"] == "Python 3 (ipykernel)"
    info = nb["metadata"]["language_info"]
    assert "version" not in info
    assert info == {k: v for k, v in LAB_LANGUAGE_INFO.items() if k != "version"}
    assert set(nb["metadata"]) == {"kernelspec", "language_info"}


def test_the_fixed_description_holds_nothing_of_this_computer():
    import platform
    text = json.dumps([write.KERNELSPEC, write.LANGUAGE_INFO])
    assert platform.python_version() not in text
    assert "/" not in text.replace("text/x-python", "")
    # the one number in it is the major version of the language, 3, the same on every computer
    assert write.LANGUAGE_INFO["codemirror_mode"] == {"name": "ipython", "version": 3}


def test_describe_puts_the_fixed_form_back_and_keeps_everything_else():
    meta = {"kernelspec": {"display_name": "Python 3.11 (my env)", "language": "python", "name": "myenv"},
            "language_info": dict(LAB_LANGUAGE_INFO), "cartoagent": {"kept": True}}
    assert write.describe(meta) is meta
    assert meta == {"kernelspec": write.KERNELSPEC, "language_info": write.LANGUAGE_INFO,
                    "cartoagent": {"kept": True}}
    meta["language_info"]["codemirror_mode"]["version"] = 9
    assert write.LANGUAGE_INFO["codemirror_mode"]["version"] == 3, "describe hands out copies"


def test_a_save_in_jupyterlab_adds_one_entry_to_a_written_notebook_and_moves_no_line(tmp_path):
    """The file is laid out as JupyterLab lays it out, so the only lines a save adds or changes are those of
    the Python version."""
    path = write.write(tmp_path / "a.ipynb", [write.note("# A\n\nText."), write.declaration(makes=["results/a"]),
                                              write.run_args(["info", "--json"]), write.show("results/a.png")])
    before = path.read_text(encoding="utf-8")
    assert before.endswith("}\n") and not before.endswith("\n\n")
    lab_save(path, counts=False)
    after = path.read_text(encoding="utf-8")
    gone = [line for line in before.splitlines() if line not in after.splitlines()]
    new = [line for line in after.splitlines() if line not in before.splitlines()]
    assert gone == ['   "pygments_lexer": "ipython3"']                  # the same line, now followed by a comma
    assert new == ['   "pygments_lexer": "ipython3",', '   "version": "3.12.14"']
    assert len(after.splitlines()) == len(before.splitlines()) + 1


def test_a_written_notebook_is_laid_out_as_nbformat_writes_it(tmp_path):
    nbformat = pytest.importorskip("nbformat")
    path = write.write(tmp_path / "a.ipynb", [write.note("# A"), write.declaration(needs=["x"], makes=["y"]),
                                              write.script("scripts/a.py", ["--n", "3"], out="results/a")])
    text = path.read_text(encoding="utf-8")
    assert nbformat.writes(nbformat.reads(text, as_version=4), version=4) + "\n" == text
    nbformat.validate(nbformat.reads(text, as_version=4))


# ---------------------------------------------------------------- a save is no change

def test_a_save_in_jupyterlab_leaves_the_code_hash_and_every_cell_hash_alone(tmp_path):
    path = NB.write_nb(tmp_path / "a.ipynb", NB.TILES_CELLS)
    code, cells = hashing.code_sha256(path), hashing.cells(path)
    lab_save(path, ids=True)
    assert hashing.code_sha256(path) == code
    after = hashing.cells(path)
    assert [{k: v for k, v in r.items() if k != "id"} for r in after] \
        == [{k: v for k, v in r.items() if k != "id"} for r in cells]
    assert [r["id"] for r in after] != [r["id"] for r in cells]


def test_a_save_in_jupyterlab_does_not_make_a_notebook_out_of_date(env):
    """Every notebook of a Runbook whose results are all made is saved by JupyterLab, with another description
    of the Python, other cell ids and other numbers beside the cells: the status is what it was."""
    fx = NB.fixture_runbook(env / "personal", made=True)
    before = S.judge(fx.root)
    assert before["clean"] is True and before["out_of_date"] == []
    for nb in fx.notebooks:
        saved = lab_save(nb, ids=True)
        assert saved["metadata"]["language_info"]["version"] == "3.12.14"
    after = S.judge(fx.root)
    assert after["clean"] is True and after["out_of_date"] == []
    assert after == before


def test_status_says_clean_after_a_save_in_jupyterlab(env, run_json):
    fx = NB.fixture_runbook(env / "personal", made=True)
    for nb in fx.notebooks:
        lab_save(nb, ids=True)
    code, out = run_json("notebook", "status", "--runbook", str(fx.root))
    assert code == 0 and out["result"]["clean"] is True, out
    code, out = run_json("notebook", "run", "--out-of-date", "--all", "--runbook", str(fx.root))
    assert code == 0 and out["result"]["ran"] == [], "nothing is run again because of such a save"


# ---------------------------------------------------------------- the next run puts the description back

@pytest.fixture
def ran(env, run_json, monkeypatch):
    """The small Runbook with its first notebook run once, in a real session (over pipes, the quicker way; both
    ways write the same notebook, test_nb_run)."""
    pytest.importorskip("nbclient")
    pytest.importorskip("ipykernel")
    monkeypatch.setenv("CARTOAGENT_NOTEBOOK_SESSION", "pipes")
    fx = NB.fixture_runbook(env / "personal", made=False)
    code, out = run_json("notebook", "run", "01-tiles", "--runbook", str(fx.root))
    assert code == 0 and out["result"]["ran"][0]["saved"], out
    return fx


def test_a_run_writes_the_fixed_description(ran):
    """The fixture's notebooks start with the description cartoagent wrote before ("Python 3", a name only)."""
    meta = json.loads(ran.tiles_nb.read_text())["metadata"]
    assert meta["kernelspec"] == write.KERNELSPEC and meta["language_info"] == write.LANGUAGE_INFO
    assert "version" not in meta["language_info"]


def test_a_run_after_a_save_in_jupyterlab_gives_the_same_file_as_before_the_save(ran, run_json):
    first = ran.tiles_nb.read_bytes()
    assert rows(ran.root)[TILES]["primary"] == "up-to-date"
    lab_save(ran.tiles_nb)
    assert ran.tiles_nb.read_bytes() != first
    assert b'"version": "3.12.14"' in ran.tiles_nb.read_bytes()
    assert rows(ran.root)[TILES]["primary"] == "up-to-date", "the save alone changed nothing that counts"
    code, out = run_json("notebook", "run", "01-tiles", "--runbook", str(ran.root))
    assert code == 0 and out["result"]["ran"][0]["saved"], out
    assert ran.tiles_nb.read_bytes() == first
    assert rows(ran.root)[TILES]["primary"] == "up-to-date"


def test_a_run_of_chosen_cells_puts_the_description_back_too(ran, run_json):
    lab_save(ran.tiles_nb, counts=False)
    step = str(NB.TILES_STEP)
    code, out = run_json("notebook", "run", "01-tiles", "--cells", step, "--runbook", str(ran.root))
    assert code == 0 and out["result"]["ran"][0]["saved"], out
    meta = json.loads(ran.tiles_nb.read_text())["metadata"]
    assert meta["kernelspec"] == write.KERNELSPEC and meta["language_info"] == write.LANGUAGE_INFO


def test_a_run_keeps_other_metadata_of_the_notebook(ran, run_json):
    nb = json.loads(ran.tiles_nb.read_text())
    nb["metadata"]["cartoagent_test"] = {"kept": 1}
    nb["metadata"]["kernelspec"] = {"display_name": "Python (another)", "language": "python", "name": "another"}
    ran.tiles_nb.write_text(json.dumps(nb, indent=1) + "\n")
    code, out = run_json("notebook", "run", "01-tiles", "--runbook", str(ran.root))
    assert code == 0, out
    meta = json.loads(ran.tiles_nb.read_text())["metadata"]
    assert meta["cartoagent_test"] == {"kept": 1} and meta["kernelspec"] == write.KERNELSPEC
