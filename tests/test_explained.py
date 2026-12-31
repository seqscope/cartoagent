"""`cartoagent explained` (commands/explained.py): both designs end to end from small count tables, the Record, the
gates, the groups from a Sample sheet file or from a Runbook's Alias, and the stops. Offline. The formulas are tested
in lite/tests/test_explained.py."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cartoagent import cli, runbook as rbmod
from helpers.catalogs import make_multi

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ("s1", "s2", "s3", "s4")


@pytest.fixture
def tabs(tmp_path):
    """Per Sample a table of two regions and one of the whole Sample, a table of totals and a Sample sheet."""
    rng = np.random.default_rng(11)
    total = []
    for s in SAMPLES:
        both = np.zeros((9, 3))
        for r in ("in", "out"):
            C = rng.integers(3, 150, (9, 3)).astype(float)
            both += C
            _write(tmp_path / f"{s}.{r}.pseudobulk.tsv", C)
        _write(tmp_path / f"{s}.pseudobulk.tsv", both)
        total += [{"dataset": "d", "sample": s, "gene": f"g{i}", "count": x + 5 * i} for i, x in enumerate(both.sum(1))]
    pd.DataFrame(total).to_csv(tmp_path / "x.genes_count.tsv", sep="\t", index=False)
    pd.DataFrame({"sample": SAMPLES, "condition": ["a", "b", "a", "b"], "basis": "test design"}).to_csv(
        tmp_path / "sheet.tsv", sep="\t", index=False)
    return tmp_path


def _write(path, C):
    df = pd.DataFrame(C, columns=[str(k) for k in range(C.shape[1])])
    df.insert(0, "gene", [f"g{i}" for i in range(len(df))])
    df.to_csv(path, sep="\t", index=False)


def _regions(tabs, *more, out="reg"):
    return ["explained", "--layer", f"p={tabs}/{{sample}}.{{region}}.pseudobulk.tsv", "--samples", "s1,s2,s3",
            "--contrast", "in,out", "-o", str(tabs / "out" / out), *more]


def _groups(tabs, *more, out="grp"):
    return ["explained", "--layer", f"p={tabs}/{{sample}}.pseudobulk.tsv", "--contrast", "a,b", "-o",
            str(tabs / "out" / out), *more]


def _sheet(tabs):
    return ["--sample-sheet", str(tabs / "sheet.tsv"), "--group-by", "condition"]


def _read(path):
    return pd.read_csv(path, sep="\t")


def test_regions(tabs, run_json):
    code, res = run_json(*_regions(tabs, "--min-molecules", "5", "--genes", "g1,g3"))
    assert code == 0, res
    r = res["result"]
    out = tabs / "out"
    assert [Path(p).name for p in r["outputs"]] == [f"reg.explained{x}.tsv" for x in ("", ".summary", ".genes",
                                                                                      ".samples", ".labels")]
    t = _read(out / "reg.explained.tsv")
    assert t["sample"].tolist() == ["all", "s1", "s2", "s3"] and set(t["profiles"]) == {"others"}
    assert np.allclose(t["explained"], 1 - (t["log2fc_left_rms"] / t["log2fc_rms"]) ** 2, atol=1e-4)
    assert [x["sample"] for x in r["explained"]] == t["sample"].tolist()
    assert np.isclose(r["explained"][0]["explained"], t["explained"][0], atol=1e-5)
    g = _read(out / "reg.explained.genes.tsv")
    assert np.allclose(g["log2fc_left"], g["log2fc"] - g["log2fc_predicted"], atol=1e-5)
    assert set(_read(out / "reg.explained.labels.tsv")["gene"]) == {"g1", "g3"}
    # the Record names every table with its checksum, the values used and that no test was made
    rec = json.loads((out / "reg.explained.provenance.json").read_text())
    tables = rec["inputs"]["tables"]
    assert len(tables) == 6 and {(x["layer"], x["sample"], x["region"]) for x in tables} == {
        ("p", s, z) for s in ("s1", "s2", "s3") for z in ("in", "out")}
    for x in tables:
        assert x["sha256"] == hashlib.sha256(Path(x["file"]).read_bytes()).hexdigest()
    assert rec["params"]["min_molecules"] == 5 and rec["params"]["pseudocount"] == 0.1
    assert rec["params"]["gates"][0]["origin"] == "flag" and rec["params"]["runs"][0]["profiles"] == "others"
    assert rec["notes"]["test"].startswith("none") and "75 %" in rec["notes"]["reading"][0]
    assert "the other Samples in the two groups compared" in rec["notes"]["reading"][1]


def test_one_sample_takes_its_own_profiles(tabs, run_json, capsys):
    code, res = run_json("explained", "--layer", f"p={tabs}/s1.{{region}}.pseudobulk.tsv", "--contrast", "in,out",
                         "--min-molecules", "5", "-o", str(tabs / "one"))
    assert code == 0, res
    assert [(r["sample"], r["profiles"]) for r in res["result"]["explained"]] == [("all", "own")]
    assert not (tabs / "one.explained.summary.tsv").exists()
    assert any("the two groups compared, the same tables they explain" in n for n in res["result"]["notes"])
    assert cli.invoke(["explained", "--layer", f"p={tabs}/s1.{{region}}.pseudobulk.tsv", "--contrast", "in,out",
                       "--min-molecules", "5", "-o", str(tabs / "one")])[0] == 0
    text = capsys.readouterr().out
    assert "random labels of the same sizes" in text
    assert text.index("log2 change left") < text.index("explained ")


def test_groups_of_samples_and_totals(tabs, run_json):
    code, res = run_json(*_groups(tabs, *_sheet(tabs), "--min-molecules", "5", "--totals",
                                  str(tabs / "x.genes_count.tsv")))
    assert code == 0, res
    g = _read(tabs / "out" / "grp.explained.genes.tsv").set_index("gene")
    whole = sum(_read(tabs / f"{s}.pseudobulk.tsv").set_index("gene").loc["g4"].sum() for s in SAMPLES)
    assert np.isclose(g.loc["g4", "molecules"], whole + 4 * 20)
    assert np.isclose(g.loc["g4", "unlabelled_share"], 80 / (whole + 80), atol=1e-5)
    rec = json.loads((tabs / "out" / "grp.explained.provenance.json").read_text())
    assert rec["params"]["samples_per_group"] == {"a": ["s1", "s3"], "b": ["s2", "s4"]}
    assert rec["params"]["runs"][0]["unlabelled"] == "one more label (from --totals)"
    assert rec["inputs"]["totals"]["sha256"] and rec["inputs"]["sample_sheet"]["sha256"]
    assert rec["inputs"]["tables"][0]["group"] in ("a", "b")


def test_groups_from_the_runbook(tabs, checkout, workspace, monkeypatch, run_json):
    """-d ALIAS takes the groups from the Sample sheet of the Runbook: the same tables as from the file."""
    folder = make_multi(tabs / "multi", samples=SAMPLES)
    rbmod.create("toy-sheet")
    rb = workspace / "personal" / "toy-sheet"
    meta = rbmod.load_meta(rb)
    sheet = {s: {"condition": c, "basis": "test design"} for s, c in zip(SAMPLES, "abab")}
    meta["datasets"] = {"m": {"ref": str(folder / "multi-catalog.yaml"), "samples": sheet}}
    rbmod.write_meta(rb, meta)
    monkeypatch.setenv("CARTOAGENT_RUNBOOK", "toy-sheet")
    code, res = run_json(*_groups(tabs, "-d", "m", "--group-by", "condition", "--min-molecules", "5", out="rb"))
    assert code == 0, res
    assert run_json(*_groups(tabs, *_sheet(tabs), "--min-molecules", "5"))[0] == 0
    for name in ("explained", "explained.genes"):
        assert (tabs / "out" / f"rb.{name}.tsv").read_bytes() == (tabs / "out" / f"grp.{name}.tsv").read_bytes()


def test_min_molecules_comes_from_a_flag_or_a_parameter_file(tabs, run_json):
    code, res = run_json(*_regions(tabs))
    assert code == 4 and "explained.min_molecules" in res["message"] and "--min-molecules" in res["message"]
    assert not (tabs / "out").exists()
    par = tabs / "p.yaml"
    par.write_text("explained: {min_molecules: 60}\n")
    code, res = run_json(*_regions(tabs, "--params", str(par)))
    assert code == 0, res
    rec = json.loads((tabs / "out" / "reg.explained.provenance.json").read_text())
    assert rec["params"]["min_molecules"] == 60 and rec["params"]["gates"][0]["origin"] == "params-file"
    par.write_text("explained: {min_molecules: many}\n")
    code, res = run_json(*_regions(tabs, "--params", str(par)))
    assert code == 4 and "must be a number" in res["message"]


def test_dry_run_lists_the_tables_and_writes_nothing(tabs, run_json):
    code, res = run_json("--dry-run", *_regions(tabs, "--min-molecules", "5"))
    assert code == 0 and res["result"]["dry_run"] is True and len(res["result"]["tables"]) == 6
    assert not (tabs / "out").exists()


def test_stops(tabs, run_json):
    least = ["--min-molecules", "5"]
    one = tabs / "one.tsv"
    one.write_text("sample\tcondition\ns1\ta\ns2\tb\ns3\tb\n")
    for argv, want in (
            (_groups(tabs, *least), "--sample-sheet FILE or with -d DATASET (one of them)"),
            (_groups(tabs, *least, *_sheet(tabs), "-d", "m"), "(one of them)"),
            (_groups(tabs, *least, "--sample-sheet", str(tabs / "sheet.tsv")), "with --group-by"),
            (_regions(tabs, *least, "-d", "m"), "leave out -d"),
            (_regions(tabs, *least, *_sheet(tabs)), "leave out the Sample sheet"),
            (_regions(tabs, *least, "--samples", "s1,s9"), "2 of 4 tables of layer p are missing"),
            (_regions(tabs, *least, "--pseudocount", "0"), "--pseudocount must be above 0"),
            (_regions(tabs, *least, "--genes", "NONE"), "--genes: NONE is in no table"),
            (_regions(tabs, *least, "--totals", str(tabs / "x.genes_count.tsv")), "--totals counts whole Samples"),
            (_groups(tabs, *least, "--sample-sheet", str(one), "--group-by", "condition"), "Group a has 1 Sample"),
            (_groups(tabs, *least, "--sample-sheet", str(tabs / "no.tsv"), "--group-by", "condition"),
             "was not found")):
        code, res = run_json(*argv)
        assert code == 4 and want in res["message"], (argv, res)
    assert not list(tabs.glob("out/*"))


def test_the_lite_script_writes_the_same_tables(tabs, run_json):
    code, _ = run_json(*_regions(tabs, "--min-molecules", "5", "--genes", "g2"))
    assert code == 0
    r = subprocess.run([sys.executable, str(ROOT / "lite" / "cartoagent_lite" / "explained.py"), "--layer",
                        f"p={tabs}/{{sample}}.{{region}}.pseudobulk.tsv", "--samples", "s1,s2,s3", "--contrast",
                        "in,out", "--min-molecules", "5", "--genes", "g2", "--out-dir", str(tabs / "lite"), "--name",
                        "reg"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    made = sorted((tabs / "lite").glob("*.tsv"))
    assert len(made) == 5
    for p in made:
        assert p.read_bytes() == (tabs / "out" / p.name).read_bytes(), p.name


def test_help_says_how_to_read_it(capsys):
    with pytest.raises(SystemExit):
        cli.main(["explained", "--help"])
    text = " ".join(capsys.readouterr().out.split())
    for want in ("Read the log2 change left first", "half of a change left reads 75 %", "the change left is too small",
                 "no test is made", "No default", "example",
                 "the tables of all other Samples in the two groups of the contrast (others), or all tables of these two "
                 "groups (own", "A further --contrast does not change the profiles of another"):
        assert want in text, want
    assert "--sample " not in text
