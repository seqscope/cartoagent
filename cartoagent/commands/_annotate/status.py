"""`cartoagent annotate status | round | stop`: label support and lights, the rounds ledger and the stop rule.

    cartoagent annotate status STORE [--packets PACKETS.json | -d DATASET] [--ref REF.tsv]
        [--verdicts PAIR_VERDICTS.tsv] [--lineage FILE] -o DIR
    cartoagent annotate round STORE --round N [--lineage FILE]
    cartoagent annotate stop STORE --budget B [--fail-if-continue]

STORE is a Labels store (names/<alias>[.<sample>].<model>.labels.json). `status` judges every factor's name
against its top and specific genes (supported or provisional, with reasons), gives its home / abroad lights from a
home-check verdict table (grey, not measured, without one) and its Label status from the Names table, side by side;
with a Marker reference it also writes the proposed reference diff. `round` records a snapshot of the store's labels
in <stem>.rounds.json beside it; `stop` applies the stop rule to the last two rounds. The Label release itself is
`cartoagent names release`. All outputs are local files (cartoagent.annotate.nametable).
"""

from pathlib import Path

from cartoagent import labels as L, names as N, params, tools
from cartoagent.annotate import markerref as M, nametable as NT
from cartoagent.cli import echo, stripped
from cartoagent.errors import UserFixableError


def store_path(p):
    p = Path(p)
    if not p.name.endswith(".labels.json"):
        raise UserFixableError(f"{p}: a Labels store is named <alias>[.<sample>].<model>.labels.json")
    if not p.is_file():
        raise UserFixableError(f"{p}: no Labels store (it is created by `names approve`, `annotate packets` or "
                               "`annotate apply`)")
    return p


def gene_tables(args, sp, st, n_genes):
    """(tables, sources) of the store's factors: from --packets (the genes the annotator was shown), else from the
    Catalog of the store's Dataset (-d, else the Runbook Alias of the store), whose build must be the store's."""
    if getattr(args, "packets", None):
        tables, src = NT.tables_from_packets(args.packets, st)
        return tables, {"genes": src, "packets": str(Path(args.packets).resolve())}
    loc = N.locate(sp)
    if getattr(args, "dataset", None):
        from cartoagent.dataset import open_from_args
        ds = open_from_args(args, model=None)
    else:
        ds = N.open_located(loc)
    model = loc["model"]
    build = L.build_key(ds, model)
    if st.get("build") != build:
        raise UserFixableError(f"{sp}: build {st.get('build')!r}, the Catalog's current build is {build!r}: the "
                               "model was refitted or the Dataset changed, so its ids may mean other factors")
    tables, spec_src = M.gene_tables(ds.model_matrix(model), ds.de(model), n_genes)
    return tables, {"dataset": ds.id, "sample": ds.sample, "model": model, "top_genes": "model matrix share",
                    "specific_genes": spec_src}


def add_evidence_args(p):
    """Options shared by `annotate status` and `names release`: where the gene tables, the verdicts, the Marker
    reference and the lineage come from."""
    g = p.add_argument_group("gene evidence (default: the Catalog of the Runbook Alias the store's file name gives)")
    g.add_argument("--packets", help="an `annotate packets` file of this store: judge names on the genes the "
                                     "annotator was shown (reads no Catalog)")
    g.add_argument("--dataset", "-d", type=stripped, help="the Dataset of the store (Alias, CartoStore id, Catalog "
                                                          "path or URL)")
    g.add_argument("--sample", "-s", type=stripped, help="Sample of a Multi-sample dataset")
    g.add_argument("--runbook", type=stripped, help="Runbook whose Aliases name Datasets")
    g.add_argument("--genes", type=int, default=None,
                   help="top and specific genes per label when read from the Catalog (default 12, INHERITED from "
                        "the earlier annotview k_top, as `annotate packets`; or markerref.gene_count in --params)")
    p.add_argument("--ref", help="the Marker reference (.tsv or .json): also write the proposed reference diff")
    p.add_argument("--verdicts", help="the home check's pair_verdicts table (factor bed verdict [presence_v1] "
                                      "enrichment residency): home and abroad lights. Without it every light is "
                                      "grey (not measured)")
    p.add_argument("--lineage", help="the lineage of combine and sub-factorize ops (default: <stem>.lineage.json "
                                     "beside the store; a file given here must exist)")
    params.add_params_arg(p)


def n_genes_of(args):
    P = params.from_args(args)
    return P, P.get("markerref", "gene_count", flag="--genes", default=M.GENE_COUNT, provenance=M.GENES_PROVENANCE)


# ---------------------------------------------------------------- status

def cmd_status(args):
    sp = store_path(args.store)
    st = L.load(sp)
    P, n = n_genes_of(args)
    ref = M.load_reference(args.ref) if args.ref else None
    tables, sources = gene_tables(args, sp, st, n)
    doc = NT.status_doc(sp, tables, verdicts=args.verdicts, lineage=args.lineage, sources=sources)
    diff = NT.ref_diff(doc, ref) if ref is not None else None
    out = Path(args.out)
    written = [] if tools.is_dry_run() else NT.write_status(out, doc, diff)
    if written:
        tools.write_provenance(str(out / "label_status"),
                               inputs={**{k: v for k, v in doc["inputs"].items()},
                                       **({"marker_reference": {"path": ref["path"], "sha256": ref["sha256"]}}
                                          if ref else {}), **sources},
                               outputs=written, params={"gates": P.report()})
    c = doc["counts"]
    echo(f"label status {sp.name} build {doc['build']}: support {c['support']}; light {c['light']} "
         f"({doc['home_check']}); label status {c['label_status']}")
    echo(f"  {'key':<24} {'name':<30} {'support':<12} {'light':<6} {'label status':<13} reasons")
    for e in doc["entries"]:
        echo(f"  {e['key'][:24]:<24} {(e['name'] or '-')[:30]:<30} {e['support']:<12} {e['light']:<6} "
             f"{e['label_status'] or '-':<13} {'; '.join(e['reasons'])}")
    if diff is not None:
        echo(f"ref diff (a proposal; the Marker reference is unchanged): new {len(diff['new'])}, renamed "
             f"{len(diff['renamed'])}, unsupported {len(diff['unsupported'])}, markers {len(diff['markers'])}, "
             f"conflicts {len(diff['conflicts'])}")
    for p in written:
        echo(str(p))
    return {"store": str(sp), "name": doc["name"], "build": doc["build"], "counts": c,
            "home_check": doc["home_check"], "outputs": [str(p) for p in written], "dry_run": tools.is_dry_run(),
            "entries": [{k: e[k] for k in ("key", "name", "support", "reasons", "light", "label_status")}
                        for e in doc["entries"]],
            "ref_diff": None if diff is None else {k: len(diff[k]) for k in ("new", "renamed", "unsupported",
                                                                             "markers", "conflicts")},
            "gates": P.report()}


# ---------------------------------------------------------------- round / stop

def cmd_round(args):
    sp = store_path(args.store)
    if tools.is_dry_run():
        s = NT.snapshot(sp, args.lineage)
        echo(f"dry-run: round {args.round_no} would record {sum(len(v) for v in s['labels'].values())} label(s), "
             f"{s['n_stale']} stale")
        return {"store": str(sp), "round": args.round_no, "dry_run": True, "n_stale": s["n_stale"]}
    s, p = NT.record_round(sp, args.round_no, args.lineage)
    echo(f"round {args.round_no} of {sp.name}: build {s['build']}, labels "
         f"{ {k: len(v) for k, v in s['labels'].items()} }, stale {s['n_stale']}, max pass {s['max_pass']} -> {p}")
    return {"store": str(sp), "round": args.round_no, "ledger": str(p), "build": s["build"],
            "labels": {k: len(v) for k, v in s["labels"].items()}, "n_stale": s["n_stale"], "stale": s["stale"],
            "unlabelled": s["unlabelled"], "max_pass": s["max_pass"], "lineage": s["lineage"], "dry_run": False}


def cmd_stop(args):
    sp = store_path(args.store)
    p, R = NT.load_rounds(sp)
    d = NT.stop_decision(R, args.budget)
    for kind, ids in sorted(d["changed"].items()):
        echo(f"CHANGED {kind} {', '.join(ids[:20])}{' ...' if len(ids) > 20 else ''}")
    echo(f"stop rule {sp.name}: {'STOP' if d['stop'] else 'CONTINUE'} {d['message']}")
    res = dict(d, store=str(sp), ledger=str(p))
    if args.fail_if_continue and not d["stop"]:
        e = UserFixableError(f"the stop rule says {d['message']}")
        e.result = res
        raise e
    return res


# ---------------------------------------------------------------- parser

def register(sub):
    p = sub.add_parser(
        "status", help="label support (supported / provisional), home / abroad lights and Label status per factor",
        description="Judge every factor of a Labels store: support is `supported` when its name cites genes, all "
                    "of them among its top / specific genes and at least one specific, and it is not stale, "
                    "provisional or 'unknown'; else `provisional` with every reason. Lights come from the home "
                    "check's verdict table (best own bed: green, amber, red; grey = not measured without the table) "
                    "and the Label status (draft, approved, rejected) from the Names table beside the store; the "
                    "three are reported side by side, never folded into one. Children of sub-factorize ops in the "
                    "lineage are listed as provisional. Writes DIR/label_status.json and, with --ref, "
                    "DIR/ref_diff.json: a proposed diff against the Marker reference (new terms, synonyms, markers "
                    "to add, conflicts), never written into it.")
    p.add_argument("store", metavar="STORE", help="the Labels store (names/<alias>[.<sample>].<model>.labels.json)")
    add_evidence_args(p)
    p.add_argument("--out", "-o", required=True, help="output folder (local): label_status.json, ref_diff.json")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser(
        "round", help="record this naming round's label snapshot in the rounds ledger",
        description="Append a snapshot of the store (every factor, region and domain label, the stale labels, the "
                    "unlabelled stale dependents, the lineage read and the highest pass) to <stem>.rounds.json "
                    "beside it. Rounds are numbered 0, 1, 2, ... one after the other (round 0 = the genes-only "
                    "names); any other number refuses (exit 4).")
    p.add_argument("store", metavar="STORE", help="the Labels store")
    p.add_argument("--round", dest="round_no", type=int, required=True, help="the round number (the next one)")
    p.add_argument("--lineage", help="the lineage file (default: <stem>.lineage.json beside the store); give the "
                                     "same one every round")
    p.set_defaults(func=cmd_round)

    p = sub.add_parser(
        "stop", help="the stop rule over the last two recorded rounds",
        description="Stop when no label changed between the last two rounds and nothing is stale (stable), or when "
                    "the last round has reached the budget; otherwise say why the loop continues (changed labels, "
                    "stale items, a first round, a changed build or lineage). With --fail-if-continue a 'continue' "
                    "exits 4, with the decision in the --json result.")
    p.add_argument("store", metavar="STORE", help="the Labels store")
    p.add_argument("--budget", type=int, required=True,
                   help="the round budget (the user's choice): stop once round B is recorded (round 0 plus B rounds)")
    p.add_argument("--fail-if-continue", action="store_true", help="exit 4 when the rule says continue")
    p.set_defaults(func=cmd_stop)
