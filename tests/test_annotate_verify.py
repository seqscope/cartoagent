"""`cartoagent annotate verify`, `annotate ingest`, `plot verdicts` and cartoagent.annotate.verify.

Offline: the evidence is built from synthetic matrices with cartloader's functions (as tests/test_annotate_apply.py
does), the API mode runs against a fake `anthropic` module (no key, no network), and ingest writes into the labels
store of a toy Catalog (tests/helpers). Ported tests: test_final_fields, test_merge_contract and
test_ingest_prior_contract from carto-ops tests/test_factor_vetting.py (synthetic fixtures here).
"""

import copy
import json
import re
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from cartoagent import labels as L, names as N, tools
from cartoagent.annotate import evidence as E, scheme as S, verify as V
from cartoagent.dataset import open_dataset
from helpers.catalogs import make_single, model_genes, write_model_tables

GENES = [f"G{i:02d}" for i in range(60)] + ["CD8A", "MS4A1"]
DATASET_ID = "dsid-secret-0001"
SAMPLE_ID = "smp-secret-0002"
CATALOG = "/data/secret-catalog/catalog.yaml"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_INDEX_URL", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(v, raising=False)
    tools.configure()
    return tmp_path


# ---------------------------------------------------------------- synthetic evidence and answers

def _matrix(seed=0, k=8):
    rng = np.random.default_rng(seed)
    m = rng.gamma(0.6, 3.0, size=(len(GENES), k))
    for f in range(k):
        m[f * 7:(f * 7) + 7, f] += rng.uniform(80, 600, size=7)
    return pd.DataFrame(np.round(m, 3), index=pd.Index(GENES, name="Feature"), columns=[str(c) for c in range(k)])


def _evi(tmp_path, k=8):
    m = _matrix(k=k)
    model = tmp_path / "x-model.tsv"
    m.reset_index().to_csv(model, sep="\t", index=False)
    de = S.compute_de(m)
    de["log10pval"] = -np.log10(de["pval"].clip(lower=1e-300))
    dep = tmp_path / "x-bulk-de.tsv"
    de.to_csv(dep, sep="\t", index=False)
    mb = S.build_profiles(S.read_gene_by_factor(model), S.read_de(dep), tissue="kidney")
    usable = [p for p in mb.profiles if len(p["marker_genes"]) >= 5]
    ctx = S.prompt_context(usable, [], mb.tissues, [], "human", "either", False)
    def terr(p):
        return ", ".join(f"{g} {100 - i}" for i, g in enumerate(p["marker_genes"][:4]))
    ext = {p["factor"]: {"vetting": {"mass": f"{1 + int(p['factor'])}.00%", "territory": terr(p),
                                     "xk_min": "0.81 (stable)" if int(p["factor"]) % 3 else "not measured",
                                     "neighbours": "1 (x2.1, cited by 3)", "cited_by": "2 of 7"}}
           for p in usable}
    return json.loads(json.dumps({
        "schema_version": E.SCHEMA_VERSION, "dataset": DATASET_ID, "dataset_id": DATASET_ID, "catalog": CATALOG,
        "sample": SAMPLE_ID, "samples": [], "layer": "t1-f8", "layer_kind": "decode", "model": "t1-f8",
        "model_id": "t1-f8", "family": "lda", "layer_description": E.layer_description(None, "lda"),
        "n_labels": len(mb.profiles), "organism": "human", "tissues": ["kidney"], "tissue_summary": "kidney",
        "mode": "either", "mode_source": "family default (lda)", "closed": False, "candidate_files": [],
        "candidates": [], "schema": ctx["schema"],
        "sources": {"model": str(model), "de": str(dep), "evidence_source": None, "samples": {}},
        "params": {"min_markers": 5, "batch_size": 0, "extensions": True}, "panel_genes": sorted(map(str, mb.genes)),
        "profiles": mb.profiles, "usable": [p["factor"] for p in usable], "ext": ext, "ext_keys": ["vetting"],
        "colors": {}, "batches": [{"name": "batch01", "factors": [p["factor"] for p in usable],
                                   "prompt": str(tmp_path / "x.prompt.md"),
                                   "annotations": str(tmp_path / "x.annotations.json")}],
        "prompt_source": dict(S.PROMPT_SOURCE)}, default=str))


def _ann(evi, f, label=None, kind="cell_type", conf="high", alts=()):
    p = next(p for p in evi["profiles"] if p["factor"] == f)
    label = label or f"Type {f}"
    genes = [] if kind == "unresolved" else p["marker_genes"][:3]
    return {"factor": f, "label": label, "alias": re.sub(r"\W", "", label.title()), "kind": kind,
            "compartment": "epithelial" if kind != "unresolved" else "other", "confidence": conf,
            "key_genes": genes, "alternatives": list(alts), "rationale": "genes " + ",".join(genes),
            "in_candidate_set": False}


KINDS = {"1": ("Interferon program", "program"), "2": (S.UNRESOLVED, "unresolved")}


def _setup(env, k=8):
    """OUT with its evidence, names (current names that must never reach a prompt) and the annotator's answer."""
    out = env / "res" / "x"
    out.parent.mkdir(parents=True, exist_ok=True)
    evi = _evi(out.parent, k=k)
    Path(f"{out}.evidence.json").write_text(json.dumps(evi))
    Path(f"{out}.names.json").write_text(json.dumps(
        {p["factor"]: {"current": f"CurrentSecretName{p['factor']}", "alias": "", "alias_ai": f"AiSecret{p['factor']}"}
         for p in evi["profiles"]}))
    anns = []
    for f in evi["usable"]:
        label, kind = KINDS.get(f, (None, "cell_type"))
        alts = ([{"label": "Proliferating T", "kind": "cell_type", "confidence": "low",
                  "genes": evi["profiles"][int(f)]["marker_genes"][:1]}] if f == "0" else ())
        anns.append(_ann(evi, f, label, kind, "low" if kind == "unresolved" else "high", alts))
    Path(f"{out}.annotations.json").write_text(json.dumps({"dataset_summary": "s", "annotations": anns}))
    return out, evi


def _review(f, label, alias, upheld=True, verdict="RELIABLE-PROGRAM", unit="CELL-IDENTITY", **kw):
    r = {"factor": str(f), "upheld": upheld, "issue": "" if upheld else "territory contradicts the markers",
         "verdict": verdict, "unit": unit, "corrected_label": label, "corrected_alias": alias,
         "corrected_second_best": "", "evidence": f"territory of {f}"}
    r.update(kw)
    return r


def _consistent(out, f):
    """An upheld review consistent with the annotator's class."""
    a = next(x for x in json.loads(Path(f"{out}.annotations.json").read_text())["annotations"] if x["factor"] == f)
    unit = {"cell_type": "CELL-IDENTITY", "program": "CELL-STATE-PROGRAM", "unresolved": "TECHNICAL"}[a["kind"]]
    verdict = "NOISE" if a["kind"] == "unresolved" else "RELIABLE-PROGRAM"
    return _review(f, a["label"], a["alias"], True, verdict, unit)


def _write_reviews(out, overrides=None, verifier=None):
    man = json.loads(Path(f"{out}.verify.manifest.json").read_text())
    for name, ids in man["batches"].items():
        data = {"reviews": [copy.deepcopy((overrides or {}).get(f)) or _consistent(out, f) for f in ids],
                "summary": "ok"}
        if verifier:
            data["verifier"] = verifier
        Path(f"{out}.{name}.review.json").write_text(json.dumps(data))
    return man


# ---------------------------------------------------------------- final_fields (ported)

def test_final_fields():
    """The verifier-override rule: an EXPLICIT empty corrected_second_best is a correction (rejected rewording
    cleared), not an omission; an omitted key falls back; upheld keeps the annotator's values; an empty
    corrected_alias is not a valid clear."""
    a = {"proposed_alias": "A", "second_best_alias": "B"}
    assert V.final_fields(a, {"upheld": False, "corrected_alias": "C", "corrected_second_best": ""}) == ("C", "")
    assert V.final_fields(a, {"upheld": False, "corrected_alias": "C"}) == ("C", "B")
    assert V.final_fields(a, {"upheld": True}) == ("A", "B")
    assert V.final_fields(a, {"upheld": False, "corrected_alias": "", "corrected_second_best": "D"}) == ("A", "D")


# ---------------------------------------------------------------- prompts

def test_templates_are_generic():
    """Package templates: the rubric, the unit axis and failure modes a-g, and no dataset values."""
    texts = {n: V.template(n) for n in ("rubric.md", "anchor.md", "verify.md", "synthesize.md", "system.md")}
    allt = "\n".join(texts.values())
    for v in V.VERDICTS + V.UNITS:
        assert v in texts["rubric.md"], v
    assert "BOTH" in texts["rubric.md"] and "Territory first" in texts["rubric.md"]
    assert "competing identity" in texts["rubric.md"]
    assert "REFUTE" in texts["verify.md"] and "Re-read the evidence YOURSELF" in texts["verify.md"]
    for m in "abcdefg":
        assert f"  {m}) " in texts["verify.md"], m
    assert not re.search(r"\bt\d+-f\d+\b|\bF\d{1,3}\b|\bK\s*=\s*\d|pup|xenium|f192|f48|NO_PEEK", allt, re.I)
    assert "isolation" in texts["verify.md"].lower() or "$isolation" in texts["verify.md"]


def test_prompts_keep_names_and_dataset_ids_out(env):
    out, evi = _setup(env)
    res = V.emit(out, size=3)
    files = [Path(p) for p in res["outputs"] if p.endswith((".md", ".tsv"))]
    assert any(p.name.endswith(".batch01.verify.prompt.md") for p in files)
    assert any(p.name.endswith(".batch01.verify.evidence.tsv") for p in files)
    for p in files:
        text = p.read_text()
        for secret in (DATASET_ID, SAMPLE_ID, CATALOG, "CurrentSecretName", "AiSecret", "names.json"):
            if secret == "names.json" and p.suffix == ".md":
                continue                    # the isolation note names the file it forbids
            assert secret not in text, (p.name, secret)
        assert "awk" not in text and "$" not in text.replace("$$", "")
    vp = Path(f"{out}.batch01.verify.prompt.md").read_text()
    assert "REFUTE" in vp and "vetting_territory" in vp and f"{out}.batch01.review.json" in vp
    assert "In THIS bundle (8 factors), vetting_xk_min reads:" in vp and "stable" in vp
    assert "kidney" in vp and "Isolation" in vp
    # one evidence TSV per batch: its rows are the batch's factors with the proposal columns
    man = json.loads(Path(f"{out}.verify.manifest.json").read_text())
    for name, ids in man["batches"].items():
        bt = pd.read_csv(f"{out}.{name}.verify.evidence.tsv", sep="\t", dtype=str)
        assert list(bt["factor"]) == ids and "proposed_label" in bt.columns
        assert not [c for c in bt.columns if "current" in c or "alias_ai" in c]
    # API-mode rendering inlines the rows and still carries no names or ids
    api = V.verify_prompt(res["evi"], res["bundle_df"], out, "batch01", man["batches"]["batch01"],
                          len(man["batches"]), "api", "anchor text")
    assert "```tsv" in api and DATASET_ID not in api and "CurrentSecretName" not in api and str(out) not in api


# ---------------------------------------------------------------- schema and the class flag

def test_review_schema_and_validation():
    s = V.review_schema()
    item = s["properties"]["reviews"]["items"]
    assert s["additionalProperties"] is False and item["additionalProperties"] is False
    assert set(item["required"]) == set(item["properties"])
    assert item["properties"]["verdict"]["enum"] == list(V.VERDICTS)
    assert item["properties"]["unit"]["enum"] == list(V.UNITS)
    assert item["properties"]["upheld"]["type"] == "boolean"
    good = {"reviews": [_review(0, "A", "A"), _review(1, "B", "B", upheld=False, verdict="NOISE", unit="TECHNICAL")]}
    got, probs = V.validate_review(good, ["0", "1"], "x.json")
    assert set(got) == {"0", "1"} and probs == []
    bad = {"reviews": [_review(0, "A", "A", upheld="false"), _review(0, "A", "A"), _review(5, "A", "A"),
                       _review(1, "B", "B", verdict="GOOD", unit="CELL")]}
    _, probs = V.validate_review(bad, ["0", "1"], "x.json")
    msg = " | ".join(probs)
    assert "JSON boolean" in msg and "duplicate record for factor 0" in msg and "does not belong" in msg
    assert "verdict 'GOOD'" in msg and "unit 'CELL'" in msg
    assert V.validate_review([], ["0"], "x.json")[1]


@pytest.mark.parametrize("kind,label,verdict,unit,flag", [
    ("cell_type", "T", "RELIABLE-PROGRAM", "CELL-IDENTITY", False),
    ("cell_type", "T", "REAL-BUT-UNSTABLE", "CELL-STATE-PROGRAM", True),
    ("program", "P", "RELIABLE-PROGRAM", "TISSUE-NICHE", False),
    ("program", "P", "NOISE", "CELL-STATE-PROGRAM", True),
    ("cell_type", "T", "UNCERTAIN", "TECHNICAL", True),
    ("unresolved", S.UNRESOLVED, "NOISE", "CELL-IDENTITY", False),
    ("unresolved", S.UNRESOLVED, "UNCERTAIN", "CELL-IDENTITY", False),
    ("unresolved", S.UNRESOLVED, "RELIABLE-PROGRAM", "CELL-IDENTITY", True),
    ("cell_type", S.UNRESOLVED, "NOISE", "TECHNICAL", False),
])
def test_class_disagreement(kind, label, verdict, unit, flag):
    a = {"factor": "3", "label": label, "kind": kind, "alias": "X"}
    assert V.class_disagreement(a, verdict, unit) is flag
    rec, probs = V.final_record(a, {"upheld": not flag, "verdict": verdict, "unit": unit})
    assert rec["class_disagreement"] is flag and probs == []
    if flag:   # an agreement cannot change the class
        _, probs = V.final_record(a, {"upheld": True, "verdict": verdict, "unit": unit})
        assert probs and "cannot change the class" in probs[0]


def test_upheld_review_cannot_relabel():
    a = {"factor": "4", "label": "T cell", "kind": "cell_type", "alias": "TCell"}
    _, probs = V.final_record(a, {"upheld": True, "verdict": "RELIABLE-PROGRAM", "unit": "CELL-IDENTITY",
                                  "corrected_label": "B cell"})
    assert probs and "cannot relabel" in probs[0]
    _, probs = V.final_record(a, {"upheld": True, "verdict": "RELIABLE-PROGRAM", "unit": "CELL-IDENTITY",
                                  "corrected_label": "T cell"})
    assert probs == []
    rec, probs = V.final_record(a, {"upheld": False, "verdict": "RELIABLE-PROGRAM", "unit": "CELL-IDENTITY",
                                    "corrected_label": "B cell"})
    assert probs == [] and rec["label"] == "B cell"


def test_xk_band_reading():
    """A measured xk with no band given is 'measured', never 'not measured'; only a missing value is not measured."""
    assert V.xk_band_of("0.72 (stable)") == "stable"
    assert V.xk_band_of("0.31 (marginal)") == "marginal"
    assert V.xk_band_of("0.72 (not measured)") == "measured, no band given"
    assert V.xk_band_of("0.72") == "measured, no band given"
    assert V.xk_band_of("not measured") == "not measured" and V.xk_band_of("") == "not measured"
    line = V.stability_line(pd.DataFrame({"vetting_xk_min": ["0.72 (not measured)", "0.40 (not measured)",
                                                             "not measured"]}))
    assert "2 measured, no band given" in line and "1 not measured" in line


def test_confusion_uncertain_on_unresolved_agrees_with_the_table():
    """UNCERTAIN on a factor the annotator left unresolved is not a class disagreement in the TSV, so the plot counts
    it on the diagonal: the plot's off-diagonal count equals the table's class_disagreement rows."""
    a_rows = [{"factor": "0", "label": S.UNRESOLVED, "kind": "unresolved", "alias": "U"},
              {"factor": "1", "label": "T", "kind": "cell_type", "alias": "T"},
              {"factor": "2", "label": "P", "kind": "program", "alias": "P"}]
    vs = [("UNCERTAIN", "CELL-IDENTITY"), ("UNCERTAIN", "CELL-STATE-PROGRAM"), ("RELIABLE-PROGRAM", "TISSUE-NICHE")]
    recs = [V.final_record(a, {"upheld": False, "verdict": v, "unit": u})[0] for a, (v, u) in zip(a_rows, vs)]
    df = pd.DataFrame(recs)
    rl, cl, M, _ = V.confusion(df, "annotator")
    off = sum(M[i][j] for i in range(3) for j in range(3) if i != j)
    assert off == int(df["class_disagreement"].sum()) == 1
    assert M[rl.index("unresolved")][cl.index("unresolved")] == 1


# ---------------------------------------------------------------- the merge contract (ported)

def test_merge_contract(env, run_json):
    out, evi = _setup(env)
    code, js = run_json("annotate", "verify", str(out), "--batch", "4")
    assert code == 0, js
    assert js["result"]["mode"] == "agent" and len(js["result"]["batches"]) == 2
    a0 = next(a for a in json.loads(Path(f"{out}.annotations.json").read_text())["annotations"] if a["factor"] == "0")
    over = {"3": _review(3, "Collecting duct", "", upheld=False, verdict="REAL-BUT-UNSTABLE",
                         unit="CELL-STATE-PROGRAM", corrected_second_best=""),
            "0": _review(0, a0["label"], a0["alias"])}
    del over["0"]["corrected_second_best"]       # omitted: falls back to the annotator's alternative
    _write_reviews(out, over)
    code, js = run_json("annotate", "verify", str(out), "--merge")
    assert code == 0, js
    res = js["result"]
    assert res["n_corrected"] == 1 and res["flagged"] == ["3"]
    df = pd.read_csv(f"{out}.verdicts.tsv", sep="\t", dtype=str, keep_default_na=False)
    assert list(df.columns) == V.COLUMNS + V.EXTRA_COLUMNS
    r3 = df.set_index("K").loc["3"]
    # verifier-final: the corrected verdict and label, its alias from the label, flags set
    assert (r3["verdict"], r3["label"], r3["alias"], r3["upheld"], r3["class_disagreement"]) == \
        ("REAL-BUT-UNSTABLE", "Collecting duct", "CollectingDuct", "0", "1")
    assert r3["current_name"] == "CurrentSecretName3" and r3["provenance"] == "verified"
    assert r3["proposed_label"] == "Type 3" and r3["verifier"] == V.agent()
    r0 = df.set_index("K").loc["0"]
    assert r0["second_best"] == "Proliferating T" and r0["upheld"] == "1" and r0["confidence"] == "high"
    r2 = df.set_index("K").loc["2"]
    assert (r2["verdict"], r2["annotator_class"], r2["class_disagreement"]) == ("NOISE", "unresolved", "0")
    assert Path(f"{out}.verify.synthesize.prompt.md").is_file()
    assert Path(f"{out}.verdicts.provenance.json").is_file()

    man_p = Path(f"{out}.verify.manifest.json")
    man = json.loads(man_p.read_text())
    good = man_p.read_text()
    # a manifest that expects MORE than the answers is an incomplete run, not a finished one
    man2 = dict(man, batches=dict(man["batches"], batch99=["7"]))
    man_p.write_text(json.dumps(man2))
    code, js = run_json("annotate", "verify", str(out), "--merge")
    assert code == 4 and "incomplete" in js["message"]
    # NO manifest at all: refuse with the remedy, never glob the answers
    man_p.unlink()
    code, js = run_json("annotate", "verify", str(out), "--merge")
    assert code == 4 and "annotate verify" in js["message"] and "manifest" in js["message"]
    man_p.write_text(good)
    # JSON type drift: a string "false" is truthy; the merge demands a real boolean, and writes nothing
    before = Path(f"{out}.verdicts.tsv").read_text()
    rp = Path(f"{out}.batch01.review.json")
    bad = json.loads(rp.read_text())
    bad["reviews"][1]["upheld"] = "false"
    rp.write_text(json.dumps(bad))
    code, js = run_json("annotate", "verify", str(out), "--merge")
    assert code == 4 and "boolean" in js["message"]
    assert Path(f"{out}.verdicts.tsv").read_text() == before
    # an "agreement" that changes the class is self-contradictory
    bad["reviews"][1] = dict(_consistent(out, bad["reviews"][1]["factor"]), verdict="NOISE", unit="TECHNICAL")
    rp.write_text(json.dumps(bad))
    code, js = run_json("annotate", "verify", str(out), "--merge")
    assert code == 4 and "cannot change the class" in js["message"]
    # duplicates and missing reviews are refused too
    bad["reviews"][1] = _consistent(out, bad["reviews"][1]["factor"])
    bad["reviews"].append(bad["reviews"][0])
    rp.write_text(json.dumps(bad))
    code, js = run_json("annotate", "verify", str(out), "--merge")
    assert code == 4 and "duplicate record" in js["message"]
    bad["reviews"] = bad["reviews"][1:-1]
    rp.write_text(json.dumps(bad))
    code, js = run_json("annotate", "verify", str(out), "--merge")
    assert code == 4 and "no review for factor" in js["message"]
    _write_reviews(out, over)
    # the annotations changed since the prompts were written: the digest refuses
    ap = Path(f"{out}.annotations.json")
    data = json.loads(ap.read_text())
    data["annotations"][0]["rationale"] = "edited after the verify prompts"
    ap.write_text(json.dumps(data))
    code, js = run_json("annotate", "verify", str(out), "--merge")
    assert code == 4 and "changed since the verify prompts were written" in js["message"]


def test_reemit_sets_stale_answers_aside(env, run_json):
    out, _ = _setup(env)
    assert run_json("annotate", "verify", str(out), "--batch", "4")[0] == 0
    _write_reviews(out)
    # same bundle, same batches: the answers stay valid
    assert run_json("annotate", "verify", str(out), "--batch", "4")[0] == 0
    assert Path(f"{out}.batch01.review.json").is_file()
    # other batches: the old answers are renamed, never merged
    code, js = run_json("annotate", "verify", str(out), "--batch", "0")
    assert code == 0 and js["result"]["stale"] and not Path(f"{out}.batch01.review.json").exists()
    assert list(Path(out).parent.glob("x.batch01.review.stale-*.json"))
    code, js = run_json("annotate", "verify", str(out), "--merge")
    assert code == 4 and "incomplete" in js["message"]


def test_verify_refuses_bad_annotations(env, run_json):
    out, evi = _setup(env)
    Path(f"{out}.annotations.json").unlink()
    code, js = run_json("annotate", "verify", str(out))
    assert code == 4 and "annotations not found" in js["message"]
    Path(f"{out}.annotations.json").write_text(json.dumps({"dataset_summary": "s", "annotations": [
        _ann(evi, evi["usable"][0])]}))
    code, js = run_json("annotate", "verify", str(out))
    assert code == 4 and "validation error" in js["message"]


# ---------------------------------------------------------------- API mode with a fake client

def _fake_anthropic(calls):
    mod = types.ModuleType("anthropic")
    mod.__version__ = "0.80.0"

    class APIError(Exception):
        pass
    mod.APIError = APIError

    def answer(kw):
        schema = kw["output_config"]["format"]["schema"]
        user = kw["messages"][0]["content"]
        if "anchors" in schema["properties"]:
            data = {"anchors": [{"factor": "0", "status": "SUPPORTED", "corrected_label": "", "note": "G00 120"}],
                    "neighbourhoods": "one compartment"}
        else:
            ids = [s.strip() for s in re.search(r"proposed names of factors ([^(]+) \(", user).group(1).split(",")]
            data = {"reviews": [], "summary": "fake"}
            for f in ids:
                label, kind = KINDS.get(f, (f"Type {f}", "cell_type"))
                unit = {"cell_type": "CELL-IDENTITY", "program": "CELL-STATE-PROGRAM", "unresolved": "TECHNICAL"}[kind]
                data["reviews"].append(_review(f, label, re.sub(r"\W", "", label.title()), True,
                                               "NOISE" if kind == "unresolved" else "RELIABLE-PROGRAM", unit))
        content = [SimpleNamespace(type="text", text=json.dumps(data))]
        return SimpleNamespace(stop_reason="end_turn", stop_details=None, model=kw["model"], content=content,
                               usage=SimpleNamespace(input_tokens=len(user), output_tokens=50))

    class Stream:
        def __init__(self, msg):
            self.msg = msg

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def __iter__(self):
            return iter([])

        def get_final_message(self):
            return self.msg

    class Messages:
        def __init__(self, method):
            self.method = method

        def stream(self, **kw):
            calls.append({"method": self.method, "kwargs": copy.deepcopy(kw)})
            return Stream(answer(kw))

    class Anthropic:
        def __init__(self, **kw):
            self.messages = Messages("messages.stream")
            self.beta = SimpleNamespace(messages=Messages("beta.messages.stream"))

    mod.Anthropic = Anthropic
    return mod


def test_api_mode_with_a_fake_client(env, run_json, monkeypatch):
    out, _ = _setup(env)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    code, js = run_json("annotate", "verify", str(out), "--annotator", "api")
    assert code == 4 and "ANTHROPIC_API_KEY" in js["message"]
    assert not Path(f"{out}.verify.manifest.json").exists()          # refused before any work
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-placeholder")      # never sent: the SDK is faked
    calls = []
    monkeypatch.setitem(sys.modules, "anthropic", _fake_anthropic(calls))
    code, js = run_json("annotate", "verify", str(out), "--annotator", "api", "--batch", "4",
                        "--model", "claude-sonnet-5-5", "--effort", "low", "--threads", "1")
    assert code == 0, js
    res = js["result"]
    assert res["mode"] == "api" and res["models"] == ["claude-sonnet-5-5"]
    assert len(calls) == 1 + 2 and res["usage"]["n_calls"] == 3
    kw = calls[1]["kwargs"]
    assert calls[1]["method"] == "beta.messages.stream" and kw["model"] == "claude-sonnet-5-5"
    assert kw["output_config"]["effort"] == "low" and kw["output_config"]["format"]["schema"] == V.review_schema()
    assert kw["system"] == V.system_prompt()
    user = kw["messages"][0]["content"]
    assert "anchor map" in user and "G00 120" in user
    for c in calls:
        text = json.dumps(c["kwargs"])
        assert DATASET_ID not in text and "CurrentSecretName" not in text
    for name in ("batch01", "batch02"):
        r = json.loads(Path(f"{out}.{name}.review.json").read_text())
        assert r["verifier"] == "claude-sonnet-5-5" and r["reviews"]
    df = pd.read_csv(f"{out}.verdicts.tsv", sep="\t", dtype=str, keep_default_na=False)
    assert len(df) == 8 and set(df["verifier"]) == {"claude-sonnet-5-5"} and set(df["upheld"]) == {"1"}
    assert Path(f"{out}.verify.anchor.md").read_text().startswith("# Anchor map")
    prov = json.loads(Path(f"{out}.verdicts.provenance.json").read_text())
    shas = prov["notes"]["api"]["responses_sha256"]
    assert len(shas) == 3 and all(re.fullmatch(r"[0-9a-f]{64}", v) for v in shas.values())
    assert all((Path(f"{out}.llm") / f).is_file() for f in shas)
    # a second run reuses the saved responses: no new request
    code, js = run_json("annotate", "verify", str(out), "--annotator", "api", "--batch", "4",
                        "--model", "claude-sonnet-5-5", "--effort", "low")
    assert code == 0 and len(calls) == 3 and js["result"]["usage"]["n_reused"] == 3


# ---------------------------------------------------------------- inherited verdicts, agreement, plot

def test_inherited_agreement_and_plot(env, run_json):
    out, _ = _setup(env)
    assert run_json("annotate", "verify", str(out), "--batch", "0")[0] == 0
    _write_reviews(out, {"4": _review(4, "Type 4", "Type4", False, "UNCERTAIN", "CELL-IDENTITY",
                                      issue="thin evidence")})
    prior = env / "prior.tsv"
    prior.write_text("factor\tverdict\tbest_alias\tsecond_best_alias\tcurrent_alias\n"
                     "0\tRELIABLE-PROGRAM\tA\t\tA\n1\tREAL-BUT-UNSTABLE\tB\t\tB\n2\tNOISE\tC\t\tC\n"
                     "4\tRELIABLE-PROGRAM\tD\t\tD\n")
    code, js = run_json("annotate", "verify", str(out), "--merge", "--inherited", str(prior))
    assert code == 0, js
    ag = js["result"]["agreement"]
    assert (ag["n"], ag["agree"]) == (4, 2)
    at = pd.read_csv(f"{out}.agreement.tsv", sep="\t", dtype=str)
    assert list(at.columns) == V.AGREEMENT_COLUMNS and list(at["K"]) == ["0", "1", "2", "4"]
    df = V.read_table(f"{out}.verdicts.tsv")
    rl, cl, M, skipped = V.confusion(df, "inherited")
    assert skipped == 4 and sum(map(sum, M)) == 4
    assert M[rl.index("REAL-BUT-UNSTABLE")][cl.index("RELIABLE-PROGRAM")] == 1
    assert M[rl.index("RELIABLE-PROGRAM")][cl.index("UNCERTAIN")] == 1
    assert V.miss_summary(rl, cl, M, "inherited") == "disagreements include non-UNCERTAIN verdicts"
    # the same counts from the agreement table
    rl2, cl2, M2, _ = V.confusion(V.read_table(f"{out}.agreement.tsv"), "inherited")
    assert M2 == M
    code, js = run_json("plot", "verdicts", f"{out}.verdicts.tsv", "--vs", "inherited", "-o", str(env / "fig" / "v"))
    assert code == 0, js
    r = js["result"]
    assert (r["n"], r["agree"]) == (4, 2) and r["counts"] == M
    for suf in ("pdf", "png", "caption.md", "message.md"):
        assert Path(f"{env / 'fig' / 'v'}.verdicts.vs_inherited.{suf}").is_file(), suf
    assert "agreement 2/4" in Path(f"{env / 'fig' / 'v'}.verdicts.vs_inherited.message.md").read_text()


def test_confusion_counts_annotator(env, run_json):
    df = pd.DataFrame({"K": list("012345"),
                       "annotator_class": ["cell_type", "cell_type", "program", "unresolved", "program", "cell_type"],
                       "verifier_class": ["cell_type", "program", "program", "unresolved", "unresolved", "cell_type"]})
    rl, cl, M, skipped = V.confusion(df, "annotator")
    assert rl == cl == list(V.CLASSES) and skipped == 0
    assert M == [[2, 1, 0], [0, 1, 1], [0, 0, 1]]
    assert V.miss_summary(rl, cl, M, "annotator") == "2 class disagreements flagged for the user"
    assert V.miss_summary(rl, cl, [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "annotator") == "no disagreements"
    m4 = [[3, 0, 1, 0], [0, 2, 1, 0], [0, 0, 1, 0], [0, 0, 0, 2]]
    assert V.miss_summary(list(V.VERDICTS), list(V.VERDICTS), m4, "inherited") == \
        "all disagreements on the UNCERTAIN boundary"
    with pytest.raises(Exception, match="no inherited verdicts"):
        V.confusion(df, "inherited")
    p = env / "v.verdicts.tsv"
    p.write_text(V.tsv_text(df))
    code, js = run_json("plot", "verdicts", str(p))
    assert code == 0, js
    assert js["result"]["counts"] == M and js["result"]["agree"] == 4
    assert Path(f"{env / 'v'}.verdicts.vs_annotator.png").is_file()


# ---------------------------------------------------------------- ingest (ported contract, synthetic)

def _prior_rows():
    rows = []
    for k in range(10):
        rows.append({"K": str(k), "verdict": V.VERDICTS[k % 4], "label": f"Alias{k}" if k != 7 else "",
                     "alias": f"Alias{k}" if k != 7 else "", "current_name": f"Cur{k}",
                     "overturned": "1" if k == 2 else "0", "source": "default-upheld" if k in (3, 5) else "report"})
    return rows


def test_ingest_prior_contract():
    """Inherited verdicts land in the verdicts shape with honest provenance: the audit split matches the audit
    file, alias-less rows say so in their issue, verdicts stay verbatim, confidence is 'inherited'."""
    prior = _prior_rows()
    agree = [{"factor": "0", "prior": "RELIABLE-PROGRAM", "ported": "RELIABLE-PROGRAM", "agree": "1"},
             {"factor": "1", "prior": "REAL-BUT-UNSTABLE", "ported": "UNCERTAIN", "agree": "0"},
             {"K": "6", "prior": "UNCERTAIN", "ported": "UNCERTAIN", "agree": "1"}]
    rows = V.build_ingest(prior, agree)
    V.self_check(rows, prior, agree)
    by_f = {r["K"]: r for r in rows}
    assert all(by_f[p["K"]]["verdict"] == p["verdict"] for p in prior)
    assert by_f["1"]["provenance"] == V.AUDIT_DISAGREE and "Audit disagreed" in by_f["1"]["issue"]
    assert by_f["0"]["provenance"] == by_f["6"]["provenance"] == V.AUDIT_AGREE
    assert by_f["9"]["provenance"] == V.INHERITED
    assert all(r["confidence"] == "inherited" and r["upheld"] == 1 and r["class_disagreement"] == 0 for r in rows)
    assert all("NOT read out of the source report" in by_f[k]["issue"] for k in ("3", "5"))
    assert "No alias was recovered" in by_f["7"]["issue"]
    assert "Corrected during that effort before inheritance: yes" in by_f["2"]["evidence"]
    assert list(rows[0]) == V.COLUMNS
    # an audit whose prior verdict differs from the inherited one refuses; so does an unknown factor
    with pytest.raises(Exception, match="differs from the inherited"):
        V.build_ingest(prior, [{"factor": "0", "prior": "NOISE", "ported": "NOISE", "agree": "1"}])
    with pytest.raises(Exception, match="does not have"):
        V.build_ingest(prior, [{"factor": "42", "agree": "1"}])
    with pytest.raises(Exception, match="audit split"):
        V.self_check(rows, prior, agree[:1])


@pytest.fixture
def toy(env):
    folder = make_single(env / "data" / "single")
    write_model_tables(folder, "t12-f6", K=6, genes=model_genes(48), seed=1)
    return env, folder


def test_ingest_into_the_labels_store(toy, run_json):
    env, folder = toy
    store = env / "names" / "toy.t12-f6.labels.json"
    code, js = run_json("annotate", "ingest", "-d", str(folder), "-l", "t12-f6", "--from", "catalog",
                        "--store", str(store))
    assert code == 0, js
    assert js["result"]["pass_n"] == 1 and js["result"]["n_labels"] == 6
    st = L.load(store)
    assert st["build"] == L.build_key(open_dataset(str(folder)), "t12-f6")
    cur = L.current(st)
    assert cur["0"] == "Manual0" and cur["3"] == "Program3"
    e = st["labels"]["factor"]["3"]
    assert e["confidence"] == "inherited" and "Provenance: inherited." in e["evidence"]
    assert "AI alias, draft by nature" in e["evidence"]
    assert "annotate ingest --from catalog" in st["passes"][-1]["source"]
    # a verdicts table with an audit: pass 2, provenance per factor, the -o table
    vt = env / "prior.verdicts.tsv"
    vt.write_text("factor\tverdict\tbest_alias\tcurrent_alias\n0\tRELIABLE-PROGRAM\tPodocyte\tManual0\n"
                  "1\tNOISE\t\tProgram1\n2\tUNCERTAIN\tTubule\tProgram2\n")
    audit = env / "x.agreement.tsv"
    audit.write_text("K\tprior\tported\tagree\talias\n0\tRELIABLE-PROGRAM\tRELIABLE-PROGRAM\t1\tPodocyte\n"
                     "2\tUNCERTAIN\tNOISE\t0\tTubule\n")
    code, js = run_json("annotate", "ingest", "-d", str(folder), "-l", "t12-f6", "--from", str(vt), "--audit",
                        str(audit), "--store", str(store), "-o", str(env / "res" / "inh"))
    assert code == 0, js
    r = js["result"]
    assert r["pass_n"] == 2 and r["unnamed"] == ["1"] and r["audit_disagree"] == ["2"]
    assert r["provenance_counts"] == {V.INHERITED: 1, V.AUDIT_AGREE: 1, V.AUDIT_DISAGREE: 1}
    st = L.load(store)
    assert L.current(st)["0"] == "Podocyte" and st["labels"]["factor"]["0"]["prev"] == "Manual0"
    assert "inherited+audit-disagree" in st["labels"]["factor"]["2"]["evidence"]
    assert "Verdict: UNCERTAIN" in st["labels"]["factor"]["2"]["evidence"]
    t = pd.read_csv(f"{env / 'res' / 'inh'}.ingest.tsv", sep="\t", dtype=str, keep_default_na=False)
    assert list(t.columns) == V.COLUMNS and list(t["provenance"]) == [V.AUDIT_AGREE, V.INHERITED, V.AUDIT_DISAGREE]
    # a Names table as the source: rejected rows are not carried; the wrong model's store refuses
    nt = env / "names" / "toy.t12-f6.tsv"
    N.write_table([{"K": 4, "name": "Loop", "status": "approved"}, {"K": 5, "name": "Bad", "status": "rejected"}], nt)
    code, js = run_json("annotate", "ingest", "-d", str(folder), "-l", "t12-f6", "--from", str(nt),
                        "--store", str(nt))
    assert code == 0, js
    assert js["result"]["n_labels"] == 1 and L.current(L.load(store))["4"] == "Loop"
    code, js = run_json("annotate", "ingest", "-d", str(folder), "-l", "t12-f6", "--from", "catalog",
                        "--store", str(env / "names" / "toy.t12-f3.labels.json"))
    assert code == 4 and "t12-f3" in js["message"]
    bad = env / "bad.tsv"
    bad.write_text("factor\tverdict\tbest_alias\n9\tNOISE\tX\n")
    code, js = run_json("annotate", "ingest", "-d", str(folder), "-l", "t12-f6", "--from", str(bad),
                        "--store", str(store))
    assert code == 4 and "not labels of t12-f6" in js["message"]


# ---------------------------------------------------------------- the Records store what they were made from

def test_records_store_the_hashes_of_their_inputs(env, run_json):
    """Both Records of `annotate verify` hold a sha256 beside each input file, in the form the notebook status
    reads, so the verdicts table is found older than its basis; a Record written before that is still read."""
    from cartoagent.commands._annotate import apply as A
    from cartoagent.notebook import status as ST
    out, evi = _setup(env)
    root = env / "res"
    prior = root / "prior.tsv"
    prior.write_text("factor\tverdict\tbest_alias\tsecond_best_alias\tcurrent_alias\n"
                     "0\tRELIABLE-PROGRAM\tA\t\tA\n2\tNOISE\tC\t\tC\n")
    assert run_json("annotate", "verify", str(out), "--batch", "4")[0] == 0
    emit = json.loads(Path(f"{out}.verify.provenance.json").read_text())["inputs"]
    evi_sha, ann_sha = tools.sha256_file(f"{out}.evidence.json"), tools.sha256_file(f"{out}.annotations.json")
    assert emit["evidence_sha256"] == evi_sha and emit["annotations_sha256"] == {"x.annotations.json": ann_sha}
    assert emit["evidence_content_sha256"] == A.evidence_content_sha(evi)
    assert emit["evidence"] == f"{out}.evidence.json" and emit["annotations"] == [f"{out}.annotations.json"]
    _write_reviews(out)
    code, js = run_json("annotate", "verify", str(out), "--merge", "--inherited", str(prior))
    assert code == 0, js
    rec_path = Path(f"{out}.verdicts.provenance.json")
    rec = json.loads(rec_path.read_text())
    inp = rec["inputs"]
    reviews = {f"x.{n}.review.json": tools.sha256_file(f"{out}.{n}.review.json") for n in ("batch01", "batch02")}
    assert inp["evidence_sha256"] == evi_sha and inp["reviews_sha256"] == reviews
    assert inp["annotations_sha256"] == {"x.annotations.json": ann_sha}
    assert inp["inherited_sha256"] == tools.sha256_file(prior)
    assert set(inp["reviews_content_sha256"]) == set(reviews) == {Path(r).name for r in inp["reviews"]}
    # the keys that were there before are unchanged
    assert inp["evidence"] == f"{out}.evidence.json" and inp["manifest"] == f"{out}.verify.manifest.json"
    assert re.fullmatch(r"[0-9a-f]{64}", inp["bundle_sha256"]) and inp["inherited"] == str(prior)
    # the notebook status reads every one of them as the basis of the verdicts table, and finds nothing changed
    assert sorted(Path(t).name for _, t, _, _ in ST._basis(inp)) == sorted(
        ["x.evidence.json", "x.annotations.json", "prior.tsv", *reviews])
    assert ST.judgements_older(root) == []
    # the evidence written again with the same content is not a change; a review answer that says something else is
    Path(f"{out}.evidence.json").write_text(json.dumps(evi, indent=2))
    assert tools.sha256_file(f"{out}.evidence.json") != evi_sha and ST.judgements_older(root) == []
    r1 = Path(f"{out}.batch01.review.json")
    data = json.loads(r1.read_text())
    data["summary"] = "read again"
    r1.write_text(json.dumps(data))
    notes = [n for n in ST.judgements_older(root) if n["path"] == "x.verdicts.tsv"]
    assert len(notes) == 1 and notes[0]["command"] == "annotate verify"
    assert notes[0]["basis"] == [{"path": "x.batch01.review.json", "detail": "changed"}]
    # a Record written before the hashes were stored is still read: it has no basis, so nothing is reported
    old = dict(rec, inputs={k: v for k, v in inp.items() if k in ("evidence", "manifest", "bundle_sha256", "reviews",
                                                                  "inherited")})
    assert ST._basis(old["inputs"]) == []
    rec_path.write_text(json.dumps(old))
    assert [n for n in ST.judgements_older(root) if n["path"] == "x.verdicts.tsv"] == []


# ---------------------------------------------------------------- who wrote the names, who wrote the reviews

def test_merge_warns_when_the_reviewer_wrote_the_names(env, run_json):
    """A review written by the annotator is not an independent check: --merge says so and writes it into the
    verdicts table and its Record. A review that names another writer is not marked."""
    out, evi = _setup(env)
    Path(f"{out}.annotations.provenance.json").write_text(json.dumps({"params": {"annotator": "Agent A"}}))
    assert V.annotator_of(out) == ("Agent A", "annotate apply")
    assert V.same_writer("Agent A", "agent-a") and not V.same_writer("Agent A", "Agent B") and not V.same_writer("", "")
    code, js = run_json("annotate", "verify", str(out), "--batch", "4")
    assert code == 0, js
    assert '"verifier": your own name' in Path(f"{out}.batch01.verify.prompt.md").read_text()
    _write_reviews(out, verifier="agent a")
    code, js = run_json("annotate", "verify", str(out), "--merge")
    assert code == 0, js
    warn = [w for w in js["warnings"] if "independent" in w]
    assert len(warn) == 1 and warn[0].endswith(
        "these names were checked by the agent that wrote them (Agent A); this is not an independent check. To make "
        "it one, have another agent or a person answer the verify prompts and put their own name in the "
        f'"verifier" field of each review file ({out}.batchNN.review.json), then run '
        f"`cartoagent annotate verify {out} --merge` again")
    df = pd.read_csv(f"{out}.verdicts.tsv", sep="\t", dtype=str, keep_default_na=False)
    assert set(df["annotator"]) == {"Agent A"} and set(df["self_check"]) == {"1"}
    notes = json.loads(Path(f"{out}.verdicts.provenance.json").read_text())["notes"]
    assert notes["self_check"] is True and notes["annotator"] == "Agent A" and notes["verifiers"] == ["agent a"]
    assert notes["self_check_batches"] == ["batch01", "batch02"] and notes["unnamed_reviews"] == []
    # another writer: no warning, nothing marked
    _write_reviews(out, verifier="Agent B")
    code, js = run_json("annotate", "verify", str(out), "--merge")
    assert code == 0 and not [w for w in js["warnings"] if "independent" in w], js
    df = pd.read_csv(f"{out}.verdicts.tsv", sep="\t", dtype=str, keep_default_na=False)
    assert set(df["self_check"]) == {"0"} and set(df["verifier"]) == {"Agent B"}
    # a review file that names no writer counts as written by the agent of this shell
    Path(f"{out}.annotations.provenance.json").write_text(json.dumps({"params": {"annotator": V.agent()}}))
    _write_reviews(out)
    code, js = run_json("annotate", "verify", str(out), "--merge")
    warn = [w for w in js["warnings"] if "independent" in w]
    assert code == 0 and len(warn) == 1 and "the review files do not say who wrote them" in warn[0], js
    assert f"({V.agent()}), which also wrote the names; this is not an independent check" in warn[0]


def test_verify_records_in_a_runbook_are_relative(env, run_json):
    (env / "runbook.yaml").write_text("name: toyrb\n")
    out, evi = _setup(env)
    code, js = run_json("annotate", "verify", str(out), "--batch", "4")
    assert code == 0, js
    _write_reviews(out, verifier="Agent B")
    code, js = run_json("annotate", "verify", str(out), "--merge")
    assert code == 0, js
    rel = str(Path(str(out)).resolve().relative_to(env.resolve()))
    for name in ("verify", "verdicts"):
        p = Path(f"{out}.{name}.provenance.json")
        text = p.read_text()
        assert str(env) not in text and str(env.resolve()) not in text, p
        rec = json.loads(text)
        assert rec["inputs"]["evidence"] == f"{rel}.evidence.json" and rec["inputs"]["annotations"] == [
            f"{rel}.annotations.json"]
    assert f"{rel}.verdicts.tsv" in rec["outputs"] and rec["inputs"]["reviews"] == [
        f"{rel}.batch01.review.json", f"{rel}.batch02.review.json"]
