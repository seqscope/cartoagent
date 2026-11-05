"""`cartoagent annotate reference`: project the labels of a Layer onto a single-cell reference (a local gene x cell
type TSV) and write <out>.reference.tsv: best and second type with Pearson r on gene-centred log1p CP10k profiles,
the margin, an NNLS mixture of the top types, a call on clear evidence and, for a reference split normal / disease,
the disease-minus-normal hint (cartoagent.annotate.refproj, from carto-ops-custom ms_sc_project.py).

The label profiles are the ones the evidence reads: the model matrix of a t{w}-f{n} model (shared in a Multi-sample
dataset), the cluster pseudobulk of a cell or square model, else the Layer's PMTiles pseudobulk of the Sample.
The same projection joins `annotate evidence` with --reference.

`cartoagent annotate reference build [DATASET] --census RELEASE --organism ORG --collection PREFIX
--genes catalog|FILE --out PREFIX|DIR` builds such a reference from the CELLxGENE Census (anonymous reads of the
public SOMA store, optional dependency `pip install '.[census]'`): per-cell-type pseudobulk over the genes, with the
sidecar JSON the projection reads (cartoagent.annotate.census, from carto-ops-custom ms_sc_reference.py).
"""

import argparse
import logging
import time

from cartoagent import layers as laymod, params as parmod, tools
from cartoagent.annotate import census as C, evidence as E, refproj as R, scheme as S
from cartoagent.cli import add_dataset_args, add_output_args, echo
from cartoagent.dataset import open_from_args
from cartoagent.errors import UsageError, UserFixableError

log = logging.getLogger("cartoagent")


def register(sub):
    p = sub.add_parser(
        "reference", help="project the labels of a Layer onto a single-cell reference (local gene x cell type TSV); "
                          "`reference build` makes one from the CELLxGENE Census",
        description="Which reference cell type does each label look like? Reads a local single-cell reference "
                    "(TSV: first column genes, then one column per cell type of counts or normalised expression, "
                    "not log; a type x gene table is transposed) and the label profiles of the Layer, and writes "
                    "<out>.reference.tsv: per label the best and second type by Pearson r of log1p(CP10k) profiles "
                    "centred per gene over the reference types, the margin, a non-negative least squares mixture "
                    "of the top three types, a call on clear evidence (thresholds from flags or --params; "
                    "--no-call leaves it out) and, for columns '<type> | normal' / '<type> | disease', the "
                    "disease-minus-normal hint. A sidecar <ref>.json with nuclei per type ({\"types\": {type: "
                    "{\"nuclei\": n}}}) enables --min-nuclei. The reference is a cohort, not this tissue's "
                    "donors. The projection downloads nothing. "
                    "`annotate reference build [DATASET] --census RELEASE --organism ORG --collection PREFIX --genes "
                    "catalog|FILE --out PREFIX` builds such a reference (TSV plus sidecar JSON) from the CELLxGENE "
                    "Census instead: anonymous reads of its public store, optional dependency (pip install "
                    "'.[census]'); see the 'Census build' options.")
    add_dataset_args(p, roi=False, positional=True)
    p.add_argument("build_dataset", nargs="?", metavar="DATASET", help=argparse.SUPPRESS)
    add_output_args(p)
    p.add_argument("--layer", "-l", default=None,
                   help="Layer whose labels are projected, e.g. t12-f48 or xeniumranger-cell; see `cartoagent info` "
                        "(required for the projection; for `build --genes catalog`, the model whose genes are read)")
    p.add_argument("--reference", "--ref", dest="reference", default=None, metavar="REF.tsv",
                   help="local reference table: gene x cell type (counts or normalised, not log); .tsv or .tsv.gz "
                        "(required for the projection)")
    p.add_argument("--name", dest="reference_name", default=None, metavar="NAME",
                   help="short name of the reference in the outputs (default: the file name)")
    g = p.add_argument_group("call and filters")
    g.add_argument("--min-r", type=float, default=None, help=R.HELP_R)
    g.add_argument("--min-margin", type=float, default=None, help=R.HELP_MARGIN)
    g.add_argument("--min-weight", type=float, default=None, help=R.HELP_WEIGHT)
    g.add_argument("--no-call", action="store_true",
                   help="leave out the call and basis columns (then no threshold is needed)")
    g.add_argument("--min-nuclei", type=int, default=None,
                   help=R.HELP_NUCLEI + ". With build: leave out types with fewer nuclei read (no default: every type "
                        "is kept and the sidecar records nuclei per type; carto-ops' ms_sc_reference.py used 200)")
    g.add_argument("--min-genes", type=int, default=None,
                   help=f"fewest shared genes for a projection [{R.MIN_GENES}: carto-ops' sanity floor]")
    parmod.add_params_arg(g)
    b = p.add_argument_group("Census build (annotate reference build)")
    b.add_argument("--census", default=None, metavar="RELEASE",
                   help=f"Census release, the S3 folder name (e.g. {C.SOURCE_RELEASE}, the release carto-ops used). "
                        "Required: no default, name the release in the Runbook")
    b.add_argument("--organism", default=None, metavar="ORG",
                   help="Census organism store: homo_sapiens (human) or mus_musculus (mouse); required")
    b.add_argument("--collection", default=None, metavar="PREFIX",
                   help="read the Census datasets whose collection name starts with this (required)")
    b.add_argument("--title", default=None, metavar="PREFIX",
                   help="also require the dataset title to start with this (a collection such as Tabula Sapiens "
                        "holds many tissues)")
    b.add_argument("--cell-type-col", default="cell_type", metavar="COL",
                   help="Census obs column that names the cell types (default cell_type)")
    b.add_argument("--genes", default=None, metavar="catalog|FILE",
                   help="genes to read: 'catalog' = the genes of DATASET (of the model given with --layer, else of "
                        "the Sample), or a file with one gene per line; required")
    b.add_argument("--blocks", type=int, default=C.BLOCKS,
                   help=f"random contiguous blocks of nuclei to read (default {C.BLOCKS}, INHERITED from "
                        "ms_sc_reference.py; every nucleus is read when the blocks cover the collection)")
    b.add_argument("--block", type=int, default=C.BLOCK,
                   help=f"nuclei per block (default {C.BLOCK}, INHERITED; contiguous blocks read about 100x faster "
                        "than scattered nuclei)")
    b.add_argument("--seed", type=int, default=0, help="random seed for the blocks (default 0)")
    b.add_argument("--split", choices=("disease",), default=None,
                   help="also split each type into '<type> | normal' and '<type> | disease' (any non-normal label), "
                        "for the disease-minus-normal hint of the projection")
    p.set_defaults(func=run)


BUILD_ONLY = ("census", "organism", "collection", "title", "genes", "split")
PROJECT_ONLY = ("reference", "min_r", "min_margin", "min_weight", "no_call", "min_genes", "params")


def label_profiles(ds, ly):
    """(gene x label matrix, source text) of a Layer: the Catalog's profile matrix (model matrix; cluster
    pseudobulk), else the Sample's published per-Sample pseudobulk, else the Layer's PMTiles pseudobulk."""
    family = E.layer_family(ds, ly)
    mpath, _ = E.profile_sources(ds, ly)
    if mpath is not None:
        return S.read_gene_by_factor(mpath), f"profile matrix {mpath}"
    if ly.model:
        post = E.published_sample_profile(ds, ly.model, family)
        if post is not None:
            return S.read_gene_by_factor(post), f"per-Sample pseudobulk (post) {post}"
    pb = E.pmtiles_pseudobulk(ds, ly.id)
    pb.columns = [str(c) for c in pb.columns]
    return pb, f"PMTiles pseudobulk of layer {ly.id} ({pb.attrs.get('n_molecules', '?')} molecules)"


def run(args):
    if args.dataset_pos == "build":
        return run_build(args)
    if args.build_dataset:
        raise UsageError(f"annotate reference takes one DATASET, got {args.dataset_pos} {args.build_dataset}")
    given = [k for k in BUILD_ONLY if getattr(args, k, None) not in (None, [], False)]
    if given:
        raise UsageError(f"{', '.join('--' + k.replace('_', '-') for k in given)} belong to `annotate reference "
                         "build`")
    for opt, flag in (("layer", "--layer"), ("reference", "--reference")):
        if not getattr(args, opt):
            raise UsageError(f"annotate reference needs {flag}")
    return run_project(args)


def build_genes(args):
    """(genes, source text, dataset record) for --genes catalog|FILE."""
    spec = str(args.genes or "").strip()
    if spec.lower() != "catalog":
        if args.build_dataset or args.dataset:
            raise UsageError("a DATASET is only read with --genes catalog")
        return C.read_gene_file(spec), f"file {spec}", None
    args.dataset_pos = args.build_dataset
    ds = open_from_args(args)
    if args.layer:
        ly = laymod.resolve(ds, args.layer)
        prof, source = label_profiles(ds, ly)
        genes = [str(g) for g in prof.index]
        what = f"genes of {ly.id} ({source})"
    else:
        from cartoagent.genestats import gene_table
        genes = [str(g) for g in gene_table(ds)["gene"]]
        what = f"genes of the Sample ({ds.name}/{ds.sample})"
    genes = list(dict.fromkeys(genes))
    if not genes:
        raise UserFixableError(f"{ds.name}: no genes")
    rec = {"dataset": ds.name, "dataset_id": ds.id, "catalog": ds.catalog_url, "sample": ds.sample,
           "layer": args.layer}
    return genes, what, rec


def run_build(args):
    """`annotate reference build`: a reference TSV plus sidecar JSON from the CELLxGENE Census."""
    t0 = time.time()
    given = [k for k in PROJECT_ONLY if getattr(args, k, None) not in (None, [], False)]
    if given:
        raise UsageError(f"{', '.join('--' + k.replace('_', '-') for k in given)} belong to the projection, not to "
                         "`annotate reference build`")
    for opt in ("census", "organism", "collection", "genes"):
        if not getattr(args, opt):
            raise UsageError(f"annotate reference build needs --{opt}")
    release = C.check_release(args.census)
    org = C.organism(args.organism)
    if args.min_nuclei is not None and args.min_nuclei < 1:
        raise UserFixableError("--min-nuclei must be at least 1")
    if args.blocks < 1 or args.block < 1:
        raise UserFixableError("--blocks and --block must be at least 1")
    if not tools.is_dry_run():
        C.require_soma()             # the optional dependency, before any Catalog read
    genes, genes_source, ds_rec = build_genes(args)
    name = args.reference_name or C.default_name(args.collection, args.title)
    tsv, sidecar = C.output_paths(args.out, name)
    if tools.is_dry_run():
        echo(f"dry run: Census {release} {org} {args.collection!r}{' / ' + repr(args.title) if args.title else ''}, "
             f"{len(genes)} genes ({genes_source}) -> {tsv}; nothing read")
        return {"dry_run": True, "census": release, "organism": org, "collection": args.collection,
                "n_genes": len(genes), "outputs": [str(tsv), str(sidecar)]}
    c = C.open_census(release)
    try:
        cp10k, meta = C.build(c, org, args.collection, genes, title=args.title, cell_type_col=args.cell_type_col,
                              min_nuclei=args.min_nuclei, blocks=args.blocks, block=args.block, seed=args.seed,
                              split=args.split, progress=echo)
    finally:
        close = getattr(c, "close", None)
        if callable(close):
            close()
    C.write(cp10k, meta, tsv, sidecar, release, C.store_uri(release), genes_source)
    prov = tools.write_provenance(
        str(tsv)[:-len(".tsv")], kind="census",
        inputs={"census": release, "uri": C.store_uri(release), "organism": org, "collection": args.collection,
                "title": args.title, "datasets": meta["datasets"], "genes": genes_source, "dataset": ds_rec},
        outputs=[str(tsv), str(sidecar)],
        params={"cell_type_col": args.cell_type_col, "blocks": args.blocks, "block": args.block, "seed": args.seed,
                "split": args.split, "min_nuclei": args.min_nuclei, "elapsed_s": round(time.time() - t0, 2)},
        notes={"use": f"cartoagent annotate reference DATASET --layer L --reference {tsv}",
               "caveat": R.CAVEAT})
    for t, m in meta["types"].items():
        echo(f"  {t}: {m['nuclei']} nuclei, {m['donors']} donor{'' if m['donors'] == 1 else 's'}")
    if meta["types_dropped_min_nuclei"]:
        echo(f"left out (< {args.min_nuclei} nuclei): {', '.join(meta['types_dropped_min_nuclei'])}")
    miss = meta["panel_genes_missing_from_reference"]
    echo(f"Census {release} {org}: {len(meta['datasets'])} dataset(s), {meta['nuclei_read']} of "
         f"{meta['nuclei_primary']} primary nuclei read; {cp10k.shape[0]} genes x {cp10k.shape[1]} types; "
         f"{len(miss)} of {len(genes)} genes not in the Census")
    echo("cite the Census release and the datasets listed in the sidecar JSON")
    for o in (tsv, sidecar):
        echo(f"  {o}")
    if prov:
        echo(f"  {prov}")
    return {"census": release, "organism": org, "collection": args.collection, "title": args.title,
            "name": name, "n_genes": int(cp10k.shape[0]), "n_types": int(cp10k.shape[1]),
            "types": meta["types"], "genes_missing": miss, "datasets": meta["datasets"],
            "outputs": [str(tsv), str(sidecar)], "provenance": str(prov) if prov else None}


def run_project(args):
    t0 = time.time()
    out = tools.ensure_parent(args.out)
    pl = R.plan(vars(args))          # reads the reference and resolves every value (exit 4) before the Catalog
    ds = open_from_args(args)
    ly = laymod.resolve(ds, args.layer)
    prof, source = label_profiles(ds, ly)
    if tools.is_dry_run():
        echo(f"dry run: {ds.name} {ly.id} onto {pl.name} ({pl.ref.shape[1]} types); nothing written")
        return {"dry_run": True, "dataset": ds.name, "layer": ly.id, "reference": R.describe(pl),
                "commands": tools.commands_run()}
    if prof is None or not len(prof.columns):
        raise UserFixableError(f"{ly.id}: no label profiles to project")
    df, info = R.project(prof, pl.ref, pl.thresholds, pl.min_genes)
    path = R.write_projection(df, out)
    rec = R.describe(pl, info)
    prov = tools.write_provenance(
        out, kind="reference",
        inputs={"dataset": ds.name, "dataset_id": ds.id, "catalog": ds.catalog_url, "sample": ds.sample,
                "layer": ly.id, "profiles": source, "reference": rec},
        outputs=[str(path)], params={"gates": pl.gates, "elapsed_s": round(time.time() - t0, 2)},
        notes={"caveat": R.CAVEAT})
    calls = df["call"].value_counts().to_dict() if "call" in df.columns else {}
    echo(f"{ds.name} {ly.id}: {len(df)} labels onto {pl.name} ({info['n_types']} types, {info['n_genes']} shared "
         f"genes{'; split normal / disease' if info['split'] else ''}); profiles: {source}")
    if pl.dropped:
        echo(f"left out (< {pl.min_nuclei} nuclei): {', '.join(pl.dropped)}")
    if calls:
        n_none = calls.get(R.NO_MATCH, 0)
        echo(f"calls: {len(df) - n_none - calls.get(R.NO_MASS, 0)} labels matched a type, {n_none} no single-type "
             "match")
    echo(f"caveat: {R.CAVEAT}")
    echo(f"  {path}")
    if prov:
        echo(f"  {prov}")
    return {"dataset": ds.name, "sample": ds.sample, "layer": ly.id, "profiles": source, "reference": rec,
            "n_labels": int(len(df)), "calls": calls, "caveat": R.CAVEAT, "gates": pl.gates,
            "outputs": [str(path)], "provenance": str(prov) if prov else None,
            "rows": df.where(df.notna(), None).to_dict("records")}
