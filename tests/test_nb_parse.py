"""Finding units and notebooks in a Runbook and reading a notebook without running it
(cartoagent/notebook/layout.py, parse.py). No kernel, no network."""
import json

import pytest

from cartoagent import errors
from cartoagent import notebook as NBK
from cartoagent.notebook import hashing, layout as L, parse as P
from helpers import notebooks as NB

DECL = '''from cartoagent.nb import notebook

nb = notebook(
    needs=[
        "dataset:kidney-sc",
        "../../common/01-regions/results/glom.glom_05.geojson",
        "../../common/03-tables/results/pb/*.tsv",
        "../../names/kidney-sc.t12-f48.tsv",
    ],
    makes=[
        "results/glom_05.panel.png",
        "results/glom_05.panel.pdf",
    ],
    embed_images=False,   # set True to store images inside this notebook file
)'''


def _decl(tmp_path, first, more=()):
    return P.declaration(NB.write_nb(tmp_path / "x.ipynb", [("md", "# Title"), "", first, *more]))


# ------------------------------------------------------------------------------------------------ the declaration

def test_declaration_read(tmp_path):
    d = _decl(tmp_path, DECL, ['nb.step("info", out="cache/x")'])
    assert d.ok and d.problem is None
    assert d.needs == ["dataset:kidney-sc", "../../common/01-regions/results/glom.glom_05.geojson",
                       "../../common/03-tables/results/pb/*.tsv", "../../names/kidney-sc.t12-f48.tsv"]
    assert d.makes == ["results/glom_05.panel.png", "results/glom_05.panel.pdf"]
    assert d.embed_images is False and d.name is None and d.var == "nb"
    assert d.index == 2                                   # the Markdown cell and the empty cell are passed over
    assert d.datasets == ["kidney-sc"]
    assert d.files == d.needs[1:]
    assert P.entry_problems(d) == []


def test_declaration_other_forms(tmp_path):
    d = _decl(tmp_path, 'import cartoagent.nb as cnb\nbook = cnb.notebook(makes=("results/a.tsv",), '
                        'embed_images=True, name="x.ipynb")')
    assert d.ok and d.var == "book" and d.needs == [] and d.makes == ["results/a.tsv"]
    assert d.embed_images is True and d.name == "x.ipynb"
    d = _decl(tmp_path, 'nb = notebook(["a.tsv", "a.tsv"], ["results/b.tsv"])')      # by position; twice = once
    assert d.ok and d.needs == ["a.tsv"] and d.makes == ["results/b.tsv"]


def test_declaration_takes_a_path_or_a_dict(tmp_path):
    path = NB.write_nb(tmp_path / "x.ipynb", [DECL])
    assert P.declaration(path).makes == P.declaration(P.read(path)).makes == P.declaration(str(path)).makes


@pytest.mark.parametrize("first, word", [
    ('import pandas as pd\nt = pd.read_csv("a.tsv")', "no needs / makes list"),
    ('FILES = ["results/a.png"]\nnb = notebook(needs=[], makes=FILES)', "makes list"),
    ('nb = notebook(needs=["a.tsv", 3], makes=[])', "not plain text"),
    ('nb = notebook(needs="a.tsv", makes=[])', "needs in the first code cell is not a list"),
    ('nb = notebook(needs=[f"{X}.tsv"], makes=[])', "needs list"),
    ('nb = notebook(needs=[""], makes=[])', "empty entry"),
    ('nb = notebook(**settings)', "**"),
    ('nb = notebook(needs=[], makes=[], embed_images="yes")', "embed_images"),
    ('nb = notebook(needs=[], makes=[]\n', "not plain Python"),
    ('notebook(needs=["a.tsv"], makes=[])', "assigned to one name"),
    ('nb, x = notebook(needs=[], makes=[]), 1', "assigned to one name"),
    ('def f():\n    return notebook(needs=["a.tsv"], makes=[])', "no needs / makes list"),
    ('if True:\n    nb = notebook(needs=["a.tsv"], makes=[])', "no needs / makes list"),
    ('nb = notebook(needs=[], makes=[])\nnb2 = notebook(needs=[], makes=[])', "more than once"),
])
def test_unreadable_list_reported(tmp_path, first, word):
    d = _decl(tmp_path, first)
    assert not d.ok and word in d.problem
    assert "\n" not in d.problem
    assert d.needs == [] and d.makes == []


def test_first_cell_with_percent_lines_may_name_the_helper_freely(tmp_path):
    first = '%load_ext autoreload\n!ls results\nbook = notebook(needs=["a.tsv"], makes=["results/b.png"])'
    d = _decl(tmp_path, first)
    assert d.ok and d.var == "book" == hashing.declared_name(first)
    assert d.needs == ["a.tsv"] and d.makes == ["results/b.png"]


def test_unusable_declaration_has_no_helper_name(tmp_path):
    for first in ('notebook(needs=[], makes=[])', 'def f():\n    return notebook(needs=[], makes=[])'):
        d = _decl(tmp_path, first)
        assert not d.ok and d.var is None and hashing.declared_name(first) is None


@pytest.mark.parametrize("first", [
    '%matplotlib inline\nnb = notebook(needs=["a.tsv"], makes=[])',
    'nb = notebook(needs=["a.tsv"], makes=[])\n%load_ext autoreload\n!ls results',
    'nb = notebook(needs=["a.tsv"], makes=[])\nprint(jupyter.notebook())',
    'nb = notebook(needs=["a.tsv"], makes=[])\ndef f():\n    return other.notebook()',
])
def test_other_lines_of_the_first_cell_are_not_read(tmp_path, first):
    d = _decl(tmp_path, first)
    assert d.ok and d.var == "nb" and d.needs == ["a.tsv"]


def test_only_the_first_code_cell_is_read(tmp_path):
    d = _decl(tmp_path, "X = 1", [DECL])
    assert not d.ok and "no needs / makes list" in d.problem


def test_no_code_cell_and_broken_file(tmp_path):
    d = P.declaration(NB.write_nb(tmp_path / "t.ipynb", [("md", "only text"), ""]))
    assert not d.ok and "no code cell" in d.problem
    bad = tmp_path / "bad.ipynb"
    bad.write_text("{not json")
    d = P.declaration(bad)
    assert not d.ok and "not a notebook file" in d.problem
    with pytest.raises(ValueError, match="not a notebook file"):
        P.read(bad)
    bad.write_text(json.dumps({"nbformat": 4}))
    assert "no list of cells" in P.declaration(bad).problem
    assert "cannot be read" in P.declaration(tmp_path / "missing.ipynb").problem
    for cells, word in ((["x"], "a cell is not an object"), (None, "no list of cells"),
                        ([{"cell_type": "code", "source": 3}], "source of a cell is not text")):
        bad.write_text(json.dumps({"cells": cells}))
        for given in (bad, {"cells": cells}):                   # from a file and as a dict: reported, not raised
            d = P.declaration(given)
            assert not d.ok and word in d.problem and "\n" not in d.problem


def test_nothing_is_run(tmp_path):
    marker = tmp_path / "ran"
    d = _decl(tmp_path, f'open({str(marker)!r}, "w").write("x")\nnb = notebook(needs=[], makes=["results/a"])')
    assert d.ok and d.makes == ["results/a"]
    assert not marker.exists()


def test_entry_problems(tmp_path):
    d = _decl(tmp_path, 'nb = notebook(needs=["/data/a.tsv", "dataset:", "../../common/01/results/**/a.tsv", '
                        '"..\\\\x.tsv"], makes=["cache/a.png", "results/../../b.png", "dataset:x", "results/"])')
    assert d.ok
    lines = P.entry_problems(d)
    assert len(lines) == 8
    assert any("absolute path" in ln for ln in lines) and any("no Alias" in ln for ln in lines)
    assert any("**" in ln for ln in lines) and any("backslash" in ln for ln in lines)
    assert sum("not a file under results/" in ln for ln in lines) == 3
    assert any("is a Dataset" in ln for ln in lines)


def test_cells_code_hash_and_free_cells(tmp_path):
    cells = [DECL, "PAD = 25", 'nb.step("info", out="cache/x")', ("md", "a note"),
             '\n# tidy the table\nimport pandas as pd\nt = pd.read_csv("results/a.tsv")', "!ls results"]
    path = NB.write_nb(tmp_path / "x.ipynb", cells)
    assert [r["kind"] for r in P.cells(path)] == ["declaration", "constants", "step", "text", "free", "free"]
    assert P.free_cells(path) == [{"index": 4, "id": "c4", "first_line": "# tidy the table"},
                                  {"index": 5, "id": "c5", "first_line": "!ls results"}]
    assert P.code_sha256(path) == hashing.code_sha256(path)
    assert P.classify("x = 1") == "constants"
    edited = NB.write_nb(tmp_path / "y.ipynb", cells[:3] + [("md", "another note")] + cells[4:])
    assert P.code_sha256(edited) == P.code_sha256(path)             # a text-cell edit keeps the hash
    assert P.free_cells(NB.write_nb(tmp_path / "z.ipynb", cells[:3])) == []


# ------------------------------------------------------------------------------------------------ wildcards

def test_wildcards_inside_one_path_part():
    assert L.matches("common/03-tables/results/pb/*.tsv", "common/03-tables/results/pb/a.tsv")
    assert L.matches("results/tiles.?.png", "results/tiles.a.png")
    assert not L.matches("results/tiles.?.png", "results/tiles.ab.png")
    assert not L.matches("results/*.tsv", "results/pb/a.tsv")              # a star never crosses a /
    assert not L.matches("results/*", "results")
    assert L.matches("results/*", "results/.hidden")
    assert not L.matches("results/[ab].tsv", "results/a.tsv")              # only * and ? are special
    assert L.matches("results/[ab].tsv", "results/[ab].tsv")
    assert not L.matches("results/a.tsv", "results/*.tsv")                 # the path is taken as written
    assert L.matches("./results//a*.tsv", "results/ab.tsv")


@pytest.mark.parametrize("a, b, same", [
    ("results/a.tsv", "results/a.tsv", True),
    ("results/a.tsv", "results/b.tsv", False),
    ("results/*.tsv", "results/a.tsv", True),
    ("results/a.tsv", "results/*.tsv", True),
    ("results/*.tsv", "results/*.png", False),
    ("results/a*", "results/*b", True),                  # 'ab'; neither pattern fits the other as a name
    ("results/a*.tsv", "results/b*.tsv", False),
    ("results/pb/*.tsv", "results/pb/k12.*", True),
    ("results/pb/*.tsv", "results/de/*.tsv", False),     # not the same folder
    ("results/*/a.tsv", "results/pb/*.tsv", True),
    ("results/*.tsv", "results/pb/*.tsv", False),        # not the same number of path parts
    ("results/tile.?.png", "results/tile.??.png", False),
    ("results/t?le.png", "results/ti?e.png", True),
    ("results/*a*b*", "results/b?a", False),
    ("results/*a*b*", "results/?ab", True),
    ("results/*", "results/*", True),
    ("dataset:kidney", "dataset:kidney", True),
    ("dataset:*", "dataset:kidney", False),              # a Dataset entry is not a path pattern
])
def test_pattern_overlap(a, b, same):
    assert L.patterns_overlap(a, b) is same
    assert L.patterns_overlap(b, a) is same


def test_pattern_overlap_needs_no_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)                           # an empty folder: nothing either pattern names exists
    made = L.to_runbook("common/03-tables", "results/pb/*.tsv")
    needed = L.to_runbook("items/01-panel", "../../common/03-tables/results/pb/k1?.tsv")
    assert (made, needed) == ("common/03-tables/results/pb/*.tsv", "common/03-tables/results/pb/k1?.tsv")
    assert L.patterns_overlap(made, needed) and L.covers(made, needed)
    assert list(tmp_path.iterdir()) == []


def test_covers():
    assert L.covers("common/01-tiles/results/tiles.a.png", "common/01-tiles/results/tiles.a.png")
    assert L.covers("common/01-tiles/results/tiles.*.png", "common/01-tiles/results/tiles.a.png")
    assert L.covers("common/01-tiles/results/tiles.a.png", "common/01-tiles/results/*.png")
    assert not L.covers("common/01-tiles/results/tiles.a.png", "common/01-tiles/results/tiles.b.png")
    assert not L.covers("common/01-tiles/results/*.png", "common/02-loose/results/*.png")
    assert not L.covers("dataset:kidney", "dataset:kidney")


def test_to_runbook():
    assert L.to_runbook("items/01-panel", "results/panel.png") == "items/01-panel/results/panel.png"
    assert L.to_runbook("items/01-panel/", "../../names/k.tsv") == "names/k.tsv"
    assert L.to_runbook("summary", "../common/01-tiles/results/*.png") == "common/01-tiles/results/*.png"
    assert L.to_runbook("items/01-panel", "dataset:kidney-sc") == "dataset:kidney-sc"
    assert L.to_runbook("items/01-panel", "/data/a.tsv") == "/data/a.tsv"
    assert L.to_runbook("common/01-tiles", "../../../other/a.tsv") == "../other/a.tsv"


# ------------------------------------------------------------------------------------------------ the layout

def test_units_and_notebooks(tmp_path):
    fx = NB.fixture_runbook(tmp_path, made=False)
    assert L.is_notebook_layout(fx.root)
    assert [(u.kind, u.name, u.rel) for u in L.units(fx.root)] == [
        ("common", "01-tiles", "common/01-tiles"), ("common", "02-loose", "common/02-loose"),
        ("items", "01-panel", "items/01-panel")]
    assert L.units(fx.root)[0].path == fx.tiles
    assert L.notebooks(fx.root) == [fx.tiles_nb, fx.loose_nb, fx.panel_nb]

    NB.write_nb(fx.root / "summary" / "notebooks" / "summary.ipynb", ["nb = notebook(needs=[], makes=[])"])
    extra = NB.write_nb(fx.tiles / "notebooks" / "00-first.ipynb", ["nb = notebook(needs=[], makes=[])"])
    (fx.tiles / "notebooks" / ".ipynb_checkpoints").mkdir()
    NB.write_nb(fx.tiles / "notebooks" / ".ipynb_checkpoints" / "01-tiles-checkpoint.ipynb", ["x = 1"])
    (fx.tiles / "notebooks" / "01-tiles.run.json").write_text("{}")
    (fx.root / "items" / "02-old").mkdir()                      # an Item folder of the old layout: no notebooks/
    (fx.root / "items" / "02-old" / "item.json").write_text("{}")
    assert [u.rel for u in L.units(fx.root)] == ["common/01-tiles", "common/02-loose", "items/01-panel", "summary"]
    assert [fx.rel(p) for p in L.notebooks(fx.root)] == [
        "common/01-tiles/notebooks/00-first.ipynb", "common/01-tiles/notebooks/01-tiles.ipynb",
        "common/02-loose/notebooks/02-loose.ipynb", "items/01-panel/notebooks/01-panel.ipynb",
        "summary/notebooks/summary.ipynb"]
    assert L.unit_notebooks(fx.tiles) == [extra, fx.tiles_nb]


def test_unit_of_runbook_of_run_file(tmp_path):
    fx = NB.fixture_runbook(tmp_path, made=False)
    u = L.unit_of(fx.panel_nb)
    assert (u.kind, u.name, u.rel, u.path) == ("items", "01-panel", "items/01-panel", fx.panel)
    assert L.unit_root(u) == fx.root
    s = L.unit_of(fx.root / "summary" / "notebooks" / "summary.ipynb")          # the file need not exist
    assert (s.kind, s.rel) == ("summary", "summary") and L.unit_root(s) == fx.root
    assert L.unit_of(fx.root / "common" / "summary" / "notebooks" / "a.ipynb").rel == "common/summary"
    for wrong in (fx.root / "notes.ipynb", fx.tiles / "scripts" / "a.ipynb", fx.tiles / "notebooks" / "a.py",
                  fx.root / "elsewhere" / "01-x" / "notebooks" / "a.ipynb"):
        with pytest.raises(errors.UserFixableError, match="not a notebook of a Runbook"):
            L.unit_of(wrong)

    assert L.runbook_of(fx.panel_nb) == fx.root == L.runbook_of(fx.root)
    assert L.runbook_of(tmp_path) is None
    assert L.run_file(fx.panel_nb) == fx.panel / "notebooks" / "01-panel.run.json"
    assert L.run_file(fx.panel_nb, partial=True).name == "01-panel.run.json.partial"
    assert L.run_file(fx.panel_nb).name == fx.panel_nb.stem + NBK.RUN_SUFFIX
    assert L.rel_to_root(fx.root, fx.panel_nb) == "items/01-panel/notebooks/01-panel.ipynb"
    assert L.rel_to_root(fx.root, tmp_path / "out.tsv") == (tmp_path / "out.tsv").resolve().as_posix()


def test_resolve(tmp_path):
    fx = NB.fixture_runbook(tmp_path, made=False)
    for text in (str(fx.tiles_nb), "common/01-tiles/notebooks/01-tiles.ipynb", "common/01-tiles",
                 "common/01-tiles/", "01-tiles", "01-tiles.ipynb"):
        assert L.resolve(fx.root, text) == fx.tiles_nb, text
    assert L.resolve(fx.root, "02-loose") == fx.loose_nb
    with pytest.raises(errors.AmbiguousError) as e:              # a unit named like this, and a notebook too
        NB.write_nb(fx.tiles / "notebooks" / "01-panel.ipynb", ["nb = notebook(needs=[], makes=[])"])
        L.resolve(fx.root, "01-panel.ipynb")
    assert e.value.choices == ["common/01-tiles/notebooks/01-panel.ipynb", "items/01-panel/notebooks/01-panel.ipynb"]
    assert L.resolve(fx.root, "items/01-panel") == fx.panel_nb
    with pytest.raises(errors.AmbiguousError) as e:              # a group with two notebooks
        L.resolve(fx.root, "common/01-tiles")
    assert len(e.value.choices) == 2
    with pytest.raises(errors.UserFixableError, match="no notebook '09-none'"):
        L.resolve(fx.root, "09-none")
    stray = NB.write_nb(tmp_path / "stray.ipynb", ["x = 1"])
    with pytest.raises(errors.UserFixableError):
        L.resolve(fx.root, str(stray))


def test_runbook_reached_through_a_link(tmp_path):
    fx = NB.fixture_runbook(tmp_path / "real", made=False)
    link = tmp_path / "link"
    link.symlink_to(tmp_path / "real", target_is_directory=True)
    root = link / fx.root.relative_to(tmp_path / "real")
    assert root != fx.root and root.resolve() == fx.root
    by_path = L.resolve(root, "common/01-tiles/notebooks/01-tiles.ipynb")
    assert by_path == L.resolve(root, "01-tiles") == L.resolve(root, str(root / "common/01-tiles/notebooks/01-tiles.ipynb"))
    assert by_path == fx.tiles_nb and by_path in L.notebooks(root)
    assert L.unit_of(by_path) == L.units(root)[0] == L.unit_of(root / "common/01-tiles/notebooks/01-tiles.ipynb")
    assert L.units(root) == L.units(fx.root) and L.notebooks(root) == L.notebooks(fx.root)
    assert L.unit_notebooks(root / "common" / "01-tiles") == [fx.tiles_nb]
    _sized(root / "common" / "01-tiles" / "results" / "big.bin", NBK.LARGE_FILE_BYTES + 1)
    assert L.left_out_groups(root)[0]["largest"]["path"] == "common/01-tiles/results/big.bin"


def test_next_number(tmp_path):
    fx = NB.fixture_runbook(tmp_path, made=False)
    assert L.next_number(fx.root, "common") == 3 and L.next_number(fx.root, "items") == 2
    (fx.root / "common" / "07-fits").mkdir()
    (fx.root / "common" / "scratch").mkdir()                     # a group may go without a number
    (fx.root / "common" / "2026-notes").mkdir()                  # four digits are not a unit number
    assert L.next_number(fx.root, "common") == 8                 # never the gap below the highest
    assert L.next_number(tmp_path / "nothing", "items") == 1
    with pytest.raises(ValueError):
        L.next_number(fx.root, "summary")


def test_old_layout_folder_detected(tmp_path):
    old = tmp_path / "old"
    for sub in ("results", "scripts", "summary", "prompts", "items/01-panel/inputs", "items/01-panel/rebuilt"):
        (old / sub).mkdir(parents=True)
    (old / "runbook.yaml").write_text("name: old\n")
    (old / "run.sh").write_text("#!/usr/bin/env bash\n")
    (old / "summary" / "index.html").write_text("<html></html>")
    (old / "items" / "01-panel" / "item.json").write_text('{"format_version": 1}')
    assert not L.is_notebook_layout(old)
    assert L.units(old) == [] and L.notebooks(old) == [] and L.left_out_groups(old) == []
    assert not L.is_notebook_layout(tmp_path / "missing")

    (old / "items" / "02-new" / "notebooks").mkdir(parents=True)          # one item with notebooks/ is enough
    assert L.is_notebook_layout(old)
    assert [u.rel for u in L.units(old)] == ["items/02-new"]

    other = tmp_path / "other"
    (other / "common").mkdir(parents=True)                                # or common/ alone
    assert L.is_notebook_layout(other)
    (tmp_path / "file-common").mkdir()
    (tmp_path / "file-common" / "common").write_text("a file, not a folder")
    assert not L.is_notebook_layout(tmp_path / "file-common")


# ------------------------------------------------------------------------------------------------ large groups

def _sized(path, size):
    """A file of this size that takes no room on disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.truncate(size)


def test_group_over_the_size_rule_is_left_out(tmp_path):
    fx = NB.fixture_runbook(tmp_path, made=True)
    assert L.left_out_groups(fx.root) == []

    _sized(fx.tiles / "results" / "fits" / "big.bin", NBK.LARGE_FILE_BYTES + 1)         # one file over 10 MB
    for i in range(6):                                                                  # 54 MB in files of 9 MB
        _sized(fx.loose / "results" / f"part{i}.bin", 9 * 1024 ** 2)
    _sized(fx.panel / "results" / "huge.bin", 3 * NBK.LARGE_FILE_BYTES)                 # an item is never left out
    _sized(fx.tiles / "cache" / "huge.bin", 3 * NBK.LARGE_FILE_BYTES)                   # cache/ is not counted
    out = L.left_out_groups(fx.root)
    assert [g["unit"] for g in out] == ["common/01-tiles", "common/02-loose"]
    tiles, loose = out
    assert tiles["reason"] == "large-file" and tiles["results"] == "common/01-tiles/results/"
    assert tiles["largest"] == {"path": "common/01-tiles/results/fits/big.bin", "bytes": NBK.LARGE_FILE_BYTES + 1}
    assert tiles["bytes"] == sum(p.stat().st_size for p in (fx.tiles / "results").rglob("*") if p.is_file())
    assert tiles["files"] == 5                              # three results, their Record, the big file
    assert loose["reason"] == "large-total" and loose["bytes"] > NBK.LARGE_GROUP_BYTES
    assert loose["largest"]["bytes"] == 9 * 1024 ** 2
    assert L.left_out_line(loose) == "left out (large): common/02-loose/results/ 54 MB"
    assert json.loads(json.dumps(out)) == out

    exact = tmp_path / "exact"                              # exactly at a limit is not over it
    (exact / "runbook.yaml").parent.mkdir()
    (exact / "runbook.yaml").write_text("name: exact\n")
    _sized(exact / "common" / "01-a" / "results" / "a.bin", NBK.LARGE_FILE_BYTES)
    assert L.left_out_groups(exact) == []
    assert [g["reason"] for g in L.left_out_groups(exact, large_file=10)] == ["large-file"]
    assert [g["reason"] for g in L.left_out_groups(exact, large_group=10)] == ["large-total"]
    assert L.left_out_line(L.left_out_groups(exact, large_file=10)[0]) == "left out (large): common/01-a/results/ 10 MB"


@pytest.mark.parametrize("listed", ["common/01-tiles", "common/01-tiles/results/", "common/*/results",
                                    "common/01-tiles/results/*"])
def test_tracked_key_keeps_a_large_group(tmp_path, listed):
    fx = NB.fixture_runbook(tmp_path, made=False)
    _sized(fx.tiles / "results" / "big.bin", NBK.LARGE_FILE_BYTES + 1)
    _sized(fx.loose / "results" / "big.bin", NBK.LARGE_FILE_BYTES + 1)
    meta = fx.root / "runbook.yaml"
    meta.write_text(meta.read_text() + f"tracked:\n  - {json.dumps(listed)}\n")
    left = [g["unit"] for g in L.left_out_groups(fx.root)]
    assert "common/01-tiles" not in left
    assert ("common/02-loose" in left) is (listed != "common/*/results")
    assert L.tracked_names_group([listed.strip("/")], "common/01-tiles")


def test_tracked_pattern_for_single_files_does_not_keep_a_group():
    for single in ("common/01-tiles/results/*.tsv", "common/01-tiles/results/big.bin", "common/01-tiles/notebooks"):
        assert not L.tracked_names_group([single], "common/01-tiles")
    assert L.tracked_names_group(["common/01-tiles/results/**"], "common/01-tiles")
