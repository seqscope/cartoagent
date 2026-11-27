"""Judging the state of a notebook Runbook from disk (cartoagent/notebook/status.py). Run files come from
`write_runfile`; no kernel, no network."""
import hashlib
import json
from types import SimpleNamespace

import pytest

from cartoagent import notebook as NBK
from cartoagent.notebook import hashing, runfile, status as S
from helpers import notebooks as NB
from helpers import summary as SM

TILES = "common/01-tiles/notebooks/01-tiles.ipynb"
LOOSE = "common/02-loose/notebooks/02-loose.ipynb"
PANEL = "items/01-panel/notebooks/01-panel.ipynb"
TILES_SCRIPT = "common/01-tiles/scripts/tiles.py"
LATER = "2026-11-15T11:00:00"
EARLIER = "2026-11-15T09:00:00"


@pytest.fixture
def fx(tmp_path):
    return NB.fixture_runbook(tmp_path)


def _judge(root):
    st = S.judge(root)
    assert NBK.status_problems(st) == []
    return st


def _row(st, rel):
    return next(r for r in st["notebooks"] if r["notebook"] == rel)


def _why(row, category=None, detail=None):
    return [y for y in row["why"] if (category is None or y.get("category") == category)
            and (detail is None or y.get("detail") == detail)]


def _result(st, path):
    return next((r for r in st["results"] if r["path"] == path), None)


def _tiles_run(fx, **kw):
    return NB.write_runfile(fx.tiles_nb, [{"cell": NB.TILES_STEP, "command": "python scripts/tiles.py",
                                           "record": "common/01-tiles/results/tiles.provenance.json",
                                           "reads": [TILES_SCRIPT],
                                           "writes": [NB.TILE_A, NB.TILE_B, NB.TILE_TABLE]}], **kw)


def _panel_run(fx, reads=(NB.TILE_A, NB.TILE_B), writes=(NB.PANEL_PNG, NB.PANEL_PDF), **kw):
    return NB.write_runfile(fx.panel_nb, [{"cell": NB.PANEL_STEP, "command": "cartoagent plot panel",
                                           "record": "items/01-panel/results/panel.panel.plot.provenance.json",
                                           "reads": list(reads), "writes": list(writes)}], **kw)


def _edit_cell(path, cells, index, text):
    cells = list(cells)
    cells[index] = text
    return NB.write_nb(path, cells)


# a small Runbook written by hand, for the cases the fixture does not have

def _decl(needs=(), makes=()):
    return f"from cartoagent.nb import notebook\n\nnb = notebook(needs={list(needs)!r}, makes={list(makes)!r})"


def _runbook(tmp_path, yaml_text="name: rb\ndatasets: {}\n"):
    root = (tmp_path / "rb").resolve()
    root.mkdir()
    (root / "runbook.yaml").write_text(yaml_text)
    return root


def _nb(root, unit, needs=(), makes=(), steps=('nb.step("info", out="results/x")',)):
    NB._unit(root, unit)
    return NB.write_nb(root / unit / "notebooks" / (unit.split("/")[-1] + ".ipynb"), [_decl(needs, makes), *steps])


def _rules(root):
    return [(r["rule"], r["notebook"].split("/notebooks/")[0], r["path"]) for r in S.graph(root)["rules"]]


# ------------------------------------------------------------------------------------------------ up to date

def test_untouched_is_up_to_date(fx):
    st = _judge(fx.root)
    assert st["runbook"] == "toy" and st["clean"] is True
    assert st["out_of_date"] == [] and st["rules"] == [] and st["notes"] == []
    assert st["run_order"] == [TILES, LOOSE, PANEL]
    tiles, loose, panel = (_row(st, r) for r in (TILES, LOOSE, PANEL))
    for row in (tiles, loose, panel):
        assert row["categories"] == ["up-to-date"] and row["primary"] == "up-to-date"
        assert row["out_of_date"] is False and row["why"] == [] and row["tool_changed"] is False
        assert row["last_clean"] == NB.CLEAN_DATE and row["seconds"] == 1
    assert tiles["required"] and not tiles["exploration"] and tiles["run_clean"] is True
    assert tiles["needed_by"] == [PANEL] and tiles["kind"] == "common" and tiles["unit"] == "common/01-tiles"
    assert panel["required"] and panel["run_clean"] is True and panel["kind"] == "items"
    assert panel["needs"] == ["../../common/01-tiles/results/tiles.a.png",
                              "../../common/01-tiles/results/tiles.b.png"]
    assert {r["path"]: (r["made_by"], r["category"]) for r in st["results"]} == {
        NB.TILE_A: (TILES, "up-to-date"), NB.TILE_B: (TILES, "up-to-date"), NB.TILE_TABLE: (TILES, "up-to-date"),
        NB.LOOSE_TABLE: (LOOSE, "up-to-date"), NB.PANEL_PNG: (PANEL, "up-to-date"),
        NB.PANEL_PDF: (PANEL, "up-to-date")}
    assert S.evidence(fx.root, fx.panel_nb) == []
    assert S.good_to_read(fx.root, NB.TILE_A) == (True, None)
    assert S.good_to_read(fx.root, fx.root / NB.TILE_A) == (True, None)         # an absolute path
    assert S.good_to_read(fx.root, "README.md") == (True, None)                  # a file no notebook makes


def test_never_run(tmp_path):
    fx = NB.fixture_runbook(tmp_path, made=False)
    st = _judge(fx.root)
    assert st["clean"] is False
    for rel in (TILES, LOOSE, PANEL):
        row = _row(st, rel)
        assert row["primary"] == "edited" and _why(row, "edited", "never_run")
        assert row["last_clean"] is None
    assert st["out_of_date"] == [TILES, PANEL]                                   # the exploration notebook is left out
    assert _row(st, PANEL)["run_clean"] is False
    assert [(e["path"], e["reason"]) for e in S.evidence(fx.root, PANEL)] == [(NB.TILE_A, "missing"),
                                                                              (NB.TILE_B, "missing")]


def test_text_cell_edit_keeps_everything_up_to_date(fx):
    _edit_cell(fx.tiles_nb, NB.TILES_CELLS + [("md", "A closing note.")], 0, ("md", "# Tiles, renamed\n\nNew text."))
    NB.write_nb(fx.panel_nb, [("md", "one more text cell above"), *NB.PANEL_CELLS])      # every index moves
    st = _judge(fx.root)
    assert st["clean"] is True and st["out_of_date"] == []
    assert all(r["categories"] == ["up-to-date"] for r in st["notebooks"])


def test_same_content_rewritten_is_not_a_change(fx):
    for rel in (NB.TILE_A, NB.TILE_TABLE, TILES_SCRIPT):
        p = fx.root / rel
        data = p.read_bytes()
        p.unlink()
        p.write_bytes(data)
    st = _judge(fx.root)
    assert st["clean"] is True and all(r["categories"] == ["up-to-date"] for r in st["notebooks"])


# ------------------------------------------------------------------------------------------------ edited

def test_code_cell_edited(fx):
    _edit_cell(fx.tiles_nb, NB.TILES_CELLS, 2, "SEED = 7\nSIZE = 24")            # a constant the step uses
    st = _judge(fx.root)
    tiles, panel = _row(st, TILES), _row(st, PANEL)
    assert tiles["primary"] == "edited" and tiles["out_of_date"] and tiles["run_clean"] is False
    # the step cell was not edited: a cell above it was, and it has not been run since. Cells 1 (the needs /
    # makes cell) and 2 (the constants) set what it uses; the run file cannot show which of them changed
    assert _why(tiles, "edited") == [{"category": "edited", "detail": S.ABOVE_CHANGED, "cell": NB.TILES_STEP,
                                      "above": [1, 2], "changed": []}]
    # the item's own code and inputs are as they were, but the files it needs are not good to read
    assert panel["categories"] == ["up-to-date"] and panel["out_of_date"] is True
    assert {y["path"] for y in _why(panel, detail="needs-not-ready")} == {NB.TILE_A, NB.TILE_B}
    assert st["out_of_date"] == [TILES, PANEL] and st["clean"] is False
    ev = S.evidence(fx.root, fx.panel_nb)
    assert [(e["path"], e["reason"], e["notebook"]) for e in ev] == [(NB.TILE_A, "step-edited", TILES),
                                                                     (NB.TILE_B, "step-edited", TILES)]
    assert ev[0]["command"] == f"cartoagent notebook run {TILES}"
    # the reason key stays (other modules read it); the cause says that no cell behind the file was edited
    assert [(e["cause"], e["cell"], e["above"]) for e in ev] == [(S.ABOVE_CHANGED, NB.TILES_STEP, [1, 2])] * 2
    assert _why(panel, detail="needs-not-ready")[0]["cause"] == S.ABOVE_CHANGED
    assert S.good_to_read(fx.root, NB.TILE_A) == (False, "step-edited")
    assert _result(st, NB.TILE_A)["category"] == "edited" and _result(st, NB.TILE_A)["cause"] == S.ABOVE_CHANGED


# The third walk of the kidney Runbook: cell 7 of a notebook sets GENES and draws; the reader adds a gene to
# it and runs the cells up to it in JupyterLab. The cells below it use nothing of it, and were called "edited".

GENES_CELL = 'GENES = "TRAC,CCR7"\nnb.step("info", GENES, out="results/one")'
BELOW = ['nb.step("info", out="results/two")', 'nb.step("info", out="results/three")']
TRY_NB = "common/01-a/notebooks/01-a.ipynb"
TRY_FILES = ["common/01-a/results/one.tsv", "common/01-a/results/two.tsv", "common/01-a/results/three.tsv"]


def _tried(tmp_path, tried=True):
    """A notebook run clean, then its cell 1 (it sets GENES) edited and, with `tried`, run on its own: the run
    file is as the cell helper leaves it (the entry of the old text stays, the new one is added at the end)."""
    root = _runbook(tmp_path)
    kw = dict(makes=["results/one.tsv", "results/two.tsv", "results/three.tsv"])
    a = _nb(root, "common/01-a", steps=[GENES_CELL, *BELOW], **kw)
    _nb(root, "items/01-x", needs=["../../common/01-a/results/two.tsv"], makes=["results/x.png"])
    for rel in TRY_FILES + ["items/01-x/results/x.png"]:
        (root / rel).write_text(rel)
    NB.write_runfile(a, [{"cell": i + 1, "writes": [f]} for i, f in enumerate(TRY_FILES)])
    NB.write_runfile(root / "items/01-x/notebooks/01-x.ipynb",
                     [{"cell": 1, "reads": [TRY_FILES[1]], "writes": ["items/01-x/results/x.png"]}])
    assert _judge(root)["clean"] is True
    old = NB.read_runfile(a)
    _nb(root, "common/01-a", steps=[GENES_CELL.replace("CCR7", "CCR7,CD4"), *BELOW], **kw)
    if tried:
        row = hashing.cells(a)[1]
        entry = dict(old["steps"][0], key=hashing.step_key(row["cell_sha256"], 0), cell_sha256=row["cell_sha256"],
                     context_sha256=row["context_sha256"], clean=False)
        runfile.save(a, runfile.put_steps(old, row["cell_sha256"], [entry]))
    return root


@pytest.mark.parametrize("tried", [True, False])
def test_a_cell_below_an_edited_cell_is_never_called_edited(tmp_path, tried):
    root = _tried(tmp_path, tried)
    rows = hashing.cells(root / TRY_NB)
    old = NB.read_runfile(root / TRY_NB)["steps"]
    # the cause: the text of cells 2 and 3 is the text their entries have, and only the hash of what stands
    # above them differs, because the line of cell 1 that sets GENES is part of it
    for i in (2, 3):
        entry = next(s for s in old if s["cell_sha256"] == rows[i]["cell_sha256"])
        assert entry["context_sha256"] != rows[i]["context_sha256"] and entry["clean"] is True
    st = _judge(root)
    a = _row(st, TRY_NB)
    waiting = [{"category": "edited", "detail": S.ABOVE_CHANGED, "cell": i, "above": [1], "changed": [1]}
               for i in (2, 3)]
    if tried:
        assert _why(a, "edited") == waiting                 # cell 1 has its entry of the try
        assert _why(a, detail="not-run-clean") == [{"detail": "not-run-clean", "cells": [1]}]
    else:
        assert _why(a, "edited") == [{"category": "edited", "detail": "step-edited", "cell": 1}] + waiting
    assert a["primary"] == "edited" and a["out_of_date"] is True
    # the file a waiting cell made is not good to read, and its reader is told why without the word "edited"
    ev = S.evidence(root, "items/01-x/notebooks/01-x.ipynb")
    assert ev == [{"path": TRY_FILES[1], "reason": "step-edited", "notebook": TRY_NB,
                   "command": f"cartoagent notebook run {TRY_NB}", "cause": S.ABOVE_CHANGED, "cell": 2,
                   "above": [1], "changed": [1]}]
    from cartoagent.commands._notebook import status as ST
    text = "\n".join(ST.lines(st, root=root))
    assert "      cells 2, 3 have not been run since cell 1 changed; they were not edited" in text
    assert ("cell 1 was edited after its results were made" in text) is (not tried)
    assert "cell 2 was edited" not in text and "cell 3 was edited" not in text
    assert "the cell that makes it was edited" not in text
    assert f"which is not ready: {ST.WAITS_WORDS} (made by {TRY_NB})" in text


def test_which_cell_above_changed_is_said_only_when_the_run_file_shows_it(tmp_path):
    root = _runbook(tmp_path)
    steps = ['A = 1\nnb.step("info", out="results/one")', "B = 2", 'nb.step("info", out="results/two")']
    a = _nb(root, "common/01-a", steps=steps, makes=["results/one.tsv", "results/two.tsv"])
    for rel in TRY_FILES[:2]:
        (root / rel).write_text(rel)
    NB.write_runfile(a, [{"cell": 1, "writes": [TRY_FILES[0]]}, {"cell": 3, "writes": [TRY_FILES[1]]}])
    # a constants cell changed: cell 1 has its entry of the clean run, so it is not the one; cell 2 may be
    _nb(root, "common/01-a", steps=[steps[0], "B = 3", steps[2]], makes=["results/one.tsv", "results/two.tsv"])
    assert _why(_row(_judge(root), TRY_NB), "edited") == [
        {"category": "edited", "detail": S.ABOVE_CHANGED, "cell": 3, "above": [2], "changed": []}]
    # the entries of the cell are from a try: no clean run to compare with, so no cell is named
    NB.write_runfile(a, [{"cell": 1, "writes": [TRY_FILES[0]]}, {"cell": 3, "writes": [TRY_FILES[1]], "clean": False}])
    _nb(root, "common/01-a", steps=[steps[0], "B = 4", steps[2]], makes=["results/one.tsv", "results/two.tsv"])
    assert _why(_row(_judge(root), TRY_NB), "edited") == [
        {"category": "edited", "detail": S.ABOVE_CHANGED, "cell": 3, "above": [], "changed": []}]
    from cartoagent.commands._notebook import status as ST
    assert ST._above_text([3], [2]) == \
        "cell 3 has not been run since a cell above it changed (cell 2 sets values it uses); it was not edited"
    assert ST._above_text([3, 5], [1, 2]) == ("cells 3, 5 have not been run since a cell above them changed "
                                              "(cell 1 or 2 sets values they use); they were not edited")
    assert ST._above_text([3], []) == \
        "cell 3 has not been run since a cell above it was changed, added or removed; it was not edited"


def test_step_cell_edited(fx):
    _edit_cell(fx.tiles_nb, NB.TILES_CELLS, NB.TILES_STEP,
               'nb.script("scripts/tiles.py", seed=SEED, size=SIZE + 1, out="results/tiles")')
    st = _judge(fx.root)
    assert _why(_row(st, TILES), "edited", "step-edited")[0]["cell"] == NB.TILES_STEP
    # the old entries say nothing about the code as it is now: no "declares a file it does not make"
    assert _row(st, TILES)["categories"] == ["edited"]
    assert S.good_to_read(fx.root, NB.TILE_A) == (False, "step-edited")           # no entry of the file's cell is left


def test_unrelated_appended_cell_is_not_evidence(fx):
    NB.write_nb(fx.tiles_nb, NB.TILES_CELLS + ['nb.step("info", out="cache/info")'])
    st = _judge(fx.root)
    tiles, panel = _row(st, TILES), _row(st, PANEL)
    assert tiles["primary"] == "edited" and tiles["out_of_date"]
    assert _why(tiles, "edited") == [{"category": "edited", "detail": "step-edited", "cell": len(NB.TILES_CELLS)}]
    assert S.evidence(fx.root, fx.panel_nb) == []
    assert panel["categories"] == ["up-to-date"] and panel["out_of_date"] is False
    assert st["out_of_date"] == [TILES]
    assert S.good_to_read(fx.root, NB.TILE_A) == (True, None)


def test_a_cell_that_only_shows_never_makes_a_notebook_edited(fx):
    NB.write_nb(fx.tiles_nb, NB.TILES_CELLS + ['nb.show("results/tiles.a.png")', 'LABEL = "a"'])
    st = _judge(fx.root)
    assert _row(st, TILES)["categories"] == ["up-to-date"] and _row(st, TILES)["run_clean"] is True
    assert st["clean"] is True


def test_script_changed(fx):
    p = fx.root / TILES_SCRIPT
    p.write_text(p.read_text() + "\n# a change\n")
    st = _judge(fx.root)
    tiles = _row(st, TILES)
    assert tiles["categories"] == ["edited"]                                     # a script is code, not an input
    assert _why(tiles) == [{"category": "edited", "detail": "script", "path": TILES_SCRIPT}]
    assert S.good_to_read(fx.root, NB.TILE_A) == (False, "input-changed")
    assert _row(st, PANEL)["out_of_date"] is True


def test_free_cells_are_listed_and_judged_by_the_code_hash(fx):
    free = "import pandas as pd\npd.DataFrame().to_csv('results/free.tsv')"
    cells = [NB.TILES_CELLS[0], NB.TILES_CELLS[1].replace('"results/tiles.tsv",', '"results/tiles.tsv", "results/free.tsv",'),
             *NB.TILES_CELLS[2:], free]
    NB.write_nb(fx.tiles_nb, cells)
    (fx.tiles / "results" / "free.tsv").write_text("x\n")
    _tiles_run(fx)
    st = _judge(fx.root)
    tiles = _row(st, TILES)
    assert tiles["categories"] == ["up-to-date"]
    assert tiles["free_cells"] == [{"index": 5, "id": "c5", "first_line": "import pandas as pd"}]
    assert _result(st, "common/01-tiles/results/free.tsv")["made_by"] == "free cell code"
    assert S.good_to_read(fx.root, "common/01-tiles/results/free.tsv") == (True, None)
    NB.write_nb(fx.tiles_nb, cells[:-1] + [free + "\nprint(1)"])                # the free cell is edited
    tiles = _row(_judge(fx.root), TILES)
    assert tiles["primary"] == "edited" and _why(tiles, "edited", "free-cell-code")[0]["cells"] == [5]
    assert S.good_to_read(fx.root, "common/01-tiles/results/free.tsv") == (False, "step-edited")


# ------------------------------------------------------------------------------------------------ results by hand

def test_common_result_edited_by_hand(fx):
    (fx.root / NB.TILE_TABLE).write_text("tile\tsize\tred_sum\nchanged by hand\n")
    st = _judge(fx.root)
    tiles = _row(st, TILES)
    assert tiles["categories"] == ["result-changed"]
    assert _why(tiles) == [{"category": "result-changed", "path": NB.TILE_TABLE, "detail": "changed"}]
    # re-running would overwrite the edit: reported, not on the out-of-date list, the Runbook stays clean
    assert tiles["out_of_date"] is False and st["out_of_date"] == [] and st["clean"] is True
    assert _result(st, NB.TILE_TABLE) == {"path": NB.TILE_TABLE, "made_by": TILES, "category": "result-changed",
                                          "detail": "changed-by-hand"}
    assert S.good_to_read(fx.root, NB.TILE_TABLE) == (False, "changed-by-hand")
    assert _row(st, PANEL)["categories"] == ["up-to-date"]                      # the item does not read the table


def test_result_the_reader_uses_edited_by_hand(fx):
    from PIL import Image
    Image.new("RGB", (NB.SIZE, NB.SIZE), "red").save(fx.root / NB.TILE_A)
    st = _judge(fx.root)
    panel = _row(st, PANEL)
    assert panel["categories"] == ["input-changed"] and panel["out_of_date"] is True
    assert _why(panel, "input-changed") == [{"category": "input-changed", "path": NB.TILE_A, "detail": "changed"}]
    assert st["out_of_date"] == [PANEL]
    assert [(e["path"], e["reason"]) for e in S.evidence(fx.root, PANEL)] == [(NB.TILE_A, "changed-by-hand")]


def test_kept_not_reproducible(fx):
    (fx.root / NB.TILE_TABLE).write_text("kept as edited\n")
    with open(fx.root / "runbook.yaml", "a") as fh:
        fh.write(f"kept_not_reproducible:\n- {NB.TILE_TABLE}\n")
    st = _judge(fx.root)
    assert _row(st, TILES)["categories"] == ["up-to-date"]
    assert {"note": "kept, not reproducible", "notebook": TILES, "path": NB.TILE_TABLE} in st["notes"]
    assert _result(st, NB.TILE_TABLE)["detail"] == "kept, not reproducible"
    assert S.good_to_read(fx.root, NB.TILE_TABLE) == (True, None)


def test_result_deleted_puts_its_maker_first_on_the_out_of_date_list(fx):
    (fx.root / NB.TILE_A).unlink()
    st = _judge(fx.root)
    tiles, panel = _row(st, TILES), _row(st, PANEL)
    assert tiles["categories"] == ["result-changed"] and tiles["out_of_date"] is True
    assert _why(tiles) == [{"category": "result-changed", "path": NB.TILE_A, "detail": "missing"}]
    assert panel["primary"] == "input-changed"
    assert _why(panel, "input-changed") == [{"category": "input-changed", "path": NB.TILE_A, "detail": "missing"}]
    assert st["out_of_date"] == [TILES, PANEL] and st["clean"] is False
    assert _result(st, NB.TILE_A) == {"path": NB.TILE_A, "made_by": TILES, "category": "result-changed",
                                      "detail": "missing"}
    assert S.good_to_read(fx.root, NB.TILE_A) == (False, "missing")
    assert S.evidence(fx.root, PANEL)[0] == {"path": NB.TILE_A, "reason": "missing", "notebook": TILES,
                                             "command": f"cartoagent notebook run {TILES}"}


def test_fresh_clone_all_made_files_missing(fx):
    for rel in (NB.TILE_A, NB.TILE_B, NB.TILE_TABLE):                             # a large group left out of tracking
        (fx.root / rel).unlink()
    st = _judge(fx.root)
    tiles = _row(st, TILES)
    assert _why(tiles, "result-changed") == [{"category": "result-changed", "detail": S.NOT_MADE_HERE,
                                              "paths": [NB.TILE_A, NB.TILE_B, NB.TILE_TABLE]}]
    assert S.NOT_MADE_HERE == "not made yet on this machine"
    assert tiles["out_of_date"] and st["out_of_date"] == [TILES, PANEL]
    assert st["run_order"].index(TILES) < st["run_order"].index(PANEL)


def _copy_without_cache_and_large_group(fx, monkeypatch):
    """The fixture as a copy made on a laptop: the tiles group wrote an intermediate into the cache, the
    item has a kept image (item.json with made_from), a Report notebook reads the item, and the copy came
    without <runbook>/cache, the units' cache links and the results/ of the tiles group, which is large."""
    from cartoagent.notebook import layout
    import shutil
    _item_json(fx)
    raw = layout.cache_dir(fx.tiles) / "tiles.raw.tsv"
    raw.write_text("raw\n")
    raw_rel = layout.runbook_rel(fx.root, raw)
    assert raw_rel == "cache/common/01-tiles/tiles.raw.tsv"
    NB.write_runfile(fx.tiles_nb, [{"cell": NB.TILES_STEP, "command": "python scripts/tiles.py",
                                    "record": "common/01-tiles/results/tiles.provenance.json",
                                    "reads": [TILES_SCRIPT],
                                    "writes": [raw_rel, NB.TILE_A, NB.TILE_B, NB.TILE_TABLE]}])
    for sub in NBK.UNIT_KEPT_FOLDERS:
        (fx.root / "summary" / sub).mkdir(parents=True, exist_ok=True)
    summary = NB.write_nb(fx.root / "summary" / "notebooks" / "summary.ipynb",
                          [_decl(needs=["../items/01-panel/results/panel.panel.png"], makes=["results/report.html"]),
                           'nb.step("info", "../items/01-panel/results/panel.panel.png", out="results/report")'])
    (fx.root / "summary/results/report.html").write_text("<p>report</p>\n")
    NB.write_runfile(summary, [{"cell": 1, "reads": [NB.PANEL_PNG], "writes": ["summary/results/report.html"]}])
    assert _judge(fx.root)["clean"] is True
    # the tiles are large: their results/ is left out of tracking and of a copy (the limits are made small)
    monkeypatch.setattr(NBK, "LARGE_FILE_BYTES", 1000)
    assert [g["unit"] for g in layout.left_out_groups(fx.root)] == ["common/01-tiles"]
    shutil.rmtree(fx.root / "cache")
    for unit in (fx.tiles, fx.loose, fx.panel):
        link = layout.unit_cache_link(unit)
        if link.is_symlink():
            link.unlink()
        elif link.is_dir():
            shutil.rmtree(link)
    shutil.rmtree(fx.tiles / "results")
    assert layout.copy_has_no_cache(fx.root)
    return "summary/notebooks/summary.ipynb"


def test_copy_without_cache_and_a_large_groups_results_keeps_its_readers_up_to_date(fx, monkeypatch):
    """Not verified in the design memo: on a copy without cache/ and without the results/ of a large common
    group, the items that read the group (and the Report that reads the items) are neither out of date nor
    broken. The group itself says what a fresh clone says: not made yet on this machine."""
    summary = _copy_without_cache_and_large_group(fx, monkeypatch)
    st = _judge(fx.root)
    panel, tiles, report = _row(st, PANEL), _row(st, TILES), _row(st, summary)
    assert panel["categories"] == ["up-to-date"] and panel["out_of_date"] is False and panel["why"] == []
    assert "fails" not in panel["categories"] and "undeclared" not in panel["categories"]
    assert report["categories"] == ["up-to-date"] and report["out_of_date"] is False
    assert S.good_to_read(fx.root, NB.PANEL_PNG) == (True, None)
    assert _result(st, NB.PANEL_PNG)["category"] == "up-to-date"
    assert _why(tiles, "result-changed") == [{"category": "result-changed", "detail": S.NOT_MADE_HERE,
                                              "paths": [NB.TILE_A, NB.TILE_B, NB.TILE_TABLE]}]
    assert st["out_of_date"] == [TILES]
    # a run of the item still has to make the tiles first: the evidence says so, marked as left out
    assert S.evidence(fx.root, PANEL) == [
        {"path": p, "reason": "missing", "notebook": TILES, "command": f"cartoagent notebook run {TILES}",
         "left_out": True} for p in (NB.TILE_A, NB.TILE_B)]
    # the same files gone from a small group are a deletion by hand: the item is out of date, as before
    monkeypatch.setattr(NBK, "LARGE_FILE_BYTES", 10 * 1024 ** 2)
    st = _judge(fx.root)
    assert _row(st, PANEL)["out_of_date"] is True and "input-changed" in _row(st, PANEL)["categories"]
    assert st["out_of_date"] == [TILES, PANEL, summary]


def test_copy_with_one_file_of_a_large_group_back_is_judged_as_usual(fx, monkeypatch):
    """Once some of the group's results are on this computer again, a gone one is missing as usual."""
    _copy_without_cache_and_large_group(fx, monkeypatch)
    (fx.tiles / "results").mkdir()
    NB.make_tiles(fx.tiles / "results" / "tiles", NB.SEED, NB.SIZE)
    (fx.root / NB.TILE_B).unlink()
    st = _judge(fx.root)
    assert _row(st, PANEL)["out_of_date"] is True
    assert _why(_row(st, PANEL), "input-changed") == [{"category": "input-changed", "path": NB.TILE_B,
                                                       "detail": "missing"}]


MID, A_TSV = "common/01-a/cache/mid.tsv", "common/01-a/results/a.tsv"
CHAIN_A, CHAIN_X = "common/01-a/notebooks/01-a.ipynb", "items/01-x/notebooks/01-x.ipynb"


def _chain(tmp_path, first_clean=True):
    """markers.tsv -> cache/mid.tsv -> results/a.tsv inside one common notebook, and an item that reads a.tsv."""
    root = _runbook(tmp_path)
    (root / "markers.tsv").write_text("m1\n")
    a = _nb(root, "common/01-a", needs=["../../markers.tsv"], makes=["results/a.tsv"],
            steps=['nb.step("info", "../../markers.tsv", out="cache/mid")',
                   'nb.step("info", "cache/mid.tsv", out="results/a")'])
    x = _nb(root, "items/01-x", needs=["../../common/01-a/results/a.tsv"], makes=["results/x.png"])
    for rel, text in ((MID, "mid\n"), (A_TSV, "a\n"), ("items/01-x/results/x.png", "x\n")):
        (root / rel).write_text(text)
    NB.write_runfile(a, [{"cell": 1, "reads": ["markers.tsv"], "writes": [MID], "clean": first_clean},
                         {"cell": 2, "reads": [MID], "writes": [A_TSV]}])
    NB.write_runfile(x, [{"cell": 1, "reads": [A_TSV], "writes": ["items/01-x/results/x.png"]}])
    return root


def test_input_change_reaches_the_reader_through_an_intermediate(tmp_path):
    root = _chain(tmp_path)
    st = _judge(root)
    assert st["clean"] is True and st["out_of_date"] == []
    (root / "markers.tsv").write_text("m2\n")
    st = _judge(root)
    a, x = _row(st, CHAIN_A), _row(st, CHAIN_X)
    assert a["categories"] == ["input-changed"] and a["out_of_date"] is True
    assert S.good_to_read(root, A_TSV) == (False, "input-changed")               # two steps behind the result
    assert S.evidence(root, CHAIN_X) == [{"path": A_TSV, "reason": "input-changed", "notebook": CHAIN_A,
                                          "command": f"cartoagent notebook run {CHAIN_A}"}]
    assert x["categories"] == ["up-to-date"] and x["out_of_date"] is True
    assert st["out_of_date"] == [CHAIN_A, CHAIN_X] and st["clean"] is False


def test_edited_cell_behind_an_intermediate_reaches_the_reader(tmp_path):
    root = _chain(tmp_path)
    _nb(root, "common/01-a", needs=["../../markers.tsv"], makes=["results/a.tsv"],
        steps=['nb.step("info", "../../markers.tsv", "-v", out="cache/mid")',
               'nb.step("info", "cache/mid.tsv", out="results/a")'])
    st = _judge(root)
    assert _row(st, CHAIN_A)["categories"] == ["edited"]
    assert S.good_to_read(root, A_TSV) == (False, "step-edited")
    assert [(e["path"], e["reason"]) for e in S.evidence(root, CHAIN_X)] == [(A_TSV, "step-edited")]


def test_emptied_cache_keeps_results_good_to_read(tmp_path):
    root = _chain(tmp_path)
    assert S.good_to_read(root, A_TSV) == (True, None)
    (root / MID).unlink()
    st = _judge(root)
    assert _row(st, CHAIN_A)["categories"] == ["up-to-date"]
    assert S.good_to_read(root, A_TSV) == (True, None)
    # the reader is not held back either, and is never told that a hand-made input is missing
    assert S.evidence(root, CHAIN_X) == []
    assert _row(st, CHAIN_X)["why"] == [] and st["out_of_date"] == [] and st["clean"] is True
    (root / MID).write_text("other\n")
    assert S.good_to_read(root, A_TSV) == (False, "input-changed")
    st = _judge(root)
    a = _row(st, CHAIN_A)                                       # the maker is the one to re-run
    assert a["categories"] == ["input-changed"] and a["out_of_date"] is True
    assert _why(a) == [{"category": "input-changed", "path": MID, "detail": "intermediate-changed"}]
    assert st["out_of_date"] == [CHAIN_A, CHAIN_X]
    assert [(e["path"], e["reason"], e["notebook"]) for e in S.evidence(root, CHAIN_X)] == [
        (A_TSV, "input-changed", CHAIN_A)]


def test_file_updated_in_place_by_its_own_step_is_not_a_change(tmp_path):
    root = _runbook(tmp_path)
    a = _nb(root, "common/01-a", makes=["results/a.tsv"],
            steps=['nb.step("info", out="results/a")', 'nb.step("info", "results/a.tsv", out="results/a")'])
    (root / A_TSV).write_text("first\n")
    first = NB.file_entry(root, A_TSV)
    (root / A_TSV).write_text("second\n")
    rf = NB.write_runfile(a, [{"cell": 1, "writes": [A_TSV]}, {"cell": 2, "reads": [A_TSV], "writes": [A_TSV]}])
    rf["steps"][0]["writes"], rf["steps"][1]["reads"] = [first], [first]         # what each step saw
    runfile.path_of(a).write_text(json.dumps(rf))
    st = _judge(root)
    assert st["notebooks"][0]["categories"] == ["up-to-date"] and st["clean"] is True
    assert S.good_to_read(root, A_TSV) == (True, None)


def test_only_made_file_deleted_reads_not_made_here(tmp_path):
    """One made file, deleted by hand: the wording is the one of a fresh clone (the disk cannot tell them
    apart); the notebook is out of date and its reader has clear evidence."""
    root = _chain(tmp_path)
    (root / A_TSV).unlink()
    st = _judge(root)
    a = _row(st, CHAIN_A)
    assert _why(a) == [{"category": "result-changed", "detail": S.NOT_MADE_HERE, "paths": [A_TSV]}]
    assert a["out_of_date"] is True and st["out_of_date"] == [CHAIN_A, CHAIN_X]
    assert [(e["path"], e["reason"]) for e in S.evidence(root, CHAIN_X)] == [(A_TSV, "missing")]


def test_hand_run_step_that_wrote_only_an_intermediate_is_evidence(tmp_path):
    root = _chain(tmp_path, first_clean=False)
    st = _judge(root)
    a = _row(st, CHAIN_A)
    assert a["categories"] == ["up-to-date"] and a["run_clean"] is False and a["out_of_date"] is True
    assert a["why"] == [{"detail": "not-run-clean", "cells": [1]}]
    assert S.good_to_read(root, A_TSV) == (False, "not-run-clean")
    assert [(e["path"], e["reason"]) for e in S.evidence(root, CHAIN_X)] == [(A_TSV, "not-run-clean")]
    assert st["out_of_date"] == [CHAIN_A, CHAIN_X]


# ------------------------------------------------------------------------------------------------ undeclared

def test_undeclared_read_and_write(fx):
    extra, outside = "items/01-panel/results/extra.png", "common/01-tiles/cache/side.txt"
    (fx.root / extra).write_bytes((fx.root / NB.PANEL_PNG).read_bytes())
    (fx.root / outside).write_text("x\n")
    _panel_run(fx, reads=(NB.TILE_A, NB.TILE_B, NB.TILE_TABLE), writes=(NB.PANEL_PNG, NB.PANEL_PDF, extra, outside))
    st = _judge(fx.root)
    panel = _row(st, PANEL)
    assert panel["categories"] == ["undeclared"] and panel["out_of_date"] is False
    assert sorted((y["detail"], y["path"]) for y in _why(panel, "undeclared")) == [
        ("read-not-declared", NB.TILE_TABLE), ("write-not-declared", extra), ("write-outside-unit", outside)]
    assert st["clean"] is False and st["out_of_date"] == []
    assert _result(st, extra) == {"path": extra, "made_by": PANEL, "category": "no-notebook"}


def test_declared_but_not_made_after_a_clean_run(fx):
    _panel_run(fx, writes=(NB.PANEL_PNG,))
    panel = _row(_judge(fx.root), PANEL)
    assert _why(panel, "undeclared") == [{"category": "undeclared", "path": "results/panel.panel.pdf",
                                          "detail": "declared-not-made"}]


def test_entry_that_breaks_the_form_is_undeclared(tmp_path):
    root = _runbook(tmp_path)
    _nb(root, "common/01-a", makes=["cache/a.tsv"])
    row = _judge(root)["notebooks"][0]
    assert "undeclared" in row["categories"] and "cache/a.tsv" in _why(row, "undeclared", "entry")[0]["message"]


def test_needs_entry_nothing_read_is_a_note(tmp_path):
    root = _runbook(tmp_path)
    (root / "markers.tsv").write_text("m\n")
    a = _nb(root, "common/01-a", needs=["../../markers.tsv"])
    NB.write_runfile(a, [{"cell": 1, "needs": ["markers.tsv"]}])
    st = _judge(root)
    assert st["notes"] == [{"note": "declared_not_read", "notebook": "common/01-a/notebooks/01-a.ipynb",
                            "path": "../../markers.tsv"}]
    assert st["notebooks"][0]["categories"] == ["up-to-date"]


# ------------------------------------------------------------------------------------------------ fails

def _failure(fx, date, code=None):
    return {"date": date, "code_sha256": code or hashing.code_sha256(fx.tiles_nb), "cell_index": NB.TILES_STEP,
            "cell_id": "c3", "kind": "step", "exit_code": 4, "message": "the script failed", "choices": []}


def test_failing_notebook(fx):
    _tiles_run(fx, last_failure=_failure(fx, LATER))
    st = _judge(fx.root)
    tiles = _row(st, TILES)
    assert tiles["primary"] == "fails" and tiles["out_of_date"] is False
    assert _why(tiles, "fails") == [{"category": "fails", "detail": "step", "cell": NB.TILES_STEP,
                                     "message": "the script failed"}]
    assert st["clean"] is False and st["out_of_date"] == []
    assert [(e["path"], e["reason"]) for e in S.evidence(fx.root, PANEL)] == [(NB.TILE_A, "maker-fails"),
                                                                              (NB.TILE_B, "maker-fails")]
    assert _row(st, PANEL)["out_of_date"] is False              # re-running the item would not help


def test_failure_older_than_the_clean_run_or_of_other_code_does_not_count(fx):
    _tiles_run(fx, last_failure=_failure(fx, EARLIER))
    assert _row(_judge(fx.root), TILES)["categories"] == ["up-to-date"]
    _tiles_run(fx, last_failure=_failure(fx, LATER, code="0" * 64))
    assert _row(_judge(fx.root), TILES)["categories"] == ["up-to-date"]


def test_failure_with_no_clean_run_yet(fx):
    _tiles_run(fx, clean=False, last_failure=_failure(fx, EARLIER))
    assert _row(_judge(fx.root), TILES)["primary"] == "fails"


def test_unreadable_declaration_fails(fx):
    NB.write_nb(fx.tiles_nb, ["x = 1", *NB.TILES_CELLS[2:]])
    st = _judge(fx.root)
    tiles = _row(st, TILES)
    assert tiles["categories"] == ["fails"] and tiles["run_clean"] is False and tiles["out_of_date"] is False
    assert _why(tiles)[0]["detail"] == "declaration" and "needs / makes" in _why(tiles)[0]["message"]
    assert tiles["needs"] == [] and tiles["makes"] == []
    # nothing makes the tiles any more: the item breaks a layout rule and has clear evidence
    assert ("needs-unmade", "items/01-panel", "../../common/01-tiles/results/tiles.a.png") in _rules(fx.root)
    assert {e["reason"] for e in S.evidence(fx.root, PANEL)} == {"no-notebook"}
    fx.loose_nb.write_text("not a notebook")
    assert _row(_judge(fx.root), LOOSE)["categories"] == ["fails"]


def test_run_file_that_cannot_be_read_counts_as_never_run(fx):
    runfile.path_of(fx.loose_nb).write_text("{not json")
    st = _judge(fx.root)
    assert _why(_row(st, LOOSE), "edited", "never_run")
    assert [n["note"] for n in st["notes"]] == ["run_file_unreadable"]


# ------------------------------------------------------------------------------------------------ files no notebook makes

def test_loose_file_in_results(fx):
    (fx.tiles / "results" / "stray.txt").write_text("x\n")
    (fx.tiles / "results" / "sub").mkdir()
    (fx.tiles / "results" / "sub" / "deep.tsv").write_text("x\n")
    st = _judge(fx.root)
    loose = [r for r in st["results"] if r["category"] == "no-notebook"]
    assert loose == [{"path": "common/01-tiles/results/stray.txt", "made_by": None, "category": "no-notebook"},
                     {"path": "common/01-tiles/results/sub/deep.tsv", "made_by": None, "category": "no-notebook"}]
    assert st["clean"] is True and _row(st, TILES)["categories"] == ["up-to-date"]        # per file, not per notebook


def test_judgement_file_caption_and_record_are_not_listed(fx):
    res = fx.tiles / "results"
    (res / "tiles.a.caption.md").write_text("A caption.\n")
    (res / "tiles.a.message.md").write_text("A message.\n")
    (res / ".DS_Store").write_text("")
    (res / "names.tsv").write_text("k\tname\n")
    (res / "names.provenance.json").write_text(json.dumps(
        {"argv": ["cartoagent", "names", "draft", "--out", "common/01-tiles/results/names"],
         "outputs": ["common/01-tiles/results/names.tsv"], "time": "2026-11-15T10:00:00"}))
    (res / "review.geojson").write_text("{}")
    (res / "review.provenance.json").write_text(json.dumps(
        {"argv": ["cartoagent", "roi", "review", "merge"], "outputs": ["review.geojson"]}))
    (res / "picked.tsv").write_text("x\n")                                       # named in runbook.yaml
    (res / "made.tsv").write_text("x\n")                                         # a Record, but of a build command
    (res / "made.provenance.json").write_text(json.dumps(
        {"argv": ["cartoagent", "composition"], "outputs": ["common/01-tiles/results/made.tsv"]}))
    with open(fx.root / "runbook.yaml", "a") as fh:
        fh.write("judgements:\n- common/*/results/picked.tsv\n")
    st = _judge(fx.root)
    assert [r["path"] for r in st["results"] if r["category"] == "no-notebook"] == ["common/01-tiles/results/made.tsv"]


# ------------------------------------------------------------------------------------------------ inputs

def test_input_changed_and_reader_out_of_date_through_the_graph(tmp_path):
    root = _runbook(tmp_path)
    (root / "markers.tsv").write_text("gene\nNPHS1\n")
    a = _nb(root, "common/01-a", needs=["../../markers.tsv"], makes=["results/a.tsv"],
            steps=['nb.step("info", "../../markers.tsv", out="results/a")'])
    b = _nb(root, "common/02-b", needs=["../01-a/results/a.tsv"], makes=["results/b.tsv"])
    item = _nb(root, "items/01-x", needs=["../../common/02-b/results/b.tsv"], makes=["results/x.png"])
    for rel in ("common/01-a/results/a.tsv", "common/02-b/results/b.tsv", "items/01-x/results/x.png"):
        (root / rel).write_text(rel)
    NB.write_runfile(a, [{"cell": 1, "reads": ["markers.tsv"], "writes": ["common/01-a/results/a.tsv"]}])
    NB.write_runfile(b, [{"cell": 1, "reads": ["common/01-a/results/a.tsv"], "writes": ["common/02-b/results/b.tsv"]}])
    NB.write_runfile(item, [{"cell": 1, "reads": ["common/02-b/results/b.tsv"], "writes": ["items/01-x/results/x.png"]}])
    A, B, X = (f"{u}/notebooks/{u.split('/')[-1]}.ipynb" for u in ("common/01-a", "common/02-b", "items/01-x"))
    st = _judge(root)
    assert st["clean"] is True and st["run_order"] == [A, B, X] and st["notes"] == []
    (root / "markers.tsv").write_text("gene\nNPHS2\n")
    st = _judge(root)
    ra, rb, rx = (_row(st, r) for r in (A, B, X))
    assert ra["categories"] == ["input-changed"] and ra["out_of_date"]
    assert _why(ra) == [{"category": "input-changed", "path": "markers.tsv", "detail": "changed"}]
    assert rb["categories"] == ["up-to-date"] and rb["out_of_date"] is True      # through the graph
    assert rx["categories"] == ["up-to-date"] and rx["out_of_date"] is True      # two steps away
    assert st["out_of_date"] == [A, B, X] and st["clean"] is False
    assert S.good_to_read(root, "common/01-a/results/a.tsv") == (False, "input-changed")
    assert S.good_to_read(root, "common/02-b/results/b.tsv") == (True, None)     # its own inputs are unchanged
    assert S.evidence(root, X) == [{"path": "common/01-a/results/a.tsv", "reason": "input-changed", "notebook": A,
                                    "command": f"cartoagent notebook run {A}"}]
    (root / "markers.tsv").unlink()
    assert _why(_row(_judge(root), A), "input-changed")[0]["detail"] == "missing"


def test_changed_need_given_as_name_equals_path(tmp_path):
    """A file a step got as `-r glomeruli=<file>` may be missing from the Record's reads; it is hashed under
    `needs` because the notebook declares it, and a change is seen there."""
    root = _runbook(tmp_path)
    (root / "rois.geojson").write_text('{"v": 1}')
    a = _nb(root, "common/01-a", needs=["../../rois.geojson"], makes=["results/a.tsv"],
            steps=['nb.step("composition", r="glomeruli=../../rois.geojson", out="results/a")'])
    (root / "common/01-a/results/a.tsv").write_text("a\n")
    NB.write_runfile(a, [{"cell": 1, "needs": ["rois.geojson"], "writes": ["common/01-a/results/a.tsv"]}])
    assert _judge(root)["notebooks"][0]["categories"] == ["up-to-date"]
    (root / "rois.geojson").write_text('{"v": 2}')
    row = _judge(root)["notebooks"][0]
    assert row["categories"] == ["input-changed"] and row["out_of_date"]
    assert _why(row, "input-changed") == [{"category": "input-changed", "path": "rois.geojson", "detail": "changed"}]
    assert S.good_to_read(root, "common/01-a/results/a.tsv") == (False, "input-changed")


def test_dataset_alias_changed(tmp_path):
    root = _runbook(tmp_path, "name: rb\ndatasets:\n  kidney: {public: 's3://bucket/a'}\n")
    a = _nb(root, "common/01-a", needs=["dataset:kidney"])
    NB.write_runfile(a, [{"cell": 1, "datasets": [runfile.dataset_entry(root, "kidney")]}])
    assert _judge(root)["notebooks"][0]["categories"] == ["up-to-date"]
    (root / "runbook.yaml").write_text("name: rb\ndatasets:\n  kidney: {public: 's3://bucket/b'}\n")
    row = _judge(root)["notebooks"][0]
    assert _why(row) == [{"category": "input-changed", "path": "dataset:kidney", "detail": "changed"}]


# ------------------------------------------------------------------------------------------------ clean runs

def test_steps_run_by_hand_are_not_yet_run_clean_and_are_evidence(fx):
    _tiles_run(fx, clean=False)
    st = _judge(fx.root)
    tiles, panel = _row(st, TILES), _row(st, PANEL)
    assert tiles["categories"] == ["up-to-date"] and tiles["run_clean"] is False and tiles["out_of_date"] is True
    assert tiles["why"] == [{"detail": "not-run-clean", "cells": [NB.TILES_STEP]}]
    assert tiles["last_clean"] is None
    assert st["clean"] is False and st["out_of_date"] == [TILES, PANEL]
    assert [(e["path"], e["reason"]) for e in S.evidence(fx.root, PANEL)] == [(NB.TILE_A, "not-run-clean"),
                                                                              (NB.TILE_B, "not-run-clean")]
    assert panel["run_clean"] is True and panel["out_of_date"] is True
    assert _result(st, NB.TILE_A) == {"path": NB.TILE_A, "made_by": TILES, "category": "up-to-date",
                                      "detail": "not-run-clean"}


def test_exploration_notebook_never_counts(fx):
    _edit_cell(fx.loose_nb, NB.LOOSE_CELLS, NB.LOOSE_STEP, 'nb.script("scripts/loose.py", n=9, out="results/loose")')
    st = _judge(fx.root)
    loose = _row(st, LOOSE)
    assert loose["exploration"] is True and loose["required"] is False and "run_clean" not in loose
    assert loose["primary"] == "edited" and loose["out_of_date"] is True
    assert st["clean"] is True and st["out_of_date"] == []
    NB.write_nb(fx.loose_nb, NB.LOOSE_CELLS)
    NB.write_runfile(fx.loose_nb, [{"cell": NB.LOOSE_STEP, "writes": [NB.LOOSE_TABLE], "clean": False}], clean=False)
    st = _judge(fx.root)
    assert st["clean"] is True and _row(st, LOOSE)["out_of_date"] is False       # run by hand is fine there


def test_rule_break_of_an_exploration_notebook_is_not_clean(fx):
    assert _judge(fx.root)["clean"] is True
    # a notebook nothing reads needs a file of its own unit that nothing makes: a break of a layout rule
    _edit_cell(fx.loose_nb, NB.LOOSE_CELLS, 0, "from cartoagent.nb import notebook\n\n"
               'nb = notebook(needs=["results/own.tsv"], makes=["results/loose.tsv"])')
    st = _judge(fx.root)
    loose = _row(st, LOOSE)
    assert loose["exploration"] is True and "undeclared" in loose["categories"]
    assert [(r["rule"], r["notebook"]) for r in st["rules"]] == [("needs-unmade", LOOSE)]
    assert st["clean"] is False


def test_tool_changed_is_a_note_only(fx):
    _tiles_run(fx, clean={"cartoagent": {"version": "0.0.1", "commit": None}})
    st = _judge(fx.root)
    assert _row(st, TILES)["tool_changed"] is True and _row(st, TILES)["categories"] == ["up-to-date"]
    assert st["clean"] is True and st["out_of_date"] == []
    assert [(n["note"], n["notebook"]) for n in st["notes"]] == [("tool_changed", TILES)]


def test_judge_some_notebooks(fx):
    (fx.root / NB.TILE_A).unlink()
    st = S.judge(fx.root, notebooks=[fx.panel_nb])
    assert [r["notebook"] for r in st["notebooks"]] == [PANEL]
    assert {r["path"] for r in st["results"]} == {NB.PANEL_PNG, NB.PANEL_PDF}
    assert st["out_of_date"] == [TILES, PANEL] and st["clean"] is False           # of the whole Runbook
    assert [r["notebook"] for r in S.judge(fx.root, notebooks=["01-tiles"])["notebooks"]] == [TILES]


# ------------------------------------------------------------------------------------------------ the graph, the rules

def test_graph_of_the_fixture(fx):
    g = S.graph(fx.root)
    assert g["nodes"] == [TILES, LOOSE, PANEL] and g["run_order"] == [TILES, LOOSE, PANEL] and g["rules"] == []
    assert g["edges"] == [{"from": TILES, "to": PANEL, "files": ["../../common/01-tiles/results/tiles.a.png",
                                                                  "../../common/01-tiles/results/tiles.b.png"]}]


def test_wildcard_need_gets_its_edge_with_no_file_on_disk(tmp_path):
    root = _runbook(tmp_path)
    _nb(root, "common/03-tables", makes=["results/pb/*.tsv"])
    _nb(root, "common/01-reader", needs=["../03-tables/results/pb/kidney.*.tsv"], makes=["results/r.tsv"])
    _nb(root, "items/01-x", needs=["../../common/03-tables/results/pb/*.tsv", "../../common/01-reader/results/r.tsv"])
    T, R, X = ("common/03-tables/notebooks/03-tables.ipynb", "common/01-reader/notebooks/01-reader.ipynb",
               "items/01-x/notebooks/01-x.ipynb")
    g = S.graph(root)
    assert sorted((e["from"], e["to"]) for e in g["edges"]) == [(R, X), (T, R), (T, X)]
    assert g["run_order"] == [T, R, X] and g["rules"] == []                      # the maker first, whatever its number
    st = _judge(root)
    assert _row(st, T)["required"] is True and _row(st, T)["needed_by"] == [R, X]


def test_layout_rules(tmp_path):
    root = _runbook(tmp_path, "name: rb\ndatasets: {}\njudgements:\n- common/01-a/results/picked.*\n")
    _nb(root, "common/01-a", needs=["../../items/01-x/results/x.png", "../../summary/results/report.html"],
        makes=["results/a.tsv"])
    _nb(root, "items/01-x", needs=["../../common/01-a/results/a.tsv", "../../common/01-a/results/nothing.tsv",
                                   "../../common/01-a/results/picked.tsv", "../../names/k.tsv"],
        makes=["results/x.png"])
    _nb(root, "items/02-y", needs=["../01-x/results/x.png", "../../summary/results/report.html", "results/own.tsv"])
    _nb(root, "summary", needs=["../items/01-x/results/x.png"], makes=["results/report.html"])
    assert sorted(_rules(root)) == sorted([
        ("common-reads-later", "common/01-a", "../../items/01-x/results/x.png"),
        ("common-reads-later", "common/01-a", "../../summary/results/report.html"),
        ("cycle", "common/01-a", None), ("cycle", "items/01-x", None), ("cycle", "summary", None),
        ("needs-unmade", "items/01-x", "../../common/01-a/results/nothing.tsv"),
        ("item-reads-item", "items/02-y", "../01-x/results/x.png"),
        ("item-reads-summary", "items/02-y", "../../summary/results/report.html"),
        ("needs-unmade", "items/02-y", "results/own.tsv"),
    ])
    st = _judge(root)
    y = _row(st, "items/02-y/notebooks/02-y.ipynb")
    assert "undeclared" in y["categories"]
    assert {(w["rule"], w["path"]) for w in y["why"] if "rule" in w} == {
        ("item-reads-item", "../01-x/results/x.png"), ("item-reads-summary", "../../summary/results/report.html"),
        ("needs-unmade", "results/own.tsv")}
    assert all(r["rule"] in NBK.LAYOUT_RULES for r in st["rules"]) and st["clean"] is False
    assert sorted(st["run_order"]) == sorted(r["notebook"] for r in st["notebooks"])       # a cycle loses no notebook


def test_cycle(tmp_path):
    root = _runbook(tmp_path)
    _nb(root, "common/01-a", needs=["../02-b/results/b.tsv"], makes=["results/a.tsv"])
    _nb(root, "common/02-b", needs=["../01-a/results/a.tsv"], makes=["results/b.tsv"])
    _nb(root, "common/03-c", needs=["../02-b/results/b.tsv"], makes=["results/c.tsv"])     # behind the cycle, not in it
    A, B, C = (f"common/{u}/notebooks/{u}.ipynb" for u in ("01-a", "02-b", "03-c"))
    g = S.graph(root)
    assert [(r["rule"], r["notebook"]) for r in g["rules"]] == [("cycle", A), ("cycle", B)]
    assert g["rules"][0]["notebooks"] == [A, B] and g["run_order"] == [A, B, C]
    st = _judge(root)
    assert "undeclared" in _row(st, A)["categories"] and st["clean"] is False


def test_needed_judgement_file_breaks_no_rule(tmp_path):
    root = _runbook(tmp_path)
    _nb(root, "common/01-a", makes=["results/a.tsv"])
    _nb(root, "items/01-x", needs=["../../common/01-a/results/names.tsv"])
    assert [r["rule"] for r in S.graph(root)["rules"]] == ["needs-unmade"]
    res = root / "common/01-a/results"
    (res / "names.tsv").write_text("k\tname\n")
    (res / "names.provenance.json").write_text(json.dumps(
        {"argv": ["cartoagent", "annotate", "apply"], "outputs": ["common/01-a/results/names.tsv"]}))
    assert S.graph(root)["rules"] == []
    assert S.evidence(root, "items/01-x") == []


# ------------------------------------------------------------------------------------------------ display items

def _different_image(path, like):
    from PIL import Image
    with Image.open(like) as im:
        Image.new("RGB", im.size, "blue").save(path)


def test_item_whose_rebuilt_image_differs_is_reported_and_unchecked(fx):
    rebuilt = fx.panel / "cache" / "rebuilt"
    rebuilt.mkdir(parents=True)
    from PIL import Image
    Image.open(fx.root / NB.PANEL_PNG).save(rebuilt / "panel.panel.png", compress_level=1)   # other bytes, same pixels
    assert (rebuilt / "panel.panel.png").read_bytes() != (fx.root / NB.PANEL_PNG).read_bytes()
    panel = _row(_judge(fx.root), PANEL)
    assert panel["categories"] == ["up-to-date"] and "check_state" not in panel
    _different_image(rebuilt / "panel.panel.png", fx.root / NB.PANEL_PNG)
    st = _judge(fx.root)
    panel = _row(st, PANEL)
    assert panel["categories"] == ["result-changed"] and panel["check_state"] == "unchecked"
    assert _why(panel) == [{"category": "result-changed", "path": NB.PANEL_PNG, "detail": S.REBUILT_DIFFERS}]
    assert S.REBUILT_DIFFERS == "rebuilt image differs, not accepted"
    assert panel["out_of_date"] is False                        # independent of the check state


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _item_json(fx):
    root = fx.root
    item = {"format": "cartoagent display item", "format_version": 2, "name": "01-panel",
            "notebook": "notebooks/01-panel.ipynb",
            "image": {"file": "results/panel.panel.png", "sha256": _sha(root / NB.PANEL_PNG)},
            "files": [{"path": "results/panel.panel.pdf", "sha256": _sha(root / NB.PANEL_PDF)}],
            "status": "verified",
            "made_from": {"code_sha256": hashing.code_sha256(fx.panel_nb),
                          "reads": [NB.file_entry(root, NB.TILE_A), NB.file_entry(root, NB.TILE_B)], "datasets": []}}
    (fx.panel / "item.json").write_text(json.dumps(item, indent=1))
    return item


def test_item_is_judged_against_made_from_after_a_hand_run(fx):
    _item_json(fx)
    st = _judge(fx.root)
    assert st["clean"] is True and _row(st, PANEL)["categories"] == ["up-to-date"]
    # an input changes; the item notebook is then run by hand, which refreshes its run file and writes a new
    # image to cache/rebuilt/. The kept image is still the old one.
    _different_image(fx.root / NB.TILE_A, fx.root / NB.TILE_A)
    _tiles_run(fx)                                              # the common notebook was run clean again
    rebuilt = fx.panel / "cache" / "rebuilt"
    rebuilt.mkdir(parents=True)
    _different_image(rebuilt / "panel.panel.png", fx.root / NB.PANEL_PNG)
    (rebuilt / "panel.panel.pdf").write_bytes(b"%PDF-1.4\n% rebuilt\n")
    _panel_run(fx, writes=("items/01-panel/cache/rebuilt/panel.panel.png",
                           "items/01-panel/cache/rebuilt/panel.panel.pdf"), clean=False)
    st = _judge(fx.root)
    panel = _row(st, PANEL)
    assert panel["categories"] == ["input-changed", "result-changed"] and panel["out_of_date"] is True
    assert _why(panel, "input-changed") == [{"category": "input-changed", "path": NB.TILE_A, "detail": "changed"}]
    assert _why(panel, "result-changed") == [{"category": "result-changed", "path": NB.PANEL_PNG,
                                              "detail": S.REBUILT_DIFFERS}]
    assert panel["check_state"] == "unchecked" and panel["run_clean"] is False
    assert st["out_of_date"] == [PANEL]
    assert S.good_to_read(fx.root, NB.PANEL_PNG) == (False, "input-changed")     # the kept image is the old one
    # the run file cannot show this: the hand run stored the hash of the tile as it is now, while made_from
    # still holds the hash of the tile the kept image was drawn from
    now = _sha(fx.root / NB.TILE_A)
    entry = NB.read_runfile(fx.panel_nb)["steps"][0]
    assert [f["sha256"] for f in entry["reads"] if f["path"] == NB.TILE_A] == [now]
    made_from = json.loads((fx.panel / "item.json").read_text())["made_from"]
    assert [f["sha256"] for f in made_from["reads"] if f["path"] == NB.TILE_A] != [now]
    (fx.panel / "item.json").unlink()
    assert "input-changed" not in _row(_judge(fx.root), PANEL)["categories"]


def test_item_script_under_made_from_changed(fx):
    script = fx.panel / "scripts" / "draw.py"
    script.parent.mkdir(exist_ok=True)
    script.write_text("print(1)\n")
    item = _item_json(fx)
    item["made_from"]["reads"].append(NB.file_entry(fx.root, "items/01-panel/scripts/draw.py"))
    (fx.panel / "item.json").write_text(json.dumps(item))
    assert _judge(fx.root)["clean"] is True
    script.write_text("print(2)\n")
    st = _judge(fx.root)
    panel = _row(st, PANEL)
    assert panel["categories"] == ["edited"] and panel["out_of_date"] is True and st["clean"] is False
    assert _why(panel) == [{"category": "edited", "detail": "script", "path": "items/01-panel/scripts/draw.py"}]
    assert S.good_to_read(fx.root, NB.PANEL_PNG) == (False, "input-changed")


def test_item_kept_image_is_good_to_read_by_made_from_not_by_the_run_file(fx):
    """A Report notebook reads the kept image. A run of the item notebook by hand with nothing changed is no
    evidence against it; an input changed and the item run clean again without accepting is."""
    _item_json(fx)
    NB._unit(fx.root, "summary")
    summary = NB.write_nb(fx.root / "summary" / "notebooks" / "summary.ipynb",
                          [_decl(needs=["../items/01-panel/results/panel.panel.png"], makes=["results/report.html"]),
                           'nb.step("info", "../items/01-panel/results/panel.panel.png", out="results/report")'])
    (fx.root / "summary/results/report.html").write_text("<p>report</p>\n")
    NB.write_runfile(summary, [{"cell": 1, "reads": [NB.PANEL_PNG], "writes": ["summary/results/report.html"]}])
    SUMMARY = "summary/notebooks/summary.ipynb"
    rebuilt = fx.panel / "cache" / "rebuilt"
    rebuilt.mkdir(parents=True)
    for name in ("panel.panel.png", "panel.panel.pdf"):
        (rebuilt / name).write_bytes((fx.panel / "results" / name).read_bytes())
    writes = ("items/01-panel/cache/rebuilt/panel.panel.png", "items/01-panel/cache/rebuilt/panel.panel.pdf")
    _panel_run(fx, writes=writes, clean=False)
    st = _judge(fx.root)
    assert S.good_to_read(fx.root, NB.PANEL_PNG) == (True, None)
    assert _result(st, NB.PANEL_PNG) == {"path": NB.PANEL_PNG, "made_by": PANEL, "category": "up-to-date"}
    assert S.evidence(fx.root, SUMMARY) == [] and _row(st, SUMMARY)["out_of_date"] is False
    _different_image(fx.root / NB.TILE_A, fx.root / NB.TILE_A)
    _tiles_run(fx)
    _panel_run(fx, writes=writes)                               # run clean, the new image not accepted
    assert S.good_to_read(fx.root, NB.PANEL_PNG) == (False, "input-changed")
    assert S.evidence(fx.root, SUMMARY) == [{"path": NB.PANEL_PNG, "reason": "input-changed", "notebook": PANEL,
                                             "command": f"cartoagent notebook run {PANEL}"}]
    assert _row(_judge(fx.root), SUMMARY)["out_of_date"] is True


def test_item_made_from_other_code_is_edited(fx):
    _item_json(fx)
    NB.write_nb(fx.panel_nb, NB.PANEL_CELLS + ['nb.show("results/panel.panel.pdf")'])
    panel = _row(_judge(fx.root), PANEL)
    assert panel["primary"] == "edited" and _why(panel, "edited")[0]["detail"] == "code-changed"
    assert panel["out_of_date"] is True


def test_item_kept_files_are_compared_with_item_json(fx):
    _item_json(fx)
    rebuilt = fx.panel / "cache" / "rebuilt"
    rebuilt.mkdir(parents=True)
    for name in ("panel.panel.png", "panel.panel.pdf"):
        (rebuilt / name).write_bytes((fx.panel / "results" / name).read_bytes())
    _panel_run(fx, writes=("items/01-panel/cache/rebuilt/panel.panel.png",
                           "items/01-panel/cache/rebuilt/panel.panel.pdf"))
    st = _judge(fx.root)
    assert _row(st, PANEL)["categories"] == ["up-to-date"] and st["clean"] is True
    assert _result(st, NB.PANEL_PNG) == {"path": NB.PANEL_PNG, "made_by": PANEL, "category": "up-to-date"}
    for p in rebuilt.iterdir():                                 # an emptied cache changes nothing
        p.unlink()
    assert _row(_judge(fx.root), PANEL)["categories"] == ["up-to-date"]
    (fx.root / NB.PANEL_PDF).write_bytes(b"%PDF-1.4\n% edited by hand\n")
    panel = _row(_judge(fx.root), PANEL)
    assert _why(panel) == [{"category": "result-changed", "path": NB.PANEL_PDF, "detail": "changed"}]
    assert S.good_to_read(fx.root, NB.PANEL_PDF) == (False, "changed-by-hand")


# ------------------------------------------------------------------------------------------------ judgements

EVIDENCE = "common/01-tiles/cache/k12.evidence.json"          # as typed: through the link of the group
EVIDENCE_SHOWN = "cache/common/01-tiles/k12.evidence.json"    # as status names it: its real place (ADR 0021)
ANSWER = "annotations/k12.annotations.json"
NAMES = "names/kidney.k12.tsv"
APPLIED = "annotations/k12.annotations.tsv"
APPLY_RECORD = "annotations/k12.annotations.provenance.json"


def _write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def _applied(fx, evidence=None, content=False, at=EVIDENCE, **record):
    """The files of one `annotate apply --names-out`: the evidence it read (made by a step, in a cache/), the
    agent's answer, the Names table and the table of the answer, and a Record shaped as that command writes it
    (paths as typed in the Runbook folder, each input with its sha256)."""
    evidence = evidence or {"created": "2026-11-15T09:30:00", "layer": "k12", "profiles": {"0": ["NPHS1", "NPHS2"]}}
    _write(fx.root, at, json.dumps(evidence))
    _write(fx.root, ANSWER, json.dumps({"factors": [{"k": 0, "name": "Podocyte"}]}))
    _write(fx.root, NAMES, "k\tname\tstatus\n0\tPodocyte\tdraft\n")
    _write(fx.root, APPLIED, "k\tname\n0\tPodocyte\n")
    inputs = {"annotations": [ANSWER], "annotations_sha256": {"k12.annotations.json": _sha(fx.root / ANSWER)},
              "evidence": at, "evidence_sha256": _sha(fx.root / at), "names": "names/k12.names.json",
              "layer": "k12"}
    if content:
        from cartoagent.commands._annotate import apply as A
        inputs["evidence_content_sha256"] = A.evidence_content_sha(evidence)
        inputs["annotations_content_sha256"] = {
            "k12.annotations.json": A.answer_content_sha(json.loads((fx.root / ANSWER).read_text()))}
    rec = {"argv": ["cartoagent", "annotate", "apply", ANSWER, "--evidence", at, "--names-out", NAMES],
           "cwd": str(fx.root), "time": "2026-11-15T10:30:00", "inputs": inputs, "outputs": [APPLIED, NAMES]}
    _write(fx.root, APPLY_RECORD, json.dumps(dict(rec, **record)))
    return evidence


def _older(st):
    return [n for n in st["notes"] if n["note"] == S.JUDGEMENT_OLDER]


def test_judgement_older_than_its_basis_is_reported_and_nothing_is_out_of_date(fx):
    _applied(fx)
    st = _judge(fx.root)
    assert st["notes"] == [] and st["clean"] is True
    _write(fx.root, EVIDENCE, json.dumps({"layer": "k12", "profiles": {"0": ["UMOD", "SLC12A1"]}}))
    st = _judge(fx.root)
    notes = _older(st)
    assert [n["path"] for n in notes] == [APPLIED, NAMES] and st["notes"] == notes       # one per Judgement file
    names = notes[1]
    assert names["record"] == APPLY_RECORD and names["command"] == "annotate apply"
    assert names["basis"] == [{"path": EVIDENCE_SHOWN, "detail": "changed"}]
    assert EVIDENCE_SHOWN in names["message"] and "Nothing is run again" in names["message"]
    # reported only: nothing is out of date, no notebook changes its state, the Runbook stays clean
    assert st["clean"] is True and st["out_of_date"] == []
    for row in st["notebooks"]:
        assert row["categories"] == ["up-to-date"] and row["out_of_date"] is False and row["why"] == []
    assert not [r for r in st["results"] if r["category"] != "up-to-date"]
    assert S.judgements_older(fx.root) == notes
    # it is of the whole Runbook: not listed when notebooks are named
    assert S.judge(fx.root, notebooks=[TILES])["notes"] == []
    # the agent's answer is part of the basis too
    _applied(fx)
    _write(fx.root, ANSWER, json.dumps({"factors": [{"k": 0, "name": "Thick ascending limb"}]}))
    assert [n["basis"] for n in _older(_judge(fx.root))] == [[{"path": ANSWER, "detail": "changed"}]] * 2


def test_judgement_basis_that_is_not_found_is_reported_as_not_comparable(fx):
    # an input that is gone cannot be told from a changed one (moved, deleted, an emptied cache, a fresh
    # clone): the Judgement is listed under its own note, and nothing is out of date
    _applied(fx)
    (fx.root / EVIDENCE).unlink()
    st = _judge(fx.root)
    assert _older(st) == [] and [(n["note"], n["path"]) for n in st["notes"]] == [
        (S.JUDGEMENT_NO_BASIS, APPLIED), (S.JUDGEMENT_NO_BASIS, NAMES)]
    note = st["notes"][1]
    assert note["basis"] == [{"path": EVIDENCE_SHOWN, "detail": "not found"}]
    assert "cannot be compared" in note["message"] and EVIDENCE_SHOWN in note["message"]
    assert "older" not in note["message"]
    assert st["clean"] is True and st["out_of_date"] == []
    # a changed input beside it: the Judgement is older, and the file not found is still listed
    _write(fx.root, ANSWER, json.dumps({"factors": [{"k": 0, "name": "Thick ascending limb"}]}))
    note = _older(_judge(fx.root))[1]
    assert note["basis"] == [{"path": ANSWER, "detail": "changed"}, {"path": EVIDENCE_SHOWN, "detail": "not found"}]
    assert "older than" in note["message"] and "Not found" in note["message"]


def _from_outside(fx, cwd, prefix):
    """The apply Record rewritten as a command run from `cwd` with every path typed with `prefix`."""
    path = fx.root / APPLY_RECORD
    rec = json.loads(path.read_text())
    rec["cwd"] = cwd
    rec["outputs"] = [prefix + o for o in rec["outputs"]]
    rec["inputs"]["evidence"] = prefix + rec["inputs"]["evidence"]
    rec["inputs"]["annotations"] = [prefix + a for a in rec["inputs"]["annotations"]]
    path.write_text(json.dumps(rec))


@pytest.mark.parametrize("cwd, prefix", [
    ("/somewhere/else/checkout", "runbooks/toy/"),                  # typed from the checkout root, other machine
    ("/somewhere/else/checkout", "/somewhere/else/checkout/runbooks/toy/"),      # typed absolute, other machine
    ("/somewhere/else/checkout/runbooks/toy/annotations", "../"),   # typed below the Runbook, other machine
])
def test_judgement_record_written_from_outside_the_runbook_or_on_another_machine(fx, cwd, prefix):
    _applied(fx)
    _from_outside(fx, cwd, prefix)
    assert _judge(fx.root)["notes"] == []
    _write(fx.root, EVIDENCE, json.dumps({"layer": "k12", "profiles": {"0": ["UMOD"]}}))
    notes = _older(_judge(fx.root))
    assert [(n["path"], n["basis"]) for n in notes] == [
        (p, [{"path": EVIDENCE_SHOWN, "detail": "changed"}]) for p in (APPLIED, NAMES)]
    (fx.root / EVIDENCE).unlink()
    assert [n["basis"] for n in _judge(fx.root)["notes"]] == [[{"path": EVIDENCE_SHOWN, "detail": "not found"}]] * 2


def test_evidence_made_by_a_step_and_a_notebook_that_needs_the_names_table(tmp_path):
    made = "common/01-a/results/k12.evidence.json"
    root = _runbook(tmp_path)
    a = _nb(root, "common/01-a", makes=["results/k12.evidence.json"],
            steps=['nb.step("annotate", "evidence", out="results/k12.evidence.json")'])
    x = _nb(root, "items/01-x", needs=["../../" + NAMES], makes=["results/x.png"])
    evidence = _applied(SimpleNamespace(root=root), at=made)
    _write(root, "items/01-x/results/x.png", "x\n")
    NB.write_runfile(a, [{"cell": 1, "reads": [], "writes": [made]}])
    NB.write_runfile(x, [{"cell": 1, "reads": [NAMES], "writes": ["items/01-x/results/x.png"]}])
    st = _judge(root)
    assert st["notes"] == [] and st["clean"] is True and st["out_of_date"] == []
    # a clean run makes the evidence again with other content; its run file holds the new content
    _write(root, made, json.dumps(dict(evidence, profiles={"0": ["UMOD", "SLC12A1"]})))
    NB.write_runfile(a, [{"cell": 1, "reads": [], "writes": [made]}])
    st = _judge(root)
    assert [(n["path"], n["basis"]) for n in _older(st)] == [
        (p, [{"path": made, "detail": "changed"}]) for p in (APPLIED, NAMES)]
    # the notebook that needs the Names table is not out of date because of it
    assert S.good_to_read(root, NAMES) == (True, None) and S.evidence(root, CHAIN_X) == []
    for row in st["notebooks"]:
        assert row["categories"] == ["up-to-date"] and row["out_of_date"] is False and row["why"] == []
    assert st["clean"] is True and st["out_of_date"] == []


def test_evidence_made_again_with_the_same_content_is_not_a_changed_basis(fx):
    evidence = _applied(fx, content=True)
    _write(fx.root, EVIDENCE, json.dumps(dict(evidence, created="2026-11-15T12:00:00")))     # a clean run re-made it
    assert _judge(fx.root)["notes"] == []
    _write(fx.root, ANSWER, json.dumps({"factors": [{"name": "Podocyte", "k": 0}]}, indent=2))  # same answer
    assert _judge(fx.root)["notes"] == []
    _write(fx.root, EVIDENCE, json.dumps(dict(evidence, profiles={"0": ["UMOD"]})))
    assert [n["path"] for n in _older(_judge(fx.root))] == [APPLIED, NAMES]
    _write(fx.root, EVIDENCE, "not JSON")
    assert [n["basis"] for n in _older(_judge(fx.root))] == [[{"path": EVIDENCE_SHOWN, "detail": "changed"}]] * 2


def test_judgement_basis_given_as_files_and_only_the_newest_record_counts(fx):
    # the Record here has the {file, sha256} shape; `roi review build|merge` and `annotate verify` do not store
    # their inputs that way today, so their Judgements are not covered until those commands do
    res = fx.tiles / "results"
    (res / "cells.tsv").write_text("cell\tx\n1\t2\n")
    (res / "review.geojson").write_text("{}")
    record = {"argv": ["cartoagent", "roi", "review", "merge", "cells.tsv"], "cwd": "common/01-tiles/results",
              "time": "2026-11-15T10:30:00", "outputs": ["common/01-tiles/results/review.geojson"],
              "inputs": {"files": [{"file": "cells.tsv", "sha256": _sha(res / "cells.tsv"), "size": 13}],
                         "dataset": {"alias": "kidney"}}}
    (res / "review.provenance.json").write_text(json.dumps(record))
    assert _judge(fx.root)["notes"] == []
    (res / "cells.tsv").write_text("cell\tx\n1\t3\n")
    notes = _older(_judge(fx.root))
    assert [(n["path"], n["command"], n["basis"]) for n in notes] == [
        ("common/01-tiles/results/review.geojson", "roi review",
         [{"path": "common/01-tiles/results/cells.tsv", "detail": "changed"}])]
    # a build command with a changed input is not a Judgement
    (res / "made.tsv").write_text("x\n")
    (res / "made.provenance.json").write_text(json.dumps(dict(
        record, argv=["cartoagent", "composition"], outputs=["common/01-tiles/results/made.tsv"])))
    assert [n["path"] for n in _older(_judge(fx.root))] == ["common/01-tiles/results/review.geojson"]
    # a later Record that lists the file replaces the earlier one: made again from the files as they are now
    again = dict(record, time="2026-11-15T11:30:00")
    again["inputs"] = {"files": [{"file": "cells.tsv", "sha256": _sha(res / "cells.tsv"), "size": 13}]}
    (res / "review2.provenance.json").write_text(json.dumps(again))
    assert _judge(fx.root)["notes"] == []
    # Records in backups/ are never read
    backup = fx.root / "backups" / "2026-11-15" / "common" / "01-tiles" / "results"
    backup.mkdir(parents=True)
    (backup / "review.provenance.json").write_text(json.dumps(dict(record, time="2026-11-15T12:30:00")))
    assert _judge(fx.root)["notes"] == []


# ------------------------------------------------------------------------------------------------ the Report notebook

FLOW = "common/03-flow/notebooks/03-flow.ipynb"
REPORT_NB = "summary/notebooks/summary.ipynb"
CLAIMS = "summary/claims.yaml"


@pytest.fixture
def sfx(tmp_path):
    return SM.fixture_summary(tmp_path)


def _report_run(sfx, **kw):
    """The run file of the Report notebook as its calls write it: one entry for each call, with the files the
    call read and an empty needs list (the calls run in the session; they write no file and no Record)."""
    figure = [NB.TILE_A, SM.TILES_RECORD]
    item = [NB.PANEL_PNG, SM.PANEL_RECORD, SM.PANEL_ITEM, SM.PANEL_CAPTION]
    steps = [{"cell": SM.CELL_NUMBERS, "n": n, "command": "nb.number", "reads": [NB.TILE_TABLE]} for n in range(3)]
    steps += [{"cell": SM.CELL_SHARE, "command": "nb.number", "reads": [SM.FLOW_TABLE]},
              {"cell": SM.CELL_ITEM_FIGURE, "command": "nb.figure", "reads": item},
              {"cell": SM.CELL_FIGURE, "command": "nb.figure", "reads": figure},
              {"cell": SM.CELL_SANKEY, "command": "nb.sankey",
               "reads": [SM.FLOW_JSON, SM.FLOW_PNG, SM.FLOW_RECORD]},
              {"cell": SM.CELL_TABLE, "command": "nb.data_table", "reads": [NB.TILE_TABLE, SM.TILES_RECORD]},
              {"cell": SM.CELL_JUDGEMENT, "command": "nb.judgement", "reads": [SM.NAMES, SM.NAMES_RECORD]}]
    steps += [{"cell": c, "command": "nb.claim", "reads": [CLAIMS]} for c in SM.CELL_CLAIMS]
    steps += [{"cell": SM.CELL_LEAD, "command": "nb.lead", "reads": [CLAIMS]}]
    return NB.write_runfile(sfx.notebook, steps, **kw)


def test_report_notebook_that_was_never_run_breaks_no_layout_rule(sfx):
    # its needs list names the Records and the caption of the figures it shows: files written beside a result
    # that no makes list names
    st = _judge(sfx.root)
    assert st["rules"] == []
    assert _why(_row(st, REPORT_NB)) == [{"category": "edited", "detail": "never_run"}]
    assert st["out_of_date"] == [REPORT_NB] and st["run_order"] == [TILES, LOOSE, FLOW, PANEL, REPORT_NB]
    assert S.evidence(sfx.root, REPORT_NB) == []                # nothing to make first, the caption included
    # a needed result that is neither a Record nor a caption still has to be made by a notebook
    (sfx.root / "common/03-flow/results/stray.tsv").write_text("x\n")
    cells = list(SM.SUMMARY_CELLS)
    cells[1] = cells[1].replace('"claims.yaml",', '"claims.yaml",\n        "../common/03-flow/results/stray.tsv",')
    NB.write_nb(sfx.notebook, cells)
    assert _rules(sfx.root) == [("needs-unmade", "summary", "../common/03-flow/results/stray.tsv")]
    assert [(e["path"], e["reason"]) for e in S.evidence(sfx.root, REPORT_NB)] == [
        ("common/03-flow/results/stray.tsv", "no-notebook")]


def test_report_notebook_entries_with_reads_and_no_needs_are_judged_like_any_other(sfx):
    run = _report_run(sfx)
    assert all(s["needs"] == [] and s["writes"] == [] and s["record"] is None for s in run["steps"])
    st = _judge(sfx.root)
    assert st["clean"] is True and st["out_of_date"] == [] and st["rules"] == [] and st["notes"] == []
    row = _row(st, REPORT_NB)
    assert row["categories"] == ["up-to-date"] and row["why"] == [] and row["run_clean"] is True
    assert row["kind"] == "summary" and row["required"] is True
    # a file one of the calls read has other content now: the wording file ...
    with open(sfx.root / CLAIMS, "a") as fh:
        fh.write("subtitle: a new subtitle\n")
    st = _judge(sfx.root)
    row = _row(st, REPORT_NB)
    assert row["categories"] == ["input-changed"] and st["out_of_date"] == [REPORT_NB] and st["clean"] is False
    assert _why(row) == [{"category": "input-changed", "path": CLAIMS, "detail": "changed"}]
    # ... which a clean run of the Report notebook alone settles (the export makes that run before it judges)
    _report_run(sfx)
    st = _judge(sfx.root)
    assert st["clean"] is True and _row(st, REPORT_NB)["categories"] == ["up-to-date"]
    # a cell of these calls that was edited has no entry any more
    _edit_cell(sfx.notebook, SM.SUMMARY_CELLS, SM.CELL_SHARE, SM.SUMMARY_CELLS[SM.CELL_SHARE].replace(".3f", ".2f"))
    row = _row(_judge(sfx.root), REPORT_NB)
    assert row["primary"] == "edited" and row["out_of_date"] is True


def test_result_edited_by_hand_that_the_report_notebook_needs_makes_it_out_of_date(sfx):
    _report_run(sfx)
    assert _judge(sfx.root)["clean"] is True
    table = sfx.root / SM.FLOW_TABLE
    table.write_text(table.read_text().replace("0.", "9."))                      # a number changed by hand
    st = _judge(sfx.root)
    row = _row(st, REPORT_NB)
    assert row["out_of_date"] is True and REPORT_NB in st["out_of_date"] and st["clean"] is False
    assert {"category": "input-changed", "path": SM.FLOW_TABLE, "detail": "changed"} in row["why"]
    assert {"detail": "needs-not-ready", "path": SM.FLOW_TABLE, "reason": "changed-by-hand",
            "notebook": FLOW} in row["why"]
    assert _result(st, SM.FLOW_TABLE)["detail"] == "changed-by-hand"
    # running the Report notebook again reads the edited table, and does not make the edit go away: the
    # notebook stays out of date for as long as the table is not what its step wrote
    _report_run(sfx)
    st = _judge(sfx.root)
    row = _row(st, REPORT_NB)
    assert row["categories"] == ["up-to-date"] and row["out_of_date"] is True and st["clean"] is False
    assert _why(row) == [{"detail": "needs-not-ready", "path": SM.FLOW_TABLE, "reason": "changed-by-hand",
                          "notebook": FLOW}]
    assert st["out_of_date"] == [REPORT_NB]
    # the same for an image replaced by hand
    sfx2 = SM.fixture_summary(sfx.root.parent / "again")
    _different_image(sfx2.root / SM.FLOW_PNG, sfx2.root / SM.FLOW_PNG)
    _report_run(sfx2)
    st = _judge(sfx2.root)
    assert st["out_of_date"] == [REPORT_NB] and st["clean"] is False
    assert [(y["path"], y["reason"]) for y in _why(_row(st, REPORT_NB), detail="needs-not-ready")] == [
        (SM.FLOW_PNG, "changed-by-hand")]


def test_files_of_report_export_are_not_results_no_notebook_makes(sfx):
    _report_run(sfx)
    res = sfx.summary / "results"
    (res / "report" / "history").mkdir(parents=True)
    written = ["report.html", "report.draft.html", "report/history/round-001.json",
               "report/history/round-001.spec.yaml", "report/history/round-002.json", "stray.txt"]
    for name in written:
        (res / name).write_text("x\n")

    def loose():
        return [r["path"] for r in _judge(sfx.root)["results"] if r["category"] == "no-notebook"]

    assert loose() == sorted("summary/results/" + n for n in written)           # no Record of the export yet
    # the Record of a Draft export names the Draft only; the Report kept beside it and the round snapshots of
    # earlier exports are passed over too
    (res / "report.report.provenance.json").write_text(json.dumps(
        {"argv": ["cartoagent", "report", "export", "--runbook", "toy"], "cwd": ".", "time": LATER,
         "inputs": {}, "outputs": ["summary/results/report.draft.html"], "params": {"draft": True}}))
    assert loose() == ["summary/results/stray.txt"]
    st = _judge(sfx.root)
    assert st["clean"] is True and _row(st, REPORT_NB)["categories"] == ["up-to-date"]
    # an output the Record names under another name is passed over as well
    (res / "page.html").write_text("x\n")
    (res / "report.report.provenance.json").write_text(json.dumps(
        {"argv": ["cartoagent", "report", "export", "--out", "summary/results/page.html"], "cwd": ".",
         "outputs": ["summary/results/page.html"]}))
    assert loose() == ["summary/results/stray.txt"]
    # a Record of another command does not do this
    (res / "report.report.provenance.json").write_text(json.dumps(
        {"argv": ["cartoagent", "report", "build", "summary/report.yaml"], "cwd": ".",
         "outputs": ["summary/results/page.html"]}))
    assert "summary/results/report.html" in loose() and "summary/results/page.html" in loose()


# ------------------------------------------------------------------------------------------------ made from

def test_made_from_of_a_file_a_step_wrote(sfx):
    root = sfx.root
    got = S.made_from(root, SM.FLOW_PNG)
    assert set(got) == {"path", "kind", "notebook", "recorded", "code_sha256", "files", "datasets", "records",
                        "steps", "message"}
    assert (got["path"], got["kind"], got["notebook"], got["recorded"], got["message"]) == (
        SM.FLOW_PNG, "step", FLOW, True, None)
    assert got["kind"] in S.MADE_KINDS and got["code_sha256"] == hashing.code_sha256(sfx.flow_nb)
    assert got["files"] == [{"path": SM.FLOW_SCRIPT, "sha256": _sha(root / SM.FLOW_SCRIPT), "script": True},
                            {"path": NB.TILE_TABLE, "sha256": _sha(root / NB.TILE_TABLE), "script": False}]
    assert got["records"] == [SM.FLOW_RECORD] and got["datasets"] == []
    assert [(s["notebook"], s["command"], s["record"]) for s in got["steps"]] == [
        (FLOW, "python scripts/flow.py", SM.FLOW_RECORD)]
    assert S.made_from(root, root / SM.FLOW_PNG) == got                          # an absolute path
    # the hashes are the ones stored when the step ran, not those of the files as they are now
    before = _sha(root / NB.TILE_TABLE)
    (root / NB.TILE_TABLE).write_text("tile\tsize\tred_sum\na\t24\t1\n")
    assert S.made_from(root, SM.FLOW_PNG)["files"][1]["sha256"] == before
    # deep: also what the files behind it were made from
    deep = S.made_from(root, SM.FLOW_PNG, deep=True)
    assert [(b["path"], b["kind"], b["notebook"]) for b in deep["behind"]] == [(NB.TILE_TABLE, "step", TILES)]
    assert deep["behind"][0]["records"] == [SM.TILES_RECORD]
    assert {k: v for k, v in deep.items() if k != "behind"} == S.made_from(root, SM.FLOW_PNG)
    # a file no notebook makes
    names = S.made_from(root, SM.NAMES)
    assert (names["kind"], names["notebook"], names["recorded"], names["files"], names["records"]) == (
        "no-notebook", None, False, [], [])
    assert names["message"] == S.NO_NOTEBOOK_MADE


def test_made_from_goes_over_the_steps_behind_an_intermediate(tmp_path):
    root = _chain(tmp_path)
    got = S.made_from(root, A_TSV)
    assert got["kind"] == "step" and [f["path"] for f in got["files"]] == ["markers.tsv"]
    assert len(got["steps"]) == 2 and got["recorded"] is False   # the step that wrote it and the one behind it
    assert S.makers_behind(root, ["items/01-x/results/x.png"]) == [CHAIN_A, CHAIN_X]


def test_made_from_gives_the_dataset_entries(tmp_path):
    root = _runbook(tmp_path, "name: rb\ndatasets:\n  kidney: {id: some-id}\n")
    a = _nb(root, "common/01-a", needs=["dataset:kidney"], makes=["results/x.tsv", "results/free.tsv"],
            steps=['nb.step("info", "-d", "kidney", out="results/x")'])
    (root / "common/01-a/results/x.tsv").write_text("x\n")
    entry = runfile.dataset_entry(root, "kidney")
    NB.write_runfile(a, [{"cell": 1, "writes": ["common/01-a/results/x.tsv"], "datasets": [entry, entry]}])
    assert S.made_from(root, "common/01-a/results/x.tsv")["datasets"] == [entry]
    assert S.made_from(root, "common/01-a/results/free.tsv")["datasets"] == [entry]     # from the needs list


def test_made_from_of_a_display_item_comes_from_item_json(sfx):
    root = sfx.root
    got = S.made_from(root, NB.PANEL_PNG)
    item = json.loads((root / SM.PANEL_ITEM).read_text())
    assert (got["kind"], got["notebook"], got["recorded"]) == ("item", PANEL, True)
    assert got["code_sha256"] == item["made_from"]["code_sha256"]
    assert got["files"] == [dict(f, script=False) for f in item["made_from"]["reads"]]
    assert got["records"] == [SM.PANEL_RECORD] and got["datasets"] == []
    assert [s["command"] for s in got["steps"]] == ["cartoagent plot panel"]
    # a run of the item notebook by hand after an input changed does not change what the kept image was made from
    _different_image(root / NB.TILE_A, root / NB.TILE_A)
    _panel_run(sfx.base, clean=False)
    assert S.made_from(root, NB.PANEL_PNG)["files"] == got["files"]
    assert S.made_from(root, NB.PANEL_PDF)["kind"] == "item"                     # the other kept file
    # with no made_from in item.json the run file is what there is
    (root / SM.PANEL_ITEM).unlink()
    assert S.made_from(root, NB.PANEL_PNG)["kind"] == "step"


def _flow_with_free_cell(sfx):
    free = "import pandas as pd\npd.DataFrame().to_csv('results/free.tsv')"
    cells = list(SM.FLOW_CELLS)
    cells[1] = cells[1].replace('"results/flow.sankey.png",', '"results/flow.sankey.png",\n        '
                                                               '"results/free.tsv",')
    NB.write_nb(sfx.flow_nb, cells + [free])
    (sfx.flow / "results" / "free.tsv").write_text("x\n")
    NB.write_runfile(sfx.flow_nb, [{"cell": SM.FLOW_STEP, "command": "python scripts/flow.py",
                                    "record": SM.FLOW_RECORD, "reads": [SM.FLOW_SCRIPT, NB.TILE_TABLE],
                                    "needs": [NB.TILE_TABLE],
                                    "writes": [SM.FLOW_TABLE, SM.FLOW_JSON, SM.FLOW_PNG]}])
    return "common/03-flow/results/free.tsv"


def test_made_from_says_when_free_cell_code_made_the_file(sfx):
    root = sfx.root
    free = _flow_with_free_cell(sfx)
    assert _result(_judge(root), free)["made_by"] == "free cell code"
    got = S.made_from(root, free)
    assert (got["kind"], got["notebook"], got["recorded"]) == ("free-cell-code", FLOW, False)
    assert got["message"] == S.FREE_CODE_MADE and got["records"] == [] and got["steps"] == []
    # no hash was stored for it: the notebook's code and what the notebook needs, as they are now
    assert got["code_sha256"] == hashing.code_sha256(sfx.flow_nb)
    assert got["files"] == [{"path": NB.TILE_TABLE, "sha256": _sha(root / NB.TILE_TABLE), "script": False}]
    (root / NB.TILE_TABLE).write_text("tile\tsize\tred_sum\na\t24\t1\n")
    assert S.made_from(root, free)["files"][0]["sha256"] == _sha(root / NB.TILE_TABLE)
    (root / NB.TILE_TABLE).unlink()
    assert S.made_from(root, free)["files"][0]["sha256"] is None
    # a file a notebook lists in makes that nothing wrote, in a notebook with no Free cell code
    fx2 = NB.fixture_runbook(root.parent / "plain", made=False)
    got = S.made_from(fx2.root, NB.TILE_A)
    assert (got["kind"], got["notebook"], got["message"]) == ("no-step", TILES, S.NO_STEP_MADE)


def test_makers_behind(sfx):
    root = sfx.root
    assert S.makers_behind(root, [NB.PANEL_PNG]) == [TILES, PANEL]
    assert S.makers_behind(root, [SM.FLOW_PNG, SM.NAMES]) == [TILES, FLOW]
    assert S.makers_behind(root, [root / NB.TILE_A]) == [TILES]
    assert S.makers_behind(root, [NB.PANEL_PNG, SM.FLOW_TABLE, NB.LOOSE_TABLE]) == [TILES, LOOSE, FLOW, PANEL]
    assert S.makers_behind(root, [SM.NAMES, "README.md"]) == [] and S.makers_behind(root, []) == []
    # a Record is made by the notebook whose step wrote it (a run file lists it among the step's writes)
    assert S.makers_behind(root, [SM.FLOW_RECORD]) == []                        # the fixture's run file does not
    NB.write_runfile(sfx.flow_nb, [{"cell": SM.FLOW_STEP, "command": "python scripts/flow.py",
                                    "record": SM.FLOW_RECORD, "reads": [SM.FLOW_SCRIPT, NB.TILE_TABLE],
                                    "writes": [SM.FLOW_TABLE, SM.FLOW_JSON, SM.FLOW_PNG, SM.FLOW_RECORD]}])
    assert S.makers_behind(root, [SM.FLOW_RECORD]) == [TILES, FLOW]
    assert S.made_from(root, SM.FLOW_RECORD)["kind"] == "step"
    # a file made by Free cell code: through everything its notebook needs
    assert S.makers_behind(root, [_flow_with_free_cell(sfx)]) == [TILES, FLOW]
    state = S.load(root)
    assert S.makers_behind(root, [NB.PANEL_PNG], state=state) == [TILES, PANEL]
