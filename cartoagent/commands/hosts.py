"""`cartoagent hosts`: where a Factor's signal sits within one Layer, and which Factors carry a gene.

    cartoagent hosts DATASET -l MODEL -k K,K [--sample S|all] [--top 5] [--group NAME=K,K ..] [--roi R] -o OUT
    cartoagent hosts DATASET -l MODEL --genes G,G [--sample S|all] -o OUT

Factor mode (-k) reads the model's hexagons (molecules.load_hexes on the --source Route: a Run directory's
<s>.<m>.results.tsv.gz, or the Catalog's hexagon PMTiles, every hexagon once; the whole Sample unless --roi;
the provenance records the Route) and writes, per Sample (and ROI):
  <out>.hosts.tsv          factor name sample roi n_hex share lead lead_name fraction hex_fraction enrichment
                           lead_hexes rank: k's posterior summed by each hexagon's lead Factor (k excluded from its
                           own lead), with enrichment over the lead's own hexagon frequency (cartoagent.hosts)
  <out>.hosts.groups.tsv   with --group: factor name sample roi compartment leads n_hex mean_posterior
                           enrichment_vs_other n_hex_high signal_share
Gene mode (--genes) reads each Sample's published pixel pseudobulk (the Catalog's `post`) and writes
  <out>.gene_hosts.tsv     gene sample per10k gene_count factor name count fraction rank (every Factor with counts;
                           rank 1 and 2 are the two Factors carrying most of the gene)
plus <out>.hosts.provenance.json. Hexagons hold neighbouring cells: a host is co-location, not the same cell.
"""

import logging

from cartoagent import hosts as H, molecules as M, params, tools
from cartoagent.cli import add_dataset_args, add_output_args, echo, stripped
from cartoagent.commands.composition import num
from cartoagent.dataset import open_from_args
from cartoagent.errors import AmbiguousError, UserFixableError
from cartoagent.genestats import match_genes
from cartoagent import summaries as S
from cartoagent.summaries import parse_genes
from cartoagent.tsv import write_tsv

log = logging.getLogger("cartoagent")

DESCRIPTION = (
    "Where a Factor's signal sits within one Layer, from the model's hexagons. For Factor k, every hexagon's lead "
    "Factor is taken excluding k, and k's posterior is summed by that lead: the share of k each lead carries, and its "
    "enrichment over the lead's own hexagon frequency (1 = no more than the lead's base rate). --group NAME=K,K "
    "adds k's mean posterior in hexagons led by named groups of Factors against 'other'. --genes instead reads each "
    "Sample's published pixel pseudobulk: the gene's level per 10,000 counts and the Factors carrying its counts "
    "(a shared program absorbed by a different Factor in each Sample shows here). Hexagons hold neighbouring cells, "
    "so a host means co-location within a hexagon, not the same cell. --sample all runs every Sample of a "
    "Multi-sample dataset. Tidy TSVs plus provenance.")


def register(subparsers):
    p = subparsers.add_parser("hosts", help="which Factors host a Factor's signal (hexagons) or a gene's counts "
                                            "(pseudobulk); co-location, not same cell", description=DESCRIPTION)
    add_dataset_args(p, positional=True)
    add_output_args(p)
    p.add_argument("--layer", "-l", type=stripped, default=None,
                   help="the model (Layer id) whose Factors to read, e.g. t12-f48 (default: --model, else the "
                        "Dataset's only model)")
    p.add_argument("--factors", "-k", metavar="K,K",
                   help="Factors whose whole-signal hosts to report (hexagons)")
    p.add_argument("--genes", "-g", metavar="G1,G2|@FILE",
                   help="genes whose host Factors to report, from each Sample's pixel pseudobulk (a comma list or "
                        "@FILE). Genes not in the pseudobulk are reported and skipped")
    p.add_argument("--top", type=int, default=5,
                   help="leads / Factors shown per Factor or gene in the summary (default 5); the TSVs hold all")
    p.add_argument("--group", action="append", default=[], metavar="NAME=K,K",
                   help="a compartment: hexagons whose lead Factor (k excluded) is one of these Factors. Repeatable; "
                        "the first group listing a lead wins; every other hexagon is 'other'")
    p.add_argument("--high", type=float, default=None,
                   help="posterior at or above which a hexagon counts in n_hex_high (default 0.3, as the earlier analysis "
                        "the earlier compartments script reported it; or hosts.high_posterior in --params)")
    p.add_argument("--refresh", action="store_true", help="re-extract the hexagons even when cached")
    S.add_source_arg(p, "hexagon Route of --factors: auto (a Run directory's <s>.<m>.results.tsv.gz when it has one, "
                        "else the hexagon PMTiles), pmtiles (the Catalog route; reproduces the public numbers), fic "
                        "(the run's results only; exit 4 when unavailable). The Route taken is in the provenance "
                        "[auto]")
    params.add_params_arg(p)
    p.set_defaults(func=run)


def sample_keys(args):
    """Sample keys for --sample all (every Sample of a Multi-sample dataset), else [the --sample given]."""
    if (args.sample or "").lower() != "all":
        return [args.sample]
    try:
        ds = open_from_args(args, sample=None, model=None)
    except AmbiguousError as e:
        if not getattr(e, "needs_sample", False) or e.choices is None:
            raise
        return list(e.choices)
    return list(ds.samples)


def parse_factors(spec):
    if not spec:
        return []
    try:
        ks = [int(v) for v in str(spec).split(",") if v.strip()]
    except ValueError:
        raise UserFixableError(f"--factors {spec!r}: give integers K,K") from None
    return list(dict.fromkeys(ks))


def _open(args, sample):
    ds = open_from_args(args, sample=sample, model=None)
    mid = ds.entry(args.layer or args.model)["id"]
    return ds, mid


def _factor_units(ds, mid, factors, groups_spec, high, rois, refresh, top, source="auto"):
    """Whole-signal hosts and compartments of one Sample: (host rows, group rows, summaries, {route, source} of the
    hexagons read)."""
    K = ds.n_factors(mid)
    bad = [k for k in factors if not 0 <= k < K]
    if bad:
        raise UserFixableError(f"Factor(s) {bad} outside 0..{K - 1} of {mid}")
    groups = H.parse_groups(groups_spec, K)
    names = ds.factor_names(mid)
    hexes = M.load_hexes(ds, rois=rois or None, model=mid, refresh=refresh, source=source)
    host_rows, group_rows, summary = [], [], []
    attrs = getattr(hexes, "attrs", {})
    read = {"route": attrs.get("route"), "source": attrs.get("source")}
    if tools.is_dry_run():   # the export command is listed; nothing was read
        return host_rows, group_rows, summary, read
    if hexes is None or not len(hexes):
        log.warning("%s/%s: no hexagons for %s%s", ds.name, ds.sample, mid, " in the ROI(s)" if rois else "")
        return host_rows, group_rows, summary, read
    for roi, g in hexes.groupby("roi", sort=False):
        P = H.posterior_matrix(g)
        for k in factors:
            s, t = H.signal_hosts(P, k)
            base = {"factor": k, "name": names.get(k, str(k)), "sample": ds.sample, "roi": str(roi),
                    "n_hex": s["n_hex"], "share": s["share"]}
            for r in t.itertuples(index=False):
                host_rows.append({**base, "lead": int(r.lead), "lead_name": names.get(int(r.lead), str(r.lead)),
                                  "fraction": r.fraction, "hex_fraction": r.hex_fraction,
                                  "enrichment": r.enrichment, "lead_hexes": int(r.lead_hexes), "rank": int(r.rank)})
            summ = {**{k_: (num(v) if isinstance(v, float) else v) for k_, v in base.items()},
                    "top_leads": [{"lead": int(r.lead), "name": names.get(int(r.lead), str(r.lead)),
                                   "fraction": num(r.fraction), "enrichment": num(r.enrichment)}
                                  for r in t.head(top).itertuples(index=False)]}
            if groups:
                c = H.compartments(P, k, groups, high=high)
                for r in c.to_dict("records"):
                    group_rows.append({**{x: base[x] for x in ("factor", "name", "sample", "roi")}, **r})
                summ["compartments"] = [{"compartment": r["compartment"], "n_hex": r["n_hex"],
                                         "mean_posterior": num(r["mean_posterior"]),
                                         "enrichment_vs_other": num(r["enrichment_vs_other"]),
                                         "signal_share": num(r["signal_share"])} for r in c.to_dict("records")]
            summary.append(summ)
    return host_rows, group_rows, summary, read


def _gene_units(ds, mid, genes, top):
    """Gene hosts of one Sample: (rows, summaries, missing genes, pseudobulk path)."""
    path = ds.pixel_pseudobulk(mid)
    if path is None:
        raise UserFixableError(f"{ds.name}/{ds.sample}: the Catalog publishes no pixel pseudobulk (`post`) for "
                               f"{mid}; gene hosts need it")
    pb = H.read_pseudobulk(path)
    found, missing = match_genes(genes, pb.index)
    if missing:
        log.warning("%s/%s: not in the %s pseudobulk (skipped): %s", ds.name, ds.sample, mid, ", ".join(missing))
    names = ds.factor_names(mid)
    t = H.gene_hosts(pb, list(found.values()))
    t.insert(1, "sample", ds.sample)
    t.insert(t.columns.get_loc("factor") + 1, "name",
             [names.get(int(f), str(f)) if f >= 0 else "" for f in t["factor"]])
    summary = []
    for g, sub in t.groupby("gene", sort=False):
        summary.append({"gene": g, "sample": ds.sample, "per10k": num(sub["per10k"].iloc[0]),
                        "gene_count": num(sub["gene_count"].iloc[0]),
                        "hosts": [{"factor": int(r.factor), "name": r.name, "fraction": num(r.fraction)}
                                  for r in sub[sub["rank"] > 0].head(top).itertuples(index=False)]})
    return t.to_dict("records"), summary, missing, str(path)


def run(args):
    import pandas as pd
    factors = parse_factors(args.factors)
    genes = parse_genes(args.genes)
    if not factors and not genes:
        raise UserFixableError("give --factors K,K (Factor hosts from hexagons) and/or --genes G,G (gene hosts)")
    if args.group and not factors:
        raise UserFixableError("--group applies to Factor hosts: add --factors")
    if args.top < 1:
        raise UserFixableError(f"--top must be >= 1, got {args.top}")
    P = params.from_args(args)
    high = None
    if factors and args.group:
        high = float(P.get("hosts", "high_posterior", flag="--high", default=0.3,
                           provenance="INHERITED: the earlier compartments script n_hex_ge_0.3 column"))
    if args.roi and genes and not factors:
        log.warning("--roi does not apply to gene hosts (the Catalog's pseudobulk covers the whole Sample)")
    host_rows, group_rows, gene_rows = [], [], []
    summary = {"factors": [], "genes": []}
    missing, inputs = {}, {"dataset": None, "samples": [], "pseudobulk": {}, "hexagons": {}, "route": None}
    mid, name, records, routes = None, None, {}, {}
    for key in sample_keys(args):
        ds, mid = _open(args, key)
        name = ds.name
        inputs["samples"].append(ds.sample)
        route = None
        if factors:
            hr, gr, sm, read = _factor_units(ds, mid, factors, args.group, high, args.roi, args.refresh, args.top,
                                             source=args.source)
            host_rows += hr
            group_rows += gr
            summary["factors"] += sm
            route = read["route"]
            routes[ds.sample] = route
            inputs["hexagons"][ds.sample] = read["source"] or str(ds.hex_pmtiles(mid))
        if genes and not tools.is_dry_run():   # gene mode reads a published table: no tool command to list
            rows, sm, miss, path = _gene_units(ds, mid, genes, args.top)
            gene_rows += rows
            summary["genes"] += sm
            inputs["pseudobulk"][ds.sample] = path
            if miss:
                missing[ds.sample] = miss
        records[ds.sample] = S.dataset_record(ds, route)   # after the reads: the run files they used
    inputs["dataset"] = next(iter(records.values())) if len(records) == 1 else records
    rset = set(routes.values())
    inputs["route"] = rset.pop() if len(rset) == 1 else (routes or None)
    if tools.is_dry_run():   # list the commands; write no TSV or provenance (a real result may sit at --out)
        return {"dry_run": True, "dataset": name, "samples": inputs["samples"], "model": mid,
                "factors": factors, "genes": genes, "commands": tools.commands_run()}
    if genes and not gene_rows:
        raise UserFixableError(f"none of the genes {', '.join(genes)} is in the {mid} pseudobulk")
    out = tools.ensure_parent(args.out)
    outputs = []
    if factors:
        cols = ["factor", "name", "sample", "roi", "n_hex", "share", "lead", "lead_name", "fraction", "hex_fraction",
                "enrichment", "lead_hexes", "rank"]
        outputs.append(write_tsv(pd.DataFrame(host_rows, columns=cols), f"{out}.hosts.tsv"))
        if args.group:
            gcols = ["factor", "name", "sample", "roi", "compartment", "leads", "n_hex", "mean_posterior",
                     "enrichment_vs_other", "n_hex_high", "signal_share"]
            outputs.append(write_tsv(pd.DataFrame(group_rows, columns=gcols), f"{out}.hosts.groups.tsv"))
    if genes:
        gcols = ["gene", "sample", "per10k", "gene_count", "factor", "name", "count", "fraction", "rank"]
        outputs.append(write_tsv(pd.DataFrame(gene_rows, columns=gcols), f"{out}.gene_hosts.tsv"))
    _echo(mid, summary, args.top)
    par = {"model": mid, "factors": factors, "genes": genes, "groups": args.group, "top": args.top,
           "rois": [str(r) for r in args.roi], "gates": P.report()}
    prov = tools.write_provenance(out, kind="hosts", inputs=inputs, outputs=outputs, params=par,
                                  notes={"missing_genes": missing,
                                         "reading": "hexagons hold neighbouring cells: hosts are co-location within "
                                                    "a hexagon, not the same cell"})
    for o in outputs:
        echo(str(o))
    return {"dataset": name, "samples": inputs["samples"], "model": mid, "factors": factors, "route": inputs["route"],
            "genes": genes, "missing_genes": missing, "summary": summary, "gates": P.report(),
            "outputs": [str(o) for o in outputs], "provenance": str(prov) if prov else None,
            "note": "co-location within hexagons, not the same cell"}


def _echo(mid, summary, top):
    for s in summary["factors"]:
        roi = f" [{s['roi']}]" if s["roi"] != "all" else ""
        share = f"{100 * s['share']:.2f}%" if s["share"] is not None else "NA"
        leads = ", ".join(f"{d['lead']} {d['name']} {100 * (d['fraction'] or 0):.0f}%/"
                          f"{d['enrichment'] if d['enrichment'] is not None else float('nan'):.1f}x"
                          for d in s["top_leads"][:top])
        echo(f"{mid} F{s['factor']} {s['name']}  sample {s['sample']}{roi}: share {share} of {s['n_hex']} hexagons; "
             f"hosts {leads}")
        for c in s.get("compartments", []):
            enr = c["enrichment_vs_other"]
            echo(f"    {c['compartment']:<14} n_hex {c['n_hex']:>7}  mean {c['mean_posterior'] or 0:.4f}  "
                 f"{'NA' if enr is None else f'{enr:.2f}x'} vs other  signal {100 * (c['signal_share'] or 0):.0f}%")
    for s in summary["genes"]:
        hosts = ", ".join(f"{d['factor']} {d['name']} {100 * (d['fraction'] or 0):.0f}%" for d in s["hosts"][:2])
        echo(f"{s['gene']}  sample {s['sample']}: {s['per10k']} per 10k; carried by {hosts or '(no counts)'}")
