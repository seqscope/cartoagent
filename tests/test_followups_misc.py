"""Small follow-ups: nb.table in an Item notebook, the snapping of `draw factors --bbox`, machine paths in the
Record of the pmtiles route."""

import json
import os
import time
from pathlib import Path

import pytest

from cartoagent import nb as nbmod
from cartoagent import notebook as NBK
from helpers import notebooks as NB

ITEM_CELLS = [
    "from cartoagent.nb import notebook\n\nnb = notebook(needs=[], makes=['results/x.tsv'])",
    'nb.script("scripts/loose.py", n=3, out="results/x")',
    'nb.table("results/x.tsv")',
]


@pytest.fixture
def fx(checkout, workspace, monkeypatch):
    monkeypatch.chdir(workspace)
    monkeypatch.delenv(NBK.ENV_CLEAN_RUN, raising=False)
    monkeypatch.delenv("JPY_SESSION_NAME", raising=False)
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    return NB.fixture_runbook(workspace / "personal", made=False)


def _notebook_in(fx, unit_rel, monkeypatch):
    """A notebook in the unit `unit_rel` that writes results/x.tsv with a saved script, then tables it."""
    unit = NB._unit(fx.root, unit_rel)
    (unit / "scripts" / "loose.py").write_text(NB.LOOSE_SCRIPT)
    path = NB.write_nb(unit / "notebooks" / (unit.name + ".ipynb"), ITEM_CELLS)
    monkeypatch.setenv(NBK.ENV_NOTEBOOK, str(path))
    nb = nbmod.notebook(needs=[], makes=["results/x.tsv"])
    nb._cell(1)
    nb.script("scripts/loose.py", n=3, out="results/x")
    return unit, nb


def _rows_shown(capsys):
    return [line.split() for line in capsys.readouterr().out.splitlines()]


def test_table_of_an_item_notebook_reads_what_its_step_wrote(fx, monkeypatch, capsys):
    # in an Item folder a step told to write results/x.tsv writes cache/rebuilt/x.tsv (the kept results/ stay)
    unit, nb = _notebook_in(fx, "items/02-table", monkeypatch)
    assert (unit / "cache" / "rebuilt" / "x.tsv").is_file() and not (unit / "results" / "x.tsv").exists()
    capsys.readouterr()
    nb.table("results/x.tsv")                     # raised FileNotFoundError before
    out = _rows_shown(capsys)
    assert out[0] == ["row", "square"] and len([r for r in out[2:] if r and r[0].isdigit()]) == 3
    assert any("cache/rebuilt/x.tsv" in " ".join(r) for r in out)
    # a kept results/x.tsv that is older than the new one: the new one is read
    (unit / "results" / "x.tsv").write_text("row\tsquare\nold\t0\n")
    past = time.time() - 3600
    os.utime(unit / "results" / "x.tsv", (past, past))
    nb.table("results/x.tsv")
    out = _rows_shown(capsys)
    assert ["old", "0"] not in out and len([r for r in out[2:] if r and r[0].isdigit()]) == 3
    assert any("new (not accepted)" in " ".join(r) and "cache/rebuilt/x.tsv" in " ".join(r) for r in out)
    # the kept table is the same as the new one (the item was accepted, then rebuilt): nothing is "new"
    (unit / "results" / "x.tsv").write_bytes((unit / "cache" / "rebuilt" / "x.tsv").read_bytes())
    os.utime(unit / "results" / "x.tsv", (past, past))
    nb.table("results/x.tsv")
    out = _rows_shown(capsys)
    assert len([r for r in out[2:] if r and r[0].isdigit()]) == 3
    assert not any("cache/rebuilt" in " ".join(r) or "accepted" in " ".join(r) for r in out)
    # a table that is in neither place: a plain message that names the file as the cell does
    with pytest.raises(FileNotFoundError, match=r"^results/none\.tsv: this table is not there yet$"):
        nb.table("results/none.tsv")
    # the kept one is newer (written by plain cell code, which a clean run moves later): the kept one is read
    (unit / "results" / "x.tsv").write_text("row\tsquare\nold\t0\n")
    nb.table("results/x.tsv")
    out = _rows_shown(capsys)
    assert ["old", "0"] in out and not any("cache/rebuilt" in " ".join(r) for r in out)


def test_table_of_a_common_notebook_reads_results_as_typed(fx, monkeypatch, capsys):
    # no redirect outside items/: results/x.tsv is written and read where it is typed, cache/rebuilt/ is ignored
    unit, nb = _notebook_in(fx, "common/03-table", monkeypatch)
    assert (unit / "results" / "x.tsv").is_file()
    (unit / "cache" / "rebuilt").mkdir(parents=True, exist_ok=True)
    (unit / "cache" / "rebuilt" / "x.tsv").write_text("row\tsquare\nstray\t0\n")
    capsys.readouterr()
    nb.table("results/x.tsv")
    out = _rows_shown(capsys)
    assert out[0] == ["row", "square"] and ["stray", "0"] not in out
    assert len([r for r in out[2:] if r and r[0].isdigit()]) == 3


def test_reads_of_run_args_in_an_item_notebook_name_the_new_file(fx, monkeypatch):
    # run_args(reads=[...]) hashes the files a step was made from; a results/ file of the item written by an
    # earlier step is in cache/rebuilt/ and must still be named
    unit, nb = _notebook_in(fx, "items/04-reads", monkeypatch)
    seen = []
    monkeypatch.setattr(nbmod.Notebook, "_process", lambda self, argv, env, log, live=None:
                        (seen.append(env) or 0, json.dumps({"ok": True}), []))
    nb._cell(1)
    nb.run_args(["info", "kid"], reads=["results/x.tsv"])
    # named at its real place, the one spelling of a cache file (ADR 0021)
    assert json.loads(seen[-1][NBK.ENV_STEP])["reads"] == ["cache/items/04-reads/rebuilt/x.tsv"]


def test_a_clean_run_of_an_item_notebook_tables_what_it_wrote(fx, monkeypatch):
    # the same notebook run as `figures verify` runs it: a real session, results/ left as it was
    pytest.importorskip("nbclient")
    pytest.importorskip("ipykernel")
    import nbformat

    from cartoagent import item_notebook
    monkeypatch.delenv(NBK.ENV_NOTEBOOK, raising=False)
    unit = NB._unit(fx.root, "items/05-clean")
    (unit / "scripts" / "loose.py").write_text(NB.LOOSE_SCRIPT)
    path = NB.write_nb(unit / "notebooks" / "05-clean.ipynb", ITEM_CELLS)
    res = item_notebook.run_item(fx.root, path)
    assert res.get("ok"), res
    assert (unit / "cache" / "rebuilt" / "x.tsv").is_file() and not (unit / "results" / "x.tsv").exists()
    def stored(nb_path):
        return "".join(o.get("text", "") or o.get("data", {}).get("text/plain", "")
                       for o in nbformat.read(nb_path, as_version=4).cells[2].outputs)
    text = stored(path)
    assert "row" in text and "square" in text and len([ln for ln in text.splitlines() if ln[:1].isdigit()]) == 3
    # what is stored is the table only: the line "new (not accepted)" is shown while the notebook is open and is
    # never stored, so the notebook file reads the same before and after `figures accept`
    assert "cache/rebuilt" not in text and "accepted" not in text
    # the same cells in a common group: results/x.tsv is written and read where the cell says
    common = NB._unit(fx.root, "common/06-clean")
    (common / "scripts" / "loose.py").write_text(NB.LOOSE_SCRIPT)
    cpath = NB.write_nb(common / "notebooks" / "06-clean.ipynb", ITEM_CELLS)
    res = item_notebook.run_item(fx.root, cpath)
    assert res.get("ok"), res
    assert (common / "results" / "x.tsv").is_file() and not (common / "cache" / "rebuilt" / "x.tsv").exists()
    assert stored(cpath) == text


# ---------------------------------------------------------------- draw factors: the pmtiles Route's Record

def _fake_punkst(monkeypatch, rows, folder):
    """punkst export-pmtiles and draw-pixel-factors stand-ins at the process level, so that tools.run records the
    commands exactly as a real run does. `folder` gets a file bin/punkst for cartoagent to find (it is never
    run), so the test needs no built tools."""
    stub = Path(folder) / "bin" / "punkst"
    stub.parent.mkdir(parents=True, exist_ok=True)
    stub.write_text("#!/bin/sh\nexit 0\n")
    stub.chmod(0o755)
    monkeypatch.setenv("CARTOAGENT_PUNKST", str(stub))
    import subprocess

    from PIL import Image

    from cartoagent import tools
    real = subprocess.run

    def opt(cmd, flag):
        return cmd[cmd.index(flag) + 1] if flag in cmd else None

    def fake(cmd, **kw):
        if len(cmd) < 2 or not str(cmd[0]).endswith("punkst"):
            return real(cmd, **kw)
        if cmd[1] == "export-pmtiles":
            out = opt(cmd, "--out")
            Path(f"{out}.tsv").write_text("#x\ty\tgene\tcount\tt12-f3-pixel_K1\tt12-f3-pixel_P1\n" + "".join(
                f"{x}\t{y}\tNPHS1\t1\t{k}\t0.9\n" for x, y, k in rows))
            Path(f"{out}.index").write_bytes(b"")
        elif cmd[1] == "draw-pixel-factors":
            Image.new("RGB", (8, 8)).save(opt(cmd, "--out"))
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(tools.subprocess, "run", fake)


def test_record_of_a_pmtiles_draw_in_a_notebook_step_names_no_machine_path_in_its_commands(tmp_path, run_json,
                                                                                         monkeypatch, capsys):
    """Every command the pmtiles Route runs (the genes_all check, the export, draw-pixel-factors) is recorded with
    the cache as <cache>, temporary folders as <tmp> and programs by name; also with --pixel-mode majority, the
    whole Sample and a --bbox."""
    from cartoagent import molecules as M, tools
    from helpers.catalogs import make_single
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv(M.ALLOW_INCOMPLETE_ENV, "1")
    _fake_punkst(monkeypatch, [(i + 0.5, 10.0, i % 3) for i in range(100)], tmp_path)
    tools.configure()
    cat = make_single(tmp_path / "cat")
    for f in ("genes_all", "genes_bin1", "genes_bin2"):
        (cat / f"{f}.pmtiles").write_bytes(M.PMTILES_MAGIC + b"\x03" + bytes(120))
    root = tmp_path / "rb"
    unit = root / "common" / "01-a"
    (unit / "results").mkdir(parents=True)
    monkeypatch.chdir(unit)
    monkeypatch.setenv("CARTOAGENT_RECORD_ROOT", str(root))
    for n, extra in enumerate(([], ["--pixel-mode", "majority"], ["--bbox", "0", "3", "50", "23"])):
        code, res = run_json("draw", "factors", "-d", str(cat), "-m", "t12-f3", "--scale", "2", "--source",
                             "pmtiles", *extra, "-o", f"results/f{n}")
        assert code == 0, res.get("message")
        rec = json.loads((unit / "results" / f"f{n}.factors.provenance.json").read_text())
        cmds = rec["external_commands"]
        assert tools.machine_paths_left(cmds) == [], cmds
        assert not [c for c in cmds if str(tmp_path) in c or "/var/folders" in c or str(Path.home()) in c]
    assert any("export-pmtiles" in c for c in json.loads(
        (unit / "results" / "f0.factors.provenance.json").read_text())["external_commands"])
    # the --bbox 0 3 50 23 at 2 um/px was widened to the grid (y 2..24): the sidecar and the Record say so
    side = json.loads((unit / "results" / "f2.t12-f3.png.json").read_text())
    assert side["bbox_given"] == [0.0, 3.0, 50.0, 23.0] and side["bounds"] == [0.0, 2.0, 50.0, 24.0]
    image = json.loads((unit / "results" / "f2.factors.provenance.json").read_text())["notes"]["images"][0]
    assert image["frame"]["bbox_given"] == [0.0, 3.0, 50.0, 23.0] and image["frame"]["bbox_snapped"] is True
    assert "bbox_given" not in json.loads((unit / "results" / "f0.t12-f3.png.json").read_text())
    # the log of that command says it once, with the frame drawn; a box on the grid is drawn as given, in silence
    from cartoagent import cli
    said = {}
    for name, box in (("off", ["0", "3", "50", "23"]), ("on", ["0", "2", "50", "24"])):
        with pytest.raises(SystemExit) as e:
            cli.main(["--json", "draw", "factors", "-d", str(cat), "-m", "t12-f3", "--scale", "2", "--source",
                      "pmtiles", "--bbox", *box, "-o", f"results/g-{name}"])
        assert e.value.code == 0
        said[name] = [ln for ln in capsys.readouterr().err.splitlines() if "was widened" in ln]
    assert len(said["off"]) == 1 and "the box 0 3 50 23 was widened to the --scale 2 grid" in said["off"][0]
    assert "x 0..50, y 2..24, 25 x 11 px" in said["off"][0] and said["on"] == []
    from PIL import Image
    assert Image.open(unit / "results" / "g-off.t12-f3.png").size == Image.open(
        unit / "results" / "g-on.t12-f3.png").size == (25, 11)


def test_record_of_a_pmtiles_draw_names_a_local_dataset_behind_a_link_by_its_alias(fx, workspace, tmp_path,
                                                                                 run_json, monkeypatch):
    """The case that left one path of the machine in each such Record: the Alias `local:` leads through a link
    to a Run directory on another disk. The Dataset record names it relative to the Runbook (the link), but
    punkst is given the genes PMTiles by its real path, which is in none of the folders the Record masks."""
    import tempfile

    import yaml

    from cartoagent import molecules as M, tools
    from helpers import run as RUN
    monkeypatch.setenv(M.ALLOW_INCOMPLETE_ENV, "1")
    # (the test's own folder is under the temporary folder, which a Record masks as <tmp>: here it stands for
    # another disk, so the temporary folder is moved elsewhere)
    (tmp_path / "systmp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "systmp"))
    _fake_punkst(monkeypatch, [(i + 0.5, 10.0, i % 3) for i in range(100)], fx.root.parent)
    tools.configure()
    real = RUN.copy_run(tmp_path / "disk1" / "store")            # the Run directory, on "another disk"
    (workspace / "data").mkdir()
    (workspace / "data" / "toy").symlink_to(real, target_is_directory=True)
    meta = yaml.safe_load((fx.root / "runbook.yaml").read_text())
    meta["datasets"] = {"toy": {"local": "../../data/toy"}}
    (fx.root / "runbook.yaml").write_text(yaml.safe_dump(meta))
    unit = NB._unit(fx.root, "common/05-maps")
    monkeypatch.chdir(unit)
    monkeypatch.setenv("CARTOAGENT_RECORD_ROOT", str(fx.root))
    for n, extra in enumerate(([], ["--pixel-mode", "majority"])):
        code, res = run_json("draw", "factors", "-d", "toy", "-m", "t12-f3", "--bbox", "0", "0", "40", "20",
                             "--scale", "2", "--source", "pmtiles", *extra, "-o", f"results/m{n}")
        assert code == 0, res.get("message")
        assert not [w for w in res.get("warnings") or [] if "of this machine" in w], res["warnings"]
        text = (unit / "results" / f"m{n}.factors.provenance.json").read_text()
        rec = json.loads(text)
        assert rec["inputs"]["dataset"]["alias"] == "toy" and rec["inputs"]["dataset"]["route"] == "pmtiles"
        assert str(tmp_path) not in text and str(tmp_path.resolve()) not in text and "disk1" not in text
        assert tools.machine_paths_left(rec) == []
        if n == 0:      # (the second run reads the first one's export from the cache: it runs no export)
            export = [c for c in rec["external_commands"] if " export-pmtiles " in c]
            assert export and all(c.startswith("punkst export-pmtiles --in <dataset:toy>/cartl/samples/rep1/genes_")
                                  for c in export), rec["external_commands"]
            assert any("--in <dataset:toy>/cartl/samples/rep1/genes_all.pmtiles " in c for c in export)
            assert any(c.startswith("punkst draw-pixel-factors --in <cache>/") for c in rec["external_commands"])


def test_mask_of_dataset_folders_is_only_for_the_commands_run(tmp_path, monkeypatch):
    # the folder of a local Dataset becomes <dataset:NAME> where asked (external_commands); what the user typed
    # and the Dataset record keep the path, since the run file and the Report find the files through them
    from types import SimpleNamespace

    from cartoagent import dataset as DS, tools
    root = tmp_path / "disk" / "toy-run"
    (root / "cartl" / "samples" / "rep1").mkdir(parents=True)
    cat = root / "cartl" / "samples" / "rep1" / "catalog.yaml"
    other = SimpleNamespace(remote=True, alias="far", id="far", run_root=None, catalog_url="s3://b/far/catalog.yaml",
                            sample_catalog_url=lambda: "s3://b/far/catalog.yaml")
    plain = SimpleNamespace(remote=False, alias=None, id="plain-id", run_root=None,
                            catalog_url=str(tmp_path / "cats" / "plain" / "catalog.yaml"),
                            sample_catalog_url=lambda: str(tmp_path / "cats" / "plain" / "catalog.yaml"))
    run = SimpleNamespace(remote=False, alias="toy", id="toy-run", run_root=root, catalog_url=str(cat),
                          sample_catalog_url=lambda: str(cat))
    monkeypatch.setitem(DS._SESSION, "opened", [other, plain, run])
    cmd = f"punkst export-pmtiles --in {cat.parent}/genes_all.pmtiles --in2 {tmp_path}/cats/plain/genes_all.pmtiles"
    assert tools.mask_machine_paths(cmd, datasets=True) == (
        "punkst export-pmtiles --in <dataset:toy>/cartl/samples/rep1/genes_all.pmtiles "
        "--in2 <dataset:plain-id>/genes_all.pmtiles")
    assert "<dataset:" not in tools.mask_machine_paths(cmd) and "<dataset:" not in tools.mask_machine_paths(
        cmd, internal=False)
    monkeypatch.setitem(DS._SESSION, "opened", [])
    assert "<dataset:" not in tools.mask_machine_paths(cmd, datasets=True)


# ---------------------------------------------------------------- draw: a --bbox snapped to the --scale grid

def test_a_bbox_off_the_grid_is_widened_and_the_log_says_so(caplog):
    from cartoagent.commands import draw as D
    with caplog.at_level("INFO", logger="cartoagent"):
        fr = D.box_frame((-832, 3, 12288, 23811), scale=8)
    assert fr.bounds == (-832.0, 0.0, 12288.0, 23816.0) and fr.size == (1640, 2977)
    assert fr.given == (-832.0, 3.0, 12288.0, 23811.0)
    said = [r.getMessage() for r in caplog.records if "widened" in r.getMessage()]
    assert len(said) == 1 and "y 0..23816" in said[0] and "1640 x 2977 px" in said[0]
    assert fr.describe()["bbox_given"] == [-832.0, 3.0, 12288.0, 23811.0]
    # a box on the grid is drawn as given, with nothing said; --pad counts in the box as given
    caplog.clear()
    with caplog.at_level("INFO", logger="cartoagent"):
        on = D.box_frame((-832, 0, 12288, 23808), scale=8)
        padded = D.box_frame((-824, 8, 12280, 23800), scale=8, pad=8)
    assert on.size == (1640, 2976) and on.given is None and "bbox_given" not in on.describe()
    assert padded.bounds == on.bounds and padded.given is None
    assert not [r for r in caplog.records if "widened" in r.getMessage()]
