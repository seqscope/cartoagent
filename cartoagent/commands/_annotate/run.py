"""`cartoagent annotate run DATASET -l LAYER --organism O --tissue T --api -o OUT`: API mode in one command.

Runs, in this process, `annotate evidence --no-extensions` (cartloader's evidence and request), `annotate call`
(cartloader's exact request to the Claude API) and `annotate apply` (checks, cartloader's tables, review tables,
the local HTML report and, with --names-out, DRAFT rows in a Names table). No prompt waits for input, so it also
runs in the Lambda (the key comes from the Lambda environment). --api is required: API mode is never the default;
without it, use agent mode (`annotate evidence`, the Claude Code agent writes the annotations JSON, `annotate
apply`).
"""

import argparse
import logging

from cartoagent.annotate import evidence as E, llm, scheme as S
from cartoagent.cli import add_dataset_args, add_output_args, echo, stripped
from cartoagent.commands._annotate import apply as apply_cmd, call as call_cmd, evidence as evidence_cmd
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

# evidence options `run` takes over (the cartloader scheme); evidence's other options keep their defaults
EVIDENCE_KEYS = ("dataset_pos", "dataset", "sample", "runbook", "model", "cell_model", "names", "draft_names",
                 "layer", "out", "organism", "tissue", "sample_tissue", "single_sample", "mode", "candidates",
                 "closed", "top_n", "primary_rank", "secondary_rank", "min_markers", "no_specificity",
                 "no_sample_markers", "batch_size", "sample_source")


def register(sub):
    p = sub.add_parser(
        "run", help="API mode in one go: evidence (--no-extensions), the Claude API request, apply",
        description="API mode in one command: `annotate evidence --no-extensions` (cartloader's evidence), "
                    "`annotate call` (cartloader's exact request to the Claude API, ANTHROPIC_API_KEY) and "
                    "`annotate apply` (checks, tables, local HTML report; --names-out writes DRAFT rows). --api is "
                    "required, since API mode is opt-in. The annotator recorded is the model that answered. Names "
                    "stay DRAFT until the user approves them.")
    add_dataset_args(p, roi=False, positional=True)
    add_output_args(p)
    p.add_argument("--api", action="store_true",
                   help="required: send the evidence to the Claude API (needs ANTHROPIC_API_KEY or "
                        "ANTHROPIC_AUTH_TOKEN and pip install -e '.[llm]')")
    p.add_argument("--layer", "-l", required=True, help="Layer whose labels are annotated, e.g. t12-f48")
    g = p.add_argument_group("evidence (cartloader scheme; see `annotate evidence`)")
    g.add_argument("--organism", help="e.g. human, mouse (default: runbook.yaml `organism`; else exit 3)")
    g.add_argument("--tissue", help="tissue context, e.g. 'kidney (IgA nephropathy)' (default: runbook.yaml "
                                    "`tissue`; never guessed: exit 3 when missing)")
    g.add_argument("--sample-tissue", action="append", default=[], metavar="SAMPLE=TISSUE",
                   help="tissue context of one Sample of a Multi-sample dataset. Repeatable")
    g.add_argument("--single-sample", action="store_true",
                   help="annotate a Multi-sample dataset's model from its fit-level profiles only")
    g.add_argument("--mode", choices=sorted(S.MODE_DESCRIPTIONS),
                   help="kind of label (default by model family)")
    g.add_argument("--candidates", nargs="+", metavar="FILE|auto",
                   help="candidate label JSON file(s) in cartloader's format, or 'auto' for the cached list of each "
                        "tissue (`cartoagent annotate candidates`)")
    g.add_argument("--closed", action="store_true", help="choose labels only from the candidate labels")
    g.add_argument("--top-n", type=int, default=10, help="top genes per ranking column [10]")
    g.add_argument("--primary-rank", default="Chi2", help="primary ranking column of the DE table [Chi2]")
    g.add_argument("--secondary-rank", default="FoldChange", help="secondary ranking column [FoldChange]")
    g.add_argument("--min-markers", "--min-marker-gene-count", dest="min_markers", type=int, default=5,
                   help="labels with fewer marker genes are not annotated (left Unresolved) [5]")
    g.add_argument("--no-specificity", action="store_true", help="leave out the per-gene specificity")
    g.add_argument("--no-sample-markers", action="store_true",
                   help="Multi-sample dataset: leave out the marker genes per Sample")
    g.add_argument("--batch-size", "--max-factors-per-call", dest="batch_size", type=int, default=0,
                   help="labels per request; 0 = all in one [0]")
    g.add_argument("--sample-source", choices=E.SAMPLE_SOURCES, default="auto",
                   help="per-Sample profiles of a Multi-sample dataset: pixel, pmtiles or auto [auto]")
    call_cmd.add_call_args(p, extensions=False)
    a = p.add_argument_group("apply")
    a.add_argument("--names-out", metavar="TSV",
                   help="Names table to merge the new names into as DRAFT rows (see `annotate apply --names-out`)")
    a.add_argument("--title", help="report title (default: '<dataset> · <layer> factor annotation')")
    a.add_argument("--allow-errors", action="store_true",
                   help="write the outputs even with validation errors (never with --names-out)")
    p.set_defaults(func=run)


def _sub_args(register_fn, argv):
    """Parse argv with a subcommand's own parser, so every option it has keeps its default."""
    parser = argparse.ArgumentParser(add_help=False)
    register_fn(parser.add_subparsers())
    return parser.parse_args(argv)


def evidence_args(args):
    ns = _sub_args(evidence_cmd.register, ["evidence", "--layer", args.layer, "--out", str(args.out)])
    for k in EVIDENCE_KEYS:
        if hasattr(args, k):
            setattr(ns, k, getattr(args, k))
    ns.no_extensions = True
    return ns


def apply_args(args, files, annotator):
    ns = _sub_args(apply_cmd.register, ["apply", *files, "--annotator", stripped(annotator)])
    ns.names_out, ns.title, ns.allow_errors = args.names_out, args.title, args.allow_errors
    return ns


def run(args):
    if not args.api:
        raise UserFixableError(
            "`annotate run` sends the evidence to the Claude API: pass --api to confirm API mode (needs "
            "ANTHROPIC_API_KEY). Agent mode needs no key: `cartoagent annotate evidence`, the Claude Code agent "
            "writes the annotations JSON, then `cartoagent annotate apply`")
    from cartoagent import tools
    if not tools.is_dry_run() and not args.report_only:
        llm.check_api_ready()                     # before any work, as cartloader does
    evi = evidence_cmd.run(evidence_args(args))
    if evi.get("dry_run"):
        echo("dry run: the evidence would be sent to the Claude API "
             f"({args.model_name}, effort {args.effort}) and applied; nothing written")
        return {"dry_run": True, "evidence": evi, "model_name": args.model_name, "effort": args.effort}
    if not evi.get("batches"):
        raise UserFixableError(f"{evi.get('next')}")
    res = call_cmd.call(f"{args.out}.evidence.json", model_name=args.model_name, effort=args.effort,
                        max_output_tokens=args.max_output_tokens, threads=args.api_threads,
                        no_fallbacks=args.no_fallbacks, no_reuse=args.no_reuse, report_only=args.report_only)
    call_cmd.echo_result(res)
    applied = apply_cmd.run(apply_args(args, res["annotations"], res["annotator"]))
    return {"dataset": applied.get("dataset"), "sample": applied.get("sample"), "layer": applied.get("layer"),
            "evidence": res["evidence"], "annotations": res["annotations"], "annotator": res["annotator"],
            "prompt_source": res["prompt_source"], "usage": res["usage"], "calls": res["calls"],
            "call_provenance": res["provenance"], "status": applied.get("status"), "issues": applied.get("issues"),
            "names_out": applied.get("names_out"), "report": applied.get("report"),
            "outputs": evi.get("outputs", []) + res["annotations"] + applied.get("outputs", []),
            "provenance": applied.get("provenance"), "next": applied.get("next")}
