"""`cartoagent annotate call`: send the annotation request of an evidence JSON to the Claude API (API mode).

API mode is opt-in. It needs ANTHROPIC_API_KEY (or ANTHROPIC_AUTH_TOKEN) in the environment and the anthropic SDK
(pip install -e '.[llm]'). It sends cartloader's exact request (cartoagent.annotate.llm) for every batch of
<out>.evidence.json and writes the same files agent mode writes, <out>.annotations.json or one
<out>.batchNN.annotations.json per batch, for `cartoagent annotate apply`.

The request is rebuilt from the evidence with cartloader's functions (scheme.prompt_context, scheme.build_request,
ext=None), so it is cartloader's request byte for byte. Evidence built with cartoagent's additions (without
--no-extensions) is refused unless --allow-extensions: then the additions are read back from the prompt files, the
agent-only output instruction is dropped (the API constrains the answer with the schema), and the provenance says
'cartloader joint.v2 + cartoagent additions (not cartloader-exact)'.

Saved responses: <out>.llm/<batch>.<key>.json (cartloader's layout and key), reused unless --no-reuse;
--report-only writes the annotations files from them without calling the API. The usage of every call, the sha256
of every saved response and the model that answered (the annotator) go into <out>.call.provenance.json. The
responses stay local and untracked; nothing is uploaded except the request itself to the Claude API.
"""

import json
import logging
import re
import shlex
import time
from pathlib import Path
from types import SimpleNamespace

from cartoagent import tools
from cartoagent.annotate import evidence as E, llm, review as V, scheme as S
from cartoagent.cli import echo
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

PROMPT_SOURCE_EXACT = f"cartloader {S.PROMPT_VERSION} (cartloader-exact)"
PROMPT_SOURCE_EXT = f"cartloader {S.PROMPT_VERSION} + cartoagent additions (not cartloader-exact)"
OUTPUT_INSTRUCTION = "Output: write only the JSON object"     # start of evidence.output_trailer's agent-only part


def add_call_args(p, extensions=True):
    """The API options shared by `annotate call` and `annotate run`."""
    g = p.add_argument_group("Claude API (API mode; needs ANTHROPIC_API_KEY)")
    g.add_argument("--model-name", default=llm.DEFAULT_MODEL,
                   help=f"Claude model [{llm.DEFAULT_MODEL}]; {llm.CHEAPER_MODEL} for cheaper runs, "
                        f"{llm.MODELS[2]} also works (no thinking parameter is sent for haiku, as cartloader)")
    g.add_argument("--effort", default=llm.DEFAULT_EFFORT, choices=llm.EFFORTS,
                   help=f"reasoning effort, always sent [{llm.DEFAULT_EFFORT}, cartloader's default]")
    g.add_argument("--max-output-tokens", type=int, default=llm.DEFAULT_MAX_OUTPUT_TOKENS,
                   help="output token budget per request; an answer that overflows it splits its batch in halves "
                        f"[{llm.DEFAULT_MAX_OUTPUT_TOKENS}]")
    g.add_argument("--threads", dest="api_threads", type=int, default=llm.DEFAULT_THREADS,
                   help=f"requests sent in parallel when there are several batches [{llm.DEFAULT_THREADS}]")
    g.add_argument("--no-fallbacks", action="store_true",
                   help="do not ask for the API's server-side refusal fallbacks (beta server-side-fallback-2026-07-01, "
                        "fallbacks 'default'; on by default, as cartloader)")
    g.add_argument("--no-reuse", action="store_true",
                   help="send every request again instead of reusing the responses saved in <out>.llm/")
    g.add_argument("--report-only", action="store_true",
                   help="write the annotations files from the responses saved in <out>.llm/ without calling the API "
                        "(each factor takes its newest saved answer, even if the prompt changed since)")
    if extensions:
        g.add_argument("--allow-extensions", action="store_true",
                       help="send evidence built with cartoagent's additions (no --no-extensions): the prompt is then "
                            "not cartloader-exact, and the provenance says so")
    return g


def register(sub):
    p = sub.add_parser(
        "call", help="send the annotation request of an evidence JSON to the Claude API (API mode, opt-in)",
        description="API mode: send cartloader's exact annotation request (annotate_factors_with_llm.py, joint.v2) "
                    "for every batch of <out>.evidence.json to the Claude API and write <out>.annotations.json "
                    "(or <out>.batchNN.annotations.json per batch), the files the Claude Code agent writes in agent "
                    "mode; then run `cartoagent annotate apply`. Needs ANTHROPIC_API_KEY (or ANTHROPIC_AUTH_TOKEN) "
                    "and the anthropic SDK (pip install -e '.[llm]'); the key is never printed or stored. Responses "
                    "are saved in <out>.llm/ (reused unless --no-reuse; local, untracked). Evidence built with "
                    "cartoagent's additions is refused unless --allow-extensions. Usage, response sha256 and the "
                    "answering model go to <out>.call.provenance.json.")
    p.add_argument("evidence", metavar="OUT.evidence.json",
                   help="evidence JSON of `cartoagent annotate evidence` (or its prefix <out>)")
    add_call_args(p)
    p.set_defaults(func=run)


# ---------------------------------------------------------------- evidence and requests

def evidence_path(arg):
    p = Path(arg)
    if not str(p).endswith(".evidence.json") and Path(f"{p}.evidence.json").is_file():
        p = Path(f"{p}.evidence.json")
    return p


def load_evidence(path):
    evi = V.load_json(path, "evidence JSON")
    if not isinstance(evi, dict) or "profiles" not in evi or "batches" not in evi:
        raise UserFixableError(f"{path}: not an evidence JSON of `cartoagent annotate evidence`")
    if int(evi.get("schema_version") or 1) < E.SCHEMA_VERSION:
        raise UserFixableError(f"{path} was written by an older `annotate evidence`; run it again")
    return evi


def split_prompt(text):
    """(system, user) of a prompt file written by scheme.prompt_text."""
    if not text.startswith("# SYSTEM\n") or "\n\n# USER\n" not in text:
        raise UserFixableError("not a prompt file of `cartoagent annotate evidence`")
    system, user = text[len("# SYSTEM\n"):].split("\n\n# USER\n", 1)
    return system, user[:-1] if user.endswith("\n") else user


def ext_from_prompt(user):
    """(notes, full trailer, API trailer) of cartoagent's additions in an agent-mode prompt: the block under
    scheme.EXT_HEADING, and the block under scheme.EXT_RULES_HEADING with and without the agent-only output
    instruction (where to write the file, the command to run, the schema: the API takes the schema itself)."""
    notes = ""
    i0 = user.find(f"\n\n{S.EXT_HEADING}")
    if i0 >= 0:
        notes = user[i0:user.index("\nCandidate labels (", i0)]
    full = api = ""
    j0 = user.find(f"\n\n{S.EXT_RULES_HEADING}")
    if j0 >= 0:
        full = user[j0:]
        k = full.find(OUTPUT_INSTRUCTION)
        rules = full[:k] if k >= 0 else full
        api = "" if rules.strip() == S.EXT_RULES_HEADING else rules.rstrip("\n")
    return notes, full, api


def stem_of(evi_path):
    return str(evi_path)[:-len(".evidence.json")] if str(evi_path).endswith(".evidence.json") else str(evi_path)


def annotations_path(stem, name, n_batches):
    return f"{stem}.annotations.json" if n_batches == 1 else f"{stem}.{name}.annotations.json"


def build_requests(evi, evi_path, allow_extensions=False):
    """(requests, build, extended) for the batches of the evidence. `build(ids, name)` makes the request of any
    subset (used when an answer overflows and its batch is split). Requests are cartloader's (ext=None) unless the
    evidence carries cartoagent's additions and allow_extensions is set."""
    extended = bool((evi.get("params") or {}).get("extensions"))
    if extended and not allow_extensions:
        raise UserFixableError(
            f"{evi_path} was built with cartoagent's additions, so its prompt is not cartloader's. Re-run `cartoagent "
            "annotate evidence ... --no-extensions` for cartloader's exact request, or pass --allow-extensions to "
            "send the additions too (recorded as not cartloader-exact)")
    by_id = {p["factor"]: p for p in evi["profiles"]}
    usable = [by_id[f] for f in evi["usable"]]
    samples = [{"name": s["name"], "tissue": s["tissue"]} for s in evi.get("samples") or []]
    ctx = S.prompt_context(usable, samples, evi["tissues"], evi.get("candidates") or [], evi["organism"],
                           evi["mode"], bool(evi.get("closed")))
    if ctx["tissue_summary"] != evi.get("tissue_summary", ctx["tissue_summary"]):
        raise UserFixableError(f"{evi_path}: its tissue summary does not match its samples; re-run annotate evidence")
    stem = stem_of(evi_path)
    n = len(evi["batches"])
    ext_api = None
    reqs = []
    for b in evi["batches"]:
        batch = [by_id[f] for f in b["factors"]]
        prompt = Path(f"{stem}.prompt.md" if n == 1 else f"{stem}.{b['name']}.prompt.md")
        if extended:
            if not prompt.is_file():
                raise UserFixableError(f"{prompt} not found: --allow-extensions reads cartoagent's additions from the "
                                       "prompt files of `annotate evidence`")
            system, user = split_prompt(prompt.read_text(encoding="utf-8"))
            notes, full, api = ext_from_prompt(user)
            factors = evi.get("ext") or {}
            again = S.build_request(ctx, batch, b["name"], {"notes": notes, "factors": factors, "trailer": full})
            if (again[1], again[2]) != (system, user):
                raise UserFixableError(f"{prompt} does not match {evi_path} (edited, or from another run of "
                                       "`annotate evidence`); re-run annotate evidence")
            ext_api = {"notes": notes, "factors": factors, "trailer": api}
            reqs.append(S.build_request(ctx, batch, b["name"], ext_api))
        else:
            req = S.build_request(ctx, batch, b["name"])
            if prompt.is_file() and prompt.read_text(encoding="utf-8") != S.prompt_text(req[1], req[2]):
                log.warning("%s differs from the request rebuilt from %s; the evidence's request is sent", prompt,
                            evi_path)
            reqs.append(req)

    def build(ids, name):
        return S.build_request(ctx, [by_id[f] for f in ids], name, ext_api if extended else None)
    return reqs, build, extended


# ---------------------------------------------------------------- the call

def _batch_calls(calls, name):
    return [c for c in calls if re.fullmatch(rf"{re.escape(name)}[ab]*", c["name"])]


def _write_answer(path, anns, summaries):
    data = {"dataset_summary": "\n\n".join(summaries), "annotations": anns}
    Path(path).write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return str(path)


def call(evi_path, model_name=llm.DEFAULT_MODEL, effort=llm.DEFAULT_EFFORT,
         max_output_tokens=llm.DEFAULT_MAX_OUTPUT_TOKENS, threads=llm.DEFAULT_THREADS, no_fallbacks=False,
         no_reuse=False, report_only=False, allow_extensions=False):
    """Send (or reuse, or with report_only read back) the API answers of every batch of an evidence JSON and write
    the annotations files. Returns the result dict of `annotate call`."""
    t0 = time.time()
    evi_path = evidence_path(evi_path)
    evi = load_evidence(evi_path)
    reqs, build, extended = build_requests(evi, evi_path, allow_extensions)
    if not reqs:
        raise UserFixableError(f"{evi_path}: no label has enough marker genes to annotate; lower --min-markers in "
                               "`annotate evidence` or check the Layer")
    stem = stem_of(evi_path)
    llm_dir = f"{stem}.llm"
    n = len(evi["batches"])
    prompt_version = S.PROMPT_VERSION + ("+cartoagent" if extended else "")
    opts = SimpleNamespace(model_name=model_name, effort=effort, max_output_tokens=int(max_output_tokens),
                           no_fallbacks=bool(no_fallbacks), no_reuse=bool(no_reuse), prompt_version=prompt_version,
                           split_markers=[])
    plan = [{"name": r[0], "n_factors": len(r[4]),
             "key": llm.response_key(model_name, effort, r[1], r[2], r[3]),
             "annotations": annotations_path(stem, r[0], n)} for r in reqs]
    source = PROMPT_SOURCE_EXT if extended else PROMPT_SOURCE_EXACT
    if tools.is_dry_run():
        for q in plan:
            saved = Path(llm_dir) / f"{q['name']}.{q['key']}.json"
            q["saved"] = saved.is_file() and not no_reuse
            echo(f"dry run: {q['name']} ({q['n_factors']} factors) -> {model_name}, effort {effort}"
                 f"{' (saved response reused)' if q['saved'] else ''}; would write {q['annotations']}")
        return {"dry_run": True, "evidence": str(evi_path), "model_name": model_name, "effort": effort,
                "prompt_source": source, "requests": plan, "report_only": bool(report_only)}
    if not report_only:
        llm.check_api_ready()
    files, calls, all_summaries, missing = [], [], [], {}
    if report_only:
        raw, all_summaries, calls, models, efforts = llm.load_saved_responses(llm_dir, set(evi["usable"]))
        for b in evi["batches"]:
            anns = [raw[f] for f in b["factors"] if f in raw]
            miss = [f for f in b["factors"] if f not in raw]
            if miss:
                missing[b["name"]] = miss
                log.warning("%s: no saved answer for factor(s) %s", b["name"], ", ".join(miss))
            own = [c["summary"] for c in _batch_calls(calls, b["name"]) if c.get("summary")]
            files.append(_write_answer(annotations_path(stem, b["name"], n), anns, own or all_summaries))
        used_models, used_efforts = models, efforts
        effort = ", ".join(used_efforts) or effort          # cartloader: args.effort = ', '.join(efforts)
    else:
        results = llm.run_requests(opts, llm_dir, build, reqs, threads)
        for b, got in zip(evi["batches"], results):
            all_summaries += got["summaries"]
            calls += got["calls"]
            have = {str(a["factor"]) for a in got["annotations"]}
            miss = [f for f in b["factors"] if f not in have]
            if miss:
                missing[b["name"]] = miss
            files.append(_write_answer(annotations_path(stem, b["name"], n), got["annotations"], got["summaries"]))
        used_models = [m for m in dict.fromkeys(c.get("model") for c in calls) if m]
        used_efforts = [effort]
    annotator = ", ".join(used_models) or model_name
    usage = llm.total_usage(calls)
    responses = llm.response_files(llm_dir, calls, opts.split_markers)
    for c in calls:
        c.pop("summary", None)
    nxt = (f"cartoagent annotate apply {' '.join(shlex.quote(f) for f in files)} --annotator "
           f"{shlex.quote(annotator)}")
    outputs = files + [str(Path(llm_dir) / f) for f in responses]
    prov = tools.write_provenance(
        stem, kind="call",
        inputs={"evidence": str(evi_path), "evidence_sha256": llm.file_sha256(evi_path),
                "prompts": [str(p) for p in sorted(Path(evi_path).parent.glob(f"{Path(stem).name}*.prompt.md"))]},
        outputs=outputs,
        params={"api_type": llm.API_TYPE, "model_name": model_name, "effort": effort,
                "max_output_tokens": int(max_output_tokens), "threads": threads, "fallbacks": not no_fallbacks,
                "reuse": not no_reuse, "report_only": bool(report_only), "allow_extensions": bool(allow_extensions),
                "elapsed_s": round(time.time() - t0, 2)},
        notes={"prompt_source": source, "prompt_version": prompt_version, "annotator": annotator,
               "models": used_models, "efforts": used_efforts, "usage": usage, "calls": calls,
               "responses_sha256": responses, "missing": missing, "dataset_summaries": all_summaries,
               "next": nxt})
    return {"evidence": str(evi_path), "annotations": files, "annotator": annotator, "model_name": model_name,
            "models": used_models, "effort": effort, "prompt_source": source, "extended": extended,
            "report_only": bool(report_only), "calls": calls, "usage": usage, "llm_dir": llm_dir,
            "responses_sha256": responses, "missing": missing, "provenance": str(prov) if prov else None,
            "next": nxt}


def echo_result(res):
    u = res["usage"]
    how = ("from saved responses (report only)" if res["report_only"] else
           f"{u['n_calls']} API call(s), {u['n_reused']} reused; {u['input_tokens']} input and "
           f"{u['output_tokens']} output tokens")
    echo(f"{res['prompt_source']}: annotated by {res['annotator']} (effort {res['effort']}); {how}")
    for b, miss in res["missing"].items():
        echo(f"  {b}: no answer for factor(s) {', '.join(miss)} (apply reports them)")
    for f in res["annotations"] + ([res["provenance"]] if res["provenance"] else []):
        echo(f"  {f}")


def run(args):
    res = call(args.evidence, model_name=args.model_name, effort=args.effort,
               max_output_tokens=args.max_output_tokens, threads=args.api_threads, no_fallbacks=args.no_fallbacks,
               no_reuse=args.no_reuse, report_only=args.report_only,
               allow_extensions=getattr(args, "allow_extensions", False))
    if res.get("dry_run"):
        return res
    echo_result(res)
    echo(f"next: {res['next']}")
    return res
