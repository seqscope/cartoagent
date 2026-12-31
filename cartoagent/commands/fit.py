"""`cartoagent fit`: punkst topic-model fits from Catalog data, run locally or written as a SLURM sbatch file.

    fit prep DATASET [-s S] --model M [-r ROI ..] -o DIR    punkst-format prep from Catalog data (cartoagent.fitprep)
    fit lda DIR --k K --seeds 1,2,3 [--features F]           punkst topic-model per seed on a prep
    fit transform DIR --model M                              punkst lda-transform of a prep with a model matrix
    fit sbatch CONFIG.json -o FILE.sbatch [--params FILE]    render a SLURM array job (never submitted)

Outputs stay local; nothing is uploaded and no job is submitted. `fit lda`, `fit transform` and `fit sbatch` are
command-line only (refused inside AWS Lambda). Inputs are Catalog Extracts or `fit prep` directories; raw FICTURE2
outputs are never read (docs/adr/0001-public-catalogs-only.md).

`fit sbatch` ports the earlier analysis code: a JSON config is validated (unknown keys refused at
the top level and inside `expect` and `slurm`; `hex_dist` and `units_per_um` have no default) and substituted into
cartoagent/templates/fit/punkst_fit.sbatch.template. `{{params:<module>.<key>}}` tokens inside train_args /
pts2tiles_args / tiles2hex_args elements, extra_env values or post_cmd take their value from the Parameter files given
with --params; a token no file declares is refused by name. See docs/guides/fit-sweeps.md.
"""

import copy
import datetime
import json
import math
import os
import re
import shlex
from pathlib import Path

from cartoagent import fitprep, hexgrid, params, paths, tools
from cartoagent.cli import add_dataset_args, add_group, echo
from cartoagent.dataset import open_from_args
from cartoagent.errors import UserFixableError
from cartoagent.summaries import add_source_arg
from cartoagent.tsv import read_header

TEMPLATE = paths.PACKAGE_DIR / "templates" / "fit" / "punkst_fit.sbatch.template"


def register(subparsers):
    sub = add_group(subparsers, "fit", help="punkst topic-model fits: prep from a Catalog, fit, transform, sbatch",
                    description="Run new punkst topic-model fits from Catalog data, locally or as a SLURM sbatch file "
                                "(rendered, never submitted). Outputs stay local. See the fit-sweeps Guide.")

    p = sub.add_parser(
        "prep", help="punkst-format prep directory (hex.txt, hex.json, <model>.results.tsv, <model>.model.tsv) "
                     "from a Run directory's FICTURE2 output or from Catalog data",
        description="Write a punkst-format prep directory (hex.txt, hex.json, hex.feature.stats.tsv, "
                    "<model>.results.tsv, <model>.model.tsv) on one Route (--source). fic, in a Run directory with "
                    "the model's hexagon units and results: the run's own <s>.hex_<N> units, its exact theta "
                    "(<s>.<m>.results.tsv.gz) in the same row order and fic/<m>.model.tsv. pmtiles (Catalog data "
                    "only): the Sample's genes_all molecules assigned to the centres of the model's hexagon PMTiles, "
                    "the PMTiles' theta in the same row order (rounded and sparse, as the PMTiles store it) and the "
                    "Catalog's model matrix; the hexagon lattice must match the model's t<w> pitch; without hexagon "
                    "PMTiles: punkst pts2tiles + tiles2hex at the model's pitch, then punkst lda-transform with the "
                    "Catalog model. The Route taken is in the result and the provenance.")
    add_dataset_args(p, model=True, roi=True, positional=True)
    p.add_argument("--out", "-o", required=True, metavar="DIR", help="prep directory to write (created)")
    p.add_argument("--allow-remote-whole", action="store_true",
                   help="allow a whole-Sample prep of a remote Catalog (exports every molecule of genes_all.pmtiles; "
                        "slow and large). Without it a remote whole-Sample prep exits 4; give ROIs instead")
    p.add_argument("--seed", type=int, default=fitprep.HEX_SEED,
                   help="seed of the hexagons' random keys (punkst's first hex.txt column, which shuffles training "
                        "order; CONVENTION: punkst's recipe uses 1)")
    p.add_argument("--refresh", action="store_true", help="re-export molecules and hexagons even when cached")
    add_source_arg(p, "where to read the data from: auto (a Run directory's hexagon units and results when it has "
                      "them, else the Catalog), pmtiles (the Catalog's data only; reproduces the public numbers), "
                      "fic (only the run's files; exit 4 when they are missing) [auto]")
    p.set_defaults(func=run_prep)

    p = sub.add_parser(
        "lda", help="punkst topic-model per seed on a prep directory",
        description="Fit a punkst topic model (LDA) on a prep directory, one fit per seed, with --transform and "
                    "--reproducible-init (without it --seed does not identify a fit). Writes "
                    "DIR/k<K>_s<seed>.results.tsv and .model.tsv (plus punkst's other outputs and a .fit.log). An "
                    "existing non-empty results file is reused unless --refresh. Command line only (not in Lambda).")
    p.add_argument("dir", metavar="DIR", help="prep directory (hex.txt, hex.json, hex.feature.stats.tsv)")
    p.add_argument("--k", type=int, default=None,
                   help="number of topics; no default (a modelling choice; or fit.k in --params)")
    p.add_argument("--seeds", default="1", help="comma list of LDA seeds, one fit each (default 1)")
    p.add_argument("--features", default=None,
                   help="feature file handed to punkst --features (default DIR/hex.feature.stats.tsv); give a subset "
                        "to train on fewer genes")
    p.add_argument("--n-epochs", type=int, default=None,
                   help="epochs for every fit; overrides the epochs rule (or fit.n_epochs in --params)")
    p.add_argument("--unit-epochs", type=float, default=None,
                   help="epochs rule: epochs = max(--min-epochs, round(unit-epochs / n_units)). No default: the earlier "
                        "used 1.2M, INHERITED from fits on ~700k-hexagon single sections of one mouse pup (or "
                        "fit.unit_epochs in --params)")
    p.add_argument("--min-epochs", type=int, default=None,
                   help="epochs rule floor. No default: the earlier analysis used 2, INHERITED from the same pup fits (or "
                        "fit.min_epochs in --params)")
    p.add_argument("--minibatch-size", type=int, default=None,
                   help="punkst --minibatch-size (default 500, CONVENTION: cartloader's run_ficture2 value; or "
                        "fit.minibatch_size in --params)")
    p.add_argument("--min-count-train", type=float, default=None,
                   help="punkst --min-count-train: hexagons with fewer molecules are not trained on. Not passed by "
                        "default (punkst's own default applies); the earlier analysis used 20, INHERITED and depth-dependent "
                        "(or fit.min_count_train in --params)")
    p.add_argument("--min-count-per-feature", type=float, default=None,
                   help="punkst --min-count-per-feature (filters the --features file). Not passed by default (or "
                        "fit.min_count_per_feature in --params)")
    p.add_argument("--exclude-feature-regex", default=None,
                   help="punkst --exclude-feature-regex. Not passed by default (or fit.exclude_feature_regex in "
                        "--params); check how many genes it removes on this panel before comparing runs")
    p.add_argument("--sort-topics", action="store_true", help="pass punkst --sort-topics (cartloader does)")
    p.add_argument("--no-reproducible-init", action="store_true",
                   help="leave out --reproducible-init (the default arm of a 2xN seed-sweep design only)")
    p.add_argument("--refresh", action="store_true", help="refit even when DIR/k<K>_s<seed>.results.tsv exists")
    params.add_params_arg(p)
    p.set_defaults(func=run_lda)

    p = sub.add_parser(
        "transform", help="punkst lda-transform of a prep directory with a model matrix",
        description="Transform the hexagons of a prep directory with a model matrix (punkst lda-transform), writing "
                    "DIR/<name>.results.tsv. Command line only (not in Lambda).")
    p.add_argument("dir", metavar="DIR", help="prep directory (hex.txt, hex.json)")
    p.add_argument("--model", "-m", required=True,
                   help="model name in DIR: DIR/<model>.model.tsv (e.g. k24_s1, or the Catalog model id)")
    p.add_argument("--model-file", default=None, help="model matrix path instead of DIR/<model>.model.tsv")
    p.add_argument("--out-name", default=None, help="output name: DIR/<name>.results.tsv (default: --model)")
    p.add_argument("--overwrite", action="store_true", help="replace an existing DIR/<name>.results.tsv")
    p.set_defaults(func=run_transform)

    p = sub.add_parser(
        "sbatch", help="render a SLURM array job for a punkst fit sweep from a JSON config (not submitted)",
        description="Render a SLURM sbatch file (pts2tiles -> tiles2hex -> topic-model, or topic-model alone on a "
                    "fit prep directory) from a JSON config. The config must state hex_dist (in the INPUT's "
                    "coordinate units, not micrometres) and units_per_um; unknown keys are refused. "
                    "{{params:<module>.<key>}} tokens take values from --params. The job is never submitted. "
                    "Required keys: " + ", ".join(REQUIRED_TOP) + "; input extract|raw also needs "
                    + ", ".join(BY_INPUT["raw"]) + " and input prep needs " + ", ".join(BY_INPUT["prep"]) + ".")
    p.add_argument("config", metavar="CONFIG.json", help="sbatch config (JSON; see docs/guides/fit-sweeps.md)")
    p.add_argument("--out", "-o", required=True, metavar="FILE.sbatch", help="rendered sbatch file (made executable)")
    p.add_argument("--template", default=None, help="sbatch template (default: the packaged one)")
    params.add_params_arg(p)
    p.set_defaults(func=run_sbatch)


def _cli_only(what):
    if paths.in_lambda():
        raise UserFixableError(f"`cartoagent fit {what}` runs on the command line only, not in AWS Lambda")


# ================================================================ fit prep

def run_prep(args):
    ds = open_from_args(args)
    out = Path(args.out)
    res = fitprep.write_prep(ds, args.model or ds.model, out, rois=args.roi or None,
                             allow_remote_whole=args.allow_remote_whole, refresh=args.refresh, seed=args.seed,
                             source=getattr(args, "source", "auto"))
    if res.get("dry_run"):
        return res
    outputs = list(res["files"].values())
    route = res.get("source_route")
    inputs = {"dataset": res.get("dataset_record") or ds.provenance_record(route=route), "route": route,
              "dataset_id": ds.id, "sample": ds.sample, "model": res["model"],   # dataset_id: read by subfactorize
              "rois": [str(r) for r in (args.roi or [])]}
    prov = tools.write_provenance(out / "fit", kind="prep", inputs=inputs, outputs=outputs,
                                  params={"seed": args.seed, "allow_remote_whole": args.allow_remote_whole},
                                  notes={k: v for k, v in res.items() if k not in ("files", "dataset_record")})
    echo(f"{res['route']}: {res.get('n_hexagons')} hexagons at pitch {res['pitch']:g}"
         + (f" (measured {res['measured_pitch']:g})" if "measured_pitch" in res else "")
         + (f"; {res.get('molecules_assigned'):,} of {res.get('molecules'):,} molecules assigned"
            if "molecules" in res else ""))
    if res.get("theta_row_sum"):
        t = res["theta_row_sum"]
        how = "PMTiles, rounded and sparse" if route == "pmtiles" else "the run's results"
        echo(f"theta row sums ({how}): min {t['min']} median {t['median']} max {t['max']}")
    for o in outputs + ([str(prov)] if prov else []):
        echo(str(o))
    return dict(res, dataset=ds.name, sample=ds.sample, outputs=outputs, provenance=str(prov) if prov else None)


# ================================================================ fit lda

def _seeds(text):
    try:
        seeds = [int(s) for s in str(text).split(",") if s.strip()]
    except ValueError:
        raise UserFixableError(f"--seeds {text!r}: expected a comma list of integers, e.g. 1,2,3") from None
    if not seeds or len(set(seeds)) != len(seeds):
        raise UserFixableError(f"--seeds {text!r}: give distinct integer seeds")
    return seeds


def _prep_files(d):
    p = hexgrid.prep_paths(d)
    for key in ("hex", "meta"):
        if not p[key].exists():
            raise UserFixableError(f"{p[key]} not found: {d} is not a prep directory (run `cartoagent fit prep`)")
    return p


def run_lda(args):
    _cli_only("lda")
    d = Path(args.dir)
    pf = _prep_files(d)
    feats = Path(args.features) if args.features else pf["features"]
    if not feats.exists():
        raise UserFixableError(f"feature file {feats} not found")
    P = params.from_args(args)
    K = P.get("fit", "k", flag="--k")
    if not isinstance(K, int) or isinstance(K, bool) or K < 1:
        raise UserFixableError(f"fit.k = {K!r}: the number of topics must be a positive integer")
    n = fitprep.n_units(pf["meta"])
    n_ep = P.get("fit", "n_epochs", flag="--n-epochs", default=None,
                 provenance="CONVENTION: not given, so the epochs rule sets the epochs")
    rule = None
    if n_ep is None:
        ue = P.get("fit", "unit_epochs", flag="--unit-epochs")
        me = P.get("fit", "min_epochs", flag="--min-epochs")
        n_ep = fitprep.epochs(n, ue, me)
        rule = f"max({me}, round({ue:g} / {n})) = {n_ep}"
    mb = P.get("fit", "minibatch_size", flag="--minibatch-size", default=500,
               provenance="CONVENTION: cartloader run_ficture2 passes --minibatch-size 500")
    mct = P.get("fit", "min_count_train", flag="--min-count-train", default=None,
                provenance="CONVENTION: not passed; punkst's own default applies")
    mcf = P.get("fit", "min_count_per_feature", flag="--min-count-per-feature", default=None,
                provenance="CONVENTION: not passed; punkst's own default applies")
    rx = P.get("fit", "exclude_feature_regex", flag="--exclude-feature-regex", default=None,
               provenance="CONVENTION: not passed; no feature is excluded by name")
    extra = []
    if mcf is not None:
        extra += ["--min-count-per-feature", _num(mcf)]
    if rx is not None:
        extra += ["--exclude-feature-regex", rx]
    fits = []
    for seed in _seeds(args.seeds):
        r = fitprep.topic_model(pf["hex"], pf["meta"], feats, K, seed, d / f"k{K}_s{seed}", n_ep, minibatch=mb,
                                min_count_train=None if mct is None else _num(mct),
                                reproducible_init=not args.no_reproducible_init, sort_topics=args.sort_topics,
                                extra=extra, refresh=args.refresh)
        files = {"results": f"{r['prefix']}.results.tsv", "model": f"{r['prefix']}.model.tsv"}
        fits.append({"seed": seed, "reused": r["reused"], **files})
        echo(f"seed {seed}: " + ("reused " if r["reused"] else "") + files["results"])
    gates = P.report()
    if tools.is_dry_run():
        return {"dry_run": True, "commands": tools.commands_run(), "gates": gates}
    outputs = [f[k] for f in fits for k in ("results", "model")]
    prm = {"k": K, "seeds": [f["seed"] for f in fits], "n_units": n, "n_epochs": n_ep, "epochs_rule": rule,
           "reproducible_init": not args.no_reproducible_init, "sort_topics": args.sort_topics,
           "threads": tools.threads(), "gates": gates}
    prov = tools.write_provenance(d / f"k{K}", kind="lda", inputs={"prep": str(d), "features": str(feats)},
                                  outputs=outputs, params=prm)
    echo(f"K={K}, {len(fits)} seed(s), n_units {n:,}, epochs {n_ep}" + (f" ({rule})" if rule else ""))
    return {"dir": str(d), "k": K, "fits": fits, "n_units": n, "n_epochs": n_ep, "epochs_rule": rule,
            "reproducible_init": not args.no_reproducible_init, "gates": gates, "outputs": outputs,
            "provenance": str(prov) if prov else None}


def _num(v):
    """A count flag value as punkst reads it: '20' for 20.0."""
    v = float(v)
    return str(int(v)) if v.is_integer() else f"{v:g}"


# ================================================================ fit transform

def run_transform(args):
    _cli_only("transform")
    d = Path(args.dir)
    pf = _prep_files(d)
    model = Path(args.model_file) if args.model_file else d / f"{args.model}.model.tsv"
    if not model.exists():
        raise UserFixableError(f"model matrix {model} not found (give --model-file PATH)")
    name = args.out_name or args.model
    prefix = d / name
    res = Path(f"{prefix}.results.tsv")
    if res.exists() and not args.overwrite:
        raise UserFixableError(f"{res} exists; pass --out-name NAME for a new file, or --overwrite to replace it")
    out = fitprep.lda_transform(pf["hex"], pf["meta"], model, prefix)
    if tools.is_dry_run():
        return {"dry_run": True, "commands": tools.commands_run()}
    if not Path(out).exists():
        raise UserFixableError(f"punkst lda-transform wrote no {out}")
    prov = tools.write_provenance(prefix, kind="transform", inputs={"prep": str(d), "model": str(model)},
                                  outputs=[out], params={"threads": tools.threads()})
    echo(out)
    return {"dir": str(d), "model": str(model), "results": out, "provenance": str(prov) if prov else None}


# ================================================================ fit sbatch (port of render_sbatch.py)

POST_CMD_DELIM = "__CARTOAGENT_POST_CMD__"
PARAMS_TOKEN = re.compile(r"\{\{params:([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)\}\}")
PROFILE_TOKEN = re.compile(r"\{\{profile:[^}]*\}\}")
INPUTS = ("extract", "prep", "raw")

# Keys with no sane default: getting any of them wrong is either an immediate crash or -- worse -- a silently
# mis-scaled model.
REQUIRED_TOP = ["dataset_id", "input", "out_dir", "binary", "hex_dist", "units_per_um", "k", "array", "threads",
                "slurm"]
# input extract | raw: a molecule points TSV through pts2tiles -> tiles2hex; input prep: a `fit prep` directory.
BY_INPUT = {"extract": ["input_tsv", "skip", "columns"], "raw": ["input_tsv", "skip", "columns"],
            "prep": ["prep_dir"]}
POINT_ONLY = ("input_tsv", "skip", "columns", "pts2tiles_args", "tiles2hex_args", "tile_size", "hex_seed")
REQUIRED_COLUMNS = ["x", "y", "feature", "int"]
REQUIRED_SLURM = ["job_name", "partition", "time", "mem"]
# Every prep_* key falls back to its fit counterpart, so a misspelled `prep_mem` silently hands the prep stage the
# fit's memory: unknown slurm keys are refused.
KNOWN_SLURM = set(REQUIRED_SLURM) | {"log_dir", "prep_partition", "prep_time", "prep_mem"}

DEFAULTS = {
    "arm": "whole",
    "tile_size": 500,
    "hex_seed": 1,
    "modules": [],
    "pts2tiles_args": [],
    "tiles2hex_args": [],
    "train_args": [],
    "extra_env": {},
    "post_cmd": "",
    "expect": {},
}
# Wide open unless the config states an expectation; the rendered job then reports gate=NOGATE, not PASS.
EXPECT_DEFAULTS = {
    "hex_min": 1,
    "hex_max": 1000000000,
    "mol_per_hex_min": 0,
    "mol_per_hex_max": 1000000000,
}
# Underscore-prefixed keys are comments; anything else unknown is a typo, and a typo silently reverts what it meant.
KNOWN_TOP = (set(REQUIRED_TOP) | {k for ks in BY_INPUT.values() for k in ks} | set(DEFAULTS) | {"description"})
# Keys whose value reaches the binary as an argv array. A bare string here is not a one-element list.
ARGV_KEYS = ("pts2tiles_args", "tiles2hex_args", "train_args")


class ConfigError(UserFixableError, ValueError):
    """The sbatch config is unusable; the message names the key and why it matters (exit 4)."""


def _as_list(value, key):
    if isinstance(value, str):
        if key in ARGV_KEYS:
            raise ConfigError(
                f"{key}: expected a LIST of argv tokens, got a string. A string is shell-quoted as ONE argument, so "
                f"\"--n-epochs 2\" reaches the binary as the single unknown flag '--n-epochs 2'. Write "
                f'["--n-epochs", "2"] -- one list element per argv token.')
        return [value]
    if isinstance(value, (list, tuple)):
        return list(value)
    raise ConfigError(f"{key!r}: expected a string or list, got {type(value).__name__}")


def load_config(path):
    try:
        with open(path, encoding="utf-8") as fh:
            cfg = json.load(fh)
    except FileNotFoundError:
        raise ConfigError(f"{path}: config not found") from None
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{path}: not valid JSON ({exc})") from None
    if not isinstance(cfg, dict):
        raise ConfigError(f"{path}: top level must be a JSON object")
    return cfg


def _positive_number(cfg, key, why):
    """A positive FINITE int/float. bool is not a number here, and Python's json parses NaN/Infinity: both pass
    `> 0` checks in some form and would reach the template as 'inf'/'nan', breaking its awk arithmetic."""
    val = cfg[key]
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or val <= 0:
        raise ConfigError(f"{key}: expected a positive finite number, got {val!r}. {why}")


def _extract_columns(cfg, config_path):
    """input extract: fill `columns` and `skip` from the header of a local cartoagent Extract (a genes_all export:
    X, Y, feature, count by name; one header line) when the config leaves them out."""
    if cfg.get("input") != "extract" or ("columns" in cfg and "skip" in cfg):
        return cfg
    src = Path(str(cfg.get("input_tsv") or ""))
    if not src.is_absolute() and config_path:
        src = Path(config_path).parent / src
    if not cfg.get("input_tsv") or not src.is_file():
        return cfg
    hdr = [{"X": "x", "Y": "y", "feature": "feature", "gene": "feature", "count": "int"}.get(h, h)
           for h in read_header(src)]
    if not all(c in hdr for c in REQUIRED_COLUMNS):
        return cfg
    out = dict(cfg)
    out.setdefault("columns", {c: hdr.index(c) for c in REQUIRED_COLUMNS})
    out.setdefault("skip", 1)
    return out


def validate(cfg):
    """Raise ConfigError on the first problem, naming the key."""
    # hex_dist first and by itself: it is the one that fails silently downstream.
    if "hex_dist" not in cfg or cfg["hex_dist"] in (None, ""):
        raise ConfigError(
            "hex_dist is REQUIRED and has no default. It is the --hex-grid-dist value in the INPUT FILE'S COORDINATE "
            "UNITS, not micrometres: a 500 nm-pitch input needs 36 for an 18 um hexagon, not 18. Refusing to render "
            "a fit whose spatial scale is a guess.")
    _positive_number(cfg, "hex_dist", "It is a hexagon pitch in the input's coordinate units; 0, a negative value "
                                      "or a quoted string is not one.")
    # units_per_um is the OTHER operand of that same conversion: a 1.0 default would write a made-up hex_um into
    # PREPCHECK and the prep manifest while the fit itself looks healthy.
    if "units_per_um" not in cfg or cfg["units_per_um"] in (None, ""):
        raise ConfigError(
            "units_per_um is REQUIRED and has no default. It is how many input coordinate units make one micrometre "
            "(Stereo-seq bin1 at a 500 nm pitch = 2.0; a cartoagent Extract of a non-expansion Catalog = 1), and it "
            "is the only thing that turns hex_dist into the hex_um reported by PREPCHECK and the prep manifest. "
            "Refusing to render a fit that would report a made-up spatial scale.")
    _positive_number(cfg, "units_per_um", "It is a units-per-micrometre scale factor; 0 would make hex_um a "
                                          "division by zero.")
    if "profile" in cfg:
        raise ConfigError("profile: profile names are not read. Pass the profile directory (or a Parameter "
                          "file) with --params and write {{params:<module>.<key>}} tokens")

    missing = [k for k in REQUIRED_TOP if k not in cfg or cfg[k] in (None, "")]
    if missing:
        raise ConfigError("missing required key(s): " + ", ".join(sorted(missing)))
    mode = cfg["input"]
    if mode not in INPUTS:
        raise ConfigError(f"input: expected one of {', '.join(INPUTS)}, got {mode!r} (extract: a cartoagent Extract "
                          "molecule TSV; raw: another molecule points TSV; prep: a `cartoagent fit prep` directory)")
    missing = [k for k in BY_INPUT[mode] if k not in cfg or cfg[k] in (None, "")]
    if missing:
        raise ConfigError(f"input {mode}: missing required key(s): " + ", ".join(sorted(missing)))
    if mode == "prep":
        unused = sorted(k for k in POINT_ONLY if k in cfg)
        if unused:
            raise ConfigError(f"input prep: key(s) {', '.join(unused)} apply only to a points input (extract | raw); "
                              "a prep directory already holds its hexagons. Remove them")
    elif "prep_dir" in cfg:
        raise ConfigError(f"input {mode}: prep_dir applies only to input prep")

    if mode != "prep":
        cols = cfg["columns"]
        if not isinstance(cols, dict):
            raise ConfigError("columns: expected an object with x/y/feature/int")
        miss_c = [c for c in REQUIRED_COLUMNS if c not in cols]
        if miss_c:
            raise ConfigError("columns: missing " + ", ".join(miss_c))
        for c in REQUIRED_COLUMNS:
            # `type(v) is int` on purpose: bool is a subclass of int, so `true` would otherwise pass as column 1.
            if type(cols[c]) is not int or cols[c] < 0:
                raise ConfigError(f"columns.{c}: expected a 0-based non-negative integer column index, got "
                                  f"{cols[c]!r}")
        if len(set(cols[c] for c in REQUIRED_COLUMNS)) != len(REQUIRED_COLUMNS):
            raise ConfigError(
                "columns: indices must be distinct, got " + ", ".join(f"{c}={cols[c]}" for c in REQUIRED_COLUMNS)
                + ". Two names on one column means pts2tiles reads the same field twice and tiles2hex is handed a "
                "column of the wrong KIND; the template's runtime probe only catches x == y.")
        unknown_c = sorted(k for k in cols if not str(k).startswith("_") and k not in REQUIRED_COLUMNS)
        if unknown_c:
            raise ConfigError("columns: unknown key(s) " + ", ".join(unknown_c))

    slurm = cfg["slurm"]
    if not isinstance(slurm, dict):
        raise ConfigError("slurm: expected an object")
    miss_s = [k for k in REQUIRED_SLURM if k not in slurm or slurm[k] in (None, "")]
    if miss_s:
        raise ConfigError("slurm: missing " + ", ".join(sorted(miss_s)))
    unknown_s = sorted(k for k in slurm if not k.startswith("_") and k not in KNOWN_SLURM)
    if unknown_s:
        raise ConfigError(
            "slurm: unknown key(s) " + ", ".join(unknown_s) + " -- known keys are " + ", ".join(sorted(KNOWN_SLURM))
            + ". Every prep_* key falls back to its fit counterpart, so a typo there silently gives the prep stage "
            "the fit's partition/time/memory.")

    for k in ("k", "threads") + (("skip",) if mode != "prep" else ()):
        # bool is a subclass of int: `"k": true` would otherwise render K=1 and train a one-topic model.
        if type(cfg[k]) is not int:
            raise ConfigError(f"{k}: expected an integer (not a boolean)")

    if POST_CMD_DELIM in str(cfg.get("post_cmd", "")):
        raise ConfigError(f"post_cmd must not contain the heredoc delimiter {POST_CMD_DELIM}")

    unknown = sorted(k for k in cfg if not k.startswith("_") and k not in KNOWN_TOP)
    if unknown:
        raise ConfigError("unknown top-level key(s): " + ", ".join(unknown) + " -- known keys are "
                          + ", ".join(sorted(KNOWN_TOP)) + ". Prefix a key with '_' to make it a comment.")

    expect = cfg.get("expect") or {}
    if not isinstance(expect, dict):
        raise ConfigError("expect: expected an object with " + "/".join(sorted(EXPECT_DEFAULTS)))
    bad_expect = sorted(set(k for k in expect if not k.startswith("_")) - set(EXPECT_DEFAULTS))
    if bad_expect:
        raise ConfigError("expect: unknown key(s) " + ", ".join(bad_expect) + " -- known keys are "
                          + ", ".join(sorted(EXPECT_DEFAULTS))
                          + ". A typo here leaves that bound wide open and the job still reports a gate.")
    for key in expect:
        if key.startswith("_"):
            continue
        v = expect[key]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ConfigError(f"expect.{key}: expected a finite number, got {v!r}")

    for key in ARGV_KEYS:
        if key in cfg:
            _as_list(cfg[key], key)
    return cfg


def _token_sites(cfg):
    """Strings of the keys where {{params:..}} tokens are resolved."""
    for key in ARGV_KEYS:
        for a in cfg.get(key) or []:
            if isinstance(a, str):
                yield a
    for v in (cfg.get("extra_env") or {}).values() if isinstance(cfg.get("extra_env"), dict) else []:
        if isinstance(v, str):
            yield v
    pc = cfg.get("post_cmd")
    for v in ([pc] if isinstance(pc, str) else pc if isinstance(pc, (list, tuple)) else []):
        if isinstance(v, str):
            yield v


def resolve_param_tokens(cfg, P):
    """Substitute {{params:<module>.<key>}} tokens with the values of the Parameter files in P. Returns a copy.
    A token no file declares raises ConfigError naming module.key (never a default); an earlier {{profile:..}}
    token is refused with the cartoagent spelling."""
    for s in _token_sites(cfg):
        m = PROFILE_TOKEN.search(s)
        if m:
            raise ConfigError(f"{m.group(0)}: profile tokens are not read; write "
                              "{{params:<module>.<key>}} and pass the profile directory with --params")

    def sub(s):
        def one(m):
            mod, key = m.group(1), m.group(2)
            try:
                val = P.get(mod, key)
            except params.ParamsRequired as exc:
                raise ConfigError(str(exc)) from None
            if isinstance(val, bool) or not isinstance(val, (str, int, float)):
                raise ConfigError(f"{mod}.{key} must be a string or a number to render into the sbatch, got {val!r}")
            return str(val)
        return PARAMS_TOKEN.sub(one, s)

    out = copy.deepcopy(cfg)
    for key in ARGV_KEYS:
        if isinstance(out.get(key), list):
            out[key] = [sub(a) if isinstance(a, str) else a for a in out[key]]
    if isinstance(out.get("extra_env"), dict):
        out["extra_env"] = {k: sub(v) if isinstance(v, str) else v for k, v in out["extra_env"].items()}
    pc = out.get("post_cmd")
    if isinstance(pc, str):
        out["post_cmd"] = sub(pc)
    elif isinstance(pc, (list, tuple)):
        out["post_cmd"] = [sub(x) if isinstance(x, str) else x for x in pc]
    return out


def build_substitutions(cfg, config_path, template_path):
    merged = dict(DEFAULTS)
    merged.update(cfg)
    expect = dict(EXPECT_DEFAULTS)
    expect.update({k: v for k, v in (merged.get("expect") or {}).items() if not k.startswith("_")})
    mode = merged["input"]
    slurm = merged["slurm"]
    out_dir = str(merged["out_dir"]).rstrip("/")
    log_dir = slurm.get("log_dir") or (out_dir + "/logs")

    modules = _as_list(merged["modules"], "modules")
    module_block = "\n".join("module load " + m for m in modules) if modules else ": # no modules configured"
    extra_env = merged["extra_env"] or {}
    if not isinstance(extra_env, dict):
        raise ConfigError("extra_env: expected an object of NAME -> value")
    bad = sorted(k for k in extra_env if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(k)))
    if bad:
        raise ConfigError("extra_env: not a shell variable name: " + ", ".join(map(str, bad)))
    env_block = ("\n".join("export {}={}".format(k, shlex.quote(str(v))) for k, v in sorted(extra_env.items()))
                 if extra_env else ": # no extra_env configured")
    post_cmd = merged["post_cmd"]
    if isinstance(post_cmd, (list, tuple)):
        post_cmd = "\n".join(str(x) for x in post_cmd)
    post_cmd = str(post_cmd)

    def argjoin(key):
        return " ".join(shlex.quote(str(a)) for a in _as_list(merged[key], key))

    cols = merged.get("columns") or {}
    points = mode != "prep"
    return {
        "JOB_NAME": str(slurm["job_name"]),
        "PARTITION": str(slurm["partition"]),
        "TIME": str(slurm["time"]),
        "MEM": str(slurm["mem"]),
        "ARRAY": str(merged["array"]),
        "LOG_DIR": log_dir,
        "PREP_PARTITION": str(slurm.get("prep_partition", slurm["partition"])),
        "PREP_TIME": str(slurm.get("prep_time", slurm["time"])),
        "PREP_MEM": str(slurm.get("prep_mem", slurm["mem"])),
        "CONFIG_PATH": str(config_path),
        "TEMPLATE_PATH": str(template_path),
        "RENDER_DATE": datetime.date.today().isoformat(),
        "DATASET_ID": str(merged["dataset_id"]),
        "ARM": str(merged["arm"]),
        "INPUT_MODE": mode,
        "INPUT_TSV": str(merged["input_tsv"]) if points else "",
        "PREP_IN": str(merged["prep_dir"]).rstrip("/") if not points else "",
        "OUT_DIR": out_dir,
        "BINARY": str(merged["binary"]),
        "HEX_DIST": str(merged["hex_dist"]),
        "UNITS_PER_UM": str(merged["units_per_um"]),
        "K": str(merged["k"]),
        "THREADS": str(merged["threads"]),
        "TILE_SIZE": str(merged["tile_size"]),
        "HEX_SEED": str(merged["hex_seed"]),
        "SKIP": str(merged["skip"]) if points else "",
        "ICOL_X": str(cols["x"]) if points else "",
        "ICOL_Y": str(cols["y"]) if points else "",
        "ICOL_FEATURE": str(cols["feature"]) if points else "",
        "ICOL_INT": str(cols["int"]) if points else "",
        "PTS2TILES_ARGS": argjoin("pts2tiles_args"),
        "TILES2HEX_ARGS": argjoin("tiles2hex_args"),
        "TRAIN_ARGS": argjoin("train_args"),
        "EXPECT_HEX_MIN": str(expect["hex_min"]),
        "EXPECT_HEX_MAX": str(expect["hex_max"]),
        "EXPECT_MOLHEX_MIN": str(expect["mol_per_hex_min"]),
        "EXPECT_MOLHEX_MAX": str(expect["mol_per_hex_max"]),
        "MODULES": module_block,
        "EXTRA_ENV": env_block,
        "POST_CMD": post_cmd,
    }


def render(config_path, template_path=TEMPLATE, P=None):
    """(text, gates): the rendered sbatch and the Parameter-file values it substituted (params.Params.report())."""
    P = P if P is not None else params.Params.none()
    cfg = validate(_extract_columns(load_config(config_path), config_path))
    cfg = resolve_param_tokens(cfg, P)
    # again on the EXPANDED config: a value substituted into post_cmd could carry the heredoc delimiter (or anything
    # else validate refuses) past the first check, which saw only the {{params:...}} token
    cfg = validate(cfg)
    subs = build_substitutions(cfg, config_path, template_path)
    stray = sorted(set(m.group(0) for v in subs.values() for pat in (PARAMS_TOKEN, PROFILE_TOKEN)
                       for m in pat.finditer(v)))
    if stray:
        raise ConfigError("token(s) " + ", ".join(stray) + " sit in a key the renderer does not resolve tokens in -- "
                          "only train_args / pts2tiles_args / tiles2hex_args elements, extra_env values and post_cmd "
                          "are; write the value there or move the key")
    try:
        text = Path(template_path).read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ConfigError(f"template {template_path} not found") from None
    for key, val in subs.items():
        text = text.replace("@@" + key + "@@", val)
    leftover = sorted(set(tok for tok in text.split("@@")[1::2]
                          if tok and "\n" not in tok and tok.replace("_", "").isalnum() and tok.isupper()))
    if leftover:
        raise ConfigError("template placeholder(s) never substituted: " + ", ".join("@@%s@@" % t for t in leftover)
                          + " -- template and renderer are out of sync")
    return text, P.report()


def run_sbatch(args):
    _cli_only("sbatch")
    P = params.from_args(args)
    if args.template is None:              # resolved here, so the parser (and the CLI page) holds no machine path
        args.template = str(TEMPLATE)
    text, gates = render(args.config, args.template, P)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    os.chmod(out, 0o755)
    cfg = load_config(args.config)
    for g in gates:
        echo(f"params value {g['module']}.{g['key']}={g['value']} ({g.get('class')}, {g.get('origin')})")
    prov = tools.write_provenance(out.with_suffix(""), kind="sbatch", inputs={"config": str(args.config),
                                  "template": str(args.template), "params": list(args.params or [])},
                                  outputs=[str(out)], params={"gates": gates})
    log_dir = (cfg.get("slurm") or {}).get("log_dir") or str(cfg.get("out_dir", "")).rstrip("/") + "/logs"
    echo(f"wrote {out} (input {cfg.get('input')}, K={cfg.get('k')}, array {cfg.get('array')}); not submitted. "
         f"Create {log_dir} first, then submit prep with --array=0 and the fit array after it (see the file header)")
    return {"sbatch": str(out), "input": cfg.get("input"), "dataset_id": cfg.get("dataset_id"), "k": cfg.get("k"),
            "array": cfg.get("array"), "hex_dist": cfg.get("hex_dist"), "units_per_um": cfg.get("units_per_um"),
            "log_dir": log_dir, "gates": gates, "submitted": False, "provenance": str(prov) if prov else None}
