"""cartoagent.notebook.stored: whether a notebook file holds the outputs of a run of the whole notebook. No
kernel: the files are written as a run leaves them (tests/helpers/notebooks.py)."""

import json

from cartoagent import runbook
from cartoagent.notebook import stored
from helpers import notebooks as NB

DECL = 'from cartoagent.nb import notebook\n\nnb = notebook(needs=[], makes=[])'
RUN = "cartoagent notebook run 02-loose --runbook toy"


def _fx(tmp_path):
    return NB.fixture_runbook(tmp_path, made=True)


def _set(path, index, **fields):
    nb = json.loads(path.read_text())
    nb["cells"][index].update(fields)
    path.write_text(json.dumps(nb))


def test_a_notebook_as_a_run_leaves_it_is_ok(tmp_path):
    fx = _fx(tmp_path)
    for path in fx.notebooks:
        st = stored.state(path)
        assert st["ok"] and st["run_whole"] and not stored.lacking(st)
        assert (st["not_numbered"], st["no_output"], st["not_saved"], st["never_run"]) == ([], [], False, False)
        assert stored.sentence(st, "x", "toy") is None
    assert runbook.without_outputs(fx.root) == []


def test_step_cells_that_show_nothing_are_fine_without_an_output(tmp_path):
    """An import of cartoagent alone, an import with a constant, and `desc = viewer.describe(...)` alone are
    step cells that print nothing: a run numbers them and leaves them empty, and that is no finding. A cell
    with a helper call or viewer.show_map shows something, so it must hold its output."""
    fx = _fx(tmp_path)
    cells = [DECL,
             "from cartoagent import viewer",
             "from cartoagent import viewer as v\nK = 12",
             'desc = viewer.describe("kidney", layers=["factors"])',
             "viewer.show_map(desc)",
             'nb.table("results/loose.tsv")']
    kinds = ["declaration", "step", "step", "step", "step", "step"]
    NB.write_nb(fx.loose_nb, cells)
    from cartoagent.notebook import hashing
    assert [r["kind"] for r in hashing.cells(fx.loose_nb)] == kinds
    assert [stored.prints(c) for c in cells[1:]] == [False, False, False, True, True]
    NB.write_runfile(fx.loose_nb, [], outputs=False)
    NB.number_cells(fx.loose_nb)                      # a run numbers every cell; none has an output yet
    st = stored.state(fx.loose_nb)
    assert st["not_numbered"] == [] and st["no_output"] == [4, 5] and not st["ok"]
    for i in (4, 5):
        _set(fx.loose_nb, i, outputs=[{"output_type": "stream", "name": "stdout", "text": "shown\n"}])
    st = stored.state(fx.loose_nb)
    assert st["ok"] and st["no_output"] == [] and not stored.lacking(st)       # cells 1, 2, 3 stay empty
    assert runbook.without_outputs(fx.root) == []


def test_never_run_cleared_and_the_wording_for_one_cell_and_for_several(tmp_path):
    fx = _fx(tmp_path)
    NB.clear_outputs(fx.loose_nb)                     # cleared in an editor: the run is still on record
    st = stored.state(fx.loose_nb)
    assert st["never_run"] is False and st["not_numbered"] == [0, 1] and st["no_output"] == [1]
    assert stored.sentence(st, "02-loose", "toy") == (
        "cells 0, 1 hold no stored output. This happens when cells were run one at a time, when a cell was added after the last run, when the notebook "
        "was run with --no-save, or when the outputs were cleared in an editor. Run the whole notebook: " + RUN)
    NB.number_cells(fx.loose_nb)
    st = stored.state(fx.loose_nb)
    assert stored.sentence(st, "02-loose", "toy").startswith("cell 1 holds no stored output. This happens when ")
    assert "(" not in stored.sentence(st, "02-loose", "toy")
    NB.clear_outputs(fx.loose_nb)
    fx.loose_nb.with_name("02-loose.run.json").unlink()
    st = stored.state(fx.loose_nb)
    assert st["never_run"] and stored.lacking(st)
    assert stored.sentence(st, "02-loose", "toy") == (
        "this notebook was never run as a whole, so its file holds no outputs (2 code cells). Run: " + RUN)
    # the rule holds for a notebook that nothing reads too
    assert [rel for rel, _ in runbook.without_outputs(fx.root)] == ["common/02-loose/notebooks/02-loose.ipynb"]


def test_a_run_whose_outputs_were_not_stored_has_its_own_key_and_sentence(tmp_path):
    fx = _fx(tmp_path)
    rf = fx.loose_nb.with_name("02-loose.run.json")
    obj = json.loads(rf.read_text())
    obj["clean"]["outputs_saved"] = False
    rf.write_text(json.dumps(obj))
    st = stored.state(fx.loose_nb)                    # the file still shows the outputs of an older run
    assert st["not_saved"] and not st["run_whole"] and not st["ok"] and not st["never_run"]
    assert (st["not_numbered"], st["no_output"]) == ([], []) and stored.lacking(st)
    assert stored.sentence(st, "02-loose", "toy") == (
        "the last run of this notebook did not store its outputs (it was run with --no-save, or the file was "
        "changed while it ran), so the file shows older outputs. Run: " + RUN)
    NB.clear_outputs(fx.loose_nb)                     # the first run of a notebook, with --no-save
    st = stored.state(fx.loose_nb)
    assert st["not_saved"] and not st["never_run"]
    assert "so the file shows no outputs. Run: " in stored.sentence(st, "02-loose", "toy")
    # after an edit that run is not of the code as it is now: the notebook is out of date, nothing more
    NB.store_outputs(NB.write_nb(fx.loose_nb, [NB.LOOSE_CELLS[0], NB.LOOSE_CELLS[1].replace("n=3", "n=4")]))
    assert stored.state(fx.loose_nb)["not_saved"] is False


def test_a_notebook_edited_after_its_run_still_holds_its_outputs(tmp_path):
    fx = _fx(tmp_path)
    cells = list(NB.TILES_CELLS)
    cells[NB.TILES_STEP] += "\n# a new line"
    NB.store_outputs(NB.write_nb(fx.tiles_nb, cells))
    st = stored.state(fx.tiles_nb)
    assert not st["ok"] and not st["run_whole"] and not stored.lacking(st)
    assert runbook.without_outputs(fx.root) == []
    assert stored.sentence(st, "01-tiles", "toy").startswith("no run of the whole notebook is on record for the "
                                                             "code as it is now. Run: ")


def test_without_outputs_takes_rows_names_or_nothing(tmp_path):
    from cartoagent.notebook import status
    fx = _fx(tmp_path)
    NB.clear_outputs(fx.tiles_nb)
    NB.clear_outputs(fx.loose_nb)
    tiles, loose = (fx.rel(p) for p in (fx.tiles_nb, fx.loose_nb))
    rows = status.judge(fx.root)["notebooks"]
    assert next(r for r in rows if r["notebook"] == loose)["exploration"] is True
    for given in (None, rows, [r["notebook"] for r in rows]):
        assert [rel for rel, _ in runbook.without_outputs(fx.root, given)] == [tiles, loose]
    assert [rel for rel, _ in runbook.without_outputs(fx.root, rows, skip=(tiles,))] == [loose]
    assert status.required(fx.root) == {tiles: True, loose: False, fx.rel(fx.panel_nb): True}
    assert {r["notebook"]: r["required"] for r in rows} == status.required(fx.root)
