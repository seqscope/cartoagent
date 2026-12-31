#!/usr/bin/env python
"""Refresh the golden files of cartoagent/annotate/scheme.py from cartloader's own scripts.

    .venv/bin/python scripts/refresh-annotate-goldens.py [--cartloader DIR] [--out DIR] [--check]

DIR is a local cartloader checkout (default $CARTOAGENT_CARTLOADER). Its two scripts,
cartloader/scripts/annotate_factors_with_llm.py and generate_candidate_labels_with_llm.py, are imported
read-only: `requests` and `anthropic` are stubbed in sys.modules when they are not installed (as the earlier analysis's
tests did), no bytecode is written next to them, and candidate generation runs on a fake LLM answer with its
cache in a temporary folder. No network call is made.

It writes, under tests/fixtures/annotate/goldens/ (--out):
  inputs/                      synthetic inputs (gene x factor model, bulk DE, colours, three per-Sample
                               pseudobulks, two candidate files, a second matrix for the statistics)
  <scenario>.request.json      one per scenario of test_prompt_bytes_match_cartloader: the evidence, the
                               candidates, the usable factors and every request (name, system, user, schema,
                               ids, and the --dry-run prompt text)
  texts.json                   prompt texts, constants and the response schema
  statistics.json              bulk DE, markers, specificity, summaries, distributions, readers
  digest.json                  digest and factor lines, batches
  annotations.json             to_annotations, the annotations and alias TSVs, normalize_alias
  candidates.prompt.json       candidate prompt, schema, cache keys and paths
  candidates.postprocess.json  candidate post-processing of a fixed answer
  meta.json                    cartloader commit and the sha256 of both scripts

and tests/fixtures/annotate/llm/requests.golden.json: cartloader's Claude request (call_claude, the candidate
complete_json), run_request's .llm/ files and find_cached, all under the fake anthropic SDK of
tests/test_annotate_llm.py (cl_llm_goldens; no network, needs pytest importable).

--check compares instead of writing and exits 1 when a golden differs. tests/test_annotate_scheme.py imports this
file for SCENARIOS, encode() and build_goldens() (its live parity test).
"""

import argparse
import contextlib
import datetime as dt
import gzip
import hashlib
import importlib
import importlib.util
import json
import math
import os
import subprocess
import sys
import tempfile
import types
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
GOLDENS = REPO / "tests" / "fixtures" / "annotate" / "goldens"
LLM_GOLDEN = REPO / "tests" / "fixtures" / "annotate" / "llm" / "requests.golden.json"
ANNOTATE_SCRIPT = "cartloader/scripts/annotate_factors_with_llm.py"
CANDIDATES_SCRIPT = "cartloader/scripts/generate_candidate_labels_with_llm.py"
STUBBED = ("requests", "anthropic")


# ---------------------------------------------------------------- cartloader (read-only import)

def load_script(root, rel, name):
    """Import one cartloader script from a checkout without writing into it."""
    path = Path(root) / rel
    if not path.exists():
        raise FileNotFoundError(f"{path} not found: is {root} a cartloader checkout?")
    added = []
    for mod in STUBBED:
        try:
            importlib.import_module(mod)
        except ImportError:
            sys.modules[mod] = types.ModuleType(mod)
            added.append(mod)
    old = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
    finally:
        sys.dont_write_bytecode = old
        for mod in added:
            sys.modules.pop(mod, None)
    return m


def load_cartloader(root):
    """(annotate_factors_with_llm, generate_candidate_labels_with_llm) as modules."""
    return (load_script(root, ANNOTATE_SCRIPT, "cl_annotate_factors_with_llm"),
            load_script(root, CANDIDATES_SCRIPT, "cl_generate_candidate_labels_with_llm"))


# ---------------------------------------------------------------- JSON encoding shared with the tests

def encode(obj):
    """A JSON-ready, comparable form: frames and arrays with their dtypes, numpy scalars as Python values,
    NaN and infinities as tagged strings, sets sorted, tuples as lists."""
    if isinstance(obj, pd.DataFrame):
        return {"__frame__": {"columns": encode(list(obj.columns)), "index": encode(list(obj.index)),
                              "index_name": obj.index.name, "dtypes": [str(t) for t in obj.dtypes],
                              "data": encode(obj.to_numpy(dtype=object).tolist())}}
    if isinstance(obj, np.ndarray):
        return {"__array__": {"dtype": str(obj.dtype), "shape": list(obj.shape), "data": encode(obj.tolist())}}
    if isinstance(obj, np.generic):
        return encode(obj.item())
    if isinstance(obj, float):
        return {"__float__": repr(obj)} if (math.isnan(obj) or math.isinf(obj)) else obj
    if isinstance(obj, dict):
        return {str(k): encode(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [encode(v) for v in obj]
    if isinstance(obj, (set, frozenset)):
        return encode(sorted(obj))
    return obj


def frame_text(df):
    """A table as cartloader writes it (to_csv, tab-separated, no index)."""
    return df.to_csv(sep="\t", index=False)


# ---------------------------------------------------------------- synthetic inputs (the earlier analysis code)

GENES = [f"G{i:02d}" for i in range(60)] + ["NA_GENE", "CD8A", "MS4A1"]
N_SAMPLES = 3
TISSUES = ("kidney", "kidney", "lung")

SCENARIOS = {
    "single": dict(samples=0, mode="either"),
    "single_no_de": dict(samples=0, mode="program", no_de=True),
    "single_options": dict(samples=0, mode="either", top_n=5, primary="FoldChange", secondary="Chi2",
                           no_specificity=True, min_markers=3),
    "multi": dict(samples=3, mode="cell_type"),
    "multi_one_tissue": dict(samples=2, mode="either", tissues=["kidney", "kidney", "kidney"]),
    "multi_no_sample_markers": dict(samples=3, mode="either", no_sample_markers=True),
    "candidates_open": dict(samples=0, mode="either", candidates=True),
    "candidates_closed": dict(samples=3, mode="either", candidates=True, closed=True),
    "batched": dict(samples=3, mode="either", batch=3),
    "batched_single": dict(samples=0, mode="either", batch=2),
}
CANDIDATE_REQUESTS = [("human", "kidney (IgA nephropathy)", "either"), ("mouse", "skin wound", "cell_type"),
                      ("zebrafish", "fin", "program")]
CACHE_KEYS = [("Human ", "Kidney  X", "either"), ("mouse", " Lung\tCancer ", "program")]
CACHE_PATHS = [("cache", "claude-opus-5-5", "low"), ("cache", "agent/x", "agent")]
CANDIDATE_RAW = {"candidates": [
    {"label": "Principal Cell", "alias": "", "kind": "cell_type", "description": " d ",
     "canonical_markers": ["AQP2", " ", "AQP3 "]},
    {"label": "PrincipalCell", "alias": "PC", "kind": "cell_type", "description": "dup", "canonical_markers": ["X"]},
    {"label": "", "alias": "U", "kind": "program", "description": "unknown", "canonical_markers": ["A"]},
    {"label": "G2M program", "alias": "G2M", "kind": "program", "description": "cycling", "canonical_markers": ["MKI67"]}]}
ALIAS_CASES = ["cd8 t cell", "`Naive CD8+ T`", "B-cell/plasma", "", "x" * 50, "a\nb", "  'Quoted alias'  ",
               "Type 2", "IL7R+ memory T (CD4)"]
SORT_KEYS = ["10", "2", "-1", "b", "a", "0"]
CHI2_SF_POINTS = [0.0, 0.5, 3.84, 10.83, 100.0, -1.0]


def matrix(seed=0, k=8):
    """gene x factor counts: blocks of marker genes per factor, a trace factor and a near-empty one."""
    rng = np.random.default_rng(seed)
    m = rng.gamma(0.6, 3.0, size=(len(GENES), k))
    for f in range(k):
        m[f * 7:(f * 7) + 7, f] += rng.uniform(80, 600, size=7)
    m[:, k - 2] *= 0.004          # trace factor
    m[:, k - 1] = 0.05            # no structure: few markers -> not usable
    m[3, k - 1] = 40.0
    return pd.DataFrame(np.round(m, 3), index=pd.Index(GENES, name="Feature"), columns=[str(c) for c in range(k)])


def _write_gz(path, text):
    path.write_bytes(gzip.compress(text.encode("utf-8"), mtime=0))


def write_inputs(cl, dest, seed=0):
    """Write the synthetic inputs into dest/ (deterministic bytes); the bulk DE is cartloader's compute_de."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    m = matrix(seed)
    (dest / "x-model.tsv").write_text(frame_text(m.reset_index()), encoding="utf-8")
    de = cl.compute_de(m)
    de["log10pval"] = -np.log10(de["pval"].clip(lower=1e-300))
    (dest / "x-bulk-de.tsv").write_text(frame_text(de), encoding="utf-8")
    rgb = pd.DataFrame({"R": range(0, 240, 30), "G": 10, "B": 200, "Color_hex": "#000000",
                        "Name": [str(i) for i in range(8)]})
    (dest / "x-rgb.tsv").write_text(frame_text(rgb), encoding="utf-8")
    rng = np.random.default_rng(seed + 1)
    for i in range(N_SAMPLES):
        w = rng.uniform(0.05, 1.0, size=m.shape[1])
        w[i] = 3.0
        if i == 0:
            w[2] = 0.0            # factor 2 absent from sample 0
        pb = (m * w).round(3)
        _write_gz(dest / f"s{i}-pixel-pseudobulk.tsv.gz", frame_text(pb.drop(index=GENES[i]).reset_index()))
    for j, labs in enumerate([[("Alpha", "cell_type", ["G00", "G01", "ZZZ"]), ("Beta", "program", ["G07", "G08"])],
                              [("Alpha", "cell_type", ["G02", "G00"]), ("Gamma", "cell_type", ["G14", "CD8A"])]]):
        (dest / f"cand{j}.json").write_text(json.dumps({"schema_version": 1, "candidates": [
            {"label": lab, "alias": lab, "kind": kind, "description": "d", "canonical_markers": mk,
             "tissues": [f"t{j}"], "source": "tissue"} for lab, kind, mk in labs]}), encoding="utf-8")
    (dest / "matrix3.tsv").write_text(frame_text(matrix(3).reset_index()), encoding="utf-8")


def scenario_inputs(inputs, sc):
    """Paths and options of one scenario on the inputs folder (the same for cartloader and cartoagent)."""
    inputs = Path(inputs)
    tissues = sc.get("tissues", TISSUES)
    samples = [{"name": f"s{i}", "tissue": tissues[i], "pseudobulk": str(inputs / f"s{i}-pixel-pseudobulk.tsv.gz")}
               for i in range(sc["samples"])]
    return SimpleNamespace(
        model=str(inputs / "x-model.tsv"), de=None if sc.get("no_de") else str(inputs / "x-bulk-de.tsv"),
        rgb=str(inputs / "x-rgb.tsv"), samples=samples, tissue="kidney",
        cands=[str(inputs / f"cand{j}.json") for j in range(2)] if sc.get("candidates") else [],
        top_n=sc.get("top_n", 10), primary=sc.get("primary", "Chi2"), secondary=sc.get("secondary", "FoldChange"),
        no_specificity=sc.get("no_specificity", False), no_sample_markers=sc.get("no_sample_markers", False),
        min_markers=sc.get("min_markers", 5), mode=sc["mode"], closed=sc.get("closed", False),
        batch=sc.get("batch", 0), organism="human")


def raw_answers(factors):
    """A fixed model answer for to_annotations: an Unresolved factor, a repeated alias, low and medium confidence."""
    out = {}
    for i, f in enumerate(factors):
        out[f] = {"factor": f, "label": "Unresolved" if i == 1 else ("Same" if i in (2, 3) else f"Type {f}"),
                  "alias": "Unresolved" if i == 1 else ("Same" if i in (2, 3) else f"type {f}"),
                  "kind": "unresolved" if i == 1 else "cell_type", "compartment": "immune",
                  "confidence": ["high", "low", "medium", "low"][i % 4], "key_genes": ["G00", "G01", "G02"],
                  "alternatives": [{"label": "Alpha", "kind": "program", "confidence": "low", "genes": ["G03"]}],
                  "rationale": "because", "in_candidate_set": False}
    return out


# ---------------------------------------------------------------- cartloader's results

def cl_scenario(cl, inputs, name):
    sc = SCENARIOS[name]
    s = scenario_inputs(inputs, sc)
    args = SimpleNamespace(model=s.model, de=s.de, primary_rank=s.primary, secondary_rank=s.secondary, top_n=s.top_n,
                           no_specificity=s.no_specificity, no_sample_markers=s.no_sample_markers, tissue=s.tissue)
    b = cl.build_profiles(args, s.samples)
    cands = cl.load_candidates(s.cands, b.genes) if s.cands else []
    usable = [p for p in b.profiles if len(p["marker_genes"]) >= s.min_markers]
    ctx = cl.prompt_context(usable, s.samples, b.tissues, cands, s.organism, s.mode, s.closed)
    reqs = [cl.build_request(ctx, x, f"batch{i:02d}") for i, x in enumerate(cl.make_batches(usable, s.batch), 1)]
    return {"scenario": dict(sc, name=name),
            "evidence": {"profiles": b.profiles, "tissues": b.tissues, "genes": b.genes,
                         "sample_totals": b.sample_totals},
            "candidates": cands, "usable": [p["factor"] for p in usable],
            "requests": [{"name": n, "system": sy, "user": u, "schema": sch, "ids": ids,
                          # what cartloader --dry-run writes to <stem>.llm/<name>.prompt.txt
                          "prompt_text": f"# SYSTEM\n{sy}\n\n# USER\n{u}\n"}
                         for n, sy, u, sch, ids in reqs]}


def cl_texts(cl):
    out = {k: getattr(cl, k) for k in (
        "PROMPT_VERSION", "JOINT_PROMPT", "EVIDENCE_NOTES_SUMMARY", "EVIDENCE_NOTES_MULTI",
        "EVIDENCE_NOTES_SAMPLE_MARKERS", "EVIDENCE_NOTES_SPECIFICITY", "MODE_DESCRIPTIONS", "COMPARTMENTS",
        "CONFIDENCE_LEVELS", "UNRESOLVED", "GENE_COLUMN_ALIASES", "PSEUDOCOUNT", "CHI2_PVAL_MAX")}
    out["response_schema"] = cl.response_schema()
    out["response_schema_closed"] = cl.response_schema(["X", "Y"])
    return out


def cl_statistics(cl, inputs):
    inputs = Path(inputs)
    m = cl.read_gene_by_factor(inputs / "matrix3.tsv")
    chi2, fc, gt = cl.de_stats(m.to_numpy())
    de = cl.compute_de(m)
    mk = cl.marker_genes(de)
    samples = scenario_inputs(inputs, {"samples": N_SAMPLES, "mode": "either"}).samples
    pbs = cl.read_sample_pseudobulks(samples, list(m.columns))
    dists = cl.factor_distributions(samples, pbs)
    return {
        "compute_de": [{"kwargs": kw, "result": cl.compute_de(m, **kw)}
                       for kw in ({}, {"min_count": 5.0}, {"min_fold_change": 3.0, "max_pval": 1e-6})],
        "de_stats": {"chi2": chi2, "fold_change": fc, "gene_total": gt},
        "chi2_threshold": {"0.001": cl._chi2_threshold(1e-3), "1e-06": cl._chi2_threshold(1e-6)},
        "chi2_sf_1df": [[x, cl._chi2_sf_1df(x)] for x in CHI2_SF_POINTS],
        "factor_sort": sorted(SORT_KEYS, key=cl.factor_sort_key),
        "marker_genes_top4": cl.marker_genes(de, top_n=4),
        "marker_genes": mk,
        "specificity_categories": cl.specificity_categories(m, mk),
        "factor_summaries_matrix": cl.factor_summaries(de, list(m.columns), m),
        "factor_summaries": cl.factor_summaries(de, list(m.columns)),
        "read_sample_pseudobulks": pbs,
        "factor_distributions": dists,
        "per_sample_markers": cl.per_sample_markers(pbs, dists),
        "read_rgb": cl.read_rgb(inputs / "x-rgb.tsv"),
        "read_de": cl.read_de(inputs / "x-bulk-de.tsv"),
        "read_gene_by_factor": cl.read_gene_by_factor(inputs / "x-model.tsv"),
    }


def cl_digest(cl, inputs):
    s = scenario_inputs(inputs, SCENARIOS["batched"])
    args = SimpleNamespace(model=s.model, de=s.de, primary_rank=s.primary, secondary_rank=s.secondary, top_n=s.top_n,
                           no_specificity=s.no_specificity, no_sample_markers=s.no_sample_markers, tissue=s.tissue)
    b = cl.build_profiles(args, s.samples)
    usable = [p for p in b.profiles if len(p["marker_genes"]) >= s.min_markers]
    ctx = cl.prompt_context(usable, s.samples, b.tissues, [], s.organism, s.mode, s.closed)
    return {"digest_lines": {p["factor"]: cl.digest_line(p) for p in usable},
            "factor_lines": {p["factor"]: cl.factor_line(p, ctx["sample_tissue"]) for p in usable},
            "batches": {str(n): [[p["factor"] for p in x] for x in cl.make_batches(usable, n)] for n in (0, 1, 3, 100)}}


def cl_annotations(cl, inputs):
    s = scenario_inputs(inputs, SCENARIOS["candidates_open"])
    args = SimpleNamespace(model=s.model, de=s.de, primary_rank=s.primary, secondary_rank=s.secondary, top_n=s.top_n,
                           no_specificity=s.no_specificity, no_sample_markers=s.no_sample_markers, tissue=s.tissue)
    b = cl.build_profiles(args, s.samples)
    cands = cl.load_candidates(s.cands, b.genes)
    usable = [p for p in b.profiles if len(p["marker_genes"]) >= s.min_markers]
    raw = raw_answers([p["factor"] for p in usable][:-1])        # last usable factor not returned
    labels = {c["label"] for c in cands}
    table = cl.to_annotations(b.profiles, usable, raw, labels)
    pairs = cl.suffix_duplicates(list(zip(table["factor"], table["alias"])))
    pending = cl.to_annotations(b.profiles, usable, {}, labels, pending="dry run: no LLM call")
    return {"raw": raw, "candidate_labels": labels, "table": table, "annotations_tsv": frame_text(table),
            "alias_pairs": pairs, "alias_tsv": frame_text(pd.DataFrame(pairs, columns=["index", "alias"])),
            "pending_table": pending, "no_candidates_table": cl.to_annotations(b.profiles, usable, raw, set()),
            "normalize_alias": {c: cl.normalize_alias(c) for c in ALIAS_CASES}}


def cl_candidate_prompt(clg):
    return {
        "PROMPT_VERSION": clg.PROMPT_VERSION, "CANDIDATE_PROMPT": clg.CANDIDATE_PROMPT,
        "CANDIDATES_SCHEMA": clg.CANDIDATES_SCHEMA, "MODE_DESCRIPTIONS": clg.MODE_DESCRIPTIONS,
        "MODE_GUIDANCE": clg.MODE_GUIDANCE, "EFFORT_ORDER": clg.EFFORT_ORDER,
        "requests": [{"organism": o, "tissue": t, "mode": md, "request": clg.render(
            clg.CANDIDATE_PROMPT, organism=o, tissue_context=t, min_candidates=80, max_candidates=200,
            mode_description=clg.MODE_DESCRIPTIONS[md], mode_guidance=clg.MODE_GUIDANCE[md],
            symbol_case=clg.symbol_case(o))} for o, t, md in CANDIDATE_REQUESTS],
        "symbol_case": {o: clg.symbol_case(o) for o in ("human", "Homo sapiens", "hs", "Mouse", "rat", "zebrafish")},
        "cache_keys": [{"args": list(a), "key": clg.cache_key(*a)} for a in CACHE_KEYS],
        "cache_paths": [{"args": [d, list(a), mdl, eff], "path": clg.cache_path(d, clg.cache_key(*a), mdl, eff)}
                        for a in CACHE_KEYS for d, mdl, eff in CACHE_PATHS],
    }


@contextlib.contextmanager
def _patched(module, name, value):
    old = getattr(module, name)
    setattr(module, name, value)
    try:
        yield
    finally:
        setattr(module, name, old)


def cl_candidate_postprocess(clg):
    cases = []
    for mode in ("either", "cell_type", "program"):
        seen = {}

        def fake(args, system, user, schema):
            seen["request"] = [system, user]
            return json.loads(json.dumps(CANDIDATE_RAW)), "model", {}
        with tempfile.TemporaryDirectory() as tmp, _patched(clg, "complete_json", fake):
            gargs = SimpleNamespace(organism="human", mode=mode, cache_dir=str(Path(tmp) / "g"), no_generate=False,
                                    min_candidates=80, max_candidates=200, api_type="claude", model_name="m",
                                    effort="low")
            ref = clg.generate(gargs, "Kidney")
        cases.append({"mode": mode, "tissue": "Kidney", "request": seen["request"], "candidates": ref["candidates"],
                      "key": ref["key"]})
    return {"raw": CANDIDATE_RAW, "cases": cases, "normalize_alias": {c: clg.normalize_alias(c) for c in ALIAS_CASES}}


def build_goldens(cl, clg, inputs):
    """{file name: encoded golden} computed by cartloader on the inputs folder."""
    out = {f"{name}.request.json": cl_scenario(cl, inputs, name) for name in SCENARIOS}
    out["texts.json"] = cl_texts(cl)
    out["statistics.json"] = cl_statistics(cl, inputs)
    out["digest.json"] = cl_digest(cl, inputs)
    out["annotations.json"] = cl_annotations(cl, inputs)
    out["candidates.prompt.json"] = cl_candidate_prompt(clg)
    out["candidates.postprocess.json"] = cl_candidate_postprocess(clg)
    return {k: encode(v) for k, v in out.items()}


def script_digests(root):
    return {rel: hashlib.sha256((Path(root) / rel).read_bytes()).hexdigest()
            for rel in (ANNOTATE_SCRIPT, CANDIDATES_SCRIPT)}


def meta(root, cl, clg):
    try:
        commit = subprocess.run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"], capture_output=True,
                                text=True).stdout.strip() or None
    except OSError:
        commit = None
    return {"cartloader_commit": commit, "prompt_version": cl.PROMPT_VERSION,
            "candidate_prompt_version": clg.PROMPT_VERSION, "scripts_sha256": script_digests(root),
            "refreshed": dt.date.today().isoformat(), "numpy": np.__version__, "pandas": pd.__version__}


def llm_goldens(root, cl, clg):
    """tests/fixtures/annotate/llm/requests.golden.json: cartloader's Claude request, .llm/ files and find_cached
    under the fake SDK of tests/test_annotate_llm.py (needs the goldens' inputs/ written first)."""
    sys.path.insert(0, str(REPO / "tests"))
    spec = importlib.util.spec_from_file_location("test_annotate_llm", REPO / "tests" / "test_annotate_llm.py")
    t = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(t)
    m = meta(root, cl, clg)
    return {"meta": {"cartloader_commit": m["cartloader_commit"], "scripts_sha256": m["scripts_sha256"],
                     "refreshed": dt.date.today().isoformat(), "fake_anthropic_version": t.FAKE_VERSION,
                     "made_by": "tests/test_annotate_llm.py cl_llm_goldens"},
            **t.cl_llm_goldens(cl, clg, sys.modules[__name__])}


def dump(obj):
    return json.dumps(obj, indent=1, ensure_ascii=False, sort_keys=False) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--cartloader", default=os.environ.get("CARTOAGENT_CARTLOADER"),
                    help="cartloader checkout, read only (default: $CARTOAGENT_CARTLOADER)")
    ap.add_argument("--out", default=str(GOLDENS), help=f"golden folder (default: {GOLDENS.relative_to(REPO)})")
    ap.add_argument("--check", action="store_true", help="compare with the goldens instead of writing them")
    a = ap.parse_args(argv)
    if not a.cartloader:
        ap.error("set CARTOAGENT_CARTLOADER or pass --cartloader")
    cl, clg = load_cartloader(a.cartloader)
    out = Path(a.out)
    if a.check:
        with tempfile.TemporaryDirectory() as tmp:
            write_inputs(cl, Path(tmp) / "inputs")
            same_inputs = all((Path(tmp) / "inputs" / p.name).read_bytes() == p.read_bytes()
                              for p in sorted((out / "inputs").iterdir()))
        goldens = build_goldens(cl, clg, out / "inputs")
        diff = [n for n, g in goldens.items()
                if not (out / n).exists() or json.loads((out / n).read_text(encoding="utf-8")) != g]
        if not same_inputs:
            diff.insert(0, "inputs/")
        llm_now = {k: v for k, v in llm_goldens(a.cartloader, cl, clg).items() if k != "meta"}
        llm_file = (json.loads(LLM_GOLDEN.read_text(encoding="utf-8")) if LLM_GOLDEN.exists() else {})
        if llm_now != {k: v for k, v in llm_file.items() if k != "meta"}:
            diff.append("llm/requests.golden.json")
        print("goldens match cartloader" if not diff else "differ from cartloader: " + ", ".join(diff))
        return 1 if diff else 0
    write_inputs(cl, out / "inputs")
    goldens = build_goldens(cl, clg, out / "inputs")
    for name, g in goldens.items():
        (out / name).write_text(dump(g), encoding="utf-8")
    (out / "meta.json").write_text(dump(meta(a.cartloader, cl, clg)), encoding="utf-8")
    LLM_GOLDEN.parent.mkdir(parents=True, exist_ok=True)
    LLM_GOLDEN.write_text(dump(llm_goldens(a.cartloader, cl, clg)), encoding="utf-8")
    print(f"wrote {len(goldens) + 1} goldens and the inputs to {out}, and {LLM_GOLDEN.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
