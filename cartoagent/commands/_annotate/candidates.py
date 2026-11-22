"""`cartoagent annotate candidates`: candidate label lists per tissue context (cartloader's
generate_candidate_labels_with_llm.py, prompt candidates.v1), for `annotate evidence --candidates`.

One list per organism, tissue context and annotation mode; no marker genes are sent, so a list serves every Dataset
of that tissue. Two ways to make one:

- agent mode (default): writes cartloader's prompt (<stem>.prompt.md) and schema (<stem>.schema.json) beside the
  cache entry; the agent writes the JSON answer, and `--ingest RAW.json` applies cartloader's
  post-processing (normalised UpperCamelCase labels, duplicates and 'Unknown' dropped, kind forced to the mode)
  and caches it. No API key.
- API mode (--api): sends cartloader's exact candidate request to the Claude API (ANTHROPIC_API_KEY), default
  effort low, as cartloader. The key and the SDK are needed only when a list is missing (or --force): a run served
  entirely from the cache does not need them, as in cartloader.

--dry-run (global) sends nothing and writes nothing: it reports, per tissue, the cached list it would use, the
request it would send (model, effort) or the prompt it would write.

Cache (cartloader's layout, so lists made by cartloader or jevanno can be copied in):
  $CARTOAGENT_CACHE/annotate/candidates/<model|agent>/<effort|agent>/candidates/<organism>/<mode>/
      <tissue>__candidates.v1.json
An API request reuses a list made by the same model at the same effort or higher, never lower (cartloader's
find_cached). generated_by records the provider, model, effort, usage and the author.

copy_to_runbook() copies cached lists into a Runbook's names/candidates/ (same layout below it), so the
candidates an annotation used are kept with the Runbook; `annotate evidence --candidates auto` calls it.
"""

import datetime as dt
import json
import logging
import os
import shlex
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

from cartoagent import agents, tools
from cartoagent.annotate import evidence as E, llm, review as V, scheme as S
from cartoagent.cli import echo, stripped
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

AGENT = "agent"                       # model and effort folder of agent-written lists
AUTHOR_HELP = (f"the name in ${agents.ENV_AGENT}; else '{agents.CLAUDE_CODE_AGENT}' in a shell started by "
               "Claude Code, else 'agent'")
CANDIDATE_THREADS = 8                 # generate_candidate_labels_with_llm.py --threads
RUNBOOK_SUBDIR = Path("names") / "candidates"


def register(sub):
    p = sub.add_parser(
        "candidates", help="candidate label lists per tissue context (cartloader's candidates.v1; agent or API)",
        description="Make the candidate label list of each tissue context, as cartloader's "
                    "generate_candidate_labels_with_llm.py does (prompt candidates.v1), and cache it under "
                    "$CARTOAGENT_CACHE/annotate/candidates/<model|agent>/<effort|agent>/candidates/<organism>/<mode>/"
                    "<tissue>__candidates.v1.json for `annotate evidence --candidates auto`. Agent mode (default): "
                    "writes the prompt and schema for the agent; --ingest RAW.json post-processes its "
                    "answer and caches it. API mode (--api): sends cartloader's exact request to the Claude API "
                    "(ANTHROPIC_API_KEY); a list of the same model at the same effort or higher is reused.")
    p.add_argument("--organism", required=True, type=stripped, help="e.g. human, mouse")
    p.add_argument("--tissue", action="append", required=True, type=stripped,
                   help="tissue context, e.g. 'kidney (IgA nephropathy)'. Repeatable")
    p.add_argument("--mode", choices=sorted(S.MODE_DESCRIPTIONS), default="either",
                   help="annotation mode the list is for (use the mode of `annotate evidence`) [either]")
    p.add_argument("--ingest", metavar="RAW.json",
                   help="agent mode: the agent's JSON answer to post-process and cache (one --tissue)")
    p.add_argument("--force", action="store_true",
                   help="write the prompt (agent mode) or send the request (--api) even when a list is cached")
    p.add_argument("--author", type=stripped,
                   help=f"who wrote the list, recorded in generated_by [agent mode: {AUTHOR_HELP}; API mode: the "
                        "model that answered]")
    p.add_argument("--out", metavar="FILE",
                   help="also write the union of the lists to FILE (cartloader's --out), for `annotate evidence "
                        "--candidates FILE`")
    g = p.add_argument_group("Claude API (API mode; needs ANTHROPIC_API_KEY)")
    g.add_argument("--api", action="store_true",
                   help="generate missing lists with the Claude API (the key and SDK are needed only when a list "
                        "is missing or with --force)")
    g.add_argument("--model-name", default=llm.DEFAULT_MODEL,
                   help=f"Claude model [{llm.DEFAULT_MODEL}]; {llm.CHEAPER_MODEL} for cheaper runs")
    g.add_argument("--effort", default=llm.CANDIDATE_EFFORT, choices=llm.EFFORTS,
                   help=f"reasoning effort [{llm.CANDIDATE_EFFORT}, cartloader's default for candidate lists]")
    g.add_argument("--max-output-tokens", type=int, default=llm.CANDIDATE_MAX_OUTPUT_TOKENS,
                   help=f"output token budget per request [{llm.CANDIDATE_MAX_OUTPUT_TOKENS}]")
    g.add_argument("--no-fallbacks", action="store_true",
                   help="do not ask for the API's server-side refusal fallbacks (on by default, as cartloader)")
    g.add_argument("--threads", dest="api_threads", type=int, default=CANDIDATE_THREADS,
                   help=f"tissues requested in parallel [{CANDIDATE_THREADS}]")
    p.set_defaults(func=run)


# ---------------------------------------------------------------- cache (cartloader's layout)

def cache_root():
    return E.candidate_cache_root()


def find_cached(cache_dir, key, model, effort):
    """cartloader find_cached: the list of `model` at `effort` or a higher effort (EFFORT_ORDER), else None."""
    efforts = list(S.EFFORT_ORDER[S.EFFORT_ORDER.index(effort):]) if effort in S.EFFORT_ORDER else [effort]
    for e in efforts:
        path = S.cache_path(str(cache_dir), key, model, e)
        if os.path.exists(path):
            return path
    return None


def stem_of(path):
    return str(path)[:-len(".json")]


def _now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _write(path, out):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    return str(path)


# ---------------------------------------------------------------- agent mode

def agent_prompt(organism, tissue, mode, raw_path):
    """The agent's prompt: cartloader's candidate request verbatim, then where to write the answer."""
    system, user = S.candidate_request(organism, tissue, mode)
    trailer = (f"\n\n{S.EXT_RULES_HEADING}\n"
               f"Write only the JSON object required by the schema below to `{raw_path}` (UTF-8). Then run:\n"
               f"    cartoagent annotate candidates --organism {shlex.quote(organism)} --tissue {shlex.quote(tissue)} "
               f"--mode {mode} --ingest {shlex.quote(str(raw_path))}\n\nResponse schema (JSON Schema):\n```json\n"
               f"{json.dumps(S.CANDIDATES_SCHEMA, indent=1)}\n```")
    return S.prompt_text(system, user + trailer)


def write_agent_prompt(organism, tissue, mode, root=None):
    """Write <stem>.prompt.md and <stem>.schema.json beside the agent cache entry. Returns (prompt, raw path)."""
    key = S.cache_key(organism, tissue, mode)
    stem = stem_of(S.cache_path(str(root or cache_root()), key, AGENT, AGENT))
    raw = f"{stem}.raw.json"
    prompt = Path(f"{stem}.prompt.md")
    prompt.parent.mkdir(parents=True, exist_ok=True)
    prompt.write_text(agent_prompt(organism, tissue, mode, raw), encoding="utf-8")
    Path(f"{stem}.schema.json").write_text(json.dumps(S.CANDIDATES_SCHEMA, indent=1) + "\n", encoding="utf-8")
    return str(prompt), raw


def ingest(raw, organism, tissue, mode, author=None, root=None, write=True):
    """Post-process an agent-written answer (CANDIDATES_SCHEMA) and cache it in cartloader's candidate format
    (write=False: check and post-process only). Returns (path, list)."""
    author = author or agents.agent_name()
    issues = []
    V.check_schema(raw, S.CANDIDATES_SCHEMA, "$", issues)
    errs = [m for _, s, m in issues if s == "error"]
    if errs:
        raise UserFixableError("the candidate JSON does not follow the schema: " + "; ".join(errs[:8]))
    key = S.cache_key(organism, tissue, mode)
    cands = S.candidate_postprocess(raw, tissue, mode)
    if not cands:
        raise UserFixableError("the candidate JSON holds no usable label")
    out = {"schema_version": 1, "key": key, "candidates": cands,
           "generated_by": {"provider": agents.provider(), "model": AGENT, "effort": AGENT, "usage": {},
                            "author": author, "created_at": _now(), "tissue_context_as_given": tissue,
                            "prompt": f"{S.CARTLOADER_CANDIDATES_SCRIPT} CANDIDATE_PROMPT "
                                      f"({S.CANDIDATE_PROMPT_VERSION})"}}
    path = S.cache_path(str(root or cache_root()), key, AGENT, AGENT)
    if write:
        _write(path, out)
        log.info("%s: %d candidates -> %s", tissue, len(cands), path)
    return path, out


# ---------------------------------------------------------------- API mode

def generate(opts, organism, tissue, mode, root=None, force=False, author=None):
    """cartloader generate() with the Claude API: (path, list, cached). opts: model_name, effort,
    max_output_tokens, no_fallbacks."""
    root = str(root or cache_root())
    key = S.cache_key(organism, tissue, mode)
    found = None if force else find_cached(root, key, opts.model_name, opts.effort)
    if found:
        log.info("%s: cached list %s", tissue, found)
        return found, json.loads(Path(found).read_text(encoding="utf-8")), True
    path = S.cache_path(root, key, opts.model_name, opts.effort)
    system, user = S.candidate_request(organism, tissue, mode)
    log.info("%s: generating with %s (%s, effort %s)", tissue, llm.API_TYPE, opts.model_name, opts.effort)
    try:
        data, model, usage = llm.complete_json(opts, system, user, S.CANDIDATES_SCHEMA, thinking=False)
    except llm.OutputTruncated as e:
        raise UserFixableError(f"{tissue}: the candidate list overflowed the output budget ({e}); raise "
                               "--max-output-tokens") from e
    cands = S.candidate_postprocess(data, tissue, mode)
    out = {"schema_version": 1, "key": key, "candidates": cands,
           "generated_by": {"provider": llm.API_TYPE, "model": model, "effort": opts.effort, "usage": usage,
                            "author": author or model, "created_at": _now(), "tissue_context_as_given": tissue,
                            "requested_model": opts.model_name, "fallbacks": not opts.no_fallbacks}}
    _write(path, out)
    log.info("%s: %d candidates (%s) -> %s", tissue, len(cands), usage, path)
    return path, out, False


def union(sets):
    """cartloader's --out file: the lists merged by label (tissues and markers unioned, markers up to 12)."""
    merged = {}
    for s in sets:
        for c in s["candidates"]:
            if c["label"] in merged:
                m = merged[c["label"]]
                m["tissues"] = list(dict.fromkeys(m["tissues"] + c["tissues"]))
                m["canonical_markers"] = list(dict.fromkeys(m["canonical_markers"] + c["canonical_markers"]))[:12]
            else:
                merged[c["label"]] = {**c, "tissues": list(c["tissues"])}
    return {"schema_version": 1, "key": {"union_of": [s["key"] for s in sets]},
            "generated_by": {"union_of": [s.get("generated_by") for s in sets]}, "candidates": list(merged.values())}


# ---------------------------------------------------------------- Runbook copy

def copy_to_runbook(paths, runbook_dir, root=None):
    """Copy cached candidate lists into <runbook>/names/candidates/, keeping the cache layout below it (so the copy
    can serve as a cache root). Returns the copies' paths; [] without a Runbook. Used by `annotate evidence
    --candidates auto`."""
    if not runbook_dir:
        return []
    root = Path(root or cache_root()).resolve()
    dest_root = Path(runbook_dir) / RUNBOOK_SUBDIR
    out = []
    for p in paths:
        src = Path(p).resolve()
        try:
            rel = src.relative_to(root)
        except ValueError:
            rel = Path(src.name)
        dest = dest_root / rel
        if not (dest.is_file() and dest.read_bytes() == src.read_bytes()):
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
        out.append(str(dest))
    return out


# ---------------------------------------------------------------- command

def _dry_run(args, tissues, root):
    """--dry-run: what each tissue would get; nothing is sent or written."""
    rows = []
    if args.ingest:
        raw = V.load_json(args.ingest, "candidate JSON")
        path, out = ingest(raw, args.organism, tissues[0], args.mode, author=args.author,
                           root=root, write=False)
        rows.append({"tissue": tissues[0], "status": "would ingest", "path": path,
                     "n_candidates": len(out["candidates"])})
        echo(f"dry run: {tissues[0]}: would cache {len(out['candidates'])} candidates at {path}")
    for t in ([] if args.ingest else tissues):
        key = S.cache_key(args.organism, t, args.mode)
        model, effort = (args.model_name, args.effort) if args.api else (AGENT, AGENT)
        found = None if args.force else find_cached(str(root), key, model, effort)
        if found:
            rows.append({"tissue": t, "status": "cached", "path": found})
            echo(f"dry run: {t}: would use the cached list {found}")
        elif args.api:
            path = S.cache_path(str(root), key, model, effort)
            rows.append({"tissue": t, "status": "would request", "path": path, "model": model, "effort": effort})
            echo(f"dry run: {t}: would request {model}, effort {effort}, and write {path}")
        else:
            prompt = stem_of(S.cache_path(str(root), key, AGENT, AGENT)) + ".prompt.md"
            rows.append({"tissue": t, "status": "would write prompt", "path": None, "prompt": prompt})
            echo(f"dry run: {t}: would write prompt {prompt}")
    if args.out:
        echo(f"dry run: would write the union to {args.out} once every list is cached")
    return {"dry_run": True, "organism": args.organism, "mode": args.mode, "api": bool(args.api), "lists": rows,
            "out": args.out, "cache": str(root)}


def run(args):
    tissues = list(dict.fromkeys(args.tissue))
    root = cache_root()
    if args.ingest:
        if args.api:
            raise UserFixableError("--ingest reads an agent-written answer; it does not go with --api")
        if len(tissues) != 1:
            raise UserFixableError("--ingest takes exactly one --tissue (the one the answer is for)")
    if tools.is_dry_run():
        return _dry_run(args, tissues, root)
    if args.ingest:
        raw = V.load_json(args.ingest, "candidate JSON")
        path, out = ingest(raw, args.organism, tissues[0], args.mode, author=args.author,
                           root=root)
        rows = [{"tissue": tissues[0], "status": "ingested", "path": path, "n_candidates": len(out["candidates"])}]
        sets = [out]
    elif args.api:
        # cartloader checks the SDK only at the first uncached request: a fully cached run needs no key or SDK
        need = args.force or any(
            find_cached(str(root), S.cache_key(args.organism, t, args.mode), args.model_name, args.effort) is None
            for t in tissues)
        if need:
            llm.check_api_ready()
        opts = SimpleNamespace(model_name=args.model_name, effort=args.effort,
                               max_output_tokens=args.max_output_tokens, no_fallbacks=args.no_fallbacks)
        with ThreadPoolExecutor(max_workers=max(1, min(args.api_threads, len(tissues)))) as ex:
            got = list(ex.map(lambda t: generate(opts, args.organism, t, args.mode, root, args.force, args.author),
                              tissues))
        rows = [{"tissue": t, "status": "cached" if cached else "generated", "path": str(path),
                 "n_candidates": len(out["candidates"]), "model": out.get("generated_by", {}).get("model"),
                 "effort": out.get("generated_by", {}).get("effort"),
                 "usage": None if cached else out["generated_by"].get("usage")}
                for t, (path, out, cached) in zip(tissues, got)]
        sets = [out for _, out, _ in got]
    else:
        rows, sets = [], []
        for t in tissues:
            key = S.cache_key(args.organism, t, args.mode)
            found = find_cached(str(root), key, AGENT, AGENT)
            if found and not args.force:
                out = json.loads(Path(found).read_text(encoding="utf-8"))
                rows.append({"tissue": t, "status": "cached", "path": found, "n_candidates": len(out["candidates"])})
                sets.append(out)
                continue
            prompt, raw = write_agent_prompt(args.organism, t, args.mode, root)
            rows.append({"tissue": t, "status": "prompt", "path": None, "prompt": prompt, "raw": raw})
    pending = [r for r in rows if r["status"] == "prompt"]
    out_file = None
    if args.out and sets and not pending:
        out_file = _write(args.out, union(sets))
    for r in rows:
        if r["status"] == "prompt":
            echo(f"{r['tissue']}: no cached list; the agent answers {r['prompt']} and writes {r['raw']}, "
                 f"then runs `cartoagent annotate candidates --organism {shlex.quote(args.organism)} --tissue "
                 f"{shlex.quote(r['tissue'])} --mode {args.mode} --ingest {shlex.quote(r['raw'])}`")
        else:
            echo(f"{r['tissue']}: {r['status']} list of {r['n_candidates']} candidates: {r['path']}")
    if out_file:
        echo(f"union of {len(sets)} list(s): {out_file}")
    nxt = ("answer the prompt(s) and ingest the answers" if pending else
           f"`cartoagent annotate evidence ... --mode {args.mode} --candidates "
           f"{shlex.quote(out_file) if out_file else 'auto'}`")
    echo(f"next: {nxt}")
    return {"organism": args.organism, "mode": args.mode, "lists": rows, "out": out_file, "cache": str(root),
            "next": nxt}
