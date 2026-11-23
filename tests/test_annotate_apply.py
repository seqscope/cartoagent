"""`cartoagent annotate apply` and cartoagent.annotate.review / report: checking an annotations JSON against its
evidence, the review tables, the HTML report and the DRAFT rows written into a Names table and its labels store.

Offline: the unit tests build an evidence dict from synthetic matrices with cartoagent.annotate.scheme (cartloader's
functions); the --names-out tests build the evidence of a toy Catalog (tests/helpers) with annotate.evidence.
"""

import json
import os
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cartoagent import labels as L, names as N, tools
from cartoagent.annotate import evidence as E, report as R, review as V, scheme as S
from cartoagent.dataset import open_dataset
from helpers.catalogs import make_single, model_genes, write_model_tables

GENES = [f"G{i:02d}" for i in range(60)] + ["NA_GENE", "CD8A", "MS4A1"]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_INDEX_URL"):
        monkeypatch.delenv(v, raising=False)
    tools.configure()
    return tmp_path


# ---------------------------------------------------------------- synthetic evidence (ported)

def _matrix(seed=0, k=8):
    """gene x factor counts: blocks of marker genes per factor, a trace factor and a near-empty one."""
    rng = np.random.default_rng(seed)
    m = rng.gamma(0.6, 3.0, size=(len(GENES), k))
    for f in range(k):
        m[f * 7:(f * 7) + 7, f] += rng.uniform(80, 600, size=7)
    m[:, k - 2] *= 0.004          # trace factor
    m[:, k - 1] = 0.05            # no structure: few markers -> not usable
    m[3, k - 1] = 40.0
    return pd.DataFrame(np.round(m, 3), index=pd.Index(GENES, name="Feature"), columns=[str(c) for c in range(k)])


def _evi(tmp_path, batch=0):
    """An evidence dict as annotate.evidence builds it, from synthetic inputs."""
    m = _matrix()
    model = tmp_path / "x-model.tsv"
    m.reset_index().to_csv(model, sep="\t", index=False)
    de = S.compute_de(m)
    de["log10pval"] = -np.log10(de["pval"].clip(lower=1e-300))
    dep = tmp_path / "x-bulk-de.tsv"
    de.to_csv(dep, sep="\t", index=False)
    mb = S.build_profiles(S.read_gene_by_factor(model), S.read_de(dep), tissue="kidney")
    usable = [p for p in mb.profiles if len(p["marker_genes"]) >= 5]
    ctx = S.prompt_context(usable, [], mb.tissues, [], "human", "either", False)
    batches = [{"name": f"batch{i:02d}", "factors": [p["factor"] for p in b],
                "annotations": str(tmp_path / f"x.batch{i:02d}.annotations.json")}
               for i, b in enumerate(S.make_batches(usable, batch), 1)]
    return json.loads(json.dumps({
        "schema_version": E.SCHEMA_VERSION, "dataset": "ds", "dataset_id": "ds", "catalog": None, "sample": "s1",
        "samples": [], "layer": "t1-f8", "layer_kind": "decode", "model": "t1-f8", "model_id": "t1-f8",
        "family": "lda", "layer_description": "programs", "n_labels": len(mb.profiles), "organism": "human",
        "tissues": ["kidney"], "tissue_summary": "kidney", "mode": "either", "mode_source": "family default (lda)",
        "closed": False, "candidate_files": [], "candidates": [], "schema": ctx["schema"],
        "sources": {"model": str(model), "de": str(dep), "evidence_source": None, "samples": {}},
        "params": {"min_markers": 5, "batch_size": batch}, "panel_genes": sorted(map(str, mb.genes)),
        "profiles": mb.profiles, "usable": [p["factor"] for p in usable],
        "ext": {usable[0]["factor"]: {"decoded_markers": ["MS4A1"]}}, "colors": {"0": "#ff0000"},
        "batches": batches, "prompt_source": dict(S.PROMPT_SOURCE)}, default=str))


def _ann(evi, f, label=None, genes=None, conf="high", kind="cell_type", alts=()):
    p = next(p for p in evi["profiles"] if p["factor"] == f)
    label = label or f"Type {f}"
    return {"factor": f, "label": label, "alias": re.sub(r"\W", "", label.title()), "kind": kind,
            "compartment": "epithelial" if kind != "unresolved" else "other", "confidence": conf,
            "key_genes": list(genes if genes is not None else p["marker_genes"][:3]), "alternatives": list(alts),
            "rationale": "genes", "in_candidate_set": False}


def test_validate_rules(tmp_path):
    evi = _evi(tmp_path)
    us = evi["usable"]
    unusable = [p["factor"] for p in evi["profiles"] if p["factor"] not in us]
    assert unusable                                            # the structureless factor
    ok = {"dataset_summary": "s", "annotations": [_ann(evi, f) for f in us]}
    anns, issues = V.validate(ok, evi)
    assert set(anns) == set(us) and not [i for i in issues if i[1] == "error"]
    # factor not in the request: ignored with a warning (cartloader), not written
    data = {"dataset_summary": "s", "annotations": ok["annotations"] + [_ann(evi, unusable[0], genes=[])]}
    anns, issues = V.validate(data, evi)
    assert unusable[0] not in anns
    assert (unusable[0], "warning", f"factor {unusable[0]} is not in the request; ignored") in issues
    # errors: invented gene, gene not shown for the factor, duplicate, unknown id, missing factor
    other = next(g for g in evi["profiles"][1]["marker_genes"] if g not in evi["profiles"][0]["marker_genes"])
    bad = [_ann(evi, us[0], genes=["G00", "NOTAGENE", other]), _ann(evi, us[1]), _ann(evi, us[1]),
           {"factor": "99"}]
    anns, issues = V.validate({"dataset_summary": "s", "annotations": bad}, evi)
    msgs = " | ".join(m for _, s, m in issues if s == "error")
    assert "NOTAGENE is not on the gene panel" in msgs and f"{other} is not in this factor's evidence" in msgs
    assert "annotated twice" in msgs and "is not a label" in msgs and f"factor {us[2]} not annotated" in msgs
    # decoded_markers (a cartoagent addition) count as shown; alternatives outside the evidence -> warning
    a = _ann(evi, us[0], genes=["MS4A1"] + evi["profiles"][0]["marker_genes"][:2],
             alts=[{"label": "alt", "kind": "program", "confidence": "low", "genes": [other]}])
    a["alias"] = "A" * 45
    anns, issues = V.validate({"dataset_summary": "s", "annotations": [a] + [_ann(evi, f) for f in us[1:]]}, evi)
    assert not [i for i in issues if i[1] == "error"]
    assert any(s == "warning" and "alternative 'alt'" in m for _, s, m in issues)
    assert any("longer than 40" in m for _, _, m in issues)
    # flags and style warnings: low confidence, Unresolved, shared labels, alias normalised
    data = [_ann(evi, us[0], conf="low"), _ann(evi, us[1], "Unresolved", [], "medium", "unresolved"),
            _ann(evi, us[2], "Same"), _ann(evi, us[3], "Same")] + [_ann(evi, f) for f in us[4:]]
    data[0]["alias"] = "type zero"
    _, issues = V.validate({"dataset_summary": "s", "annotations": data}, evi)
    assert (us[0], "flag", "low confidence") in issues and (us[1], "flag", "unresolved") in issues
    assert (us[1], "warning", "Unresolved should have low confidence") in issues
    assert any(f == us[2] and "label shared" in m for f, _, m in issues)
    assert any(f == us[0] and "normalised to 'TypeZero'" in m for f, _, m in issues)
    # schema errors
    b = _ann(evi, us[0])
    b["kind"] = "celltype"
    del b["rationale"]
    _, issues = V.validate({"dataset_summary": "s", "annotations": [b]}, evi)
    msgs = [m for _, s, m in issues if s == "error"]
    assert any("'celltype' not in" in m for m in msgs) and any("missing 'rationale'" in m for m in msgs)
    _, issues = V.validate({"annotations": []}, evi)
    assert any("missing 'dataset_summary'" in m for _, _, m in issues)


def test_merge_batches(tmp_path):
    evi = _evi(tmp_path, batch=3)
    assert len(evi["batches"]) >= 2
    files = [b["annotations"] for b in evi["batches"]]
    for b, f in zip(evi["batches"], files):
        assert V.request_ids(evi, f) == b["factors"] and V.batch_of(evi, f) == b["name"]
    b1, b2 = evi["batches"][0]["factors"], evi["batches"][1]["factors"]
    answers = [(f, {"dataset_summary": f"summary {i}", "annotations": [_ann(evi, x) for x in b["factors"]]})
               for i, (b, f) in enumerate(zip(evi["batches"], files))]
    answers[0][1]["annotations"].append(_ann(evi, b2[0]))     # not in batch01's request: ignored
    raw, summaries, issues = V.merge_answers(evi, answers)
    assert set(raw) == set(evi["usable"]) and summaries == [f"summary {i}" for i in range(len(files))]
    assert any(f == b2[0] and "not in the request" in m for f, _, m in issues)
    assert not [i for i in issues if i[1] == "error"]
    # a batch file left out: its factors are not annotated
    _, _, issues = V.merge_answers(evi, answers[:1])
    assert any(s == "error" and "batch02" in m and b2[0] in m for _, s, m in issues)
    # a factor answered by two files (one for every batch, one for batch01)
    whole = (str(tmp_path / "x.annotations.json"),
             {"dataset_summary": "all", "annotations": [_ann(evi, x) for x in evi["usable"]]})
    _, _, issues = V.merge_answers(evi, [whole, answers[0]])
    assert any(f == b1[0] and s == "error" and "annotated in several files" in m for f, s, m in issues)


def test_review_and_report(tmp_path):
    evi = _evi(tmp_path)
    us = evi["usable"]
    names = {p["factor"]: {"current": f"old{p['factor']}", "alias": "", "alias_ai": "AI"} for p in evi["profiles"]}
    data = {"dataset_summary": "summary </script> text",
            "annotations": [_ann(evi, us[0], "old0 cell")] + [_ann(evi, us[1], "Unresolved", [], "low", "unresolved")]
            + [_ann(evi, f) for f in us[2:]]}
    raw, issues = V.validate(data, evi)
    t = V.review_table(evi, raw, issues, names)
    assert list(t.columns) == V.REVIEW_COLUMNS
    assert t.loc[0, "vs_current"] == "similar" and t.loc[1, "status"] == "unfitted"
    assert t.loc[1, "new_name"].startswith("Unresolved (")
    assert set(V.diff_table(t)["vs_current"]) <= {"same", "similar", "different"}
    props = V.names_proposals(t, "src")
    assert sorted(props) == [int(p["factor"]) for p in evi["profiles"]]
    assert set(props[0]) == {"name", "evidence_top_genes", "evidence_source", "note"}
    assert props[0]["name"] == "old0 cell" and "confidence high" in props[0]["note"]
    assert "was: old2" in props[2]["note"]
    assert set(V.store_labels(t, raw)) == {str(int(f)) for f in us}
    html = R.render_report(evi, t, issues, [data["dataset_summary"]], {"title": "T", "run": {}}, raw)
    assert html.count("</script>") == 2 and "prefers-color-scheme: dark" in html
    payload = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S).group(1))
    assert payload["dot"]["genes"][:3] == evi["profiles"][0]["marker_genes"][:3]
    assert len(payload["rows"]) == len(evi["profiles"]) and payload["summaries"] == [data["dataset_summary"]]


def test_report_self_contained_and_escaped(tmp_path):
    evi = _evi(tmp_path)
    raw, issues = V.validate({"dataset_summary": "x", "annotations": [_ann(evi, f) for f in evi["usable"]]}, evi)
    hostile = "</script><script>alert(1)</script><!-- & -->"
    raw[evi["usable"][0]]["rationale"] = hostile
    t = V.review_table(evi, raw, issues)
    html = R.render_report(evi, t, issues, [hostile], {"title": "<b>T</b> & co", "run": {}}, raw)
    assert "alert(1)" in html and "<script>alert" not in html and "<!--" not in html.split("</style>", 1)[1]
    assert html.count("</script>") == 2 and "<title>&lt;b&gt;T&lt;/b&gt; &amp; co</title>" in html
    assert not re.search(r"""(?:src|href|action)\s*=\s*["']?\s*(?:https?:)?//""", html, re.I)
    assert not re.search(r"url\(\s*['\"]?(?:https?:)?//|@import", html, re.I)
    assert "http" not in R.TEMPLATE.read_text()
    payload = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S).group(1))
    assert payload["summaries"] == [hostile] and hostile in [r["rationale"] for r in payload["rows"]]


# ---------------------------------------------------------------- CLI (ported)

def _write(tmp_path, evi, annotations, stem="x"):
    (tmp_path / f"{stem}.evidence.json").write_text(json.dumps(evi))
    (tmp_path / f"{stem}.names.json").write_text(json.dumps({p["factor"]: {"current": "c"} for p in evi["profiles"]}))
    ann = tmp_path / f"{stem}.annotations.json"
    ann.write_text(json.dumps({"dataset_summary": "s", "annotations": annotations}))
    return ann


def test_cli_apply(env, run_json):
    tmp_path = env
    evi = _evi(tmp_path)
    ann = _write(tmp_path, evi, [_ann(evi, f) for f in evi["usable"]])
    code, js = run_json("annotate", "apply", str(ann))
    assert code == 0, js
    r = js["result"]
    for suf in ("annotations.tsv", "alias.tsv", "review.tsv", "diff.tsv", "validation.tsv", "annotations.html",
                "annotations.provenance.json"):
        assert (tmp_path / f"x.{suf}").exists(), suf
    assert r["n_labels"] == len(evi["profiles"]) and r["issues"]["error"] == 0 and r["names_out"] is None
    al = pd.read_csv(tmp_path / "x.alias.tsv", sep="\t", dtype=str)
    assert list(al.columns) == ["index", "alias"] and al["alias"].iloc[-1] == "Unresolved"
    at = pd.read_csv(tmp_path / "x.annotations.tsv", sep="\t")
    assert list(at.columns) == ["factor", "status", "alias", "label", "kind", "compartment", "confidence", "key_genes",
                                "alternatives", "rationale", "in_candidate_set", "abundance", "share", "de_support",
                                "n_de", "distribution", "found_in", "marker_genes"]
    assert set(at["confidence"].dropna()) <= {0.9, 0.6, 0.3}
    diff = pd.read_csv(tmp_path / "x.diff.tsv", sep="\t", dtype=str)
    assert list(diff.columns) == V.DIFF_COLUMNS and set(diff["vs_current"]) == {"different"}
    prov = json.loads((tmp_path / "x.annotations.provenance.json").read_text())
    assert prov["inputs"]["evidence_sha256"] == L.file_sha(tmp_path / "x.evidence.json") == r["evidence_sha256"]
    assert prov["inputs"]["annotations_sha256"] == {"x.annotations.json": L.file_sha(ann)}
    # an invented gene: exit 4, validation.tsv written, nothing else
    ann.write_text(json.dumps({"dataset_summary": "s", "annotations": [_ann(evi, evi["usable"][0], genes=["G00", "ZZZ"])]
                               + [_ann(evi, f) for f in evi["usable"][1:]]}))
    code, js = run_json("annotate", "apply", str(ann), "-o", str(tmp_path / "y"))
    assert code == 4 and js["error"] == "UserFixableError" and "--allow-errors" in js["message"]
    assert any("ZZZ" in e["message"] for e in js["result"]["errors"])
    assert (tmp_path / "y.validation.tsv").exists() and not (tmp_path / "y.annotations.tsv").exists()
    code, js = run_json("annotate", "apply", str(ann), "-o", str(tmp_path / "y"), "--allow-errors")
    assert code == 0 and (tmp_path / "y.annotations.tsv").exists() and js["result"]["issues"]["error"] >= 1


def test_cli_apply_evidence_changed(env, run_json):
    tmp_path = env
    evi = _evi(tmp_path)
    ann = _write(tmp_path, evi, [_ann(evi, f) for f in evi["usable"]])
    code, js = run_json("annotate", "apply", str(ann))
    assert code == 0, js
    csha = js["result"]["evidence_content_sha256"]
    prov = json.loads((tmp_path / "x.annotations.provenance.json").read_text())["inputs"]
    assert prov["evidence_content_sha256"] == csha and "x.annotations.json" in prov["annotations_content_sha256"]
    # `annotate evidence` re-run on the same inputs: only the timestamp and paths differ -> applies cleanly
    evi["created"] = "later"
    evi["out"] = str(tmp_path / "elsewhere")
    (tmp_path / "x.evidence.json").write_text(json.dumps(evi))
    os.utime(ann, (0, 0))                                      # written long before the new evidence
    code, js = run_json("annotate", "apply", str(ann))
    assert code == 0 and js["result"]["evidence_content_sha256"] == csha, js
    assert js["result"]["evidence_sha256"] != prov["evidence_sha256"] and js["result"]["issues"]["warning"] == 0
    # a real change (a profile's marker genes) -> the same answer is refused
    evi["profiles"][0]["marker_genes"] = list(reversed(evi["profiles"][0]["marker_genes"]))
    (tmp_path / "x.evidence.json").write_text(json.dumps(evi))
    code, js = run_json("annotate", "apply", str(ann))
    assert code == 4 and any("re-annotate" in e["message"] and "x.annotations.provenance.json" in e["message"]
                             for e in js["result"]["errors"])
    ann.write_text(ann.read_text() + "\n")                     # whitespace only: still the same answer
    code, js = run_json("annotate", "apply", str(ann))
    assert code == 4
    data = json.loads(ann.read_text())
    data["dataset_summary"] = "re-annotated"                  # a new answer: no longer the one applied before
    ann.write_text(json.dumps(data))
    code, js = run_json("annotate", "apply", str(ann))
    assert code == 0, js


def test_cli_apply_bad_inputs(env, run_json):
    tmp_path = env
    evi = _evi(tmp_path)
    ann = _write(tmp_path, evi, [_ann(evi, f) for f in evi["usable"]])
    code, js = run_json("annotate", "apply", str(ann), "--evidence", str(tmp_path / "nope.evidence.json"))
    assert code == 4 and "not found" in js["message"]
    old = dict(evi, schema_version=1)
    (tmp_path / "old.evidence.json").write_text(json.dumps(old))
    code, js = run_json("annotate", "apply", str(ann), "--evidence", str(tmp_path / "old.evidence.json"))
    assert code == 4 and "older" in js["message"]
    other = tmp_path / "z.annotations.json"
    other.write_text(ann.read_text())
    code, js = run_json("annotate", "apply", str(ann), str(other))
    assert code == 4 and "different evidence prefixes" in js["message"]


# ---------------------------------------------------------------- --names-out and the labels store

@pytest.fixture
def toy(env):
    """Evidence of a toy Catalog's LDA model t12-f6 (6 factors, 48 genes), written by annotate.evidence."""
    folder = make_single(env / "data" / "single")
    write_model_tables(folder, "t12-f6", K=6, genes=model_genes(48), seed=1)
    out = env / "res" / "f6"
    out.parent.mkdir(parents=True)
    ds = open_dataset(str(folder))
    evi = E.build_evidence(ds, "t12-f6", out, organism="human", tissue="kidney", extensions=False)
    evi["out"] = str(out)
    E.write_evidence(evi, out)
    evi = json.loads(Path(f"{out}.evidence.json").read_text())
    return env, folder, out, evi


def _toy_answer(out, evi, labels=None):
    labels = labels or {}
    ann = Path(f"{out}.annotations.json")
    ann.write_text(json.dumps({"dataset_summary": "toy kidney", "annotations": [
        _ann(evi, f, labels.get(f, f"Type {f}")) for f in evi["usable"]]}))
    return ann


def test_names_out_writes_drafts_and_a_store_pass(toy, run_json):
    env, folder, out, evi = toy
    assert evi["catalog"] and evi["usable"] == [str(k) for k in range(6)]
    ann = _toy_answer(out, evi)
    table = env / "names" / "toy.t12-f6.tsv"
    code, js = run_json("annotate", "apply", str(ann), "--names-out", str(table), "--annotator", "agent A")
    assert code == 0, js
    res = js["result"]["names_out"]
    assert res["added"] == list(range(6)) and res["updated"] == res["kept"] == [] and res["pass"] == 1
    assert res["wired"] is False
    df = N.read_table(table)
    assert list(df.columns)[:6] == list(N.COLUMNS) and set(df["status"]) == {"draft"}
    assert df.loc[2, "name"] == "Type 2" and "evidence sha256" in df.loc[2, "evidence_source"]
    st = L.load(N.store_path(table))
    assert st["build"] == L.build_key(open_dataset(str(folder)), "t12-f6")
    assert L.current(st) == {str(k): f"Type {k}" for k in range(6)}
    assert st["passes"][-1]["by"] == "agent A" and "annotate apply" in st["passes"][-1]["source"]
    # a second round: draft rows are replaced, the store gets pass 2
    ann = _toy_answer(out, evi, {"3": "Proximal tubule"})
    code, js = run_json("annotate", "apply", str(ann), "--names-out", str(table))
    assert code == 0, js
    assert js["result"]["names_out"]["updated"] == list(range(6)) and js["result"]["names_out"]["pass"] == 2
    assert N.read_table(table).loc[3, "name"] == "Proximal tubule"
    st = L.load(N.store_path(table))
    assert st["labels"]["factor"]["3"]["label"] == "Proximal tubule" and st["labels"]["factor"]["3"]["prev"] == "Type 3"
    # the report records the Names table and a Catalog reference for the model matrix, not a path
    html = Path(f"{out}.annotations.html").read_text()
    payload = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S).group(1))
    assert payload["meta"]["names_out"]["table"].endswith("toy.t12-f6.tsv")
    ref = payload["meta"]["run"]["sources"]["model"]
    assert ref["key"] == "model" and ref["model"] == "t12-f6" and ref["catalog"] == evi["catalog"]
    assert str(env / "cache") not in html and payload["dot"]["genes"]


HEADERS = {"6 columns": list(N.COLUMNS), "5 columns": ["K", "name", "status", "evidence_top_genes", "note"]}


@pytest.mark.parametrize("layout", list(HEADERS))
def test_names_out_never_overwrites_approved_rows(toy, run_json, layout):
    env, folder, out, evi = toy
    header = HEADERS[layout]
    table = env / "names" / "toy.t12-f6.tsv"
    table.parent.mkdir(parents=True)
    rows = {0: ["0", "Podocyte", "approved", "NPHS1", "src", "approved 2026-11-01 by Ann"],
            1: ["1", "Not this", "rejected", "", "src", ""],
            2: ["2", "Old draft", "DRAFT", "", "src", ""]}
    text = "\t".join(header) + "\n" + "".join(
        "\t".join(v for c, v in zip(N.COLUMNS, r) if c in header) + "\n" for r in rows.values())
    table.write_text(text)
    approved_line = text.splitlines()[1]
    ann = _toy_answer(out, evi, {"0": "Glomerular cell", "1": "Other cell"})
    code, js = run_json("annotate", "apply", str(ann), "--names-out", str(table))
    assert code == 0, js
    res = js["result"]["names_out"]
    assert res["kept"] == [0, 1] and res["updated"] == [2] and res["added"] == [3, 4, 5]
    lines = table.read_text().splitlines()
    assert lines[0].split("\t") == header                    # the layout is kept
    df = N.read_table(table)
    assert (df.loc[0, "name"], df.loc[0, "status"]) == ("Podocyte", "approved")
    assert "proposed" in df.loc[0, "note"] and "Glomerular cell" in df.loc[0, "note"]
    assert lines[1] != approved_line and lines[1].startswith("0\tPodocyte\tapproved")
    assert (df.loc[1, "name"], df.loc[1, "status"]) == ("Not this", "rejected")
    assert (df.loc[2, "name"], df.loc[2, "status"]) == ("Type 2", "draft")
    assert set(df.loc[3:, "status"]) == {"draft"}
    if layout == "5 columns":
        assert "evidence_source" not in lines[0]
    # the store: the approved row recorded as approved (seeded), never relabelled by the annotator's pass
    st = L.load(N.store_path(table))
    assert L.current(st)["0"] == "Podocyte" and "1" not in L.current(st)
    assert res["recorded"] == [2, 3, 4, 5] and L.current(st)["2"] == "Type 2"
    assert [p["source"].split(" ")[0] for p in st["passes"]] == ["existing", "annotate"]


def test_names_out_refusals(toy, run_json):
    env, folder, out, evi = toy
    ann = _toy_answer(out, evi)
    code, js = run_json("annotate", "apply", str(ann), "--names-out", str(env / "names" / "toy.t12-f9.tsv"))
    assert code == 4 and "evidence is of t12-f6" in js["message"]
    assert not (env / "names" / "toy.t12-f9.labels.json").exists()
    bad = json.loads(ann.read_text())
    bad["annotations"][0]["key_genes"] = ["NOPE1", "NOPE2", "NOPE3"]
    ann.write_text(json.dumps(bad))
    table = env / "names" / "toy.t12-f6.tsv"
    code, js = run_json("annotate", "apply", str(ann), "--names-out", str(table), "--allow-errors")
    assert code == 4 and "never writes names" in js["message"] and not table.exists()
    # a store of another build (a refitted model) refuses before the table is touched
    ann = _toy_answer(out, evi)
    table.parent.mkdir(parents=True, exist_ok=True)
    L.init(N.store_path(table), "0" * 16, {"factor": [str(k) for k in range(6)]})
    L.merge(N.store_path(table), {"factor": {"0": "x"}}, 1)
    code, js = run_json("annotate", "apply", str(ann), "--names-out", str(table))
    assert code == 4 and "build" in js["message"] and not table.exists()


def test_names_out_unknown_factor_refuses_before_writing(toy, run_json):
    env, folder, out, evi = toy
    extra = dict(evi["profiles"][-1], factor=type(evi["profiles"][-1]["factor"])(6))
    evi = dict(evi, profiles=evi["profiles"] + [extra], usable=evi["usable"] + [extra["factor"]])
    Path(f"{out}.evidence.json").write_text(json.dumps(evi))
    ann = _toy_answer(out, evi)
    table = env / "names" / "toy.t12-f6.tsv"
    code, js = run_json("annotate", "apply", str(ann), "--names-out", str(table))
    assert code == 4 and "not labels of t12-f6" in js["message"], js
    assert not N.store_path(table).exists() and not table.exists()
    assert not Path(f"{out}.annotations.tsv").exists() and not Path(f"{out}.review.tsv").exists()


def test_report_local_paths(tmp_path, monkeypatch):
    rb = tmp_path / "rb"
    (rb / "results" / "a" / "b" / "c").mkdir(parents=True)
    (rb / "runbook.yaml").write_text("name: rb\n")
    base = rb / "results" / "a" / "b" / "c"
    deep = rb / "data dir" / "model file.tsv"                 # inside the Runbook, 4 folders up, with spaces
    assert R._local(deep, base) == os.path.join("..", "..", "..", "..", "data dir", "model file.tsv")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    far = tmp_path / "x" / "y" / "z.tsv"                       # outside the Runbook, under home
    assert R._local(far, base) == "~/x/y/z.tsv"
    evi = {"sources": {"model": str(rb / "my model.tsv"), "de": "computed from the factor model (compute_de)",
                       "evidence_source": "pmtiles",
                       "samples": {"s1": {"what": "w", "path": str(rb / "s 1.tsv")}}}}
    refs = R.source_refs(evi, rb / "results")
    assert refs["model"] == os.path.join("..", "my model.tsv") and refs["de"].startswith("computed from")
    assert refs["samples"]["s1"]["path"] == os.path.join("..", "s 1.tsv")


def test_report_refetches_the_model_matrix_from_the_catalog(toy):
    env, folder, out, evi = toy
    refs = R.source_refs(evi, env)
    assert refs["model"] == R.catalog_ref(evi, "model") and refs["de"] == R.catalog_ref(evi, "de")
    gone = dict(evi, sources=dict(evi["sources"], model=str(env / "cache" / "gone-model.tsv")))
    m = R.report_matrix(gone)
    assert m is not None and list(m.columns) == [str(k) for k in range(6)]
    pmt = dict(evi, sources=dict(evi["sources"], model=str(out) + ".profiles.tsv", evidence_source="pmtiles"))
    assert R.source_refs(pmt, out.parent)["model"] == "f6.profiles.tsv"
    assert R.report_matrix(pmt) is None


def test_report_finds_the_model_of_evidence_written_in_a_notebook_step(toy, monkeypatch):
    """Evidence of a notebook step names a cache file as <cache>/... and a Runbook file relative to the Runbook
    (tools.mask_machine_paths); the report still finds the matrix, with no Catalog to fall back on."""
    from cartoagent import tools
    env, folder, out, evi = toy
    model = Path(evi["sources"]["model"])
    want = R.report_matrix(evi)
    # a local profiles file of the Runbook (PMTiles pseudobulk): relative to the Runbook, read from a unit's results
    rb = env / "rb"
    res = rb / "common" / "02-a" / "results"
    res.mkdir(parents=True)
    (rb / "runbook.yaml").write_text("name: rb\n")
    prof = res / "f6.profiles.tsv"
    prof.write_bytes(model.read_bytes())
    src = tools.mask_machine_paths({"model": str(prof), "evidence_source": "pmtiles"}, rb)
    assert src["model"] == "common/02-a/results/f6.profiles.tsv"
    step = dict(evi, sources=dict(evi["sources"], **src))
    got = R.report_matrix(step, res)
    assert got is not None and got.equals(want)
    assert R.source_refs(step, res)["model"] == "f6.profiles.tsv"
    # a table in the cache, with no Catalog route (a local Run directory, or evidence_source set)
    cached = env / "cache" / "remote" / "x" / model.name
    cached.parent.mkdir(parents=True)
    cached.write_bytes(model.read_bytes())
    src = tools.mask_machine_paths({"model": str(cached)}, rb)
    assert src["model"] == "<cache>/remote/x/" + model.name
    step = dict(evi, catalog=None, sources=dict(evi["sources"], **src, evidence_source="pmtiles"))
    got = R.report_matrix(step, res)
    assert got is not None and got.equals(want)
    assert R.source_refs(step, res)["model"] == src["model"]            # stays masked in the report
    # a published Catalog table: the masked path is found too (no re-fetch needed)
    assert R.report_matrix(dict(evi, sources=dict(evi["sources"], **src)), res).equals(want)


# ---------------------------------------------------------------- Records inside a Runbook; genes not measured

def test_records_in_a_runbook_hold_no_path_of_this_machine(toy, run_json):
    """Typed in the shell with the files in a Runbook: both Records (beside the annotations, beside the Names
    table) store paths relative to the Runbook, and the Names table's Record is found from the table."""
    from cartoagent.notebook import status as ST
    from cartoagent.report import claims, convert
    env, folder, out, evi = toy
    (env / "runbook.yaml").write_text("name: toyrb\n")
    ann = _toy_answer(out, evi)
    table = env / "names" / "toy.t12-f6.tsv"
    code, js = run_json("annotate", "apply", str(ann), "--names-out", str(table), "--runbook", str(env))
    assert code == 0, js
    rec_path, names_rec = Path(f"{out}.annotations.provenance.json"), env / "names" / "toy.t12-f6.provenance.json"
    assert js["result"]["names_out"]["record"] == str(names_rec)
    for p in (rec_path, names_rec):
        text = p.read_text()
        assert str(env) not in text and str(env.resolve()) not in text, p
    rec, nrec = json.loads(rec_path.read_text()), json.loads(names_rec.read_text())
    assert rec["inputs"]["evidence"] == "res/f6.evidence.json" and rec["inputs"]["annotations"] == [
        "res/f6.annotations.json"]
    assert "names/toy.t12-f6.tsv" in rec["outputs"] and rec["params"]["names_out"] == "names/toy.t12-f6.tsv"
    assert nrec["outputs"] == ["names/toy.t12-f6.tsv", "names/toy.t12-f6.labels.json"]
    assert nrec["inputs"]["evidence_sha256"] == rec["inputs"]["evidence_sha256"]
    # the Report finds the Names table's Record in its own folder, with the files the names were made from
    root = env.resolve()
    found = convert._record_of(root, root / "names" / "toy.t12-f6.tsv", saved=True)
    assert found is not None and found.name == "toy.t12-f6.provenance.json"
    assert sorted(b["path"] for b in claims.judgement_basis(root, "names/toy.t12-f6.provenance.json")) == [
        "res/f6.annotations.json", "res/f6.evidence.json"]
    assert ST.judgements_older(root) == []
    # without --runbook the Runbook is the one the output lies in
    code, js = run_json("annotate", "apply", str(ann))
    assert code == 0, js
    assert str(env) not in rec_path.read_text()


def test_names_with_a_gene_the_dataset_does_not_measure(tmp_path):
    """A label that names a marker gene the Dataset does not measure gets a warning; a key gene a flag."""
    evi = _evi(tmp_path)
    f = evi["usable"][0]
    genes = next(p["marker_genes"] for p in evi["profiles"] if p["factor"] == f)
    evi["not_measured"] = {"n_model_genes": 63, "n_not_measured": 2, "factors": {f: [genes[0], genes[1]]}}
    data = {"dataset_summary": "s", "annotations": [
        _ann(evi, x, f"Podocyte ({genes[0]}+)" if x == f else None) for x in evi["usable"]]}
    _, issues = V.validate(data, evi)
    mine = [(s, m) for x, s, m in issues if x == f]
    assert ("warning", f"the label names {genes[0]}, which this Dataset does not measure (not on its gene panel; "
                       "the gene comes from the data the profiles were made from): take it out of the label and "
                       "the alias") in mine
    assert ("flag", f"key gene(s) {genes[1]} not measured in this Dataset (not on its gene panel)") in mine
    del evi["not_measured"]
    assert not [m for x, s, m in V.validate(data, evi)[1] if "measure" in m]
