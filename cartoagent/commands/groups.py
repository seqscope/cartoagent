"""`cartoagent groups draft|show`: label groups that make the labels of different layers comparable.

draft  writes a groups file (cartoagent/groups.py) from label names + regex rules:
         cartoagent groups draft -d DATASET -l xeniumranger-cell,t12-f48 \\
            --rule "Podocyte=POD|podocyte" --rule "xeniumranger-cell:Mix=^Other$" --fallback All_Other -o OUT
       -> OUT.groups.tsv (or OUT itself when it ends in .tsv). Each rule is [LAYER:]GROUP=REGEX, searched
       case-insensitively in the label name and in 'K:name'; the first matching rule wins and rule order is
       group order. Every matched label gets an explicit `layer K group name` row, then `layer * <fallback>`
       per layer. Hand-edit the file afterwards (colours, order, background, moves), then check it with `show`.
show   resolves a groups file against a Dataset's layers: one row per (layer, K) with its group (printed, or
       written to OUT.groups.resolved.tsv), and a per-group summary.

Label names come from the Catalog (manual alias > AI alias > K); they stay DRAFT until the user approves them,
and so does a drafted grouping.
"""

import logging
from pathlib import Path

import pandas as pd

from cartoagent import groups as G, layers as laymod, tools
from cartoagent.cli import add_dataset_args, add_group, echo
from cartoagent.dataset import open_from_args
from cartoagent.errors import UserFixableError
from cartoagent.tsv import write_tsv

log = logging.getLogger("cartoagent")


def register(subparsers):
    sub = add_group(subparsers, "groups", help="label groups across layers: draft a groups TSV, show/check one",
                    description="Label groups map the labels of several layers (factors, cell clusters) to shared "
                                "groups, so `composition`, `crosstab` and the plots can compare them (--groups). "
                                "A groups file is a TSV with a group table (group color order background) and a "
                                "map (layer label group); see cartoagent/groups.py for the format.")

    p = sub.add_parser("draft", help="draft a groups TSV from label names and regex rules",
                       description="Draft a groups file for one Sample's layers from regex rules on the label "
                                   "names. Writes <out>.groups.tsv (or --out itself when it ends in .tsv) and its "
                                   "provenance. The draft is a starting point: show it to the user, hand-edit "
                                   "colours, order, background and moves, then check it with `groups show`.")
    add_dataset_args(p, roi=False)
    p.add_argument("--layers", "-l", required=True,
                   help="comma list of layers, e.g. xeniumranger-cell,t12-f48 (see `cartoagent info` for the "
                        "Sample's layers)")
    p.add_argument("--rule", action="append", default=[], metavar="[LAYER:]GROUP=REGEX",
                   help="repeatable, in priority order (first match wins; rule order = group order), e.g. "
                        "'Podocyte=POD|podocyte', 'xeniumranger-cell:Mix=^Other$', 'B_Cells=^13:' (one K)")
    p.add_argument("--fallback", metavar="GROUP", help="group for labels no rule matches (a background group "
                                                       "unless a rule also uses it), e.g. All_Other")
    p.add_argument("--background", default="", help="comma list of groups to mark background (besides --fallback)")
    p.add_argument("--color", action="append", default=[], metavar="GROUP=#HEX", help="group colour (repeatable)")
    p.add_argument("--no-k-match", action="store_true", help="match the regex against names only (not 'K:name')")
    p.add_argument("--out", "-o", required=True, help="output prefix (writes <out>.groups.tsv) or a .tsv path")
    p.set_defaults(func=run_draft)

    p = sub.add_parser("show", help="resolve a groups TSV against layers: (layer, K, name) -> group",
                       description="Resolve a groups file against one Sample's layers: one row per (layer, K, "
                                   "name) with its group, group_K, colour and background flag, and a per-group "
                                   "summary. Labels no rule matches are '(ungrouped)' (warned).")
    add_dataset_args(p, roi=False)
    p.add_argument("groups", metavar="GROUPS.tsv", help="the groups file to check")
    p.add_argument("--layers", "-l", required=True, help="comma list of layers")
    p.add_argument("--out", "-o", help="also write <out>.groups.resolved.tsv")
    p.set_defaults(func=run_show)


def layer_names(ds, spec):
    """{layer id: {K: name}} for every label 0..n-1 of each layer."""
    out = {}
    for ly in laymod.resolve_many(ds, spec):
        names = {int(k): v for k, v in (ly.names or {}).items()}
        n = ly.n_labels or (max(names) + 1 if names else 0)
        out[ly.id] = {k: names.get(k, str(k)) for k in range(n)}
    return out


def summary(resolved):
    """[{group, members: {layer: ['K:name', ..]}}] in group order; also echoed."""
    out = []
    for grp, g in resolved.groupby("group", sort=False):
        mem = {lid: [f"{r.K}:{r.name}" for r in h.itertuples()] for lid, h in g.groupby("layer", sort=False)}
        out.append({"group": grp, "members": mem})
        echo(f"  {grp:<22} " + " | ".join(f"{lid}: {', '.join(v)}" for lid, v in mem.items()))
    return out


def resolve_table(groups, names):
    """Resolved table layer K name group group_K color background, sorted by group then layer order then K."""
    t = pd.concat([groups.layer_table(lid, nm) for lid, nm in names.items()], ignore_index=True)
    order = list(names)
    return t.sort_values(["group_K", "layer", "K"], key=lambda s: s.map(order.index) if s.name == "layer" else s,
                         kind="stable").reset_index(drop=True)


def parse_colors(specs):
    colors = {}
    for c in specs:
        g, sep, h = c.partition("=")
        if not sep or not g.strip():
            raise UserFixableError(f"--color needs GROUP=#HEX, got {c!r}")
        colors[g.strip()] = h.strip()
    return colors


def run_draft(args):
    if not args.rule and not args.fallback:
        raise UserFixableError("give at least one --rule (or --fallback)")
    ds = open_from_args(args)
    colors = parse_colors(args.color)
    names = layer_names(ds, args.layers)
    bg = [b.strip() for b in args.background.split(",") if b.strip()]
    table, mapping, unmatched = G.draft(names, args.rule, fallback=args.fallback, background=bg, colors=colors,
                                        match_k=not args.no_k_match)
    unknown = [g for g in colors if g not in set(table["group"])]
    if unknown:
        raise UserFixableError(f"--color for group(s) not in the rules: {unknown}")
    out = Path(args.out)
    path = out if out.suffix == ".tsv" else Path(f"{out}.groups.tsv")
    if tools.is_dry_run():
        echo(f"dry-run: would write {path}")
        return {"dry_run": True, "path": str(path)}
    for lid, ks in unmatched.items():
        log.info("%s: %d label(s) matched no rule%s: %s", lid, len(ks),
                 f" -> fallback '{args.fallback}'" if args.fallback else " (ungrouped)",
                 ", ".join(f"{k}:{names[lid][k]}" for k in ks[:15]) + (" ..." if len(ks) > 15 else ""))
    comment = (f"groups drafted by `cartoagent groups draft` for {ds.name}/{ds.sample}, layers {','.join(names)}\n"
               "rules (first match wins): " + " ; ".join(args.rule) +
               (f"\nfallback: {args.fallback}" if args.fallback else "") +
               "\nDRAFT: hand-edit colours, order, background, moves; check with `cartoagent groups show`")
    tools.ensure_parent(path)
    G.write_groups(path, table, mapping, comment=comment)
    groups = G.load_groups(path)
    echo(f"groups draft  {ds.name}  sample {ds.sample}  layers {', '.join(names)}")
    summ = summary(resolve_table(groups, names))
    prov = tools.write_provenance(str(path)[:-len(".tsv")], inputs={"dataset": ds.name, "sample": ds.sample},
                                  outputs=[path], params={"layers": list(names), "rules": args.rule,
                                                          "fallback": args.fallback, "background": bg,
                                                          "colors": colors},
                                  notes={"unmatched": unmatched})
    echo(str(path))
    return {"dataset": ds.name, "sample": ds.sample, "layers": list(names), "path": str(path),
            "provenance": str(prov) if prov else None, "groups": groups.names,
            "unmatched": {lid: [{"K": k, "name": names[lid][k]} for k in ks] for lid, ks in unmatched.items()},
            "summary": summ}


def run_show(args):
    ds = open_from_args(args)
    groups = G.load_groups(args.groups)
    names = layer_names(ds, args.layers)
    t = resolve_table(groups, names)
    echo(f"groups show  {args.groups}  on {ds.name}  sample {ds.sample}")
    summ = summary(t)
    unused = [g for g in groups.names if g not in set(t["group"])]
    if unused:
        log.info("groups with no label in these layers: %s", ", ".join(unused))
    ungrouped = t[t["group"] == G.UNGROUPED]
    path = prov = None
    if args.out and tools.is_dry_run():   # a dry run writes nothing (and so no provenance either)
        echo(f"dry-run: would write {args.out}.groups.resolved.tsv")
    elif args.out:
        path = write_tsv(t, f"{tools.ensure_parent(args.out)}.groups.resolved.tsv")
        prov = tools.write_provenance(args.out, kind="groups.resolved",
                                      inputs={"dataset": ds.name, "sample": ds.sample, "groups": args.groups},
                                      outputs=[path], params={"layers": list(names)})
        echo(str(path))
    else:
        echo(t.to_csv(sep="\t", index=False).rstrip("\n"))
    return {"dataset": ds.name, "sample": ds.sample, "groups_file": args.groups, "layers": list(names),
            "path": str(path) if path else None, "provenance": str(prov) if prov else None,
            "unused_groups": unused,
            "ungrouped": [{"layer": r.layer, "K": int(r.K), "name": r.name} for r in ungrouped.itertuples()],
            "rows": [{"layer": r.layer, "K": int(r.K), "name": str(r.name), "group": r.group,
                      "group_K": int(r.group_K), "color": r.color, "background": bool(r.background)}
                     for r in t.itertuples()],
            "summary": summ}
