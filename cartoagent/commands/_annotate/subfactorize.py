"""`cartoagent annotate subfactorize`: refit locally the hexagons one or a few programs dominate, at a child K.

    cartoagent annotate subfactorize STORE --prep DIR [-m MODEL] -k K[,K..] --k-child N [--seeds 1,2,3]
        [--regions [LAYER=]PARTITION.geojson|TISSUE_RUN ..] [--min-share 0] [--features FILE] [--note TEXT] [--dry-run]
        [--lineage FILE] [--params FILE] -o OUT

STORE is the Labels store of a Catalog Model (names/<alias>[.<sample>].<model>.labels.json); its Dataset comes from
the Runbook Alias the file name gives, or from -d. DIR is a `cartoagent fit prep` directory of that Model. The
hexagons whose top program is in K are written as a subset prep and fitted with punkst topic-model at K_child, one
fit per seed (OUT/<fit id>/k<N>_s<seed>.*). The lineage (default <stem>.lineage.json beside the store, the file
`annotate combine`, `status` and `round` read; --lineage FILE to use another) records the child programs and their
seed agreement, with paths relative to the lineage file's folder; every label that depended on the programs (the
programs, their domains, the regions that list them) is marked stale in the Labels store until a later naming pass
sets it again (cartoagent.annotate.subfactor). A dry run reads the store without creating or updating it. Outputs
stay local; the fits run on this machine (docs/adr/0005).
"""

import json
from pathlib import Path

from cartoagent import names as N, params, paths, tools
from cartoagent.annotate import markerref as M, subfactor as SF
from cartoagent.cli import echo, stripped
from cartoagent.errors import UserFixableError


def _store_path(p):
    p = Path(p)
    if not p.name.endswith(".labels.json"):
        raise UserFixableError(f"{p}: a Labels store is named <alias>[.<sample>].<model>.labels.json")
    return p


def _open(sp, args):
    """(located store, Dataset): the Dataset from -d, else the Runbook Alias of the store."""
    loc = N.locate(sp)
    if getattr(args, "dataset", None):
        from cartoagent.dataset import open_from_args
        ds = open_from_args(args, model=None)
    else:
        ds = N.open_located(loc)
    return loc, ds


def _int_list(text, flag):
    try:
        out = [int(s) for s in str(text).split(",") if s.strip()]
    except ValueError:
        raise UserFixableError(f"{flag} {text!r}: expected a comma list of integers, e.g. 3 or 3,7") from None
    if not out:
        raise UserFixableError(f"{flag} {text!r}: give at least one integer")
    return out


def _settings(P):
    """The gate values of module `subfactor` (flag > Parameter file > exit 4; top_genes has a stated default)."""
    return {
        "min_rows": P.get(SF.MODULE, "min_rows", flag="--min-rows"),
        "missing_max": P.get(SF.MODULE, "missing_max", flag="--missing-max"),
        "top_genes": P.get(SF.MODULE, "top_genes", flag="--top-genes", default=SF.TOP_GENES,
                           provenance=SF.TOP_GENES_PROVENANCE),
        "cos_min": P.get(SF.MODULE, "cos_min", flag="--cos-min"),
        "seeds_min": P.get(SF.MODULE, "seeds_min", flag="--seeds-min"),
        "spec_share_min": P.get(SF.MODULE, "spec_share_min", flag="--spec-share-min"),
    }


def _fitter(P, args):
    """PunkstFit with the `fit` module values `fit lda` reads (same flags, same Parameter-file keys)."""
    n_ep = P.get("fit", "n_epochs", flag="--n-epochs", default=None,
                 provenance="CONVENTION: not given, so the epochs rule sets the epochs")
    ue = me = None
    if n_ep is None:
        ue = P.get("fit", "unit_epochs", flag="--unit-epochs")
        me = P.get("fit", "min_epochs", flag="--min-epochs")
    mb = P.get("fit", "minibatch_size", flag="--minibatch-size", default=500,
               provenance="CONVENTION: cartloader run_ficture2 passes --minibatch-size 500")
    mct = P.get("fit", "min_count_train", flag="--min-count-train", default=None,
                provenance="CONVENTION: not passed; punkst's own default applies")
    if mct is not None:
        mct = str(int(mct)) if float(mct).is_integer() else f"{float(mct):g}"
    return SF.PunkstFit(n_epochs=n_ep, unit_epochs=ue, min_epochs=me, minibatch=mb, min_count_train=mct,
                        reproducible_init=not args.no_reproducible_init)


def _check_prep(prep, mid, ds, K):
    """The prep must be of this Model: its <model>.results.tsv columns are factors 0..K-1, and its `fit prep`
    provenance (when present) names the same model and, for a per-Sample Model, the same Dataset and Sample."""
    pf = SF.prep_files(prep, mid)
    with open(pf["results"]) as fh:
        cols = fh.readline().rstrip("\n").split("\t")[3:]
    if cols != [str(i) for i in range(K)]:
        raise UserFixableError(f"{pf['results']}: factor columns {cols[:6]} ({len(cols)}), but {mid} has K = {K}: "
                               "not a prep of this Model")
    pv = Path(prep) / "fit.prep.provenance.json"
    if not pv.is_file():
        return {"checked": False, "note": f"no {pv.name}: the prep's Dataset and Sample were not checked"}
    try:
        inp = (json.loads(pv.read_text()) or {}).get("inputs") or {}
    except (OSError, ValueError) as e:
        raise UserFixableError(f"cannot read {pv}: {e}") from e
    rec = inp.get("dataset") if isinstance(inp.get("dataset"), dict) else {}   # the Dataset record (newer preps)
    inp = {**inp, "dataset_id": inp.get("dataset_id") or rec.get("id"),
           "sample": inp.get("sample") or rec.get("sample")}
    errs = []
    if inp.get("model") not in (None, mid):
        errs.append(f"model {inp.get('model')!r}, the store's is {mid!r}")
    if not N.is_joint(ds, mid):
        if inp.get("sample") not in (None, ds.sample):
            errs.append(f"Sample {inp.get('sample')!r}, the store's is {ds.sample!r}")
        if inp.get("dataset_id") not in (None, ds.id):
            errs.append(f"Dataset {inp.get('dataset_id')!r}, the store's is {ds.id!r}")
    if errs:
        raise UserFixableError(f"{prep} is a prep of another Model or Sample ({pv.name}: {'; '.join(errs)})")
    return {"checked": True, "dataset_id": inp.get("dataset_id"), "sample": inp.get("sample")}


def _peek_store(sp, ds, model):
    """(store dict, note) for a dry run: the store at the current build, read only. N.ensure_store would create a
    missing store, re-initialise one of an older build without labels, and seed it from the Names table; a dry run
    does none of that and reads such a store as empty (no labels, so every dependent is unlabelled)."""
    from cartoagent import labels as L
    build = L.build_key(ds, model)
    ids = [str(k) for k in range(ds.n_factors(model))]
    empty = {"name": L._stem(sp), "build": build, "partitions": {}, "ids": {"factor": ids}, "passes": [],
             "labels": {}}
    if not sp.is_file():
        return empty, f"{sp.name} does not exist: a run creates it (seeded from the Names table's approved rows)"
    st = L.load(sp, build=build)                 # refuses a store of another build that holds labels
    if st.get("build") != build or (st.get("ids") or {}).get("factor") != ids:
        return empty, f"{sp.name} has no labels of the current build: a run re-initialises it"
    if not L.current(st, "factor") and sp.with_name(L._stem(sp) + ".tsv").is_file():
        return st, f"{sp.name} has no factor labels yet: a run seeds it from the Names table's approved rows"
    return st, None


def run(args):
    dry = bool(args.subfactor_dry_run or tools.is_dry_run())
    if args.subfactor_dry_run and not tools.is_dry_run():
        tools.configure(dry_run=True, threads=getattr(args, "threads", None))   # punkst commands are printed only
    if not dry and paths.in_lambda():
        raise UserFixableError("`cartoagent annotate subfactorize` runs punkst fits on the command line only, not "
                               "in AWS Lambda (use --dry-run there)")
    P = params.from_args(args)
    settings = _settings(P)
    fit = _fitter(P, args)
    programs = _int_list(args.k, "-k")
    seeds = _int_list(args.seeds, "--seeds")
    parts = [M.read_partition(path, layer) for layer, path in (M.parse_regions_arg(s) for s in args.regions)]
    sp = _store_path(args.store)
    loc, ds = _open(sp, args)
    model = loc["model"]
    if args.model:
        from cartoagent.dataset import canonical_model_id
        if canonical_model_id(args.model) != canonical_model_id(model):
            raise UserFixableError(f"-m {args.model}: the store {sp.name} is of model {model}")
    mid = ds.entry(model)["id"]
    K = ds.n_factors(mid)
    store_note = None
    if dry:
        st, store_note = _peek_store(sp, ds, model)     # read only: a dry run creates or updates no store
    else:
        sp, st = N.ensure_store(sp, ds=ds)            # the store must be of the current build of the Catalog
    prep_check = _check_prep(args.prep, mid, ds, K)
    rec = SF.subfactorize(sp, args.prep, mid, programs, args.k_child, args.out, fit, settings, seeds=seeds,
                          parts=parts, features=args.features, build=st["build"], min_share=args.min_share,
                          note=args.note or "", dry_run=dry, lineage=args.lineage,
                          store=st if dry else None)
    echo(rec["gate"])
    if store_note:
        echo(f"NOTE {store_note}")
        rec["store_note"] = store_note
    rec["prep_check"] = prep_check
    rec["gates"] = P.report()
    rec["dataset"], rec["sample"] = ds.name, ds.sample
    stale_n = {k: len(v) for k, v in rec["stale"].items()}
    unl_n = {k: len(v) for k, v in rec["unlabelled"].items()}
    if dry:
        for c in rec["commands"]:
            echo(c)
        echo(f"SUBFACTOR DRY-RUN {rec['op']} fit {rec['fit_id']}: programs {rec['programs']}, {rec['n_hex']:,} "
             f"hexagons -> K_child {rec['k']} x seeds {rec['seeds']}; dependents {stale_n} (unlabelled {unl_n}); "
             "nothing written, nothing fitted")
        return rec
    for c in rec["children"]:
        echo(f"  {c['id']}: share {c['share']:.3f}, seeds {c['n_seeds']}/{len(rec['seeds'])}"
             f"{' stable' if c['stable'] else ''}, top {', '.join(g for g, _ in c['top'][:5])}")
    outputs = [rec["lineage"], rec["subset"]] + [f[x] for f in rec["fits"] for x in ("results", "model")]
    prov = tools.write_provenance(Path(rec["dir"]) / "subfactorize",
                                  inputs={"store": str(sp), "prep": str(Path(args.prep).resolve()),
                                          "dataset": ds.name, "dataset_id": ds.id, "sample": ds.sample,
                                          "model": mid, "features": rec["features"],
                                          "partitions": {p["layer"]: p["path"] for p in parts}},
                                  outputs=outputs,
                                  params={"programs": rec["programs"], "k_child": rec["k"], "seeds": rec["seeds"],
                                          "min_share": args.min_share, "fit_settings": rec["fit_settings"],
                                          "threads": tools.threads(), "gates": rec["gates"]},
                                  notes={"op": rec["op"], "fit_id": rec["fit_id"], "ari_mean": rec["ari_mean"],
                                         "ari_min": rec["ari_min"], "stale": stale_n, "unlabelled": unl_n})
    rec["provenance"] = str(prov) if prov else None
    echo(f"SUBFACTOR {rec['op']} fit {rec['fit_id']}: programs {rec['programs']}, {rec['n_hex']:,} hexagons -> "
         f"K_child {rec['k']} x seeds {rec['seeds']}, ARI mean {rec['ari_mean']} min {rec['ari_min']}; marked stale "
         f"{ {k: len(v) for k, v in rec['marked'].items()} } in {sp.name} (unlabelled dependents {unl_n}) -> "
         f"{rec['lineage']}")
    return rec


def register(sub):
    p = sub.add_parser(
        "subfactorize", help="refit one or a few programs locally at a child K (punkst); mark dependent labels stale",
        description="Select the hexagons of a `fit prep` directory whose top program (argmax of the Catalog's theta) "
                    "is in -k, write them as a subset prep, and fit punkst topic-model on it at --k-child, once per "
                    "seed, on this machine. The child programs of the smallest seed are compared with the other "
                    "seeds (partners by beta cosine, adjusted Rand index of the argmax) and recorded with the fit "
                    "in the lineage beside the store (<stem>.lineage.json, the file `annotate combine`, `status` "
                    "and `round` read), with paths relative to the lineage's folder. Every label that depended on "
                    "the programs (the programs, the "
                    "domains they top, the regions whose factor mix lists them) is marked stale in the Labels store; "
                    "its text stays and the next naming pass clears the mark. The children get no Names table row: "
                    "they are a local model, not a Catalog model. Command line only (not in Lambda).")
    p.add_argument("store", metavar="STORE", help="the Labels store (names/<alias>[.<sample>].<model>.labels.json)")
    g = p.add_argument_group("dataset (default: the Runbook Alias the store's file name gives)")
    g.add_argument("--dataset", "-d", type=stripped, help="the Dataset of the store (Alias, CartoStore id, Catalog "
                                                          "path or URL)")
    g.add_argument("--sample", "-s", type=stripped, help="Sample of a Multi-sample dataset")
    g.add_argument("--runbook", type=stripped, help="Runbook whose Aliases name Datasets")
    g.add_argument("--model", "-m", type=stripped,
                   help="the store's model (checked against the store's file name; default: that model)")
    s = p.add_argument_group("subset and fit")
    s.add_argument("--prep", required=True, metavar="DIR",
                   help="a `cartoagent fit prep` directory of the model (hex.txt, hex.json, <model>.results.tsv)")
    s.add_argument("-k", required=True, type=stripped, metavar="K[,K..]",
                   help="the program(s) to refit: the hexagons whose top program is one of them form the subset")
    s.add_argument("--k-child", type=int, required=True,
                   help="number of child programs (punkst --n-topics; >= 2; a modelling choice, no default)")
    s.add_argument("--seeds", default=",".join(map(str, SF.SEEDS)),
                   help="comma list of >= 2 distinct seeds, one fit each; the smallest is the reference "
                        "(default 1,2,3: a run parameter, not a gate)")
    s.add_argument("--features", default=None,
                   help="feature file for punkst --features (default: DIR/hex.feature.stats.tsv, the parent's genes)")
    s.add_argument("--out", "-o", required=True, metavar="OUT",
                   help="output folder (e.g. a Runbook's results/subfactor): one folder per fit (the subset and "
                        "the punkst outputs)")
    s.add_argument("--lineage", metavar="FILE", default=None,
                   help="the lineage file to append the op to (default: <stem>.lineage.json beside the store, the "
                        "file `annotate combine`, `status` and `round` read)")
    s.add_argument("--dry-run", dest="subfactor_dry_run", action="store_true",
                   help="report the subset, the dependents and the punkst commands; write nothing (not even the "
                        "Labels store), fit nothing")
    d = p.add_argument_group("dependents")
    d.add_argument("--regions", action="append", default=[], metavar="[LAYER=]PARTITION.geojson|TISSUE_RUN",
                   help="a partition whose labels the store holds (a `domains partition` GeoJSON, or a finished "
                        "`tissue-domains run`): its domains topped by a refitted program, and its regions listing "
                        "one, become stale. Repeatable; required for every region layer or domain kind the store "
                        "has labels for")
    d.add_argument("--min-share", type=float, default=0.0,
                   help="a region depends on a program its factor mix lists at this share or more (default 0: "
                        "any listed; CONVENTION)")
    d.add_argument("--note", type=stripped, help="why (the user's choice), recorded in the lineage")
    v = p.add_argument_group("gate values (no defaults for values tuned on one dataset; or module subfactor in "
                             "--params)")
    v.add_argument("--min-rows", type=int, default=None,
                   help="refuse a subset with fewer hexagons. No default: the earlier analysis used 50, a DRAFT author value "
                        "on an 18 um lattice (or subfactor.min_rows in --params)")
    v.add_argument("--missing-max", type=float, default=None,
                   help="refuse a child fit when more than this share of the subset rows has no result. No "
                        "default: the earlier analysis used 0.01, INHERITED from its peel tolerance with no stated origin; "
                        "punkst drops low-count hexagons, so shallow data needs more (or subfactor.missing_max)")
    v.add_argument("--cos-min", type=float, default=None,
                   help="beta cosine at which a child's partner in another seed counts as the same program. No "
                        "default: the earlier analysis used 0.8, INHERITED from a research prototype's program-match bar, not "
                        "calibrated (or subfactor.cos_min)")
    v.add_argument("--seeds-min", type=int, default=None,
                   help="seeds (counting the reference) a child must return in to be stable. No default: the earlier "
                        "used 2, INHERITED and not calibrated (or subfactor.seeds_min)")
    v.add_argument("--spec-share-min", type=float, default=None,
                   help="least beta share of a child for a gene to be listed as specific. No default: the earlier analysis used "
                        "1e-4, a DRAFT value that depends on panel size (1/G is 2e-4 on a 5,000-gene panel) (or "
                        "subfactor.spec_share_min)")
    v.add_argument("--top-genes", type=int, default=None,
                   help="top and specific genes listed per child (default 8: INHERITED the earlier display count; or "
                        "subfactor.top_genes)")
    f = p.add_argument_group("punkst fit settings (the `fit lda` flags and fit.* Parameter-file keys)")
    f.add_argument("--n-epochs", type=int, default=None,
                   help="epochs for every fit; overrides the epochs rule (or fit.n_epochs in --params)")
    f.add_argument("--unit-epochs", type=float, default=None,
                   help="epochs rule: epochs = max(--min-epochs, round(unit-epochs / n_units)). No default: "
                        "the earlier analysis used 1.2M, INHERITED from fits on ~700k-hexagon single sections of one mouse pup "
                        "(or fit.unit_epochs in --params)")
    f.add_argument("--min-epochs", type=int, default=None,
                   help="epochs rule floor. No default: the earlier analysis used 2, INHERITED from the same fits (or "
                        "fit.min_epochs in --params)")
    f.add_argument("--minibatch-size", type=int, default=None,
                   help="punkst --minibatch-size (default 500, CONVENTION: cartloader's value; or "
                        "fit.minibatch_size in --params)")
    f.add_argument("--min-count-train", type=float, default=None,
                   help="punkst --min-count-train. Not passed by default (punkst's own default applies); the earlier "
                        "used 20, INHERITED and depth-dependent (or fit.min_count_train in --params)")
    f.add_argument("--no-reproducible-init", action="store_true",
                   help="leave out punkst --reproducible-init (then --seed does not identify a fit)")
    params.add_params_arg(f)
    p.set_defaults(func=run)
