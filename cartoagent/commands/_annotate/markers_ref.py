"""`cartoagent annotate markers-ref check REF.tsv [-d DATASET [-s S] -m MODEL | --universe FILE]`.

Validates the user's Marker reference (cartoagent.annotate.markerref, step 1) and, with a Dataset or a universe
file, counts its markers on the Model's gene panel: positive markers off the panel and the terms that are untestable
there (no positive marker on the panel: never a hit, not measured). Nothing is written.
"""

from cartoagent import cli
from cartoagent.annotate import markerref as M
from cartoagent.cli import add_dataset_args, echo
from cartoagent.errors import UsageError


def cmd_check(args):
    ref = M.load_reference(args.reference)
    universe, source = None, None
    if args.universe and (args.dataset or args.dataset_pos):
        raise UsageError("give a Dataset (-d) or --universe, not both")
    if args.universe:
        universe, source = M.read_universe(args.universe), str(args.universe)
    elif args.dataset or args.dataset_pos:
        from cartoagent.dataset import open_from_args
        ds = open_from_args(args)
        mid = ds.entry(args.model)["id"]
        universe, source = M.read_universe(ds.model_matrix(mid)), f"{ds.name}/{ds.sample} {mid} model matrix"
    res = M.check_reference(ref, universe)
    res["universe_source"] = source
    msg = f"MARKER_REFERENCE_OK {res['terms']} terms, {res['with_parent']} with a parent"
    if universe is not None:
        unt = res["untestable"]
        msg += (f"; universe {res['universe']} genes ({source}); positive markers off panel "
                f"{res['positive_off_panel']}; untestable terms (no positive marker on panel, never a hit, not "
                f"measured) {len(unt)}" + (f": {', '.join(unt[:10])}{' ...' if len(unt) > 10 else ''}" if unt else ""))
    echo(msg)
    return res


def register(sub):
    g = cli.add_group(sub, "markers-ref", help="check the user's Marker reference (terms, markers, parents, "
                                               "synonyms, stage windows, adjacency)",
                      description="The Marker reference is a file the user supplies (TSV or JSON): one row per "
                                  "term with its parent, synonyms, positive and negative marker genes, stage "
                                  "window, location and expected neighbours. cartoagent ships none.")
    p = g.add_parser(
        "check", help="validate a Marker reference and count its markers on a Model's gene panel",
        description="Validate a Marker reference (TSV: term parent synonyms positive negative stage_min stage_max "
                    "location adjacent sources, list cells separated by ';'; or JSON {\"terms\": [...]}). Every "
                    "error is reported together and exits 4. With a Dataset and Model (or --universe), also count "
                    "the positive markers off the panel and list the untestable terms (no positive marker on the "
                    "panel: never a hit, not measured). Writes nothing.")
    p.add_argument("reference", metavar="REF", help="the Marker reference, .tsv or .json")
    add_dataset_args(p, roi=False, positional=False, required=False, cell_model=False, names=False)
    p.add_argument("--universe", help="a gene list or punkst model.tsv instead of a Dataset's model matrix")
    p.set_defaults(func=cmd_check, dataset_pos=None)
