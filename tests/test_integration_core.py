"""Core changes made while integrating the command ports: shared --colors parsing, Runbook-relative provenance,
the dry-run reset after each CLI call, optional --dataset and fit-level model labels."""

import argparse
import json
from types import SimpleNamespace

import pandas as pd
import pytest

from cartoagent import cli, colors as colmod, compare as C, tools
from cartoagent.errors import UserFixableError


def test_split_colors_and_layer_override(tmp_path):
    a, b = tmp_path / "a.tsv", tmp_path / "b.tsv"
    a.write_text("K\tname\thex\n0\tx\t#ff0000\n1\ty\t#00ff00\n")
    b.write_text("K\thex\n1\t#0000ff\n")
    hexes, tables = colmod.split_colors(["#111111,#222222", f"t12_f6:{a}", f"t12_f6:{b}"])
    assert hexes == "#111111,#222222"
    t = colmod.layer_override(tables, "t12-f6")              # spelling-insensitive
    assert dict(zip(t.K, t.hex)) == {0: "#ff0000", 1: "#0000ff"}   # later table wins per K
    assert t.attrs["source"] == f"{a} + {b}"
    assert colmod.layer_override(tables, "t12-f3") is None
    with pytest.raises(UserFixableError):
        colmod.split_colors(["#ff0000", "#00ff00"])          # two hex lists


def test_relativize_and_runbook_provenance(tmp_path, monkeypatch):
    rb = tmp_path / "rb"
    (rb / "summary").mkdir(parents=True)
    obj = {"a": f"{rb}/summary/x.html", "b": [f"--out {rb}/summary/y", str(rb)], "c": f"{rb}-other/z", "n": 3}
    out = tools.relativize(obj, rb)
    assert out == {"a": "summary/x.html", "b": ["--out summary/y", "."], "c": f"{rb}-other/z", "n": 3}
    tools.configure()
    (rb / "summary" / "report.yaml").write_text("title: t\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.argv", ["cartoagent", "report", "build", "rb/summary/report.yaml"])
    p = tools.write_provenance(rb / "summary" / "report", kind="report", inputs={"spec": rb / "summary" / "r.yaml"},
                               outputs=[rb / "summary" / "report.html"], relative_to=rb)
    rec = json.loads(p.read_text())
    assert rec["cwd"] == ".." and rec["argv"][-1] == "summary/report.yaml"
    assert rec["inputs"]["spec"] == "summary/r.yaml" and rec["outputs"] == ["summary/report.html"]
    assert str(tmp_path) not in p.read_text()


def test_dry_run_does_not_leak(run_json):
    code, _ = run_json("--dry-run", "doctor", "--offline")
    assert not tools.is_dry_run() and tools.commands_run() == []


def test_add_dataset_args_optional():
    p = argparse.ArgumentParser()
    cli.add_dataset_args(p, model=False, roi=False, required=False)
    assert p.parse_args([]).dataset is None
    q = argparse.ArgumentParser()
    cli.add_dataset_args(q, model=False, roi=False)
    with pytest.raises(SystemExit):
        q.parse_args([])


def test_fit_level_label():
    ds = SimpleNamespace(name="MULTI", sample="igan", is_multi_sample=True)
    m = pd.DataFrame({0: [1.0]}, index=["g"])
    assert C.ModelRef(ds, "t12-f24", m).label == "MULTI:igan:t12-f24"
    assert C.ModelRef(ds, "t12-f24", m, fit_level=True).label == "MULTI:t12-f24"


def test_runbook_title_with_colon(checkout, run_json):
    code, res = run_json("runbook", "new", "colon-title", "--title", "Kidney: a # first look")
    assert code == 0, res
    from cartoagent import runbook as RB
    folder = checkout.parent / "ws" / "personal" / "colon-title"
    assert RB.load_meta(folder)["title"] == "Kidney: a # first look"
    assert (folder / "README.md").read_text().startswith("# Kidney: a # first look")
