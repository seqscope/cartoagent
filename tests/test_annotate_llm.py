"""API mode of factor annotation (cartoagent.annotate.llm, `annotate call | run | candidates`) against cartloader.

Offline: a fake `anthropic` module (fake_anthropic below) records the keyword arguments of every
messages.stream / beta.messages.stream call and answers from the request text. tests/fixtures/annotate/llm/
requests.golden.json holds what cartloader's own call_claude, complete_json (candidates), run_request and
find_cached did under the same fake, on the synthetic inputs of tests/fixtures/annotate/goldens/ (written by
cl_llm_goldens below; scripts/refresh-annotate-goldens.py can call it). The tests check:

  - request parity: the stream kwargs equal cartloader's for opus/high/fallbacks, sonnet/low/no fallbacks, haiku
    (no thinking) and the candidate request;
  - on-disk parity: <out>.llm/ file names (cartloader's key) and contents, for an end_turn answer and for a
    max_tokens answer split in halves (with its .split marker);
  - refusal exits 5 with stop_details; reuse makes zero calls; --report-only works on the recorded responses
    without the SDK or a key; a missing key or SDK exits 4;
  - candidates: cache paths and effort-ordered reuse equal cartloader's find_cached;
  - an optional live test (marker llm: ANTHROPIC_API_KEY and CARTOAGENT_LLM_TESTS=1) with claude-sonnet-5-5 at
    effort low on the 8-factor synthetic model.

test_live_parity_with_cartloader rebuilds the golden from a local cartloader checkout when CARTOAGENT_CARTLOADER is
set (read only).
"""

import copy
import importlib.util
import json
import os
import sys
import tempfile
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

from cartoagent import tools
from cartoagent.annotate import evidence as E, llm, scheme as S
from cartoagent.commands._annotate import call as C, candidates as CA

REPO = Path(__file__).resolve().parents[1]
GOLDENS = REPO / "tests" / "fixtures" / "annotate" / "goldens"
INPUTS = GOLDENS / "inputs"
LLM_GOLDEN = REPO / "tests" / "fixtures" / "annotate" / "llm" / "requests.golden.json"
FAKE_VERSION = "0.80.0"
SPLIT_ABOVE = 4                     # the fake answers max_tokens to requests with more factors than this


# ---------------------------------------------------------------- the fake anthropic module

def factor_lines(user):
    """{factor id: factor-line dict} of the 'Factors to annotate' lines of a joint.v2 prompt."""
    out = {}
    for line in user.splitlines():
        if line.startswith('{"id": '):
            d = json.loads(line)
            out[str(d["id"])] = d
    return out


def answer_for(user, summary="Synthetic summary."):
    """A schema-valid answer naming every requested factor, key genes from its own marker genes."""
    anns = [{"factor": f, "label": f"Type {f}", "alias": f"Type{f}", "kind": "cell_type", "compartment": "immune",
             "confidence": "high", "key_genes": d["marker_genes"][:3], "alternatives": [],
             "rationale": "markers " + ",".join(d["marker_genes"][:3]), "in_candidate_set": False}
            for f, d in factor_lines(user).items()]
    return {"dataset_summary": summary, "annotations": anns}


CANDIDATE_ANSWER = {"candidates": [
    {"label": "Principal Cell", "alias": "PC", "kind": "cell_type", "description": "collecting duct",
     "canonical_markers": ["AQP2", "AQP3"]},
    {"label": "G2M program", "alias": "G2M", "kind": "program", "description": "cycling",
     "canonical_markers": ["MKI67", "TOP2A"]}]}


def message(data=None, stop_reason="end_turn", model="claude-opus-5-5", usage=(1000, 200), stop_details=None):
    content = [SimpleNamespace(type="thinking", thinking="")]
    if data is not None:
        content.append(SimpleNamespace(type="text", text=json.dumps(data)))
    return SimpleNamespace(stop_reason=stop_reason, stop_details=stop_details, model=model, content=content,
                           usage=SimpleNamespace(input_tokens=usage[0], output_tokens=usage[1]))


def answer_handler(method, kw):
    """Always answer (end_turn): candidates for the candidate schema, else every requested factor."""
    user = kw["messages"][0]["content"]
    if "candidates" in kw["output_config"]["format"]["schema"].get("properties", {}):
        return message(CANDIDATE_ANSWER, model=kw["model"])
    return message(answer_for(user), model=kw["model"], usage=(len(user), 40 * len(factor_lines(user))))


def default_handler(method, kw):
    """Answer a request: candidates for the candidate schema, max_tokens above SPLIT_ABOVE factors, else end_turn."""
    user = kw["messages"][0]["content"]
    schema = kw["output_config"]["format"]["schema"]
    if "candidates" in schema.get("properties", {}):
        return message(CANDIDATE_ANSWER, model=kw["model"])
    if len(factor_lines(user)) > SPLIT_ABOVE:
        return message(None, stop_reason="max_tokens", model=kw["model"])
    return message(answer_for(user), model=kw["model"], usage=(len(user), 40 * len(factor_lines(user))))


def fake_anthropic(calls, handler=default_handler, version=FAKE_VERSION):
    """A stand-in for the anthropic SDK: Anthropic().messages.stream / .beta.messages.stream record their kwargs
    in `calls` and return a context manager whose get_final_message() is handler(method, kwargs)."""
    mod = types.ModuleType("anthropic")
    mod.__version__ = version

    class APIError(Exception):
        pass

    class APIStatusError(APIError):
        pass

    for name in ("AuthenticationError", "PermissionDeniedError", "NotFoundError", "BadRequestError",
                 "RateLimitError"):
        setattr(mod, name, type(name, (APIStatusError,), {}))
    mod.APIError, mod.APIStatusError = APIError, APIStatusError

    class Stream:
        def __init__(self, msg):
            self.msg = msg

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def __iter__(self):
            return iter([SimpleNamespace(type="message_start"), SimpleNamespace(type="message_stop")])

        def get_final_message(self):
            return self.msg

    class Messages:
        def __init__(self, method):
            self.method = method

        def stream(self, **kw):
            calls.append({"method": self.method, "kwargs": copy.deepcopy(kw)})
            return Stream(handler(self.method, kw))

    class Anthropic:
        def __init__(self, **kw):
            self.messages = Messages("messages.stream")
            self.beta = SimpleNamespace(messages=Messages("beta.messages.stream"))

    mod.Anthropic = Anthropic
    return mod


# ---------------------------------------------------------------- golden from cartloader (cl = annotate script)

REQUEST_CASES = [
    {"case": "opus_high_fallbacks", "model": "claude-opus-5-5", "effort": "high", "max_tokens": 128000,
     "fallbacks": True},
    {"case": "sonnet_low_no_fallbacks", "model": "claude-sonnet-5-5", "effort": "low", "max_tokens": 128000,
     "fallbacks": False},
    {"case": "haiku_medium", "model": "claude-haiku-5-5", "effort": "medium", "max_tokens": 64000,
     "fallbacks": True},
]
CANDIDATE_CASES = [
    {"case": "candidates_opus_low", "model": "claude-opus-5-5", "effort": "low", "max_tokens": 64000,
     "fallbacks": True, "request": 0},
    {"case": "candidates_sonnet_no_fallbacks", "model": "claude-sonnet-5-5", "effort": "medium",
     "max_tokens": 64000, "fallbacks": False, "request": 1},
]
RUN_CASES = [
    {"case": "end_turn", "scenario": "batched_single", "request": 0, "model": "claude-opus-5-5", "effort": "high",
     "max_tokens": 128000, "fallbacks": True},
    {"case": "split", "scenario": "single", "request": 0, "model": "claude-sonnet-5-5", "effort": "low",
     "max_tokens": 128000, "fallbacks": True},
]
FIND_CASES = [   # (efforts present in the cache, effort asked for)
    (["high"], "low"), (["high"], "max"), (["low", "high"], "medium"), (["low", "high"], "low"),
    (["agent"], "agent"), (["xhigh"], "agent")]
FIND_KEY = ("Human", "Kidney (IgA nephropathy)", "either")


def _scenario_request(golden_file, index):
    g = json.loads((GOLDENS / golden_file).read_text(encoding="utf-8"))
    r = g["requests"][index]
    return r["system"], r["user"], r["schema"], r["ids"]


def _candidate_request(index):
    g = json.loads((GOLDENS / "candidates.prompt.json").read_text(encoding="utf-8"))
    system, user = g["requests"][index]["request"]
    return system, user


def _with_fake(calls, fn, handler=default_handler):
    old = sys.modules.get("anthropic")
    sys.modules["anthropic"] = fake_anthropic(calls, handler)
    try:
        return fn()
    finally:
        if old is None:
            sys.modules.pop("anthropic", None)
        else:
            sys.modules["anthropic"] = old


def _dir_texts(folder):
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(Path(folder).iterdir())}


def _compact(calls):
    return [{"method": c["method"], "model": c["kwargs"]["model"],
             "n_factors": len(factor_lines(c["kwargs"]["messages"][0]["content"]))} for c in calls]


def cl_llm_goldens(cl, clg, refresh):
    """What cartloader's Claude path does under fake_anthropic, on the golden inputs: the stream kwargs of
    call_claude and of the candidate complete_json, run_request's .llm/ files and result, find_cached's choices.
    `refresh` is scripts/refresh-annotate-goldens.py (scenario_inputs, SCENARIOS)."""
    out = {"requests": [], "run_request": [], "find_cached": []}
    system, user, schema, _ = _scenario_request("single.request.json", 0)
    for case in REQUEST_CASES:
        calls = []
        _with_fake(calls, lambda c=case: cl.call_claude(system, user, schema, c["model"], c["effort"],
                                                         c["max_tokens"], c["fallbacks"]), answer_handler)
        out["requests"].append(dict(case, source={"file": "single.request.json", "request": 0}, call=calls[0]))
    for case in CANDIDATE_CASES:
        calls = []
        csys, cuser = _candidate_request(case["request"])
        args = SimpleNamespace(api_type="claude", model_name=case["model"], effort=case["effort"],
                               max_output_tokens=case["max_tokens"], no_fallbacks=not case["fallbacks"])
        _with_fake(calls, lambda a=args: clg.complete_json(a, csys, cuser, clg.CANDIDATES_SCHEMA))
        out["requests"].append(dict(case, source={"file": "candidates.prompt.json", "request": case["request"]},
                                    call=calls[0]))
    for case in RUN_CASES:
        sc = refresh.SCENARIOS[case["scenario"]]
        s = refresh.scenario_inputs(INPUTS, sc)
        args = SimpleNamespace(model=s.model, de=s.de, primary_rank=s.primary, secondary_rank=s.secondary,
                               top_n=s.top_n, no_specificity=s.no_specificity, no_sample_markers=s.no_sample_markers,
                               tissue=s.tissue)
        b = cl.build_profiles(args, s.samples)
        usable = [p for p in b.profiles if len(p["marker_genes"]) >= s.min_markers]
        ctx = cl.prompt_context(usable, s.samples, b.tissues, [], s.organism, s.mode, s.closed)
        req = [cl.build_request(ctx, x, f"batch{i:02d}")
               for i, x in enumerate(cl.make_batches(usable, s.batch), 1)][case["request"]]
        rargs = SimpleNamespace(api_type="claude", model_name=case["model"], effort=case["effort"],
                                max_output_tokens=case["max_tokens"], no_fallbacks=not case["fallbacks"],
                                no_reuse=False)
        calls = []
        with tempfile.TemporaryDirectory() as tmp:
            res = _with_fake(calls, lambda: cl.run_request(rargs, tmp, ctx, req))
            files = _dir_texts(tmp)
        out["run_request"].append(dict(case, files=files, result=res, calls=_compact(calls)))
    for present, asked in FIND_CASES:
        with tempfile.TemporaryDirectory() as tmp:
            key = clg.cache_key(*FIND_KEY)
            for e in present:
                p = Path(clg.cache_path(tmp, key, "claude-opus-5-5", e))
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("{}")
            found = clg.find_cached(tmp, key, "claude-opus-5-5", asked)
            out["find_cached"].append({"present": present, "asked": asked,
                                       "found": None if found is None else os.path.relpath(found, tmp)})
    return json.loads(json.dumps(out))


def golden():
    return json.loads(LLM_GOLDEN.read_text(encoding="utf-8"))


def _refresh_script():
    spec = importlib.util.spec_from_file_location("refresh_annotate_goldens",
                                                  REPO / "scripts" / "refresh-annotate-goldens.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ---------------------------------------------------------------- fixtures

@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOAGENT_CACHE", str(tmp_path / "cache"))
    for v in ("CARTOAGENT_RUNBOOK", "CARTOAGENT_OFFLINE", "CARTOAGENT_INDEX_URL", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-placeholder")      # never sent anywhere: the SDK is faked
    tools.configure()
    return tmp_path


@pytest.fixture
def fake(monkeypatch):
    """Install the fake SDK; returns its call list (and .handler to change the answers)."""
    calls = []
    state = SimpleNamespace(handler=default_handler)
    monkeypatch.setitem(sys.modules, "anthropic", fake_anthropic(calls, lambda m, kw: state.handler(m, kw)))
    calls_obj = SimpleNamespace(calls=calls, state=state)
    return calls_obj


def _matrix_evidence(tmp_path, scenario="single", batch=None, extensions=False):
    """An evidence JSON for a golden scenario (single sample), as `annotate evidence --no-extensions` writes it."""
    R = _refresh_script()
    sc = R.SCENARIOS[scenario]
    s = R.scenario_inputs(INPUTS, sc)
    b = S.build_profiles(S.read_gene_by_factor(s.model), S.read_de(s.de) if s.de else None, tissue=s.tissue,
                         top_n=s.top_n, primary=s.primary, secondary=s.secondary,
                         no_specificity=s.no_specificity)
    usable = [p for p in b.profiles if len(p["marker_genes"]) >= s.min_markers]
    ctx = S.prompt_context(usable, [], b.tissues, [], s.organism, s.mode, s.closed)
    out = tmp_path / "res" / "x"
    out.parent.mkdir(parents=True, exist_ok=True)
    batches = S.make_batches(usable, s.batch if batch is None else batch)
    reqs = []
    for i, x in enumerate(batches, 1):
        name = f"batch{i:02d}"
        stem = str(out) if len(batches) == 1 else f"{out}.{name}"
        req = S.build_request(ctx, x, name)
        Path(f"{stem}.prompt.md").write_text(S.prompt_text(req[1], req[2]), encoding="utf-8")
        reqs.append({"name": name, "factors": req[4], "prompt": f"{stem}.prompt.md",
                     "annotations": f"{stem}.annotations.json"})
    evi = {"schema_version": E.SCHEMA_VERSION, "dataset": "ds", "dataset_id": "ds", "catalog": None, "sample": "s1",
           "samples": [], "layer": "t1-f8", "layer_kind": "decode", "model": "t1-f8", "model_id": "t1-f8",
           "family": "lda", "layer_description": "programs", "n_labels": len(b.profiles), "organism": s.organism,
           "tissues": b.tissues, "tissue_summary": ctx["tissue_summary"], "mode": s.mode, "mode_source": "test",
           "closed": False, "candidate_files": [], "candidates": [], "schema": ctx["schema"],
           "sources": {"model": s.model, "de": s.de, "evidence_source": None, "samples": {}},
           "params": {"min_markers": s.min_markers, "batch_size": s.batch, "extensions": extensions},
           "panel_genes": sorted(map(str, b.genes)), "profiles": b.profiles, "usable": [p["factor"] for p in usable],
           "ext": {}, "colors": {}, "batches": reqs, "prompt_source": dict(S.PROMPT_SOURCE)}
    Path(f"{out}.evidence.json").write_text(json.dumps(evi, default=str), encoding="utf-8")
    return out, ctx, {p["factor"]: p for p in usable}


# ---------------------------------------------------------------- request parity

def test_request_kwargs_match_cartloader(fake):
    """stream_request (and call_claude through the fake SDK) send cartloader's kwargs exactly."""
    fake.state.handler = answer_handler
    for g in golden()["requests"]:
        if g["source"]["file"] == "single.request.json":
            system, user, schema, _ = _scenario_request(g["source"]["file"], g["source"]["request"])
            thinking = True
        else:
            system, user = _candidate_request(g["source"]["request"])
            schema, thinking = S.CANDIDATES_SCHEMA, False
        method, kwargs = llm.stream_request(system, user, schema, g["model"], g["effort"], g["max_tokens"],
                                            g["fallbacks"], thinking)
        assert json.loads(json.dumps({"method": method, "kwargs": kwargs})) == g["call"], g["case"]
        fake.calls.clear()
        data, model, usage = llm.call_claude(system, user, schema, g["model"], g["effort"], g["max_tokens"],
                                             g["fallbacks"], thinking)
        assert json.loads(json.dumps(fake.calls[0])) == g["call"], g["case"]
        assert model == g["model"] and set(usage) == {"input_tokens", "output_tokens"}
    by_case = {g["case"]: g["call"] for g in golden()["requests"]}
    opus = by_case["opus_high_fallbacks"]
    assert opus["method"] == "beta.messages.stream" and opus["kwargs"]["betas"] == [llm.ANTHROPIC_FALLBACK_BETA]
    assert opus["kwargs"]["extra_body"] == {"fallbacks": "default"} and opus["kwargs"]["thinking"] == {"type": "adaptive"}
    assert opus["kwargs"]["output_config"]["effort"] == "high" and opus["kwargs"]["max_tokens"] == 128000
    assert by_case["sonnet_low_no_fallbacks"]["method"] == "messages.stream"
    assert "thinking" not in by_case["haiku_medium"]["kwargs"]
    assert "thinking" not in by_case["candidates_opus_low"]["kwargs"]
    for call in by_case.values():
        assert not {"temperature", "budget_tokens", "top_p", "top_k"} & set(call["kwargs"])
        assert call["kwargs"]["output_config"]["effort"] in llm.EFFORTS


def test_effort_is_checked():
    with pytest.raises(llm.UserFixableError):
        llm.stream_request("s", "u", {}, "claude-opus-5-5", "extreme", 10, True)


def test_refusal_exits_5_with_stop_details(fake):
    details = {"type": "refusal", "category": "bio", "explanation": "declined"}
    fake.state.handler = lambda m, kw: message(None, stop_reason="refusal", model=kw["model"], stop_details=details)
    with pytest.raises(llm.ToolFailure) as e:
        llm.call_claude("s", "u", {}, "claude-opus-5-5", "high", 1000, True)
    assert e.value.exit_code == 5 and e.value.result["stop_details"] == details
    assert "declined" in str(e.value)


def test_sdk_errors_get_exit_codes(fake):
    mod = sys.modules["anthropic"]

    def boom(m, kw):
        raise mod.AuthenticationError("bad key")
    fake.state.handler = boom
    with pytest.raises(llm.UserFixableError, match="credentials"):
        llm.call_claude("s", "u", {}, "claude-opus-5-5", "high", 1000, True)

    def down(m, kw):
        raise mod.RateLimitError("slow down")
    fake.state.handler = down
    with pytest.raises(llm.ToolFailure):
        llm.call_claude("s", "u", {}, "claude-opus-5-5", "high", 1000, True)


# ---------------------------------------------------------------- run_request: on-disk parity, split, reuse

def _opts(g, no_reuse=False):
    return SimpleNamespace(model_name=g["model"], effort=g["effort"], max_output_tokens=g["max_tokens"],
                           no_fallbacks=not g["fallbacks"], no_reuse=no_reuse, prompt_version=S.PROMPT_VERSION)


def _scheme_ctx(scenario):
    R = _refresh_script()
    s = R.scenario_inputs(INPUTS, R.SCENARIOS[scenario])
    b = S.build_profiles(S.read_gene_by_factor(s.model), S.read_de(s.de) if s.de else None, tissue=s.tissue,
                         top_n=s.top_n, primary=s.primary, secondary=s.secondary, no_specificity=s.no_specificity)
    usable = [p for p in b.profiles if len(p["marker_genes"]) >= s.min_markers]
    ctx = S.prompt_context(usable, [], b.tissues, [], s.organism, s.mode, s.closed)
    reqs = [S.build_request(ctx, x, f"batch{i:02d}") for i, x in enumerate(S.make_batches(usable, s.batch), 1)]
    by_id = {p["factor"]: p for p in usable}
    return reqs, lambda ids, name: S.build_request(ctx, [by_id[i] for i in ids], name)


@pytest.mark.parametrize("case", [c["case"] for c in RUN_CASES])
def test_run_request_files_match_cartloader(fake, tmp_path, case):
    g = next(x for x in golden()["run_request"] if x["case"] == case)
    reqs, build = _scheme_ctx(g["scenario"])
    llm_dir = tmp_path / "x.llm"
    llm_dir.mkdir()
    res = llm.run_request(_opts(g), str(llm_dir), build, reqs[g["request"]])
    assert _dir_texts(llm_dir) == g["files"]
    assert json.loads(json.dumps(res)) == g["result"]
    assert _compact(fake.calls) == g["calls"]
    if case == "split":
        assert any(n.endswith(".split") for n in g["files"]) and [c["n_factors"] for c in g["calls"]] == [7, 3, 4]
        assert [c["name"] for c in res["calls"]] == ["batch01a", "batch01b"]
    # reuse: the same request again makes zero calls and gives the same annotations
    fake.calls.clear()
    again = llm.run_request(_opts(g), str(llm_dir), build, reqs[g["request"]])
    assert fake.calls == [] and again["annotations"] == res["annotations"]
    assert all(c["reused"] for c in again["calls"])
    # --no-reuse sends again
    llm.run_request(_opts(g, no_reuse=True), str(llm_dir), build, reqs[g["request"]])
    assert fake.calls


def test_response_key_parity():
    """cartloader's key: sha256 of json.dumps([api_type, model, effort, system, user, schema]), 16 hex digits."""
    g = next(x for x in golden()["run_request"] if x["case"] == "end_turn")
    reqs, _ = _scheme_ctx(g["scenario"])
    name, system, user, schema, _ = reqs[g["request"]]
    key = llm.response_key(g["model"], g["effort"], system, user, schema)
    assert f"{name}.{key}.json" in g["files"] and len(key) == 16
    assert llm.response_key(g["model"], "low", system, user, schema) != key


def test_one_factor_overflow_exits_4(fake, tmp_path):
    fake.state.handler = lambda m, kw: message(None, stop_reason="max_tokens", model=kw["model"])
    reqs, build = _scheme_ctx("single")
    req = build(["0"], "batch01")
    with pytest.raises(llm.UserFixableError, match="max-output-tokens"):
        llm.run_request(_opts(golden()["run_request"][0]), str(tmp_path), build, req)


# ---------------------------------------------------------------- annotate call

def test_call_writes_agent_mode_files(env, fake, run_json):
    out, ctx, by_id = _matrix_evidence(env, "single")
    code, js = run_json("annotate", "call", f"{out}.evidence.json", "--model-name", "claude-sonnet-5-5",
                        "--effort", "low")
    assert code == 0, js
    r = js["result"]
    g = next(x for x in golden()["run_request"] if x["case"] == "split")       # same request, model and effort
    assert _dir_texts(f"{out}.llm") == g["files"]
    assert r["annotations"] == [f"{out}.annotations.json"] and r["annotator"] == "claude-sonnet-5-5"
    assert r["prompt_source"] == C.PROMPT_SOURCE_EXACT and not r["extended"]
    ann = json.loads(Path(f"{out}.annotations.json").read_text())
    assert sorted(a["factor"] for a in ann["annotations"]) == sorted(by_id)
    assert ann["dataset_summary"] == "Synthetic summary.\n\nSynthetic summary."
    prov = json.loads(Path(f"{out}.call.provenance.json").read_text())
    assert prov["notes"]["usage"]["n_calls"] == 2 and prov["notes"]["usage"]["output_tokens"] == 40 * 7
    assert set(prov["notes"]["responses_sha256"]) == set(g["files"])
    # a split marker left by another run (other model or effort) is not listed as used
    (Path(f"{out}.llm") / "batch01.0123456789abcdef.split").write_text("other run\n")
    code, js_again = run_json("annotate", "call", f"{out}.evidence.json", "--model-name", "claude-sonnet-5-5",
                              "--effort", "low")
    assert code == 0 and set(js_again["result"]["responses_sha256"]) == set(g["files"])
    fake.calls.clear()
    assert prov["notes"]["annotator"] == "claude-sonnet-5-5" and prov["params"]["fallbacks"] is True
    assert "test-placeholder" not in json.dumps(prov) + json.dumps(js)          # the key is never recorded
    assert "--annotator claude-sonnet-5-5" in r["next"]
    # the answer passes `annotate apply`
    code, js2 = run_json("annotate", "apply", f"{out}.annotations.json", "--annotator", r["annotator"])
    assert code == 0, js2
    assert js2["result"]["status"] == {"assigned": 7, "unfitted": 1}
    # a second call reuses every saved response: zero API calls
    fake.calls.clear()
    code, js = run_json("annotate", "call", f"{out}.evidence.json", "--model-name", "claude-sonnet-5-5",
                        "--effort", "low")
    assert code == 0 and fake.calls == [] and js["result"]["usage"]["n_reused"] == 2


def test_call_batches_and_threads(env, fake, run_json):
    out, _, _ = _matrix_evidence(env, "single", batch=3)
    code, js = run_json("annotate", "call", str(out), "--threads", "3")
    assert code == 0, js
    files = js["result"]["annotations"]
    assert files == [f"{out}.batch0{i}.annotations.json" for i in (1, 2, 3)]
    assert len(fake.calls) == 3 and all(c["method"] == "beta.messages.stream" for c in fake.calls)
    code, js2 = run_json("annotate", "apply", *files)
    assert code == 0, js2


def test_report_only_on_recorded_responses(env, run_json, monkeypatch):
    """--report-only rebuilds the annotations files from recorded responses: no SDK, no key, no call."""
    out, _, by_id = _matrix_evidence(env, "single")
    g = next(x for x in golden()["run_request"] if x["case"] == "split")
    llm_dir = Path(f"{out}.llm")
    llm_dir.mkdir()
    for name, text in g["files"].items():
        (llm_dir / name).write_text(text, encoding="utf-8")
    monkeypatch.setitem(sys.modules, "anthropic", None)          # import anthropic fails
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    code, js = run_json("annotate", "call", f"{out}.evidence.json", "--report-only")
    assert code == 0, js
    ann = json.loads(Path(f"{out}.annotations.json").read_text())
    assert sorted(a["factor"] for a in ann["annotations"]) == sorted(by_id)
    assert js["result"]["annotator"] == g["model"] and js["result"]["usage"]["n_calls"] == 0
    assert js["result"]["effort"] == g["effort"] != "high"       # the saved responses' effort, not the CLI default
    prov = json.loads(Path(f"{out}.call.provenance.json").read_text())
    assert prov["params"]["effort"] == g["effort"] and prov["notes"]["efforts"] == [g["effort"]]
    raw, summaries, calls, models, efforts = llm.load_saved_responses(str(llm_dir), set(by_id))
    assert set(raw) == set(by_id) and models == [g["model"]] and efforts == [g["effort"]]
    assert sorted(c["name"] for c in calls) == ["batch01a", "batch01b"]
    # nothing saved yet: exit 4
    out2, _, _ = _matrix_evidence(env / "other", "single")
    code, js = run_json("annotate", "call", str(out2), "--report-only")
    assert code == 4 and "does not exist" in js["message"]


def test_missing_key_or_sdk_exits_4(env, run_json, monkeypatch):
    out, _, _ = _matrix_evidence(env, "single")
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    code, js = run_json("annotate", "call", str(out))
    assert code == 4 and "export ANTHROPIC_API_KEY=..." in js["message"]
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "test-placeholder")
    monkeypatch.setitem(sys.modules, "anthropic", None)
    code, js = run_json("annotate", "call", str(out))
    assert code == 4 and "pip install -e '.[llm]'" in js["message"]
    monkeypatch.setitem(sys.modules, "anthropic", fake_anthropic([], version="0.60.1"))
    code, js = run_json("annotate", "call", str(out))
    assert code == 4 and "too old" in js["message"]
    assert not Path(f"{out}.llm").exists()


def test_call_refusal_exits_5(env, fake, run_json):
    out, _, _ = _matrix_evidence(env, "single", batch=0)
    fake.state.handler = lambda m, kw: message(None, stop_reason="refusal", model=kw["model"],
                                               stop_details={"type": "refusal", "category": "cyber",
                                                             "explanation": None})
    code, js = run_json("annotate", "call", str(out), "--effort", "medium")
    assert code == 5 and js["result"]["stop_details"]["category"] == "cyber"
    assert not Path(f"{out}.annotations.json").exists()


def test_dry_run_sends_nothing(env, fake, run_json, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    out, _, _ = _matrix_evidence(env, "single")
    code, js = run_json("--dry-run", "annotate", "call", str(out))
    assert code == 0 and js["result"]["dry_run"] and fake.calls == []
    assert not Path(f"{out}.llm").exists() and not Path(f"{out}.annotations.json").exists()


# ---------------------------------------------------------------- toy Catalog: extensions and `annotate run`

@pytest.fixture
def single(env):
    from helpers.catalogs import make_single, model_genes, write_model_tables
    folder = make_single(env / "data" / "single")
    write_model_tables(folder, "t12-f6", K=6, genes=model_genes(48), seed=1)
    return folder


def test_extensions_refused_unless_allowed(single, fake, run_json):
    out = single.parent / "res" / "ext"
    code, js = run_json("annotate", "evidence", str(single), "-l", "t12-f6", "--organism", "human", "--tissue",
                        "kidney", "--context-region", "none", "-o", str(out))
    assert code == 0, js
    code, js = run_json("annotate", "call", f"{out}.evidence.json")
    assert code == 4 and "--no-extensions" in js["message"] and "--allow-extensions" in js["message"]
    assert fake.calls == []
    code, js = run_json("annotate", "call", f"{out}.evidence.json", "--allow-extensions")
    assert code == 0, js
    assert js["result"]["prompt_source"] == "cartloader joint.v2 + cartoagent additions (not cartloader-exact)"
    user = fake.calls[0]["kwargs"]["messages"][0]["content"]
    prompt = Path(f"{out}.prompt.md").read_text()
    assert S.EXT_HEADING in user and S.EXT_RULES_HEADING in user and "14. Use only genes shown" in user
    assert C.OUTPUT_INSTRUCTION not in user and "annotate apply" not in user and "```json" not in user
    _, puser = C.split_prompt(prompt)
    assert puser.startswith(user)          # the agent prompt is the API prompt plus the output instruction
    saved = json.loads(next(Path(f"{out}.llm").glob("batch01*.json")).read_text())   # 6 factors: split in two
    assert saved["prompt_version"] == "joint.v2+cartoagent"
    # an edited prompt file is refused
    Path(f"{out}.prompt.md").write_text(prompt.replace("Organism: human", "Organism: mouse"))
    code, js = run_json("annotate", "call", f"{out}.evidence.json", "--allow-extensions")
    assert code == 4 and "does not match" in js["message"]


def test_run_api_end_to_end(single, fake, run_json):
    out = single.parent / "res" / "run"
    args = ["annotate", "run", str(single), "-l", "t12-f6", "--organism", "human", "--tissue", "kidney",
            "-o", str(out)]
    code, js = run_json(*args)
    assert code == 4 and "--api" in js["message"] and fake.calls == []
    code, js = run_json(*args, "--api", "--model-name", "claude-sonnet-5-5", "--effort", "low")
    assert code == 0, js
    r = js["result"]
    assert r["annotator"] == "claude-sonnet-5-5" and r["prompt_source"] == C.PROMPT_SOURCE_EXACT
    # the request is cartloader's: exactly the --no-extensions prompt file
    kw = fake.calls[0]["kwargs"]
    assert S.prompt_text(kw["system"], kw["messages"][0]["content"]) == Path(f"{out}.prompt.md").read_text()
    assert S.EXT_HEADING not in Path(f"{out}.prompt.md").read_text()
    for suf in ("annotations.json", "annotations.tsv", "alias.tsv", "review.tsv", "annotations.html",
                "call.provenance.json", "annotations.provenance.json"):
        assert Path(f"{out}.{suf}").exists(), suf
    prov = json.loads(Path(f"{out}.annotations.provenance.json").read_text())
    assert prov["params"]["annotator"] == "claude-sonnet-5-5"
    assert "claude-sonnet-5-5" in Path(f"{out}.annotations.html").read_text()


def test_run_dry_run(single, fake, run_json, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    out = single.parent / "res" / "dry"
    code, js = run_json("--dry-run", "annotate", "run", str(single), "-l", "t12-f6", "--organism", "human",
                        "--tissue", "kidney", "--api", "-o", str(out))
    assert code == 0, js
    assert js["result"]["dry_run"] and fake.calls == [] and not Path(f"{out}.evidence.json").exists()


# ---------------------------------------------------------------- candidates

def test_find_cached_matches_cartloader(tmp_path):
    for g in golden()["find_cached"]:
        root = tmp_path / f"{'-'.join(g['present'])}-{g['asked']}"
        key = S.cache_key(*FIND_KEY)
        for e in g["present"]:
            p = Path(S.cache_path(str(root), key, "claude-opus-5-5", e))
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("{}")
        found = CA.find_cached(str(root), key, "claude-opus-5-5", g["asked"])
        assert (None if found is None else os.path.relpath(found, root)) == g["found"], g


def test_candidates_agent_mode_and_ingest(env, run_json):
    code, js = run_json("annotate", "candidates", "--organism", "human", "--tissue", "Kidney  (IgA nephropathy)")
    assert code == 0, js
    row = js["result"]["lists"][0]
    key = S.cache_key("human", "Kidney  (IgA nephropathy)", "either")
    cache = Path(S.cache_path(str(env / "cache" / "annotate" / "candidates"), key, "agent", "agent"))
    assert row["status"] == "prompt" and row["prompt"] == str(cache)[:-5] + ".prompt.md"
    assert cache.parts[-6:] == ("agent", "agent", "candidates", "human", "either",
                                "kidney-iga-nephropathy__candidates.v1.json")
    prompt = Path(row["prompt"]).read_text()
    system, user = S.candidate_request("human", "Kidney  (IgA nephropathy)", "either")
    assert prompt.startswith(S.prompt_text(system, user).rstrip("\n")) and "--ingest" in prompt
    assert json.loads(Path(str(cache)[:-5] + ".schema.json").read_text()) == S.CANDIDATES_SCHEMA
    raw = env / "raw.json"
    raw.write_text(json.dumps(CANDIDATE_ANSWER))
    code, js = run_json("annotate", "candidates", "--organism", "human", "--tissue", "Kidney  (IgA nephropathy)",
                        "--ingest", str(raw), "--author", "Reviewer A")
    assert code == 0, js
    got = json.loads(cache.read_text())
    assert [c["label"] for c in got["candidates"]] == ["PrincipalCell", "G2MProgram"]
    assert got["generated_by"]["author"] == "Reviewer A" and got["generated_by"]["model"] == "agent"
    assert got["key"] == key
    # cached now: no new prompt; evidence --candidates auto finds it
    code, js = run_json("annotate", "candidates", "--organism", "human", "--tissue", "Kidney  (IgA nephropathy)")
    assert js["result"]["lists"][0]["status"] == "cached"
    assert E.find_cached_candidates("human", "Kidney  (IgA nephropathy)", "either") == cache
    # a bad answer exits 4
    raw.write_text(json.dumps({"candidates": [{"label": "x"}]}))
    code, js = run_json("annotate", "candidates", "--organism", "human", "--tissue", "Kidney", "--ingest", str(raw))
    assert code == 4 and "schema" in js["message"]


def test_candidates_api_cache_and_effort_reuse(env, fake, run_json):
    base = ["annotate", "candidates", "--organism", "mouse", "--tissue", "skin wound", "--tissue", "lung",
            "--mode", "cell_type", "--api"]
    code, js = run_json(*base, "--effort", "high")
    assert code == 0, js
    assert len(fake.calls) == 2 and {r["status"] for r in js["result"]["lists"]} == {"generated"}
    kw = fake.calls[0]["kwargs"]
    assert "thinking" not in kw and kw["max_tokens"] == 64000 and kw["output_config"]["effort"] == "high"
    assert kw["output_config"]["format"]["schema"] == S.CANDIDATES_SCHEMA
    root = env / "cache" / "annotate" / "candidates"
    p = Path(S.cache_path(str(root), S.cache_key("mouse", "skin wound", "cell_type"), "claude-opus-5-5", "high"))
    got = json.loads(p.read_text())
    assert all(c["kind"] == "cell_type" for c in got["candidates"])
    assert got["generated_by"]["model"] == "claude-opus-5-5" and got["generated_by"]["usage"]["input_tokens"]
    # same or lower effort asked: reused (zero calls); higher effort: generated
    fake.calls.clear()
    code, js = run_json(*base, "--effort", "low", "--out", str(env / "union.json"))
    assert code == 0 and fake.calls == [] and {r["status"] for r in js["result"]["lists"]} == {"cached"}
    assert json.loads((env / "union.json").read_text())["candidates"][0]["tissues"] == ["skin wound", "lung"]
    code, js = run_json(*base, "--effort", "max")
    assert code == 0 and len(fake.calls) == 2
    # --ingest does not go with --api
    code, js = run_json(*base, "--ingest", str(env / "union.json"))
    assert code == 4


def test_candidates_dry_run_sends_nothing(env, fake, run_json, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    root = env / "cache" / "annotate" / "candidates"
    code, js = run_json("--dry-run", "annotate", "candidates", "--organism", "human", "--tissue", "kidney", "--api",
                        "--out", str(env / "union.json"))
    assert code == 0, js
    r = js["result"]
    assert r["dry_run"] and fake.calls == [] and not root.exists() and not (env / "union.json").exists()
    row = r["lists"][0]
    assert row["status"] == "would request" and row["model"] == "claude-opus-5-5" and row["effort"] == "low"
    # agent mode: no prompt or schema file
    code, js = run_json("--dry-run", "annotate", "candidates", "--organism", "human", "--tissue", "kidney")
    assert code == 0 and js["result"]["lists"][0]["status"] == "would write prompt" and not root.exists()
    # --ingest: checked, not cached
    raw = env / "raw.json"
    raw.write_text(json.dumps(CANDIDATE_ANSWER))
    code, js = run_json("--dry-run", "annotate", "candidates", "--organism", "human", "--tissue", "kidney",
                        "--ingest", str(raw))
    assert code == 0 and js["result"]["lists"][0]["n_candidates"] == 2 and not root.exists()


def test_candidates_api_from_cache_needs_no_key(env, fake, run_json, monkeypatch):
    base = ["annotate", "candidates", "--organism", "human", "--tissue", "kidney", "--api"]
    code, js = run_json(*base)
    assert code == 0 and len(fake.calls) == 1
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    monkeypatch.setitem(sys.modules, "anthropic", None)
    fake.calls.clear()
    code, js = run_json(*base)
    assert code == 0, js
    assert js["result"]["lists"][0]["status"] == "cached" and fake.calls == []
    # a cached run with --dry-run reports the cached list
    code, js = run_json("--dry-run", *base)
    assert code == 0 and js["result"]["lists"][0]["status"] == "cached"
    # --force needs the key
    code, js = run_json(*base, "--force")
    assert code == 4


def test_copy_to_runbook(env):
    root = CA.cache_root()
    key = S.cache_key("human", "kidney", "either")
    src = Path(S.cache_path(str(root), key, "agent", "agent"))
    src.parent.mkdir(parents=True)
    src.write_text(json.dumps({"schema_version": 1, "candidates": []}))
    rb = env / "rb"
    got = CA.copy_to_runbook([src], rb)
    assert got == [str(rb / "names" / "candidates" / src.relative_to(root))]
    assert Path(got[0]).read_text() == src.read_text()
    assert E.find_cached_candidates("human", "kidney", "either", root=rb / "names" / "candidates") == Path(got[0])
    assert CA.copy_to_runbook([src], None) == []


# ---------------------------------------------------------------- golden refresh and live checks

@pytest.mark.skipif(not os.environ.get("CARTOAGENT_CARTLOADER"), reason="set CARTOAGENT_CARTLOADER to a cartloader "
                                                                       "checkout")
def test_live_parity_with_cartloader():
    R = _refresh_script()
    cl, clg = R.load_cartloader(os.environ["CARTOAGENT_CARTLOADER"])
    assert cl_llm_goldens(cl, clg, R) == {k: v for k, v in golden().items() if k != "meta"}


@pytest.mark.llm
def test_live_claude_api(tmp_path, run_json):
    """Live: claude-sonnet-5-5 at effort low annotates the 8-factor synthetic model (spends API credit)."""
    tools.configure()
    out, _, by_id = _matrix_evidence(tmp_path, "single")
    code, js = run_json("annotate", "call", str(out), "--model-name", "claude-sonnet-5-5", "--effort", "low")
    assert code == 0, js
    ann = json.loads(Path(f"{out}.annotations.json").read_text())
    assert {a["factor"] for a in ann["annotations"]} <= set(by_id)
    assert js["result"]["usage"]["n_calls"] >= 1 and js["result"]["models"]
    code, js2 = run_json("annotate", "apply", f"{out}.annotations.json", "--annotator", js["result"]["annotator"],
                         "--allow-errors")
    assert code == 0, js2

