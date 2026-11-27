"""`figures add IMAGE` in the notebook layout (cartoagent.item_notebook.add_image): an image made while exploring
becomes a Display item whose notebook is written from the Records behind it, and is kept only when a clean run of
that notebook makes the same image. On the small notebook Runbook of tests/helpers/notebooks.py; the tests that
run a notebook start a session and need the notebook extra. No network, no Dataset.

The last test reads a copy of runbooks/compare-models-kidney in a temporary folder (it never writes into the
Runbook itself) and only says what would be written: running its steps would need the public Dataset.
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from cartoagent import item_notebook as N
from cartoagent import notebook as NBK
from cartoagent.errors import UserFixableError
from cartoagent.notebook import hashing, parse, write as W
from helpers import notebooks as NB

REPO = Path(__file__).resolve().parents[1]
KIDNEY = REPO / "runbooks" / "compare-models-kidney"
TRY = "common/01-tiles/cache/try"          # as it is typed: through the link of the common group
TRY_REAL = "cache/common/01-tiles/try"     # the same folder as a recorded path names it (its real place)


@pytest.fixture
def fx(checkout, workspace, monkeypatch):
    """The small notebook Runbook, never run, as a personal Runbook of an isolated Workspace."""
    pytest.importorskip("nbclient")
    pytest.importorskip("ipykernel")
    monkeypatch.chdir(workspace)
    for name in (NBK.ENV_CLEAN_RUN, NBK.ENV_NOTEBOOK, "JPY_SESSION_NAME", "CARTOAGENT_RUNBOOK"):
        monkeypatch.delenv(name, raising=False)
    return NB.fixture_runbook(workspace / "personal", made=False)


def shell(fx, *words, program=("-m", "cartoagent")):
    """Run one command the way a person exploring would: from the Runbook folder, in its own process."""
    r = subprocess.run([sys.executable, *program, *words], cwd=fx.root, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-2000:]
    return r


def tiles_made(fx, run_json):
    code, out = run_json("notebook", "run", "01-tiles", "--runbook", str(fx.root))
    assert code == 0, out


def cells_of(notebook):
    return ["".join(c["source"]) for c in json.loads(Path(notebook).read_text())["cells"]
            if c["cell_type"] == "code"]


def record(path, argv, outputs, cwd, **more):
    """A small Record written by hand (stands for one a command wrote)."""
    Path(path).write_text(json.dumps({"argv": argv, "cwd": str(cwd), "time": "2026-11-15T10:00:00", "inputs": {},
                                      "outputs": outputs, "params": {}, **more}, indent=1) + "\n")


def png(path, colour):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), colour).save(path)
    return Path(path)


# ================================================================ writing a notebook, without a session

def test_written_cells_are_read_back_as_the_list_and_as_steps(tmp_path):
    path = W.write(tmp_path / "items" / "01-x" / "notebooks" / "01-x.ipynb", [
        W.note("# A title"),
        W.declaration(["dataset:d", "../../common/01-a/results/a b.tsv"], ["results/x.panel.png"]),
        W.run_args(["plot", "panel", "it's \"quoted\"", "--titles", "a,b", "--out", "results/x"]),
        W.script("scripts/s.py", ["--seed", "5"], out="cache/t"),
        W.show("results/x.panel.png")])
    decl = parse.declaration(parse.read(path))
    assert decl.problem is None and not parse.entry_problems(decl)
    assert decl.needs == ["dataset:d", "../../common/01-a/results/a b.tsv"]
    assert decl.makes == ["results/x.panel.png"]
    kinds = [r["kind"] for r in hashing.cells(path) if r.get("kind")]
    assert "free" not in kinds and kinds.count("step") >= 2
    assert not parse.free_cells(parse.read(path))
    # the words come back exactly: the cell is Python that names the same list
    code = cells_of(path)[1]
    seen = {}
    exec(code.replace("nb.run_args(", "seen['argv'] = ("), {"seen": seen})
    assert seen["argv"] == ["plot", "panel", "it's \"quoted\"", "--titles", "a,b", "--out", "results/x"]


# ================================================================ an image that is reproduced

def test_image_made_in_a_common_cache_becomes_an_item_its_notebook_reproduces(fx, run_json):
    tiles_made(fx, run_json)
    # exploring: a first panel of the two tiles, then a second panel that reads the first one
    shell(fx, "plot", "panel", NB.TILE_A, NB.TILE_B, "--titles", "a,b", "--out", f"{TRY}/one")
    shell(fx, "plot", "panel", f"{TRY}/one.panel.png", NB.TILE_B, "--titles", "pair,b", "--out", f"{TRY}/two")
    image = fx.root / TRY / "two.panel.png"
    before = image.read_bytes()
    (fx.root / TRY / "two.panel.caption.md").write_text("Two tiles, twice.\n")   # a note written beside the image

    res = N.add_image(fx.root, image, name="pair")

    assert res["name"] == "02-pair"                      # items/01-panel is there: the next free number
    assert res["status"] == "verified" and res["pixels_differ"] == 0
    assert res["written_from"] == [f"{TRY_REAL}/one.panel.plot.provenance.json",
                                   f"{TRY_REAL}/two.panel.plot.provenance.json"]
    assert res["rebuilt"] == "cache/items/02-pair/rebuilt/two.panel.png" and (fx.root / res["rebuilt"]).is_file()
    folder = fx.root / "items" / "02-pair"
    item = json.loads((folder / "item.json").read_text())
    assert item["format_version"] == 2 and item["status"] == "verified" and item["accepted"] == []
    assert item["image"]["file"] == "results/two.panel.png" and item["notebook"] == "notebooks/02-pair.ipynb"
    assert item["checks"][-1]["pixels_differ"] == 0
    assert (folder / "rebuild.sh").is_file() and (folder / item["record"]).is_file()
    # the kept image is the image that was added, byte for byte, and the image made while exploring is untouched
    assert (folder / "results" / "two.panel.png").read_bytes() == before == image.read_bytes()
    assert (folder / "results" / "two.panel.caption.md").read_text() == "Two tiles, twice.\n"
    # the notebook: the needs are the two tiles of the common notebook; one cell for each recorded command
    decl = parse.declaration(parse.read(folder / "notebooks" / "02-pair.ipynb"))
    assert decl.needs == ["../../common/01-tiles/results/tiles.a.png", "../../common/01-tiles/results/tiles.b.png"]
    assert "results/two.panel.png" in decl.makes
    code = cells_of(folder / "notebooks" / "02-pair.ipynb")
    steps = [c for c in code if c.startswith("nb.run_args([")]
    assert len(steps) == 2
    assert steps[0] == ('nb.run_args([\n    "plot",\n    "panel",\n'
                        '    "../../common/01-tiles/results/tiles.a.png",\n'
                        '    "../../common/01-tiles/results/tiles.b.png",\n'
                        '    "--titles",\n    "a,b",\n    "--out",\n    "cache/one",\n])')
    assert steps[1] == ('nb.run_args([\n    "plot",\n    "panel",\n    "cache/one.panel.png",\n'
                        '    "../../common/01-tiles/results/tiles.b.png",\n'
                        '    "--titles",\n    "pair,b",\n    "--out",\n    "results/two",\n])')
    assert not parse.free_cells(parse.read(folder / "notebooks" / "02-pair.ipynb"))
    # and it is an item like any other: a later check rebuilds it again with no pixel different
    code_, out = run_json("figures", "verify", "02-pair", "--runbook", str(fx.root))
    assert code_ == 0, out
    assert json.loads((folder / "item.json").read_text())["checks"][-1]["result"] == "verified"


def test_a_recorded_saved_script_is_copied_and_run_as_a_script_step(fx, run_json):
    tiles_made(fx, run_json)
    # exploring: other tiles from the group's script with another seed, then a panel of them
    shell(fx, "--seed", "5", "--size", "16", "--out", f"{TRY}/t", program=("common/01-tiles/scripts/tiles.py",))
    shell(fx, "plot", "panel", f"{TRY}/t.a.png", f"{TRY}/t.b.png", "--out", f"{TRY}/seed5")

    res = N.add_image(fx.root, fx.root / TRY / "seed5.panel.png")

    assert res["name"] == "02-seed5-panel" and res["status"] == "verified" and res["pixels_differ"] == 0
    folder = fx.root / "items" / res["name"]
    assert res["scripts"] == ["scripts/tiles.py"]
    assert (folder / "scripts" / "tiles.py").read_text() == NB.TILES_SCRIPT
    code = cells_of(folder / "notebooks" / f"{res['name']}.ipynb")
    assert ('nb.script(\n    "scripts/tiles.py",\n    "--seed",\n    "5",\n    "--size",\n    "16",\n'
            '    out="cache/t",\n)') in code
    assert parse.declaration(parse.read(folder / "notebooks" / f"{res['name']}.ipynb")).needs == []


# ================================================================ refused

def test_refused_with_problems_when_it_needs_a_file_no_notebook_makes(fx, run_json):
    tiles_made(fx, run_json)
    # a picture put into a group's results/ by hand: no notebook lists it under makes, no Record made it
    hand = png(fx.root / "common/02-loose/results/hand.png", "red")
    shell(fx, "plot", "panel", NB.TILE_A, "common/02-loose/results/hand.png", "--out", f"{TRY}/withhand")

    with pytest.raises(UserFixableError) as e:
        N.add_image(fx.root, fx.root / TRY / "withhand.panel.png", name="withhand")

    problems = e.value.result["problems"]
    assert len(problems) == 1 and problems[0].startswith("common/02-loose/results/hand.png")
    assert "no notebook makes it" in problems[0]
    assert "common/02-loose/results/hand.png" in str(e.value)
    assert not (fx.root / "items" / "02-withhand").exists() and hand.is_file()


def test_refused_without_a_session_for_each_kind_of_file_an_item_may_not_read(tmp_path):
    fx = NB.fixture_runbook(tmp_path, made=True)
    root = fx.root
    cache = root / TRY
    made = png(cache / "x.panel.png", "blue")

    def add(*argv, extra=()):
        record(cache / "x.panel.plot.provenance.json", ["cartoagent", "plot", "panel", *argv, "--out", f"{TRY}/x"],
               [str(made)], root)
        with pytest.raises(UserFixableError) as e:
            N.add_image(root, made, name="x")
        assert not (root / "items" / "02-x").exists()
        return e.value.result["problems"]

    # no Record at all
    with pytest.raises(UserFixableError) as e:
        N.add_image(root, made, name="x")
    assert "no Record says how it was made" in e.value.result["problems"][0]
    # the outline of a region found while exploring: a step that makes a choice is not copied into an item
    (cache / "g.geojson").write_text("{}")
    record(cache / "g.rois.provenance.json", ["cartoagent", "roi", "detect", "d", "--out", f"{TRY}/g"],
           [str(cache / "g.geojson")], root)
    problems = add(NB.TILE_A, "--roi", f"{TRY}/g.geojson")
    assert len(problems) == 1 and problems[0].startswith(f"{TRY_REAL}/g.geojson")   # named at its real place
    assert "`cartoagent roi detect`" in problems[0] and "common notebook" in problems[0]
    # the same outline, once a common notebook makes it, is a need (the trace stops there): no problem left
    plan = None
    NB.write_nb(fx.loose_nb, ['from cartoagent.nb import notebook\n\n'
                              'nb = notebook(needs=[], makes=["results/loose.tsv", "results/g.geojson"])',
                              NB.LOOSE_CELLS[1]])
    (fx.loose / "results" / "g.geojson").write_text("{}")
    record(cache / "x.panel.plot.provenance.json",
           ["cartoagent", "--json", "plot", "panel", NB.TILE_A, "--roi", "glom=common/02-loose/results/g.geojson",
            "--runbook", "toy", "--out", f"{TRY}/x"], [str(made)], root)
    plan = N.add_image(root, made, name="x", dry_run=True)
    assert plan["needs"] == ["../../common/01-tiles/results/tiles.a.png", "../../common/02-loose/results/g.geojson"]
    assert plan["makes"] == ["results/x.panel.png"] and plan["name"] == "02-x"
    assert not (root / "items" / "02-x").exists()            # said only, nothing written
    # the PDF beside the image may be given instead: the kept image is its PNG
    (cache / "x.panel.pdf").write_bytes(b"%PDF-1.4\n")
    assert N.add_image(root, cache / "x.panel.pdf", name="x", dry_run=True) == plan
    # the image of another display item
    problems = add(NB.PANEL_PNG)
    assert "another display item" in problems[0]
    # a file outside the Runbook
    outside = png(tmp_path / "elsewhere.png", "green")
    problems = add(str(outside))
    assert "outside the Runbook" in problems[0]
    # a step that is no cartoagent command and no saved script
    record(cache / "x.panel.plot.provenance.json", ["convert", "a.png", f"{TRY}/x.panel.png"], [str(made)], root)
    with pytest.raises(UserFixableError) as e:
        N.add_image(root, made, name="x")
    assert "neither a cartoagent command nor a saved script" in e.value.result["problems"][0]
    # an image inside an Item folder, and a name that is taken
    with pytest.raises(UserFixableError, match="figures add --item"):
        N.add_image(root, root / NB.PANEL_PNG)
    with pytest.raises(UserFixableError, match="items/01-panel is already there"):
        N.add_image(root, made, name="panel")


def test_words_are_moved_and_nothing_else_is_changed(tmp_path):
    """The recorded words with only the paths changed, for the forms a path takes on a command line, from the
    Record of a notebook step (its folder relative to the Runbook; files named from there or from the Runbook)."""
    fx = NB.fixture_runbook(tmp_path, made=True)
    root = fx.root
    cache = root / TRY
    made = png(cache / "x.panel.png", "blue")
    legend = cache / "one.legend.tsv"
    legend.write_text("k\tname\n")
    png(cache / "one.png", "white")
    (root / "names").mkdir()
    (root / "names" / "d.tsv").write_text("k\tname\n")
    record(cache / "one.factors.provenance.json",
           ["cartoagent", "--json", "draw", "factors", "-d", "d", "--names=../../names/d.tsv", "--out", "cache/try/one"],
           ["common/01-tiles/cache/try/one.png", "common/01-tiles/cache/try/one.legend.tsv"],
           "common/01-tiles", step={"notebook": "common/01-tiles/notebooks/01-tiles.ipynb"})
    record(cache / "x.panel.plot.provenance.json",
           ["cartoagent", "--json", "-v", "plot", "panel", "common/01-tiles/cache/try/one.png",
            "results/tiles.a.png,results/tiles.b.png", "--legend", "m:cache/try/one.legend.tsv:3,4",
            "--title", "results/tiles.a.png is not there (a title)", "--pad", "-5", "-o", "cache/try/x"],
           ["common/01-tiles/cache/try/x.panel.png"], "common/01-tiles",
           step={"notebook": "common/01-tiles/notebooks/01-tiles.ipynb"})
    trace = N._ImageTrace(root, made, N._status().load(root))
    assert trace.problems == []
    place = N._plan_outputs(trace, root / "items" / "02-x")
    assert trace.problems == []
    one, last = trace.steps
    assert N._moved_words(one, place) == ["draw", "factors", "-d", "d", "--names=../../names/d.tsv",
                                          "--out", "cache/one"]
    assert N._moved_words(last, place) == [
        "plot", "panel", "cache/one.png",
        "../../common/01-tiles/results/tiles.a.png,../../common/01-tiles/results/tiles.b.png",
        "--legend", "m:cache/one.legend.tsv:3,4", "--title", "results/tiles.a.png is not there (a title)",
        "--pad", "-5", "-o", "results/x"]
    assert sorted(trace.rel(f) for f in trace.needs) == [NB.TILE_A, NB.TILE_B, "names/d.tsv"]


def test_where_the_files_of_a_step_go_in_the_item(tmp_path):
    """Without a session: a saved script as the last step (its own `-o`, and `--out`), two steps whose files
    have the same name, and a Record whose folder is an absolute path below the Runbook."""
    fx = NB.fixture_runbook(tmp_path, made=True)
    root = fx.root
    cache = root / TRY
    state = N._status().load(root)
    folder = root / "items" / "02-x"

    # a saved script made the image; its own option is spelled -o, or --out
    made = png(cache / "s.a.png", "blue")
    for spelled, want in (("-o", (["--seed", "5", "-o", "cache/rebuilt/s"], None)),
                          ("--out", (["--seed", "5"], "results/s")),
                          ("--out=", (["--seed", "5"], "results/s"))):
        out = [f"--out={TRY}/s"] if spelled.endswith("=") else [spelled, f"{TRY}/s"]
        record(cache / "s.provenance.json", ["python", "common/01-tiles/scripts/tiles.py", "--seed", "5", *out],
               [str(made)], root, script={"path": "common/01-tiles/scripts/tiles.py"})
        trace = N._ImageTrace(root, made, state)
        place = N._plan_outputs(trace, folder)
        assert trace.problems == [] and place[str(made.resolve())] == "results/s.a.png"   # as recorded
        # nb.script(out=) sends results/ of a clean run to cache/rebuilt/ itself; a typed -o must name it
        assert N._moved_words(trace.steps[-1], place, script_out=True) == want

    # two working files of the same name in two folders: the second gets a folder of its own in cache/
    made = png(cache / "x.panel.png", "blue")
    for where in (TRY, "common/01-tiles/cache/other"):
        png(root / where / "one.png", "white")
        record(root / where / "one.factors.provenance.json",
               ["cartoagent", "draw", "factors", "-d", "d", "--out", f"{where}/one"], [f"{where}/one.png"], root)
    record(cache / "x.panel.plot.provenance.json",
           ["cartoagent", "plot", "panel", f"{TRY}/one.png", "common/01-tiles/cache/other/one.png", "--out",
            f"{TRY}/x"], [str(made)], root)
    trace = N._ImageTrace(root, made, state)
    place = N._plan_outputs(trace, folder)
    assert trace.problems == [] and len(trace.steps) == 3
    assert [st.new_out for st in trace.steps] == ["cache/one", "cache/step2/one", "results/x"]
    words = N._moved_words(trace.steps[-1], place)
    assert sorted(words[2:4]) == ["cache/one.png", "cache/step2/one.png"] and words[4:] == ["--out", "results/x"]
    assert words[2] != words[3]

    # a Record written from inside a group folder (absolute): its words are read from there
    record(cache / "x.panel.plot.provenance.json",
           ["cartoagent", "plot", "panel", "results/tiles.a.png", "results/tiles.b.png", "--out", "cache/try/x"],
           ["cache/try/x.panel.png"], root / "common" / "01-tiles")
    trace = N._ImageTrace(root, made, state)
    place = N._plan_outputs(trace, folder)
    assert trace.problems == []
    assert N._moved_words(trace.steps[-1], place) == [
        "plot", "panel", "../../common/01-tiles/results/tiles.a.png", "../../common/01-tiles/results/tiles.b.png",
        "--out", "results/x"]


# ================================================================ not reproduced: nothing is kept

def test_an_image_the_notebook_does_not_reproduce_is_not_kept(fx, run_json):
    tiles_made(fx, run_json)
    shell(fx, "plot", "panel", NB.TILE_A, NB.TILE_B, "--titles", "a,b", "--out", f"{TRY}/one")
    image = fx.root / TRY / "one.panel.png"
    img = Image.open(image).convert("RGB")
    img.putpixel((2, 2), (255, 0, 255))                      # the image was touched after its step made it
    img.putpixel((3, 2), (0, 255, 255))
    img.save(image)

    with pytest.raises(UserFixableError) as e:
        N.add_image(fx.root, image, name="touched")

    res = e.value.result
    assert res["result"] == "differs" and res["pixels_differ"] == 2 and res["removed"] == "items/02-touched"
    assert not (fx.root / "items" / "02-touched").exists()   # an image that is not made again is not an item
    assert res["side_by_side"] == "review/02-touched.differences.png"       # kept outside the removed folder
    assert (fx.root / res["side_by_side"]).is_file() and res["side_by_side"] in str(e.value)
    assert not (fx.root / "cache" / "items" / "02-touched").exists()        # its cache folder went with it
    assert image.is_file()


def test_a_need_that_must_be_made_again_first_runs_nothing_and_leaves_no_folder(fx, run_json):
    tiles_made(fx, run_json)
    shell(fx, "plot", "panel", NB.TILE_A, NB.TILE_B, "--out", f"{TRY}/one")
    # the common result the image was made from is changed by hand afterwards: it must be made again first
    png(fx.root / NB.TILE_A, "black")
    with pytest.raises(UserFixableError) as e:
        N.add_image(fx.root, fx.root / TRY / "one.panel.png", name="late")
    assert not (fx.root / "items" / "02-late").exists()
    assert NB.TILE_A in str(e.value) and "nothing was run" in str(e.value)
    assert e.value.result["removed"] == "items/02-late" and "failed" not in e.value.result


def test_a_clean_run_that_fails_in_a_step_leaves_no_folder_and_keeps_the_text_of_the_step(fx, run_json):
    tiles_made(fx, run_json)
    # a picture with no Record, outside results/ and cache/, read by the panel and removed afterwards
    loose = png(fx.root / "scratch" / "copy.png", "red")
    shell(fx, "plot", "panel", NB.TILE_A, "scratch/copy.png", "--out", f"{TRY}/gone")
    loose.unlink()

    with pytest.raises(UserFixableError) as e:
        N.add_image(fx.root, fx.root / TRY / "gone.panel.png", name="gone")

    res, text = e.value.result, str(e.value)
    assert res["failed"]["ok"] is False and res["removed"] == "items/02-gone"
    assert not (fx.root / "items" / "02-gone").exists()
    assert sorted(p.name for p in (fx.root / "items").iterdir()) == ["01-panel"]
    # the text of the failed step is kept outside the folder that was removed, and the message names that copy
    assert res["failed"]["log"] == "cache/common/01-tiles/02-gone.failed-step.log"
    assert not (fx.root / "cache" / "items" / "02-gone").exists()
    assert (fx.root / res["failed"]["log"]).is_file() and res["failed"]["log"] in text
    assert "items/02-gone/cache" not in text and "items/02-gone/ was removed" in text
    # and it says which named file is no longer there
    assert res["missing"] == ["scratch/copy.png"]
    assert f"scratch/copy.png (in {TRY_REAL}/gone.panel.plot.provenance.json)" in text


# ================================================================ through the command

def test_the_command_adds_an_image_says_what_it_would_do_and_refuses(fx, run_json):
    """`cartoagent figures add IMAGE` itself (cartoagent/commands/figures.py), which calls add_image."""
    from cartoagent import figures as F
    root = str(fx.root)
    tiles_made(fx, run_json)
    shell(fx, "plot", "panel", NB.TILE_A, NB.TILE_B, "--titles", "a,b", "--out", f"{TRY}/one")
    image = str(fx.root / TRY / "one.panel.png")
    # said only
    code, out = run_json("--dry-run", "figures", "add", image, "--name", "pair", "--runbook", root)
    assert code == 0 and out["result"]["dry_run"] is True and out["result"]["name"] == "02-pair"
    assert not (fx.root / "items" / "02-pair").exists()
    # refused: it needs a picture no notebook makes
    png(fx.root / "common/02-loose/results/hand.png", "red")
    shell(fx, "plot", "panel", NB.TILE_A, "common/02-loose/results/hand.png", "--out", f"{TRY}/withhand")
    code, out = run_json("figures", "add", str(fx.root / TRY / "withhand.panel.png"), "--runbook", root)
    assert code == 4 and out["result"]["problems"][0].startswith("common/02-loose/results/hand.png")
    # the option of the earlier layout is still refused
    code, out = run_json("figures", "add", image, "--max-data-mb", "5", "--runbook", root)
    assert code == 4 and "--max-data-mb" in out["message"]
    # kept
    code, out = run_json("figures", "add", image, "--name", "pair", "--runbook", root)
    assert code == 0, out
    assert out["result"]["name"] == "02-pair" and out["result"]["status"] == "verified"
    assert (fx.root / "items" / "02-pair" / "item.json").is_file()
    assert "02-pair" in [i.get("name") for i in F.manifest_items(fx.root / F.MANIFEST_NAME)]


# ================================================================ the real example, read only

def test_the_trace_of_a_panel_of_the_kidney_runbook(tmp_path):
    """On a copy: the panel of the infiltrate, whose four maps are working files of the common group 06-maps,
    is traced to five recorded steps; the outline and the Names tables become needs."""
    source = KIDNEY / "common" / "06-maps" / "results" / "infiltrate.panel.png"
    if not source.is_file() or not (KIDNEY / "common" / "06-maps" / "cache" / "maps").is_dir():
        pytest.skip("the working files of runbooks/compare-models-kidney are not on this machine")
    root = tmp_path / "kidney-copy"
    shutil.copytree(KIDNEY, root, ignore=shutil.ignore_patterns("summary", "transcripts", "backups", "logs",
                                                                "__pycache__", "*.tsv.gz"))
    plan = N.add_image(root, root / "common/06-maps/results/infiltrate.panel.png", name="infiltrate-panel",
                       dry_run=True)
    assert plan["name"] == "03-infiltrate-panel" and not (root / "items" / plan["name"]).exists()
    assert len(plan["steps"]) == 5 and plan["steps"][-1] == "common/06-maps/results/infiltrate.panel.plot.provenance.json"
    assert all(s.startswith("common/06-maps/cache/maps/") for s in plan["steps"][:4])
    assert plan["needs"][0] == "dataset:kidney-sc"
    assert "../../common/01-regions/results/infiltrate.infiltrate_01.geojson" in plan["needs"]
    assert "../../names/kidney-sc.t12-f48.tsv" in plan["needs"]
    assert plan["makes"] == ["results/infiltrate.panel.pdf", "results/infiltrate.panel.png"]
    trace = N._ImageTrace(root, root / "common/06-maps/results/infiltrate.panel.png", N._status().load(root))
    place = N._plan_outputs(trace, root / "items" / plan["name"])
    words = N._moved_words(trace.steps[-1], place)
    assert words[:3] == ["plot", "panel", "cache/infiltrate-t12.t12-f48.png"] and words[-2:] == ["--out", "results/infiltrate"]
    assert "--json" not in words
    assert any(w.startswith("t12-f48:cache/infiltrate-t12.factors.legend.tsv:") for w in words)
