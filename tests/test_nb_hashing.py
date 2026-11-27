"""Notebook hashes and cell kinds (cartoagent/notebook/hashing.py), and a self-test of the shared test helper
(tests/helpers/notebooks.py): the fixture Runbook and write_runfile give JSON of the agreed shape.
No kernel, no network."""
import json
import subprocess
import sys

import pytest

from cartoagent import notebook as NBK
from cartoagent.notebook import hashing as H
from cartoagent.notebook import layout
from helpers import notebooks as NB

DECL = 'from cartoagent.nb import notebook\n\nnb = notebook(needs=[], makes=["results/a.png"])'
CELLS = [
    ("md", "# Title"),
    DECL,                                                    # 1 declaration
    'ROI = "../../common/01-regions/results/glom.geojson"\nPAD = 25',     # 2 constants
    'nb.step("draw factors", roi=ROI, pad=PAD, out="cache/a")',           # 3 step
    ("md", "a note between the steps"),
    'nb.step("plot panel", "cache/a.png", out="results/a")',              # 5 step
    'import pandas as pd\nt = pd.read_csv("results/a.tsv", sep="\\t")',   # 6 free
    'nb.show("results/a.png")',                                           # 7 step
]


def _rows(tmp_path, cells=CELLS, name="x.ipynb"):
    return H.cells(NB.write_nb(tmp_path / name, cells))


def _hashes(rows):
    return {r["index"]: (r["cell_sha256"], r["context_sha256"]) for r in rows if "cell_sha256" in r}


def _edit(cells, index, new):
    out = list(cells)
    out[index] = new
    return out


# ------------------------------------------------------------------------------------------------ hashes

def test_normalize_ignores_trailing_spaces_and_blank_lines():
    assert H.normalize("a = 1   \nb = 2\t\n\n\n") == "a = 1\nb = 2"
    assert H.normalize(["a = 1  \n", "b = 2\n", "\n"]) == "a = 1\nb = 2"
    assert H.normalize("a = 1\r\nb = 2\r\n") == "a = 1\nb = 2"
    assert H.cell_sha256("x = 1  \n\n") == H.cell_sha256("x = 1")
    assert H.cell_sha256("  x = 1") != H.cell_sha256("x = 1")        # leading spaces are code
    assert H.cell_sha256("\nx = 1") != H.cell_sha256("x = 1")


def test_trailing_spaces_keep_every_hash(tmp_path):
    base = NB.write_nb(tmp_path / "a.ipynb", CELLS)
    spaced = NB.write_nb(tmp_path / "b.ipynb",
                         [c if not isinstance(c, str) else c.replace("\n", "   \n") + "  \n\n" for c in CELLS])
    assert H.code_sha256(base) == H.code_sha256(spaced)
    assert _hashes(H.cells(base)) == _hashes(H.cells(spaced))


def test_text_cell_edit_keeps_every_hash(tmp_path):
    base = NB.write_nb(tmp_path / "a.ipynb", CELLS)
    edited = NB.write_nb(tmp_path / "b.ipynb", _edit(CELLS, 4, ("md", "another note, much longer")))
    added = NB.write_nb(tmp_path / "c.ipynb", CELLS[:4] + [("md", "new"), ("raw", "raw text"), ""] + CELLS[4:])
    assert H.code_sha256(base) == H.code_sha256(edited) == H.code_sha256(added)
    assert sorted(_hashes(H.cells(base)).values()) == sorted(_hashes(H.cells(edited)).values()) \
        == sorted(_hashes(H.cells(added)).values())


def test_outputs_and_counts_are_not_hashed(tmp_path):
    base = NB.write_nb(tmp_path / "a.ipynb", CELLS)
    nb = H.read(base)
    for cell in nb["cells"]:
        if cell["cell_type"] == "code":
            cell["execution_count"] = 7
            cell["outputs"] = [{"output_type": "stream", "name": "stdout", "text": ["hello\n"]}]
            cell["metadata"] = {"tags": ["x"]}
    assert H.code_sha256(nb) == H.code_sha256(base)
    assert _hashes(H.cells(nb)) == _hashes(H.cells(base))


def test_step_edit_changes_only_that_cell(tmp_path):
    before = _hashes(_rows(tmp_path))
    edited = _edit(CELLS, 3, 'nb.step("draw factors", roi=ROI, pad=PAD + 5, out="cache/a")')
    after = _hashes(_rows(tmp_path, edited, "b.ipynb"))
    assert before[3][0] != after[3][0]
    assert before[3][1] == after[3][1]                       # its own context is the same
    for i in (1, 2, 5, 6, 7):
        assert before[i] == after[i], i                      # cell hash and context hash of every other cell
    assert H.code_sha256(NB.write_nb(tmp_path / "c.ipynb", CELLS)) != \
        H.code_sha256(NB.write_nb(tmp_path / "d.ipynb", edited))


def test_appended_step_cell_keeps_the_others_current(tmp_path):
    before = _rows(tmp_path)
    more = CELLS[:4] + ['nb.step("info", out="cache/info")'] + CELLS[4:]
    path = NB.write_nb(tmp_path / "b.ipynb", more)
    for row in before:
        if "cell_sha256" in row:
            assert H.is_current(path, row), row["index"]


CROSS = [
    DECL,
    'PAD = 25\nnb.step("info", "kidney-sc", out="cache/info")',                        # 1 sets a constant
    'from cartoagent import viewer\ndesc = viewer.describe("k", pad=25)\nviewer.show_map(desc)',     # 2 sets a description
    'L = ["a"]\nr = nb.step("info", out="cache/i2")',                                  # 3 sets a list
    'nb.step("draw factors", pad=PAD, out="cache/a")',                                 # 4
    'nb.draw(desc, out="cache/fig")',                                                  # 5
    'for x in L:\n    nb.step("markers", l=x, out="cache/" + x)',                      # 6
]


@pytest.mark.parametrize("index,old,new", [(1, "PAD = 25", "PAD = 40"), (2, "pad=25", "pad=99"),
                                           (3, '["a"]', '["a", "b"]')])
def test_name_set_in_a_step_cell_is_in_the_context_below(tmp_path, index, old, new):
    rows = _rows(tmp_path, CROSS)
    assert [r["kind"] for r in rows] == ["declaration"] + ["step"] * 6
    before = _hashes(rows)
    after = _hashes(_rows(tmp_path, _edit(CROSS, index, CROSS[index].replace(old, new)), "b.ipynb"))
    for i in range(1, index + 1):
        assert before[i][1] == after[i][1], i                # the cell itself and those above: same context
    for i in range(index + 1, 7):
        assert before[i][0] == after[i][0] and before[i][1] != after[i][1], i


def test_step_cell_calls_are_not_in_the_context_below(tmp_path):
    before = _rows(tmp_path, CROSS)
    # an edit to the helper call of a cell that also sets a name, and a new step cell that sets none
    edited = _edit(CROSS, 1, CROSS[1].replace("cache/info", "cache/info2"))
    edited = _edit(edited, 3, CROSS[3].replace("cache/i2", "cache/i3"))
    edited = _edit(edited, 2, CROSS[2].replace("viewer.show_map(desc)", "viewer.show_map(desc, height=600)"))
    path = NB.write_nb(tmp_path / "b.ipynb", edited[:4] + ['r2 = nb.step("info", out="cache/new")',
                                                           'nb.show("cache/a.png")'] + edited[4:])
    for row in before[4:]:
        assert H.is_current(path, row), row["index"]
    assert H.carried(CROSS[1]) == "PAD = 25" and H.carried(CROSS[4]) == "" and H.carried(CROSS[6]) == ""
    assert H.carried(CROSS[2]) == 'from cartoagent import viewer\ndesc = viewer.describe("k", pad=25)'
    assert H.carried('r = nb.step("info")\nX = (1,\n     2)') == "X = (1,\n     2)"
    assert H.carried('r = book.step("info")', nb_name="book") == ""


def test_records_marks_the_cells_that_get_entries(tmp_path):
    rows = _rows(tmp_path, CROSS + ['nb.show("a.png")\nnb.table("a.tsv")', "viewer.show_map(desc)", "X = 1"])
    assert [r.get("records") for r in rows] == [None, True, False, True, True, True, True, False, False, None]
    assert H.records('for a in ["x"]:\n    nb.run_args(["info", a])') and H.records('nb.script("scripts/x.py")')
    assert not H.records('other.step("info")') and H.records('b.step("info")', nb_name="b")
    # the fixture: its show and table cells have no entry, and every recording cell has a current one
    fx = NB.fixture_runbook(tmp_path / "fx")
    for nb_path, want in ((fx.tiles_nb, {3: True, 4: False}), (fx.loose_nb, {1: True}),
                          (fx.panel_nb, {2: True, 3: False})):
        rows = H.cells(nb_path)
        assert {r["index"]: r["records"] for r in rows if r["kind"] == "step"} == want
        steps = NB.read_runfile(nb_path)["steps"]
        with_entry = {r["index"] for r in rows if any(s["cell_sha256"] == r.get("cell_sha256") and
                                                      H.is_current(nb_path, s, rows) for s in steps)}
        assert with_entry == {i for i, rec in want.items() if rec}


def test_constants_edit_changes_the_context_of_cells_below(tmp_path):
    before = _hashes(_rows(tmp_path))
    after = _hashes(_rows(tmp_path, _edit(CELLS, 2, CELLS[2].replace("25", "40")), "b.ipynb"))
    assert before[1] == after[1]                             # the declaration above it: nothing changes
    assert before[2][0] != after[2][0] and before[2][1] == after[2][1]
    for i in (3, 5, 6, 7):
        assert before[i][0] == after[i][0], i                # the cells themselves are the same
        assert before[i][1] != after[i][1], i                # their context is not


def test_free_cell_edit_changes_the_context_below_it_only(tmp_path):
    before = _hashes(_rows(tmp_path))
    after = _hashes(_rows(tmp_path, _edit(CELLS, 6, CELLS[6] + "\nt = t.head()"), "b.ipynb"))
    for i in (1, 2, 3, 5):
        assert before[i] == after[i], i
    assert before[7][0] == after[7][0] and before[7][1] != after[7][1]


def test_declaration_edit_changes_every_context(tmp_path):
    before = _hashes(_rows(tmp_path))
    after = _hashes(_rows(tmp_path, _edit(CELLS, 1, DECL.replace("a.png", "b.png")), "b.ipynb"))
    for i in (2, 3, 5, 6, 7):
        assert before[i][0] == after[i][0] and before[i][1] != after[i][1], i


def test_context_and_current(tmp_path):
    path = NB.write_nb(tmp_path / "x.ipynb", CELLS)
    rows = {r["index"]: r for r in H.cells(path)}
    assert H.context_sha256(path, 3) == rows[3]["context_sha256"]
    # the context of cell 3 is the declaration and the constants cell; that of cell 7 also has the free cell
    joined = H.SEPARATOR.join(H.normalize(CELLS[i]) for i in (1, 2))
    assert rows[3]["context_sha256"] == H.cell_sha256(joined) == rows[5]["context_sha256"]
    assert rows[7]["context_sha256"] == H.cell_sha256(H.SEPARATOR.join(H.normalize(CELLS[i]) for i in (1, 2, 6)))
    with pytest.raises(ValueError):
        H.context_sha256(path, 0)                            # a text cell
    with pytest.raises(IndexError):
        H.context_sha256(path, 99)
    entry = {"cell_sha256": rows[3]["cell_sha256"], "context_sha256": rows[3]["context_sha256"]}
    assert H.is_current(path, entry)
    assert not H.is_current(path, dict(entry, context_sha256="0" * 64))
    assert not H.is_current(path, dict(entry, cell_sha256="0" * 64))          # the cell was edited or deleted
    assert H.step_key(rows[3]["cell_sha256"], 2) == rows[3]["cell_sha256"][:12] + ":2"
    assert H.log_name("3f9a12c4d0e1:0") == "3f9a12c4d0e1-0.log"


def test_code_sha256_is_the_documented_join(tmp_path):
    path = NB.write_nb(tmp_path / "x.ipynb", ["a = 1  ", ("md", "t"), "", "b = 2\n\n"])
    assert H.code_sha256(path) == H.cell_sha256("a = 1\n# ---\nb = 2")
    assert [i for i, _ in H.code_cells(path)] == [0, 3]      # the empty code cell is skipped


# ------------------------------------------------------------------------------------------------ cell kinds

def test_kinds_of_a_notebook(tmp_path):
    rows = _rows(tmp_path)
    assert [r["kind"] for r in rows] == ["text", "declaration", "constants", "step", "text", "step", "free", "step"]
    assert [r["id"] for r in rows][:2] == ["c0", "c1"] and rows[1]["type"] == "code"
    assert "cell_sha256" not in rows[0]


@pytest.mark.parametrize("source", [
    'x = 1',
    'ROI = "a.geojson"\nPAD = 25\nLAYERS = ["t12-f48", "t18-f24"]\nPAIRS = [("a", "b"), ("c", "d")]',
    'OUT = "cache/" + NAME\nTITLE = f"{NAME} at {PAD} um"\nOPT = {"pad": -5, "ok": True, "none": None}',
    'a, b = 1, 2\nn: int = 3',
    '# only a comment',
    '"""a note"""\nx = 1.5',
])
def test_constants_cells(source):
    assert H.classify(source) == "constants"


@pytest.mark.parametrize("source", [
    'nb.step("draw factors", dataset="kidney-sc", l="t12-f48", out="cache/a")',
    'r = nb.step("info", "kidney-sc")\nnb.show("cache/a.png")\nnb.table("results/a.tsv", rows=5)',
    'OUT = "cache/a"\nnb.script("scripts/x.py", seed=1, out=OUT)',
    'nb.run_args(["draw", "cells", "kidney-sc", "--out", "cache/c"], reads=["fig.view.json"])',
    'from cartoagent.nb import notebook\nimport cartoagent\nnb.show("a.png")',
])
def test_step_cells(source):
    assert H.classify(source) == "step"


@pytest.mark.parametrize("source", [
    'for layer in ["t12-f48", "t18-f24"]:\n    nb.step("markers", l=layer, out="cache/m-" + layer)',
    'for a, b in [("x", "y"), ("u", "v")]:\n    out = f"cache/{a}-{b}"\n    nb.step("compare-models", a, b, out=out)',
    'LAYERS = ["t12-f48", "t18-f24"]\nfor layer in LAYERS:\n    r = nb.step("markers", l=layer)\nnb.show("x.png")',
])
def test_loop_cells_are_step_cells(source):
    assert H.classify(source) == "step"


def test_loop_over_a_list_of_a_cell_above(tmp_path):
    loop = 'for layer in LAYERS:\n    nb.step("markers", l=layer, out="cache/" + layer)'
    assert H.classify(loop) == "free"                                    # nothing known about LAYERS
    assert H.classify(loop, list_names={"LAYERS"}) == "step"
    rows = _rows(tmp_path, [DECL, 'LAYERS = ["a", "b"]', loop])
    assert [r["kind"] for r in rows] == ["declaration", "constants", "step"]
    rows = _rows(tmp_path, [DECL, 'LAYERS = ["a", "b"]', "LAYERS = sorted(LAYERS)", loop], "b.ipynb")
    assert [r["kind"] for r in rows] == ["declaration", "constants", "free", "free"]


@pytest.mark.parametrize("source", [
    'for a in ["x"]:\n    nb.step("info", a)\nfor b in ["y"]:\n    nb.step("info", b)',      # two loops
    'for a in ["x"]:\n    for b in ["y"]:\n        nb.step("info", a, b)',                # a loop in a loop
    'for a in range(3):\n    nb.step("info", str(a))',                                    # not a written-out list
    'for a in ["x"]:\n    nb.step("info", a)\nelse:\n    x = 1',
    'for a in ["x"]:\n    print(a)',
])
def test_other_loops_are_free(source):
    assert H.classify(source) == "free"


@pytest.mark.parametrize("source", [
    'from cartoagent import viewer\ndesc = viewer.describe("kidney-sc", roi=["../../common/01-regions/results/g.geojson"],'
    ' pad=25, layers=("dapi", "cells"))\nnb.draw(desc, out="cache/fig1a")',
    'desc = viewer.load("fig1a.view.json")',
    'viewer.show_map(desc)',
    'viewer.show_map(desc, height=600)',
    'import cartoagent.viewer as cv\nd = cv.describe("kidney-sc", bbox=[0, 0, 100, 100])\ncv.show_map(d)',
    'import cartoagent.viewer\nd = cartoagent.viewer.describe("k")\ncartoagent.viewer.show_map(d)',
    'from cartoagent.viewer import describe, show_map as look\nd = describe("k", pad=5)\nlook(d)',
    'from cartoagent.viewer import load\nd = load("fig1a.view.json")',
])
def test_viewer_cells_are_step_cells(source):
    assert H.classify(source) == "step"


def test_viewer_names_carry_across_cells(tmp_path):
    rows = _rows(tmp_path, [DECL, "from cartoagent import viewer as V", 'd = V.describe("kidney-sc")',
                            "V.show_map(d)", 'other.show_map(d)'])
    assert [r["kind"] for r in rows] == ["declaration", "step", "step", "step", "free"]
    rows = _rows(tmp_path, [DECL, "from cartoagent.viewer import describe, show_map", 'd = describe("kidney-sc")',
                            "show_map(d)",
                            "import cartoagent.viewer", 'e = cartoagent.viewer.load("a.view.json")'], "b.ipynb")
    assert [r["kind"] for r in rows] == ["declaration", "step", "step", "step", "step", "step"]


@pytest.mark.parametrize("source", [
    'import pandas as pd',
    'from pathlib import Path',
    'def f():\n    return 1',
    'x = open("a").read()',
    '!ls results',
    '%matplotlib inline',
    'print("hello")',
    'desc = viewer.describe(pick_dataset())',                    # not constant arguments
    'viewer.show_map(viewer.describe("kidney-sc"))',
    'd = cartoagent.viewer.describe("k")',                       # the module was not imported under that name
    'd = describe("k")',                                     # describe was not imported from the viewer
    'from cartoagent.viewer import describe\nd = show_map(describe)',
    'other.step("info")',                                    # not the helper object
    'x = nb.step("info").payload',
    'nb.root',
    'x = [i for i in range(3)]',
    'nb.step("info"',                                        # not valid Python
])
def test_free_cells(source):
    assert H.classify(source) == "free"


def test_helper_name_comes_from_the_declaration(tmp_path):
    decl = 'from cartoagent.nb import notebook\nbook = notebook(needs=[], makes=[])'
    assert H.declared_name(decl) == "book"
    assert H.declared_name('import cartoagent.nb as cn\nnb = cn.notebook(makes=["results/a"])') == "nb"
    assert H.declared_name("x = 1") is None and H.declared_name("!ls") is None
    rows = _rows(tmp_path, [decl, 'book.step("info")', 'nb.step("info")'])
    assert [r["kind"] for r in rows] == ["declaration", "step", "free"]
    # lines starting with % or ! in the declaration cell are passed over; in any other cell they make it free
    magic = '%load_ext autoreload\n!ls results\n' + decl
    assert H.declared_name(magic) == "book"
    assert H.declared_name("%load_ext autoreload\nbook = notebook(") is None      # not Python without them either
    rows = _rows(tmp_path, [magic, 'book.step("info")', '%time\nbook.step("info")'])
    assert [r["kind"] for r in rows] == ["declaration", "step", "free"]
    assert rows[1]["records"] is True


def test_code_cells_passes_over_cells_that_are_not_objects():
    """Called directly with a dict that is not a notebook, code_cells does not raise."""
    assert H.code_cells({"cells": ["x", 3, None, {"cell_type": "code", "source": "a = 1"}]}) == [(3, "a = 1")]
    assert H.code_cells({"cells": None}) == [] and H.code_cells({}) == []


def test_first_code_cell_is_the_declaration_and_empty_cells_are_skipped(tmp_path):
    rows = _rows(tmp_path, ["", ("md", "t"), "   \n", "import os", 'nb.step("info")'])
    assert [r["kind"] for r in rows] == ["empty", "text", "empty", "declaration", "step"]
    assert H.classify("") == "empty" and H.classify("x = 1", first=True) == "declaration"


# ------------------------------------------------------------------------------------------------ the helper

def test_write_nb_is_valid_nbformat(tmp_path):
    path = NB.write_nb(tmp_path / "x.ipynb", CELLS)
    nb = json.loads(path.read_text())
    assert (nb["nbformat"], nb["nbformat_minor"]) == (4, 5)
    assert [c["id"] for c in nb["cells"]] == [f"c{i}" for i in range(len(CELLS))]
    assert path.read_bytes() == NB.write_nb(tmp_path / "y.ipynb", CELLS).read_bytes()
    nbformat = pytest.importorskip("nbformat")
    nbformat.validate(nbformat.read(str(path), as_version=4))


def test_fixture_runbook_has_the_agreed_shape(tmp_path):
    fx = NB.fixture_runbook(tmp_path)
    assert (fx.root / "runbook.yaml").is_file()
    assert [fx.rel(p) for p in fx.notebooks] == ["common/01-tiles/notebooks/01-tiles.ipynb",
                                                 "common/02-loose/notebooks/02-loose.ipynb",
                                                 "items/01-panel/notebooks/01-panel.ipynb"]
    for unit in (fx.tiles, fx.loose, fx.panel):
        assert all((unit / sub).is_dir() for sub in NBK.UNIT_KEPT_FOLDERS)
        assert (unit / NBK.CACHE).is_symlink() and layout.cache_dir(unit, make=False).is_dir()
    assert [r["kind"] for r in H.cells(fx.tiles_nb)] == ["text", "declaration", "constants", "step", "step"]
    assert [r["kind"] for r in H.cells(fx.loose_nb)] == ["declaration", "step"]
    assert [r["kind"] for r in H.cells(fx.panel_nb)] == ["text", "declaration", "step", "step"]
    for path in (NB.TILE_A, NB.TILE_B, NB.TILE_TABLE, NB.LOOSE_TABLE, NB.PANEL_PNG, NB.PANEL_PDF):
        assert (fx.root / path).is_file(), path
    for nb_path in fx.notebooks:
        rf = NB.read_runfile(nb_path)
        assert NBK.runfile_problems(rf) == []
        assert rf["notebook"] == fx.rel(nb_path) and rf["clean"]["code_sha256"] == H.code_sha256(nb_path)
        rows = H.cells(nb_path)
        for step in rf["steps"]:
            assert step["clean"] is True and H.is_current(nb_path, step, rows)
            assert (fx.root / step["record"]).is_file()
            rec = json.loads((fx.root / step["record"]).read_text())
            assert rec["step"]["key"] == step["key"] and rec["outputs"] == [w["path"] for w in step["writes"]]
            for f in step["reads"] + step["writes"]:
                assert not f["path"].startswith("/") and NB.file_entry(fx.root, f["path"]) == f
    panel = NB.read_runfile(fx.panel_nb)["steps"][0]
    assert [f["path"] for f in panel["reads"]] == [NB.TILE_A, NB.TILE_B]
    assert [f["path"] for f in panel["writes"]] == [NB.PANEL_PNG, NB.PANEL_PDF]
    text = "".join(p.read_text() for p in fx.root.rglob("*.json")) + \
        "".join(p.read_text() for p in fx.root.rglob("*.ipynb"))
    assert str(tmp_path) not in text                                      # no machine path anywhere


def test_fixture_runbook_not_made(tmp_path):
    fx = NB.fixture_runbook(tmp_path, made=False, name="fresh")
    assert fx.root.name == "fresh"
    assert all(NB.read_runfile(p) is None for p in fx.notebooks)
    assert not any(list((u / "results").iterdir()) for u in (fx.tiles, fx.loose, fx.panel))


def test_write_runfile_options(tmp_path):
    fx = NB.fixture_runbook(tmp_path)
    rows = {r["index"]: r for r in H.cells(fx.tiles_nb)}
    ready = {"path": "/elsewhere/x.tsv", "sha256": "a" * 64, "size": 3}
    obj = NB.write_runfile(fx.tiles_nb, [
        {"cell": NB.TILES_STEP, "command": "python scripts/tiles.py", "writes": [NB.TILE_A], "needs": [ready]},
        {"cell": NB.TILES_STEP, "n": 1, "clean": True, "reads": [NB.TILE_TABLE],
         "datasets": [{"alias": "kidney-sc", "sha256": "b" * 64}]},
        {"cell_sha256": "c" * 64, "context_sha256": "d" * 64, "command": "cartoagent info"},     # a deleted cell
    ], clean=False, last_failure={"date": "2026-11-15T11:00:00", "code_sha256": H.code_sha256(fx.tiles_nb),
                                  "cell_index": 3, "cell_id": "c3", "kind": "step", "exit_code": 5,
                                  "message": "the tool failed", "choices": None})
    assert obj == NB.read_runfile(fx.tiles_nb) and NBK.runfile_problems(obj) == []
    assert obj["clean"] is None and obj["last_failure"]["kind"] == "step"
    a, b, c = obj["steps"]
    assert a["key"] == rows[NB.TILES_STEP]["cell_sha256"][:12] + ":0" and b["key"].endswith(":1")
    assert (a["clean"], b["clean"], c["clean"]) == (False, True, False)
    assert a["needs"] == [ready] and a["record"] is None and a["datasets"] == []
    assert not H.is_current(fx.tiles_nb, c)
    obj = NB.write_runfile(fx.tiles_nb, [], clean={"seconds": 62, "date": "2026-11-16T09:00:00"})
    assert obj["steps"] == [] and obj["clean"]["seconds"] == 62 and obj["clean"]["ok"] is True
    assert NBK.runfile_problems(obj) == []


def test_runfile_problems_finds_a_wrong_shape(tmp_path):
    fx = NB.fixture_runbook(tmp_path)
    good = NB.read_runfile(fx.panel_nb)
    assert NBK.runfile_problems([]) and NBK.runfile_problems({})

    def broken(change):
        obj = json.loads(json.dumps(good))
        change(obj)
        return NBK.runfile_problems(obj)

    assert broken(lambda o: o.update(format="x"))
    assert broken(lambda o: o.update(notebook="/abs/x.ipynb"))
    assert broken(lambda o: o.pop("last_failure"))
    assert broken(lambda o: o["steps"][0].update(key="zz:0"))
    assert broken(lambda o: o["steps"][0].update(key="0" * 12 + ":0"))         # not this cell's hash
    assert broken(lambda o: o["steps"][0].update(clean="yes"))
    assert broken(lambda o: o["steps"][0]["writes"][0].pop("sha256"))
    assert broken(lambda o: o["steps"][0].pop("needs"))
    assert broken(lambda o: o["steps"].append(dict(o["steps"][0])))            # the same key twice
    assert broken(lambda o: o["clean"].pop("code_sha256"))
    assert broken(lambda o: o.update(last_failure={"kind": "other"}))


def test_status_problems(tmp_path):
    nb = {"notebook": "common/01-tiles/notebooks/01-tiles.ipynb", "unit": "common/01-tiles", "kind": "common",
          "required": True, "exploration": False, "primary": "up-to-date", "categories": ["up-to-date"],
          "out_of_date": False, "run_clean": True, "why": [], "needs": [], "makes": ["results/tiles.tsv"],
          "needed_by": [], "free_cells": [], "last_clean": NB.CLEAN_DATE, "seconds": 1, "tool_changed": False}
    good = {"runbook": "toy", "clean": True, "notebooks": [nb],
            "results": [{"path": NB.TILE_TABLE, "made_by": nb["notebook"], "category": "up-to-date"}],
            "rules": [], "run_order": [nb["notebook"]], "out_of_date": [], "notes": []}
    assert NBK.status_problems(good) == []
    assert NBK.status_problems(dict(good, clean="no"))
    assert NBK.status_problems({k: v for k, v in good.items() if k != "run_order"})
    assert NBK.status_problems(dict(good, notebooks=[dict(nb, primary="edited")]))
    assert NBK.status_problems(dict(good, notebooks=[dict(nb, categories=["new"], primary="new")]))
    assert NBK.status_problems(dict(good, results=[{"path": "x", "made_by": None, "category": "odd"}]))
    assert NBK.status_problems(dict(good, rules=[{"rule": "unknown"}]))
    assert NBK.status_problems(dict(good, rules=[{"rule": "cycle"}])) == []


def test_fixture_scripts_run_and_give_the_fixture_files(tmp_path):
    """The saved scripts of the fixture really run, write a Record, and give the same bytes as the files
    fixture_runbook writes without running them."""
    fx = NB.fixture_runbook(tmp_path)
    for unit, script, opts, names in ((fx.tiles, "tiles.py", ["--seed", str(NB.SEED), "--size", str(NB.SIZE)],
                                       ["tiles.a.png", "tiles.b.png", "tiles.tsv"]),
                                      (fx.loose, "loose.py", ["--n", str(NB.ROWS)], ["loose.tsv"])):
        stem = names[0].split(".")[0]
        run = subprocess.run([sys.executable, f"scripts/{script}", *opts, "--out", f"cache/{stem}"], cwd=unit,
                             capture_output=True, text=True, timeout=120)
        assert run.returncode == 0, run.stderr
        for name in names:
            assert (unit / "cache" / name).read_bytes() == (unit / "results" / name).read_bytes(), name
        rec = json.loads((unit / "cache" / f"{stem}.provenance.json").read_text())
        assert rec["script"]["path"].endswith(f"scripts/{script}") and len(rec["outputs"]) == len(names)
    other = subprocess.run([sys.executable, "scripts/tiles.py", "--seed", "2", "--out", "cache/other"],
                           cwd=fx.tiles, capture_output=True, text=True, timeout=120)
    assert other.returncode == 0, other.stderr
    assert (fx.tiles / "cache" / "other.a.png").read_bytes() != (fx.tiles / "results" / "tiles.a.png").read_bytes()


def test_fixture_panel_command_runs(tmp_path, run_json, monkeypatch):
    """The item's step is a real command: `plot panel` on the two tiles writes the files the notebook declares."""
    fx = NB.fixture_runbook(tmp_path)
    monkeypatch.chdir(fx.panel)
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    args = list(NB.PANEL_ARGS)
    args[args.index("results/panel")] = "cache/rebuilt/panel"
    code, payload = run_json(*args)
    assert code == 0, payload
    assert (fx.panel / "cache" / "rebuilt" / "panel.panel.png").is_file()
    assert (fx.panel / "cache" / "rebuilt" / "panel.panel.pdf").is_file()
    assert (fx.panel / "cache" / "rebuilt" / "panel.panel.plot.provenance.json").is_file()


def test_viewer_package_and_message_example():
    """Importing the viewer and the notebook core loads no widget, kernel or notebook package (their own
    modules may load), and the map message example has the step A shape."""
    out = subprocess.run([sys.executable, "-c",
                          "import sys, cartoagent.viewer, cartoagent.notebook\n"
                          "bad = [m for m in sys.modules if m.split('.')[0] in ('anywidget', 'ipywidgets', "
                          "'nbclient', 'nbformat', 'ipykernel', 'IPython')]\n"
                          "print(','.join(sorted(bad)))"], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == ""
    from pathlib import Path
    msg = json.loads((Path(__file__).parent / "data" / "viewer" / "message.example.json").read_text())
    assert set(msg) == {"frame_lonlat", "bearing", "mirror", "aspect", "box", "um_per_px", "max_bounds",
                        "expansion", "background", "layers", "notes"}
    assert isinstance(msg["mirror"], bool) and len(msg["frame_lonlat"]) == 4
    # the static image's pixel size and µm per pixel, under the names cartoagent/viewer/js/src/index.js reads
    assert len(msg["box"]) == 2 and all(isinstance(v, int) and v > 0 for v in msg["box"])
    assert msg["um_per_px"] > 0 and msg["box"][0] / msg["box"][1] == pytest.approx(msg["aspect"], rel=1e-3)
    keys = {"id", "kind", "label", "visible", "opacity", "source", "role", "paint", "colors", "geojson",
            "min_show_zoom", "max_request_bytes"}
    assert {l["kind"] for l in msg["layers"]} == {"raster", "cells", "outline"}
    for layer in msg["layers"]:
        assert set(layer) == keys and layer["colors"] is None
        assert layer["source"] is None or set(layer["source"]) in ({"url"}, {"key"})
    assert "/Users" not in json.dumps(msg) and "/home" not in json.dumps(msg)
