"""The one cache directory of a Runbook (ADR 0021): notebook.layout.cache_dir and the functions beside it."""

import json
import os
from pathlib import Path

import pytest

from cartoagent import errors
from cartoagent import notebook as NBK
from cartoagent.notebook import layout as L


def _runbook(tmp_path, units=("common/01-tiles", "items/01-panel", "summary")):
    root = tmp_path / "rb"
    root.mkdir()
    (root / "runbook.yaml").write_text("name: rb\n", encoding="utf-8")
    for rel in units:
        for sub in NBK.UNIT_KEPT_FOLDERS:
            (root / rel / sub).mkdir(parents=True)
    return root.resolve()


def _run_file(root, notebook_rel, writes):
    nb = root / notebook_rel
    nb.write_text("{}", encoding="utf-8")
    obj = {"format": NBK.RUN_FORMAT, "format_version": NBK.RUN_FORMAT_VERSION, "notebook": notebook_rel,
           "steps": [{"writes": [{"path": w, "sha256": "0" * 64, "size": 1} for w in writes]}],
           "clean": None, "last_failure": None}
    L.run_file(nb).write_text(json.dumps(obj), encoding="utf-8")
    return nb


def test_constants():
    assert NBK.CACHE not in NBK.UNIT_KEPT_FOLDERS
    assert NBK.UNIT_KEPT_FOLDERS == ("notebooks", "scripts", "results")
    assert not hasattr(NBK, "UNIT_FOLDERS")                 # the old list with cache in it is gone (ADR 0021)


@pytest.mark.parametrize("rel, text", [("items/01-panel", "../../cache/items/01-panel"),
                                       ("common/01-tiles", "../../cache/common/01-tiles"),
                                       ("summary", "../cache/summary")])
def test_cache_dir_makes_folder_and_relative_link(tmp_path, rel, text):
    root = _runbook(tmp_path)
    unit = next(u for u in L.units(root) if u.rel == rel)
    got = L.cache_dir(unit)
    assert got == root / "cache" / rel and got.is_dir() and not got.is_symlink()
    link = root / rel / "cache"
    assert link.is_symlink() and os.readlink(link) == text
    assert link.resolve() == got.resolve()
    (link / "maps").mkdir()                                  # what a cell does with 'cache/maps/a.png'
    (link / "maps" / "a.png").write_bytes(b"x")
    assert (got / "maps" / "a.png").is_file()
    assert L.cache_dir(root / rel) == got                    # a folder in place of a Unit; a second call is quiet
    assert os.readlink(link) == text
    assert L.old_cache_units(root) == [] and not L.is_old_cache_layout(root)


def test_cache_dir_without_make_changes_nothing(tmp_path):
    root = _runbook(tmp_path)
    assert L.cache_dir(root / "items/01-panel", make=False) == root / "cache/items/01-panel"
    assert not (root / "cache").exists() and not (root / "items/01-panel/cache").is_symlink()
    assert L.cache_root(root) == root / "cache"
    assert L.unit_cache_link(root / "summary") == root / "summary/cache"


def test_cache_dir_repairs_a_link(tmp_path):
    root = _runbook(tmp_path)
    unit = root / "items/01-panel"
    link = unit / "cache"
    os.symlink("../../cache/items/gone", link)               # leads nowhere (a fresh clone, a renamed item)
    assert not link.exists()
    got = L.cache_dir(unit)
    assert os.readlink(link) == "../../cache/items/01-panel" and link.resolve() == got.resolve()

    other = tmp_path / "elsewhere"
    other.mkdir()
    (other / "keep.txt").write_text("k", encoding="utf-8")
    link.unlink()
    os.symlink(other, link)                                  # leads to another place
    L.cache_dir(unit)
    assert os.readlink(link) == "../../cache/items/01-panel"
    assert (other / "keep.txt").is_file()                    # what it led to is not touched

    link.unlink()                                            # the folder is there, the link is not
    L.cache_dir(unit)
    assert link.is_symlink()


def test_cache_dir_works_after_the_runbook_is_moved(tmp_path):
    root = _runbook(tmp_path)
    L.cache_dir(root / "items/01-panel")
    (root / "cache/items/01-panel/a.txt").write_text("a", encoding="utf-8")
    moved = tmp_path / "moved"
    root.rename(moved)
    assert (moved / "items/01-panel/cache/a.txt").is_file()


def test_empty_real_folder_becomes_the_link(tmp_path):
    root = _runbook(tmp_path)
    unit = root / "items/01-panel"
    (unit / "cache").mkdir()
    assert L.old_cache_units(root) == []
    assert L.cache_dir(unit, make=False) == root / "cache/items/01-panel"
    assert (unit / "cache").is_dir() and not (unit / "cache").is_symlink()     # make=False changed nothing
    assert L.cache_dir(unit) == root / "cache/items/01-panel"
    assert (unit / "cache").is_symlink()


def test_old_layout_is_left_alone_and_reported(tmp_path):
    root = _runbook(tmp_path)
    unit = root / "items/01-panel"
    (unit / "cache" / "maps").mkdir(parents=True)
    (unit / "cache" / "maps" / "a.png").write_bytes(b"x")
    assert L.cache_dir(unit) == unit / "cache"               # where the cells of this unit read and write
    assert L.cache_dir(unit, make=False) == unit / "cache"
    assert not (unit / "cache").is_symlink() and (unit / "cache/maps/a.png").is_file()
    assert not (root / "cache").exists()
    assert L.old_cache_units(root) == ["items/01-panel"] and L.is_old_cache_layout(root)
    assert L.runbook_rel(root, unit / "cache/maps/a.png") == "items/01-panel/cache/maps/a.png"
    L.cache_dir(root / "common/01-tiles")                    # another unit is not held back
    assert (root / "common/01-tiles/cache").is_symlink()
    assert L.old_cache_units(root) == ["items/01-panel"]


def test_a_file_in_place_of_the_link_is_an_error(tmp_path):
    root = _runbook(tmp_path)
    (root / "summary/cache").write_text("x", encoding="utf-8")
    with pytest.raises(errors.UserFixableError, match="Move or delete"):
        L.cache_dir(root / "summary")


def test_cache_folder_that_cannot_be_made(tmp_path):
    root = _runbook(tmp_path)
    os.symlink(tmp_path / "no-such-disk" / "cache", root / "cache")      # <runbook>/cache leads to a missing disk
    with pytest.raises(errors.UserFixableError, match="could not be made"):
        L.cache_dir(root / "summary")


def test_not_a_unit_folder(tmp_path):
    root = _runbook(tmp_path)
    with pytest.raises(ValueError):
        L.cache_dir(root / "names")


@pytest.mark.parametrize("rel, want", [
    ("items/01-panel/cache/maps/a.png", "cache/items/01-panel/maps/a.png"),
    ("common/01-tiles/cache/logs/x.log", "cache/common/01-tiles/logs/x.log"),
    ("summary/cache/embedded/a.png", "cache/summary/embedded/a.png"),
    ("items/01-panel/cache", "cache/items/01-panel"),
    ("cache/items/01-panel/maps/a.png", "cache/items/01-panel/maps/a.png"),
    ("items/01-panel/results/a.png", "items/01-panel/results/a.png"),
    ("items/01-panel/results/cache/a.png", "items/01-panel/results/cache/a.png"),
    ("items/01-panel/notebooks/../cache/a.png", "cache/items/01-panel/a.png"),
    ("/abs/items/x/cache/a.png", "/abs/items/x/cache/a.png"),
    ("dataset:Kidney", "dataset:Kidney"),
])
def test_cache_spelling(rel, want):
    assert L.cache_spelling(rel) == want


def test_is_cache_path():
    assert L.is_cache_path("cache/items/x/a.png") and L.is_cache_path("items/x/cache/a.png")
    assert L.is_cache_path("summary/cache/summary.collected.json")
    assert not L.is_cache_path("items/x/results/a.png") and not L.is_cache_path("common/01-cache/results/a")


def test_runbook_rel_has_one_spelling(tmp_path):
    root = _runbook(tmp_path)
    unit = root / "items/01-panel"
    real = L.cache_dir(unit)
    want = "cache/items/01-panel/maps/a.png"
    assert L.runbook_rel(root, unit / "cache/maps/a.png") == want            # through the link, file not there
    assert L.runbook_rel(root, real / "maps/a.png") == want                  # the real place
    assert L.runbook_rel(root, "items/01-panel/cache/maps/a.png") == want    # text relative to the Runbook
    assert L.runbook_rel(root, unit / "notebooks/../cache/maps/a.png") == want
    (real / "maps").mkdir()
    (real / "maps/a.png").write_bytes(b"x")
    assert L.runbook_rel(root, unit / "cache/maps/a.png") == want            # and when the file is there
    assert L.runbook_rel(root, unit / "results/a.png") == "items/01-panel/results/a.png"
    assert L.runbook_rel(root, root / "summary/cache/x.json") == "cache/summary/x.json"   # no link made yet
    outside = tmp_path / "out.txt"
    assert L.runbook_rel(root, outside) == outside.resolve().as_posix()


def test_runbook_rel_when_the_runbook_or_its_cache_is_reached_through_a_link(tmp_path):
    root = _runbook(tmp_path)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    os.symlink(scratch, root / "cache")                      # the whole cache on another disk
    unit = root / "items/01-panel"
    real = L.cache_dir(unit)
    assert real == root / "cache/items/01-panel" and (scratch / "items/01-panel").is_dir()
    want = "cache/items/01-panel/a.png"
    assert L.runbook_rel(root, unit / "cache/a.png") == want
    assert L.runbook_rel(root, (unit / "cache/a.png").resolve()) == want
    assert L.runbook_rel(root, scratch.resolve() / "items/01-panel/a.png") == want
    alias = tmp_path / "alias"
    os.symlink(root, alias)                                  # the Runbook named through a link
    assert L.runbook_rel(alias, alias / "items/01-panel/cache/a.png") == want
    assert L.cache_dir(alias / "items/01-panel") == real


def test_copy_has_no_cache(tmp_path):
    root = _runbook(tmp_path)
    assert not L.copy_has_no_cache(root)                     # no run file names a cache write
    _run_file(root, "items/01-panel/notebooks/01-panel.ipynb", ["items/01-panel/results/a.png"])
    assert not L.copy_has_no_cache(root)
    _run_file(root, "common/01-tiles/notebooks/tiles.ipynb", ["cache/common/01-tiles/maps/a.png"])
    assert L.copy_has_no_cache(root)                         # <runbook>/cache is not there
    L.cache_dir(root / "common/01-tiles")
    (root / "cache/common/01-tiles/maps").mkdir()
    assert L.copy_has_no_cache(root)                         # there, but with no file in it
    (root / "cache/common/01-tiles/maps/a.png").write_bytes(b"x")
    assert not L.copy_has_no_cache(root)


def test_copy_has_no_cache_reads_the_old_spelling_too(tmp_path):
    root = _runbook(tmp_path)
    _run_file(root, "items/01-panel/notebooks/01-panel.ipynb", ["items/01-panel/cache/rebuilt/a.png"])
    assert L.copy_has_no_cache(root)
    (root / "items/01-panel/cache/rebuilt").mkdir(parents=True)
    (root / "items/01-panel/cache/rebuilt/a.png").write_bytes(b"x")          # an old-layout cache that is there
    assert not L.copy_has_no_cache(root)


def test_previews(tmp_path):
    root = _runbook(tmp_path)
    unit = root / "items/01-panel"
    nb = unit / "notebooks/01-panel.ipynb"
    assert L.previews_dir(unit) == unit / "previews" and not (unit / "previews").exists()
    assert L.previews_dir(unit, nb) == unit / "previews/01-panel"
    assert L.previews_dir(unit, "01-panel", make=True).is_dir()
    assert L.preview_name("maps/a.png") == "maps--a.png"
    assert L.preview_name("a.PNG") == "a.PNG"
    assert L.preview_name("plot/sub/b.jpg") == "plot--sub--b.jpg.png"
    want = unit / "previews/01-panel/maps--a.png"
    assert L.preview_path(nb, "cache/maps/a.png") == want                    # as typed in a cell
    assert L.preview_path(nb, unit / "cache/maps/a.png") == want
    assert L.preview_path(nb, L.cache_dir(unit) / "maps/a.png") == want
    assert L.preview_path(nb, "results/a.png") is None                       # only cache images get a preview
    assert L.preview_path(nb, root / "common/01-tiles/cache/maps/a.png") is None


def test_preview_path_in_the_old_layout(tmp_path):
    root = _runbook(tmp_path)
    unit = root / "items/01-panel"
    (unit / "cache/maps").mkdir(parents=True)
    (unit / "cache/maps/a.png").write_bytes(b"x")
    nb = unit / "notebooks/01-panel.ipynb"
    assert L.preview_path(nb, "cache/maps/a.png") == unit / "previews/01-panel/maps--a.png"


def test_review_folder(tmp_path):
    root = _runbook(tmp_path)
    assert L.review_dir(root) == root / "review" and not (root / "review").exists()
    assert L.review_dir(root, make=True).is_dir()
    assert L.review_page(root) == root / "review/index.html"
    assert L.review_image(root, "01-panel", "a.png") == root / "review/images/01-panel/a.png"
    assert L.review_differences(root, "01-panel") == root / "review/01-panel.differences.png"


# ------------------------------------------------------------------------------------------------ the item side

def test_unit_spelling_and_in_unit():
    assert L.unit_spelling("cache/items/01-panel/maps/a.png") == "items/01-panel/cache/maps/a.png"
    assert L.unit_spelling("cache/summary/x.json") == "summary/cache/x.json"
    assert L.unit_spelling("items/01-panel/cache/maps/a.png") == "items/01-panel/cache/maps/a.png"
    assert L.unit_spelling("cache/cartoscope/set/a.json") == "cache/cartoscope/set/a.json"     # of no unit
    assert L.unit_spelling("common/01-tiles/results/a.png") == "common/01-tiles/results/a.png"
    assert L.unit_spelling("/elsewhere/a.png") == "/elsewhere/a.png"
    for rel in ("items/01-panel/results/a.png", "items/01-panel/cache/a.png", "cache/items/01-panel/a.png"):
        assert L.in_unit("items/01-panel", rel), rel
    for rel in ("items/01-panel-b/results/a.png", "cache/items/01-panel-b/a.png", "cache/common/01-tiles/a.png",
                "common/01-tiles/results/a.png", "/elsewhere/a.png"):
        assert not L.in_unit("items/01-panel", rel), rel


def test_rebuilt_folder_and_names(tmp_path):
    root = _runbook(tmp_path)
    assert L.rebuilt_dir(root / "items/01-panel") == root / "cache/items/01-panel/rebuilt"
    assert not (root / "cache").exists()                                       # nothing is made without make
    assert L.rebuilt_name("items/01-panel", "cache/items/01-panel/rebuilt/sub/x.png") == "sub/x.png"
    assert L.rebuilt_name("items/01-panel", "items/01-panel/cache/rebuilt/x.png") == "x.png"     # the old spelling
    for other in ("items/01-panel/results/x.png", "cache/items/01-panel/maps/x.png",
                  "cache/items/02-other/rebuilt/x.png", "/abs/cache/rebuilt/x.png"):
        assert L.rebuilt_name("items/01-panel", other) is None
    # a unit of the old layout keeps its rebuilt folder inside the unit
    old = root / "items/01-panel/cache/rebuilt"
    old.mkdir(parents=True)
    (old / "x.png").write_bytes(b"x")
    assert L.rebuilt_dir(root / "items/01-panel", make=True) == old


def test_a_run_file_path_has_the_one_spelling(tmp_path, monkeypatch):
    from cartoagent.notebook import runfile
    root = _runbook(tmp_path)
    real = L.cache_dir(root / "items/01-panel")
    (real / "maps").mkdir()
    (real / "maps" / "a.png").write_bytes(b"x")
    want = "cache/items/01-panel/maps/a.png"
    assert runfile.rel_path(root / "items/01-panel/cache/maps/a.png", root) == want       # through the link
    assert runfile.rel_path(real / "maps" / "a.png", root) == want                        # at its real place
    assert runfile.rel_path(root / "items/01-panel/cache/maps/gone.png", root) == "cache/items/01-panel/maps/gone.png"
    assert runfile.file_entry(root / "items/01-panel/cache/maps/a.png", root)["path"] == want
    monkeypatch.chdir(root / "items/01-panel")                                 # as typed in a cell
    assert runfile.rel_path("cache/maps/a.png", root) == want
    assert runfile.rel_path("results/x.png", root) == "items/01-panel/results/x.png"
    assert runfile.rel_path(tmp_path / "elsewhere.txt", root) == str((tmp_path / "elsewhere.txt").resolve())


def test_a_record_names_a_cache_file_at_its_real_place(tmp_path):
    from cartoagent import tools
    root = _runbook(tmp_path)
    L.cache_dir(root / "items/01-panel")
    typed = root / "items/01-panel/cache/maps/a.png"
    assert tools._in_runbook(typed, root) == str(root / "cache/items/01-panel/maps/a.png")
    assert tools._in_runbook(root / "items/01-panel/results/a.png", root) == str(root / "items/01-panel/results/a.png")
    # <runbook>/cache on another disk: the Record still names the file inside the Runbook
    (tmp_path / "far").mkdir()
    far = _runbook(tmp_path / "far")
    disk = tmp_path / "scratch"
    disk.mkdir()
    (far / "cache").symlink_to(disk, target_is_directory=True)
    L.cache_dir(far / "items/01-panel")
    (far / "items/01-panel/cache/a.png").write_bytes(b"x")
    assert (disk / "items/01-panel/a.png").is_file()
    assert tools._in_runbook(far / "items/01-panel/cache/a.png", far) == str(far / "cache/items/01-panel/a.png")
    # a folder that is not a Runbook of the notebook layout: links followed, as before
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "to").symlink_to(disk, target_is_directory=True)
    assert tools._in_runbook(plain / "to" / "x.png", plain) == str(disk.resolve() / "x.png")


def test_records_of_an_items_cache_are_its_own(tmp_path):
    from cartoagent import record_index
    root = _runbook(tmp_path)
    for unit in ("items/01-panel", "common/01-tiles"):
        real = L.cache_dir(root / unit)
        (real / "a.png").write_bytes(b"x")
        (real / "a.provenance.json").write_text(json.dumps(
            {"argv": ["cartoagent", "plot", "panel"], "cwd": str(root), "time": "2026-11-27T10:00:00",
             "outputs": [f"cache/{unit}/a.png"]}), encoding="utf-8")
    recs = record_index.Records(root)
    recs._by_out = {}
    recs._scan(root)
    assert list(recs._by_out) == [str(root / "cache/common/01-tiles/a.png")]


def test_made_by_names_the_new_version_where_the_run_file_names_it(tmp_path):
    from cartoagent.commands._notebook import made_by
    root = _runbook(tmp_path)
    assert made_by._waiting(root, "items/01-panel/results/sub/x.png") == "cache/items/01-panel/rebuilt/sub/x.png"
    assert made_by._waiting(root, "items/01-panel/scripts/x.py") is None
    assert made_by._waiting(root, "common/01-tiles/results/x.png") is None
    # a run file written before the cache was moved is still found
    _run_file(root, "items/01-panel/notebooks/01-panel.ipynb", ["items/01-panel/cache/rebuilt/x.png"])
    place = made_by._waiting_place(root, "items/01-panel/results/x.png")
    assert place is not None and place["notebook"] == "items/01-panel/notebooks/01-panel.ipynb"
    assert made_by._waiting_place(root, "items/01-panel/results/other.png") is None


def test_difference_image_path_of_a_check():
    from cartoagent import item_notebook as N
    assert N.difference_path("01-panel", "review/01-panel.differences.png") == "review/01-panel.differences.png"
    assert N.difference_path("01-panel", "cache/01-panel.differences.png") == \
        "items/01-panel/cache/01-panel.differences.png"                        # an item.json from before the move


def test_a_declared_cache_entry_fits_the_recorded_path_in_either_spelling():
    # needs=["cache/x.tsv"] typed in common/02-loose is 'common/02-loose/cache/x.tsv' relative to the Runbook;
    # a run file names the file at its real place, or (written before the move) through the link
    declared = L.to_runbook("common/02-loose", "cache/x.tsv")
    assert L.matches(declared, "cache/common/02-loose/x.tsv") and L.matches(declared, "common/02-loose/cache/x.tsv")
    assert L.matches("items/*/cache/*.png", "cache/items/01-panel/a.png")
    assert L.patterns_overlap("cache/items/01-panel/a.png", "items/01-panel/cache/a.png")
    assert L.covers("summary/cache/*.json", "cache/summary/summary.collected.json")
    # another unit's cache, or a file of the same name outside the cache, does not fit
    assert not L.matches(declared, "cache/common/01-tiles/x.tsv")
    assert not L.matches(declared, "common/02-loose/results/x.tsv")
    assert not L.matches(declared, "cache/x.tsv")
