"""The answer of the commands that need the cache, on a copy of a Runbook that came without it (ADR 0021):
`figures review`, `figures accept`, `notebook run` (with --cells, or a run that reads a cache file it does not
make) and `report recheck` each say that the cache was not copied and to do this on the computer that ran the
notebooks, write nothing and offer no re-run. The copy is made by deleting <runbook>/cache and the units'
links from a synthetic Runbook; no notebook session, no network."""

import hashlib
import json
import shutil

import pytest

from cartoagent import cli
from cartoagent import notebook as NBK
from cartoagent.notebook import layout
from cartoagent.report import shapes
from helpers import notebooks as NB
from helpers import summary as SM

NOT_COPIED = "was not copied with it"
WHERE = "Do this on the computer that ran the notebooks."
PANEL = "items/01-panel/notebooks/01-panel.ipynb"


@pytest.fixture
def run(capsys):
    """Run `cartoagent --json ARGS` in-process: (exit code, the JSON payload)."""
    def _run(*args):
        with pytest.raises(SystemExit) as e:
            cli.main(["--json", *[str(a) for a in args]])
        out = capsys.readouterr().out.strip().splitlines()
        return e.value.code, json.loads(out[-1])
    return _run


@pytest.fixture
def quiet(workspace, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for name in (NBK.ENV_CLEAN_RUN, NBK.ENV_NOTEBOOK, shapes.ENV_COLLECT, "JPY_SESSION_NAME", "CARTOAGENT_RUNBOOK"):
        monkeypatch.delenv(name, raising=False)
    return workspace


def tree(folder):
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def cache_file(root, unit_rel, name, text="x\n"):
    """A file in a unit's cache, written at its real place; returns how a run file names it."""
    p = layout.cache_dir(root / unit_rel) / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return layout.runbook_rel(root, p)


def as_copy_without_cache(root):
    """What `rsync --exclude cache` leaves: no <runbook>/cache and no unit link named cache."""
    shutil.rmtree(root / NBK.CACHE, ignore_errors=True)
    for link in root.glob("*/*/" + NBK.CACHE):
        link.unlink() if link.is_symlink() else shutil.rmtree(link)
    for link in root.glob("summary/" + NBK.CACHE):
        link.unlink() if link.is_symlink() else shutil.rmtree(link)
    assert layout.copy_has_no_cache(root)


def said_not_copied(code, out, doing):
    assert code == 4, out
    msg = out["message"]
    assert msg.startswith(f"{doing}: not done on this copy.") and NOT_COPIED in msg and WHERE in msg, msg
    assert "cartoagent notebook run" not in msg and "figures verify" not in msg      # no re-run is offered
    assert out["result"]["cache_not_copied"] is True
    return msg


@pytest.fixture
def toy(quiet):
    """The small notebook Runbook as a personal Runbook: the tiles wrote an intermediate into their cache, the
    panel's step read one from its own cache, and the panel is a display item of the notebook layout."""
    fx = NB.fixture_runbook(quiet / "personal")
    root = fx.root
    raw = cache_file(root, "common/01-tiles", "tiles.raw.tsv")
    NB.write_runfile(fx.tiles_nb, [{"cell": NB.TILES_STEP, "command": "python scripts/tiles.py",
                                    "reads": ["common/01-tiles/scripts/tiles.py"],
                                    "writes": [raw, NB.TILE_A, NB.TILE_B, NB.TILE_TABLE]}])
    (fx.panel / "item.json").write_text(json.dumps({"format": "cartoagent display item", "format_version": 2,
                                                    "name": "01-panel", "notebook": "notebooks/01-panel.ipynb",
                                                    "image": {"file": "results/panel.panel.png"}}))
    return fx


def test_the_one_message(tmp_path):
    root = tmp_path / "rb"
    root.mkdir()
    err = layout.cache_not_copied(root, "figures accept 01-panel", why="the image is in it", more="One more.")
    assert str(err) == ("figures accept 01-panel: not done on this copy. The cache of this Runbook (rb/cache/) was "
                        "not copied with it, and the image is in it. Do this on the computer that ran the "
                        "notebooks. One more.")
    assert err.exit_code == 4 and err.result == {"cache_not_copied": True, "cache": str(root.resolve() / "cache")}


def test_figures_review_keeps_the_page_the_copy_came_with(toy, run):
    root = toy.root
    page = root / "review" / "index.html"
    page.parent.mkdir()
    page.write_text("<p>the page written on the computer that ran the notebooks</p>\n")
    (root / "review/images/01-panel").mkdir(parents=True)
    (root / "review/images/01-panel/panel.panel.png").write_bytes(b"png")
    as_copy_without_cache(root)
    before = tree(root)
    for args in (("figures", "review"), ("--dry-run", "figures", "review")):
        code, out = run(*args, "--runbook", "toy")
        msg = said_not_copied(code, out, "figures review")
        assert f"The review page that came with this copy shows the images as they were when it was written: " \
               f"{page}" in msg
    assert tree(root) == before                                 # the page and its images are as they came
    page.unlink()
    code, out = run("figures", "review", "--runbook", "toy")
    assert "review page" not in said_not_copied(code, out, "figures review")


def test_figures_accept(toy, run):
    root = toy.root
    as_copy_without_cache(root)
    before = tree(root)
    code, out = run("figures", "accept", "01-panel", "--runbook", "toy")
    msg = said_not_copied(code, out, "figures accept 01-panel")
    assert "newest rebuild" in msg and "verify" not in msg
    assert tree(root) == before


def test_with_the_cache_here_nothing_changes(toy, run):
    """The cache is here: figures accept answers as before (its own refusal), not with "not copied"."""
    assert not layout.copy_has_no_cache(toy.root)
    code, out = run("figures", "accept", "01-panel", "--runbook", "toy")
    assert code == 4 and NOT_COPIED not in out["message"]


def test_notebook_run_cells_and_a_run_that_reads_another_units_cache(toy, run):
    root = toy.root
    own = cache_file(root, "items/01-panel", "maps/a.png")
    other = cache_file(root, "common/01-tiles", "tiles.raw.tsv")
    # the panel's step read a file of its own cache that an earlier cell wrote, and one of the tiles' cache
    NB.write_runfile(toy.panel_nb, [
        {"cell": 1, "command": "cartoagent draw", "writes": [own]},
        {"cell": NB.PANEL_STEP, "command": "cartoagent plot panel", "reads": [NB.TILE_A, NB.TILE_B, own],
         "writes": [NB.PANEL_PNG, NB.PANEL_PDF]}])
    as_copy_without_cache(root)
    before = tree(root)
    code, out = run("notebook", "run", "01-panel", "--cells", NB.PANEL_STEP, "--runbook", "toy")
    msg = said_not_copied(code, out, f"notebook run 01-panel --cells {NB.PANEL_STEP}")
    assert f"reads files from it that the chosen cells do not make: {own}" in msg
    assert out["result"]["needs"] == {PANEL: [own]}
    # a clean run makes its own cache files: nothing to refuse for them (a dry run says what it would do)
    code, out = run("--dry-run", "notebook", "run", "01-panel", "--runbook", "toy")
    assert code == 0 and out["result"]["would_run"] == [PANEL], out
    # ... but not a file of another unit's cache
    NB.write_runfile(toy.panel_nb, [{"cell": NB.PANEL_STEP, "command": "cartoagent plot panel",
                                     "reads": [NB.TILE_A, NB.TILE_B, "common/01-tiles/results/tiles.tsv"],
                                     "writes": [NB.PANEL_PNG, NB.PANEL_PDF]}])
    rf = json.loads((root / "items/01-panel/notebooks/01-panel.run.json").read_text())
    rf["steps"][0]["reads"].append({"path": other, "sha256": "0" * 64, "size": 2})
    (root / "items/01-panel/notebooks/01-panel.run.json").write_text(json.dumps(rf))
    assert layout.copy_has_no_cache(root)
    code, out = run("--dry-run", "notebook", "run", "01-panel", "--runbook", "toy")
    msg = said_not_copied(code, out, "notebook run 01-panel")
    assert f"the run does not make: {other}" in msg
    assert {k: v for k, v in tree(root).items() if "01-panel.run.json" not in k} == \
        {k: v for k, v in before.items() if "01-panel.run.json" not in k}
    assert not (root / NBK.CACHE).exists()                      # no log was written


def test_notebook_run_cells_that_read_nothing_from_the_cache_go_on(toy, run):
    root = toy.root
    as_copy_without_cache(root)
    code, out = run("--dry-run", "notebook", "run", "01-tiles", "--cells", NB.TILES_STEP, "--runbook", "toy")
    assert code == 0 and out["result"]["would_run"] == ["common/01-tiles/notebooks/01-tiles.ipynb"], out


def test_a_failed_run_that_stopped_at_a_cache_file_gets_the_same_answer(tmp_path):
    from cartoagent.commands._notebook import run as R
    root = tmp_path / "rb"
    root.mkdir()
    failed = {"ok": False, "notebook": PANEL, "cell_index": 3,
              "message": "FileNotFoundError: [Errno 2] No such file or directory: 'cache/maps/a.png'"}
    err = R._cache_failure(root, failed, [3])
    assert err is not None and str(err).startswith(f"notebook run {PANEL} cell 3 (chosen cells): not done on this "
                                                   "copy.") and "cache/maps/a.png" in str(err)
    assert R._cache_failure(root, dict(failed, message="ValueError: bad value"), None) is None
    assert R._cache_failure(root, dict(failed, message="No such file: results/x.tsv"), None) is None


def test_report_recheck(quiet, run):
    fx = SM.fixture_summary(quiet / "personal")
    root = fx.root
    raw = cache_file(root, "common/01-tiles", "tiles.raw.tsv")
    NB.write_runfile(root / "common/01-tiles/notebooks/01-tiles.ipynb",
                     [{"cell": NB.TILES_STEP, "command": "python scripts/tiles.py",
                       "reads": ["common/01-tiles/scripts/tiles.py"],
                       "writes": [raw, NB.TILE_A, NB.TILE_B, NB.TILE_TABLE]}])
    # with the cache here, but no export yet: the answer of before
    code, out = run("report", "recheck", "--runbook", "toy", "--claim", "c_size", "--note", "Read again.")
    assert code == 4 and "nothing was stored" in out["message"] and NOT_COPIED not in out["message"]
    as_copy_without_cache(root)
    before = tree(root)
    code, out = run("report", "recheck", "--runbook", "toy", "--claim", "c_size", "--note", "Read again.")
    msg = said_not_copied(code, out, "report recheck")
    assert "summary/cache/report.pending.json" in msg and "summary/cache/summary.collected.json" in msg
    assert tree(root) == before
