"""`cartoagent tissue-domains`: the resumable tissue-domain pipeline on a `fit prep` directory.

    tissue-domains init DATASET [-s S] --model M --params FILE -o DIR [--seeds 3] [--k K] [--regions peel|tree]
    tissue-domains dry-run CONFIG
    tissue-domains run CONFIG [--until STAGE | --only STAGE] [--draw 1|2] [--regions peel|tree] [--lam auto|N]
                              [--min-classes N] [--accept-sections] [--proceed-descended] [--remove-stale]
    tissue-domains status CONFIG
    tissue-domains figures CONFIG [--orient yup] [--rotate-deg A] [--zoom-mm 3] [--max-zooms 4] [--min-programs 5]
                                  [-o DIR] [--dataset D] [--names LAYER:TSV] [--draft-names] [--no-names]

The stages, the config and the resume rules are in cartoagent/tissue/pipeline.py; the figures in
cartoagent/tissue/figures.py (report only: they read a finished run and write <out>/figures/). Seed fits come from
`cartoagent fit lda` (locally, or as a SLURM job: see the fit-sweeps Guide). Outputs stay local; init and run are
command-line only
(refused inside AWS Lambda). Exit 3 asks the user: detected Tissue sections to review, a descended kit, or a stale or
damaged stage. NO-CLEAN-CUT is a completed result (exit 0, outcome NO-CLEAN-CUT).
"""

import logging
import os
import re
from pathlib import Path

from cartoagent import fitprep, params, paths, tools
from cartoagent import orient as orientmod
from cartoagent.cli import add_dataset_args, add_group, echo
from cartoagent.dataset import open_dataset, open_from_args
from cartoagent.errors import CartoagentError, UsageError, UserFixableError
from cartoagent.tissue import pipeline as TD

log = logging.getLogger("cartoagent")

ROUTE_HELP = ("where the Tissue regions come from: 'peel' (the peel-and-refit loop, two draws) or 'tree' (a "
              "per-section Ward tree cut by lambda); overrides the config's `regions` for this call")


def register(subparsers):
    sub = add_group(subparsers, "tissue-domains",
                    help="tissue-domain pipeline on a fit prep: sections, kit, peel or tree, coarse, thin, home, "
                         "figures",
                    description="Run the tissue-domain pipeline on a `fit prep` directory as resumable stages: Tissue "
                                "sections, the domain kit, Tissue regions (peel or tree), large program domains "
                                "(coarse), small program domains (thin) and the home check. Each stage records what "
                                "it was built from; a finished stage is skipped, a stale or damaged one is refused "
                                "(exit 3). `figures` draws the overview and zoom figures of a finished run. Outputs "
                                "stay local.")
    _register_init(sub)
    _register_dry_run(sub)
    _register_run(sub)
    _register_status(sub)
    _register_figures(sub)
    return sub


def _route_args(p, tree=True):
    p.add_argument("--regions", choices=TD.ROUTES, default=None, help=ROUTE_HELP)
    if tree:
        p.add_argument("--lam", default=None, metavar="auto|N",
                       help="tree route: 'auto' (choose by --min-classes or --target-classes) or a lambda on the "
                            "grid, as tree/lambda_path.tsv lists it; overrides the config's tree.lam")
        p.add_argument("--min-classes", type=int, default=None,
                       help="tree route, lambda auto: the coarsest lambda with a clean cut and at least this many "
                            "classes. No default (a value chosen on one dataset; or tree_regions.min_classes in the "
                            "Parameter files, or tree.min_classes in the config)")
        p.add_argument("--target-classes", type=int, default=None,
                       help="tree route, lambda auto: the clean-cut lambda whose class count is nearest this")


def _register_init(sub):
    p = sub.add_parser(
        "init", help="write a fit prep and a pipeline config (config.json) for one Sample",
        description="Write a `fit prep` directory DIR/prep from Catalog data (the model's hexagons, theta and model "
                    "matrix; as `cartoagent fit prep`) and DIR/config.json with paths relative to DIR, then list the "
                    "`cartoagent fit lda` runs still needed for the domain model's seed fits. Command line only.")
    add_dataset_args(p, model=True, roi=False, positional=True)
    p.add_argument("--out", "-o", required=True, metavar="DIR",
                   help="pipeline directory, inside the Runbook (e.g. personal/<name>/results/tissue)")
    params.add_params_arg(p)
    p.add_argument("--seeds", type=int, default=3,
                   help="number of seed fits of the domain model (default 3, CONVENTION: the earlier analysis's protocol; the "
                        "peel needs at least 2, the tree accepts 1)")
    p.add_argument("--k", type=int, default=None,
                   help="K of the domain model (the seed fits). No default: the earlier analysis used 24 on one mouse pup "
                        "(or kit.k_dom in --params)")
    p.add_argument("--regions", choices=TD.ROUTES, default="peel",
                   help="where the Tissue regions come from: 'peel' (default) or 'tree'")
    p.add_argument("--name", default=None,
                   help="short name of the run, used in file names (default: the Sample's name)")
    p.add_argument("--allow-remote-whole", action="store_true",
                   help="allow the whole-Sample prep of a remote Catalog (exports every molecule of "
                        "genes_all.pmtiles; slow and large). Without it a remote prep exits 4")
    p.add_argument("--refresh", action="store_true", help="re-export molecules and hexagons even when cached")
    p.add_argument("--force", action="store_true", help="rewrite an existing DIR/config.json")
    p.set_defaults(func=run_init)


def _register_dry_run(sub):
    p = sub.add_parser(
        "dry-run", help="check a config, its inputs and every Parameter-file value the stages read",
        description="Check the config, the prep and fit files, and every Parameter-file value the stages will "
                    "read, without computing anything; print the stage status. Exit 4 lists every problem.")
    p.add_argument("config", metavar="CONFIG", help="the pipeline config (config.json)")
    _route_args(p)
    p.set_defaults(func=run_dry_run)


def _register_run(sub):
    p = sub.add_parser(
        "run", help="run the pipeline's stages (finished stages are skipped)",
        description="Run the stages in order: sections, kit, peel (or tree), coarse, thin, home. A finished stage "
                    "whose inputs and outputs are unchanged is skipped. Exit 3 asks the user: detected Tissue "
                    "sections to review, a descended kit, or a stale or damaged stage. NO-CLEAN-CUT (no clean cut "
                    "between Tissue classes) is a completed result. Command line only.")
    p.add_argument("config", metavar="CONFIG", help="the pipeline config (config.json)")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--until", choices=TD.STAGES, default=None, help="last stage to run")
    g.add_argument("--only", choices=TD.STAGES, default=None,
                   help="run this stage alone (its upstream stages must be done)")
    p.add_argument("--draw", type=int, choices=TD.DRAWS, default=None,
                   help="peel: run this draw only (two jobs can run the draws in parallel; the draw of record waits "
                        "for both)")
    _route_args(p)
    p.add_argument("--accept-sections", action="store_true",
                   help="the user reviewed the detected Tissue sections (sections/review.png) and accepts them; "
                        "recorded for this sections build only. Use only on the user's word")
    p.add_argument("--proceed-descended", action="store_true",
                   help="the user ruled that a descended kit goes on to the peel at the kit's own floor. Use only on "
                        "the user's word")
    p.add_argument("--remove-stale", action="store_true",
                   help="delete the first stale or damaged stage and every later stage directory, then rebuild them "
                        "(a stale peel draw: that draw and the draw of record only). Use only on the user's word")
    p.set_defaults(func=run_run)


def _register_status(sub):
    p = sub.add_parser("status", help="the state of every stage (done, pending, unfinished, stale, damaged)",
                       description="Print the state of every stage of a config: done, pending, unfinished (a build "
                                   "cut short; a rerun resumes it), stale (built from another config or upstream "
                                   "build) or damaged (outputs no longer match STAGE.json).")
    p.add_argument("config", metavar="CONFIG", help="the pipeline config (config.json)")
    _route_args(p, tree=False)
    p.set_defaults(func=run_status)


def _register_figures(sub):
    from cartoagent.tissue import figures as TF
    p = sub.add_parser(
        "figures", help="overview and zoom figures of a finished run (Tissue regions, large and small program domains)",
        description="Draw <out>/figures/overview.{pdf,png} (A Tissue regions, B large program domains with rescued "
                    "ones outlined red, C small program domains, D composite with the zoom windows) and "
                    "zooms.{pdf,png} (up to --max-zooms windows where the most distinct program-supported programs "
                    "meet; none when no window holds --min-programs), each with .caption.md and .message.md. Reads "
                    "the region draw of record and the home stage, which must be done under this config. Ids are "
                    "numbered by area (R, L, S); legends give molecule shares from the census and program names from "
                    "the Dataset (DRAFT unless approved). Report only: nothing is recomputed.")
    p.add_argument("config", metavar="CONFIG", help="the pipeline config (config.json)")
    _route_args(p)
    p.add_argument("--out", "-o", default=None, metavar="DIR",
                   help="output directory (default: <out>/figures of the config)")
    orientmod.add_args(p)
    p.add_argument("--zoom-mm", type=float, default=TF.DEFAULTS["zoom_mm"],
                   help="side of each zoom window in tissue mm (default 3; CONVENTION: the earlier analysis's figure default, "
                        "display only)")
    p.add_argument("--max-zooms", type=int, default=TF.DEFAULTS["max_zooms"],
                   help="most zoom windows (default 4; 0 = no zooms figure)")
    p.add_argument("--min-programs", type=int, default=TF.DEFAULTS["min_programs"],
                   help="distinct program-supported programs a zoom window needs (default 5; CONVENTION: the earlier analysis's "
                        "figure default, display only)")
    p.add_argument("--title", default=None, help="figure title (default: the config's name)")
    p.add_argument("--no-names", action="store_true",
                   help="draw program ids only: do not open the Dataset for program names")
    add_dataset_args(p, model=False, roi=False, required=False)
    p.set_defaults(func=run_figures)


def _cli_only(what):
    if paths.in_lambda():
        raise UserFixableError(f"`cartoagent tissue-domains {what}` runs on the command line only, not in AWS Lambda")


def _overrides(args, **extra):
    lam = getattr(args, "lam", None)
    return dict(regions=getattr(args, "regions", None), lam=lam, min_classes=getattr(args, "min_classes", None),
                target_classes=getattr(args, "target_classes", None), **extra)


def _status_lines(st):
    return "  ".join(f"{s}={v}" for s, v in st.items())


# ================================================================ init

def _safe_name(text):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(text)).strip("_") or "sample"


def run_init(args):
    _cli_only("init")
    if not args.params:
        raise UsageError("tissue-domains init needs --params FILE: the Parameter file (kept in the Runbook) every "
                         "stage reads its gate values from")
    out = Path(args.out)
    cfg_path = out / "config.json"
    if cfg_path.exists() and not args.force:
        raise UserFixableError(f"{cfg_path} exists; pass --force to rewrite it")
    P = params.load(args.params)
    K = P.get("kit", "k_dom", flag=("--k", args.k))
    if isinstance(K, bool) or not isinstance(K, int) or K < 1:
        raise UserFixableError(f"kit.k_dom / --k = {K!r}: the domain model's K must be a positive integer")
    if args.seeds < 1 or (args.regions == "peel" and args.seeds < 2):
        raise UserFixableError(f"--seeds {args.seeds}: the peel needs at least 2 seed fits (the tree at least 1)")
    ds = open_from_args(args)
    model = ds.entry(args.model or ds.model)["id"]
    prep = out / "prep"
    res = fitprep.write_prep(ds, model, prep, allow_remote_whole=args.allow_remote_whole, refresh=args.refresh)
    if res.get("dry_run"):
        return res
    prep_outputs = list(res["files"].values())
    tools.write_provenance(prep / "fit", kind="prep",
                           inputs={"dataset": ds.name, "dataset_id": ds.id, "sample": ds.sample,
                                   "catalog": ds.sample_catalog_url(), "model": res["model"], "rois": []},
                           outputs=prep_outputs, params={"allow_remote_whole": args.allow_remote_whole},
                           notes={k: v for k, v in res.items() if k != "files"})
    expansion = float(ds.expansion)
    base = out.resolve()
    rel = lambda p: os.path.relpath(os.path.abspath(p), base)  # noqa: E731
    seeds = TD.seed_paths("prep", K, args.seeds)
    doc = {"comment": "tissue-domains config (cartoagent tissue-domains init). Paths are relative to this file. "
                      "Gate values come from the Parameter files in `params`; see `cartoagent tissue-domains "
                      "dry-run`.",
           "name": _safe_name(args.name or ds.sample or ds.name),
           "dataset": {"dataset": ds.name, "dataset_id": ds.id, "sample": ds.sample, "model": res["model"]},
           "prep": "prep", "fine": res["model"], "seeds": seeds,
           "lattice_um": float(res["pitch"]) / expansion, "units_per_um": expansion,
           "params": [rel(p) for p in args.params], "sections": "auto", "regions": args.regions}
    if args.k is not None:
        doc["k"] = K
    TD.write_config(str(cfg_path), doc, force=args.force)
    missing = [i for i, s in enumerate(seeds, 1) if not (out / s).exists()]
    cmds = []
    if missing:
        cmds.append(f"cartoagent fit lda {prep} --k {K} --seeds {','.join(map(str, missing))} "
                    + " ".join(f"--params {p}" for p in args.params))
    prov = tools.write_provenance(out / "tissue_domains", kind="init",
                                  inputs={"dataset": ds.name, "dataset_id": ds.id, "sample": ds.sample,
                                          "model": res["model"], "params": [str(p) for p in args.params]},
                                  outputs=[str(cfg_path)] + prep_outputs,
                                  params={"k": K, "seeds": args.seeds, "regions": args.regions,
                                          "expansion": expansion, "gates": P.report()})
    echo(f"prep: {res.get('n_hexagons')} hexagons at pitch {res['pitch']:g} ({res['route']}) in {prep}")
    echo(f"config: {cfg_path}")
    if cmds:
        echo(f"seed fits still needed ({len(missing)} of {args.seeds}); run them locally, or as a SLURM job "
             f"(`cartoagent fit sbatch`, see the fit-sweeps Guide):")
        for c in cmds:
            echo(f"  {c}")
    echo(f"then: cartoagent tissue-domains dry-run {cfg_path}")
    return {"config": str(cfg_path), "prep": str(prep), "model": res["model"], "k": K, "seeds": seeds,
            "fits_needed": missing, "commands": cmds, "lattice_um": doc["lattice_um"], "units_per_um": expansion,
            "next": f"cartoagent tissue-domains dry-run {cfg_path}", "provenance": str(prov) if prov else None}


# ================================================================ dry-run, run, status

def run_dry_run(args):
    errs, warns, cfg, notes = TD.dry_run(args.config, _overrides(args), log=lambda m: None)
    for n in notes:
        echo(n)
    for w in warns:
        echo(f"WARNING {w}")
    for e in errs:
        echo(f"ERROR {e}")
    result = {"config": args.config, "errors": errs, "warnings": warns, "notes": notes,
              "status": TD.status(cfg) if cfg is not None else None}
    if errs:
        err = UserFixableError(f"dry-run: {len(errs)} problem(s): " + "; ".join(errs[:3])
                               + ("; ..." if len(errs) > 3 else ""))
        err.result = result
        raise err
    echo("DRY_RUN OK")
    return dict(result, ok=True)


def run_run(args):
    _cli_only("run")
    if tools.is_dry_run():
        raise UsageError("tissue-domains run cannot run under --dry-run; use `cartoagent tissue-domains dry-run CONFIG`")
    cfg = TD.load_config(args.config, _overrides(args, descended_kit_proceed=args.proceed_descended or None))
    res = TD.run(cfg, until=args.until, only=args.only, draw=args.draw, accept_sections=args.accept_sections,
                 remove=args.remove_stale)
    st = res["status"]
    outputs = [TD.stage_dir(cfg, s) for s, v in st.items() if v == "done" and "." not in s]
    prov = tools.write_provenance(Path(cfg["out"]) / "tissue_domains", kind="run",
                                  inputs={"config": os.path.abspath(args.config), "params": cfg["params"],
                                          "prep": cfg["prep"]},
                                  outputs=outputs, params={"until": args.until, "only": args.only, "draw": args.draw,
                                                           "regions": cfg["regions"], "tree": cfg["tree"],
                                                           "gates": cfg["P"].report()},
                                  notes={"outcome": res["outcome"], "removed": res["removed"]})
    for p in res["removed"]:
        echo(f"removed {p}")
    if res["outcome"] == "NO-CLEAN-CUT":
        where = "tree regions" if cfg["regions"] == "tree" else "kit"
        echo(f"NO-CLEAN-CUT ({where}): the gap rule found no clean cut between Tissue classes. This is a completed "
             f"result, not an error: no Tissue regions, and the later stages do not run.")
    else:
        echo(f"outcome: {res['outcome']}")
    echo("stages: " + _status_lines(st))
    return {"config": args.config, "out": cfg["out"], "outcome": res["outcome"], "stages": res["stages"],
            "status": st, "removed": res["removed"], "gates": cfg["P"].report(),
            "provenance": str(prov) if prov else None}


def run_status(args):
    cfg = TD.load_config(args.config, _overrides(args))
    st = TD.status(cfg)
    review = TD.sections_review(cfg)
    kit = TD.read_marker(TD.stage_dir(cfg, "kit"))
    tree = TD.read_marker(TD.stage_dir(cfg, "tree")) if cfg["regions"] == "tree" else None
    nocut = (kit is not None and cfg["regions"] == "peel" and kit["info"].get("cut") is None) or \
        (tree is not None and tree["info"].get("outcome") not in (None, "chosen"))
    echo("stages: " + _status_lines(st))
    echo(f"sections review: {review}")
    if nocut:
        echo("NO-CLEAN-CUT: a completed result; the later stages do not run")
    bad = [s for s, v in st.items() if v in ("stale", "damaged")]
    if bad:
        echo(f"refused by run until removed (run --remove-stale, on the user's word): {', '.join(bad)}")
    return {"config": args.config, "out": cfg["out"], "regions": cfg["regions"], "status": st,
            "sections_review": review, "no_clean_cut": bool(nocut), "refused": bad}


# ================================================================ figures

def _figure_names(args, cfg, out_dir):
    """({K: (name, status)} of the fine model or None, a note on where they came from). The Dataset is --dataset, else
    the config's `dataset` entry (written by init); an explicit --dataset that does not open stops (exit 4), the
    config's only warns (the figures are drawn with ids)."""
    if args.no_names:
        return None, "off (--no-names)"
    entry = cfg.get("dataset") or {}
    refs = [args.dataset] if args.dataset else [r for r in (entry.get("dataset"), entry.get("dataset_id")) if r]
    if not refs:
        return None, "none: the config has no `dataset` entry (pass --dataset for names)"
    sample = args.sample or entry.get("sample")
    layer = cfg["fine"]["model"]
    err = None
    for ref in dict.fromkeys(refs):
        try:
            ds = open_dataset(ref, sample=sample, runbook=args.runbook, out=out_dir)
            from cartoagent.tissue import figures as TF
            return TF.names_from_sources(ds.name_sources(layer)), f"{ds.name} {layer}"
        except (CartoagentError, OSError) as e:   # unreadable, ambiguous or offline: names are optional here
            err = e
            if args.dataset:
                raise
    log.warning("tissue-domains figures: no program names (%s); ids only", err)
    return None, f"none: {err}"


def run_figures(args):
    from cartoagent.tissue import figures as TF
    cfg = TD.load_config(args.config, _overrides(args))
    o = orientmod.Orient.from_args(args)
    out_dir = args.out or os.path.join(cfg["out"], "figures")
    planned = [os.path.join(out_dir, f"{item}.{ext}") for item in ("overview", "zooms")
               for ext in ("pdf", "png", "caption.md", "message.md")] + [os.path.join(out_dir, "figures.provenance.json")]
    if tools.is_dry_run():
        TD._require(cfg, "home")
        echo(f"dry run: would write {', '.join(planned)}")
        return {"config": args.config, "dry_run": True, "outputs": planned, "orient": o.name}
    names, names_from = _figure_names(args, cfg, out_dir)
    res = TF.run(cfg, out_dir=out_dir, names=names, orient=o, title=args.title, zoom_mm=args.zoom_mm,
                 max_zooms=args.max_zooms, min_programs=args.min_programs, log=lambda m: None)
    prov = tools.write_provenance(Path(out_dir) / "figures",
                                  inputs=dict(res["inputs"], config=os.path.abspath(args.config),
                                              dataset=cfg.get("dataset"), names=names_from),
                                  outputs=res["outputs"],
                                  params={"orient": o.name, "zoom_mm": args.zoom_mm, "max_zooms": args.max_zooms,
                                          "min_programs": args.min_programs, "title": args.title,
                                          "regions": cfg["regions"]},
                                  notes={"panels": res["panels"], "zooms": res["zooms"], "names": res["names"]})
    for p in res["outputs"]:
        if p.endswith((".png", ".caption.md")):
            echo(p)
    pa = res["panels"]
    echo(f"Tissue regions {pa['A']['regions']} ({pa['A']['coverage']:.0%} of tissue); large program domains "
         f"{pa['B']['programs']} programs; small program domains {pa['C']['programs']} programs; "
         f"{len(res['zooms'])} zoom windows; names: {names_from} ({res['names']})")
    return dict(res, config=args.config, out_dir=out_dir, names_from=names_from,
                provenance=str(prov) if prov else None)
