"""Display items in the notebook layout (cartoagent.item_notebook; `cartoagent figures add --item | verify | accept |
rename | remove | refresh | collect | items`), on the small notebook Runbook of tests/helpers/notebooks.py. The
tests that run a notebook start a session and need the notebook extra. No network, no Dataset.

The last tests show that an Item folder of the earlier layout (format 1) is handled exactly as before, on a copy
of the two items kept in tests/data/items-earlier-layout (from runbooks/compare-models-kidney before it was
converted to notebooks).
"""

import json
import os
import shutil
from pathlib import Path

import pytest
import yaml
from PIL import Image

from cartoagent import figures as F, item_notebook as N, items as I
from cartoagent import notebook as NBK
from cartoagent.notebook import status as S
from helpers import notebooks as NB

REPO = Path(__file__).resolve().parents[1]
# two Item folders of the earlier layout, kept from runbooks/compare-models-kidney before it became notebooks
# (without the large tables under inputs/data, which no test reads)
EARLIER = REPO / "tests" / "data" / "items-earlier-layout"
TILES = "common/01-tiles/notebooks/01-tiles.ipynb"
PANEL = "items/01-panel/notebooks/01-panel.ipynb"
REBUILT_PNG = "cache/items/01-panel/rebuilt/panel.panel.png"     # as recorded: the real place (ADR 0021)
STOP_SCRIPT = ('"""Stop the way a cartoagent command does when it needs a decision."""\n'
               "import json\nimport sys\n\n"
               'print(json.dumps({"ok": False, "command": "info", "exit_code": 3, "error": "AmbiguousError",\n'
               '                  "message": "the Dataset has 2 Samples: say which one", '
               '"choices": ["--sample a", "--sample b"]}))\n'
               "sys.exit(3)\n")


@pytest.fixture
def fx(checkout, workspace, monkeypatch):
    """The small notebook Runbook, never run, as a personal Runbook of an isolated Workspace."""
    pytest.importorskip("nbclient")
    pytest.importorskip("ipykernel")
    monkeypatch.chdir(workspace)
    for name in (NBK.ENV_CLEAN_RUN, NBK.ENV_NOTEBOOK, "JPY_SESSION_NAME", "CARTOAGENT_RUNBOOK"):
        monkeypatch.delenv(name, raising=False)
    return NB.fixture_runbook(workspace / "personal", made=False)


def item_json(fx):
    return json.loads((fx.panel / "item.json").read_text())


def tiles_cells(seed=NB.SEED):
    cells = list(NB.TILES_CELLS)
    cells[2] = f"SEED = {seed}\nSIZE = {NB.SIZE}"
    return cells


def panel_cells(titles="a,b"):
    cells = list(NB.PANEL_CELLS)
    cells[NB.PANEL_STEP] = cells[NB.PANEL_STEP].replace('titles="a,b"', f'titles="{titles}"')
    return cells


def added(fx, run_json):
    """Run the tiles, add the item (no image yet: exit 3) and accept the first image. Returns the Runbook path
    as text."""
    root = str(fx.root)
    code, out = run_json("notebook", "run", "01-tiles", "--runbook", root)
    assert code == 0, out
    code, out = run_json("figures", "add", "--item", "01-panel", "--runbook", root)
    assert code == 3, out
    code, out = run_json("figures", "accept", "01-panel", "--runbook", root)
    assert code == 0, out
    return root


def panel_row(root):
    return next(r for r in S.judge(root)["notebooks"] if r["notebook"] == PANEL)


# ================================================================ the rule, without a session

def test_the_rule_for_where_an_item_writes():
    class Helper:
        unit_rel = "items/01-panel"
    assert N.out_path(Helper, "results/panel") == "cache/rebuilt/panel"
    assert N.out_path(Helper, "results/sub/x.png") == "cache/rebuilt/sub/x.png"
    assert N.out_path(Helper, "cache/maps/a") == "cache/maps/a"
    assert N.out_path(Helper, "resultsx/a") == "resultsx/a"
    Helper.unit_rel = "common/01-tiles"
    assert N.out_path(Helper, "results/tiles") == "results/tiles"
    Helper.unit_rel = "summary"
    assert N.out_path(Helper, "results/report") == "results/report"


def test_rebuild_script_is_one_line_that_runs_the_notebook():
    text = N.render_script({"name": "01-glom_05-panel", "notebook": "notebooks/01-glom_05-panel.ipynb"})
    lines = text.splitlines()
    assert lines[0] == "#!/usr/bin/env bash"
    assert lines[-1] == ('cd "$(dirname "$0")" && exec cartoagent notebook run '
                         'notebooks/01-glom_05-panel.ipynb "$@"')
    assert all(ln.startswith("#") for ln in lines[1:-1])
    assert "cartoagent figures verify 01-glom_05-panel" in text and "--from-source" not in text


def test_manifest_outputs_go_to_the_summary_in_the_notebook_layout(tmp_path):
    old = tmp_path / "old"
    old.mkdir()
    (old / "figures.yaml").write_text("figures: []\n")
    assert F.out_dir(F.load(old / "figures.yaml")) == old.resolve() / "results" / "figures"
    new = NB.fixture_runbook(tmp_path, made=True).root
    (new / "figures.yaml").write_text("figures: []\n")
    assert F.out_dir(F.load(new / "figures.yaml")) == new / "summary" / "results" / "figures"
    (new / "figures.yaml").write_text("figures: []\nout_dir: elsewhere\n")          # the manifest's key still wins
    assert F.out_dir(F.load(new / "figures.yaml")) == new / "elsewhere"
    # a Runbook that is being converted and still has results/figures keeps it
    (new / "figures.yaml").write_text("figures: []\n")
    (new / "results" / "figures").mkdir(parents=True)
    assert F.out_dir(F.load(new / "figures.yaml")) == new / "results" / "figures"


def test_status_write_makes_no_top_level_results(checkout, workspace, monkeypatch, run_json):
    monkeypatch.chdir(workspace)
    root = NB.fixture_runbook(workspace / "personal", made=True).root
    (root / "figures.yaml").write_text("figures: []\n")
    code, out = run_json("figures", "status", "--write", "--runbook", str(root))
    assert code == 0, out
    assert out["result"]["status_md"] == str(root / "summary" / "results" / "figures" / "STATUS.md")
    assert not (root / "results").exists()


# ================================================================ add, verify, accept

def test_add_with_no_image_asks_then_accept_then_verify(fx, run_json):
    root = str(fx.root)
    code, out = run_json("notebook", "run", "01-tiles", "--runbook", root)
    assert code == 0, out
    # no image in results/ yet: nothing is taken silently
    code, out = run_json("figures", "add", "--item", "01-panel", "--runbook", root)
    assert code == 3 and out["choices"] == ["figures accept 01-panel"], out
    assert out["result"]["rebuilt"] == REBUILT_PNG and (fx.root / REBUILT_PNG).is_file()
    assert not (fx.root / NB.PANEL_PNG).exists()                     # the item wrote to cache/rebuilt/
    item = item_json(fx)
    assert item["format_version"] == 2 and item["status"] == "unchecked" and item["accepted"] == []
    assert item["image"] == {"file": "results/panel.panel.png"} and item["notebook"] == "notebooks/01-panel.ipynb"
    assert yaml.safe_load((fx.root / "figures.yaml").read_text())["items"] == [
        {"name": "01-panel", "image": NB.PANEL_PNG}]
    # a second add is refused; verify says there is nothing to compare with yet
    code, out = run_json("figures", "add", "--item", "01-panel", "--runbook", root)
    assert code == 4 and "already a display item" in out["message"]
    code, out = run_json("figures", "verify", "01-panel", "--runbook", root)
    assert code == 4 and out["result"]["items"][0]["result"] == "unchecked", out
    # the first image enters results/ through accept
    code, out = run_json("figures", "accept", "01-panel", "--runbook", root)
    assert code == 0, out
    res = out["result"]
    assert res["status"] == "verified" and res["changed"] is True and res["image"] == NB.PANEL_PNG
    assert "results/panel.panel.png" in res["copied"] and "results/panel.panel.pdf" in res["copied"]
    assert (fx.root / NB.PANEL_PNG).read_bytes() == (fx.root / REBUILT_PNG).read_bytes()
    item = item_json(fx)
    assert item["status"] == "verified" and [a["by"] for a in item["accepted"]] == ["user"]
    assert item["image"]["pixel_sha256"] == I.pixel_digest(fx.root / NB.PANEL_PNG)[0] == \
        item["accepted"][0]["pixel_sha256"]
    assert [f["path"] for f in item["files"]] == ["results/panel.panel.pdf"]
    # what the kept image was made from: the code, and the two tiles with their hashes
    made = item["made_from"]
    assert made["code_sha256"] == S.hashing.code_sha256(fx.panel_nb)
    assert sorted(f["path"] for f in made["reads"] + made["needs"]) == [NB.TILE_A, NB.TILE_B]
    # the Record of the step that wrote the image is kept beside it, with no path of this machine
    assert item["record"] == "results/panel.panel.plot.provenance.json"
    record = (fx.panel / item["record"]).read_text()
    assert str(fx.root) not in record and str(fx.root.parent) not in record
    assert NB.PANEL_PNG in json.loads(record)["outputs"]             # named where the kept image is
    # code, tools and python of the cartoagent that drew it
    for entry in item["accepted"]:
        assert {"code", "tools", "python"} <= set(entry) and "matplotlib" in entry["python"]
    # rebuild.sh is written; the item is up to date and the Runbook clean
    assert (fx.panel / "rebuild.sh").read_text() == N.render_script(item)
    row = panel_row(fx.root)
    assert row["categories"] == ["up-to-date"] and row["out_of_date"] is False, row["why"]

    # verify: a clean run, 0 pixels, results/ not touched
    kept = {p.name: p.read_bytes() for p in (fx.panel / "results").iterdir()}
    code, out = run_json("figures", "verify", "--runbook", root)
    assert code == 0, out
    got = out["result"]["items"][0]
    assert got["result"] == "verified" and got["pixels_differ"] == 0 and got["pixels_total"] > 0
    assert got["common"] == "on disk" and got["out_of_date"] is False and got["side_by_side"] is None
    assert [s["command"] for s in got["steps"]] == ["cartoagent plot panel"] and got["folder"] == str(fx.panel)
    assert {p.name: p.read_bytes() for p in (fx.panel / "results").iterdir()} == kept
    check = item_json(fx)["checks"][-1]
    assert check["result"] == "verified" and {"code", "tools", "python", "common", "date"} <= set(check)
    # a second check that finds the same leaves item.json as it is, so nothing that reads it is out of date
    written = (fx.panel / "item.json").read_bytes()
    code, out = run_json("figures", "verify", "--runbook", root)
    again = out["result"]["items"][0]
    assert code == 0 and again["result"] == "verified" and again["same_as"] == check["date"]
    assert (fx.panel / "item.json").read_bytes() == written and "same_as" not in item_json(fx)["checks"][-1]
    # the row of `figures items`
    code, out = run_json("figures", "items", "--runbook", root)
    assert code == 0 and out["result"]["warnings"] == []
    assert out["result"]["items"] == [{
        "name": "01-panel", "figure": None, "number": None, "status": "verified", "checked": check["date"][:10],
        "pixels_differ": 0, "image": NB.PANEL_PNG, "folder": "items/01-panel", "out_of_date": False,
        "out_of_date_reason": None}]


def test_add_with_an_image_in_results_keeps_it_only_when_reproduced(fx, run_json):
    root = str(fx.root)
    code, out = run_json("notebook", "run", "01-tiles", "01-panel", "--runbook", root)
    assert code == 0, out
    # the image the user designated is put into results/ by hand: here another image (one tile)
    shutil.copyfile(fx.root / NB.TILE_A, fx.root / NB.PANEL_PNG)
    wrong = (fx.root / NB.PANEL_PNG).read_bytes()
    code, out = run_json("figures", "add", "--item", "panel", "--runbook", root)       # the name without its number
    assert code == 4 and "does not reproduce" in out["message"], out
    side = fx.root / out["result"]["side_by_side"]
    assert side == fx.root / "review" / "01-panel.differences.png" and side.is_file()
    assert not (fx.panel / "item.json").exists() and not (fx.root / "figures.yaml").exists()
    assert (fx.root / NB.PANEL_PNG).read_bytes() == wrong
    # now the image the notebook makes
    shutil.copyfile(fx.root / REBUILT_PNG, fx.root / NB.PANEL_PNG)
    code, out = run_json("figures", "add", "--item", "01-panel", "--runbook", root)
    assert code == 0, out
    assert out["result"]["status"] == "verified" and out["result"]["pixels_differ"] == 0
    item = item_json(fx)
    assert item["status"] == "verified" and item["accepted"] == [] and item["made_from"]["reads"]
    assert item["checks"][0]["result"] == "verified" and item["record"]
    assert item["files"] == []                       # only the image was put there
    assert not side.exists()
    assert sorted(p.name for p in (fx.panel / "results").iterdir()) == [
        "panel.panel.plot.provenance.json", "panel.panel.png"]
    assert panel_row(fx.root)["out_of_date"] is False


def test_add_refuses_what_breaks_a_layout_rule(fx, run_json):
    root = str(fx.root)
    code, out = run_json("notebook", "run", "01-tiles", "--runbook", root)
    assert code == 0, out
    # a needed file under results/ that no notebook makes
    cells = panel_cells()
    cells[1] = cells[1].replace('"../../common/01-tiles/results/tiles.b.png",',
                                '"../../common/01-tiles/results/tiles.b.png",\n'
                                '        "../../common/01-tiles/results/by-hand.tsv",')
    NB.write_nb(fx.panel_nb, cells)
    code, out = run_json("figures", "add", "--item", "01-panel", "--runbook", root)
    assert code == 4 and "which no notebook makes" in out["message"], out
    assert len(out["result"]["problems"]) == 1 and "by-hand.tsv" in out["result"]["problems"][0]
    assert not (fx.panel / "item.json").exists() and not (fx.panel / "cache" / "rebuilt").exists()
    # an Item folder that is not there, and one of the earlier layout options
    code, out = run_json("figures", "add", "--item", "nope", "--runbook", root)
    assert code == 4 and "notebook new --item" in out["message"]
    code, out = run_json("figures", "add", "--item", "01-panel", "--max-data-mb", "5", "--runbook", root)
    assert code == 4 and out["message"] == N.MAX_DATA_LINE
    # an image path in this layout: tests/test_items_add_image.py
    code, out = run_json("figures", "add", "--runbook", root)
    assert code == 2


def test_differs_then_accept_and_a_stale_common_result(fx, run_json):
    root = added(fx, run_json)
    kept = (fx.root / NB.PANEL_PNG).read_bytes()
    # another title in the item notebook: the rebuild differs; results/ is not touched
    NB.write_nb(fx.panel_nb, panel_cells("a,c"))
    code, out = run_json("figures", "verify", "01-panel", "--runbook", root)
    assert code == 4 and "not verified" in out["message"], out
    got = out["result"]["items"][0]
    assert got["result"] == "differs" and got["pixels_differ"] > 0
    assert got["side_by_side"] == "review/01-panel.differences.png" and (fx.root / got["side_by_side"]).is_file()
    assert (fx.root / NB.PANEL_PNG).read_bytes() == kept
    assert got["out_of_date"] is True and "edited" in got["out_of_date_reason"]
    item = item_json(fx)
    assert item["status"] == "differs" and item["checks"][-1]["result"] == "differs"
    assert item["image"]["sha256"] == I.tools.sha256_file(fx.root / NB.PANEL_PNG)
    code, out = run_json("figures", "items", "--runbook", root)
    assert out["result"]["items"][0]["status"] == "differs" and out["result"]["items"][0]["out_of_date"] is True
    assert any("its rebuild differs" in w for w in out["result"]["warnings"])
    assert any("out of date" in w for w in out["result"]["warnings"])
    # accept makes it verified, with the new image
    code, out = run_json("figures", "accept", "01-panel", "--runbook", root)
    assert code == 0 and out["result"]["changed"] is True, out
    assert (fx.root / NB.PANEL_PNG).read_bytes() != kept
    item = item_json(fx)
    assert item["status"] == "verified" and len(item["accepted"]) == 2
    assert not (fx.root / "review" / "01-panel.differences.png").exists()
    assert panel_row(fx.root)["out_of_date"] is False
    code, out = run_json("figures", "verify", "01-panel", "--runbook", root)
    assert code == 0 and out["result"]["items"][0]["pixels_differ"] == 0

    # a common result that is stale (its step was edited and not run): nothing runs, the message names it
    NB.write_nb(fx.tiles_nb, tiles_cells(seed=7))
    run_before, item = NB.read_runfile(fx.panel_nb), item_json(fx)
    code, out = run_json("figures", "verify", "01-panel", "--runbook", root)
    assert code == 4, out
    got = out["result"]["items"][0]
    assert got["result"] == "not-run" and [r["notebook"] for r in got["rerun"]] == [TILES]
    assert f"cartoagent notebook run {TILES}" in got["message"] and "--from-source" in got["message"]
    assert NB.read_runfile(fx.panel_nb) == run_before and len(item_json(fx)["checks"]) == len(item["checks"])
    # --from-source runs the notebooks it needs first; the tiles are other tiles now, so the image differs
    code, out = run_json("figures", "verify", "01-panel", "--from-source", "--runbook", root)
    assert code == 4, out
    got = out["result"]["items"][0]
    assert got["result"] == "differs" and got["common"] == "re-run"
    assert NB.read_runfile(fx.tiles_nb)["clean"]["ok"] is True
    assert [n["run_clean"] for n in S.judge(fx.root)["notebooks"] if n["notebook"] == TILES] == [True]


def test_a_run_after_an_input_change_does_not_look_up_to_date(fx, run_json):
    root = added(fx, run_json)
    kept = (fx.root / NB.PANEL_PNG).read_bytes()
    # the tiles are made again with another seed, then the item notebook is run (not through figures verify)
    NB.write_nb(fx.tiles_nb, tiles_cells(seed=2))
    code, out = run_json("notebook", "run", "01-tiles", "01-panel", "--runbook", root)
    assert code == 0, out
    assert (fx.root / NB.PANEL_PNG).read_bytes() == kept             # the kept image stayed
    assert (fx.root / REBUILT_PNG).read_bytes() != kept              # the new one is in cache/rebuilt/
    row = panel_row(fx.root)
    assert "input-changed" in row["categories"] and row["out_of_date"] is True
    code, out = run_json("figures", "items", "--runbook", root)
    got = out["result"]["items"][0]
    assert got["status"] == "verified" and got["out_of_date"] is True          # both can be true
    assert NB.TILE_A in got["out_of_date_reason"]
    assert any("01-panel: out of date" in w for w in out["result"]["warnings"])
    # the rebuild is from the inputs as they are now: it can be accepted ...
    # ... but not after an input changed again
    NB.write_nb(fx.tiles_nb, tiles_cells(seed=3))
    code, out = run_json("notebook", "run", "01-tiles", "--runbook", root)
    assert code == 0, out
    code, out = run_json("figures", "accept", "01-panel", "--runbook", root)
    assert code == 4 and "rebuild first: cartoagent figures verify 01-panel" in out["message"], out
    assert (fx.root / NB.PANEL_PNG).read_bytes() == kept and len(item_json(fx)["accepted"]) == 1
    # and not after the notebook was edited
    NB.write_nb(fx.panel_nb, panel_cells("x,y"))
    code, out = run_json("figures", "accept", "01-panel", "--runbook", root)
    assert code == 4 and "edited" in out["message"]


def test_a_step_that_needs_a_decision_passes_through_verify(fx, run_json):
    root = added(fx, run_json)
    (fx.panel / "scripts" / "stop.py").write_text(STOP_SCRIPT)
    NB.write_nb(fx.panel_nb, NB.PANEL_CELLS[:2] + ['nb.script("scripts/stop.py", out="cache/x")']
                + NB.PANEL_CELLS[2:])
    before = item_json(fx)
    code, out = run_json("figures", "verify", "01-panel", "--runbook", root)
    assert code == 3 and out["choices"] == ["--sample a", "--sample b"], out
    got = out["result"]["items"][0]
    assert got["result"] == "stopped" and "say which one" in got["message"]
    assert got["choices"] == ["--sample a", "--sample b"]
    after = item_json(fx)
    assert after["status"] == before["status"] == "verified" and after["checks"] == before["checks"]
    # a notebook whose code fails: failed, exit 4, recorded
    NB.write_nb(fx.panel_nb, NB.PANEL_CELLS[:2] + ["rows = [1]\nrows[5]"])
    code, out = run_json("figures", "verify", "01-panel", "--runbook", root)
    assert code == 4 and out["result"]["items"][0]["result"] == "failed"
    assert "IndexError" in out["result"]["items"][0]["message"] and item_json(fx)["status"] == "failed"


def test_options_of_the_earlier_layout_answer_with_one_line(fx, run_json):
    root = added(fx, run_json)
    code, out = run_json("figures", "verify", "01-panel", "--recompute", "--runbook", root)
    assert code == 4 and out["message"] == N.RECOMPUTE_LINE
    code, out = run_json("figures", "verify", "--keep", str(fx.root / "scratch"), "--runbook", root)
    assert code == 4 and out["message"] == N.KEEP_LINE and not (fx.root / "scratch").exists()
    with pytest.raises(I.UserFixableError, match="--recompute is for an Item folder of the earlier layout"):
        I.verify(fx.root, "01-panel", recompute=True)


def test_rename_refresh_collect_remove(fx, run_json, tmp_path):
    root = added(fx, run_json)
    code, out = run_json("figures", "rename", "01-panel", "01-tiles-panel", "--runbook", root)
    assert code == 0, out
    new = fx.root / "items" / "01-tiles-panel"
    assert not fx.panel.exists() and (new / "notebooks" / "01-tiles-panel.ipynb").is_file()
    assert (new / "notebooks" / "01-tiles-panel.run.json").is_file()
    item = json.loads((new / "item.json").read_text())
    assert item["name"] == "01-tiles-panel" and item["notebook"] == "notebooks/01-tiles-panel.ipynb"
    assert item["status"] == "verified" and item["renamed"][0]["from"] == "01-panel"
    assert item["image"]["file"] == "results/panel.panel.png"         # result files keep their names
    assert "notebooks/01-tiles-panel.ipynb" in (new / "rebuild.sh").read_text()
    # its cache folder got the new name too, the item's link leads there, and the run file names it there
    assert not (fx.root / "cache" / "items" / "01-panel").exists()
    assert (fx.root / "cache" / "items" / "01-tiles-panel" / "rebuilt" / "panel.panel.png").is_file()
    assert os.readlink(new / "cache") == "../../cache/items/01-tiles-panel"
    writes = [w["path"] for s in NB.read_runfile(new / "notebooks" / "01-tiles-panel.ipynb")["steps"]
              for w in s["writes"]]
    assert "cache/items/01-tiles-panel/rebuilt/panel.panel.png" in writes
    assert yaml.safe_load((fx.root / "figures.yaml").read_text())["items"] == [
        {"name": "01-tiles-panel", "image": "items/01-tiles-panel/results/panel.panel.png"}]
    # it stays verified and up to date without a run, and verifies again
    row = next(r for r in S.judge(fx.root)["notebooks"] if r["unit"] == "items/01-tiles-panel")
    assert row["categories"] == ["up-to-date"] and row["out_of_date"] is False, row["why"]
    code, out = run_json("figures", "verify", "01-tiles-panel", "--runbook", root)
    assert code == 0 and out["result"]["items"][0]["pixels_differ"] == 0, out
    # refresh writes rebuild.sh again and keeps the hashes
    (new / "rebuild.sh").write_text("edited\n")
    code, out = run_json("figures", "refresh", "--runbook", root)
    assert code == 0 and out["result"]["refreshed"] == ["01-tiles-panel"]
    again = json.loads((new / "item.json").read_text())
    assert (new / "rebuild.sh").read_text() == N.render_script(again)
    assert again["image"] == item["image"] and again["files"] == item["files"]
    assert not list(new.glob("*.reproduce.md"))
    # collect: copies and a table; the items are not changed
    dest = tmp_path / "out"
    code, out = run_json("figures", "collect", "-o", str(dest), "--runbook", root)
    assert code == 0, out
    assert out["result"]["files"] == 3 and (dest / "01-tiles-panel" / "panel.panel.png").is_file()
    assert (dest / "items.tsv").read_text().splitlines() == [
        "name\tfigure\tstate\tout_of_date\tfiles",
        "01-tiles-panel\t\tverified\tno\t01-tiles-panel/panel.panel.pdf,01-tiles-panel/panel.panel.plot."
        "provenance.json,01-tiles-panel/panel.panel.png"]
    code, out = run_json("figures", "collect", "-o", str(tmp_path / "flat"), "--flat", "--runbook", root)
    assert code == 0 and (tmp_path / "flat" / "01-tiles-panel.panel.panel.png").is_file()
    # a dry run of rename, refresh and remove changes nothing
    before = {p.relative_to(new).as_posix(): p.read_bytes() for p in sorted(new.rglob("*")) if p.is_file()}
    listed = (fx.root / "figures.yaml").read_text()
    code, out = run_json("--dry-run", "figures", "rename", "01-tiles-panel", "01-other", "--runbook", root)
    assert code == 0 and out["result"]["dry_run"] is True
    code, out = run_json("--dry-run", "figures", "refresh", "--runbook", root)
    assert code == 0 and out["result"]["refreshed"] == []
    code, out = run_json("--dry-run", "figures", "remove", "01-tiles-panel", "--runbook", root)
    assert code == 0 and out["result"]["dry_run"] is True and out["result"]["notebook_layout"] is True
    assert out["result"]["would_remove"].endswith("items/01-tiles-panel")
    assert before == {p.relative_to(new).as_posix(): p.read_bytes() for p in sorted(new.rglob("*")) if p.is_file()}
    assert (fx.root / "figures.yaml").read_text() == listed and not (fx.root / "items" / "01-other").exists()
    code, out = run_json("--dry-run", "figures", "remove", "no-such-item", "--runbook", root)
    assert code == 4
    # remove deletes the folder, notebook included, and the manifest entry
    code, out = run_json("figures", "remove", "01-tiles-panel", "--runbook", root)
    assert code == 0 and not new.exists()
    assert not (fx.root / "cache" / "items" / "01-tiles-panel").exists()       # its cache folder went with it
    assert yaml.safe_load((fx.root / "figures.yaml").read_text())["items"] == []
    code, out = run_json("figures", "accept", "01-tiles-panel", "--runbook", root)
    assert code == 4


def test_a_run_that_stops_half_way_leaves_the_kept_files(fx, run_json):
    root = added(fx, run_json)
    kept = {p.name: p.read_bytes() for p in (fx.panel / "results").iterdir()}
    # a step writes the image, then the notebook fails
    NB.write_nb(fx.panel_nb, NB.PANEL_CELLS + ["rows = [1]\nrows[5]"])
    res = N.run_item(fx.root, fx.panel_nb)
    assert res["ok"] is False and (fx.root / REBUILT_PNG).is_file()
    assert {p.name: p.read_bytes() for p in (fx.panel / "results").iterdir()} == kept
    assert not (fx.panel / "cache" / "rebuilt" / N.KEPT_COPY).exists()
    # a copy left by a run that was stopped from outside is put back before the next run
    copy = fx.panel / "cache" / "rebuilt" / N.KEPT_COPY
    (copy / "files").mkdir(parents=True)
    for name, data in kept.items():
        (copy / "files" / name).write_bytes(data)
    (copy / "files.json").write_text(json.dumps({n: [I.tools.sha256_file(fx.panel / "results" / n), 0]
                                                 for n in kept}))
    (fx.root / NB.PANEL_PNG).write_bytes(b"left by the stopped run")
    NB.write_nb(fx.panel_nb, NB.PANEL_CELLS)
    res = N.run_item(fx.root, fx.panel_nb)
    assert res["ok"] is True
    assert {p.name: p.read_bytes() for p in (fx.panel / "results").iterdir()} == kept


def test_a_kept_image_replaced_without_accept_is_never_taken_as_verified(fx, run_json):
    root = added(fx, run_json)
    before = item_json(fx)
    # the notebook is edited and its step is run by hand, which writes over results/
    NB.write_nb(fx.panel_nb, panel_cells("a,c"))
    code, out = run_json("notebook", "run", "01-panel", "--cells", str(NB.PANEL_STEP), "--runbook", root)
    assert code == 0, out
    if I.pixel_digest(fx.root / NB.PANEL_PNG)[0] == before["image"]["pixel_sha256"]:
        # the cell helper sends an item's results/ to cache/rebuilt/ by now: replace the image by hand instead
        shutil.copyfile(fx.root / REBUILT_PNG, fx.root / NB.PANEL_PNG)
    replaced = (fx.root / NB.PANEL_PNG).read_bytes()
    # judged from disk, before any check
    code, out = run_json("figures", "items", "--runbook", root)
    row = out["result"]["items"][0]
    assert row["status"] == "kept-changed" and "replaced without `figures accept`" in row["kept_changed"]
    assert any("01-panel" in w and "figures accept" in w for w in out["result"]["warnings"])
    # verify: exit 4, names the file and the two ways out, and what the image was made from stays
    code, out = run_json("figures", "verify", "01-panel", "--runbook", root)
    assert code == 4 and "01-panel (kept-changed)" in out["message"], out
    got = out["result"]["items"][0]
    assert got["result"] == "kept-changed" and got["pixels_differ"] is None
    assert NB.PANEL_PNG in got["message"] and "notebook backup --restore" in got["message"]
    assert "cartoagent figures accept 01-panel" in got["message"]
    after = item_json(fx)
    assert after["status"] == "kept-changed" and after["checks"][-1]["result"] == "kept-changed"
    assert after["image"] == before["image"] and after["made_from"] == before["made_from"]
    assert (fx.root / NB.PANEL_PNG).read_bytes() == replaced               # verify changed nothing in results/
    # the same pixels in another file (saved again) are the same image
    assert N.kept_changed(fx.panel, dict(before, image=dict(before["image"], sha256="0" * 64,
                                                            pixel_sha256=I.pixel_digest(fx.root / NB.PANEL_PNG)[0]))) is None
    # one way out: on the user's word, the rebuild becomes the kept image
    code, out = run_json("figures", "accept", "01-panel", "--runbook", root)
    assert code == 0 and out["result"]["changed"] is True, out
    code, out = run_json("figures", "verify", "01-panel", "--runbook", root)
    assert code == 0 and out["result"]["items"][0]["result"] == "verified"
    code, out = run_json("figures", "items", "--runbook", root)
    assert out["result"]["items"][0]["status"] == "verified" and "kept_changed" not in out["result"]["items"][0]
    # the other way out: the kept image is put back
    kept = (fx.root / NB.PANEL_PNG).read_bytes()
    shutil.copyfile(fx.root / NB.TILE_A, fx.root / NB.PANEL_PNG)
    code, out = run_json("figures", "verify", "01-panel", "--runbook", root)
    assert code == 4 and out["result"]["items"][0]["result"] == "kept-changed"
    (fx.root / NB.PANEL_PNG).write_bytes(kept)
    code, out = run_json("figures", "verify", "01-panel", "--runbook", root)
    assert code == 0 and item_json(fx)["status"] == "verified"


def test_files_of_a_stopped_run_are_put_back_before_they_are_read(fx, run_json, tmp_path):
    import os
    root = added(fx, run_json)
    kept = {p.name: p.read_bytes() for p in (fx.panel / "results").iterdir()}
    copy = fx.panel / "cache" / "rebuilt" / N.KEPT_COPY

    def stopped_run(pid=None):
        (copy / "files").mkdir(parents=True)
        for name, data in kept.items():
            (copy / "files" / name).write_bytes(data)
        if pid:
            (copy / "pid").write_text(f"{pid}\n")
        (copy / "files.json").write_text(json.dumps({n: [I.tools.sha256_file(fx.panel / "results" / n), 0]
                                                     for n in kept}))
        (fx.root / NB.PANEL_PNG).write_bytes((fx.root / NB.TILE_A).read_bytes())

    # a run that is still going in another process: nothing is moved, the commands say so
    stopped_run(pid=os.getppid())
    code, out = run_json("figures", "items", "--runbook", root)
    assert out["result"]["items"][0]["status"] == "kept-changed"
    assert "going on or was stopped" in out["result"]["items"][0]["kept_changed"]
    for cmd in (("accept", "01-panel"), ("refresh", "01-panel"), ("collect", "-o", str(tmp_path / "no"))):
        code, out = run_json("figures", *cmd, "--runbook", root)
        assert code == 4 and "a run of its notebook is going on" in out["message"], out
    code, out = run_json("figures", "verify", "01-panel", "--runbook", root)
    assert code == 4 and "going on" in out["result"]["items"][0]["message"]
    assert copy.is_dir() and (fx.root / NB.PANEL_PNG).read_bytes() == (fx.root / NB.TILE_A).read_bytes()
    # a run that was stopped (its process is gone): collect puts the kept files back first
    (copy / "pid").unlink()
    code, out = run_json("figures", "collect", "-o", str(tmp_path / "out"), "--runbook", root)
    assert code == 0, out
    assert not copy.exists()
    assert {p.name: p.read_bytes() for p in (fx.panel / "results").iterdir()} == kept
    assert (tmp_path / "out" / "01-panel" / "panel.panel.png").read_bytes() == kept["panel.panel.png"]
    # and so do refresh and accept (accept then refuses: the rebuild is not the file the run wrote)
    shutil.rmtree(copy.parent / "files", ignore_errors=True)
    stopped_run()
    code, out = run_json("figures", "refresh", "01-panel", "--runbook", root)
    assert code == 0 and {p.name: p.read_bytes() for p in (fx.panel / "results").iterdir()} == kept
    stopped_run()
    code, out = run_json("figures", "accept", "01-panel", "--runbook", root)
    assert code == 4 and "rebuild first" in out["message"], out
    assert {p.name: p.read_bytes() for p in (fx.panel / "results").iterdir()} == kept
    code, out = run_json("figures", "verify", "01-panel", "--runbook", root)
    assert code == 0, out


def test_a_summary_page_marks_a_notebook_item(fx, run_json):
    root = added(fx, run_json)
    summary = fx.root / "summary"
    summary.mkdir(exist_ok=True)
    Image.new("RGB", (6, 6)).save(summary / "other.png")                   # not a display item
    Image.open(fx.root / NB.PANEL_PNG).save(summary / "copy.webp", lossless=True)      # the kept image, as WebP
    items = I.list_items(fx.root)
    assert I.item_for_image(fx.root, summary / "other.png", items) is None
    for shown in (fx.root / NB.PANEL_PNG, summary / "copy.webp"):
        found = I.item_for_image(fx.root, shown, items)
        assert found["name"] == "01-panel" and I.image_matches(found, shown)
    assert I.mark_text(items[0]) == "display item 01-panel: verified"          # accepted, not yet checked again
    assert I._cmd("verify", items[0]) == "cartoagent figures verify 01-panel"
    spec = {"title": "t", "runbook": "toy", "round": 1, "date": "2026-11-10", "summary": "s",
            "items": [{"id": "other", "kind": "image", "path": "summary/other.png"},
                      {"id": "kept", "kind": "image", "path": NB.PANEL_PNG},
                      {"id": "copy", "kind": "image", "path": "summary/copy.webp"}]}
    (summary / "report.yaml").write_text(yaml.safe_dump(spec))
    code, out = run_json("report", "check", "--runbook", root)
    assert code == 0, out
    code, out = run_json("report", "build", "--runbook", root, "--no-cdn", "--no-history")
    assert code == 0, out
    html = Path(out["result"]["html"]).read_text()
    assert html.count("display item 01-panel: verified") >= 2
    # an item that is not verified is marked so
    item = item_json(fx)
    item["status"] = "differs"
    (fx.panel / "item.json").write_text(json.dumps(item))
    code, out = run_json("report", "check", "--runbook", root)
    assert code == 0, out
    assert I.mark_text(I.list_items(fx.root)[0]).startswith("display item 01-panel: differs")


def test_a_notebook_item_drawn_again_points_to_verify_then_accept(fx, run_json, monkeypatch):
    """The Summary warning for an image that is no longer the item's kept image: an item made by its own notebook
    has no source image to add again, so the way out is `figures verify`, then `figures accept`."""
    from cartoagent.report import spec as SP
    added(fx, run_json)
    (fx.root / "summary").mkdir(exist_ok=True)
    Image.new("RGB", (6, 6), (9, 9, 9)).save(fx.root / "summary" / "again.png")
    (item,) = I.list_items(fx.root)
    assert item["format_version"] == 2 and "source" not in item
    monkeypatch.setattr(I, "item_for_image", lambda base, p, items=None: item)
    monkeypatch.setattr(I, "image_matches", lambda d, p: False)

    class Shown:
        base = fx.root
        items = [{"id": "again", "kind": "image", "path": "summary/again.png"}]
        resolve = staticmethod(lambda img: fx.root / img)

    pr = SP.Problems()
    SP._warn_display_items(Shown, pr)
    (line,) = pr.warnings
    assert "drawn again after it became display item 01-panel" in line
    assert "`cartoagent figures verify 01-panel`" in line and "`cartoagent figures accept 01-panel`" in line
    assert line.index("figures verify") < line.index("figures accept")
    assert "None" not in line and "figures add" not in line and "figures remove" not in line


def test_add_refuses_an_item_that_reads_another_item_or_draws_in_free_code(fx, run_json):
    root = str(fx.root)
    code, out = run_json("notebook", "run", "01-tiles", "--runbook", root)
    assert code == 0, out
    # it reads a file of another item
    cells = panel_cells()
    cells[1] = cells[1].replace('"../../common/01-tiles/results/tiles.b.png",',
                                '"../../common/01-tiles/results/tiles.b.png",\n'
                                '        "../../items/02-other/results/other.png",')
    NB.write_nb(fx.panel_nb, cells)
    code, out = run_json("figures", "add", "--item", "01-panel", "--runbook", root)
    assert code == 4 and "it reads another item" in out["message"], out
    assert any("02-other" in p for p in out["result"]["problems"])
    assert not (fx.panel / "item.json").exists() and not (fx.panel / "cache" / "rebuilt").exists()
    # its image is written by Free cell code, not by a step
    NB.write_nb(fx.panel_nb, [
        'from cartoagent.nb import notebook\n\nnb = notebook(needs=[], makes=["results/panel.panel.png"])',
        'from PIL import Image\n\nImage.new("RGB", (4, 4)).save("results/panel.panel.png")'])
    code, out = run_json("figures", "add", "--item", "01-panel", "--runbook", root)
    assert code == 4 and "written by Free cell code" in out["message"], out
    assert out["result"]["problems"] == [
        "results/panel.panel.png: it is written by Free cell code; a display item's image is written by a step "
        "(nb.step or nb.script)"]
    assert not (fx.panel / "item.json").exists() and not (fx.root / "figures.yaml").exists()
    assert not (fx.root / NB.PANEL_PNG).exists()                     # results/ is as it was: empty


def test_from_source_verifies_and_runs_each_needed_notebook_once(fx, run_json, monkeypatch):
    root = added(fx, run_json)
    code, out = run_json("figures", "verify", "01-panel", "--from-source", "--runbook", root)
    assert code == 0, out
    got = out["result"]["items"][0]
    assert got["result"] == "verified" and got["pixels_differ"] == 0 and got["common"] == "re-run"
    assert item_json(fx)["checks"][-1]["common"] == "re-run"
    # the items of one command share the runs of the notebooks they need
    from cartoagent.notebook import runner
    ran, real = [], runner.run_clean

    def counted(notebook, **kw):
        ran.append(Path(notebook).name)
        return real(notebook, **kw)

    monkeypatch.setattr(runner, "run_clean", counted)
    session = {}
    for _ in range(2):
        assert N.verify(fx.root, "01-panel", from_source=True, session=session)["result"] == "verified"
    assert ran.count("01-tiles.ipynb") == 1 and ran.count("01-panel.ipynb") == 2
    assert list(session["ran"]) == [TILES]


def test_accept_is_refused_after_a_dataset_change(fx, run_json):
    root = added(fx, run_json)
    kept = (fx.root / NB.PANEL_PNG).read_bytes()
    run = NB.read_runfile(fx.panel_nb)
    run["steps"][0]["datasets"] = [{"alias": "kid", "sha256": "0" * 64}]      # the Dataset as the run read it
    fx.panel_nb.with_name("01-panel.run.json").write_text(json.dumps(run))
    code, out = run_json("figures", "accept", "01-panel", "--runbook", root)
    assert code == 4 and "the Dataset kid changed since the run" in out["message"], out
    assert "rebuild first: cartoagent figures verify 01-panel" in out["message"]
    assert (fx.root / NB.PANEL_PNG).read_bytes() == kept and len(item_json(fx)["accepted"]) == 1


def test_refresh_after_the_image_got_another_name(fx, run_json):
    root = added(fx, run_json)
    cells = [c.replace("results/panel", "results/fig") if isinstance(c, str) else c for c in NB.PANEL_CELLS]
    NB.write_nb(fx.panel_nb, cells)
    code, out = run_json("figures", "refresh", "01-panel", "--runbook", root)
    assert code == 0, out
    item = item_json(fx)
    assert item["image"] == {"file": "results/fig.panel.png"} and item["status"] == "unchecked"
    assert item["files"] == [] and len(item["accepted"]) == 1
    code, out = run_json("figures", "items", "--runbook", root)
    assert out["result"]["items"][0]["status"] == "unchecked"
    assert out["result"]["items"][0]["image"] == "items/01-panel/results/fig.panel.png"


def test_a_runbook_with_items_of_both_layouts(fx, run_json, monkeypatch, tmp_path):
    from cartoagent.commands import figures as G
    old = EARLIER / "items" / "glom_05-panel"
    assert (old / "item.json").is_file() and not N.is_v2(old)
    root = added(fx, run_json)
    shutil.copytree(old, fx.root / "items" / "glom_05-panel")
    for cmd in ("items", "status"):
        if cmd == "status":
            (fx.root / "figures.yaml").write_text((fx.root / "figures.yaml").read_text() + "figures: []\n")
        code, out = run_json("figures", cmd, "--runbook", root)
        assert code == 0, out
        rows = {r["name"]: r for r in out["result"]["items"]}
        assert list(rows) == ["01-panel", "glom_05-panel"]
        assert rows["01-panel"]["out_of_date"] is False and "out_of_date" not in rows["glom_05-panel"]
    # the table: one more column, empty for the item of the earlier layout
    table = G._items_table(list(rows.values())).splitlines()
    assert table[0] == "| item | figure | state | last check | image | out of date |"
    assert table[1] == "|---|---|---|---|---|---|"
    assert table[2].startswith("| 01-panel |  | verified | ") and table[2].endswith(f"| {NB.PANEL_PNG} | |")
    assert table[3].startswith("| glom_05-panel |") and table[3].endswith(" | |")
    late = dict(rows["01-panel"], out_of_date=True, out_of_date_reason="the notebook was edited")
    assert G._items_table([late]).splitlines()[2].endswith(f"| {NB.PANEL_PNG} | the notebook was edited |")
    assert G._items_table([rows["glom_05-panel"]]).splitlines()[0] == "| item | figure | state | last check | image |"
    # an option of the earlier layout with both kinds named: one line for the notebook item, the other is rebuilt
    seen, real = [], I.subprocess.run

    def fake(cmd, *a, **k):              # only the rebuild itself is stood in for
        if list(cmd[:2]) != ["bash", "rebuild.sh"]:
            return real(cmd, *a, **k)
        seen.append(k["cwd"])
        return I.subprocess.CompletedProcess(cmd, 1, "", "stopped by the test")

    monkeypatch.setattr(I.subprocess, "run", fake)
    checks = len(item_json(fx)["checks"])
    code, out = run_json("figures", "verify", "01-panel", "glom_05-panel", "--keep", str(tmp_path / "scratch"),
                         "--runbook", root)
    assert code == 4, out
    got = {r["name"]: r for r in out["result"]["items"]}
    assert got["01-panel"]["result"] == "failed" and got["01-panel"]["message"] == N.KEEP_LINE
    assert got["glom_05-panel"]["result"] == "failed" and len(seen) == 1
    assert str(seen[0]).startswith(str(tmp_path / "scratch" / "verify"))
    assert len(item_json(fx)["checks"]) == checks and item_json(fx)["status"] == "verified"


# ================================================================ the earlier layout is handled as before

@pytest.fixture
def kidney(tmp_path):
    """A copy of the two Item folders of the earlier layout (format 1) with their manifest."""
    assert (EARLIER / "items" / "glom_05-panel" / "item.json").is_file()
    rb = tmp_path / "compare-models-kidney"
    shutil.copytree(EARLIER / "items", rb / "items")
    for name in ("figures.yaml", "runbook.yaml"):
        shutil.copyfile(EARLIER / name, rb / name)
    return rb


def _tree(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


@pytest.mark.parametrize("with_common", [False, True])
def test_items_of_the_earlier_layout_are_handled_as_before(kidney, run_json, monkeypatch, with_common):
    if with_common:                      # the Runbook counts as notebook layout; its old items do not change
        (kidney / "common" / "01-regions" / "notebooks").mkdir(parents=True)
    names = sorted(p.name for p in (kidney / "items").iterdir())
    assert all(not N.is_v2(kidney / "items" / n) for n in names) and N.has_old_items(kidney)
    before = _tree(kidney / "items")
    # the rows have exactly the keys they had
    code, out = run_json("figures", "items", "--manifest", str(kidney))
    assert code == 0, out
    rows = out["result"]["items"]
    assert [r["name"] for r in rows] == names
    assert all(set(r) == {"name", "figure", "number", "status", "checked", "pixels_differ", "image", "folder"}
               for r in rows)
    for r in rows:
        old = json.loads((kidney / "items" / r["name"] / "item.json").read_text())
        assert r["status"] == old["status"] and r["image"] == old["source"]["image"]
    # refresh writes the note and rebuild.sh from item.json again: the same bytes as in the repository
    code, out = run_json("figures", "refresh", "--manifest", str(kidney))
    assert code == 0 and out["result"]["refreshed"] == names
    assert _tree(kidney / "items") == before
    # verify goes to the code of the earlier layout, with its options
    seen = []
    monkeypatch.setattr(N, "verify", lambda *a, **k: pytest.fail("the notebook code was called"))
    real = I.subprocess.run

    def fake(cmd, *a, **k):              # only the rebuild itself is stood in for
        if list(cmd[:2]) != ["bash", "rebuild.sh"]:
            return real(cmd, *a, **k)
        seen.append((cmd, k["cwd"]))
        return I.subprocess.CompletedProcess(cmd, 1, "", "stopped by the test")

    monkeypatch.setattr(I.subprocess, "run", fake)
    code, out = run_json("figures", "verify", "--manifest", str(kidney), "glom_05-panel", "--from-source",
                         "--keep", str(kidney.parent / "scratch"))
    assert code == 0 and out["result"]["items"][0]["result"] == "failed"         # warns, never blocks: as before
    assert seen and seen[0][0] == ["bash", "rebuild.sh", "--from-source"]
    assert str(seen[0][1]).startswith(str(kidney.parent / "scratch" / "verify"))
    monkeypatch.undo()
    # rename and remove, the old way
    shutil.rmtree(kidney / "items")
    shutil.copytree(EARLIER / "items", kidney / "items")
    code, out = run_json("figures", "rename", "--manifest", str(kidney), "glom_05-zoom", "zoom")
    assert code == 0 and (kidney / "items" / "zoom" / "zoom.reproduce.md").is_file()
    assert json.loads((kidney / "items" / "zoom" / "item.json").read_text())["format_version"] == 1
    code, out = run_json("figures", "remove", "--manifest", str(kidney), "zoom")
    assert code == 0 and "image_kept" in out["result"] and out["result"]["image_kept"]
    # an image path still goes to the tracing code of the earlier layout (here: no Record to trace)
    Image.new("RGB", (4, 4)).save(kidney / "loose.png")
    code, out = run_json("figures", "add", "--manifest", str(kidney), str(kidney / "loose.png"))
    assert code == 4 and "cannot be traced" in out["message"], out
    # accept and collect are for the notebook layout
    code, out = run_json("figures", "accept", "--manifest", str(kidney), "glom_05-panel")
    assert code == 4 and "earlier layout" in out["message"]
    # the manifest's outputs stay in results/figures while that folder is there
    (kidney / "results" / "figures").mkdir(parents=True)
    assert F.out_dir(F.load(kidney / "figures.yaml")) == kidney.resolve() / "results" / "figures"
