"""`cartoagent annotate verify OUT`: an adversarial check of an Annotation by a Verifier, whose corrections are final.

Input: OUT.evidence.json of `cartoagent annotate evidence` (best with --vet: territory, stability, neighbours) and
the annotator's answer OUT[.batchNN].annotations.json. The Verifier is told to REFUTE: it re-reads the evidence,
checks every proposed name against seven failure modes, and gives each factor a verdict (RELIABLE-PROGRAM,
REAL-BUT-UNSTABLE, UNCERTAIN, NOISE) and a unit (CELL-IDENTITY, CELL-STATE-PROGRAM, TISSUE-NICHE, TECHNICAL). The
names in use (OUT.names.json, Names tables, the Catalog's aliases) are kept out of every prompt.

Agent mode (default, --annotator agent): writes OUT.verify.bundle.tsv, one OUT.batchNN.verify.evidence.tsv and one
OUT.batchNN.verify.prompt.md per batch, the anchor prompt OUT.verify.anchor.prompt.md and the manifest
OUT.verify.manifest.json. The agent answers the anchor prompt, then each batch prompt
(OUT.batchNN.review.json); `cartoagent annotate verify OUT --merge` then writes OUT.verdicts.tsv.

API mode (--annotator api; needs ANTHROPIC_API_KEY): sends the anchor request and one request per batch to the
Claude API (cartoagent.annotate.llm), writes OUT.verify.anchor.md and OUT.batchNN.review.json, and merges. The
responses are saved in OUT.llm/ (local, untracked; reused unless --no-reuse) and their sha256 go to the provenance.

The merge refuses (exit 4, nothing written) a missing manifest, a bundle that changed since the prompts were
written, a missing batch answer and any malformed record. OUT.verdicts.tsv has the columns K verdict label alias
second_best confidence upheld class_disagreement issue evidence current_name provenance, then unit,
annotator_class, verifier_class, proposed_label, proposed_alias, verifier, batch, inherited_verdict, annotator, self_check. Rows with
class_disagreement 1 go to the user. --inherited PRIOR.tsv records a prior verdict per factor and writes
OUT.agreement.tsv (for `annotate ingest --audit` and `plot verdicts --vs inherited`); the prior verdicts never
reach the prompts. The names stay DRAFT: nothing here writes a Names table.

Who wrote what: a review file names its writer in a top-level "verifier" field (the verify prompt asks for it; API
mode writes the answering model); a file without it is taken to be written by the agent of this shell. The annotator
is the one `annotate apply` recorded for these annotations. When the two are the same in agent mode, --merge prints a
warning (the names were checked by the agent that wrote them: not an independent check) and writes it into the
merged table: the columns annotator and self_check (1 on those rows) of OUT.verdicts.tsv, and the notes of its Record.

When OUT lies in a Runbook both Records store their paths relative to it.
Both Records (OUT.verify.provenance.json and OUT.verdicts.provenance.json) store a sha256 beside each input file
they name (basis_hashes: the evidence, the annotations, and for the merge the review answers and the --inherited
table), so a verdicts table can be found older than what it was made from. The API responses in OUT.llm/ are not
part of that: they are a local cache, and their sha256 are in the notes.
"""

import json
import logging
import time
from pathlib import Path
from types import SimpleNamespace

from cartoagent import tools
from cartoagent.annotate import llm, records as AR, verify as V
from cartoagent.cli import echo
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")


def register(sub):
    p = sub.add_parser(
        "verify", help="adversarial check of an annotation by a Verifier (agent or Claude API); writes "
                       "OUT.verdicts.tsv",
        description="Check the annotator's names adversarially: the Verifier re-reads the evidence, tries to refute "
                    "each proposed name (territory first; NOISE needs both an unstable container and no coherent "
                    "company; a second-best name must be a competing identity), and gives every factor a verdict "
                    "(RELIABLE-PROGRAM / REAL-BUT-UNSTABLE / UNCERTAIN / NOISE) and a unit (CELL-IDENTITY / "
                    "CELL-STATE-PROGRAM / TISSUE-NICHE / TECHNICAL). Its corrections are final; class disagreements "
                    "with the annotator are flagged for the user. Agent mode writes the prompts and one evidence TSV "
                    "per batch; the agent writes OUT.batchNN.review.json; --merge writes OUT.verdicts.tsv. API mode "
                    "calls the Claude API and merges. The names in use never reach the prompts.")
    p.add_argument("out", metavar="OUT",
                   help="the prefix of `cartoagent annotate evidence` (OUT.evidence.json and the annotator's "
                        "OUT[.batchNN].annotations.json beside it)")
    p.add_argument("--annotator", "--verifier", dest="verifier", choices=("agent", "api"), default="agent",
                   help="who answers the verify prompts: agent (the agent of the session, no API key; default) or api "
                        "(the Claude API with ANTHROPIC_API_KEY)")
    p.add_argument("--batch", type=int, default=V.BATCH_SIZE, metavar="N",
                   help=f"factors per verify prompt; 0 = all in one [{V.BATCH_SIZE}, the earlier convention]")
    p.add_argument("--merge", action="store_true",
                   help="merge the answers OUT.batchNN.review.json into OUT.verdicts.tsv (agent mode, after every "
                        "batch is answered); API mode merges by itself")
    p.add_argument("--inherited", metavar="VERDICTS.tsv",
                   help="with the merge: a prior verdicts table (this command's, the earlier analysis's verdicts_<arm>.tsv or a "
                        "prior verdict table); its verdict per factor is recorded as inherited_verdict and "
                        "OUT.agreement.tsv is written. It never reaches the prompts")
    g = p.add_argument_group("Claude API (--annotator api; needs ANTHROPIC_API_KEY)")
    g.add_argument("--model", "--model-name", dest="model_name", default=llm.DEFAULT_MODEL,
                   help=f"Claude model [{llm.DEFAULT_MODEL}]; {llm.CHEAPER_MODEL} for cheaper runs")
    g.add_argument("--effort", default=llm.DEFAULT_EFFORT, choices=llm.EFFORTS,
                   help=f"reasoning effort, always sent [{llm.DEFAULT_EFFORT}]")
    g.add_argument("--max-output-tokens", type=int, default=llm.DEFAULT_MAX_OUTPUT_TOKENS,
                   help=f"output token budget per request [{llm.DEFAULT_MAX_OUTPUT_TOKENS}]")
    g.add_argument("--threads", dest="api_threads", type=int, default=llm.DEFAULT_THREADS,
                   help=f"batch requests sent in parallel [{llm.DEFAULT_THREADS}]")
    g.add_argument("--no-fallbacks", action="store_true",
                   help="do not ask for the API's server-side refusal fallbacks (on by default, as cartloader)")
    g.add_argument("--no-reuse", action="store_true",
                   help="send every request again instead of reusing the responses saved in OUT.llm/")
    g.add_argument("--no-anchor", action="store_true",
                   help="API mode: skip the anchor request (the verify requests then carry no anchor map)")
    p.set_defaults(func=run)


def _echo_merge(res):
    c = res["counts"]
    echo(f"{res['n_factors']} factors verified: " + ", ".join(f"{v} {k}" for k, v in c.items() if v)
         + f"; verifier corrections {res['n_corrected']}/{res['n_factors']}; class disagreements "
           f"{res['n_disagree']} (for the user)")
    if res.get("agreement"):
        a = res["agreement"]
        echo(f"agreement with the inherited verdicts: {a['agree']}/{a['n']}"
             + (f" ({100 * a['agree'] / a['n']:.0f}%)" if a["n"] else ""))
        for cell in a["cells"]:
            if not cell["agree"]:
                echo(f"  inherited {cell['prior']} -> verified {cell['ported']}: {cell['n']}")


def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def basis_hashes(evidence, inherited=None, **lists):
    """The hashes a Record stores beside its inputs, in the form `annotate apply` uses, so that a Judgement made
    by this command can be found older than what it was made from (cartoagent.notebook.status.judgements_older):
    `evidence_sha256` and `evidence_content_sha256` (the content read as `annotate apply` reads it, which stays
    the same when the evidence is only written again), `inherited_sha256` for a prior verdicts table, and for
    each list of JSON files (annotations, reviews) `<name>_sha256` and `<name>_content_sha256`, both
    {file name: sha256}. A file that is not on disk gets no hash."""
    from cartoagent.commands._annotate import apply as A
    out = {}
    sha = tools.sha256_file(evidence)
    if sha:
        out["evidence_sha256"] = sha
        evi = _read_json(evidence)
        if isinstance(evi, dict):
            out["evidence_content_sha256"] = A.evidence_content_sha(evi)
    for name, files in lists.items():
        shas, contents = {}, {}
        for f in files or []:
            short, sha = Path(str(f)).name, tools.sha256_file(f)
            if not sha:
                continue
            shas[short] = sha
            obj = _read_json(f)
            if obj is not None:
                contents[short] = A.answer_content_sha(obj)
        out[f"{name}_sha256"], out[f"{name}_content_sha256"] = shas, contents
    if inherited:
        sha = tools.sha256_file(inherited)
        if sha:
            out["inherited_sha256"] = sha
    return out


def _merge(out, args, t0, extra_inputs=None, extra_notes=None):
    res = V.apply_verification(out, inherited=args.inherited)
    p = V.paths(out)
    nxt = (f"show the user {p['verdicts']} (rows with class_disagreement 1 first); the agent may answer "
           f"{p['synth_prompt']} for the report {p['report']}; the names stay DRAFT until the user approves them")
    man = V.read_manifest(out) or {}
    reviews = [V.batch_paths(out, n)["review"] for n in man.get("batches", {})]
    answers = [str(f) for f in V.annotation_files(out, V.load_evidence(out))]
    root = AR.runbook_folder(out)           # Records hold paths relative to the Runbook the files lie in
    who = res["who"]
    prov = AR.write(
        p["verdicts"][:-len(".tsv")], root,
        inputs={"evidence": AR.full(root, p["evidence"]), "manifest": AR.full(root, p["manifest"]),
                "bundle_sha256": man.get("bundle_sha256"),
                "reviews": [AR.full(root, f) for f in reviews], "inherited": AR.full(root, args.inherited),
                "annotations": [AR.full(root, f) for f in answers],
                **basis_hashes(p["evidence"], args.inherited, annotations=answers, reviews=reviews),
                **{k: [AR.full(root, f) for f in v] for k, v in (extra_inputs or {}).items()}},
        outputs=res["outputs"],
        params={"verifier": args.verifier, "prompt_version": V.PROMPT_VERSION,
                "elapsed_s": round(time.time() - t0, 2)},
        notes={"counts": res["counts"], "units": res["units"], "n_corrected": res["n_corrected"],
               "n_class_disagreement": res["n_disagree"],
               "agreement": {k: v for k, v in (res["agreement"] or {}).items() if k != "path"} or None,
               "annotator": who["annotator"], "annotator_source": who["annotator_source"],
               "verifiers": who["verifiers"], "self_check": who["self_check"],
               "self_check_batches": who["self_check_batches"], "unnamed_reviews": who["unnamed_batches"],
               "next": nxt, **(extra_notes or {})})
    _echo_merge(res)
    if who["self_check"]:
        log.warning("%s", V.self_check_message(who, out))
    for o in res["outputs"] + ([str(prov)] if prov else []):
        echo(f"  {o}")
    echo(f"next: {nxt}")
    df = res.pop("rows")
    res["flagged"] = [str(k) for k in df.loc[df["class_disagreement"] == 1, "K"]]
    res["provenance"] = str(prov) if prov else None
    res["next"] = nxt
    return res


def run(args):
    t0 = time.time()
    out = V.out_of(args.out)
    if args.batch < 0:
        raise UserFixableError("--batch must be >= 0")
    if args.inherited and not (args.merge or args.verifier == "api"):
        raise UserFixableError("--inherited applies to the merge: add --merge (agent mode) or use --annotator api")
    if tools.is_dry_run():
        evi, raw, files = V.load_inputs(out)
        bundle = V.bundle_table(evi, raw)
        batches = V.make_batches(list(bundle["factor"]), args.batch)
        echo(f"dry run: {len(bundle)} factors in {len(batches)} batch(es); verifier {args.verifier}"
             + (" (merge)" if args.merge else "") + "; nothing written")
        return {"dry_run": True, "out": out, "batches": batches, "verifier": args.verifier, "merge": args.merge}
    if args.merge:
        res = _merge(out, args, t0)
        res["mode"] = "merge"
        return res
    if args.verifier == "api":
        llm.check_api_ready()                    # the key, then the SDK: fail before any work
    emitted = V.emit(out, args.batch, mode=args.verifier)
    p = V.paths(out)
    nb = len(emitted["batches"])
    if args.verifier == "agent":
        prompts = [V.batch_paths(out, n)["prompt"] for n in emitted["batches"]]
        reviews = [V.batch_paths(out, n)["review"] for n in emitted["batches"]]
        nxt = (f"the agent answers {p['anchor_prompt']} (-> {p['anchor']}), then each verify prompt "
               f"({', '.join(prompts)}) with its review JSON ({', '.join(reviews)}); then run "
               f"`cartoagent annotate verify {out} --merge`")
        root = AR.runbook_folder(out)
        prov = AR.write(
            f"{out}.verify", root,
            inputs={"evidence": AR.full(root, p["evidence"]),
                    "annotations": [AR.full(root, f) for f in emitted["files"]],
                    **basis_hashes(p["evidence"], annotations=emitted["files"])},
            outputs=emitted["outputs"],
            params={"verifier": "agent", "batch": args.batch, "prompt_version": V.PROMPT_VERSION,
                    "elapsed_s": round(time.time() - t0, 2)},
            notes={"bundle_sha256": emitted["bundle_sha256"], "batches": emitted["batches"],
                   "stale_reviews_set_aside": emitted["stale"], "next": nxt})
        echo(f"{len(emitted['bundle_df'])} factors in {nb} verify batch(es); bundle sha256 "
             f"{emitted['bundle_sha256'][:12]}")
        for o in emitted["outputs"] + ([str(prov)] if prov else []):
            echo(f"  {o}")
        echo(f"next: {nxt}")
        return {"mode": "agent", "out": out, "batches": emitted["batches"], "bundle": emitted["bundle"],
                "bundle_sha256": emitted["bundle_sha256"], "prompts": prompts, "anchor_prompt": p["anchor_prompt"],
                "reviews": reviews, "stale": emitted["stale"], "outputs": emitted["outputs"],
                "provenance": str(prov) if prov else None, "next": nxt}
    opts = SimpleNamespace(model_name=args.model_name, effort=args.effort,
                           max_output_tokens=int(args.max_output_tokens), no_fallbacks=bool(args.no_fallbacks),
                           no_reuse=bool(args.no_reuse))
    api = V.run_api(out, emitted, opts, anchor=not args.no_anchor, threads=args.api_threads)
    u = api["usage"]
    models = sorted({c.get("model") for c in api["calls"] if c.get("model")})
    echo(f"Claude API ({', '.join(models) or args.model_name}, effort {args.effort}): {u['n_calls']} call(s), "
         f"{u['n_reused']} reused; {u['input_tokens']} input and {u['output_tokens']} output tokens")
    res = _merge(out, args, t0,
                 extra_inputs={"responses": [str(Path(p["llm"]) / f) for f in api["responses_sha256"]]},
                 extra_notes={"api": {"model_name": args.model_name, "models": models, "effort": args.effort,
                                      "fallbacks": not args.no_fallbacks, "usage": u, "calls": api["calls"],
                                      "responses_sha256": api["responses_sha256"]}})
    res.update(mode="api", models=models, usage=u, calls=api["calls"], responses_sha256=api["responses_sha256"],
               anchor=api["anchor"], reviews=api["reviews"], llm_dir=p["llm"])
    return res
