"""cartoagent.annotate.scheme against cartloader's scheme (annotate_factors_with_llm.py joint.v2 and
generate_candidate_labels_with_llm.py candidates.v1).

The golden tests run offline: tests/fixtures/annotate/goldens/ holds synthetic inputs and what cartloader's own
scripts computed from them (scripts/refresh-annotate-goldens.py). For the same inputs the scheme must give the same
evidence, the same requests byte for byte and the same post-processing. test_live_parity_with_cartloader repeats
the comparison against a local cartloader checkout when CARTOAGENT_CARTLOADER is set (read only; never written).
"""

import importlib.util
import json
import logging
import os
from pathlib import Path

import pytest

from cartoagent import errors
from cartoagent.annotate import scheme as S

REPO = Path(__file__).resolve().parents[1]
GOLDENS = REPO / "tests" / "fixtures" / "annotate" / "goldens"
INPUTS = GOLDENS / "inputs"


def _load_refresh_script():
    spec = importlib.util.spec_from_file_location("refresh_annotate_goldens", REPO / "scripts" /
                                                  "refresh-annotate-goldens.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


R = _load_refresh_script()     # SCENARIOS, scenario_inputs, encode, build_goldens, ... (no cartloader import)
enc = R.encode


def golden(name):
    return json.loads((GOLDENS / name).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- the scheme's side, on the golden inputs

def _profiles(s):
    ms = [{"name": x["name"], "tissue": x["tissue"]} for x in s.samples]
    raw = {x["name"]: S.read_gene_by_factor(x["pseudobulk"]) for x in s.samples}
    b = S.build_profiles(S.read_gene_by_factor(s.model), S.read_de(s.de) if s.de else None, ms, raw,
                         tissue=s.tissue, top_n=s.top_n, primary=s.primary, secondary=s.secondary,
                         no_specificity=s.no_specificity, no_sample_markers=s.no_sample_markers)
    return ms, b


def scheme_scenario(inputs, name):
    sc = R.SCENARIOS[name]
    s = R.scenario_inputs(inputs, sc)
    ms, b = _profiles(s)
    cands = S.load_candidates(s.cands, b.genes) if s.cands else []
    usable = [p for p in b.profiles if len(p["marker_genes"]) >= s.min_markers]
    ctx = S.prompt_context(usable, ms, b.tissues, cands, s.organism, s.mode, s.closed)
    reqs = [S.build_request(ctx, x, f"batch{i:02d}") for i, x in enumerate(S.make_batches(usable, s.batch), 1)]
    return enc({"scenario": dict(sc, name=name),
                "evidence": {"profiles": b.profiles, "tissues": b.tissues, "genes": b.genes,
                             "sample_totals": b.sample_totals},
                "candidates": cands, "usable": [p["factor"] for p in usable],
                "requests": [{"name": n, "system": sy, "user": u, "schema": sch, "ids": ids,
                              "prompt_text": S.prompt_text(sy, u)} for n, sy, u, sch, ids in reqs]})


def scheme_texts():
    out = {k: getattr(S, k) for k in (
        "PROMPT_VERSION", "JOINT_PROMPT", "EVIDENCE_NOTES_SUMMARY", "EVIDENCE_NOTES_MULTI",
        "EVIDENCE_NOTES_SAMPLE_MARKERS", "EVIDENCE_NOTES_SPECIFICITY", "MODE_DESCRIPTIONS", "COMPARTMENTS",
        "CONFIDENCE_LEVELS", "UNRESOLVED", "GENE_COLUMN_ALIASES", "PSEUDOCOUNT", "CHI2_PVAL_MAX")}
    out["response_schema"] = S.response_schema()
    out["response_schema_closed"] = S.response_schema(["X", "Y"])
    return enc(out)


def scheme_statistics(inputs, aligned=False):
    m = S.read_gene_by_factor(inputs / "matrix3.tsv")
    chi2, fc, gt = S.de_stats(m.to_numpy())
    de = S.compute_de(m)
    mk = S.marker_genes(de)
    samples = R.scenario_inputs(inputs, {"samples": R.N_SAMPLES, "mode": "either"}).samples
    if aligned:     # read first, then align (what the evidence builder does)
        pbs = S.align_sample_matrices(samples, {s["name"]: S.read_gene_by_factor(s["pseudobulk"]) for s in samples},
                                      list(m.columns))
    else:
        pbs = S.read_sample_pseudobulks(samples, list(m.columns))
    dists = S.factor_distributions(samples, pbs)
    return enc({
        "compute_de": [{"kwargs": kw, "result": S.compute_de(m, **kw)}
                       for kw in ({}, {"min_count": 5.0}, {"min_fold_change": 3.0, "max_pval": 1e-6})],
        "de_stats": {"chi2": chi2, "fold_change": fc, "gene_total": gt},
        "chi2_threshold": {"0.001": S._chi2_threshold(1e-3), "1e-06": S._chi2_threshold(1e-6)},
        "chi2_sf_1df": [[x, S._chi2_sf_1df(x)] for x in R.CHI2_SF_POINTS],
        "factor_sort": sorted(R.SORT_KEYS, key=S.factor_sort_key),
        "marker_genes_top4": S.marker_genes(de, top_n=4),
        "marker_genes": mk,
        "specificity_categories": S.specificity_categories(m, mk),
        "factor_summaries_matrix": S.factor_summaries(de, list(m.columns), m),
        "factor_summaries": S.factor_summaries(de, list(m.columns)),
        "read_sample_pseudobulks": pbs,
        "factor_distributions": dists,
        "per_sample_markers": S.per_sample_markers(pbs, dists),
        "read_rgb": S.read_rgb(inputs / "x-rgb.tsv"),
        "read_de": S.read_de(inputs / "x-bulk-de.tsv"),
        "read_gene_by_factor": S.read_gene_by_factor(inputs / "x-model.tsv"),
    })


def scheme_digest(inputs):
    s = R.scenario_inputs(inputs, R.SCENARIOS["batched"])
    ms, b = _profiles(s)
    usable = [p for p in b.profiles if len(p["marker_genes"]) >= s.min_markers]
    ctx = S.prompt_context(usable, ms, b.tissues, [], s.organism, s.mode, s.closed)
    return enc({"digest_lines": {p["factor"]: S.digest_line(p) for p in usable},
                "factor_lines": {p["factor"]: S.factor_line(p, ctx["sample_tissue"]) for p in usable},
                "batches": {str(n): [[p["factor"] for p in x] for x in S.make_batches(usable, n)]
                            for n in (0, 1, 3, 100)}})


def scheme_annotations(inputs):
    s = R.scenario_inputs(inputs, R.SCENARIOS["candidates_open"])
    _, b = _profiles(s)
    cands = S.load_candidates(s.cands, b.genes)
    usable = [p for p in b.profiles if len(p["marker_genes"]) >= s.min_markers]
    raw = R.raw_answers([p["factor"] for p in usable][:-1])
    labels = {c["label"] for c in cands}
    table = S.to_annotations(b.profiles, usable, raw, labels)
    alias = S.alias_table(table)
    return enc({"raw": raw, "candidate_labels": labels, "table": table, "annotations_tsv": R.frame_text(table),
                "alias_pairs": alias.values.tolist(), "alias_tsv": R.frame_text(alias),
                "pending_table": S.to_annotations(b.profiles, usable, {}, labels, pending="dry run: no LLM call"),
                "no_candidates_table": S.to_annotations(b.profiles, usable, raw, set()),
                "normalize_alias": {c: S.normalize_alias(c) for c in R.ALIAS_CASES}})


def scheme_candidate_prompt():
    return enc({
        "PROMPT_VERSION": S.CANDIDATE_PROMPT_VERSION, "CANDIDATE_PROMPT": S.CANDIDATE_PROMPT,
        "CANDIDATES_SCHEMA": S.CANDIDATES_SCHEMA, "MODE_DESCRIPTIONS": S.MODE_DESCRIPTIONS,
        "MODE_GUIDANCE": S.MODE_GUIDANCE, "EFFORT_ORDER": S.EFFORT_ORDER,
        "requests": [{"organism": o, "tissue": t, "mode": md, "request": S.candidate_request(o, t, md)}
                     for o, t, md in R.CANDIDATE_REQUESTS],
        "symbol_case": {o: S.symbol_case(o) for o in ("human", "Homo sapiens", "hs", "Mouse", "rat", "zebrafish")},
        "cache_keys": [{"args": list(a), "key": S.cache_key(*a)} for a in R.CACHE_KEYS],
        "cache_paths": [{"args": [d, list(a), mdl, eff], "path": S.cache_path(d, S.cache_key(*a), mdl, eff)}
                        for a in R.CACHE_KEYS for d, mdl, eff in R.CACHE_PATHS],
    })


def scheme_candidate_postprocess():
    raw = json.loads(json.dumps(R.CANDIDATE_RAW))
    cases = [{"mode": mode, "tissue": "Kidney", "request": list(S.candidate_request("human", "Kidney", mode)),
              "candidates": S.candidate_postprocess(raw, "Kidney", mode), "key": S.cache_key("human", "Kidney", mode)}
             for mode in ("either", "cell_type", "program")]
    return enc({"raw": R.CANDIDATE_RAW, "cases": cases,
                "normalize_alias": {c: S.normalize_alias(c) for c in R.ALIAS_CASES}})


def scheme_goldens(inputs):
    out = {f"{name}.request.json": scheme_scenario(inputs, name) for name in R.SCENARIOS}
    out["texts.json"] = scheme_texts()
    out["statistics.json"] = scheme_statistics(inputs)
    out["digest.json"] = scheme_digest(inputs)
    out["annotations.json"] = scheme_annotations(inputs)
    out["candidates.prompt.json"] = scheme_candidate_prompt()
    out["candidates.postprocess.json"] = scheme_candidate_postprocess()
    return out


# ---------------------------------------------------------------- golden tests (offline)

def test_goldens_cover_every_scenario():
    names = {p.name for p in GOLDENS.glob("*.json")} - {"meta.json"}
    assert names == {f"{n}.request.json" for n in R.SCENARIOS} | {
        "texts.json", "statistics.json", "digest.json", "annotations.json", "candidates.prompt.json",
        "candidates.postprocess.json"}
    meta = golden("meta.json")
    assert meta["prompt_version"] == S.PROMPT_VERSION and meta["candidate_prompt_version"] == S.CANDIDATE_PROMPT_VERSION


@pytest.mark.parametrize("name", list(R.SCENARIOS))
def test_prompt_bytes_match_cartloader(name):
    """Same inputs -> identical evidence, candidates, usable factors and (name, system, user, schema, ids) per batch."""
    want, got = golden(f"{name}.request.json"), scheme_scenario(INPUTS, name)
    assert got["scenario"] == want["scenario"]
    assert got["evidence"]["profiles"] == want["evidence"]["profiles"]
    assert got["evidence"] == want["evidence"]
    assert got["candidates"] == want["candidates"] and got["usable"] == want["usable"]
    assert len(got["requests"]) == len(want["requests"]) >= 1
    for g, w in zip(got["requests"], want["requests"]):
        assert (g["name"], g["ids"]) == (w["name"], w["ids"])
        assert g["system"] == w["system"]                 # byte for byte
        assert g["user"] == w["user"]                     # byte for byte
        assert g["schema"] == w["schema"]                 # enum of candidate labels when closed
        assert g["prompt_text"] == w["prompt_text"]       # cartloader --dry-run file
    sc = R.SCENARIOS[name]
    if sc.get("closed"):
        assert got["requests"][0]["schema"]["properties"]["annotations"]["items"]["properties"]["label"]["enum"][-1] \
            == "Unresolved"
    if sc.get("batch") and sc["samples"]:
        assert len(got["requests"]) >= 2 and "for contrast only" in got["requests"][0]["user"]


def test_schema_and_texts_match_cartloader():
    want, got = golden("texts.json"), scheme_texts()
    for k in want:
        assert got[k] == want[k], k
    assert S.PROMPT_SOURCE["prompt_version"] == want["PROMPT_VERSION"] == "joint.v2"
    assert S.PROMPT_SOURCE["cartloader_commit"] == "7ac3c1c"


def test_statistics_match_cartloader():
    want = golden("statistics.json")
    for aligned in (False, True):
        got = scheme_statistics(INPUTS, aligned=aligned)
        for k in want:
            assert got[k] == want[k], k


def test_digest_and_batches_match_cartloader():
    want, got = golden("digest.json"), scheme_digest(INPUTS)
    assert got["digest_lines"] == want["digest_lines"]
    assert got["factor_lines"] == want["factor_lines"]
    assert got["batches"] == want["batches"]
    assert len(got["batches"]["3"]) >= 2 and got["batches"]["0"] == got["batches"]["100"]


def test_to_annotations_and_alias_match_cartloader():
    want, got = golden("annotations.json"), scheme_annotations(INPUTS)
    for k in want:
        assert got[k] == want[k], k
    rationale = set(r[got["table"]["__frame__"]["columns"].index("rationale")] for r in got["table"]["__frame__"]["data"])
    assert {"not returned by the model", "too few marker genes"} <= rationale
    aliases = [a for _, a in got["alias_pairs"]]
    assert "Unresolved_1" in aliases and "Same_1" in aliases and "Same_2" in aliases
    assert got["alias_tsv"].startswith("index\talias\n")
    assert len(S.normalize_alias("x" * 50)) == 50              # no truncation (cartloader)
    conf = got["table"]["__frame__"]["columns"].index("confidence")
    assert {r[conf] for r in got["table"]["__frame__"]["data"]} <= {0.9, 0.6, 0.3, ""}


def test_candidate_prompt_matches_cartloader():
    want, got = golden("candidates.prompt.json"), scheme_candidate_prompt()
    for k in want:
        assert got[k] == want[k], k
    assert S.CANDIDATE_PROMPT_VERSION == "candidates.v1"


def test_candidate_postprocess_matches_cartloader():
    want, got = golden("candidates.postprocess.json"), scheme_candidate_postprocess()
    assert got == want
    either = got["cases"][0]["candidates"]
    assert [c["label"] for c in either] == ["PrincipalCell", "G2MProgram"]      # duplicate and empty label dropped
    assert {c["kind"] for c in got["cases"][1]["candidates"]} == {"cell_type"}   # kind forced to the mode


# ---------------------------------------------------------------- cartoagent's own rules on top of the port

def _batched_ctx():
    s = R.scenario_inputs(INPUTS, R.SCENARIOS["batched"])
    ms, b = _profiles(s)
    usable = [p for p in b.profiles if len(p["marker_genes"]) >= s.min_markers]
    return usable, S.prompt_context(usable, ms, b.tissues, [], s.organism, s.mode, False)


def _strip_extensions(user, ext):
    """Remove cartoagent's marked additions from an extended user text."""
    assert ext["notes"] in user and user.endswith(ext["trailer"])
    u = user[:-len(ext["trailer"])] if ext["trailer"] else user
    u = u.replace(ext["notes"], "", 1)
    out = []
    for ln in u.split("\n"):
        if ln.startswith('{"id": '):
            d = json.loads(ln)
            d.pop(S.EXT_KEY, None)
            ln = json.dumps(d, ensure_ascii=False)
        out.append(ln)
    return "\n".join(out)


def test_extensions_are_separable():
    """With additions, removing the marked block, the trailing EXT_KEY keys and the trailer gives cartloader's text."""
    usable, ctx = _batched_ctx()
    want = golden("batched.request.json")["requests"]
    ext = {"notes": f"\n\n{S.EXT_HEADING}\n- family: x\n",
           "factors": {p["factor"]: {"roi": {"g": "1% of mass"}} for p in usable},
           "trailer": f"\n\n{S.EXT_RULES_HEADING}\n14. rule\nOutput: ..."}
    for i, x in enumerate(S.make_batches(usable, 3), 1):
        _, system, user, schema, _ = S.build_request(ctx, x, f"batch{i:02d}", ext)
        core = want[i - 1]
        assert system == core["system"] and enc(schema) == core["schema"]
        assert user != core["user"] and _strip_extensions(user, ext) == core["user"]
        assert user.index("- marker_genes:") < user.index(S.EXT_HEADING) < user.index("Candidate labels")
        assert f'"{S.EXT_KEY}": {{"roi"' in user
        assert S.build_request(ctx, x, f"batch{i:02d}", {})[2] == core["user"]


def test_closed_without_candidates_is_user_fixable():
    usable, _ = _batched_ctx()
    with pytest.raises(errors.UserFixableError, match="--closed requires --candidates"):
        S.prompt_context(usable, [], ["kidney"], [], "human", "either", True)


def test_prompt_source_without_and_with_checkout(tmp_path, monkeypatch, caplog):
    monkeypatch.delenv(S.CARTLOADER_ENV, raising=False)
    assert S.cartloader_dir() is None and S.prompt_source() == S.PROMPT_SOURCE
    monkeypatch.setenv(S.CARTLOADER_ENV, str(tmp_path / "missing"))
    assert S.cartloader_dir() is None
    scripts = tmp_path / "cl" / "cartloader" / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "annotate_factors_with_llm.py").write_text('PROMPT_VERSION = "joint.v3"\n')
    (scripts / "generate_candidate_labels_with_llm.py").write_text('PROMPT_VERSION = "candidates.v1"\n')
    monkeypatch.setenv(S.CARTLOADER_ENV, str(tmp_path / "cl"))
    logger = logging.getLogger("cartoagent")
    monkeypatch.setattr(logger, "propagate", True)
    with caplog.at_level(logging.WARNING, logger="cartoagent"):
        src = S.prompt_source()
    assert src["local_prompt_version"] == "joint.v3" and src["local_candidate_prompt_version"] == "candidates.v1"
    assert src["prompt_version"] == "joint.v2" and src["local_commit"] is None
    assert "joint.v3" in caplog.text and "candidates.v1" not in caplog.text


def test_scheme_has_no_catalog_or_output_code():
    text = (REPO / "cartoagent" / "annotate" / "scheme.py").read_text(encoding="utf-8")
    for banned in ("cartoagent.dataset", "open_dataset", "s3://", "boto", "to_csv", "write_text", '"w"',
                   "import requests", "urllib"):
        assert banned not in text, banned


# ---------------------------------------------------------------- live parity (needs a cartloader checkout)

needs_cartloader = pytest.mark.skipif(not os.environ.get("CARTOAGENT_CARTLOADER"),
                                      reason="set CARTOAGENT_CARTLOADER to a cartloader checkout")


@needs_cartloader
def test_live_parity_with_cartloader(tmp_path):
    """cartloader's scripts, imported read-only from $CARTOAGENT_CARTLOADER, give what the scheme gives; and the
    stored goldens are still what cartloader computes (otherwise run scripts/refresh-annotate-goldens.py)."""
    root = os.environ["CARTOAGENT_CARTLOADER"]
    cl, clg = R.load_cartloader(root)
    live = R.build_goldens(cl, clg, INPUTS)
    ours = scheme_goldens(INPUTS)
    assert set(live) == set(ours)
    for name in live:
        assert ours[name] == live[name], f"{name}: cartoagent differs from cartloader"
    # fresh inputs from cartloader are the stored ones, byte for byte, and give the same results
    R.write_inputs(cl, tmp_path / "inputs")
    for p in sorted(INPUTS.iterdir()):
        assert (tmp_path / "inputs" / p.name).read_bytes() == p.read_bytes(), p.name
    stale = [n for n in live if live[n] != golden(n)]
    assert not stale, f"goldens differ from this cartloader checkout: {stale}; run scripts/refresh-annotate-goldens.py"
    src = S.prompt_source()
    assert src["local_prompt_version"] == S.PROMPT_VERSION == cl.PROMPT_VERSION
    assert src["local_candidate_prompt_version"] == S.CANDIDATE_PROMPT_VERSION == clg.PROMPT_VERSION
