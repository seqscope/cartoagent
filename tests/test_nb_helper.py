"""The cell helper `cartoagent.nb` and the run file it writes, with the notebook's code run as plain Python:
$CARTOAGENT_NOTEBOOK says which notebook it is and `nb._cell(index)` says which cell is running. Steps run as
real processes (`plot panel` and small saved scripts need no Dataset). No kernel, no network.
"""

import json
import sys
import textwrap
from pathlib import Path

import pytest

from cartoagent import nb as nbmod
from cartoagent import notebook as NBK
from cartoagent.notebook import hashing, runfile
from helpers import notebooks as NB

DECL = "from cartoagent.nb import notebook\n\nnb = notebook(needs=[], makes=[])"
# The fixture's loose script takes `-n` and `--n`; as a keyword, n=3 is written `-n 3` (a one-letter key).

# a saved script that reads a table named as `name=path` and forgets to say so in its Record
PAIR_SCRIPT = textwrap.dedent('''\
    """Copy the first line of a table named as name=path."""
    import argparse
    import sys
    from pathlib import Path

    from cartoagent import record

    ap = argparse.ArgumentParser()
    ap.add_argument("--table", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    name, path = a.table.split("=", 1)
    print("a line for the log, not for the cell", file=sys.stderr)
    out = Path(a.out + ".txt")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(name + ": " + Path(path).read_text().splitlines()[0] + "\\n")
    record.write(a.out, outputs=[out], params={"name": name}, script=__file__)
    ''')
# a saved script that reads a table named without a folder
BARE_SCRIPT = textwrap.dedent('''\
    """Count the lines of a table."""
    import argparse
    from pathlib import Path

    from cartoagent import record

    ap = argparse.ArgumentParser()
    ap.add_argument("table")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = Path(a.out + ".txt")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(str(len(Path(a.table).read_text().splitlines())) + "\\n")
    record.write(a.out, inputs=[a.table], outputs=[out], script=__file__)
    ''')
STOP_SCRIPT = textwrap.dedent('''\
    """Stop the way a cartoagent command does when it needs a decision."""
    import json
    import sys

    print("looking at the samples", file=sys.stderr)
    print(json.dumps({"ok": False, "command": "info", "exit_code": 3, "error": "AmbiguousError",
                      "message": "the Dataset has 2 Samples: say which one", "choices": ["--sample a", "--sample b"]}))
    sys.exit(3)
    ''')
PLAIN_PDF_SCRIPT = textwrap.dedent('''\
    """Draw a line with matplotlib as it comes and save it as PDF."""
    import argparse
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from cartoagent import record
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    fig, ax = plt.subplots()
    ax.plot([0, 1], [0, 1])
    fig.savefig(a.out + ".pdf")
    record.write(a.out, inputs=[], outputs=[a.out + ".pdf"], script=__file__)
''')
SILENT_SCRIPT = '"""Write a file and no Record."""\nfrom pathlib import Path\nPath("cache").mkdir(exist_ok=True)\n' \
                'Path("cache/x.txt").write_text("x")\n'
BROKEN_SCRIPT = '"""Fail."""\nimport sys\nprint("first line", file=sys.stderr)\n' \
                'print("cannot read " + sys.argv[1], file=sys.stderr)\nsys.exit(4)\n'


@pytest.fixture
def fx(checkout, workspace, monkeypatch):
    """The small notebook Runbook, not yet run, as a personal Runbook of an isolated Workspace."""
    monkeypatch.chdir(workspace)                       # the helper changes the working folder: put it back after
    monkeypatch.delenv(NBK.ENV_CLEAN_RUN, raising=False)
    monkeypatch.delenv("JPY_SESSION_NAME", raising=False)
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    return NB.fixture_runbook(workspace / "personal", made=False)


def start(monkeypatch, path, **kw):
    monkeypatch.setenv(NBK.ENV_NOTEBOOK, str(path))
    return nbmod.notebook(**kw)


def make_tiles(monkeypatch, fx):
    nb = start(monkeypatch, fx.tiles_nb, makes=["results/tiles.a.png", "results/tiles.b.png", "results/tiles.tsv"])
    nb._cell(NB.TILES_STEP)
    return nb, nb.script("scripts/tiles.py", seed=NB.SEED, size=NB.SIZE, out="results/tiles")


def strings(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from strings(k)
            yield from strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from strings(v)
    elif isinstance(obj, str):
        yield obj


def fake_process(payload, code=0, seen=None):
    """Stands in for the process of a step: gives this JSON object and writes no file."""
    def run(self, argv, env, log_path, live=None):
        if seen is not None:
            seen.append((list(argv), dict(env)))
        return code, json.dumps(payload), []
    return run


# ---------------------------------------------------------------- finding the notebook

def test_notebook_finds_its_file_and_sets_the_working_folder(fx, monkeypatch, capsys):
    nb = start(monkeypatch, fx.panel_nb, needs=["dataset:kid"], makes=["results/panel.panel.png"])
    assert (nb.root, nb.unit, nb.path) == (fx.root, fx.panel, fx.panel_nb)
    assert Path.cwd().resolve() == fx.panel
    assert capsys.readouterr().out.splitlines() == ["working folder: items/01-panel", "- Also reads: Dataset kid"]
    assert not runfile.path_of(fx.panel_nb, partial=True).exists()         # only a clean run starts one
    # by name, from the folder the kernel started in (JupyterLab starts it in notebooks/)
    monkeypatch.delenv(NBK.ENV_NOTEBOOK)
    monkeypatch.setattr(nbmod, "_START_DIR", fx.tiles / "notebooks")
    assert nbmod.notebook(name="01-tiles.ipynb").unit == fx.tiles
    # the only notebook in the start folder; JupyterLab's variable
    assert nbmod.notebook().path == fx.tiles_nb
    monkeypatch.setenv("JPY_SESSION_NAME", str(fx.loose_nb))
    assert nbmod.notebook().path == fx.loose_nb


def test_notebook_says_what_to_do_when_it_cannot_find_its_file(fx, monkeypatch, tmp_path):
    monkeypatch.delenv(NBK.ENV_NOTEBOOK, raising=False)
    empty = tmp_path / "elsewhere"
    empty.mkdir()
    monkeypatch.setattr(nbmod, "_START_DIR", empty)
    monkeypatch.chdir(empty)
    with pytest.raises(nbmod.NotebookError, match=r"say which notebook this is: notebook\(name='x.ipynb'"):
        nbmod.notebook()
    stray = NB.write_nb(empty / "stray.ipynb", [DECL])
    with pytest.raises(nbmod.NotebookError, match="belongs in a Runbook"):
        start(monkeypatch, stray)
    with pytest.raises(nbmod.NotebookError, match="list of texts"):
        start(monkeypatch, fx.panel_nb, needs="results/x.png")


# ---------------------------------------------------------------- options

def test_options_become_command_line_words():
    words = nbmod._option_args(dict(dataset="kid", l="t12-f48", top_only=True, others="#3a3a3a", pad=25,
                                    lambda_=0.5, roi=["a.geojson", "b=c.geojson"], names=None, quiet=False))
    assert words == ["--dataset", "kid", "-l", "t12-f48", "--top-only", "--others", "#3a3a3a", "--pad", "25",
                     "--lambda", "0.5", "--roi", "a.geojson", "--roi", "b=c.geojson"]


def test_a_one_letter_keyword_is_a_one_dash_option():
    """The rule: a keyword of one letter is written with one dash (a="x" -> `-a x`), a longer one with two
    (ab="x" -> `--ab x`). So a command whose option exists only in the long form (`--a`) cannot take the keyword
    a=...: it needs the short form `-a` as well, or the words are given as they are: nb.step("cmd", "--a", "x")."""
    assert nbmod._option_args(dict(a="x", b="y")) == ["-a", "x", "-b", "y"]
    assert nbmod._option_args(dict(ab="x")) == ["--ab", "x"]
    assert nbmod._option_args(dict(a_="x", k=True, n=["1", "2"])) == ["-a", "x", "-k", "-n", "1", "-n", "2"]


def test_step_runs_the_command_in_the_unit_folder_with_out_last(fx, monkeypatch):
    seen = []
    monkeypatch.setattr(nbmod.Notebook, "_process", fake_process({"ok": True, "result": {"n": 1}}, seen=seen))
    nb = start(monkeypatch, fx.panel_nb)
    nb._cell(NB.PANEL_STEP)
    res = nb.step("draw factors", "extra", dataset="kid", top_only=True, pad=25, out="cache/maps/glom")
    argv, env = seen[0]
    assert argv == [sys.executable, "-m", "cartoagent", "--json", "draw", "factors", "extra", "--dataset", "kid",
                    "--top-only", "--pad", "25", "--out", "cache/maps/glom"]
    assert res.argv == ["cartoagent", *argv[4:]] and res.command == "cartoagent draw factors"
    assert res.result == {"n": 1} and res.exit_code == 0
    assert env["PATH"].startswith(str(Path(sys.executable).parent))
    assert env["CARTOAGENT_RUNBOOK"] == "toy"                 # the Workspace finds this folder under that name
    assert env[NBK.ENV_RECORD_ROOT] == str(fx.root)
    step = json.loads(env[NBK.ENV_STEP])
    assert step["notebook"] == fx.rel(fx.panel_nb) and step["key"] == res.key and step["reads"] == []
    # the Dataset named with --dataset is hashed from runbook.yaml
    entry = NB.read_runfile(fx.panel_nb)["steps"][0]
    assert [d["alias"] for d in entry["datasets"]] == ["kid"] and len(entry["datasets"][0]["sha256"]) == 64


def test_a_runbook_folder_outside_the_workspace_is_given_to_the_step_as_the_folder(checkout, tmp_path, monkeypatch):
    """A copy of a Runbook folder that no place cartoagent looks in holds (a copy on the Desktop, a folder from
    a colleague): its name finds nothing, so the step is given the folder itself, as `--runbook FOLDER` does,
    and finds its Datasets there. A name set for another Runbook is never passed on."""
    from cartoagent import dataset, runbook
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CARTOAGENT_RUNBOOK", "something-else")
    other = NB.fixture_runbook(tmp_path / "outside", made=False)        # not in the Workspace
    seen = []
    monkeypatch.setattr(nbmod.Notebook, "_process", fake_process({"ok": True}, seen=seen))
    nb = start(monkeypatch, other.panel_nb)
    nb._cell(NB.PANEL_STEP)
    nb.step("info", "x")
    given = seen[0][1]["CARTOAGENT_RUNBOOK"]
    assert given == str(other.root.resolve()) and seen[0][1][NBK.ENV_RECORD_ROOT] == given
    # what a command of the step does with it: the folder is found, and with it runbook.yaml and its Aliases
    assert runbook.find(given) == ("personal", Path(given))
    assert Path(dataset.runbook_aliases(given)[2]) == Path(given)


def test_a_runbook_reached_through_a_link_is_given_as_the_folder(checkout, workspace, tmp_path, monkeypatch):
    """The Workspace holds a link to the Runbook folder: the name finds it, but under a path that is not the
    one Records are written relative to. The step gets the folder itself, so no path of this computer is left
    in a Record."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    other = NB.fixture_runbook(tmp_path / "elsewhere", made=False)
    (workspace / "personal" / other.root.name).symlink_to(other.root, target_is_directory=True)
    seen = []
    monkeypatch.setattr(nbmod.Notebook, "_process", fake_process({"ok": True}, seen=seen))
    nb = start(monkeypatch, other.panel_nb)
    nb._cell(NB.PANEL_STEP)
    nb.step("info", "x")
    assert seen[0][1]["CARTOAGENT_RUNBOOK"] == str(other.root.resolve())


# ---------------------------------------------------------------- Records and the run file

def test_script_step_writes_record_and_run_file(fx, monkeypatch, capsys):
    nb, res = make_tiles(monkeypatch, fx)
    assert res.outputs == ["results/tiles.a.png", "results/tiles.b.png", "results/tiles.tsv"]
    assert res.records == ["results/tiles.provenance.json"] and res.payload is None and res.recorded
    rec = json.loads((fx.tiles / "results" / "tiles.provenance.json").read_text())
    row = {r["index"]: r for r in hashing.cells(fx.tiles_nb)}[NB.TILES_STEP]
    assert rec["step"] == {"notebook": "common/01-tiles/notebooks/01-tiles.ipynb", "reads": [],
                           "key": hashing.step_key(row["cell_sha256"], 0), "cell_sha256": row["cell_sha256"]}
    assert rec["outputs"] == [NB.TILE_A, NB.TILE_B, NB.TILE_TABLE]         # relative to the Runbook
    assert rec["script"]["path"] == "common/01-tiles/scripts/tiles.py" and rec["cwd"] == "common/01-tiles"
    # the run file is what write_runfile gives for the same step, run by hand
    got = NB.read_runfile(fx.tiles_nb)
    assert NBK.runfile_problems(got) == []
    want = NB.write_runfile(fx.tiles_nb, [{
        "cell": NB.TILES_STEP, "command": "python scripts/tiles.py", "clean": False,
        "record": "common/01-tiles/results/tiles.provenance.json", "reads": ["common/01-tiles/scripts/tiles.py"],
        "writes": [NB.TILE_A, NB.TILE_B, NB.TILE_TABLE, "common/01-tiles/results/tiles.provenance.json"]}], clean=False)
    assert got == want
    assert hashing.is_current(fx.tiles_nb, got["steps"][0])
    # the short text in the cell: command, files by link, images by link; no machine path
    out = capsys.readouterr().out
    assert "`python scripts/tiles.py --seed 1 --size 24 --out results/tiles`" in out
    assert "[results/tiles.tsv](../results/tiles.tsv)" in out and "![tiles.a.png](../results/tiles.a.png)" in out
    assert str(fx.root) not in out and nbmod.NOT_RECORDED not in out


def test_command_step_reads_needs_and_writes_are_hashed(fx, monkeypatch):
    make_tiles(monkeypatch, fx)
    (fx.root / "names").mkdir()
    (fx.root / "names" / "kid.tsv").write_text("K\tname\n0\tx\n")
    nb = start(monkeypatch, fx.panel_nb, makes=["results/panel.panel.png"], needs=[
        "../../common/01-tiles/results/tiles.*.png", "../../names/kid.tsv", "../../names/absent.tsv",
        "dataset:kid"])
    nb._cell(NB.PANEL_STEP)
    res = nb.step("plot panel", "../../common/01-tiles/results/tiles.a.png",
                  "../../common/01-tiles/results/tiles.b.png", titles="a,b", out="results/panel")
    # a step of an item notebook that says results/ writes to the item's cache/rebuilt/ (and says so)
    assert sorted(res.outputs) == ["cache/rebuilt/panel.panel.pdf", "cache/rebuilt/panel.panel.png"]
    assert not (fx.panel / "results").exists() or not any((fx.panel / "results").iterdir())
    assert f"- {nbmod.WAITS_IN_CACHE}" in res.text().splitlines()
    assert res.payload["ok"] is True and res.payload["command"] == "plot panel"
    assert len(res.warnings) == 2 and res.warnings == res.payload["warnings"]         # the whole payload is kept
    rec = json.loads((fx.panel / "cache" / "rebuilt" / "panel.panel.plot.provenance.json").read_text())
    assert rec["step"]["key"] == res.key and rec["step"]["notebook"] == fx.rel(fx.panel_nb)
    got = NB.read_runfile(fx.panel_nb)
    assert NBK.runfile_problems(got) == []
    entry = got["steps"][0]
    assert entry["command"] == "cartoagent plot panel" and entry["clean"] is False
    assert entry["record"] == "cache/items/01-panel/rebuilt/panel.panel.plot.provenance.json"
    assert entry["reads"] == [NB.file_entry(fx.root, NB.TILE_A), NB.file_entry(fx.root, NB.TILE_B)]
    # a declared need the Record does not name is hashed all the same; one already under reads is not repeated
    assert entry["needs"] == [NB.file_entry(fx.root, "names/kid.tsv")]
    assert sorted(entry["writes"], key=lambda f: f["path"]) == [
        NB.file_entry(fx.root, "cache/items/01-panel/rebuilt/panel.panel.pdf"),
        NB.file_entry(fx.root, "cache/items/01-panel/rebuilt/panel.panel.plot.provenance.json"),   # its Record
        NB.file_entry(fx.root, "cache/items/01-panel/rebuilt/panel.panel.png")]
    assert [d["alias"] for d in entry["datasets"]] == ["kid"]             # declared as dataset:kid


def test_records_of_steps_hold_no_absolute_path(fx, monkeypatch):
    make_tiles(monkeypatch, fx)
    nb = start(monkeypatch, fx.panel_nb)
    nb._cell(NB.PANEL_STEP)
    nb.step("plot panel", "../../common/01-tiles/results/tiles.a.png",
            "../../common/01-tiles/results/tiles.b.png", titles="a,b", out="results/panel")
    for path in (fx.tiles / "results" / "tiles.provenance.json",
                 fx.panel / "cache" / "rebuilt" / "panel.panel.plot.provenance.json"):
        text = path.read_text()
        assert str(fx.root) not in text and str(fx.root.parent.parent) not in text
        bad = [s for s in strings(json.loads(text)) if s.startswith(("/", "~")) or s[1:3] == ":\\"]
        assert bad == [], f"{path.name} holds a machine path: {bad}"


def test_step_process_gets_a_fixed_date(fx, monkeypatch):
    seen = []
    monkeypatch.setattr(nbmod.Notebook, "_process", fake_process({"ok": True}, seen=seen))
    monkeypatch.delenv("SOURCE_DATE_EPOCH", raising=False)
    nb = start(monkeypatch, fx.panel_nb)
    nb._cell(NB.PANEL_STEP)
    nb.step("info", "kid")
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "12345")            # one the user set is kept
    nb.step("info", "kid")
    assert [env["SOURCE_DATE_EPOCH"] for _, env in seen] == [nbmod.FIXED_DATE_EPOCH, "12345"]


def test_pdf_of_a_step_is_the_same_on_two_runs(fx, monkeypatch):
    make_tiles(monkeypatch, fx)
    nb = start(monkeypatch, fx.panel_nb)
    nb._cell(NB.PANEL_STEP)
    made = []
    for _ in range(2):
        nb.step("plot panel", "../../common/01-tiles/results/tiles.a.png",
                "../../common/01-tiles/results/tiles.b.png", titles="a,b", out="results/panel")
        made.append((fx.panel / "cache" / "rebuilt" / "panel.panel.pdf").read_bytes())
    assert made[0] == made[1]
    # a PDF that plain matplotlib writes in the step's process carries the fixed date
    (fx.panel / "scripts" / "plain.py").write_text(PLAIN_PDF_SCRIPT)
    made = []
    for _ in range(2):
        nb.script("scripts/plain.py", out="results/plain")
        made.append((fx.panel / "cache" / "rebuilt" / "plain.pdf").read_bytes())
    assert made[0] == made[1] and b"/CreationDate (D:20000101000000Z)" in made[0]


def test_text_option_shows_what_the_command_printed_without_machine_paths(fx, monkeypatch, capsys):
    cache = fx.root.parent.parent.parent / "cache"

    def process(self, argv, env, log_path, live=None):
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write("[cartoagent INFO] dataset kid: Alias in runbook toy\n"
                     "dataset   kid\n"
                     f"  cell_profiles  {cache}/remote/x/pseudobulk.tsv.gz\n"
                     f"  roi            {fx.root}/common/01-tiles/results/glom.geojson\n\n")
        return 0, json.dumps({"ok": True, "result": {}}), []
    monkeypatch.setattr(nbmod.Notebook, "_process", process)
    nb = start(monkeypatch, fx.panel_nb)
    nb._cell(NB.PANEL_STEP)
    capsys.readouterr()
    res = nb.step("info", "kid", text=True)
    assert res.argv == ["cartoagent", "info", "kid"]                     # `text` is not an option of the command
    shown = capsys.readouterr().out
    assert shown == res.text() + "\n"
    assert res.text().splitlines() == [
        "`cartoagent info kid`", "", "- made no file", "", "```text", "dataset   kid",
        "  cell_profiles  <cache>/remote/x/pseudobulk.tsv.gz",
        "  roi            common/01-tiles/results/glom.geojson", "```"]
    for bad in (str(fx.root.parent.parent.parent), str(Path.home()), "/var/folders", "[cartoagent"):
        assert bad not in shown
    # without the option the text stays in the log; long text is cut and points to the log
    assert "```" not in nb.step("info", "kid").text()
    monkeypatch.setattr(nbmod, "MAX_TEXT_LINES", 2)
    cut = nb.step("info", "kid", text=True).text().splitlines()
    assert cut[-2].startswith("... 1 more lines in cache/logs/") and cut[-1] == "```"
    # the cell with text=True is still a step cell
    assert hashing.classify('nb.step("info", "kid", text=True)') == "step"


def test_name_equals_path_argument_is_a_read(fx, monkeypatch, capsys):
    make_tiles(monkeypatch, fx)
    (fx.panel / "scripts" / "pair.py").write_text(PAIR_SCRIPT)
    nb = start(monkeypatch, fx.panel_nb, needs=["../../common/01-tiles/results/tiles.tsv"])
    nb._cell(NB.PANEL_STEP)
    capsys.readouterr()
    res = nb.script("scripts/pair.py", table="tiles=../../common/01-tiles/results/tiles.tsv", out="cache/pair")
    entry = NB.read_runfile(fx.panel_nb)["steps"][0]
    assert entry["reads"] == [NB.file_entry(fx.root, NB.TILE_TABLE),
                              NB.file_entry(fx.root, "items/01-panel/scripts/pair.py")]
    assert entry["needs"] == []                                   # it is under reads already
    assert [w["path"] for w in entry["writes"]] == ["cache/items/01-panel/pair.txt",
                                                    "cache/items/01-panel/pair.provenance.json"]
    # what the script printed is in the step's log, never in the cell
    shown = capsys.readouterr()
    assert "a line for the log" not in shown.out + shown.err
    assert res.log == f"cache/logs/{hashing.log_name(res.key)}"
    log = (fx.panel / res.log).read_text()
    assert "a line for the log, not for the cell" in log and log.startswith("$ python scripts/pair.py")
    assert not list((fx.panel / "cache" / "logs").glob("*.records"))
    # the log is at its real place in the one cache directory; <unit>/cache is the link to it
    assert (fx.panel / "cache").is_symlink()
    assert (fx.root / "cache" / "items" / "01-panel" / "logs" / hashing.log_name(res.key)).is_file()
    assert nb._unit_path(fx.root / "cache" / "items" / "01-panel" / "pair.txt") == "cache/pair.txt"


def test_starting_the_helper_makes_the_link_to_the_units_cache(fx, monkeypatch):
    import shutil
    (fx.loose / "cache").unlink()                      # a fresh clone: no link, no cache directory
    shutil.rmtree(fx.root / "cache")
    start(monkeypatch, fx.loose_nb)
    link = fx.loose / "cache"
    assert link.is_symlink() and link.readlink().as_posix() == "../../cache/common/02-loose"
    assert (fx.root / "cache" / "common" / "02-loose").is_dir()


LONG_SCRIPT = textwrap.dedent('''\
    """Write the number of gene sets in a text given as name:gene,gene;name:gene,..."""
    import argparse
    from pathlib import Path

    from cartoagent import record

    ap = argparse.ArgumentParser()
    ap.add_argument("--genes", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = Path(a.out + ".txt")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(str(len(a.genes.split(";"))) + "\\n")
    record.write(a.out, outputs=[out], params={"genes": a.genes}, script=__file__)
    ''')


def test_a_long_option_text_is_not_taken_for_a_file(fx, monkeypatch):
    """A text longer than a file name may be (a --genes list of some 300 letters) made the step stop with
    "File name too long" after the command had run well."""
    (fx.loose / "scripts" / "long.py").write_text(LONG_SCRIPT)
    genes = "Podocyte:" + ",".join(f"GENE{i}" for i in range(80)) + ";Immune:" + ",".join(f"IG{i}" for i in range(80))
    assert len(genes) > 600 and not nbmod._is_file(genes) and not nbmod._is_file("a\0b")
    nb = start(monkeypatch, fx.loose_nb)
    nb._cell(NB.LOOSE_STEP)
    res = nb.script("scripts/long.py", genes=genes, out="cache/long")
    assert (fx.loose / "cache" / "long.txt").read_text() == "2\n"
    entry = NB.read_runfile(fx.loose_nb)["steps"][0]
    assert [r["path"] for r in entry["reads"]] == ["common/02-loose/scripts/long.py"]
    assert res.key == entry["key"]


def test_a_script_of_another_folder_says_the_two_ways_out(fx, monkeypatch):
    nb = start(monkeypatch, fx.loose_nb)
    nb._cell(NB.LOOSE_STEP)
    with pytest.raises(nbmod.StepFailed) as e:
        nb.script("../01-tiles/scripts/tiles.py", out="cache/t")
    assert e.value.exit_code == 4
    assert ("is not a saved script in common/02-loose/scripts/ (a notebook runs only the scripts of its own "
            "folder: copy the script into common/02-loose/scripts/, or run the step in a notebook of the folder "
            "that owns the script)") in str(e.value)
    with pytest.raises(nbmod.StepFailed, match="there is no such file"):
        nb.script("scripts/absent.py")


def test_file_of_the_same_name_at_the_runbook_root_is_not_a_read(fx, monkeypatch):
    (fx.loose / "scripts" / "bare.py").write_text(BARE_SCRIPT)
    (fx.loose / "markers.tsv").write_text("gene\nA\n")                   # the one the script reads
    (fx.root / "markers.tsv").write_text("gene\nZ\n")                    # another file, never read
    cell = 'nb.script("scripts/bare.py", "markers.tsv", out="cache/bare")'
    path = NB.write_nb(fx.loose / "notebooks" / "bare.ipynb", [DECL, cell])
    nb = start(monkeypatch, path)
    nb._cell(1)
    nb.script("scripts/bare.py", "markers.tsv", out="cache/bare")
    rec = json.loads((fx.loose / "cache" / "bare.provenance.json").read_text())
    assert rec["argv"][2] == "markers.tsv"                               # as typed: relative to the unit
    assert rec["inputs"]["files"][0]["file"] == "common/02-loose/markers.tsv"       # relative to the Runbook
    entry = NB.read_runfile(path)["steps"][0]
    assert entry["reads"] == [NB.file_entry(fx.root, "common/02-loose/markers.tsv"),
                              NB.file_entry(fx.root, "common/02-loose/scripts/bare.py")]


def test_dataset_given_as_a_plain_word_is_listed_when_it_is_an_alias(fx, monkeypatch):
    (fx.root / "runbook.yaml").write_text("name: toy\ndatasets:\n  kid: 2026-01-kidney\n  liver: 2026-02-liver\n")
    monkeypatch.setattr(nbmod.Notebook, "_process", fake_process({"ok": True}))
    path = NB.write_nb(fx.panel / "notebooks" / "sets.ipynb", [DECL, "nb.step('draw cells', 'kid')"])
    nb = start(monkeypatch, path)
    nb._cell(1)
    nb.run_args(["draw", "cells", "kid", "--out", "cache/a"])            # the Alias as a plain word
    nb.step("draw cells", "2026-03-other", out="cache/b")                # not an Alias of this Runbook
    nb.step("plot panel", "a.png", out="cache/c")                        # no Dataset at all
    nb.step("draw cells", "kid", dataset="liver", d="elsewhere", out="cache/d")
    sets = [[d["alias"] for d in s["datasets"]] for s in NB.read_runfile(path)["steps"]]
    assert sets == [["kid"], [], [], ["liver", "elsewhere", "kid"]]
    assert NB.read_runfile(path)["steps"][0]["datasets"] == [runfile.dataset_entry(fx.root, "kid")]


def test_changed_need_is_seen_in_the_next_entry(fx, monkeypatch):
    make_tiles(monkeypatch, fx)
    note = fx.root / "markers.tsv"
    note.write_text("gene\nA\n")
    nb = start(monkeypatch, fx.panel_nb, needs=["../../markers.tsv"])
    nb._cell(NB.PANEL_STEP)
    nb.run_args(NB.PANEL_ARGS)
    first = NB.read_runfile(fx.panel_nb)["steps"][0]["needs"]
    note.write_text("gene\nB\n")
    nb._cell(NB.PANEL_STEP)
    nb.run_args(NB.PANEL_ARGS)
    second = NB.read_runfile(fx.panel_nb)["steps"]
    assert len(second) == 1                                       # running the cell again replaces its entry
    assert first[0]["path"] == second[0]["needs"][0]["path"] == "markers.tsv"
    assert first[0]["sha256"] != second[0]["needs"][0]["sha256"]


def test_two_steps_without_out_in_one_cell_get_two_entries(fx, monkeypatch):
    cells = [DECL, "nb.step('runbook list')\nnb.step('runbook list')"]
    path = NB.write_nb(fx.loose / "notebooks" / "two.ipynb", cells)
    nb = start(monkeypatch, path)
    nb._cell(1)
    a, b = nb.step("runbook list"), nb.step("runbook list")
    assert a.payload["result"]["runbooks"][0]["name"] == "toy" and a.outputs == [] and a.records == []
    steps = NB.read_runfile(path)["steps"]
    sha = hashing.cell_sha256(cells[1])
    assert [s["key"] for s in steps] == [hashing.step_key(sha, 0), hashing.step_key(sha, 1)] == [a.key, b.key]
    assert all(s["record"] is None and s["writes"] == [] for s in steps)
    assert NBK.runfile_problems(NB.read_runfile(path)) == []
    assert sorted(p.name for p in (fx.loose / "cache" / "logs").iterdir()) == \
        sorted(hashing.log_name(k) for k in (a.key, b.key))
    nb._cell(1)                                                   # run the cell again: still two entries
    nb.step("runbook list")
    nb.step("runbook list")
    assert [s["key"] for s in NB.read_runfile(path)["steps"]] == [a.key, b.key]


def test_changed_out_and_deleted_cell_leave_no_entry_that_counts(fx, monkeypatch):
    (fx.loose / "scripts" / "second.py").write_text(NB.LOOSE_SCRIPT)
    cells = [DECL, 'nb.script("scripts/loose.py", n=3, out="results/loose")',
             'nb.script("scripts/second.py", n=2, out="cache/second")']
    path = NB.write_nb(fx.loose / "notebooks" / "edit.ipynb", cells)
    nb = start(monkeypatch, path)
    nb._cell(1)
    nb.script("scripts/loose.py", n=3, out="results/loose")
    nb._cell(2)
    nb.script("scripts/second.py", n=2, out="cache/second")
    old = NB.read_runfile(path)["steps"]
    assert len(old) == 2 and all(hashing.is_current(path, s) for s in old)
    # the first cell now writes somewhere else; the second cell is deleted
    NB.write_nb(path, [DECL, 'nb.script("scripts/loose.py", n=3, out="results/moved")'])
    nb._cell(1)
    nb.script("scripts/loose.py", n=3, out="results/moved")
    steps = NB.read_runfile(path)["steps"]
    current = [s for s in steps if hashing.is_current(path, s)]
    assert len(current) == 1
    assert [w["path"] for w in current[0]["writes"]] == ["common/02-loose/results/moved.tsv",
                                                         "common/02-loose/results/moved.provenance.json"]
    stale = [s for s in steps if not hashing.is_current(path, s)]
    assert sorted(w["path"] for s in stale for w in s["writes"]) == \
        ["cache/common/02-loose/second.provenance.json", "cache/common/02-loose/second.tsv",
         "common/02-loose/results/loose.provenance.json", "common/02-loose/results/loose.tsv"]
    assert NBK.runfile_problems(NB.read_runfile(path)) == []


def test_text_that_is_not_in_the_saved_file_is_not_recorded(fx, monkeypatch, capsys):
    nb = start(monkeypatch, fx.loose_nb)
    nb._cell(source='nb.script("scripts/loose.py", n=5, out="results/loose")')       # typed, not saved
    capsys.readouterr()
    res = nb.script("scripts/loose.py", n=5, out="results/loose")
    assert (fx.loose / "results" / "loose.tsv").is_file()                # the step ran
    assert res.recorded is False and NB.read_runfile(fx.loose_nb) is None
    assert nbmod.NOT_RECORDED in capsys.readouterr().out
    record = fx.loose / "results" / "loose.provenance.json"
    step = json.loads(record.read_text())["step"]                        # the Record says it has no entry
    assert step["recorded"] is False and step["cell_sha256"] == hashing.cell_sha256(
        'nb.script("scripts/loose.py", n=5, out="results/loose")')
    # no cell named at all (plain Python): the same, the Record names no cell, and each step has its own key
    # and its own log file
    plain = start(monkeypatch, fx.loose_nb)
    a = plain.script("scripts/loose.py", n=5, out="results/loose")
    step = json.loads(record.read_text())["step"]
    assert step["recorded"] is False and step["cell_sha256"] is None and step["key"] == a.key
    b = plain.script("scripts/loose.py", n=5, out="results/loose")
    assert a.recorded is False and b.recorded is False
    assert a.key != b.key and a.log != b.log and (fx.loose / a.log).is_file() and (fx.loose / b.log).is_file()
    assert NB.read_runfile(fx.loose_nb) is None
    # the saved text, with spaces at the line ends, is the cell
    nb._cell(source=NB.LOOSE_CELLS[1] + "   \n\n")
    assert nb.script("scripts/loose.py", n=NB.ROWS, out="results/loose").recorded is True
    assert len(NB.read_runfile(fx.loose_nb)["steps"]) == 1


def test_run_args_with_reads(fx, monkeypatch):
    make_tiles(monkeypatch, fx)
    nb = start(monkeypatch, fx.panel_nb)
    view = fx.panel / "cache" / "fig.view.json"
    view.write_text('{"view": 1}\n')
    nb._cell(NB.PANEL_STEP)
    res = nb.run_args(["cartoagent", *NB.PANEL_ARGS], reads=["cache/fig.view.json"])
    assert NB.PANEL_ARGS[-2:] == ["--out", "results/panel"]          # an item: written to cache/rebuilt/
    assert res.command == "cartoagent plot panel"
    assert res.argv == ["cartoagent", *NB.PANEL_ARGS[:-1], "cache/rebuilt/panel"]
    rec = json.loads((fx.panel / "cache" / "rebuilt" / "panel.panel.plot.provenance.json").read_text())
    assert rec["step"]["reads"] == ["cache/items/01-panel/fig.view.json"]
    entry = NB.read_runfile(fx.panel_nb)["steps"][0]
    assert [r["path"] for r in entry["reads"]] == [NB.TILE_A, NB.TILE_B, "cache/items/01-panel/fig.view.json"]


def test_draw_runs_each_command_of_a_description_and_out_goes_through_the_hook(fx, monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(nbmod.Notebook, "_process", fake_process({"ok": True}, seen=seen))

    class Desc:
        reads = ["cache/fig.view.json"]

        def draw_commands(self, out):
            return [["draw", "factors", "kid", "--out", out], ["draw", "cells", "kid", f"--out={out}-cells"]]

    # the rule: only in a notebook of an Item folder, and only for results/
    common = start(monkeypatch, fx.tiles_nb)
    assert [common._out_path(o) for o in ("results/x", "cache/x")] == ["results/x", "cache/x"]
    item = start(monkeypatch, fx.panel_nb)
    assert [item._out_path(o) for o in ("results/x", "results", "cache/x", "results-x", "../results/x")] == \
        ["cache/rebuilt/x", "cache/rebuilt", "cache/x", "results-x", "../results/x"]
    (fx.panel / "cache" / "fig.view.json").write_text("{}")
    item._cell(NB.PANEL_STEP)
    results = item.draw(Desc(), out="results/panel_a")
    assert [r.command for r in results] == ["cartoagent draw factors", "cartoagent draw cells"]
    assert [a[0][4:] for a in seen] == [["draw", "factors", "kid", "--out", "cache/rebuilt/panel_a"],
                                        ["draw", "cells", "kid", "--out=cache/rebuilt/panel_a-cells"]]
    assert json.loads(seen[0][1][NBK.ENV_STEP])["reads"] == ["cache/items/01-panel/fig.view.json"]
    item.step("plot panel", "a.png", out="results/p")
    assert seen[-1][0][-2:] == ["--out", "cache/rebuilt/p"]
    entries = NB.read_runfile(fx.panel_nb)["steps"]
    assert [e["key"].split(":")[1] for e in entries] == ["0", "1", "2"]
    assert all(e["reads"][0]["path"] == "cache/items/01-panel/fig.view.json" for e in entries[:2])

    class Noted(Desc):                                  # what only the map shows is said before the steps run
        def map_only_notes(self):
            return ["layer 2 (cells) is switched off on the map; the static image draws it"]

    capsys.readouterr()
    assert len(item.draw(Noted(), out="results/panel_b")) == 2
    assert "note: layer 2 (cells) is switched off on the map; the static image draws it" in capsys.readouterr().out


# ---------------------------------------------------------------- what the result carries and shows

def test_result_keeps_names_and_says_when_draft_names_were_used(fx, monkeypatch, capsys):
    payload = {"ok": True, "command": "draw factors", "exit_code": 0, "result": {"k": 3},
               "warnings": ["2 factors have no approved name"],
               "names": {"kid": {"t12-f48": {"source_counts": {"runbook": 2}, "draft_used": True, "n": 12}}},
               "genes_all_kept": {"kid/s1": {"kept": 0.98}}}
    monkeypatch.setattr(nbmod.Notebook, "_process", fake_process(payload))
    nb = start(monkeypatch, fx.panel_nb)
    nb._cell(NB.PANEL_STEP)
    capsys.readouterr()
    res = nb.step("draw factors", dataset="kid", draft_names=True, out="cache/maps/glom")
    assert res.payload == payload and res.names == payload["names"] and res.result == {"k": 3}
    assert res.genes_all_kept == payload["genes_all_kept"] and res.draft_names_used
    out = capsys.readouterr().out
    assert "- draft names used" in out and "- warning: 2 factors have no approved name" in out
    assert "`cartoagent draw factors --dataset kid --draft-names --out cache/maps/glom`" in out
    payload["names"]["kid"]["t12-f48"]["draft_used"] = False
    nb._cell(NB.PANEL_STEP)
    assert "draft names used" not in nb.step("draw factors", dataset="kid", out="cache/maps/glom").text()


def test_exit_3_raises_step_stopped_with_the_choices(fx, monkeypatch):
    (fx.loose / "scripts" / "stop.py").write_text(STOP_SCRIPT)
    nb = start(monkeypatch, fx.loose_nb)
    nb._cell(NB.LOOSE_STEP)
    with pytest.raises(nbmod.StepStopped) as e:
        nb.script("scripts/stop.py")
    err = e.value
    assert err.exit_code == 3 and err.choices == ["--sample a", "--sample b"]
    assert err.message == "the Dataset has 2 Samples: say which one" and err.payload["error"] == "AmbiguousError"
    shown = "\n".join(err._render_traceback_())
    assert shown.startswith("StepStopped: the Dataset has 2 Samples")
    assert nbmod.STOP_LINE in shown and "  - --sample a" in shown and "  - --sample b" in shown
    assert "looking at the samples" not in shown and "looking at the samples" in (fx.loose / err.log).read_text()
    assert NB.read_runfile(fx.loose_nb) is None                   # a step that stopped leaves no entry
    # the command line itself: exit 3 from a real cartoagent command
    monkeypatch.setattr(nbmod.Notebook, "_process", fake_process(
        {"ok": False, "exit_code": 3, "message": "which tier?", "choices": ["--personal", "--group lab"]}, code=3))
    with pytest.raises(nbmod.StepStopped) as e:
        nb.step("runbook new", "x")
    assert e.value.choices == ["--personal", "--group lab"]


def test_failed_step_and_script_without_record(fx, monkeypatch):
    (fx.loose / "scripts" / "silent.py").write_text(SILENT_SCRIPT)
    (fx.loose / "scripts" / "broken.py").write_text(BROKEN_SCRIPT)
    nb = start(monkeypatch, fx.loose_nb)
    nb._cell(NB.LOOSE_STEP)
    with pytest.raises(nbmod.StepFailed, match="without writing a Record") as e:
        nb.script("scripts/silent.py")
    assert e.value.exit_code == 4 and "record.write" in e.value.message
    with pytest.raises(nbmod.StepFailed) as e:
        nb.script("scripts/broken.py", str(fx.root / "names" / "x.tsv"))
    assert e.value.exit_code == 4 and e.value.tail == ["first line", "cannot read names/x.tsv"]
    assert str(fx.root) not in str(e.value) and "cache/logs/" in str(e.value)
    with pytest.raises(nbmod.StepFailed, match="not a saved script"):
        nb.script("../../README.md")
    # a real command that fails: its message comes back
    with pytest.raises(nbmod.StepFailed) as e:
        nb.step("plot panel", "results/absent.png", out="cache/p")
    assert e.value.exit_code == 4 and "absent.png" in e.value.message and e.value.payload["ok"] is False
    assert NB.read_runfile(fx.loose_nb) is None


# ---------------------------------------------------------------- a clean run

def test_clean_run_collects_steps_in_the_partial_file(fx, monkeypatch):
    nb, _ = make_tiles(monkeypatch, fx)                           # by hand first: clean is false
    by_hand = NB.read_runfile(fx.tiles_nb)
    assert by_hand["steps"][0]["clean"] is False and by_hand["clean"] is None
    monkeypatch.setenv(NBK.ENV_CLEAN_RUN, "1")
    nb = start(monkeypatch, fx.tiles_nb)
    part = runfile.load(fx.tiles_nb, partial=True)
    assert part == runfile.empty("common/01-tiles/notebooks/01-tiles.ipynb")
    nb._cell(NB.TILES_STEP)
    nb.script("scripts/tiles.py", seed=NB.SEED, size=NB.SIZE, out="results/tiles")
    assert NB.read_runfile(fx.tiles_nb) == by_hand                # the run file is not touched during the run
    part = runfile.load(fx.tiles_nb, partial=True)
    assert [s["clean"] for s in part["steps"]] == [True]
    block = {"ok": True, "date": NB.CLEAN_DATE, "code_sha256": hashing.code_sha256(fx.tiles_nb), "seconds": 1,
             "cartoagent": {"version": "0.1.0", "commit": None}}
    out = runfile.finish_clean(fx.tiles_nb, block)
    assert out == runfile.path_of(fx.tiles_nb) and not runfile.path_of(fx.tiles_nb, partial=True).exists()
    got = NB.read_runfile(fx.tiles_nb)
    want = NB.write_runfile(fx.tiles_nb, [{
        "cell": NB.TILES_STEP, "command": "python scripts/tiles.py",
        "record": "common/01-tiles/results/tiles.provenance.json", "reads": ["common/01-tiles/scripts/tiles.py"],
        "writes": [NB.TILE_A, NB.TILE_B, NB.TILE_TABLE, "common/01-tiles/results/tiles.provenance.json"]}], clean={"cartoagent": block["cartoagent"]})
    assert got == want


def test_clean_run_notes_a_stop_and_set_failure_keeps_the_old_steps(fx, monkeypatch):
    make_tiles(monkeypatch, fx)
    before = NB.read_runfile(fx.tiles_nb)
    (fx.tiles / "scripts" / "stop.py").write_text(STOP_SCRIPT)
    monkeypatch.setenv(NBK.ENV_CLEAN_RUN, "1")
    nb = start(monkeypatch, fx.tiles_nb)
    nb._cell(NB.TILES_STEP)
    with pytest.raises(nbmod.StepStopped):
        nb.script("scripts/stop.py")
    fail = runfile.load(fx.tiles_nb, partial=True)["last_failure"]
    assert fail["kind"] == "stop" and fail["exit_code"] == 3 and fail["choices"] == ["--sample a", "--sample b"]
    assert fail["cell_index"] == NB.TILES_STEP and fail["cell_id"] == f"c{NB.TILES_STEP}"
    assert fail["code_sha256"] == hashing.code_sha256(fx.tiles_nb)
    runfile.set_failure(fx.tiles_nb, fail)
    after = NB.read_runfile(fx.tiles_nb)
    assert after["steps"] == before["steps"] and after["last_failure"] == fail
    assert NBK.runfile_problems(after) == [] and not runfile.path_of(fx.tiles_nb, partial=True).exists()
    # a notebook that never ran: a run file with no steps and the failure
    runfile.set_failure(fx.loose_nb, fail, notebook_rel=fx.rel(fx.loose_nb))
    assert NB.read_runfile(fx.loose_nb) == dict(runfile.empty(fx.rel(fx.loose_nb)), last_failure=fail)


# ---------------------------------------------------------------- in a kernel

class StandInShell:
    """What the helper asks of IPython in a kernel: the request being answered holds the running cell's text."""

    def __init__(self):
        self.user_ns = {}
        self.kernel = self
        self.msg_id, self.code = "m1", ""

    def get_parent(self):
        return {"header": {"msg_id": self.msg_id}, "content": {"code": self.code}}


def test_cell_text_comes_from_the_kernel_and_the_live_lines_are_replaced(fx, monkeypatch):
    shell, shown = StandInShell(), []
    monkeypatch.setattr(nbmod, "_shell", lambda: shell)

    def display(bundle, metadata=None, display_id=None, update=False):
        shown.append((update, display_id, bundle.get("text/markdown") or bundle["text/plain"]))
        return "d1" if display_id is True else display_id
    monkeypatch.setattr(nbmod, "_display", display)
    monkeypatch.setattr(nbmod.Notebook, "_process", fake_process({"ok": True}))
    cell = "nb.step('info', 'x')\nnb.step('info', 'y')"
    path = NB.write_nb(fx.loose / "notebooks" / "live.ipynb", [DECL, cell])
    nb = start(monkeypatch, path)
    # text typed in the front end and not saved: the step runs and is not recorded
    shell.code = "nb.step('info', 'z')"
    res = nb.step("info", "z")
    assert res.recorded is False and NB.read_runfile(path) is None
    # one display for the step: first the running line, then the short text in its place
    assert [(u, i) for u, i, _ in shown] == [(False, True), (True, "d1")]
    assert shown[0][2] == "running: cartoagent info z"
    assert shown[1][2] == res.text() and nbmod.NOT_RECORDED in shown[1][2]
    # the saved text: recorded, and two steps of one run of the cell are counted 0 and 1
    shell.msg_id, shell.code = "m2", cell
    a, b = nb.step("info", "x"), nb.step("info", "y")
    sha = hashing.cell_sha256(cell)
    assert a.recorded and b.recorded and [a.key, b.key] == [hashing.step_key(sha, 0), hashing.step_key(sha, 1)]
    # the cell is run again (a new request): the count starts again and the entries are replaced
    shell.msg_id = "m3"
    assert nb.step("info", "x").key == a.key
    assert [s["key"] for s in NB.read_runfile(path)["steps"]] == [a.key]
    # a clean run shows no live lines
    monkeypatch.setenv(NBK.ENV_CLEAN_RUN, "1")
    clean = start(monkeypatch, path)
    shown.clear()
    clean.step("info", "x")
    assert [(u, i) for u, i, _ in shown] == [(False, None)]


def test_steps_run_in_a_real_kernel(fx, monkeypatch, tmp_path):
    pytest.importorskip("nbclient")
    pytest.importorskip("ipykernel")
    import nbformat
    from nbclient import NotebookClient
    # a kernel that is this Python, whatever kernels the machine has
    spec = tmp_path / "jupyter" / "kernels" / "cartoagent-test"
    spec.mkdir(parents=True)
    (spec / "kernel.json").write_text(json.dumps({
        "argv": [sys.executable, "-m", "ipykernel_launcher", "-f", "{connection_file}"],
        "display_name": "cartoagent test", "language": "python"}))
    monkeypatch.setenv("JUPYTER_PATH", str(tmp_path / "jupyter"))
    # the tiles notebook, with one more step whose script prints to stderr
    (fx.tiles / "scripts" / "pair.py").write_text(PAIR_SCRIPT)
    noisy = 'nb.script("scripts/pair.py", table="tiles=results/tiles.tsv", out="cache/pair")'
    NB.write_nb(fx.tiles_nb, NB.TILES_CELLS + [noisy])
    monkeypatch.setenv(NBK.ENV_NOTEBOOK, str(fx.tiles_nb))
    nb = nbformat.read(fx.tiles_nb, as_version=4)
    NotebookClient(nb, timeout=180, kernel_name="cartoagent-test",
                   resources={"metadata": {"path": str(fx.tiles_nb.parent)}}).execute()
    # both steps are recorded under the hash of their cell
    rows = {r["index"]: r for r in hashing.cells(fx.tiles_nb)}
    steps = NB.read_runfile(fx.tiles_nb)["steps"]
    assert [s["key"] for s in steps] == [hashing.step_key(rows[i]["cell_sha256"], 0) for i in (NB.TILES_STEP, 5)]
    assert [s["command"] for s in steps] == ["python scripts/tiles.py", "python scripts/pair.py"]
    assert all(s["clean"] is False and hashing.is_current(fx.tiles_nb, s) for s in steps)
    # each step cell holds one output: the short text, put in the place of the live lines
    for i, command in ((NB.TILES_STEP, "`python scripts/tiles.py --seed 1 --size 24 --out results/tiles`"),
                       (5, "`python scripts/pair.py --table tiles=results/tiles.tsv --out cache/pair`")):
        outs = nb.cells[i].outputs
        assert [o.output_type for o in outs] == ["display_data"]
        text = outs[0].data["text/markdown"]
        assert text.startswith(command) and "- made: " in text
        assert "running:" not in text and nbmod.NOT_RECORDED not in text
    assert "![tiles.a.png](../results/tiles.a.png)" in nb.cells[NB.TILES_STEP].outputs[0].data["text/markdown"]
    # nothing a step printed is in the notebook, and no machine path
    stored = json.dumps([c.get("outputs", []) for c in nb.cells])
    assert "a line for the log" not in stored and '"stderr"' not in stored and str(fx.root) not in stored
    assert "a line for the log" in (fx.tiles / "cache" / "logs" / hashing.log_name(steps[1]["key"])).read_text()


# ---------------------------------------------------------------- the run file on its own

def test_put_steps_replaces_the_entries_of_one_cell():
    def e(cell, n):
        return {"key": f"{cell}:{n}", "cell_sha256": cell}
    obj = {"steps": [e("a", 0), e("b", 0), e("b", 1), e("c", 0)]}
    runfile.put_steps(obj, "b", [e("b", 0)])
    assert [s["key"] for s in obj["steps"]] == ["a:0", "b:0", "c:0"]
    runfile.put_steps(obj, "d", [e("d", 0), e("d", 1)])
    assert [s["key"] for s in obj["steps"]] == ["a:0", "b:0", "c:0", "d:0", "d:1"]
    runfile.put_steps(obj, "a", [])
    assert [s["key"] for s in obj["steps"]] == ["b:0", "c:0", "d:0", "d:1"]


def test_file_and_dataset_entries(fx, tmp_path):
    (fx.root / "runbook.yaml").write_text(
        "name: toy\ndatasets:\n  kid: 2026-01-kidney\n  here:\n    local: data/run1\n    public: 2026-02-x\n")
    (fx.root / "data" / "run1").mkdir(parents=True)
    (fx.root / "data" / "run1" / "catalog.yaml").write_text("id: run1\n")
    inside = runfile.file_entry(fx.root / "README.md", fx.root)
    assert inside == NB.file_entry(fx.root, "README.md")
    outside = tmp_path / "far.txt"
    outside.write_text("x")
    assert runfile.file_entry(outside, fx.root)["path"] == str(outside.resolve())     # outside the Runbook
    kid = runfile.dataset_entry(fx.root, "kid")
    assert set(kid) == {"alias", "sha256"} and kid == runfile.dataset_entry(fx.root, "kid")
    here = runfile.dataset_entry(fx.root, "here")
    assert len(here["catalog_sha256"]) == 64
    (fx.root / "data" / "run1" / "catalog.yaml").write_text("id: run2\n")
    assert runfile.dataset_entry(fx.root, "here")["catalog_sha256"] != here["catalog_sha256"]
    (fx.root / "runbook.yaml").write_text("name: toy\ndatasets:\n  kid: 2026-03-kidney\n")
    assert runfile.dataset_entry(fx.root, "kid")["sha256"] != kid["sha256"]
    assert runfile.load(fx.panel_nb) is None and runfile.path_of(fx.panel_nb).name == "01-panel.run.json"


# ---------------------------------------------------------------- show and table

def test_show_gives_a_link_and_stores_the_image_only_with_the_flag(fx, monkeypatch):
    make_tiles(monkeypatch, fx)
    shown = []
    monkeypatch.setattr(nbmod, "_display", lambda bundle, metadata=None, **kw: shown.append((bundle, metadata)))
    nb = start(monkeypatch, fx.tiles_nb)
    (fx.tiles / "results" / "tiles.a.caption.md").write_text("Tile a, drawn from the seed.\n")
    nb.show("results/tiles.a.png", "results/tiles.b.png")
    assert [b["text/markdown"] for b, _ in shown] == [
        "![tiles.a.png](../results/tiles.a.png)\n\nTile a, drawn from the seed.", "![tiles.b.png](../results/tiles.b.png)"]
    assert not any(k.startswith("image/") for b, _ in shown for k in b)
    shown.clear()
    nb.show("results/tiles.a.png", caption=False, width=200)
    nb.show("../../common/01-tiles/results/absent.png")
    assert shown[0][0]["text/markdown"] == '<img src="../results/tiles.a.png" alt="tiles.a.png" width="200">'
    assert "not there yet" in shown[1][0]["text/markdown"]
    shown.clear()
    stored = start(monkeypatch, fx.tiles_nb, embed_images=True)
    stored.show("results/tiles.a.png", caption=False)
    import base64
    assert base64.b64decode(shown[0][0]["image/png"]) == (fx.tiles / "results" / "tiles.a.png").read_bytes()
    assert len(shown) == 1 and "text/markdown" not in shown[0][0]


def test_show_in_an_item_notebook_adds_the_new_image_without_storing_it(fx, monkeypatch):
    from PIL import Image
    shown = []
    monkeypatch.setattr(nbmod, "_display", lambda bundle, metadata=None, **kw: shown.append((bundle, metadata)))
    nb = start(monkeypatch, fx.panel_nb)
    kept, new = fx.panel / "results" / "panel.panel.png", fx.panel / "cache" / "rebuilt" / "panel.panel.png"
    link, new_link = "![panel.panel.png](../results/panel.panel.png)", "![panel.panel.png](../cache/rebuilt/panel.panel.png)"
    for p in (kept, new):
        p.parent.mkdir(parents=True, exist_ok=True)
    # nothing kept yet, a new image waits: the stored text is the link to results/; the new one is shown beside it
    Image.new("RGB", (8, 6), (1, 2, 3)).save(new)
    nb.show("results/panel.panel.png")
    assert [(b["text/markdown"], m) for b, m in shown[:1]] == [(link, None)]
    assert len(shown) == 2 and shown[1][1] == {"cartoagent": "transient"}
    assert shown[1][0]["text/markdown"] == f"**new (not accepted)**: `cache/rebuilt/panel.panel.png`\n\n{new_link}"
    # the kept image has the same picture (other bytes): only the stored link
    shown.clear()
    Image.new("RGB", (8, 6), (1, 2, 3)).save(kept, compress_level=1)
    nb.show("results/panel.panel.png")
    assert [(b["text/markdown"], m) for b, m in shown] == [(link, None)]
    # another picture waits: the same stored text as before, then the new one in a display that is not stored
    shown.clear()
    Image.new("RGB", (8, 6), (9, 9, 9)).save(new)
    nb.show("results/panel.panel.png", width=120)
    assert [m for _, m in shown] == [None, {"cartoagent": "transient"}]
    assert shown[0][0]["text/markdown"] == '<img src="../results/panel.panel.png" alt="panel.panel.png" width="120">'
    assert "new (not accepted)" in shown[1][0]["text/markdown"] and 'width="120"' in shown[1][0]["text/markdown"]
    # a common notebook never looks in cache/rebuilt/
    make_tiles(monkeypatch, fx)
    shown.clear()
    (fx.tiles / "cache" / "rebuilt").mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 6), (9, 9, 9)).save(fx.tiles / "cache" / "rebuilt" / "tiles.a.png")
    start(monkeypatch, fx.tiles_nb).show("results/tiles.a.png", caption=False)
    assert [(b["text/markdown"], m) for b, m in shown] == [("![tiles.a.png](../results/tiles.a.png)", None)]


def test_table_shows_the_first_rows_by_header_name(fx, monkeypatch, capsys):
    make_tiles(monkeypatch, fx)
    nb = start(monkeypatch, fx.tiles_nb)
    capsys.readouterr()
    nb.table("results/tiles.tsv", rows=1, columns=["size", "tile"])
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].split() == ["size", "tile"] and lines[2].split() == ["24", "a"] and lines[3] == "(1 of 2 rows)"
    with pytest.raises(KeyError, match="no column nope"):
        nb.table("results/tiles.tsv", columns=["nope"])


# ---------------------------------------------------------------- the order and the folding of a step's text

def step_result(warnings=(), draft=False, outputs=("results/a.png", "results/a.tsv"), note=None, plain=None):
    payload = {"ok": True, "warnings": list(warnings),
               "names": {"kid": {"t12-f48": {"draft_used": draft}}}}
    return nbmod.StepResult("cartoagent plot dotplot", ["cartoagent", "plot", "dotplot", "--out", "results/a"], 0,
                            payload, [], list(outputs), "cache/logs/x.log", "k:0", True,
                            links={o: "../" + o for o in outputs}, note=note, plain=plain)


def test_step_text_shows_warnings_then_the_picture_then_the_files_then_the_notes():
    res = step_result(warnings=["the panel has 3 genes that are not in the table"], note=[nbmod.WAITS_IN_CACHE])
    assert res.text().split("\n") == [
        "`cartoagent plot dotplot --out results/a`", "",
        "- warning: the panel has 3 genes that are not in the table", "",
        "![a.png](../results/a.png)", "",
        "- made: [results/a.png](../results/a.png), [results/a.tsv](../results/a.tsv)",
        f"- {nbmod.WAITS_IN_CACHE}"]
    # with nothing to warn about, the picture comes right after the command
    assert step_result().text().split("\n")[:3] == ["`cartoagent plot dotplot --out results/a`", "",
                                                    "![a.png](../results/a.png)"]


def test_lines_said_several_times_are_shown_once_with_their_count():
    same = "kid t12-f48: draft names applied for K 0-47 (--draft-names): outputs and captions must say 'draft names'"
    other = "kid scres1: draft names applied for K 0-12 (--draft-names): outputs and captions must say 'draft names'"
    # the cell asked for draft names: the lines that say so are one note, after the picture
    res = step_result(warnings=[same] * 5 + [other] * 2, draft=True)
    lines = res.text().split("\n")
    assert "warning" not in res.text() and lines[-1] == "- draft names used (said 7 times)"
    assert lines.index("![a.png](../results/a.png)") < lines.index("- draft names used (said 7 times)")
    assert res.warnings == [same] * 5 + [other] * 2                    # the agent still gets every line
    assert step_result(warnings=[same], draft=True).text().split("\n")[-1] == "- draft names used"
    # any other warning stays a warning, in full, above the picture; the same one twice is shown once
    res = step_result(warnings=["the table is empty", same, "the table is empty", "3 genes are missing"], draft=True)
    lines = res.text().split("\n")
    assert lines[2:4] == ["- warning: the table is empty (said 2 times)", "- warning: 3 genes are missing"]
    assert lines.index("- warning: 3 genes are missing") < lines.index("![a.png](../results/a.png)")
    assert lines[-1] == "- draft names used" and len(res.warnings) == 4
    # the cell did not ask for draft names: a line about them is a warning like any other
    assert f"- warning: {same}" in step_result(warnings=[same]).text()


def test_file_in_a_working_folder_is_named_without_a_link(fx, monkeypatch):
    nb = start(monkeypatch, fx.loose_nb, makes=["results/loose.tsv"])
    nb._cell(NB.LOOSE_STEP)
    kept = nb.script("scripts/loose.py", n=NB.ROWS, out="results/loose")
    assert "- made: [results/loose.tsv](../results/loose.tsv)" in kept.text()
    # cache/ is never kept in git: a link to it would do nothing on a copy that came through git
    nb._cell(source="nb.script('scripts/loose.py', n=2, out='cache/try')")
    tried = nb.script("scripts/loose.py", n=2, out="cache/try")
    assert tried.outputs == ["cache/try.tsv"]
    assert "- made: `cache/try.tsv` (not kept in git; a working file of this computer)" in tried.text()
    assert "](../cache/" not in tried.text()


def test_a_result_that_is_a_page_is_named_without_a_link(fx, monkeypatch):
    """A step may make an .html file as a result (an interactive flow picture). JupyterLab does not show such a
    page properly, so what the cell stores gives its path and says how to open it, and never links to it, also
    when the file is kept in git."""
    from cartoagent import nb as helper
    nb = start(monkeypatch, fx.loose_nb, makes=["results/loose.tsv"])
    page = "common/02-loose/results/flow.sankey.html"
    assert nb._no_link("common/02-loose/results/loose.tsv") is None
    assert nb._no_link(page) == helper.HTML_NOT_LINKED and "double-click" in helper.HTML_NOT_LINKED
    assert nb._ref(page) == f"`{page}` ({helper.HTML_NOT_LINKED})" and "](" not in nb._ref(page)
    # the text of a step that made one: the table by link, the page by its path
    made = ["results/flow.sankey.html", "results/loose.tsv"]
    res = helper.StepResult("cartoagent sankey", ["cartoagent", "sankey"], 0, {}, [], made, None, "k:0", True,
                            links={o: f"../{o}" for o in made},
                            plain={made[0]: nb._no_link("common/02-loose/" + made[0])})
    text = res.text()
    assert f"`results/flow.sankey.html` ({helper.HTML_NOT_LINKED})" in text
    assert "[results/loose.tsv](../results/loose.tsv)" in text and ".html](" not in text


# ---------------------------------------------------------------- what the first cell shows

def displays(monkeypatch):
    shown = []

    def display(bundle, metadata=None, display_id=None, update=False):
        shown.append((bundle.get("text/markdown"), metadata))
        return display_id
    monkeypatch.setattr(nbmod, "_display", display)
    return shown


def test_first_cell_links_the_notebooks_it_reads_from(fx, monkeypatch, tmp_path):
    shown = displays(monkeypatch)
    needs = ["../../common/01-tiles/results/tiles.*.png", "../../common/02-loose/results/loose.tsv",
             "../../names/kid.tsv", "results/own.tsv", "dataset:kid", str(tmp_path / "elsewhere.tsv"),
             "../../../outside.tsv"]
    start(monkeypatch, fx.panel_nb, needs=needs)
    assert shown == [(
        "- Reads from:\n"                                  # several notebooks: one line each
        "  - [common/01-tiles](../../../common/01-tiles/notebooks/01-tiles.ipynb)\n"
        "  - [common/02-loose](../../../common/02-loose/notebooks/02-loose.ipynb)\n"
        "- Also reads: Dataset kid; `names/kid.tsv` (no notebook makes these); 2 files outside the Runbook", None)]
    assert str(tmp_path) not in shown[0][0]
    for address in ("../../../common/01-tiles/notebooks/01-tiles.ipynb",
                    "../../../common/02-loose/notebooks/02-loose.ipynb"):
        assert (fx.panel_nb.parent / address).resolve().is_file()
    # a unit with two notebooks is named without a link: the needs list does not say which one is meant
    NB.write_nb(fx.tiles / "notebooks" / "01-more.ipynb", [DECL])
    del shown[:]
    start(monkeypatch, fx.panel_nb, needs=needs[:1])
    assert shown == [("- Reads from: `common/01-tiles`", None)]
    # a notebook that reads nothing shows only its working folder
    del shown[:]
    start(monkeypatch, fx.loose_nb)
    assert shown == []


def test_first_cell_names_no_page_for_the_web_browser(fx, monkeypatch):
    """A notebook links only to notebooks: even with a guide.html or an old page beside the notebook, the first
    cell shows nothing more when it is run by hand."""
    shown = displays(monkeypatch)
    (fx.root / "guide.html").write_text("<!doctype html>\n")
    (fx.tiles / "notebooks" / "01-tiles.html").write_text("<!doctype html>\n")
    start(monkeypatch, fx.tiles_nb)
    assert shown == []
    monkeypatch.setenv(NBK.ENV_CLEAN_RUN, "1")
    start(monkeypatch, fx.tiles_nb)
    assert shown == []


def test_step_run_by_hand_writes_no_status_file(fx, monkeypatch):
    (fx.root / "index.html").write_text("<!doctype html>\n")
    make_tiles(monkeypatch, fx)
    assert not (fx.root / "cache" / "status.js").exists()


# ---------------------------------------------------------------- previews of cache images (ADR 0021)

def test_a_cache_image_is_shown_by_its_preview_and_a_rebuilt_item_image_by_results(fx, monkeypatch):
    from PIL import Image
    from cartoagent.notebook import layout, previews
    make_tiles(monkeypatch, fx)
    nb = start(monkeypatch, fx.tiles_nb, makes=["results/tiles.a.png"])
    nb._cell(source='nb.script("scripts/tiles.py", seed=1, size=8, out="cache/maps/try")')
    res = nb.script("scripts/tiles.py", seed=1, size=8, out="cache/maps/try")
    text = res.text()
    # the stored text links the preview, and the "made:" list still names the real file
    assert "![try.a.png](../previews/01-tiles/maps--try.a.png)" in text
    assert "`cache/maps/try.a.png` (not kept in git; a working file of this computer)" in text
    assert "](../cache/" not in text and "](../../../cache/" not in text
    folder = layout.previews_dir(fx.tiles, fx.tiles_nb)
    assert sorted(p.name for p in folder.iterdir()) == ["maps--try.a.png", "maps--try.b.png"]
    with Image.open(folder / "maps--try.a.png") as im:
        assert max(im.size) <= NBK.PREVIEW_MAX_PX
    # a preview is written again when the step runs again, with the same bytes for the same image
    before = (folder / "maps--try.a.png").read_bytes()
    (folder / "maps--try.a.png").write_bytes(b"old")
    nb.script("scripts/tiles.py", seed=1, size=8, out="cache/maps/try")
    assert (folder / "maps--try.a.png").read_bytes() == before
    # nb.show of a cache image stores the link to the preview too
    shown = []
    monkeypatch.setattr(nbmod, "_display", lambda bundle, **kw: shown.append(bundle))
    nb.show("cache/maps/try.b.png", caption=False)
    assert shown[-1]["text/markdown"] == "![try.b.png](../previews/01-tiles/maps--try.b.png)"
    # a larger image is made smaller; an image outside the cache gets no preview
    big = layout.cache_dir(fx.tiles) / "big.png"
    Image.new("RGB", (2400, 600), (10, 20, 30)).save(big)
    made = previews.write(fx.tiles_nb, "cache/big.png")
    with Image.open(made) as im:
        assert im.size == (1000, 250) and im.format == "PNG"
    assert previews.link(fx.tiles_nb, big) == "../previews/01-tiles/big.png"
    assert previews.write(fx.tiles_nb, fx.tiles / "results" / "tiles.a.png") is None
    (layout.cache_dir(fx.tiles) / "bad.png").write_text("not an image")
    assert previews.write(fx.tiles_nb, "cache/bad.png") is None
    # an item notebook: the image it made for results/ is linked at results/, and has no preview
    item = start(monkeypatch, fx.panel_nb, makes=["results/panel.panel.png"],
                 needs=["../../common/01-tiles/results/tiles.*.png"])
    item._cell(NB.PANEL_STEP)
    out = item.step("plot panel", "../../common/01-tiles/results/tiles.a.png",
                    "../../common/01-tiles/results/tiles.b.png", titles="a,b", out="results/panel")
    assert "![panel.panel.png](../results/panel.panel.png)" in out.text()
    assert "previews" not in out.text() and not layout.previews_dir(fx.panel).exists()
    # a run from the top removes the previews of that notebook only
    other = layout.previews_dir(fx.tiles, "99-other", make=True) / "x.png"
    other.write_bytes(b"x")
    monkeypatch.setenv(NBK.ENV_CLEAN_RUN, "1")
    start(monkeypatch, fx.tiles_nb, makes=["results/tiles.a.png"])
    assert not folder.exists() and other.is_file()
