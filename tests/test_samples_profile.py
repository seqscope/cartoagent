"""`cartoagent samples profile` (cartoagent/samplestats.py profiles, commands/samples.py).

Offline: a synthetic mouse Multi-sample Catalog. Each Sample's pixel pseudobulk has one gene of its own
(enrichment), and its raw panel (genes_bin_counts.json) carries mouse sex genes (Xist, Ddx3y, Eif2s3y) so the
case-insensitive sex check is exercised.
"""

import gzip
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cartoagent import samplestats as SS, tools
from helpers.catalogs import make_multi, sample_folders, write_model_tables

MODEL = "t12-f3"
BASE = ["Epcam", "Ptprc", "Col1a1", "Alb", "Vim", "Cd68"]
OWN = {"a": "Mki67", "b": "Sox10", "c": "Krt5", "d": "Cdx2"}
GENES = BASE + list(OWN.values()) + ["Xist", "Ddx3y", "Eif2s3y"]
SEX = {"a": "F", "b": "F", "c": "M", "d": "M"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    tools.configure()
    return tmp_path


def _post(folder, counts):
    rows = ["Feature\t0\t1\t2"] + [f"{g}\t{c * 0.5:.3f}\t{c * 0.3:.3f}\t{c * 0.2:.3f}" for g, c in counts.items()]
    with gzip.open(Path(folder) / f"{MODEL}-pixel-pseudobulk.tsv.gz", "wt") as fh:
        fh.write("\n".join(rows) + "\n")


def _raw(folder, counts):
    (Path(folder) / "genes_bin_counts.json").write_text(json.dumps(
        [{"gene": g, "count": int(c), "bin": 1} for g, c in counts.items()]))


def sample_counts(s):
    rng = np.random.default_rng(ord(s))
    c = {g: float(rng.integers(900, 1100)) * 100 for g in BASE}
    for k, g in OWN.items():
        c[g] = 50000.0 if k == s else 10.0
    c["Xist"] = 3000.0 if SEX[s] == "F" else 2.0
    c["Ddx3y"] = 0.0 if SEX[s] == "F" else 800.0
    c["Eif2s3y"] = 0.0 if SEX[s] == "F" else 400.0
    return c


@pytest.fixture
def mouse(env):
    keys = tuple(SEX)
    folder = make_multi(env / "mouse", samples=keys)
    for s, sd in sample_folders(folder, samples=keys).items():
        write_model_tables(sd, MODEL, K=3, genes=GENES, seed=1)
        c = sample_counts(s)
        _post(sd, {g: v for g, v in c.items() if g not in ("Xist", "Ddx3y", "Eif2s3y")})   # the model dropped them
        _raw(sd, c)
    return folder


def test_profile_fixture(mouse, env, run_json):
    out = env / "res" / "prof"
    code, js = run_json("samples", "profile", str(mouse), "-l", MODEL, "--markers", "EPCAM,PTPRC,MKI67,NOPE",
                        "--top", "3", "-o", str(out))
    assert code == 0, js
    r = js["result"]
    assert r["markers"] == ["Epcam", "Ptprc", "Mki67"] and r["markers_missing"] == ["NOPE"]   # case-insensitive
    mk = pd.read_csv(f"{out}.markers.tsv", sep="\t")
    assert mk["gene"].iloc[0] == "total_M" and list(mk.columns) == ["gene", "a", "b", "c", "d"]
    mki = mk.set_index("gene").loc["Mki67"]
    assert mki["a"] > 100 * mki["b"]                                  # per 10k
    # enrichment: each Sample's own gene first
    enr = pd.read_csv(f"{out}.enriched.tsv", sep="\t")
    top1 = enr[enr["rank"] == 1].set_index("sample")["gene"].to_dict()
    assert top1 == OWN and (enr.groupby("sample")["rank"].max() <= 3).all()
    # similarity: symmetric, unit diagonal, centred (4 Samples)
    sim = pd.read_csv(f"{out}.similarity.tsv", sep="\t").set_index("sample")
    assert np.allclose(sim.to_numpy(), sim.to_numpy().T) and np.allclose(np.diag(sim.to_numpy()), 1)
    assert r["similarity_centred"] is True
    # sex from the RAW panel (the model dropped the sex genes), mouse symbols matched case-insensitively
    sex = pd.read_csv(f"{out}.sex.tsv", sep="\t").set_index("sample")
    assert sex.loc["a", "sex_call"] == "female" and sex.loc["c", "sex_call"] == "male"
    assert set(sex.loc["c", "Y_genes_in_panel"].split(",")) == {"Ddx3y", "Eif2s3y"}
    assert sex.loc["a", "XIST_cpm"] > 1000 and sex["source"].str.startswith("raw panel").all()
    prov = json.loads(Path(f"{out}.samples.provenance.json").read_text())
    assert prov["notes"]["sex_relative_rule"].startswith("not applied")
    assert {g["key"] for g in prov["params"]["gates"]} >= {"min_per10k", "male_y_cpm", "female_y_cpm", "y_relative"}


def test_profile_raw_source_and_pooled_fallback(mouse, env, run_json):
    code, js = run_json("samples", "profile", str(mouse), "--source", "raw", "-o", str(env / "r" / "raw"))
    assert code == 0, js
    assert "Xist" in js["result"]["markers"]                          # the raw panel keeps the sex genes
    # one pooled table under every Sample: the sex check falls back to the model pseudobulk (relative only)
    for s, sd in sample_folders(mouse, samples=tuple(SEX)).items():
        _raw(sd, sample_counts("a"))
        p = Path(sd) / f"{MODEL}-pixel-pseudobulk.tsv.gz"
        c = sample_counts(s)
        _post(sd, c)                                                  # this model kept the sex genes
        assert p.exists()
    code, js = run_json("samples", "profile", str(mouse), "-l", MODEL, "--y-relative", "0.3",
                        "-o", str(env / "r" / "pooled"))
    assert code == 0, js
    assert js["result"]["raw_pooled"] is True
    sex = pd.read_csv(env / "r" / "pooled.sex.tsv", sep="\t").set_index("sample")
    assert sex["source"].str.contains("relative").all()
    assert sex.loc["a", "sex_call"] == "female" and sex.loc["d", "sex_call"] == "male"


def test_similarity_two_samples_not_centred():
    C = pd.DataFrame([[10, 20, 30, 40], [12, 18, 33, 37]], index=["x", "y"], columns=list("abcd"), dtype=float)
    R, centred = SS.similarity(C)
    assert not centred and R.loc["x", "y"] > 0.9 and R.loc["x", "y"] == R.loc["y", "x"]


def test_sex_relative_rule():
    raw = {"m1": {"RPS4Y1": 400, "XIST": 0, "A": 1e6}, "m2": {"RPS4Y1": 380, "XIST": 1, "A": 1e6},
           "f1": {"RPS4Y1": 10, "XIST": 500, "A": 1e6}, "f2": {"RPS4Y1": 9, "XIST": 520, "A": 1e6}}
    plain = SS.sex_table_raw(raw).set_index("sample")
    assert plain.loc["f1", "sex_call"] == "male"                      # probe background above the 5 cpm cut
    rel = SS.sex_table_raw(raw, y_relative=0.1).set_index("sample")
    assert rel.loc["f1", "sex_call"].startswith("female (relative") and rel.loc["m1", "sex_call"] == "male"
    none = SS.sex_table_raw({"s": {"XIST": 5, "A": 100}}).set_index("sample")
    assert none.loc["s", "sex_call"] == "unknown (no Y gene in panel)"
