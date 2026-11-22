"""Records written from inside a long-lived Python session (a Jupyter kernel, IPython, the `python` prompt).

Two rules: a command run in-process through `cli.invoke(argv)` records the argv it was given, not the command
line of the host process; and `cartoagent.record.write` refuses where no saved script is running, instead of
recording the kernel launcher as "the script". Offline; no Jupyter needed (the session is imitated).
"""

import json
import sys
import types
from pathlib import Path

import pytest
from PIL import Image

from cartoagent import cli, record, tools
from cartoagent.errors import UserFixableError


@pytest.fixture
def kernel_argv(tmp_path, monkeypatch):
    """sys.argv as a Jupyter kernel has it: the launcher file (it exists) and the connection file."""
    launcher = tmp_path / "ipykernel_launcher.py"
    launcher.write_text("# stands in for site-packages/ipykernel_launcher.py\n")
    argv = [str(launcher), "-f", str(tmp_path / "kernel-123.json")]
    monkeypatch.setattr("sys.argv", argv)
    return argv


@pytest.fixture
def in_kernel(kernel_argv, monkeypatch):
    """Imitate a running IPython / Jupyter kernel: IPython is imported and get_ipython() returns a shell."""
    fake = types.ModuleType("IPython")
    fake.get_ipython = lambda: object()
    monkeypatch.setitem(sys.modules, "IPython", fake)
    return kernel_argv


def _png(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (40, 30), (200, 30, 30)).save(path)
    return path


# ---------------------------------------------------------------- (a) cli.invoke records the argv it was given

def test_invoke_records_the_invoked_argv_not_the_host_process(tmp_path, kernel_argv):
    img = _png(tmp_path / "a.png")
    argv = ["plot", "panel", str(img), "--title", "Tiles", "--um-per-px", "1", "-o", str(tmp_path / "fig")]
    code, payload = cli.invoke(argv)
    assert code == 0, payload
    recs = sorted(tmp_path.glob("fig*.provenance.json"))
    assert recs, "plot panel wrote no record"
    for p in recs:
        rec = json.loads(p.read_text())
        assert rec["argv"] == ["cartoagent", *argv]
        assert "kernel-123.json" not in p.read_text()


def test_invoked_argv_does_not_leak_into_later_records(tmp_path, monkeypatch):
    img = _png(tmp_path / "a.png")
    code, payload = cli.invoke(["plot", "panel", str(img), "--um-per-px", "1", "-o", str(tmp_path / "fig")])
    assert code == 0, payload
    # afterwards a record written outside invoke (a real `cartoagent` process, a library call) is as before
    monkeypatch.setattr("sys.argv", ["cartoagent", "composition", "-d", "kid"])
    p = tools.write_provenance(tmp_path / "later", outputs=[img])
    assert json.loads(p.read_text())["argv"] == ["cartoagent", "composition", "-d", "kid"]


def test_invoke_restores_argv_after_a_failed_command(tmp_path, monkeypatch):
    code, _ = cli.invoke(["plot", "panel", str(tmp_path / "missing.png"), "-o", str(tmp_path / "fig")])
    assert code != 0
    monkeypatch.setattr("sys.argv", ["cartoagent", "info"])
    p = tools.write_provenance(tmp_path / "later", outputs=[])
    assert json.loads(p.read_text())["argv"] == ["cartoagent", "info"]


# ---------------------------------------------------------------- (b) record.write refuses without a saved script

def test_record_write_refuses_in_a_kernel(tmp_path, in_kernel):
    out = _png(tmp_path / "o.png")
    with pytest.raises(UserFixableError) as e:
        record.write(tmp_path / "o", outputs=[out])          # script defaults to sys.argv[0]: the kernel launcher
    msg = str(e.value)
    assert "notebook" in msg and "cartoagent command" in msg and ".py file" in msg
    assert not list(tmp_path.glob("*.provenance.json"))      # nothing was written


def test_record_write_refuses_in_a_kernel_even_with_a_script_named(tmp_path, in_kernel):
    # the code ran in the kernel, not in that file: a record pointing at the file would be wrong too
    script = tmp_path / "make.py"
    script.write_text("print('x')\n")
    out = _png(tmp_path / "o.png")
    with pytest.raises(UserFixableError, match="notebook"):
        record.write(tmp_path / "o", outputs=[out], script=script)
    assert not list(tmp_path.glob("*.provenance.json"))


def test_record_write_refuses_at_the_python_prompt(tmp_path, monkeypatch):
    monkeypatch.setattr("sys.argv", [""])
    monkeypatch.setattr(sys, "ps1", ">>> ", raising=False)   # set only by the interactive prompt
    out = _png(tmp_path / "o.png")
    with pytest.raises(UserFixableError, match="interactive"):
        record.write(tmp_path / "o", outputs=[out])
    assert not list(tmp_path.glob("*.provenance.json"))


def test_record_write_python_c_refusal_unchanged(tmp_path, monkeypatch):
    out = _png(tmp_path / "o.png")
    monkeypatch.setattr("sys.argv", ["-c"])
    with pytest.raises(UserFixableError, match="python -c"):
        record.write(tmp_path / "o", outputs=[out])
    with pytest.raises(UserFixableError, match="python -c"):
        record.write(tmp_path / "o", outputs=[out], script="-c")


def test_record_write_still_works_for_a_saved_script(tmp_path, monkeypatch):
    script = tmp_path / "make.py"
    script.write_text("print('x')\n")
    out = _png(tmp_path / "o.png")
    monkeypatch.setattr("sys.argv", [str(script), "x"])
    rec = json.loads(record.write(tmp_path / "o", outputs=[out], script=script).read_text())
    assert rec["argv"] == ["python", str(script.resolve()), "x"]
    assert rec["script"]["path"] == str(script.resolve())


def test_invoke_inside_invoke_puts_the_outer_command_line_back(tmp_path):
    # a command that runs another one in-process: the inner record carries the inner argv, and records written
    # afterwards by the outer command carry the outer argv again
    img = _png(tmp_path / "a.png")
    outer = ["cartoagent", "outer", "command"]
    host = tools.set_invoked_argv(outer)
    try:
        inner = ["plot", "panel", str(img), "--um-per-px", "1", "-o", str(tmp_path / "fig")]
        code, payload = cli.invoke(inner)
        assert code == 0, payload
        for p in tmp_path.glob("fig*.provenance.json"):
            assert json.loads(p.read_text())["argv"] == ["cartoagent", *inner]
        assert tools.command_line() == outer
    finally:
        tools.set_invoked_argv(host)
    assert host is None and tools.command_line() == ["cartoagent", *sys.argv[1:]]


# ---------------------------------------------------------------- machine paths in the Record of a notebook step

def _machine_state(tmp_path, monkeypatch):
    """A Runbook folder, a cache, a stand-in pmtiles and three external commands that name them."""
    import tempfile
    root = tmp_path / "rb"
    (root / "common" / "01-a" / "results").mkdir(parents=True)
    cache = tmp_path / "cache"
    (cache / "extracts").mkdir(parents=True)
    (cache / "extracts" / "a.tsv").write_text("x\n")
    pm = tmp_path / "bin" / "pmtiles"
    pm.parent.mkdir()
    pm.write_text("")
    monkeypatch.setenv("CARTOAGENT_CACHE", str(cache))
    monkeypatch.setenv("CARTOAGENT_PMTILES", str(pm))
    monkeypatch.chdir(root / "common" / "01-a")
    work = Path(tempfile.gettempdir()) / "cartoagent-roi-abc"
    commands = [f"{pm} tile https://example.org/x.pmtiles 3 1 2 > {work}/3_1_2.img",
                f"{sys.executable} -m thing --in {cache}/extracts/a.tsv --out={root}/common/01-a/results/t.tsv",
                f"punkst pts2tiles --in-tsv '{work}/in.tsv' --temp-dir {cache}"]
    monkeypatch.setitem(tools._STATE, "commands", list(commands))
    return root, cache, commands


def _write_record(cache):
    return json.loads(tools.write_provenance(
        "results/t", kind="x", inputs={"table": {"file": str(cache / "extracts" / "a.tsv")}},
        outputs=["results/t.tsv"], notes={"joins": [str(cache / "extracts" / "a.tsv")]},
        argv=["cartoagent", "x", "--out", "results/t"]).read_text())


def test_record_of_a_notebook_step_holds_no_machine_path(tmp_path, monkeypatch):
    root, cache, _ = _machine_state(tmp_path, monkeypatch)
    monkeypatch.setenv("CARTOAGENT_RECORD_ROOT", str(root))
    rec = _write_record(cache)
    assert rec["external_commands"] == [
        "pmtiles tile https://example.org/x.pmtiles 3 1 2 > <tmp>/cartoagent-roi-abc/3_1_2.img",
        "python -m thing --in <cache>/extracts/a.tsv --out=common/01-a/results/t.tsv",
        "punkst pts2tiles --in-tsv '<tmp>/cartoagent-roi-abc/in.tsv' --temp-dir <cache>"]
    assert rec["notes"] == {"joins": ["<cache>/extracts/a.tsv"]}
    assert rec["inputs"]["table"]["file"] == "<cache>/extracts/a.tsv" and len(rec["inputs"]["table"]["sha256"]) == 64
    assert rec["outputs"] == ["common/01-a/results/t.tsv"] and rec["cwd"] == "common/01-a"

    def strings(o):
        if isinstance(o, dict):
            for v in o.values():
                yield from strings(v)
        elif isinstance(o, list):
            for v in o:
                yield from strings(v)
        elif isinstance(o, str):
            yield o
    bad = [s for s in strings(rec) if str(tmp_path) in s or str(Path.home()) in s or "/var/folders" in s]
    assert bad == []


def test_record_outside_a_notebook_step_keeps_its_paths(tmp_path, monkeypatch):
    root, cache, commands = _machine_state(tmp_path, monkeypatch)
    monkeypatch.delenv("CARTOAGENT_RECORD_ROOT", raising=False)

    def never(*a, **k):
        raise AssertionError("paths are masked only in a notebook step")
    monkeypatch.setattr(tools, "mask_machine_paths", never)
    rec = _write_record(cache)
    assert rec["external_commands"] == commands                     # as run, with every absolute path
    assert rec["notes"] == {"joins": [str(cache / "extracts" / "a.tsv")]}
    assert rec["inputs"]["table"]["file"] == str(cache / "extracts" / "a.tsv")
    assert rec["outputs"] == ["results/t.tsv"] and rec["cwd"] == str(Path.cwd())
    # a Record made relative to a Runbook outside a notebook step (a Summary) is not masked either
    path = tools.write_provenance("results/u", outputs=[], relative_to=root, argv=["cartoagent", "x"])
    assert json.loads(path.read_text())["external_commands"][0] == commands[0]


def test_mask_replaces_a_path_only_where_it_starts_a_word(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    c = tmp_path / "cache"
    assert tools.mask_machine_paths(f"s3://bucket{c}/x {c}/x '{c}' {c}-old/x", internal=False) == \
        f"s3://bucket{c}/x <cache>/x '<cache>' {c}-old/x"
    assert tools.mask_machine_paths("/tmp/a.tsv and s3://b/tmp/a.tsv") == "<tmp>/a.tsv and s3://b/tmp/a.tsv"


def test_record_of_a_notebook_step_warns_when_a_machine_path_stays(tmp_path, monkeypatch, caplog):
    root, cache, _ = _machine_state(tmp_path, monkeypatch)
    monkeypatch.setenv("CARTOAGENT_RECORD_ROOT", str(root))
    with caplog.at_level("WARNING", logger="cartoagent"):
        _write_record(cache)
    assert not [r for r in caplog.records if "path(s) of this machine" in r.getMessage()]   # nothing stays
    outside = tmp_path / "elsewhere" / "b.tsv"
    outside.parent.mkdir()
    outside.write_text("x\n")
    caplog.clear()
    with caplog.at_level("WARNING", logger="cartoagent"):
        path = tools.write_provenance("results/v", inputs={"table": {"file": str(outside)}}, outputs=[],
                                      argv=["cartoagent", "x", f"-I{outside.parent}", "--out", "results/v"])
    said = [r.getMessage() for r in caplog.records if "path(s) of this machine" in r.getMessage()]
    assert len(said) == 1 and "keeps 2 path(s)" in said[0] and "(under argv, inputs)" in said[0]
    assert str(tmp_path) not in said[0]                   # the warning goes into the cell: keys, not paths
    assert json.loads(path.read_text())["inputs"]["table"]["file"] == str(outside)     # kept, as documented


def test_machine_paths_left_and_unmask(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    home = str(Path.home())
    assert tools.machine_paths_left({"a": ["results/t.tsv", "<cache>/x", "s3://b/tmp/a.tsv", "https://e.org/a/b"],
                                     "b": "ratio 1/2 and/or"}) == []
    assert tools.machine_paths_left([f"-I{home}/inc", f"file://{home}/x", "--in=/tmp/a.tsv"]) == \
        [f"{home}/inc", f"{home}/x", "/tmp/a.tsv"]
    assert tools.unmask_machine_path("<cache>/remote/a.tsv") == str(tmp_path / "cache" / "remote" / "a.tsv")
    assert tools.unmask_machine_path("results/a.tsv") == "results/a.tsv"
