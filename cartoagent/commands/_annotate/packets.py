"""`cartoagent annotate packets`: evidence packets for an agent naming pass, and the merge of its proposals.

    cartoagent annotate packets STORE --ref REF.tsv --round N [--kinds factor region domain]
        [--regions [LAYER=]PARTITION.geojson|TISSUE_RUN] [--verdicts PAIR_VERDICTS.tsv] [--stage S] [--top 5]
        [--genes 12]
        -o PACKETS.json
    cartoagent annotate packets merge STORE --proposals FILE [--packets PACKETS.json] --pass N [--independent]

STORE is a Labels store (names/<alias>[.<sample>].<model>.labels.json in a Runbook; created when missing). Its
Dataset comes from the Runbook Alias the file name (or runbook.yaml `names:`) gives, or from -d. The packets list,
per label, its top and specific genes, the Marker reference terms they hit (exact hypergeometric overlap) and the
genes a name may cite; the agent writes a proposals file; `packets merge` checks it against the packets and records
it as one pass of the store (cartoagent.annotate.markerref). Names stay draft until the user approves them.
"""

from pathlib import Path

from cartoagent import cli, labels as L, names as N, params, tools
from cartoagent.annotate import markerref as M
from cartoagent.cli import echo, stripped
from cartoagent.errors import UsageError, UserFixableError

BUILD_ONLY = ("ref", "round_no", "kinds", "regions", "verdicts", "stage", "top", "genes", "out")
MERGE_ONLY = ("proposals", "packets", "pass_n")


def _open(sp, args):
    """(located store, Dataset): the Dataset from -d, else the Runbook Alias of the store."""
    loc = N.locate(sp)
    if getattr(args, "dataset", None):
        from cartoagent.dataset import open_from_args
        ds = open_from_args(args, model=None)
    else:
        ds = N.open_located(loc)
    return loc, ds


def _store_path(p):
    p = Path(p)
    if not p.name.endswith(".labels.json"):
        raise UserFixableError(f"{p}: a Labels store is named <alias>[.<sample>].<model>.labels.json")
    return p


def _approved(sp):
    """Factor ids the user approved in the Names table beside the store."""
    table = sp.with_name(sp.name[:-len(".labels.json")] + ".tsv")
    if not table.is_file():
        return set()
    rows, _ = N.parse(table)
    return {str(r["K"]) for r in rows if r.get("status") == "approved"}


def cmd_build(args, store):
    if args.round_no is None or not args.ref or not args.out:
        raise UsageError("annotate packets STORE needs --ref, --round and -o")
    if args.round_no == 0 and (args.regions or args.verdicts):
        raise M.MarkerRefError("round 0 names labels from genes only: no --regions, no --verdicts")
    P = params.from_args(args)
    top = P.get("markerref", "top_terms", flag="--top", default=M.TOP_TERMS, provenance=M.TOP_PROVENANCE)
    n_genes = P.get("markerref", "gene_count", flag="--genes", default=M.GENE_COUNT, provenance=M.GENES_PROVENANCE)
    ref = M.load_reference(args.ref)
    parts = [M.read_partition(path, layer) for layer, path in (M.parse_regions_arg(s) for s in args.regions)]
    sp = _store_path(store)
    loc, ds = _open(sp, args)
    sp, st = N.ensure_store(sp, ds=ds)
    model = loc["model"]
    matrix = ds.model_matrix(model)
    tables, spec_src = M.gene_tables(matrix, ds.de(model), n_genes)
    universe = M.read_universe(matrix)
    sources = {"dataset": ds.id, "sample": ds.sample, "model": model, "top_genes": "model matrix share",
               "specific_genes": spec_src, "universe": f"{model} model matrix genes"}
    pk, summ = M.build_packets(st, tables, ref, universe, args.round_no, top, parts=parts, verdicts=args.verdicts,
                               stage=args.stage, kinds=args.kinds, sources=sources)
    if parts:
        M.register_partitions(sp, st, parts)
        pk["build"] = L.load(sp)["build"]
    out = Path(args.out)
    L._dump(out, pk)
    prefix = str(out)[:-len(".json")] if str(out).endswith(".json") else str(out)
    tools.write_provenance(prefix, inputs={"store": str(sp), "marker_reference": ref["path"],
                                           "marker_reference_sha256": ref["sha256"],
                                           "partitions": {p["layer"]: p["path"] for p in parts},
                                           "verdicts": args.verdicts, **sources},
                           outputs=[out], params={"round": args.round_no, "kinds": args.kinds, "stage": args.stage,
                                                  "gates": P.report()})
    trunc = ", ".join(f"{k} {v['items']} of {v['of']} items ({v['hits']} hits)" for k, v in summ["truncated"].items())
    unt = summ["untestable"]
    echo(f"GATE markerref.top_terms={top} truncated: {trunc or 'no item'}; untestable terms (no positive marker on "
         f"panel, never a hit, not measured): {len(unt)} of {summ['n_terms']}"
         + (f" ({', '.join(unt[:10])}{' ...' if len(unt) > 10 else ''})" if unt else ""))
    echo(f"packets {out}: store {sp.name} build {pk['build']} round {args.round_no} items {summ['items']}")
    return {"packets": str(out), "store": str(sp), "name": pk["name"], "build": pk["build"], "round": args.round_no,
            "items": summ["items"], "truncated": summ["truncated"], "untestable": unt, "gates": P.report()}


def cmd_merge(args, store):
    if not args.proposals or args.pass_n is None:
        raise UsageError("annotate packets merge STORE needs --proposals and --pass")
    sp = _store_path(store)
    packets = args.packets
    if packets is None:
        pr = M._read(args.proposals, "proposals")
        rel = pr.get("packets") if isinstance(pr, dict) else None
        if not rel:
            raise UserFixableError("give --packets PACKETS.json (or a \"packets\" path in the proposals file)")
        packets = Path(args.proposals).parent / rel if not Path(rel).is_absolute() else Path(rel)
    _, ds = _open(sp, args)
    sp, st = N.ensure_store(sp, ds=ds)             # the store must be of the current build of the Catalog
    cov, prov = M.merge(sp, packets, args.proposals, args.pass_n, independent=args.independent, by=args.by,
                        approved=_approved(sp), build=st["build"])
    what = "independent check" if args.independent else "pass"
    echo(f"merged {what} {args.pass_n} into {sp}: " + ", ".join(f"{k} {v}" for k, v in cov.items()))
    echo(f"provisional (no cited gene): { {k: len(v) for k, v in prov.items()} or 'none'}")
    return {"store": str(sp), "pass": args.pass_n, "independent": args.independent, "coverage": cov,
            "provisional": prov, "packets": str(packets)}


def run(args):
    pos = [args.first] + ([args.second] if args.second else [])
    if pos[0] == "merge":
        if len(pos) != 2:
            raise UsageError("usage: annotate packets merge STORE --proposals FILE --pass N")
        given = [k for k in BUILD_ONLY if getattr(args, k) not in (None, [], False)]
        if given:
            raise UsageError(f"packets merge does not take {', '.join('--' + k for k in given)}")
        return cmd_merge(args, pos[1])
    if len(pos) != 1:
        raise UsageError("usage: annotate packets STORE --ref REF --round N -o PACKETS.json, or annotate packets "
                         "merge STORE --proposals FILE --pass N")
    given = [k for k in MERGE_ONLY if getattr(args, k) not in (None, [], False)]
    if given or args.independent:
        raise UsageError("--proposals, --packets, --pass and --independent belong to `annotate packets merge`")
    return cmd_build(args, pos[0])


def register(sub):
    p = sub.add_parser(
        "packets", help="write the evidence packets the annotator reads; `packets merge` records its proposals",
        description="Two forms. `annotate packets STORE --ref REF --round N -o PACKETS.json` writes the evidence "
                    "packets of one naming round for the labels of the store's Model: per label its top genes "
                    "(model-matrix share), its specific genes (the Catalog's DE), the Marker reference terms they "
                    "hit (exact hypergeometric overlap, score = -log10 p_pos + log10 p_neg) and evidence_genes, the "
                    "genes a name may cite. Round 0 is genes only (factor packets). Round >= 1 adds the current "
                    "labels, the regions and domains of --regions (a partition or a tissue-domains run), the terms "
                    "the anatomy gate rejected, "
                    "and home / abroad beds from a home-check verdict table ('not measured' without one). "
                    "`annotate packets merge STORE --proposals FILE --pass N` checks the agent's proposals against "
                    "the packets (a cited gene outside evidence_genes, a reserved confidence, an unknown kind or id, "
                    "or a factor the user approved refuse; a name citing no gene stays provisional) and records "
                    "them as one pass of the Labels store. Names stay draft until the user approves them.")
    p.add_argument("first", metavar="STORE|merge",
                   help="the Labels store (names/<alias>[.<sample>].<model>.labels.json), or `merge` followed by "
                        "the store to merge proposals")
    p.add_argument("second", nargs="?", metavar="STORE", help="the Labels store, after `merge`")
    g = p.add_argument_group("dataset (default: the Runbook Alias the store's file name gives)")
    g.add_argument("--dataset", "-d", type=stripped, help="the Dataset of the store (Alias, CartoStore id, Catalog "
                                                          "path or URL)")
    g.add_argument("--sample", "-s", type=stripped, help="Sample of a Multi-sample dataset")
    g.add_argument("--runbook", type=stripped, help="Runbook whose Aliases name Datasets")
    b = p.add_argument_group("packets")
    b.add_argument("--ref", help="the Marker reference (.tsv or .json)")
    b.add_argument("--round", dest="round_no", type=int, help="0 = genes only; >= 1 adds labels, regions, domains, "
                                                               "rejected terms and home / abroad")
    b.add_argument("--kinds", nargs="+", choices=M.KINDS, help="packets for these kinds only (round 0: factor); a "
                                                                "merge then refuses the others")
    b.add_argument("--regions", action="append", default=[], metavar="[LAYER=]PARTITION.geojson|TISSUE_RUN",
                   help="a partition GeoJSON (e.g. from `domains partition`): its classes become the regions of "
                        "kind region_<LAYER> (LAYER defaults to the file name before its first '.'), its domains the "
                        "domain kind; or a finished `tissue-domains run` (its output folder or config.json): its "
                        "stable Tissue regions become the regions (id = the bed; LAYER defaults to the run's name, "
                        "as in `annotate view build`), its small and rescued program domains the domain kind. "
                        "Repeatable, round >= 1")
    b.add_argument("--verdicts", help="the home check's pair_verdicts table (factor bed verdict [presence_v1] "
                                      "enrichment residency), round >= 1: home and abroad beds per factor")
    b.add_argument("--stage", type=float, help="the Sample's stage in the Marker reference's stage scale: flags "
                                               "terms whose window excludes it (never drops them)")
    b.add_argument("--top", type=int, default=None,
                   help="reference terms reported per item (default 5: a display count, CONVENTION; or "
                        "markerref.top_terms in --params)")
    b.add_argument("--genes", type=int, default=None,
                   help="top and specific genes listed per label (default 12, INHERITED from the earlier annotview "
                        "k_top; or markerref.gene_count in --params)")
    b.add_argument("--out", "-o", help="the packets JSON file")
    params.add_params_arg(b)
    m = p.add_argument_group("merge")
    m.add_argument("--proposals", help="the agent's proposals JSON {name, build, round, proposals: {kind: {id: "
                                       "{label, genes, term, confidence, note, sources}}}}")
    m.add_argument("--packets", help="the packets the proposals answer (default: the proposals file's "
                                     "\"packets\" path)")
    m.add_argument("--pass", dest="pass_n", type=int, help="pass number (must increase)")
    m.add_argument("--independent", action="store_true",
                   help="record as an independent check (the labels stay as they are)")
    m.add_argument("--by", type=stripped, help="who made the pass (recorded), e.g. the annotator")
    p.set_defaults(func=run)
