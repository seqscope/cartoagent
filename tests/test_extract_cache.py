"""The extract cache: several runs building one cache file at once (bug: two notebooks on one Sample, one renamed
its temporary file under the other), and `workspace cache` listing and clearing one Dataset's extracts.

Synthetic only: the "tool" is a small Python writer (in threads: a stand-in for tools.run; in processes: a real
subprocess), the Dataset a tiny local Catalog.
"""

import json
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest

from cartoagent import molecules as M, tools
from cartoagent.errors import ToolFailure

ROOT = Path(__file__).resolve().parent.parent


def _leftovers(folder):
    return sorted(p.name for p in Path(folder).iterdir() if ".tmp" in p.name or p.name.startswith(".stage"))


def test_two_threads_build_one_cache_file(tmp_path, monkeypatch):
    """Two writers (threads of one process: they share a process id) run the tool at the same time; both succeed,
    the published .tsv and .index come from one writer, and no temporary file is left."""
    prefix = tmp_path / "fic.t12-f48-pixel"
    both = threading.Barrier(2)
    outs = []

    def slow_tool(cmd, *a, **kw):
        out = cmd[-1]
        outs.append(out)
        both.wait(timeout=10)                     # both writers are running the tool now
        Path(f"{out}.tsv").write_text(f"x\n{out}\n")
        time.sleep(0.05)
        Path(f"{out}.index").write_text(out)

    monkeypatch.setattr(tools, "run", slow_tool)
    errors, results = [], []

    def writer():
        try:
            results.append(M._cached_run(lambda out: ["punkst", "tile-op", "--out", out], prefix))
        except Exception as e:   # noqa: BLE001 - reported below
            errors.append(e)

    ts = [threading.Thread(target=writer) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(20)
    assert not errors and results == [True, True]
    assert len(set(outs)) == 2                       # one temporary name per writer
    tsv = Path(f"{prefix}.tsv").read_text().splitlines()[1]
    assert Path(f"{prefix}.index").read_text() == tsv   # never one writer's .tsv with the other's .index
    assert _leftovers(tmp_path) == []


WRITER = textwrap.dedent("""
    import sys, time
    from pathlib import Path
    out, tag = sys.argv[1], sys.argv[2]
    Path(out + ".tsv").write_text("x\\n" + tag + "\\n")
    time.sleep(1.0)
    Path(out + ".index").write_text(tag)
""")

RUNNER = textwrap.dedent("""
    import sys
    from cartoagent import molecules as M
    prefix, writer, tag = sys.argv[1:4]
    M._cached_run(lambda out: [sys.executable, writer, out, tag], prefix)
    print("ok")
""")


def test_two_processes_build_one_cache_file(tmp_path):
    """Two processes build the same cache file at once (the reported case: coloc and pseudobulk on one Sample);
    both exit 0 and the cache holds one complete copy."""
    (tmp_path / "writer.py").write_text(WRITER)
    (tmp_path / "runner.py").write_text(RUNNER)
    cache = tmp_path / "extracts"
    cache.mkdir()
    prefix = cache / "fic.t12-f48-pixel"
    procs = [subprocess.Popen([sys.executable, str(tmp_path / "runner.py"), str(prefix), str(tmp_path / "writer.py"),
                               tag], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
             for tag in ("first", "second")]
    outs = [p.communicate(timeout=60) for p in procs]
    assert [p.returncode for p in procs] == [0, 0], outs
    tag = Path(f"{prefix}.tsv").read_text().splitlines()[1]
    assert tag in ("first", "second") and Path(f"{prefix}.index").read_text() == tag
    assert _leftovers(cache) == []


def test_complete_copy_is_kept_refresh_replaces(tmp_path, monkeypatch):
    """A writer that finishes after another one completed the files keeps theirs (a reader may have them open);
    refresh replaces them; the run-file stamp is written with the files."""
    prefix = tmp_path / "fic.tiled"
    src = tmp_path / "rep1.tiled"
    Path(f"{src}.tsv").write_text("a")

    def tool(tag, before=None):
        def run(cmd, *a, **kw):
            if before:
                before()
            for e in (".tsv", ".index"):
                Path(f"{cmd[-1]}{e}").write_text(tag)
        return run

    def other_writer_finishes():   # another run publishes while this one's tool runs
        for e in (".tsv", ".index"):
            Path(f"{prefix}{e}").write_text("other")
        Path(f"{prefix}.src.json").write_text(json.dumps(M.run_stamp([src])) + "\n")

    monkeypatch.setattr(tools, "run", tool("mine", other_writer_finishes))
    assert M._cached_run(lambda out: ["x", out], prefix, sources=[src])
    assert Path(f"{prefix}.tsv").read_text() == "other" and _leftovers(tmp_path) == []
    monkeypatch.setattr(tools, "run", tool("fresh"))
    assert M._cached_run(lambda out: ["x", out], prefix, refresh=True, sources=[src])
    assert Path(f"{prefix}.tsv").read_text() == Path(f"{prefix}.index").read_text() == "fresh"
    assert json.loads(Path(f"{prefix}.src.json").read_text()) == M.run_stamp([src])
    assert _leftovers(tmp_path) == []


def test_failed_tool_leaves_no_temporary_files(tmp_path, monkeypatch):
    prefix = tmp_path / "genes_all"

    def half_then_fail(cmd, *a, **kw):
        Path(f"{cmd[-1]}.tsv").write_text("partial")
        raise ToolFailure("command failed (exit 1)")

    monkeypatch.setattr(tools, "run", half_then_fail)
    with pytest.raises(ToolFailure):
        M._cached_run(lambda out: ["punkst", "export-pmtiles", "--out", out], prefix)
    assert list(tmp_path.iterdir()) == []                # nothing published, nothing left


def test_writer_names_differ():
    assert M.tmp_prefix("/c/x") != M.tmp_prefix("/c/x") and M.tmp_prefix("/c/x").startswith("/c/x.tmp-")


# ---------------------------------------------------------------- workspace cache

@pytest.fixture
def cached(tmp_path, monkeypatch):
    """A local Catalog with a whole-Sample extract (3000 bytes) and one ROI extract (500 bytes) in the cache."""
    from cartoagent import roi as R
    from cartoagent.dataset import open_dataset
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("CARTOAGENT_RUNBOOK", raising=False)
    tools.configure()
    d = tmp_path / "cat"
    d.mkdir()
    (d / "genes_all.pmtiles").write_bytes(b"")
    (d / "catalog.yaml").write_text("id: synth\nassets:\n  sge:\n    all: genes_all.pmtiles\n")
    ds = open_dataset(str(d))
    (whole,) = M.regions()
    (glom,) = M.regions([R.Roi("glom", R.circle(50, 50, 10))])
    (whole.dir(ds) / "genes_all.tsv").write_bytes(b"x" * 3000)
    (glom.dir(ds) / "genes_all.tsv").write_bytes(b"y" * 500)
    (M.cache_root() / M.dataset_key(ds) / M.CHECK_FILE).write_text("{}\n")
    return ds, d, glom.key


def test_workspace_cache_lists_and_clears_one_dataset(cached, run_json):
    ds, cat, roi_key = cached
    key = M.dataset_key(ds)
    code, res = run_json("workspace", "cache")
    assert code == 0 and [r["folder"] for r in res["result"]["datasets"]] == [key]
    assert res["result"]["datasets"][0]["bytes"] >= 3500
    code, res = run_json("workspace", "cache", "-d", str(cat))
    rows = {r["region"]: r for r in res["result"]["regions"]}
    assert code == 0 and rows["all"]["what"] == "whole Sample" and rows[roi_key]["what"] == "ROI glom"
    assert {"file": "genes_all.tsv", "bytes": 3000} in rows["all"]["files"]
    # clearing names the Dataset; --region alone, or two different Datasets, is refused
    assert run_json("workspace", "cache", "-d", str(cat), "--region", "all")[0] == 4
    assert run_json("workspace", "cache", "-d", str(cat), "--clear", key)[0] == 4
    code, res = run_json("workspace", "cache", "--clear", str(cat), "--region", "nope")
    assert code == 4 and roi_key in res["message"] and "all" in res["message"]
    code, res = run_json("--dry-run", "workspace", "cache", "--clear", str(cat))
    assert code == 0 and res["result"]["dry_run"] and (M.cache_root() / key / "synth").is_dir()
    code, res = run_json("workspace", "cache", "--clear", str(cat), "--region", roi_key)
    assert code == 0 and res["result"]["freed_bytes"] >= 500
    assert not (M.cache_root() / key / "synth" / roi_key).exists() and (M.cache_root() / key / "synth" / "all").is_dir()
    code, res = run_json("workspace", "cache", "--clear", str(cat))
    assert code == 0 and res["result"]["freed_bytes"] == 3000
    assert not (M.cache_root() / key / "synth").exists() and (M.cache_root() / key / M.CHECK_FILE).is_file()
    code, res = run_json("workspace", "cache", "--clear", key)      # a folder name from the listing
    assert code == 0 and not (M.cache_root() / key).exists()
