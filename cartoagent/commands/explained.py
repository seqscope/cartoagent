"""`cartoagent explained`: how much of a gene's change between two groups the label composition explains.

    cartoagent explained --layer 'programs=pb/{sample}.programs.{region}.pseudobulk.tsv' --samples S1,S2,S3 \\
        --contrast edge,core --min-molecules N -o OUT
    cartoagent explained --layer 'programs=pb/{sample}.programs.pseudobulk.tsv' --sample-sheet SHEET.tsv \\
        --group-by condition --contrast control,disease --min-molecules N [--totals OUT.genes_count.tsv] -o OUT

One method for both designs: the groups are regions when the paths hold {region}, else groups of Samples from a Sample
sheet (a file, or the runbook.yaml `samples:` of the Alias given with -d). Each gene is predicted from the label
shares of a table with one fixed gene profile per label. The profiles come from the tables of the other Samples in the
two groups of the contrast; with one Sample, or with --profiles own, from all tables of these two groups. A further
--contrast does not change the profiles of another.

    explained = 1 - (log2 change left)^2 / (log2 change)^2

It is squared, like R2: when half of a log2 change is left it reads 75 %, so the log2 change left is read first. When
amounts and rates change together, the change left is too small. The formulas, all properties and the columns are in
cartoagent-lite's cartoagent_lite/explained.py, which does the work here and as a script
(docs/adr/0022-cartoagent-lite-is-the-base.md).

Outputs: OUT.explained.tsv (one row per layer and contrast, and one per Sample for regions), OUT.explained.summary.tsv
(mean and sd over the Samples), OUT.explained.genes.tsv, with --genes also OUT.explained.samples.tsv and
OUT.explained.labels.tsv, and OUT.explained.provenance.json. The numbers describe; no test is made.
"""

import logging
import math

from cartoagent import figure_commands as FC, lite as _lite, params, tools
from cartoagent.cli import add_dataset_args, add_output_args, echo, note
from cartoagent.errors import UserFixableError

log = logging.getLogger("cartoagent")

_E = _lite.load("explained", needs=("run", "pick_units", "table_files", "write_tables", "lines", "notes",
                                    "add_options"))


def register(subparsers):
    p = subparsers.add_parser(
        "explained", help="how much of the gene changes between two regions or groups of Samples the label "
                          "composition explains",
        description="Predicts each gene from the label shares of every table alone, with one gene profile per label, "
                    "and compares the log2 change between the two groups with the predicted one. The groups are "
                    "regions ({region} in the paths) or groups of Samples (a Sample sheet and --group-by). The label "
                    "profiles come from the other Samples in the two groups compared; with one Sample they come from "
                    "the tables of these two groups themselves, and the value of random labels of the same sizes is "
                    "printed beside. Read the log2 change left first: "
                    "explained = 1 - left^2 / change^2 is squared, so half of a change left reads 75 %. When amounts "
                    "and rates change together, the change left is too small. Describes; no test is made.",
        **FC.help_example("explained"))
    _E.add_options(p, "No default: it decides which genes the number is about (or explained.min_molecules in "
                      "--params)")
    _dataset_args(p)
    params.add_params_arg(p)
    add_output_args(p)
    p.set_defaults(func=run)


def _dataset_args(p):
    """-d and --runbook, only to read the groups from the Sample sheet of an Alias (--sample is hidden: every Sample
    of the sheet is used)."""
    import argparse
    g = add_dataset_args(p, model=False, roi=False, required=False, names=False)
    for a in g._group_actions:
        if a.dest == "sample":
            a.help = argparse.SUPPRESS
        elif a.dest == "dataset":
            a.help = ("instead of --sample-sheet: take the groups from the Sample sheet of this Dataset's Alias "
                      "(runbook.yaml `samples:`)")


def _dataset_groups(args):
    """{Sample: group} from the Sample sheet of the Dataset's Alias."""
    from cartoagent import dataset as dsmod
    from cartoagent.commands.de import dataset_samples
    keys = dataset_samples(args)
    return dsmod.sample_groups(dsmod.open_from_args(args, sample=keys[0]), args.group_by)


def _plain(records):
    """Records without NaN (strict JSON)."""
    return [{k: None if isinstance(v, float) and not math.isfinite(v) else v for k, v in r.items()} for r in records]


def run(args):
    from cartoagent_lite.dotplot import DotplotError
    from cartoagent_lite.samples import SamplesError
    try:
        return _run(args)
    except (_E.ExplainedError, DotplotError, SamplesError) as e:
        raise UserFixableError(str(e)) from None


def _run(args):
    layers, contrasts, genes = _E.parse_layers(args.layer), _E.parse_contrasts(args.contrast), _E.gene_list(args.genes)
    P = params.from_args(args)
    least = P.get("explained", "min_molecules", flag="--min-molecules")
    try:
        least = float(least)
    except (TypeError, ValueError):
        raise UserFixableError(f"explained.min_molecules must be a number, got {least!r}") from None
    _E.check_values(least, args.pseudocount)
    groups = None
    regions = _E.compares_regions(layers)
    if regions and args.dataset:
        raise UserFixableError("The paths have {region}, so the groups are regions; leave out -d.")
    if not regions:
        if bool(args.sample_sheet) == bool(args.dataset):
            raise UserFixableError("The paths have no {region}, so the groups are groups of Samples: give them with "
                                   "--sample-sheet FILE or with -d DATASET (one of them).")
        if args.dataset and args.group_by:
            groups = _dataset_groups(args)
    regions, units = _E.pick_units(args, layers, contrasts, groups)
    files = _E.table_files(layers, units)
    listed = [{"file": path, "layer": name, "sample": None if u.sample == _E.ALL else u.sample,
               "region" if regions else "group": u.group} for name, paths in files.items() for u, path in paths.items()]
    if tools.is_dry_run():
        for t in listed:
            echo(f"dry-run: would read {t['file']}")
        return {"dry_run": True, "tables": listed}
    res = _E.run(files, contrasts, least, args.pseudocount, args.profiles, regions, args.totals, genes, log.warning)
    out = tools.ensure_parent(args.out)
    outputs = _E.write_tables(res, out)
    inputs = {"tables": listed}
    if args.totals:
        inputs["totals"] = {"file": args.totals}
    if args.sample_sheet:
        inputs["sample_sheet"] = {"file": args.sample_sheet}
    if args.dataset:
        inputs["dataset"] = args.dataset
    said = _E.notes(res)
    pr = {"groups": "regions" if regions else "groups of Samples", "layers": dict(layers),
          "contrasts": [list(c) for c in contrasts], "samples": _E.csv(args.samples), "group_by": args.group_by,
          "samples_per_group": None if regions else {g: [u.sample for u in units if u.group == g]
                                                     for g in dict.fromkeys(u.group for u in units)},
          "min_molecules": least, "pseudocount": args.pseudocount, "profiles": args.profiles, "genes": genes,
          "gates": P.report(), "runs": res.info["runs"]}
    prov = tools.write_provenance(out, kind="explained", inputs=inputs, outputs=outputs, params=pr,
                                  notes={"direction": "contrast A_vs_B: log2 changes above 0 mean higher in B",
                                         "test": "none: these numbers describe; no test is made", "reading": said})
    for line in _E.lines(res, genes):
        echo(line)
    for text in said:
        note(text)
    for o in outputs:
        echo(str(o))
    return {"outputs": outputs, "provenance": str(prov) if prov else None, "explained": _plain(
        res.rows.to_dict("records")), "notes": said}
