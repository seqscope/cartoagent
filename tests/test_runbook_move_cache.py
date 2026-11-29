"""`cartoagent runbook move-cache` (notebook.move_cache) and `cartoagent runbook copy-rules` (notebook.copy_rules),
on synthetic Runbooks: the move of an old-layout Runbook to the one cache directory (ADR 0021), and the list of
what a copy to another computer leaves out."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from cartoagent import errors
from cartoagent import notebook as NBK
from cartoagent.notebook import copy_rules as CR, layout as L, move_cache as MC

SHA = "ab" * 32


def _png(path, size=(40, 20)):
    from PIL import Image
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, (200, 30, 30)).save(path)


def _notebook(path, lines):
    """A notebook with one code cell that stores `lines` as its text output, as nb.step does."""
    path.parent.mkdir(parents=True, exist_ok=True)
    cell = {"cell_type": "code", "execution_count": 1, "metadata": {},
            "source": ['nb.step("draw", out="cache/maps/a.png")  # ![a.png](../cache/maps/a.png)'],
            "outputs": [{"output_type": "display_data", "metadata": {},
                         "data": {"text/markdown": lines, "text/plain": lines}}]}
    note = {"cell_type": "markdown", "metadata": {}, "source": ["see ![a.png](../cache/maps/a.png)"]}
    obj = {"cells": [note, cell], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}
    path.write_text(json.dumps(obj, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")


def _run_file(nb, rel, steps):
    obj = {"format": NBK.RUN_FORMAT, "format_version": NBK.RUN_FORMAT_VERSION, "notebook": rel, "steps": steps,
           "clean": {"ok": True, "code_sha256": SHA}, "last_failure": None}
    L.run_file(nb).write_text(json.dumps(obj, indent=1) + "\n", encoding="utf-8")


def _entry(path):
    return {"path": path, "sha256": SHA, "size": 3}


@pytest.fixture
def old(tmp_path):
    """A Runbook in the old layout: a common group, an item with a rebuilt image and a difference image, the
    summary, and a review page in cache/review/."""
    root = (tmp_path / "rb").resolve()
    for rel in ("common/01-tiles", "items/01-panel", "summary"):
        for sub in NBK.UNIT_KEPT_FOLDERS:
            (root / rel / sub).mkdir(parents=True)
    (root / "runbook.yaml").write_text("name: rb\ntitle: T\n", encoding="utf-8")
    # the common group: a table and a log in its cache
    c = root / "common/01-tiles"
    (c / "cache/logs").mkdir(parents=True)
    (c / "cache/logs/k.log").write_text("log\n")
    (c / "cache/tiles.tsv").write_text("x\n")
    (c / "results/tiles.tsv").write_text("kept\n")
    nb = c / "notebooks/01-tiles.ipynb"
    _notebook(nb, ["`cartoagent extract`\n", "- made: [cache/tiles.tsv](../cache/tiles.tsv)"])
    _run_file(nb, "common/01-tiles/notebooks/01-tiles.ipynb", [
        {"key": "k:0", "record": "common/01-tiles/cache/tiles.provenance.json", "reads": [], "needs": [],
         "writes": [_entry("common/01-tiles/cache/tiles.tsv"), _entry("common/01-tiles/results/tiles.tsv")]}])
    # the item: a map in cache/maps, the rebuilt image, the difference image
    i = root / "items/01-panel"
    _png(i / "cache/maps/a.png", size=(3000, 1500))
    _png(i / "cache/rebuilt/panel.png")
    _png(i / "results/panel.png")
    _png(i / "cache/01-panel.differences.png")
    (i / "item.json").write_text(json.dumps({"format_version": 2, "checks": [
        {"ok": False, "side_by_side": "cache/01-panel.differences.png"}, {"ok": True, "side_by_side": None}]},
        indent=1) + "\n")
    nb = i / "notebooks/01-panel.ipynb"
    _notebook(nb, ["`cartoagent draw`\n", "![a.png](../cache/maps/a.png)\n",
                   '<img src="../cache/maps/a.png" alt="a.png" width="300">\n',
                   "![panel.png](../cache/rebuilt/panel.png)\n", "![gone.png](../cache/maps/gone.png)\n",
                   "- made: [cache/maps/a.png](../cache/maps/a.png)"])
    _run_file(nb, "items/01-panel/notebooks/01-panel.ipynb", [
        {"key": "k:0", "record": "items/01-panel/cache/rebuilt/panel.provenance.json",
         "reads": [_entry("common/01-tiles/cache/tiles.tsv"), _entry("items/01-panel/cache/maps/a.png"),
                   _entry("/abs/cache/x"), _entry("dataset:kidney")],
         "needs": [_entry("common/01-tiles/results/tiles.tsv")],
         "writes": [_entry("items/01-panel/cache/maps/a.png"), _entry("items/01-panel/cache/rebuilt/panel.png")]}])
    # the summary: working files only
    (root / "summary/cache").mkdir()
    (root / "summary/cache/summary.collected.json").write_text("{}")
    (root / "summary/notebooks/summary.ipynb").write_text(json.dumps(
        {"cells": [], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}))
    # the review page of the old layout, and something an agent left beside it
    (root / "cache/review/reference").mkdir(parents=True)
    (root / "cache/review/index.html").write_text("<html>review</html>")
    (root / "cache/review/reference/published.png").write_bytes(b"png")
    (root / "cache/review/preview_fig.png").write_bytes(b"big")
    return root


def _snapshot(root):
    out = {}
    for base, dirs, files in os.walk(root):
        for name in files + [d for d in dirs if (Path(base) / d).is_symlink()]:
            p = Path(base) / name
            out[p.relative_to(root).as_posix()] = os.readlink(p) if p.is_symlink() else p.read_bytes()
    return out


def _steps(root, rel):
    return json.loads((root / rel).read_text())["steps"]


def test_a_dry_run_lists_the_work_and_changes_nothing(old):
    before = _snapshot(old)
    assert MC.needs_move(old) and "move-cache rb" in MC.notice(old)
    res = MC.move(old, dry_run=True)
    assert _snapshot(old) == before
    assert res["dry_run"] and not res["moved"] and not res["nothing_to_do"] and res["backup_folder"] is None
    assert [f["unit"] for f in res["folders"]] == ["common/01-tiles", "items/01-panel", "summary"]
    assert res["folders"][0]["to"] == "cache/common/01-tiles" and res["folders"][0]["files"] == 2
    assert [r["path"] for r in res["run_files"]] == ["common/01-tiles/notebooks/01-tiles.run.json",
                                                    "items/01-panel/notebooks/01-panel.run.json"]
    assert res["run_files"][1]["paths"] == 5
    assert res["notebooks"] == [{"path": "items/01-panel/notebooks/01-panel.ipynb", "links": 6, "previews": 1}]
    assert res["items"] == [{"path": "items/01-panel/item.json", "checks": 1}]
    assert res["differences"] == [{"from": "items/01-panel/cache/01-panel.differences.png",
                                   "to": "review/01-panel.differences.png"}]
    assert [r["to"] for r in res["review"]] == ["review/index.html", "review/reference"]
    assert any("preview_fig.png" in line for line in res["left"])
    text = "\n".join(MC.lines(res, "rb"))
    assert "would move items/01-panel/cache/ -> cache/items/01-panel/" in text and "Nothing was changed" in text


def test_the_move_puts_every_cache_under_one_folder_and_keeps_every_hash(old):
    before = _snapshot(old)
    res = MC.move(old)
    assert res["moved"] and not MC.needs_move(old) and MC.notice(old) is None and L.old_cache_units(old) == []
    # the folders and the links
    for rel, text in (("common/01-tiles", "../../cache/common/01-tiles"), ("items/01-panel",
                                                                          "../../cache/items/01-panel"),
                      ("summary", "../cache/summary")):
        assert os.readlink(old / rel / "cache") == text
    assert (old / "cache/common/01-tiles/logs/k.log").read_text() == "log\n"
    assert (old / "items/01-panel/cache/maps/a.png").read_bytes() == before["items/01-panel/cache/maps/a.png"]
    assert (old / "cache/summary/summary.collected.json").is_file()
    # run files: one spelling, the hashes and everything else as they were
    steps = _steps(old, "items/01-panel/notebooks/01-panel.run.json")
    assert steps[0]["record"] == "cache/items/01-panel/rebuilt/panel.provenance.json"
    assert [r["path"] for r in steps[0]["reads"]] == ["cache/common/01-tiles/tiles.tsv",
                                                      "cache/items/01-panel/maps/a.png", "/abs/cache/x",
                                                      "dataset:kidney"]
    assert [w["path"] for w in steps[0]["writes"]] == ["cache/items/01-panel/maps/a.png",
                                                       "cache/items/01-panel/rebuilt/panel.png"]
    assert steps[0]["needs"] == [_entry("common/01-tiles/results/tiles.tsv")]
    was = json.loads(before["items/01-panel/notebooks/01-panel.run.json"])
    now = json.loads((old / "items/01-panel/notebooks/01-panel.run.json").read_text())
    assert now["clean"] == was["clean"] and all(e["sha256"] == SHA for e in steps[0]["reads"] + steps[0]["writes"])
    assert [w["path"] for w in _steps(old, "common/01-tiles/notebooks/01-tiles.run.json")[0]["writes"]] == [
        "cache/common/01-tiles/tiles.tsv", "common/01-tiles/results/tiles.tsv"]
    # the item: difference image and item.json
    assert (old / "review/01-panel.differences.png").is_file()
    assert not (old / "cache/items/01-panel/01-panel.differences.png").exists()
    checks = json.loads((old / "items/01-panel/item.json").read_text())["checks"]
    assert [c["side_by_side"] for c in checks] == ["review/01-panel.differences.png", None]
    # the notebook: stored image links, and nothing else
    nb = json.loads((old / "items/01-panel/notebooks/01-panel.ipynb").read_text())
    was = json.loads(before["items/01-panel/notebooks/01-panel.ipynb"])
    assert [c["source"] for c in nb["cells"]] == [c["source"] for c in was["cells"]]
    for kind in ("text/markdown", "text/plain"):
        assert nb["cells"][1]["outputs"][0]["data"][kind] == [
            "`cartoagent draw`\n", "![a.png](../previews/01-panel/maps--a.png)\n",
            '<img src="../previews/01-panel/maps--a.png" alt="a.png" width="300">\n',
            "![panel.png](../results/panel.png)\n", "![gone.png](../cache/maps/gone.png)\n",
            "- made: [cache/maps/a.png](../cache/maps/a.png)"]
    from PIL import Image
    with Image.open(old / "items/01-panel/previews/01-panel/maps--a.png") as im:
        assert max(im.size) == NBK.PREVIEW_MAX_PX
    # a notebook with no image from the cache is the same file as before
    assert (old / "common/01-tiles/notebooks/01-tiles.ipynb").read_bytes() == \
        before["common/01-tiles/notebooks/01-tiles.ipynb"]
    # the review page
    assert (old / "review/index.html").read_text() == "<html>review</html>"
    assert (old / "review/reference/published.png").is_file() and not (old / "cache/review/index.html").exists()
    assert (old / "cache/review/preview_fig.png").is_file()
    # the backup holds the rewritten files as they were, and is not a notebook backup
    folder = old / res["backup_folder"]
    assert folder.name.endswith("-" + MC.BACKUP_LABEL) and (folder / MC.BACKUP_INFO).is_file()
    for rel in res["backup"]:
        assert (folder / rel).read_bytes() == before[rel]
    assert sorted(res["backup"]) == ["common/01-tiles/notebooks/01-tiles.run.json", "items/01-panel/item.json",
                                     "items/01-panel/notebooks/01-panel.ipynb",
                                     "items/01-panel/notebooks/01-panel.run.json"]
    from cartoagent.notebook import backup
    assert backup.list_backups(old) == []
    # no result was touched
    for rel, data in before.items():
        if "/results/" in rel:
            assert (old / rel).read_bytes() == data


def test_a_second_run_does_nothing(old):
    MC.move(old)
    after = _snapshot(old)
    res = MC.move(old)
    assert res["nothing_to_do"] and not res["moved"] and res["backup_folder"] is None
    assert _snapshot(old) == after
    assert MC.lines(res)[0].startswith("Nothing to do")
    assert len(list((old / "backups").iterdir())) == 1


def test_a_move_that_stopped_half_way_is_finished_by_running_it_again(old):
    # the item's cache was moved by hand (or by a run that died), the rest was not; one folder exists in both
    (old / "cache/items").mkdir(parents=True)
    shutil.move(str(old / "items/01-panel/cache"), str(old / "cache/items/01-panel"))
    (old / "cache/common/01-tiles/logs").mkdir(parents=True)
    (old / "cache/common/01-tiles/logs/new.log").write_text("new\n")
    res = MC.move(old)
    assert [f["unit"] for f in res["folders"]] == ["common/01-tiles", "summary"]
    assert sorted(p.name for p in (old / "cache/common/01-tiles/logs").iterdir()) == ["k.log", "new.log"]
    assert os.readlink(old / "items/01-panel/cache") == "../../cache/items/01-panel"
    assert (old / "review/01-panel.differences.png").is_file()
    assert _steps(old, "items/01-panel/notebooks/01-panel.run.json")[0]["writes"][0]["path"] == \
        "cache/items/01-panel/maps/a.png"
    assert MC.move(old)["nothing_to_do"]


def test_a_file_in_both_places_stops_the_move_before_anything_changes(old):
    (old / "cache/common/01-tiles").mkdir(parents=True)
    (old / "cache/common/01-tiles/tiles.tsv").write_text("another\n")
    before = _snapshot(old)
    with pytest.raises(errors.UserFixableError) as e:
        MC.move(old)
    assert "common/01-tiles/cache/tiles.tsv" in str(e.value) and "Delete the copy" in str(e.value)
    assert e.value.result == {"in_both_places": ["common/01-tiles/cache/tiles.tsv"]}
    assert _snapshot(old) == before


def test_a_runbook_of_the_new_layout_and_one_without_notebooks_need_nothing(tmp_path):
    root = tmp_path / "rb"
    for sub in NBK.UNIT_KEPT_FOLDERS:
        (root / "common/01-tiles" / sub).mkdir(parents=True)
    (root / "runbook.yaml").write_text("name: rb\n")
    L.cache_dir(root / "common/01-tiles")
    (root / "common/01-tiles/cache/a.tsv").write_text("x")
    assert not MC.needs_move(root) and MC.notice(root) is None and MC.move(root)["nothing_to_do"]
    flat = tmp_path / "flat"
    (flat / "results").mkdir(parents=True)
    (flat / "cache").mkdir()
    res = MC.move(flat)
    assert res["nothing_to_do"] and "not in the notebook layout" in res["left"][0] and not MC.needs_move(flat)


def test_runbook_check_says_in_one_line_that_the_runbook_is_in_the_old_layout(old):
    from cartoagent import runbook
    notes = [n for n in runbook.check(old).notes if "old cache layout" in n.message]
    assert len(notes) == 1 and "\n" not in notes[0].message
    assert "cartoagent runbook move-cache" in notes[0].message and "2 units" not in notes[0].message
    assert "3 units keep working files" in notes[0].message
    MC.move(old)
    assert not [n for n in runbook.check(old).notes if "old cache layout" in n.message]


def test_the_command_moves_and_reports(old, run_json):
    code, out = run_json("runbook", "move-cache", str(old), "--dry-run")
    assert code == 0 and out["result"]["dry_run"] and (old / "common/01-tiles/cache").is_dir() \
        and not (old / "common/01-tiles/cache").is_symlink()
    code, out = run_json("runbook", "move-cache", str(old))
    assert code == 0 and out["result"]["moved"] and (old / "common/01-tiles/cache").is_symlink()
    code, out = run_json("runbook", "move-cache", str(old))
    assert code == 0 and out["result"]["nothing_to_do"]


# ------------------------------------------------------------------------------------------------ copy-rules

@pytest.fixture
def moved(old):
    MC.move(old)
    (old / "common/01-tiles/results/big.bin").write_bytes(b"0" * 4000)
    (old / "items/01-panel/results/large.png").write_bytes(b"0" * 9000)
    (old / "summary/results").mkdir(exist_ok=True)
    (old / "summary/results/report.html").write_bytes(b"0" * 9000)
    (old / "items/01-panel/results/cache").mkdir()                 # a results folder that happens to be named so
    (old / "items/01-panel/results/cache/kept.txt").write_text("kept")
    return old


def test_the_rules_leave_out_cache_backups_and_large_common_results_only(moved):
    found = CR.rules(moved, large_file=1000, large_group=10 ** 9)
    assert [p["pattern"] for p in found["patterns"]] == [
        "/cache", "/common/*/cache", "/items/*/cache", "/summary/cache", "/backups",
        "/common/01-tiles/results/"]
    assert [g["unit"] for g in found["large_groups"]] == ["common/01-tiles"]
    paths = [r["path"] for r in found["left_out"]]
    assert paths == ["cache/", "common/01-tiles/cache", "items/01-panel/cache", "summary/cache", "backups/",
                     "common/01-tiles/results/"]
    total = sum(len(v) for v in _snapshot(moved).values())
    assert found["left_out_bytes"] + found["kept_bytes"] == total
    assert found["left_out_files"] + found["kept_files"] == len(_snapshot(moved))
    # with the usual limits nothing here is large; item and summary results are never left out, whatever the limit
    assert [p["pattern"] for p in CR.rules(moved)["patterns"]][-1] == "/backups"
    tiny = CR.rules(moved, large_file=1, large_group=1)
    assert not any("items" in p["pattern"] and "results" in p["pattern"] or "summary/results" in p["pattern"]
                   for p in tiny["patterns"])
    # a group named under tracked: is copied
    (moved / "runbook.yaml").write_text("name: rb\ntracked:\n  - common/01-tiles\n")
    assert CR.rules(moved, large_file=1000)["large_groups"] == []


def test_the_rules_of_an_old_layout_runbook_count_the_cache_folders_of_its_units(old):
    found = CR.rules(old)
    left = {r["path"]: r for r in found["left_out"]}
    assert left["items/01-panel/cache/"]["files"] == 3 and left["cache/"]["files"] == 3
    assert "backups/" not in left


def test_the_command_line_names_the_file_or_every_pattern(moved):
    found = CR.rules(moved)
    line = CR.command(found)
    assert line.startswith("rsync -a --exclude=/cache '--exclude=/common/*/cache'")
    assert line.endswith(f"{moved}/ {CR.DEST}/rb/")
    line = CR.command(found, out="/tmp/my list.txt", dest="me@laptop:work/rb")
    assert line == f"rsync -a '--exclude-from=/tmp/my list.txt' {moved}/ me@laptop:work/rb/"
    text = CR.exclude_file(found)
    assert [ln for ln in text.splitlines() if ln and not ln.startswith("#")] == [p["pattern"]
                                                                                 for p in found["patterns"]]


@pytest.mark.skipif(shutil.which("rsync") is None, reason="rsync is not installed")
def test_a_copy_made_with_the_rules_has_what_a_reader_needs_and_no_cache(moved, tmp_path):
    found = CR.rules(moved, large_file=1000)
    rules = tmp_path / "leave-out.txt"
    rules.write_text(CR.exclude_file(found))
    dest = tmp_path / "laptop" / "rb"
    dest.parent.mkdir()
    subprocess.run(["rsync", "-a", f"--exclude-from={rules}", f"{moved}/", f"{dest}/"], check=True)
    got = set(_snapshot(dest))
    assert not any(p == "cache" or p.startswith(("cache/", "backups/")) or p.endswith("/cache") for p in got)
    assert not any(p.startswith("common/01-tiles/results/") for p in got)
    for rel in ("items/01-panel/results/large.png", "items/01-panel/results/panel.png",
                "items/01-panel/results/cache/kept.txt", "summary/results/report.html",
                "items/01-panel/previews/01-panel/maps--a.png", "review/index.html",
                "review/01-panel.differences.png", "review/reference/published.png",
                "items/01-panel/notebooks/01-panel.ipynb", "items/01-panel/notebooks/01-panel.run.json",
                "common/01-tiles/notebooks/01-tiles.run.json", "items/01-panel/item.json", "runbook.yaml"):
        assert rel in got, rel
    assert sum(len(v) for v in _snapshot(dest).values()) == found["kept_bytes"]
    assert len(got) == found["kept_files"]
    # the copy is one "that came without its cache", and every image a stored output shows is there
    assert L.copy_has_no_cache(dest) and not MC.needs_move(dest)
    nb = json.loads((dest / "items/01-panel/notebooks/01-panel.ipynb").read_text())
    shown = [ln for ln in nb["cells"][1]["outputs"][0]["data"]["text/markdown"] if ln.startswith("![")][:2]
    for ln in shown:
        assert (dest / "items/01-panel/notebooks" / ln.split("](")[1].rstrip(")\n")).is_file()


def test_the_command_prints_the_list_and_writes_it_with_out(moved, tmp_path, run_json):
    code, out = run_json("runbook", "copy-rules", str(moved))
    res = out["result"]
    assert code == 0 and res["out"] is None and "/cache\n" in res["exclude_file"]
    assert res["command"].startswith("rsync -a --exclude=/cache") and res["kept_bytes"] > 0
    file = tmp_path / "rules.txt"
    code, out = run_json("runbook", "copy-rules", str(moved), "--out", str(file), "--to", "me@laptop:rb")
    assert code == 0 and file.read_text() == out["result"]["exclude_file"]
    assert out["result"]["command"] == f"rsync -a --exclude-from={file} {moved}/ me@laptop:rb/"
    code, out = run_json("runbook", "copy-rules", str(moved), "--out", str(tmp_path))
    assert code == 4 and "is a folder" in json.dumps(out)
