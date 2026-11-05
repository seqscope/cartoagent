"""API mode of factor annotation: cartloader's Claude request, sent with the user's ANTHROPIC_API_KEY.

Agent mode (the default) needs none of this: the Claude Code agent reads the prompt of `cartoagent annotate
evidence` and writes the annotations JSON itself. API mode is opt-in (`annotate call`, `annotate run --api`,
`annotate candidates --api`) and sends exactly the request cartloader's scripts send:

  - annotate_factors_with_llm.py (joint.v2): call_claude, complete_json, run_request, load_saved_responses;
  - generate_candidate_labels_with_llm.py (candidates.v1): the Claude branch of complete_json.

Only the Claude path is ported; cartloader's openai, umgpt and gemini paths are dropped. The request kwargs come
from one function, stream_request():

  messages.stream(model, max_tokens, messages=[user], output_config={effort, format: json_schema}, system)
  thinking {type: adaptive}, except for haiku models (annotation only; the candidate request sends none)
  with fallbacks: beta.messages.stream(betas=[server-side-fallback-2026-07-01], extra_body={fallbacks: default})

effort is always sent (default high, as cartloader); temperature and budget_tokens never are.

Responses are saved as cartloader saves them, <stem>.llm/<batch>.<key>.json with key = sha256 over
[api_type, model, effort, system, user, schema] (first 16 hex digits) and the payload {model, api_type, effort,
usage, prompt_version, system, prompt, data}, and reused on re-runs unless no_reuse. An answer that runs out of
output tokens splits its batch in halves (a <batch>.<key>.split marker remembers that), down to one factor. A
refusal (stop_reason "refusal") exits 5 with its stop_details. The key is read by the SDK from the environment
(ANTHROPIC_API_KEY or ANTHROPIC_AUTH_TOKEN); cartoagent never reads, prints or stores it.
"""

import hashlib
import json
import logging
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from cartoagent.errors import ToolFailure, UserFixableError

log = logging.getLogger("cartoagent")

API_TYPE = "claude"                                  # cartloader --api-type (part of the response key)
ANTHROPIC_FALLBACK_BETA = "server-side-fallback-2026-07-01"
ANTHROPIC_MIN_VERSION = "0.77.0"                     # first SDK whose messages.stream takes output_config
DEFAULT_MODEL = "claude-opus-5-5"
CHEAPER_MODEL = "claude-sonnet-5-5"
MODELS = (DEFAULT_MODEL, CHEAPER_MODEL, "claude-haiku-5-5")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
DEFAULT_EFFORT = "high"                              # annotate_factors_with_llm.py --effort
CANDIDATE_EFFORT = "low"                             # generate_candidate_labels_with_llm.py --effort
DEFAULT_MAX_OUTPUT_TOKENS = 128000                   # annotate_factors_with_llm.py, claude
CANDIDATE_MAX_OUTPUT_TOKENS = 64000                  # generate_candidate_labels_with_llm.py
DEFAULT_THREADS = 4
KEY_ENVS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
INSTALL_HINT = "pip install -e '.[llm]' in the cartoagent checkout (or pip install 'anthropic>=0.77,<2')"
PROGRESS_EVERY_S = 30


class OutputTruncated(RuntimeError):
    """The model ran out of output tokens before finishing the JSON answer."""


# ---------------------------------------------------------------- SDK and credentials

def require_anthropic():
    """The anthropic SDK, or exit 4 with the install command when it is missing or older than 0.77."""
    try:
        import anthropic
    except ImportError as e:
        raise UserFixableError(f"API mode needs the anthropic package: {INSTALL_HINT}") from e
    version = getattr(anthropic, "__version__", "0")
    if tuple(map(int, re.findall(r"\d+", version)[:3])) < tuple(map(int, ANTHROPIC_MIN_VERSION.split("."))):
        raise UserFixableError(f"anthropic {version} is too old for API mode: {INSTALL_HINT}")
    return anthropic


def require_credentials():
    """Exit 4 unless ANTHROPIC_API_KEY or ANTHROPIC_AUTH_TOKEN is set. Only checks that one is set: the value is
    never read into cartoagent, printed or recorded."""
    if not any(os.environ.get(v) for v in KEY_ENVS):
        raise UserFixableError(
            "API mode needs an Anthropic API key in the environment: export ANTHROPIC_API_KEY=... (or "
            "ANTHROPIC_AUTH_TOKEN) in the shell that runs cartoagent. Without a key, use agent mode: the Claude Code "
            "agent answers the prompt of `cartoagent annotate evidence`")


def check_api_ready():
    """Fail before any work, as cartloader does: the key first, then the SDK."""
    require_credentials()
    require_anthropic()


# ---------------------------------------------------------------- the request

def stream_request(system, user, schema, model, effort, max_tokens, fallbacks, thinking=True):
    """(method, kwargs) of cartloader's Claude request: method is 'beta.messages.stream' with server-side
    fallbacks, else 'messages.stream'. thinking=False is the candidate request (generate_candidate_labels_with_llm
    sends no thinking parameter); otherwise adaptive thinking, except for haiku models."""
    if effort not in EFFORTS:
        raise UserFixableError(f"--effort must be one of {', '.join(EFFORTS)}, got {effort!r}")
    kwargs = {"model": model, "max_tokens": int(max_tokens), "messages": [{"role": "user", "content": user}],
              "output_config": {"effort": effort, "format": {"type": "json_schema", "schema": schema}}}
    if thinking and "haiku" not in model:
        kwargs["thinking"] = {"type": "adaptive"}  # explicit: models before Opus 5 do not think unless asked
    if system:
        kwargs["system"] = system
    if fallbacks:
        return "beta.messages.stream", {"betas": [ANTHROPIC_FALLBACK_BETA], "extra_body": {"fallbacks": "default"},
                                        **kwargs}
    return "messages.stream", kwargs


def _method(client, dotted):
    obj = client
    for part in dotted.split("."):
        obj = getattr(obj, part)
    return obj


def plain(obj):
    """An SDK object (stop_details, usage) as a JSON-able dict, or None."""
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "model_dump"):
        try:
            return obj.model_dump()
        except Exception:   # noqa: BLE001 - only for display
            pass
    return {k: getattr(obj, k) for k in ("type", "category", "explanation") if hasattr(obj, k)} or str(obj)


def _api_error(anthropic, e, model):
    """Map an SDK exception to an exit code: a bad key or permission 4, a bad request 4, other API errors 5."""
    def cls(name):
        return getattr(anthropic, name, None) or ()
    if isinstance(e, (cls("AuthenticationError"), cls("PermissionDeniedError"))):
        return UserFixableError(f"the Claude API rejected the credentials ({type(e).__name__}); check "
                                "ANTHROPIC_API_KEY (or ANTHROPIC_AUTH_TOKEN) and its workspace's access to "
                                f"{model}")
    if isinstance(e, (cls("NotFoundError"), cls("BadRequestError"))):
        return UserFixableError(f"the Claude API rejected the request for {model} ({type(e).__name__}: {e}); check "
                                "--model-name and --effort")
    return ToolFailure(f"Claude API call failed ({type(e).__name__}: {e})")


def call_claude(system, prompt, schema, model, effort, max_tokens, fallbacks, thinking=True):
    """cartloader call_claude: stream one request and return (data, message.model, usage). Raises OutputTruncated at
    max_tokens and errors.ToolFailure (exit 5, with stop_details in .result) on a refusal."""
    anthropic = require_anthropic()
    client = anthropic.Anthropic()
    method, kwargs = stream_request(system, prompt, schema, model, effort, max_tokens, fallbacks, thinking)
    start = last = time.monotonic()
    try:
        with _method(client, method)(**kwargs) as stream:
            for _ in stream:
                now = time.monotonic()
                if now - last >= PROGRESS_EVERY_S:
                    last = now
                    log.info("  still generating (%.0fs)", now - start)
            message = stream.get_final_message()
    except Exception as e:   # noqa: BLE001 - SDK errors get an exit code
        err_types = tuple(t for t in (getattr(anthropic, "APIError", None),) if isinstance(t, type))
        if err_types and isinstance(e, err_types):
            raise _api_error(anthropic, e, model) from e
        raise
    if message.stop_reason == "refusal":
        details = plain(getattr(message, "stop_details", None))
        err = ToolFailure(f"Claude declined the request: {details}")
        err.result = {"stop_reason": "refusal", "stop_details": details, "model": getattr(message, "model", model)}
        raise err
    if message.stop_reason == "max_tokens":
        raise OutputTruncated(f"Claude hit max_tokens={max_tokens}")
    text = next((b.text for b in message.content if getattr(b, "type", None) == "text"), None)
    if text is None:
        raise ToolFailure(f"Claude's answer has no text block (stop_reason {message.stop_reason})")
    usage = {"input_tokens": message.usage.input_tokens, "output_tokens": message.usage.output_tokens}
    try:
        data = json.loads(text)
    except ValueError as e:
        raise ToolFailure(f"Claude's answer is not valid JSON ({e}): {text[:200]!r}") from e
    return data, message.model, usage


def complete_json(opts, system, prompt, schema, thinking=True):
    """cartloader complete_json (claude only): opts has model_name, effort, max_output_tokens, no_fallbacks."""
    return call_claude(system, prompt, schema, opts.model_name, opts.effort, opts.max_output_tokens,
                       not opts.no_fallbacks, thinking)


# ---------------------------------------------------------------- saved responses (cartloader's .llm/ folder)

def response_key(model, effort, system, user, schema, api_type=API_TYPE):
    """cartloader's response key: sha256 over [api_type, model, effort, system, user, schema], 16 hex digits."""
    return hashlib.sha256(json.dumps([api_type, model, effort, system, user, schema]).encode()).hexdigest()[:16]


def _factor_sort_key(f):
    return (0, int(f), "") if str(f).lstrip("-").isdigit() else (1, 0, str(f))


def run_request(opts, llm_dir, build, req):
    """cartloader run_request: send one request (or reuse its saved response); an answer that overflows the output
    budget splits the batch in halves, each a new request named <name>a / <name>b. `build(ids, name)` returns the
    request (name, system, user, schema, ids) of a subset (cartloader: build_request on ctx['usable']).
    opts: model_name, effort, max_output_tokens, no_fallbacks, no_reuse, prompt_version; an optional list
    opts.split_markers collects the file names of the split markers this call wrote or followed (the returned dict
    stays cartloader's). Returns {"annotations", "summaries", "calls"}."""
    name, system, user, schema, ids = req
    key = response_key(opts.model_name, opts.effort, system, user, schema)
    path = os.path.join(llm_dir, f"{name}.{key}.json")
    split_marker = os.path.join(llm_dir, f"{name}.{key}.split")
    call = {"name": name, "n_factors": len(ids), "file": os.path.basename(path), "reused": False}

    def split(reason):
        log.warning("%s: %s; splitting the %d factors into two requests", name, reason, len(ids))
        used = getattr(opts, "split_markers", None)
        if used is not None:
            used.append(os.path.basename(split_marker))
        half = len(ids) // 2
        parts = [run_request(opts, llm_dir, build, build(list(b), f"{name}{s}"))
                 for s, b in (("a", ids[:half]), ("b", ids[half:]))]
        return {k: parts[0][k] + parts[1][k] for k in ("annotations", "summaries", "calls")}

    if os.path.exists(split_marker) and not opts.no_reuse and len(ids) >= 2:
        return split("overflowed the output budget in an earlier run")
    if os.path.exists(path) and not opts.no_reuse:
        log.info("%s: reusing saved response %s", name, path)
        with open(path, encoding="utf-8") as fh:
            saved = json.load(fh)
        call.update(model=saved.get("model"), usage=saved.get("usage"), reused=True)
        data = saved["data"]
    else:
        log.info("%s: sending %d factors to %s (%s, effort %s, max %d output tokens)", name, len(ids), API_TYPE,
                 opts.model_name, opts.effort, opts.max_output_tokens)
        try:
            data, model, usage = complete_json(opts, system, user, schema)
        except OutputTruncated as e:
            if len(ids) < 2:
                raise UserFixableError(f"{name}: the answer for one factor overflowed the output budget ({e}); "
                                       "raise --max-output-tokens or lower --effort") from e
            with open(split_marker, "w", encoding="utf-8") as fh:
                fh.write(f"{e}\n")
            return split(str(e))
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"model": model, "api_type": API_TYPE, "effort": opts.effort, "usage": usage,
                       "prompt_version": opts.prompt_version, "system": system,
                       "prompt": user, "data": data}, fh, indent=1)
        call.update(model=model, usage=usage)
        log.info("%s: done (%s)", name, usage)
    got = {str(a["factor"]) for a in data["annotations"]}
    missing, extra = set(ids) - got, got - set(ids)
    if missing:
        log.warning("%s: model skipped factors %s; they are left Unresolved", name,
                    sorted(missing, key=_factor_sort_key))
    if extra:
        log.warning("%s: ignoring annotations for factors not in the request: %s", name,
                    sorted(extra, key=_factor_sort_key))
    anns = [a for a in data["annotations"] if str(a["factor"]) in set(ids)]
    summary = (data.get("dataset_summary") or "").strip()
    return {"annotations": anns, "summaries": [summary] if summary else [], "calls": [call]}


def run_requests(opts, llm_dir, build, reqs, threads=DEFAULT_THREADS):
    """run_request for every request, `threads` at a time (cartloader's ThreadPoolExecutor); results in order."""
    os.makedirs(llm_dir, exist_ok=True)
    with ThreadPoolExecutor(max_workers=max(1, min(int(threads or 1), len(reqs) or 1))) as ex:
        return list(ex.map(lambda r: run_request(opts, llm_dir, build, r), reqs))


def load_saved_responses(llm_dir, factor_ids):
    """cartloader load_saved_responses (--report-only): annotations from the responses saved in llm_dir, newest
    file first, so each factor takes its most recent answer even if the prompt has changed since. Returns (raw,
    summaries, calls, models, efforts); each call also lists its 'factors' and its 'summary'."""
    if not os.path.isdir(llm_dir):
        raise UserFixableError(f"No saved LLM responses: {llm_dir} does not exist (run once without --report-only)")
    files = sorted((os.path.join(llm_dir, f) for f in os.listdir(llm_dir) if f.endswith(".json")),
                   key=os.path.getmtime, reverse=True)
    raw, summaries, calls, models, efforts = {}, [], [], [], []
    for path in files:
        try:
            with open(path, encoding="utf-8") as fh:
                saved = json.load(fh)
            anns = saved["data"]["annotations"]
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.warning("Skipping %s: not a saved response (%s)", path, e)
            continue
        new = [a for a in anns if str(a.get("factor")) in factor_ids and str(a["factor"]) not in raw]
        if not new:
            continue
        raw.update({str(a["factor"]): a for a in new})
        summary = (saved["data"].get("dataset_summary") or "").strip()
        if summary:
            summaries.append(summary)
        calls.append({"name": os.path.basename(path).split(".")[0], "n_factors": len(new),
                      "file": os.path.basename(path), "reused": True, "model": saved.get("model"),
                      "usage": saved.get("usage"), "factors": [str(a["factor"]) for a in new], "summary": summary})
        models.append(saved.get("model"))
        efforts.append(saved.get("effort"))
        log.info("%s: %d factor annotation(s)", path, len(new))
    if not raw:
        raise UserFixableError(f"No saved LLM responses for these factors in {llm_dir}")
    return raw, summaries, calls, [m for m in dict.fromkeys(models) if m], [e for e in dict.fromkeys(efforts) if e]


# ---------------------------------------------------------------- bookkeeping

def total_usage(calls):
    """Summed input and output tokens of the calls made now (reused responses are not counted)."""
    tot = {"input_tokens": 0, "output_tokens": 0, "n_calls": 0, "n_reused": 0}
    for c in calls:
        if c.get("reused"):
            tot["n_reused"] += 1
            continue
        tot["n_calls"] += 1
        for k in ("input_tokens", "output_tokens"):
            tot[k] += int((c.get("usage") or {}).get(k) or 0)
    return tot


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def response_files(llm_dir, calls, split_markers=()):
    """{file name: sha256} of the saved responses the calls used and of the split markers this call wrote or
    followed (opts.split_markers of run_request); markers left by other runs (another model or effort) are not
    listed."""
    out = {}
    for name in [c["file"] for c in calls] + sorted(set(split_markers)):
        p = Path(llm_dir) / name
        if p.is_file():
            out[name] = file_sha256(p)
    return out
