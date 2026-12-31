"""One walk through the whole notebook layout, with real sessions, on the small notebook Runbook of
tests/helpers/notebooks.py: run everything, keep a display item, check it, change a value in a common notebook,
see what is out of date, run that, see the image differ, accept it, and end clean. Needs the notebook extra. No
network, no Dataset.
"""

import json

import pytest

from cartoagent import items as I
from cartoagent import notebook as NBK
from cartoagent.notebook import status as S
from helpers import notebooks as NB

TILES = "common/01-tiles/notebooks/01-tiles.ipynb"
LOOSE = "common/02-loose/notebooks/02-loose.ipynb"
PANEL = "items/01-panel/notebooks/01-panel.ipynb"
REBUILT_PNG = "cache/items/01-panel/rebuilt/panel.panel.png"
NEW_SEED = 7


@pytest.fixture
def fx(checkout, workspace, monkeypatch):
    """The small notebook Runbook, never run, as a personal Runbook of an isolated Workspace."""
    pytest.importorskip("nbclient")
    pytest.importorskip("ipykernel")
    monkeypatch.chdir(workspace)
    for name in (NBK.ENV_CLEAN_RUN, NBK.ENV_NOTEBOOK, "JPY_SESSION_NAME", "CARTOAGENT_RUNBOOK"):
        monkeypatch.delenv(name, raising=False)
    return NB.fixture_runbook(workspace / "personal", made=False)


def rows(root):
    return {r["notebook"]: r for r in S.judge(root)["notebooks"]}


def item_json(fx):
    return json.loads((fx.panel / "item.json").read_text())


def results(fx):
    """Every file under a results/ folder of the Runbook, with its bytes."""
    return {p.relative_to(fx.root).as_posix(): p.read_bytes()
            for p in sorted(fx.root.glob("*/*/results/*")) if p.is_file()}


@pytest.mark.slow
def test_the_walk_from_a_first_run_to_an_accepted_change(fx, run_json):
    root = str(fx.root)
    at = ("--runbook", root)

    # ---- 1. a Runbook never run: everything that counts is out of date, the exploration notebook too
    before = S.judge(fx.root)
    assert before["clean"] is False
    assert before["run_order"].index(TILES) < before["run_order"].index(PANEL)
    assert all(r["primary"] == "edited" for r in before["notebooks"])

    # ---- 2. run --all: the common notebook, then the item; the exploration notebook is left alone
    code, out = run_json("notebook", "run", "--all", *at)
    assert code == 0, out
    res = out["result"]
    assert [r["notebook"] for r in res["ran"]] == [TILES, PANEL] and all(r["ok"] for r in res["ran"])
    assert res["failed"] == []
    assert [(s["notebook"], s["reason"]) for s in res["skipped"]] == [(LOOSE, "exploration: nothing reads it")]
    assert not (fx.root / NB.LOOSE_TABLE).exists()
    tiles_1 = (fx.root / NB.TILE_A).read_bytes()
    # the tiles are those the script draws from the values in the notebook
    NB.make_tiles(fx.root.parent / "expected", NB.SEED, NB.SIZE)
    assert tiles_1 == (fx.root.parent / "expected.a.png").read_bytes()
    # the item notebook wrote to cache/rebuilt/, never to results/
    assert (fx.root / REBUILT_PNG).is_file() and not (fx.root / NB.PANEL_PNG).exists()

    # ---- 3. the panel becomes a display item: add asks, the first image enters on accept
    code, out = run_json("figures", "add", "--item", "01-panel", *at)
    assert code == 3 and out["choices"] == ["figures accept 01-panel"], out
    code, out = run_json("figures", "accept", "01-panel", *at)
    assert code == 0 and out["result"]["status"] == "verified", out
    image_1 = (fx.root / NB.PANEL_PNG).read_bytes()
    assert len(item_json(fx)["accepted"]) == 1

    # ---- 4. status: clean. The exploration notebook does not count for that, but it was never run, and no
    # notebook may be handed over without the outputs of a run: the one command runs it, and nothing else
    code, out = run_json("notebook", "status", "--strict", *at)
    assert code == 4 and out["result"]["clean"] is True, out
    assert out["result"]["hand_over"]["no_outputs"] == [LOOSE]
    code, out = run_json("notebook", "run", "--out-of-date", "--all", *at)
    assert code == 0 and [r["notebook"] for r in out["result"]["ran"]] == [LOOSE], out
    code, out = run_json("notebook", "status", "--strict", *at)
    assert code == 0, out
    st = out["result"]
    assert st["clean"] is True
    by = {r["notebook"]: r for r in st["notebooks"]}
    for nb in (TILES, PANEL):
        assert by[nb]["categories"] == ["up-to-date"] and by[nb]["out_of_date"] is False, by[nb]["why"]
        assert by[nb]["run_clean"] is True
    assert by[LOOSE]["exploration"] is True and "run_clean" not in by[LOOSE]
    assert PANEL in by[TILES]["needed_by"]

    # ---- 5. figures verify: 0 pixels differ, results/ not touched
    kept = results(fx)
    code, out = run_json("figures", "verify", *at)
    assert code == 0, out
    got = out["result"]["items"][0]
    assert got["result"] == "verified" and got["pixels_differ"] == 0 and got["pixels_total"] > 0
    assert got["common"] == "on disk" and got["out_of_date"] is False
    assert results(fx) == kept

    # ---- 6. a value is changed in common/01-tiles
    cells = list(NB.TILES_CELLS)
    cells[2] = f"SEED = {NEW_SEED}\nSIZE = {NB.SIZE}"
    NB.write_nb(fx.tiles_nb, cells)
    code, out = run_json("notebook", "status", *at)
    assert code == 0, out                                              # status only reads
    st = out["result"]
    by = {r["notebook"]: r for r in st["notebooks"]}
    assert st["clean"] is False
    assert by[TILES]["primary"] == "edited" and by[TILES]["out_of_date"] is True
    # the step cell itself was not edited: it has not been run since the cell with the values changed
    assert [(w["detail"], w["cell"]) for w in by[TILES]["why"] if w.get("category") == "edited"] == \
        [("cell-above-changed", NB.TILES_STEP)]
    assert by[PANEL]["out_of_date"] is True and "edited" not in by[PANEL]["categories"]
    assert [n for n in st["out_of_date"] if n != LOOSE] == [TILES, PANEL]
    code, out = run_json("notebook", "status", "--strict", *at)
    assert code == 4, out
    code, out = run_json("figures", "items", *at)
    row = out["result"]["items"][0]
    assert row["status"] == "verified" and row["out_of_date"] is True          # both are true at once
    assert results(fx) == kept                                         # nothing was run

    # ---- 7. figures verify refuses: the tiles on disk are not those of the notebook as it is now
    runfile, checks = NB.read_runfile(fx.panel_nb), len(item_json(fx)["checks"])
    code, out = run_json("figures", "verify", "01-panel", *at)
    assert code == 4, out
    got = out["result"]["items"][0]
    assert got["result"] == "not-run" and [r["notebook"] for r in got["rerun"]] == [TILES]
    assert f"cartoagent notebook run {TILES}" in got["message"]
    assert NB.read_runfile(fx.panel_nb) == runfile and len(item_json(fx)["checks"]) == checks
    assert results(fx) == kept

    # ---- 8. run --out-of-date alone runs nothing and asks
    code, out = run_json("notebook", "run", "--out-of-date", *at)
    assert code == 3, out
    assert out["choices"] == ["notebook run --out-of-date --all", "notebook run --out-of-date NOTEBOOK ..."]
    assert TILES in out["message"] and PANEL in out["message"]
    assert results(fx) == kept

    # ---- 9. run --out-of-date --all: the tiles are made again, then the item is rebuilt beside its kept image
    code, out = run_json("notebook", "run", "--out-of-date", "--all", *at)
    assert code == 0, out
    res = out["result"]
    ran = [r["notebook"] for r in res["ran"]]
    assert ran.index(TILES) < ran.index(PANEL) and all(r["ok"] for r in res["ran"]) and res["failed"] == []
    assert (fx.root / NB.TILE_A).read_bytes() != tiles_1
    NB.make_tiles(fx.root.parent / "expected", NEW_SEED, NB.SIZE)
    assert (fx.root / NB.TILE_A).read_bytes() == (fx.root.parent / "expected.a.png").read_bytes()
    assert (fx.root / NB.PANEL_PNG).read_bytes() == image_1            # the kept image stayed
    assert (fx.root / REBUILT_PNG).read_bytes() != image_1
    by = rows(fx.root)
    assert by[TILES]["categories"] == ["up-to-date"] and by[TILES]["run_clean"] is True
    assert by[PANEL]["out_of_date"] is True                            # its kept image is from the old tiles

    # ---- 10. figures verify now runs and says the image differs; results/ still not touched
    code, out = run_json("figures", "verify", "01-panel", *at)
    assert code == 4, out
    got = out["result"]["items"][0]
    assert got["result"] == "differs" and got["pixels_differ"] > 0 and got["common"] == "on disk"
    assert got["side_by_side"] == "review/01-panel.differences.png" and (fx.root / got["side_by_side"]).is_file()
    assert (fx.root / NB.PANEL_PNG).read_bytes() == image_1
    assert item_json(fx)["status"] == "differs"

    # ---- 11. accept (on the user's word): the new image is kept
    code, out = run_json("figures", "accept", "01-panel", *at)
    assert code == 0 and out["result"]["changed"] is True, out
    image_2 = (fx.root / NB.PANEL_PNG).read_bytes()
    assert image_2 != image_1 and image_2 == (fx.root / REBUILT_PNG).read_bytes()
    item = item_json(fx)
    assert item["status"] == "verified" and [a["by"] for a in item["accepted"]] == ["user", "user"]
    assert item["image"]["pixel_sha256"] == I.pixel_digest(fx.root / NB.PANEL_PNG)[0]

    # ---- 12. clean again: status, the item list and one more verify agree
    code, out = run_json("notebook", "status", "--strict", *at)
    assert code == 0 and out["result"]["clean"] is True, out
    by = {r["notebook"]: r for r in out["result"]["notebooks"]}
    for nb in (TILES, PANEL):
        assert by[nb]["categories"] == ["up-to-date"] and by[nb]["out_of_date"] is False, by[nb]["why"]
    assert [n for n in out["result"]["out_of_date"] if n != LOOSE] == []
    code, out = run_json("figures", "verify", *at)
    assert code == 0 and out["result"]["items"][0]["pixels_differ"] == 0, out
    code, out = run_json("figures", "items", *at)
    row = out["result"]["items"][0]
    assert row["status"] == "verified" and row["out_of_date"] is False and out["result"]["warnings"] == []
    assert (fx.root / NB.PANEL_PNG).read_bytes() == image_2
    # the exploration notebook ran once (step 4) and nothing was written at the top of the Runbook
    assert (fx.root / NB.LOOSE_TABLE).exists() and not (fx.root / "results").exists()


# ---------------------------------------------------------------- a new unit, in the one cache folder (ADR 0021)

def test_a_new_units_first_run_writes_through_the_link_into_the_one_cache_folder(fx, run_json):
    """`notebook new`, then one real run of a step that writes an image to cache/: the file is in
    <runbook>/cache/<unit>/, the unit holds only the link, the saved output shows the small preview, and the run
    file names every cache file in one way."""
    root = str(fx.root)
    code, out = run_json("notebook", "new", "--common", "fresh", "--runbook", root)
    assert code == 0, out
    rel = out["result"]["unit"]
    assert rel == "common/03-fresh"
    unit = fx.root / rel
    (unit / "scripts" / "tiles.py").write_text(NB.TILES_SCRIPT)
    notebook = NB.write_nb(fx.root / out["result"]["notebook"], [
        'from cartoagent.nb import notebook\n\nnb = notebook(needs=[], makes=["results/fresh.*"])',
        'nb.script("scripts/tiles.py", seed=3, size=8, out="cache/maps/try")',
        'nb.script("scripts/tiles.py", seed=3, size=8, out="results/fresh")',
    ])
    code, out = run_json("notebook", "run", "03-fresh", "--runbook", root)
    assert code == 0 and out["result"]["failed"] == [], out

    # the files are at the real place, and the unit holds a link, not a folder
    real = fx.root / "cache" / rel
    assert (unit / "cache").is_symlink() and (unit / "cache").resolve() == real.resolve()
    assert sorted(p.name for p in (real / "maps").iterdir()) == [
        "try.a.png", "try.b.png", "try.provenance.json", "try.tsv"]
    assert (real / "logs").is_dir() and (unit / "cache" / "maps" / "try.a.png").is_file()

    # one preview per image, and the saved output links it (nothing links into the cache)
    previews = unit / "previews" / "03-fresh"
    assert sorted(p.name for p in previews.iterdir()) == ["maps--try.a.png", "maps--try.b.png"]
    saved = notebook.read_text()
    assert "](../previews/03-fresh/maps--try.a.png)" in saved
    assert "](../cache/" not in saved and "cache/common/03-fresh/maps/try.a.png)" not in saved

    # one spelling in the run file: no path names the cache through the unit
    doc = NB.read_runfile(notebook)
    text = json.dumps(doc)
    assert f'"cache/{rel}/maps/try.a.png"' in text and f'"cache/{rel}/maps/try.provenance.json"' in text
    assert f"{rel}/cache/" not in text and "previews" not in text

    # judged up to date, and still so on a copy that came without the cache
    assert rows(fx.root)[out["result"]["ran"][0]["notebook"]]["primary"] == "up-to-date"
    import shutil
    (unit / "cache").unlink()
    shutil.rmtree(real)
    row = rows(fx.root)[f"{rel}/notebooks/03-fresh.ipynb"]
    assert row["primary"] == "up-to-date", row
