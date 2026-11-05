"""`cartoagent annotate combine`: one parent label over several factors; their dependents are marked stale.

    cartoagent annotate combine STORE -k 3,7 --label TEXT --pass N [--regions [LAYER=]PARTITION.geojson|TISSUE_RUN ...]
        [--note TEXT] [--min-share 0] [--lineage FILE] [--by WHO] [--dry-run]

The parent label is the user's choice: run this only when the user asked for these factors to be read as one. It
is bookkeeping (no fit): one pass of the Labels store sets each factor's label to the parent (history and prev keep
the old names; confidence `combined`), every region and domain that depends on those factors in the given
partitions is marked stale (its label kept until a later pass re-tags it), and the op is appended to the lineage
beside the store (<stem>.lineage.json). The Names table is not edited. cartoagent.annotate.nametable, step 8.
"""

from cartoagent import names as N, tools
from cartoagent.annotate import markerref as M, nametable as NT
from cartoagent.cli import echo, stripped
from cartoagent.commands._annotate.status import store_path


def run(args):
    sp = store_path(args.store)
    ks = N._parse_ks(args.k) if args.k else []
    parts = [M.read_partition(path, layer) for layer, path in (M.parse_regions_arg(s) for s in args.regions)]
    dry = bool(args.combine_dry_run or tools.is_dry_run())
    rec = NT.combine(sp, ks, args.label, args.pass_n, parts=parts, note=args.note or "", min_share=args.min_share,
                     lineage=args.lineage, by=args.by, dry_run=dry)
    rows = NT.table_rows(sp)
    approved = {str(k): rows[str(k)]["name"] for k in rec["factors"]
                if rows.get(str(k), {}).get("status") == "approved"}
    n_stale = {k: len(v) for k, v in rec["stale"].items()}
    echo(f"{rec['op']}: combine factors {rec['factors']} -> {rec['label']!r}; stale {n_stale or 'none'} "
         f"(unlabelled { {k: len(v) for k, v in rec['unlabelled'].items()} or 'none'})"
         + (" DRY-RUN: nothing written" if dry else f"; pass {args.pass_n} -> {sp}, lineage {rec['lineage']}"))
    for kind, ent in sorted(rec["stale"].items()):
        for i, why in ent.items():
            echo(f"  STALE {kind} {i}: {why}")
    for k, name in approved.items():
        echo(f"  note: factor {k} is approved in the Names table as {name!r}; the table is unchanged (approve the "
             "parent label there only on the user's word)")
    # no separate provenance file: the pass is recorded in the store (source, by, date) and the op, with its
    # partitions' keys, in the lineage, as `annotate packets merge` records a pass
    return {"store": str(sp), "op": rec["op"], "factors": rec["factors"], "label": rec["label"],
            "pass": args.pass_n, "previous": rec["previous"], "stale": rec["stale"],
            "unlabelled": rec["unlabelled"], "lineage": rec["lineage"], "dry_run": dry,
            "approved_in_names_table": approved}


def register(sub):
    p = sub.add_parser(
        "combine", help="one parent label over several factors (the user's choice); dependents marked stale",
        description="Set one parent label on two or more factors of a Labels store as one pass (confidence "
                    "`combined`; history and prev keep the old names). No fit is run. Every region and domain of "
                    "the given partitions that depends on those factors (a domain whose factor is one of them; a "
                    "region whose factor mix lists one at --min-share or more, or that holds such a domain) is "
                    "marked stale: its label stays until a later pass re-tags it, and the stop rule continues "
                    "while anything is stale. The op is appended to <stem>.lineage.json beside the store. A factor "
                    "already combined, a '|' in the label or note, a partition the store recorded but not given, "
                    "and a pass number that does not increase refuse (exit 4) and nothing is written. The Names "
                    "table is not edited.")
    p.add_argument("store", metavar="STORE", help="the Labels store (names/<alias>[.<sample>].<model>.labels.json)")
    p.add_argument("-k", "--k", required=True, help="the factors to combine, comma list (ranges allowed: 3,7 or "
                                                    "3-5)")
    p.add_argument("--label", required=True, type=stripped, help="the parent label (the user's choice)")
    p.add_argument("--pass", dest="pass_n", type=int, required=True, help="the pass number (must increase)")
    p.add_argument("--regions", action="append", default=[], metavar="[LAYER=]PARTITION.geojson|TISSUE_RUN",
                   help="the partition each region_<LAYER> kind of the store was cut from (as given to `annotate "
                        "packets`: a partition GeoJSON or a finished `tissue-domains run`); required for every layer "
                        "the store recorded. Repeatable")
    p.add_argument("--min-share", type=float, default=0.0,
                   help="a region depends on a factor its mix lists at this share or more [0: any listed]")
    p.add_argument("--note", type=stripped, help="why (the user's reason, kept in the evidence and the lineage)")
    p.add_argument("--lineage", help="the lineage file (default: <stem>.lineage.json beside the store)")
    p.add_argument("--by", type=stripped, help="who asked for it (recorded in the pass)")
    p.add_argument("--dry-run", dest="combine_dry_run", action="store_true",
                   help="report the op and the dependents; write nothing")
    p.set_defaults(func=run)
