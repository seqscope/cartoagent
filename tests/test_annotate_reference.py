"""Reference projection (cartoagent.annotate.refproj, `annotate reference`, `annotate evidence --reference`) and the
multi-sample evidence arm (cartoagent.annotate.schema: per-Sample shares, scope, column documentation, the
multi-sample Annotation record). Offline: synthetic references and local toy Catalogs.

Ported from carto-ops-custom tests/test_ms_vetting.py (test_scope_rule, test_final_record_and_validate) with the
neutral scope names; the projection tests are new (ms_sc_project.py had none)."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from cartoagent import params as parmod, tools
from cartoagent.annotate import evidence as E, refproj as R, scheme as S, schema as SC
from cartoagent.errors import UserFixableError
from helpers.catalogs import make_multi, make_single, model_genes, sample_folders, write_model_tables

N_GENES = 64


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    tools.configure()
    return tmp_path


def _types(n_genes=N_GENES, n_types=4, seed=0):
    """gene x type CP10k-like reference: a low background plus one marker block per type."""
    rng = np.random.default_rng(seed)
    genes = model_genes(n_genes)
    m = rng.gamma(2.0, 1.0, size=(n_genes, n_types))
    for i in range(n_genes):
        m[i, i % n_types] += 60.0 * rng.uniform(0.5, 1.5)
    df = pd.DataFrame(m, index=pd.Index(genes, name="gene"), columns=[f"T{k}" for k in range(n_types)])
    return df / df.sum() * 1e4


def _project(prof, ref, thresholds=None, **kw):
    return R.project(prof, ref, thresholds, **kw)


TH = {"min_r": 0.3, "min_margin": 0.05, "min_weight": 0.6}


# ---------------------------------------------------------------- projection

def test_pure_type_gives_one_dominant_nnls_weight():
    ref = _types()
    prof = pd.DataFrame({"0": ref["T2"] * 3.0, "1": ref["T0"] * 0.5})     # counts, any scale
    df, info = _project(prof, ref, TH)
    r0 = df.set_index("factor").loc["0"]
    assert r0["best_type"] == "T2" and r0["r"] > 0.99 and r0["margin"] > 0.3
    assert r0["mixture_top_weight"] >= 0.99 and r0["mixture"].startswith("T2:1.00")
    assert r0["call"] == "T2" and r0["basis"] == "correlation"
    assert df.set_index("factor").loc["1", "best_type"] == "T0"
    assert info["n_genes"] == N_GENES and info["n_types"] == 4 and not info["split"]
    assert list(df.columns) == [c for c, _ in SC.REFERENCE_COLUMNS if c != "disease_minus_normal"]


def test_mixture_splits_between_types():
    ref = _types()
    mix = 0.6 * ref["T1"] + 0.4 * ref["T3"]
    df, _ = _project(pd.DataFrame({"5": mix}), ref, TH)
    r = df.iloc[0]
    parts = dict(x.split(":") for x in r["mixture"].split("; "))
    assert set(parts) == {"T1", "T3"}
    assert abs(float(parts["T1"]) - 0.6) < 0.02 and abs(float(parts["T3"]) - 0.4) < 0.02
    assert r["mixture_top_weight"] < 0.7 and {r["best_type"], r["second_type"]} == {"T1", "T3"}


def test_call_falls_back_to_mixture_then_no_match():
    ref = _types()
    mix = 0.75 * ref["T1"] + 0.25 * ref["T3"]
    strict = {"min_r": 0.999, "min_margin": 0.5, "min_weight": 0.6}
    r = _project(pd.DataFrame({"0": mix}), ref, strict)[0].iloc[0]
    assert r["call"] == "T1" and r["basis"] == "mixture"
    even = 0.5 * ref["T1"] + 0.5 * ref["T3"]
    r = _project(pd.DataFrame({"0": even}), ref, strict)[0].iloc[0]
    assert r["call"] == R.NO_MATCH and r["basis"] == ""
    df, info = _project(pd.DataFrame({"0": even}), ref, None)       # --no-call: no call / basis columns
    assert "call" not in df.columns and "basis" not in df.columns and not info["call"]


def test_gene_centring_removes_a_ubiquitous_gene():
    """Genes high in every type and in the label carry no information after centring: the projection with them
    matches the one without them, while an uncentred log correlation is pulled up for every type."""
    ref = _types()
    prof = pd.DataFrame({"0": 0.7 * ref["T2"] + 0.3 * ref["T0"]})
    ubiq = [f"UBIQ{i}" for i in range(10)]
    ref_u = pd.concat([ref, pd.DataFrame({t: [2e4] * 10 for t in ref.columns}, index=ubiq)])
    prof_u = pd.concat([prof, pd.DataFrame({"0": [2e4] * 10}, index=ubiq)])
    base, _ = _project(prof, ref)
    with_u, _ = _project(prof_u, ref_u)
    b, u = base.iloc[0], with_u.iloc[0]
    assert u["best_type"] == b["best_type"] == "T2" and u["second_type"] == b["second_type"] == "T0"
    # (the ubiquitous genes take most of the CP10k mass, which compresses the others' logs: a small change only)
    assert abs(u["r"] - b["r"]) < 0.1 and abs(u["margin"] - b["margin"]) < 0.1

    def naive(rf, pf):          # uncentred Pearson of log1p(CP10k): what the centring avoids
        rr, ff = rf / rf.sum() * 1e4, pf["0"] / pf["0"].sum() * 1e4
        return {t: np.corrcoef(np.log1p(ff), np.log1p(rr[t]))[0, 1] for t in rr.columns}

    n0, n1 = naive(ref, prof), naive(ref_u, prof_u)
    assert n0["T1"] < 0 < 0.5 < n1["T1"] and n1["T3"] - n0["T3"] > 0.5


def test_split_reference_disease_minus_normal():
    ref = _types()
    rng = np.random.default_rng(3)
    halves = {}
    for t in ref.columns:
        halves[f"{t} | normal"] = ref[t] * rng.uniform(0.9, 1.1, len(ref))
        dis = ref[t].copy()
        dis.iloc[:8] *= 4.0                                           # a disease-state module in genes 0-7
        halves[f"{t} | disease"] = dis
    split = pd.DataFrame(halves)
    lab = ref["T1"].copy()
    lab.iloc[:8] *= 4.0
    df, info = _project(pd.DataFrame({"0": lab, "1": ref["T1"]}), split, TH)
    assert info["split"] and info["disease_minus_normal"] and info["types"] == ["T0", "T1", "T2", "T3"]
    d = df.set_index("factor")
    assert d.loc["0", "best_type"] == "T1" and d.loc["0", "disease_minus_normal"] > 0
    assert d.loc["1", "disease_minus_normal"] < d.loc["0", "disease_minus_normal"]
    assert "disease_minus_normal" in df.columns


def test_no_mass_and_too_few_genes():
    ref = _types()
    prof = pd.DataFrame({"0": ref["T0"], "1": 0.0 * ref["T0"]})
    d = _project(prof, ref, TH)[0].set_index("factor")
    assert d.loc["1", "best_type"] == R.NO_MASS and d.loc["1", "call"] == R.NO_MASS and np.isnan(d.loc["1", "r"])
    with pytest.raises(UserFixableError, match="genes are shared"):
        _project(prof.iloc[:20], ref)
    assert _project(prof.iloc[:20], ref, min_genes=10)[0].shape[0] == 2


def test_read_reference_any_layout(tmp_path):
    ref = _types()
    p = tmp_path / "ref.tsv"
    dup = pd.concat([ref, ref.iloc[:1]])                               # a duplicated gene is summed
    dup.to_csv(p, sep="\t", index_label="symbol")
    got = R.read_reference(p)
    assert got.shape == ref.shape and got.loc["G000", "T0"] == pytest.approx(2 * ref.loc["G000", "T0"])
    t = tmp_path / "ref_t.tsv"
    ref.T.to_csv(t, sep="\t", index_label="cell_type")                 # type x gene: transposed on use
    prof = pd.DataFrame({"0": ref["T3"]})
    assert _project(prof, R.read_reference(t))[0].iloc[0]["best_type"] == "T3"
    bad = tmp_path / "bad.tsv"
    (bad).write_text("gene\tT0\tT1\nA\tx\t1\n")
    with pytest.raises(UserFixableError, match="non-numeric"):
        R.read_reference(bad)
    neg = tmp_path / "neg.tsv"
    neg.write_text("gene\tT0\tT1\nA\t-1\t1\nB\t1\t1\n")
    with pytest.raises(UserFixableError, match="negative"):
        R.read_reference(neg)


def _write_ref(path, ref, nuclei=None):
    ref.to_csv(path, sep="\t", index_label="gene")
    if nuclei is not None:
        Path(str(path)[:-4] + ".json").write_text(json.dumps(
            {"census": "test", "types": {t: {"nuclei": n, "donors": 2} for t, n in nuclei.items()}}))
    return path


def test_plan_thresholds_params_and_nuclei(tmp_path):
    ref = _types()
    path = _write_ref(tmp_path / "ref.tsv", ref, nuclei={"T0": 5000, "T1": 50, "T2": 3000, "T3": 2000})
    with pytest.raises(parmod.ParamsRequired, match="reference.min_r"):
        R.plan({"reference": str(path)})
    pl = R.plan({"reference": str(path), "no_call": True})
    assert pl.thresholds is None and pl.min_nuclei is None and pl.ref.shape[1] == 4 and pl.name == "ref"
    pf = tmp_path / "p.yaml"
    pf.write_text(yaml.safe_dump({"reference": {"min_r": {"value": 0.4, "class": "TUNED", "source": "toy"},
                                                "min_margin": 0.1, "min_weight": 0.7, "min_nuclei": 1000}}))
    pl = R.plan({"reference": str(path), "params": [str(pf)], "min_r": 0.2})
    assert pl.thresholds == {"min_r": 0.2, "min_margin": 0.1, "min_weight": 0.7}       # the flag wins
    assert pl.dropped == ["T1"] and list(pl.ref.columns) == ["T0", "T2", "T3"]
    rec = R.describe(pl)
    assert rec["sha256"] == R.sha256(path) and rec["source"] == {"census": "test"} and "cohort" in rec["caveat"]
    plain = _write_ref(tmp_path / "plain.tsv", ref)
    with pytest.raises(UserFixableError, match="sidecar"):
        R.plan({"reference": str(plain), "no_call": True, "min_nuclei": 10})


# ---------------------------------------------------------------- schema and scope

def test_scope_rule():
    units = ["a", "b", "c"]
    assert SC.scope_of([], units) == "none"
    assert SC.scope_of(["a"], units) == "unique"
    assert SC.scope_of(["a", "b"], units) == "subset"
    assert SC.scope_of(["a", "b", "c"], units) == "shared"
    assert SC.scope_of(["a"], ["a"]) == "unique"                  # one unit is never shared
    assert SC.SCOPES == ("none", "unique", "subset", "shared")


def test_scope_unit_ignored_warns(caplog):
    """--scope-unit is ignored (with a warning, never silently) when the per-Sample shares are off or the Dataset
    has one Sample."""
    class _DS:
        is_multi_sample, samples = True, ["a", "b"]

    class _One:
        is_multi_sample, samples = False, ["a"]

    with caplog.at_level("WARNING", logger="cartoagent"):
        assert SC.scope_plan(_DS(), {"scope_unit": "donor", "no_sample_shares": True}) is None
        assert SC.scope_plan(_One(), {"scope_unit": "donor"}) is None
    msgs = [r.getMessage() for r in caplog.records]
    assert any("--scope-unit donor is ignored" in m and "--no-sample-shares" in m for m in msgs)
    assert any("--scope-unit donor is ignored" in m and "one Sample" in m for m in msgs)
    caplog.clear()
    with caplog.at_level("WARNING", logger="cartoagent"):
        assert SC.scope_plan(_One(), {}) is None
        assert SC.scope_plan(_DS(), {})["units"] == {"a": "a", "b": "b"}
    assert not caplog.records


def test_sample_shares():
    totals = pd.DataFrame({"a": [90.0, 10.0, 0.0], "b": [30.0, 30.0, 240.0]}, index=["0", "1", "2"])
    found = {"0": ["a", "b"], "1": ["a", "b"], "2": ["b"]}
    rows, vals = SC.sample_shares(totals, found, {"a": "a", "b": "b"}, {"a": "post", "b": "post"})
    assert vals["0"]["share_a"] == pytest.approx(0.9) and vals["0"]["share_b"] == pytest.approx(0.1)
    assert vals["0"]["scope"] == "shared" and vals["2"]["scope"] == "unique" and vals["2"]["scope_units"] == ["b"]
    assert list(rows.columns) == SC.header(SC.SAMPLE_COLUMNS)
    r = rows.set_index(["factor", "sample"])
    assert r.loc[("0", "a"), "dist_frac"] == pytest.approx(0.9 / 1.0)
    # units: both Samples from one donor -> one unit, nothing is shared
    _, v2 = SC.sample_shares(totals, found, {"a": "d1", "b": "d1"})
    assert {v["scope"] for v in v2.values()} == {"unique"} and v2["0"]["scope_units"] == ["d1"]


def test_schema_and_prose_equality(tmp_path):
    """The column documentation lists exactly the file's header, in order, and names undocumented columns."""
    out = tmp_path / "x"
    header = ["factor", "usable", "share", "found_in", "samples_share_s1", "samples_share_s2", "samples_scope",
              "reference_best_type", "reference_r", "roi_glom", "vetting_xk_min", "mystery_col"]
    Path(f"{out}.evidence.tsv").write_text("\t".join(header) + "\n" + "\t".join("1" * len(header)) + "\n")
    Path(f"{out}.samples.tsv").write_text("\t".join(SC.header(SC.SAMPLE_COLUMNS)) + "\n")
    path, missing = SC.write_columns_md(out)
    text = path.read_text()
    listed = [ln.split("`")[1] for ln in text.splitlines() if ln[:1].isdigit()]
    assert listed == header + SC.header(SC.SAMPLE_COLUMNS)
    assert missing == {"evidence": ["mystery_col"]} and SC.UNDOCUMENTED in text
    assert "(sample s1)" in text and "(group glom)" in text
    for name, desc in SC.REFERENCE_COLUMNS:
        if name != "factor":
            assert f"`reference_{name}`" not in text or desc in text
    # every fixed column of every table has a description, and patterns match their own instances
    for cols in SC.TABLES.values():
        assert all(d.strip() for _, d in cols)
        assert SC.undocumented([c.replace("{", "").replace("}", "") for c, _ in cols], cols) == []


def _ann(f, **kw):
    a = {"factor": f, "verdict": "RELIABLE-PROGRAM", "unit": "CELL-STATE-PROGRAM", "scope_units": ["a", "b"],
         "scope": "subset", "conserved_program": True, "proposed_alias": f"Alias{f}", "second_best_alias": ""}
    a.update(kw)
    return a


def test_final_record_and_validate():
    """Ported from carto-ops-custom test_ms_vetting.py with neutral scope names and units for organs."""
    a = _ann(1, second_best_alias="B", scope_units=["a", "b"], scope="subset")
    # explicit empties are corrections, omissions fall back
    r = SC.final_record(a, {"upheld": False, "corrected_second_best": "",
                            "corrected_scope_units": ["a"], "corrected_scope": "unique"})
    assert r["second_best_alias"] == "" and r["scope_units"] == ["a"] and r["scope"] == "unique"
    assert r["verdict"] == "RELIABLE-PROGRAM" and r["proposed_alias"] == "Alias1"
    assert SC.final_record(a, {"upheld": True, "corrected_scope": "none"})["scope"] == "subset"
    assert SC.final_record(a, {"upheld": False, "corrected_alias": ""})["proposed_alias"] == "Alias1"
    units = ["a", "b", "c"]
    assert SC.validate(1, SC.final_record(a, {"upheld": True}), units) == []
    bad = dict(SC.final_record(a, {"upheld": True}), scope="unique")
    assert any("inconsistent" in x for x in SC.validate(1, bad, units))
    bad = dict(SC.final_record(a, {"upheld": True}), proposed_alias="Unknown_2")
    assert any("alias" in x for x in SC.validate(1, bad, units))
    bad = dict(SC.final_record(a, {"upheld": True}), scope_units=["a"], conserved_program=True, scope="unique")
    assert any("conserved" in x for x in SC.validate(1, bad, units))
    bad = dict(SC.final_record(a, {"upheld": True}), scope_units=["z"])
    assert any("drawn from" in x for x in SC.validate(1, bad, units))
    ok = dict(SC.final_record(a, {"upheld": True}), scope_units=units, scope="shared")
    assert SC.validate(1, ok, units) == []


# ---------------------------------------------------------------- commands

@pytest.fixture
def single(env):
    folder = make_single(env / "data" / "single")
    write_model_tables(folder, "t12-f6", K=6, genes=model_genes(N_GENES), seed=1)
    return folder


def _model_ref(folder, path, model="t12-f6"):
    """A reference whose type Tk is factor k's profile (with noise): factor k should project onto Tk."""
    mat = S.read_gene_by_factor(Path(folder) / f"{model}-model.tsv")
    rng = np.random.default_rng(7)
    ref = pd.DataFrame({f"T{c}": mat[c].to_numpy() * rng.uniform(0.8, 1.2, len(mat)) for c in mat.columns},
                       index=pd.Index(mat.index, name="gene"))
    return _write_ref(path, ref)


def test_annotate_reference_command(single, run_json):
    ref = _model_ref(single, single.parent / "toyref.tsv")
    out = single.parent / "res" / "proj"
    base = ["annotate", "reference", str(single), "-l", "t12-f6", "--reference", str(ref), "-o", str(out)]
    code, js = run_json(*base)
    assert code == 4 and "reference.min_r" in js["message"]
    code, js = run_json(*base, "--min-r", "0.3", "--min-margin", "0.05", "--min-weight", "0.6", "--name", "toy")
    assert code == 0, js
    r = js["result"]
    df = pd.read_csv(f"{out}.reference.tsv", sep="\t", dtype={"factor": str})
    assert list(df["best_type"]) == [f"T{k}" for k in range(6)] and (df["basis"] == "correlation").all()
    assert r["reference"]["name"] == "toy" and r["reference"]["sha256"] == R.sha256(ref)
    assert r["profiles"].startswith("profile matrix") and r["caveat"] == R.CAVEAT
    prov = json.loads(Path(f"{out}.reference.provenance.json").read_text())
    assert prov["inputs"]["reference"]["path"] == str(ref) and prov["notes"]["caveat"] == R.CAVEAT
    assert {g["key"] for g in prov["params"]["gates"]} >= {"min_r", "min_margin", "min_weight"}
    code, js = run_json(*base[:-2], "--no-call", "-o", str(out) + "2")
    assert code == 0 and "call" not in pd.read_csv(f"{out}2.reference.tsv", sep="\t").columns


@pytest.fixture
def multi(env):
    """Multi-sample Catalog (Samples a, b) sharing t12-f6 on 64 genes; a's post holds factors 0-2, b's 3-5."""
    folder = make_multi(env / "data" / "multi")
    genes = model_genes(N_GENES)
    for i, (s, sd) in enumerate(sample_folders(folder).items()):
        paths = write_model_tables(sd, "t12-f6", K=6, genes=genes, seed=1)
        mat = S.read_gene_by_factor(paths["model"])
        weight = [1.0 if (k < 3) == (i == 0) else 0.02 for k in range(6)]
        post = (mat * weight).round(0)
        post.index.name = "Feature"
        post.to_csv(sd / "t12-f6-pixel-pseudobulk.tsv.gz", sep="\t", float_format="%.0f")
    return folder


def _evidence_args(folder, out, *extra):
    return ["annotate", "evidence", str(folder / "multi-catalog.yaml"), "-s", "a", "-l", "t12-f6", "--organism",
            "human", "--tissue", "kidney", "--context-region", "none", *extra, "-o", str(out)]


def test_evidence_multi_sample_and_reference(multi, run_json):
    folder = multi
    ref = _model_ref(sample_folders(folder)["a"], folder.parent / "toyref.tsv")
    out = folder.parent / "res" / "m"
    code, js = run_json(*_evidence_args(folder, out, "--reference", str(ref), "--no-call"))
    assert code == 0, js
    r = js["result"]
    assert r["ext_keys"][-2:] == ["samples", "reference"]
    assert r["sample_shares"]["scopes"]["unique"] == 6 and r["sample_shares"]["unit_field"] is None
    assert r["reference"]["n_types"] == 6 and r["undocumented_columns"] == {}
    evi = json.loads(Path(f"{out}.evidence.json").read_text())
    assert evi["ext"]["0"]["samples"]["scope"] == "unique" and evi["ext"]["0"]["samples"]["scope_units"] == ["a"]
    assert evi["ext"]["4"]["samples"]["share_b"] > evi["ext"]["4"]["samples"]["share_a"]
    assert evi["ext"]["3"]["reference"]["best_type"] == "T3"
    tsv = pd.read_csv(f"{out}.evidence.tsv", sep="\t", dtype=str)
    for c in ("samples_share_a", "samples_share_b", "samples_scope", "samples_scope_units", "reference_best_type",
              "reference_mixture"):
        assert c in tsv.columns
    samples = pd.read_csv(f"{out}.samples.tsv", sep="\t", dtype={"factor": str})
    assert list(samples.columns) == SC.header(SC.SAMPLE_COLUMNS) and len(samples) == 12
    assert set(samples["source"]) == {"post"}
    # the column documentation is the files' own headers, in order, every column described
    md = Path(f"{out}.columns.md").read_text()
    listed = [ln.split("`")[1] for ln in md.splitlines() if ln[:1].isdigit()]
    from cartoagent.tsv import read_header
    assert listed == (read_header(f"{out}.evidence.tsv") + read_header(f"{out}.samples.tsv")
                      + read_header(f"{out}.reference.tsv"))
    assert SC.UNDOCUMENTED not in md and str(Path(f"{out}.columns.md")) in r["outputs"]
    prompt = Path(f"{out}.prompt.md").read_text()
    assert "- cartoagent.samples:" in prompt and "- cartoagent.reference:" in prompt and "cohort" in prompt
    assert '"scope": "unique"' in prompt
    prov = json.loads(Path(f"{out}.evidence.provenance.json").read_text())
    assert prov["params"]["reference"]["sha256"] == R.sha256(ref)
    assert prov["params"]["sample_shares"]["scopes"]["unique"] == 6


def test_evidence_scope_unit_from_sample_sheet(multi, run_json, tmp_path):
    folder = multi
    sheet = tmp_path / "sheet.tsv"
    sheet.write_text("sample\tdonor\tbasis\na\td1\ttoy\nb\td1\ttoy\n")
    out = folder.parent / "res" / "u"
    code, js = run_json(*_evidence_args(folder, out, "--scope-unit", "donor", "--sample-sheet", str(sheet)))
    assert code == 0, js
    sh = js["result"]["sample_shares"]
    assert sh["unit_field"] == "donor" and sh["units"] == {"a": "d1", "b": "d1"}
    assert sh["scopes"]["unique"] == 6
    code, js = run_json(*_evidence_args(folder, folder.parent / "res" / "v", "--scope-unit", "organ",
                                        "--sample-sheet", str(sheet)))
    assert code == 3 and "donor" in js["choices"]


def test_evidence_off_switches(multi, run_json):
    folder = multi
    out = folder.parent / "res" / "off"
    code, js = run_json(*_evidence_args(folder, out, "--no-sample-shares"))
    assert code == 0, js
    assert "samples" not in js["result"]["ext_keys"] and not Path(f"{out}.samples.tsv").exists()
    assert Path(f"{out}.columns.md").exists()
    out2 = folder.parent / "res" / "plain"
    code, js = run_json(*_evidence_args(folder, out2, "--no-extensions", "--reference", "missing.tsv"))
    assert code == 0, js
    assert js["result"]["reference"] is None and js["result"]["sample_shares"] is None
    code, js = run_json(*_evidence_args(folder, folder.parent / "res" / "noref", "--reference", "missing.tsv",
                                        "--no-call"))
    assert code == 4 and "reference not found" in js["message"]


def test_extensions_registered_once_in_order():
    R.register()
    assert E.EXTENSIONS.count(SC.ext_samples) == 1 and E.EXTENSIONS.count(R.ext_reference) == 1
    assert E.EXTENSIONS.index(SC.ext_samples) < E.EXTENSIONS.index(R.ext_reference)
