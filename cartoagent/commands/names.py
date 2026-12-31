"""`cartoagent names show | approve | reject | check | export | merge | release`: the Runbook's Names tables and
labels stores.

A Names table (names/<alias>.<model>.tsv: K name status evidence_top_genes evidence_source note) names the labels
of one Model; runbook.yaml `names:` wires it in, and every command then shows its approved names (draft rows only
with --draft-names). `approve` and `reject` record the user's decision; run them only on the user's word.
`release` writes a versioned Label release of a labels store as a local folder (cartoagent.annotate.nametable).
"""

import logging
import os
from pathlib import Path

from cartoagent import cli, labels as L, names as N
from cartoagent.cli import add_dataset_args, echo
from cartoagent.dataset import canonical_layer_id, open_from_args
from cartoagent.errors import UserFixableError


def _location(value):
    from cartoagent import runbook as rbmod
    return rbmod.validate_location(value)

log = logging.getLogger("cartoagent")


# ---------------------------------------------------------------- show

def cmd_show(args):
    ds = open_from_args(args)
    layer = args.layer or ds.model
    if layer is None:
        ds.entry(None)   # several models: AmbiguousError with the choices
    lid = canonical_layer_id(layer)
    src = ds.name_sources(lid)
    cat = ds.catalog_aliases(lid)
    rows = [{"K": k, "name": name, "source": source, "status": status,
             "catalog_alias": cat["alias"].get(k), "ai_alias": cat["alias_ai"].get(k)}
            for k, (name, source, status) in sorted(src.items())]
    table = N.runbook_table(ds, lid)
    summ = ds.names_summary().get(lid, {})
    echo(f"names     {ds.name}   sample {ds.sample}   layer {lid}"
         + (f"   Names table {table}" if table else "   (no Runbook Names table)")
         + ("   DRAFT NAMES APPLIED" if summ.get("draft_used") else ""))
    echo(f"  {'K':>3}  {'name':<36} {'source':<14} {'status':<10} {'catalog alias':<24} AI alias")
    for r in rows:
        echo(f"  {r['K']:>3}  {r['name'][:36]:<36} {r['source']:<14} {r['status'] or '-':<10} "
             f"{(r['catalog_alias'] or '-')[:24]:<24} {r['ai_alias'] or '-'}")
    return {"dataset": ds.name, "sample": ds.sample, "layer": lid, "table": str(table) if table else None,
            "draft_names": ds.draft_names, "summary": summ, "rows": rows}


# ---------------------------------------------------------------- approve / reject

def _decide(args, status):
    tsv = Path(args.table)
    if not tsv.is_file():
        raise UserFixableError(f"no Names table {tsv}")
    ks = "all" if getattr(args, "all", False) else args.k
    if ks is None:
        raise UserFixableError("pass --k K[,K..]" + (" or --all" if status == "approved" else ""))
    use_store = status == "approved" and not args.no_store
    # first the table-only checks (unknown K, empty name ...), so a bad request refuses before the store is touched
    planned, names = N.plan_status(tsv, ks, status, args.by, recorded={} if use_store else None)
    sp = st = None
    if use_store:
        # the store must be of the current build (a refitted model refuses); a new store records the rows
        # already approved in the table first
        sp, st = N.ensure_store(tsv)
        planned, names = N.plan_status(tsv, planned, status, args.by, recorded=L.current(st, "factor"))
        missing = [k for k in planned if str(k) not in L.valid_ids(st).get("factor", set())]
        if missing:
            raise UserFixableError(f"{sp}: K {missing} not among its factor ids (another model or K?)")
    current = {r["K"]: r["status"] for r in N.parse(tsv)[0]}
    edit = [k for k in planned if current.get(k) != status]
    if edit:
        N.set_status(tsv, edit, status, args.by, note=args.note)
    res = {"table": str(tsv), "status": status, "by": args.by, "K": planned, "names": names, "store": None,
           "recorded_only": [k for k in planned if k not in edit]}
    if sp is not None:
        n = L.next_pass(st)
        ev = f"{status} by {args.by}" + (f": {args.note}" if args.note else "")
        L.merge(sp, {"factor": {str(k): {"label": names[k], "confidence": "approved", "evidence": ev}
                                for k in planned}}, n, by=args.by, source=f"names {status[:-1]}",
                build=st["build"])
        res.update(store=str(sp), **{"pass": n})
    echo(f"{tsv}: {status} K {N._ranges(planned)} by {args.by}" + (f"; labels store {sp} pass {res['pass']}"
                                                                    if sp is not None else ""))
    if res["recorded_only"]:
        echo(f"  K {N._ranges(res['recorded_only'])} were already approved in the table: recorded in the labels "
             "store only")
    for k in planned:
        echo(f"  {k:>3}  {names[k]}")
    return res


def cmd_approve(args):
    return _decide(args, "approved")


def cmd_reject(args):
    args.all = False
    args.no_store = True
    return _decide(args, "rejected")


# ---------------------------------------------------------------- check

def cmd_check(args):
    from cartoagent import runbook as rbmod
    name = (args.runbook or os.environ.get("CARTOAGENT_RUNBOOK") or "").strip()
    here = rbmod.standing_in() if not name and not args.location else None
    if here is not None:                         # typed inside a Runbook's folder: that Runbook
        name, folder = here.name, here
    elif not name:
        raise UserFixableError("pass --runbook NAME (or set CARTOAGENT_RUNBOOK), or type the command inside "
                               "the Runbook's folder")
    else:
        _, folder = rbmod.find(name, args.location)
    issues, drafts = N.check_runbook(folder, coverage=not args.no_coverage, store=True)
    errors = [i for i in issues if i[0] == "error"]
    warnings = [i for i in issues if i[0] == "warning"]
    meta = rbmod.load_meta(folder)
    nm, _ = N.parse_names_map(meta, folder)
    tables = sorted(str(Path(p).relative_to(folder)) if str(p).startswith(str(folder)) else str(p)
                    for models in nm.values() for p in models.values())
    for level, path, msg, line in issues:
        echo(f"{level}: {path}{':' + str(line) if line else ''}: {msg}")
    if drafts:
        echo(f"DRAFT rows ({len(drafts)}): approve with `cartoagent names approve TSV --k ... --by WHO` only on "
             "the user's word")
        for d in drafts:
            echo(f"  {d['table']}  K {d['K']:>3}  {d['name']}")
    echo(f"{name}: {len(tables)} Names table(s), {len(errors)} error(s), {len(warnings)} warning(s), "
         f"{len(drafts)} DRAFT row(s)")
    res = {"runbook": name, "path": str(folder), "tables": tables, "ok": not errors,
           "errors": [_issue(i) for i in errors], "warnings": [_issue(i) for i in warnings], "drafts": drafts}
    if errors:
        e = UserFixableError(f"runbook '{name}': {len(errors)} Names table error(s): "
                             + "; ".join(f"{i[1]}: {i[2]}" for i in errors[:5]))
        e.result = res          # cli.invoke puts the full lists into the --json payload's "result"
        raise e
    return res


def _issue(i):
    return {"level": i[0], "path": i[1], "message": i[2], "line": i[3]}


# ---------------------------------------------------------------- export / merge

def cmd_export(args):
    res = N.export(args.table, args.format, args.out, draft=args.draft)
    echo(f"{res['out']}: {res['rows']} row(s) ({args.format}; a local file, nothing uploaded)"
         + (f"; left out K {N._ranges(res['left_out'])}" if res["left_out"] else "")
         + (f"; DRAFT rows K {N._ranges(res['draft_rows'])}" if res["draft_rows"] else ""))
    return res


def cmd_merge(args):
    sp = Path(args.store)
    if args.no_build_check and sp.is_file():
        build = None
        log.warning("%s: build not compared with the Catalog (--no-build-check); the labels file's own build "
                    "field is still checked", sp)
    else:
        # created when missing; an existing store must be of the current build (the Catalog is read)
        sp, st = N.ensure_store(sp)
        build = st["build"]
    cov = L.merge(sp, args.labels, args.pass_n, independent=args.independent, by=args.by,
                  source="independent check" if args.independent else "merge", build=build)
    echo(f"merged {'independent check' if args.independent else 'pass'} {args.pass_n} into {sp}: "
         + ", ".join(f"{k} {v}" for k, v in cov.items()))
    return {"store": str(sp), "pass": args.pass_n, "independent": args.independent, "coverage": cov}


# ---------------------------------------------------------------- release (Label release)

def cmd_release(args):
    from cartoagent import tools
    from cartoagent.annotate import gate as G, markerref as M, nametable as NT
    from cartoagent.commands._annotate import status as S
    sp = S.store_path(args.store)
    P, n = S.n_genes_of(args)
    persist = P.get("gate", "persist_passes", flag="--persist", default=G.PERSIST, provenance=G.PERSIST_PROVENANCE)
    ref = M.load_reference(args.ref) if args.ref else None
    parts = [M.read_partition(path, layer, genes=False)            # footprints only: hexagons and sections
             for layer, path in (M.parse_regions_arg(s) for s in args.regions)]
    srcs = {}

    def tables():                     # read only after the version, rounds and moved-label refusals
        t, s = S.gene_tables(args, sp, L.load(sp), n)
        srcs.update(s)
        return t
    dry = tools.is_dry_run()
    res = NT.release(sp, args.out, args.version, args.budget, tables, verdicts=args.verdicts, lineage=args.lineage,
                     ref=ref, allow_open=args.allow_open, persist=persist, parts=parts, sources=srcs,
                     inputs={"packets": args.packets}, gates=P.report, dry_run=dry)
    st = res["stop"]
    echo(f"GATE names release unresolved: {res['gate']['untagged']} of {res['gate']['domains']} domains untagged "
         "(counted, not listed in unresolved.tsv)")
    echo(f"Label release v{args.version} of {sp.name}: {st['message']}{' (OPEN)' if res['open'] else ''}; "
         f"unresolved {res['unresolved']}" + (" DRY-RUN: nothing written" if dry else f" -> {res['path']}"))
    for f in ([] if dry else res["files"]):
        echo(f"  {f}")
    return dict(res, store=str(sp), version=args.version, sources=srcs, gates=P.report())


# ---------------------------------------------------------------- parser

def register(subparsers):
    sub = cli.add_group(
        subparsers, "names", help="Names tables and labels stores: show, approve, reject, check, export, merge, "
                                  "release",
        description="A Names table (names/<alias>.<model>.tsv in a Runbook: K name status evidence_top_genes "
                    "evidence_source note; status draft | approved | rejected) names the labels of one Model. "
                    "Wire it in runbook.yaml `names: {<alias>: {<model>: names/<alias>.<model>.tsv}}` (key "
                    "'<alias>/<sample>' for a per-Sample cell model); every command then shows its approved names. "
                    "Precedence: --names > the Runbook's approved rows (draft rows with --draft-names) > Catalog "
                    "manual alias > Catalog AI alias > K. Each table has a labels store beside it "
                    "(<alias>.<model>.labels.json) holding every naming pass; `release` writes a versioned Label "
                    "release of it as a local folder.")

    p = sub.add_parser("show", help="the names a layer shows, with their source and label status",
                       description="K, name, source (override | runbook | catalog_alias | alias_ai | K), status, "
                                   "the Catalog's manual alias and its AI alias for one layer.")
    add_dataset_args(p, roi=False, positional=True)
    p.add_argument("--layer", "-l", type=cli.stripped, help="layer (default: the model), e.g. xeniumranger-cell")
    p.set_defaults(func=cmd_show)

    for verb, status in (("approve", "approved"), ("reject", "rejected")):
        p = sub.add_parser(
            verb, help=f"mark rows {status} (run only on the user's word)",
            description=f"Set status {status} on the named rows of a Names table and append '{status} <date> by "
                        "<who>[: note]' to their note. Run this only when the user has said so. Other rows are "
                        "never touched."
                        + (" Approving also writes a human pass into the matching labels store "
                           "(names/<alias>.<model>.labels.json; created from the Runbook's Dataset when missing, "
                           "first recording the rows already approved). A store of another build (a refitted "
                           "model) refuses. A row already approved but missing from the store is recorded there "
                           "and the table is left as it is." if verb == "approve" else ""))
        p.add_argument("table", metavar="TSV", help="the Names table, e.g. personal/<name>/names/"
                                                     "<alias>.<model>.tsv")
        if verb == "approve":
            g = p.add_mutually_exclusive_group(required=True)
            g.add_argument("--k", help="comma list of label numbers (ranges allowed: 0,3,5-7)")
            g.add_argument("--all", action="store_true", help="every draft row")
            p.add_argument("--no-store", action="store_true",
                           help="do not write the labels store (e.g. offline); `names check` then reports the "
                                "approvals missing from it")
        else:
            p.add_argument("--k", required=True, help="comma list of label numbers (ranges allowed)")
        p.add_argument("--by", required=True, type=cli.stripped, help="who decided (the user's name)")
        p.add_argument("--note", help="why (recorded in the row's note and the labels store)")
        p.set_defaults(func=cmd_approve if verb == "approve" else cmd_reject)

    p = sub.add_parser("check", help="check a Runbook's Names tables: coverage, columns, status, labels store, "
                                     "DRAFT rows",
                       description="Check the Names tables of a Runbook: every runbook.yaml `names:` path exists; "
                                   "columns and status values; no duplicate K; every K of the model covered (when "
                                   "the Catalog can be read); each labels store is of the current build and agrees "
                                   "with the approved rows. Lists the rows still DRAFT. Exit 4 on errors; with "
                                   "--json the full errors, warnings and drafts lists are in \"result\" either way.")
    p.add_argument("--runbook", type=cli.stripped, help="Runbook name (default: $CARTOAGENT_RUNBOOK, else the Runbook the current folder lies in)")
    p.add_argument("--location", type=_location, metavar="WHERE",
                   help="which copy: private (personal or group), personal, group, group:<repo> or public "
                        "(default: the private one, then public)")
    p.add_argument("--no-coverage", action="store_true",
                   help="skip the checks that read the Catalogs (K coverage, labels store build)")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("export", help="write a Names table as a local alias file (CartoScope or cartloader format)",
                       description="Write the approved rows of a Names table (draft rows too with --draft) as a "
                                   "local alias file: cartoscope-alias (index alias: CartoScope's Upload Alias "
                                   "input) or cartloader-alias (Name Alias: cartloader's manual alias table). "
                                   "Rejected rows are left out. Nothing is uploaded.")
    p.add_argument("table", metavar="TSV", help="the Names table")
    p.add_argument("--format", required=True, choices=sorted(N.EXPORT_FORMATS))
    p.add_argument("--out", "-o", required=True, help="output file (local)")
    p.add_argument("--draft", action="store_true", help="also export draft rows (say 'draft names' wherever used)")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("merge", help="merge a labels or notes file into a labels store as one pass",
                       description="Merge a labels file ({labels: {kind: {id: label or {label, confidence, "
                                   "evidence}}}}, a notes file, or a bare {kind: {id: ...}}) into a labels store "
                                   "as pass N. Unknown kinds or ids, empty labels, a store or file of another build "
                                   "than the current Catalog (a refitted model) and a pass number that does not "
                                   "increase refuse (exit 4) and nothing is written. --independent "
                                   "records the file as an independent check that never changes the labels.")
    p.add_argument("store", metavar="STORE", help="the labels store, names/<alias>.<model>.labels.json (created "
                                                  "from the Runbook's Dataset when missing)")
    p.add_argument("--labels", required=True, help="labels or notes JSON file")
    p.add_argument("--pass", dest="pass_n", type=int, required=True, help="pass number (must increase)")
    p.add_argument("--independent", action="store_true",
                   help="an independent check (an annotator that saw none of the passes): recorded under checks")
    p.add_argument("--by", type=cli.stripped, help="who made the pass (recorded)")
    p.add_argument("--no-build-check", action="store_true",
                   help="do not compare an existing store's build with the Catalog (offline, or a store outside a "
                        "Runbook); a refitted model then goes unnoticed, so use it only when the Catalog cannot be "
                        "read")
    p.set_defaults(func=cmd_merge)

    from cartoagent.commands._annotate import status as S
    p = sub.add_parser(
        "release", help="write a versioned Label release of a labels store (local release_vN/ folder)",
        description="Write DIR/release_v<N>/: a copy of the labels store (history included), the Names table and "
                    "the lineage beside it when present, label_status.json (support, lights and Label status per "
                    "factor, as `annotate status`), region_labels.json (region and domain labels, with hexagons "
                    "and sections from --regions), ref_diff.json (with --ref; a proposal), unresolved.tsv (what is "
                    "still open: provisional or unknown names, red home tiers, stale or unlabelled items, terms the "
                    "anatomy gate contradicted in --persist passes) and provenance.json (every input with its "
                    "sha256, the rounds ledger, the stop decision). Refused (exit 4, nothing written) when the "
                    "version exists, when no round is recorded, while the stop rule says continue (unless "
                    "--allow-open, which records an open release), and when the labels, stale items, build or "
                    "lineage moved since the last `annotate round`. A Label release is a local folder: nothing is "
                    "uploaded or published, and draft names stay draft in it.")
    p.add_argument("store", metavar="STORE", help="the Labels store (names/<alias>[.<sample>].<model>.labels.json)")
    p.add_argument("--version", type=int, required=True, help="the release version N (>= 1; never overwritten)")
    p.add_argument("--budget", type=int, required=True,
                   help="the round budget of the stop rule (the user's choice), as given to `annotate stop`")
    p.add_argument("--allow-open", action="store_true",
                   help="release although the stop rule says continue (recorded as an open release)")
    S.add_evidence_args(p)
    p.add_argument("--regions", action="append", default=[], metavar="[LAYER=]PARTITION.geojson|TISSUE_RUN",
                   help="the partitions of the store's region kinds (a partition GeoJSON, or a finished "
                        "`tissue-domains run`: its folder or config.json, as given to `annotate packets`): adds "
                        "hexagons and sections to region_labels.json. Repeatable")
    p.add_argument("--persist", type=int, default=None,
                   help="list a term the anatomy gate contradicted in this many distinct passes (default 2, "
                        "INHERITED from the earlier anatomy_gate.persist_passes, as `annotate gate run`; or "
                        "gate.persist_passes in --params)")
    p.add_argument("--out", "-o", required=True, help="output folder (local); the release is DIR/release_v<N>/")
    p.set_defaults(func=cmd_release)
