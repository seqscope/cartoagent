"""`cartoagent models qc`: choosing among the published K of one Dataset (method: cartoagent/modelqc.py).

    cartoagent models qc DATASET -s S -o qc/kidney                          # Models, hexagons: the two K rules
    cartoagent models qc DATASET --sample all --cells -r roi.geojson -o qc/ms  # + the step rule on cells
    cartoagent models qc DATASET -s S --quick -o qc/quick                    # model matrices only: the screen

Outputs (OUT = -o):
  OUT.models.tsv       one row per Model: K, block and 6-NN coherence, noise layers, twins, xk and best r to the
                       neighbouring K, screen counts, cell measures, seed stability, the verdicts of the region
                       (K_low) and programs (K_fine) rules and the step verdict
  OUT.steps.tsv        one row per step lo > hi (every pair of Models, smaller K first): hexagon kept / split / lost /
                       new, cell fates and split classes (--cells), and the step rule's judgement of the steps it took
  OUT.factors.tsv      one row per factor: mass, eff_genes, coherence, noise flags, twins, xk, best r, class
  OUT.splits.tsv       --cells: each extra child of a SPLIT with its mixing index and class
  OUT.sensitivity.tsv  --cells: the step rule's choice on the earlier ksel script's 27-setting grid
  OUT.models-qc.provenance.json

Cells and values that were not measured read 'not measured' and are listed in the result's `not_measured`.
"""

import logging
import time

import numpy as np
import pandas as pd

from cartoagent import modelqc as MQ, params, roi as roimod, summaries as S, tools
from cartoagent.cli import add_dataset_args, add_group, add_output_args, echo, stripped
from cartoagent.errors import AmbiguousError, UserFixableError
from cartoagent.tsv import read_tsv, write_tsv

log = logging.getLogger("cartoagent")

START = ("No default: a value set on one or two other datasets is not a default for yours. Give it here or as "
         "{mod}.{key} in --params; the earlier starting value ({src}) is in the repository's {example}")


def _h(key, what):
    """Flag help: no default, and where the earlier starting value came from (and on what it was checked)."""
    prov = MQ.REQUIRED_KEYS[key]
    parts = [x.strip() for x in prov.split(";")]
    parts = [x[len("starting value, "):] if x.startswith("starting value, ") else x for x in parts
             if x and x != "starting value"]
    return (f"{what}. " + START.format(src="; ".join(parts), mod=MQ.MODULE, key=key, example=MQ.EXAMPLE)
            ).replace("%", "%%")


#: flag option -> Parameter file key (models_qc.<key>)
FLAGS = {"min_gain": "--min-gain", "max_lost": "--max-lost", "max_ghost": "--max-ghost",
         "noise_max_share": "--noise-max-share", "twin_max_share": "--twin-max-share",
         "distinct_max": "--distinct-max", "low_coh_tol": "--low-coh-tol", "low_stab_tol": "--low-stab-tol",
         "fine_coh_tol": "--fine-coh-tol", "fine_stab_tol": "--fine-stab-tol",
         "min_cells": "--min-cells", "art_share": "--art-share", "min_coverage": "--min-coverage"}


def register(subparsers):
    sub = add_group(subparsers, "models", help="quality of a Dataset's factor Models; choosing among published K")
    p = sub.add_parser(
        "qc", help="per-Model quality and what each step to a larger K buys (coherence, noise, near-duplicate factors, xk, cells)",
        description="Compare the published factor Models (t{w}-f{n}) of one Dataset to choose K. Per Model: "
                    "coherence (variance surviving block averaging, and 6-NN agreement of the hexagon labels), "
                    "noise layers (tiny, incoherent, artefact), near-duplicate factor pairs (two factors with almost the same gene "
                    "profile), xk (best gene-profile "
                    "cosine to the other Models) and best r against the neighbouring K on the same hexagons, with two "
                    "K rules: the region rule (K_low, tissue regions) and the programs rule (K_fine). Per step "
                    "to a larger K, with --cells: on segmented cells, each substantial factor is KEPT, SPLIT (into "
                    "SEPARATE cells or the SAME cells), DISSOLVED or SCATTERED, and a larger K is accepted only when "
                    "its real gain reaches --min-gain. The result is an accepted K with its reasons, or None. It is a "
                    "suggestion: the user chooses K. 'Tissue owned' (the share of hexagons a factor dominates) is "
                    "never used: hexagon posteriors flatten as K grows. With --sample all every Sample of a "
                    "Multi-sample dataset is read and pooled (its jointly fitted Models).",
        epilog="Rules. Both K rules (hexagons) stop at the first K whose noise layers exceed "
               "max(1, noise_max_share * K) and pick the largest passing K. Region rule (K_low): 6-NN coherence >= "
               "best - low_coh_tol, near-duplicate pairs <= max(1, twin_max_share * K) and, with --seed-groups, seed ARI >= "
               "best - low_stab_tol. Programs rule (K_fine): 6-NN coherence >= best - fine_coh_tol and, with "
               "--seed-groups, seed matched share >= best - fine_stab_tol; no near-duplicate rule. Coherence and near-duplicates get "
               "worse as K grows, so the region rule usually picks the smaller K. Without --cells the accepted K is "
               "the programs rule's pick and the region rule's pick is reported next to it. Step rule (--cells): walk "
               "up from the smallest K, each larger K against the last accepted one; accept it when real gain (new "
               "substantial factors + separate-cell children) >= min_gain and >= same-cell partitions, lost "
               "substantial mass <= max_lost and every Sample keeps >= 1 - max_ghost of its molecules on substantial "
               "factors. As in the earlier ksel script, the K rules do not gate the step rule unless --gate-k-rule is given; their "
               "verdicts are reported next to it. Screen (--quick): "
               "every Sample >= min_coverage on informative factors, then most informative, then the smallest K "
               f"within keep_frac. Thresholds have no default (one Parameter file module, {MQ.MODULE}: "
               f"{', '.join(MQ.REQUIRED_KEYS)}); a run without them exits 4 and names every missing one. The "
               f"the earlier starting values, with where each came from, are in the repository's {MQ.EXAMPLE}: "
               f"`cartoagent params init --from {MQ.EXAMPLE} -o PARAMS.yaml`, review each value, then pass "
               f"--params PARAMS.yaml. Generic values keep a default: {', '.join(MQ.CODE_DEFAULTS)}.")
    add_dataset_args(p, model=False, roi=True, positional=True)
    add_output_args(p)
    params.add_params_arg(p)
    p.add_argument("--models", default="auto", type=stripped, metavar="auto|M1,M2,..",
                   help="Models to compare: auto (default) = every factor Model (t{w}-f{n}) of the Dataset; when "
                        "they were fitted on different hexagon widths, exit 3 lists the groups")
    p.add_argument("--bbox", help="restrict hexagons and molecules to xmin,ymin,xmax,ymax (um)")
    S.add_source_arg(p, "Route of the hexagons and (--cells) molecules: auto (a Run directory's FICTURE2 output when "
                        "it has the files, else the Catalog's PMTiles), pmtiles (the Catalog route; reproduces the "
                        "public numbers), fic (the local output only; exit 4 when unavailable). The Routes taken are "
                        "in the provenance [auto]")
    p.add_argument("--cells", action="store_true",
                   help="also read one molecule Extract with every Model's decode Layer and the cell ids, and judge "
                        "each step on segmented cells (the step rule). Use -r / --bbox to sample tiles of a large "
                        "Sample")
    p.add_argument("--gate-k-rule", action="store_true",
                   help="--cells: never accept a K that fails the programs (K_fine) rule, and start the step walk at "
                        "the smallest K that passes it. Off by default, as in the earlier ksel script: the K rules only report")
    p.add_argument("--quick", action="store_true",
                   help="model matrices and published pseudobulk only (no hexagons, no cells): the screen")
    p.add_argument("--artefact", default=None, metavar="GENE,GENE",
                   help="genes that mark an artefact (each must be in every model matrix); without it the artefact "
                        "check is not measured and noise = tiny or incoherent")
    p.add_argument("--seed-groups", action="append", default=[], metavar="K:M1,M2",
                   help="Models that are seeds of one K (repeatable); M1 represents that K, the others give seed "
                        "stability (ARI of hexagon labels, matched share of factors). Without it seed stability reads "
                        f"'{MQ.SEED_NOT_MEASURED}'")
    p.add_argument("--controls", default=None, metavar="TSV",
                   help="presence controls for the screen: columns control (negative|positive), samples (comma "
                        "list of Sample keys) and genes (or lift_genes_checked); without it presence is not measured")
    g = p.add_argument_group("thresholds (no defaults; flags override --params)")
    g.add_argument("--min-gain", type=int, default=None, help=_h("min_gain", "step rule: real gain needed"))
    g.add_argument("--max-lost", type=float, default=None, help=_h("max_lost", "step rule: lost substantial mass"))
    g.add_argument("--max-ghost", type=float, default=None,
                   help=_h("max_ghost", "step rule: worst Sample's share of molecules off substantial factors"))
    g.add_argument("--noise-max-share", type=float, default=None,
                   help=_h("noise_max_share", "K rules: the walk stops at the first K whose noise layers / K "
                                              "exceed this"))
    g.add_argument("--twin-max-share", type=float, default=None,
                   help=_h("twin_max_share", "region rule: at most this many near-duplicate factor pairs per factor"))
    g.add_argument("--distinct-max", type=float, default=None,
                   help=_h("distinct_max", "beta cosine at or above which two factors of one Model count as near-duplicates"))
    g.add_argument("--low-coh-tol", type=float, default=None,
                   help=_h("low_coh_tol", "region rule (K_low): 6-NN coherence within this of the best"))
    g.add_argument("--low-stab-tol", type=float, default=None,
                   help=_h("low_stab_tol", "region rule (K_low, --seed-groups): seed ARI within this of the best"))
    g.add_argument("--fine-coh-tol", type=float, default=None,
                   help=_h("fine_coh_tol", "programs rule (K_fine): 6-NN coherence within this of the best"))
    g.add_argument("--fine-stab-tol", type=float, default=None,
                   help=_h("fine_stab_tol", "programs rule (K_fine, --seed-groups): seed matched share within this "
                                            "of the best"))
    g.add_argument("--min-cells", type=int, default=None,
                   help=_h("min_cells", "--cells: a factor is substantial with this many dominated cells in one "
                                        "Sample; lower it for an ROI sample"))
    g.add_argument("--art-share", type=float, default=None,
                   help=_h("art_share", "noise: beta share on the --artefact genes at or above this"))
    g.add_argument("--min-coverage", type=float, default=None,
                   help=_h("min_coverage", "screen: every Sample keeps this share on informative factors"))
    p.set_defaults(func=run)


# ---------------------------------------------------------------- inputs

def _sample_keys(args):
    """Sample keys: every Sample for --sample all, else [the --sample given]."""
    from cartoagent.dataset import open_from_args
    if (args.sample or "").lower() != "all":
        return [args.sample]
    try:
        ds = open_from_args(args, sample=None)
    except AmbiguousError as e:
        if not getattr(e, "needs_sample", False) or e.choices is None:
            raise
        return list(e.choices)
    return list(ds.samples) or [None]


def _parse_seed_groups(items):
    """[(K label, [models])] from 'K:M1,M2' items."""
    out = []
    for it in items:
        k, sep, ms = str(it).partition(":")
        mods = [m.strip() for m in ms.split(",") if m.strip()]
        if not sep or not k.strip() or len(mods) < 2:
            raise UserFixableError(f"--seed-groups needs K:M1,M2 (at least two Models), got '{it}'")
        out.append((k.strip(), mods))
    return out


def select_models(ds, spec, seed_groups):
    """(representative Models sorted by K, {seed model: representative}, {model: K}). auto = every lda Model of the
    Dataset; Models of several hexagon widths -> exit 3 with one choice per width."""
    from cartoagent.annotate.vetting import _width
    from cartoagent.dataset import canonical_model_id, normalize_kind
    lda = [m["id"] for m in ds.models() if normalize_kind(m["kind"]) == "lda"]
    if (spec or "auto").lower() == "auto":
        mids = list(lda)
        widths = {}
        for m in mids:
            widths.setdefault(_width(m), []).append(m)
        if len(widths) > 1:
            choices = [",".join(v) for v in widths.values()]
            raise AmbiguousError(f"{ds.name}/{ds.sample}: factor Models of {len(widths)} hexagon widths "
                                 f"({', '.join(map(str, widths))}); pass --models with the Models to compare",
                                 choices=choices)
    else:
        mids = []
        for item in spec.split(","):
            if item.strip():
                mid = ds.entry(canonical_model_id(item.strip()))["id"]
                if mid not in mids:
                    mids.append(mid)
    seeds = {}
    for _k, mods in seed_groups:
        ids = [ds.entry(canonical_model_id(m))["id"] for m in mods]
        for m in ids:
            if m not in mids:
                mids.append(m)
        for m in ids[1:]:
            if m in seeds and seeds[m] != ids[0]:
                raise UserFixableError(f"--seed-groups: {m} is in two groups")
            seeds[m] = ids[0]
    bad = [m for m in mids if m not in lda and m not in seeds]
    if bad:
        raise UserFixableError(f"models qc compares factor Models (t{{w}}-f{{n}}); not one: {', '.join(bad)}")
    cell_like = [m for m in seeds if ds.entry(m)["kind"] in ("cell", "square")]
    if cell_like:   # a seed may carry another id (a refit of the same K), but must be a factor model
        raise UserFixableError(f"--seed-groups: {', '.join(cell_like)} is a cell or square-bin model")
    Ks = {m: int(ds.n_factors(m)) for m in mids}
    reps = sorted([m for m in mids if m not in seeds], key=lambda m: (Ks[m], m))
    if len(reps) < 2:
        raise UserFixableError(f"models qc needs at least two Models to compare, got {', '.join(reps) or 'none'}")
    same = [k for k in set(Ks[m] for m in reps) if sum(Ks[m] == k for m in reps) > 1]
    if same:
        log.warning("models qc: several Models with K = %s are compared as steps; if they are seeds of one K, "
                    "pass --seed-groups", ",".join(map(str, sorted(same))))
    return reps, seeds, Ks


def _matrix(ds, mid):
    """(genes, B (G, K) with columns 0..K-1)."""
    from cartoagent.annotate.vetting import model_ref
    mat = model_ref(ds, mid).matrix
    cols = sorted(int(c) for c in mat.columns)
    if cols != list(range(len(cols))):
        raise UserFixableError(f"{mid}: model matrix factor columns are not 0..K-1 ({cols[:6]}...)")
    return list(mat.index.astype(str)), mat[cols].to_numpy(np.float64)


def _pseudobulk(ds, mid, K):
    """(K,) decoded counts per factor in this Sample from the published pixel pseudobulk, or None."""
    try:
        p = ds.pixel_pseudobulk(mid)
    except UserFixableError:
        return None
    if p is None:
        return None
    df = read_tsv(p)
    df = df.set_index(df.columns[0])
    out = np.zeros(K)
    for c in df.columns:
        if str(c).lstrip("-").isdigit() and 0 <= int(c) < K:
            out[int(c)] = float(pd.to_numeric(df[c], errors="coerce").fillna(0).sum())
    return out


def _read_controls(path):
    if not path:
        return None
    df = pd.read_csv(path, sep="\t", dtype=str, comment="#").fillna("")
    miss = [c for c in ("control", "samples") if c not in df.columns]
    if miss or not ({"genes", "lift_genes_checked"} & set(df.columns)):
        raise UserFixableError(f"{path}: needs columns control, samples and genes (or lift_genes_checked)")
    bad = sorted(set(df["control"]) - {"negative", "positive"})
    if bad:
        raise UserFixableError(f"{path}: control must be negative or positive, got {', '.join(bad)}")
    return df.to_dict("records")


# ---------------------------------------------------------------- run

def run(args):
    t0 = time.time()
    from cartoagent.annotate.vetting import best_matches, model_ref
    from cartoagent.dataset import open_from_args
    from cartoagent import molecules as M
    if args.quick and args.cells:
        raise UserFixableError("--quick reads no hexagons or cells; drop --quick or --cells")
    if args.gate_k_rule and not args.cells:
        raise UserFixableError("--gate-k-rule gates the step rule; add --cells or drop --gate-k-rule")
    P = params.from_args(args)
    s = MQ.settings(P, FLAGS)
    seed_groups = _parse_seed_groups(args.seed_groups)
    keys = _sample_keys(args)
    multi = (args.sample or "").lower() == "all"
    dss = [open_from_args(args, sample=k) for k in keys]
    ds0 = dss[0]
    sample_names = [d.sample for d in dss]
    reps, seeds, Ks = select_models(ds0, args.models, seed_groups)
    mids = reps + [m for m in seeds if m not in reps]
    rois = [r for path in args.roi for r in roimod.load_rois(path)] or None
    bbox = S.parse_bbox(args.bbox)
    not_measured = []
    if tools.is_dry_run():
        return {"dataset": ds0.name, "samples": sample_names, "models": reps, "seeds": seeds, "dry_run": True}

    # ---- model matrices: eff_genes, twins, artefact, xk, seed matching
    genes, B = {}, {}
    for m in mids:
        genes[m], B[m] = _matrix(ds0, m)
        if B[m].shape[1] != Ks[m]:
            Ks[m] = B[m].shape[1]
    art = [g.strip() for g in (args.artefact or "").split(",") if g.strip()]
    art_idx = {}
    for m in mids:
        gi = {g: i for i, g in enumerate(genes[m])}
        miss = [g for g in art if g not in gi]
        if miss:
            raise UserFixableError(f"--artefact gene(s) not in the {m} model matrix: {', '.join(miss)}")
        art_idx[m] = np.array([gi[g] for g in art], np.int64)
    if not art:
        not_measured.append("artefact check: no --artefact genes (noise = tiny or incoherent)")
    twins = {m: MQ.twin_pairs(B[m], s["distinct_max"]) for m in mids}
    refs = {m: model_ref(ds0, m) for m in mids}
    xk = {a: {} for a in reps}
    for a in reps:
        for b in reps:
            if a != b:
                xk[a][b] = best_matches(refs[a], refs[b])[0].set_index("factor")

    # ---- screen (pseudobulk coverage, optional presence controls)
    C = {m: [] for m in reps}
    cov_source = "pixel pseudobulk per Sample"
    for d in dss:
        for m in reps:
            C[m].append(_pseudobulk(d, m, Ks[m]))
    if any(v is None for m in reps for v in C[m]):
        cov_source = "model matrix mass (no published pixel pseudobulk)"
        not_measured.append("per-Sample coverage: no published pixel pseudobulk; the screen used model matrix mass")
        C = {m: B[m].sum(0)[None, :] for m in reps}
        cov_keys = ["all"]
    else:
        C = {m: np.vstack(C[m]) for m in reps}
        cov_keys = sample_names
    ctrl_rows = _read_controls(args.controls)
    npres = {}
    if ctrl_rows is None:
        not_measured.append("presence: no --controls (informative = enough genes, mass, not a duplicate)")
    elif cov_keys == ["all"]:
        raise UserFixableError("--controls needs the published per-Sample pixel pseudobulk, which is missing")
    else:
        for m in reps:
            ctrl = MQ.map_controls(ctrl_rows, genes[m], B[m], cov_keys)
            W = C[m] / np.maximum(C[m].sum(1, keepdims=True), 1e-300)
            _fl, R = MQ.calls(W, ctrl)
            npres[m] = (R >= s["present"]).sum(0)
    screen_rows, inf_of = [], {}
    for i, m in enumerate(reps):
        inf, dup, row = MQ.screen_calls(B[m], C[m], s, npres.get(m))
        inf_of[m] = inf
        row = dict(model=m, K=Ks[m], **row)
        row["coverage_min_sample_key"] = cov_keys[row.pop("coverage_min_sample_index")]
        if i:
            p = reps[i - 1]
            VA, VB = MQ.sqrt_basis(B[m])[:, inf], MQ.sqrt_basis(B[p])[:, inf_of[p]]
            if genes[m] == genes[p] and inf.any() and inf_of[p].any():
                X = VA.T @ VB
                row["new_vs_smaller"] = int((X.max(1) < s["new_cos"]).sum())
                row["lost_vs_smaller"] = int((X.max(0) < s["new_cos"]).sum())
        screen_rows.append(row)
    screen_pick, screen_text = MQ.choose(screen_rows, s["min_coverage"], s["keep_frac"])

    # ---- hexagons: coherence, noise, twins, best r, kept / split / lost / new
    hexc = fstats = None
    routes = set()   # the concrete Routes of the hexagon / molecule reads (provenance)
    seed_stab = {}
    labels_all = {m: [] for m in mids}
    if args.quick:
        not_measured += ["hexagon measures (--quick): coherence, noise layers, best r, steps on hexagons",
                         "K rules, region and programs (--quick)"]
    else:
        hexc = MQ.HexCompare(reps, Ks, B, s["block_um"])
        nbrs, off = [], 0
        for d in dss:
            frames = {}
            for m in mids:
                hx = M.load_hexes(d, rois=rois, model=m, bbox=bbox, source=args.source)
                routes.add(hx.attrs.get("route"))
                frames[m] = MQ.hex_frame(hx, Ks[m])
            if any(len(f[0]) == 0 for f in frames.values()):
                log.warning("models qc: %s/%s has no hexagons in the region; skipped", d.name, d.sample)
                continue
            xy, Pm, lab = MQ.align_hexes(frames)
            hexc.add_sample(d.sample, xy, {m: Pm[m] for m in reps})
            nbrs.append(MQ.neighbours(xy, s["coherence_neighbours"]) + off)
            off += len(xy)
            for m in mids:
                labels_all[m].append(lab[m])
        if not nbrs:
            raise UserFixableError("no hexagons in the region of any Sample")
        hexc.finish().classify(s)
        nbr = np.vstack(nbrs)
        lab = {m: np.concatenate(labels_all[m]) for m in mids}
        fstats = {m: MQ.fit_stats(lab[m], nbr, B[m], art_idx[m], s["tiny_share"], s["incoh"], s["art_share"],
                                  s["distinct_max"]) for m in mids}
    groups = {}
    for m, rep in seeds.items():
        groups.setdefault(rep, [rep]).append(m)
    for rep, members in groups.items():
        aris, fracs = [], []
        for a, b in [(x, y) for i, x in enumerate(members) for y in members[i + 1:]]:
            if fstats is not None:
                aris.append(MQ.adjusted_rand(lab[a], lab[b]))
            if genes[a] == genes[b] and Ks[a] == Ks[b]:
                fracs.append(MQ.hungarian_matched(B[a], B[b], s["match_cos_min"])[0] / Ks[a])
        rec = {"seeds": members, "ari_mean": float(np.mean(aris)) if aris else None,
               "ari_min": float(np.min(aris)) if aris else None,
               "matched_frac": float(np.mean(fracs)) if fracs else None}
        for m in members:
            seed_stab[m] = rec
    if not seeds:
        not_measured.append(f"seed stability: {MQ.SEED_NOT_MEASURED}; pass --seed-groups K:M1,M2 (the K rules "
                            "then have no stability condition)")

    # ---- the two K rules (ksuggest K_low = region, K_fine = programs)
    krules = None
    if fstats is not None:
        T = pd.DataFrame([{"model": m, "k": Ks[m], "coherence": fstats[m][1], "twins": fstats[m][3],
                           "noise": sum(r["noise"] for r in fstats[m][0]),
                           "seed_ari": (seed_stab.get(m) or {}).get("ari_mean"),
                           "seed_matched": (seed_stab.get(m) or {}).get("matched_frac")} for m in reps])
        krules = MQ.k_rules(T, s)
    prog_reasons = krules["programs"]["reasons"] if krules else {}

    # ---- cells: fates and the step rule
    cl = cst = None
    cell_steps, splits, step_rows, step_pick, sens = {}, [], [], None, []
    if args.cells:
        cells, smp, labs = [], [], {m: [] for m in reps}
        off = 0
        for i, d in enumerate(dss):
            df = M.load_molecules(d, rois=rois, layers=list(reps), bbox=bbox, source=args.source)
            routes.add(df.attrs.get("route"))
            c, sm, lb = MQ.molecule_labels(df, reps, i, off)
            off = int(c.max()) + 1 if len(c) else off
            cells.append(c)
            smp.append(sm)
            for m in reps:
                labs[m].append(lb[m])
        cell = np.concatenate(cells) if cells else np.zeros(0, np.int64)
        if not len(cell):
            raise UserFixableError("no molecule in a segmented cell (cell_id) in the region: the step rule needs "
                                   "cell ids; drop --cells")
        cl = MQ.CellLabels(cell, np.concatenate(smp), {m: np.concatenate(labs[m]) for m in reps},
                           {m: Ks[m] for m in reps}, sample_names)
        cst = cl.model_stats(s)
        for i, lo in enumerate(reps):
            for hi in reps[i + 1:]:
                cell_steps[f"{lo}>{hi}"], sp = cl.step(lo, hi, cst, s)
                splits += sp
        kcmp = {"steps": [dict(step=f"{lo}>{hi}", **hexc.step(lo, hi, s))
                          for i, lo in enumerate(reps) for hi in reps[i + 1:]]}
        kcells = {"summary": [dict(model=m, **cl.summary(cst, m)) for m in reps], "steps": cell_steps}
        gate = prog_reasons if args.gate_k_rule else None
        step_pick, step_rows = MQ.step_rule(reps, kcmp, kcells, s["min_gain"], s["max_ghost"], s["max_lost"],
                                            screen=gate, screen_name=MQ.PROGRAMS_RULE)
        sens = MQ.step_sensitivity(reps, kcmp, kcells, screen=gate, screen_name=MQ.PROGRAMS_RULE)
    elif not args.quick:
        not_measured.append("step rule: needs --cells (segmented cells and per-molecule labels)")

    # ---- the accepted K
    def verdicts(m):
        return "; ".join(f"{krules[k]['rule']}: {krules[k]['reasons'][m]}" for k in ("programs", "region"))

    also = ({krules[k]["rule"]: krules[k]["pick"] for k in ("programs", "region")} if krules else {})
    if args.cells:
        gated = args.gate_k_rule
        first = next((m for m in reps if prog_reasons.get(m) == "ok"), None) if gated else reps[0]
        rule, pick = "step rule", step_pick
        text = MQ.step_text(s["min_gain"], s["max_ghost"], s["max_lost"], first) + (
            f" (only K that pass the {MQ.PROGRAMS_RULE}: --gate-k-rule)" if gated else
            " (the K rules do not gate it; their verdicts are reported)")
        reasons = [f"{r['step']}: {'accepted' if r['accepted'] else 'rejected: ' + r['why_not']}"
                   + (f" [{verdicts(r['step'].split('>')[1])}]" if krules else "") for r in step_rows]
        if not reasons:
            reasons = ([f"{first}: the only K that passes the {MQ.PROGRAMS_RULE}"] if first else
                       [f"no K passes the {MQ.PROGRAMS_RULE}: " + "; ".join(f"{m}: {prog_reasons[m]}"
                                                                           for m in reps)])
    elif not args.quick:
        pr = krules["programs"]
        rule, pick = pr["rule"], pr["pick"]
        text = (f"{pr['text']}. The {MQ.REGION_RULE} ({krules['region']['text']}) picks "
                f"{krules['region']['pick'] or 'None'}: the K for tissue regions, usually smaller")
        reasons = [f"{m}: {verdicts(m)}" for m in reps]
    else:
        rule, pick, text = "screen", screen_pick["model"], screen_text
        reasons = [f"{r['model']}: informative {r['informative']}, worst Sample coverage "
                   f"{r['coverage_min_sample']:.3f} ({r['coverage_min_sample_key']})" for r in screen_rows]
    accepted = {"model": pick, "K": Ks.get(pick) if pick else None, "rule": rule, "rule_text": text,
                "reasons": reasons, "k_rule_picks": also or None}

    # ---- tables
    out = tools.ensure_parent(args.out)
    models_tsv = _models_table(reps, seeds, Ks, mids, twins, B, xk, screen_rows, hexc, fstats, cl, cst, seed_stab,
                               krules, step_rows, step_pick, args, s, cov_source)
    outputs = [str(write_tsv(models_tsv, f"{out}.models.tsv"))]
    steps_tsv = _steps_table(reps, hexc, cell_steps, step_rows, s)
    outputs.append(str(write_tsv(steps_tsv, f"{out}.steps.tsv")))
    fac = _factors_table(ds0, mids, reps, Ks, B, twins, xk, hexc, fstats, inf_of, cst, art_idx, s)
    outputs.append(str(write_tsv(fac, f"{out}.factors.tsv")))
    if args.cells:
        outputs.append(str(write_tsv(pd.DataFrame(splits, columns=[
            "step", "parent", "main_child", "child", "share_main", "share_child", "child_substantial", "mixing",
            "cells", "class"]).fillna(MQ.NOT_MEASURED), f"{out}.splits.tsv")))
        outputs.append(str(write_tsv(pd.DataFrame(sens).fillna("None"), f"{out}.sensitivity.tsv")))

    gates = P.report()
    result = {"dataset": ds0.name, "samples": sample_names, "pooled": multi, "models": reps,
              "seed_groups": {rep: m for rep, m in groups.items()},
              "accepted": accepted,
              "k_rules": krules,
              "screen": {"pick": screen_pick["model"], "text": screen_text, "coverage_source": cov_source},
              "step_rule": ({"pick": step_pick, "steps": step_rows, "sensitivity": sens,
                             "gate": MQ.PROGRAMS_RULE if args.gate_k_rule else None} if args.cells else None),
              "seed_stability": {m: seed_stab.get(m) or MQ.SEED_NOT_MEASURED for m in mids},
              "not_measured": not_measured, "never_used": ["tissue owned (share of hexagons a factor dominates)"],
              "rois": args.roi, "bbox": args.bbox, "gates": gates}
    routes.discard(None)
    route = routes.pop() if len(routes) == 1 else None
    records = {d.sample: S.dataset_record(d, route) for d in dss}   # after the reads: the run files they used
    prov = tools.write_provenance(
        f"{out}.models-qc", inputs={"dataset": records[ds0.sample] if len(dss) == 1 else records,
                                    "route": route, "routes": sorted(routes | ({route} - {None})),
                                    "samples": sample_names, "models": mids, "rois": args.roi,
                                    "bbox": args.bbox, "controls": args.controls},
        outputs=outputs, params={"gates": gates, "quick": args.quick, "cells": args.cells, "artefact": art,
                                 "gate_k_rule": args.gate_k_rule,
                                 "seed_groups": args.seed_groups, "elapsed_s": round(time.time() - t0, 1)},
        notes={"accepted": accepted, "not_measured": not_measured, "suggestion_only": True,
               "never_used": result["never_used"]})
    result.update(outputs=outputs, provenance=str(prov) if prov else None, elapsed_s=round(time.time() - t0, 1))
    _echo(result, models_tsv)
    return result


# ---------------------------------------------------------------- tables

def _median(vals):
    v = np.asarray([x for x in vals if x is not None and np.isfinite(x)], float)
    return float(np.median(v)) if len(v) else None


def _neighbours(reps, m):
    i = reps.index(m) if m in reps else None
    if i is None:
        return None, None
    return (reps[i - 1] if i > 0 else None), (reps[i + 1] if i + 1 < len(reps) else None)


def _models_table(reps, seeds, Ks, mids, twins, B, xk, screen_rows, hexc, fstats, cl, cst, seed_stab, krules,
                  step_rows, step_pick, args, s, cov_source):
    scr = {r["model"]: r for r in screen_rows}
    judged = {r["step"].split(">")[1]: r for r in step_rows}
    rows = []
    for m in sorted(mids, key=lambda x: (Ks[x], x)):
        lo, hi = _neighbours(reps, m)
        has = B[m].sum(0) > 0
        row = {"model": m, "K": Ks[m], "role": "seed of " + seeds[m] if m in seeds else "compared",
               "eff_genes_median": float(np.median(MQ.eff_genes(B[m])[has])) if has.any() else None,
               "max_cos": twins[m][0], "twins": twins[m][1], "twin_share": twins[m][1] / Ks[m]}
        if fstats is not None:
            fr, coh6, _mc, _tw = fstats[m]
            n_noise = sum(r["noise"] for r in fr)
            row.update(coherence_6nn=coh6, noise=n_noise, noise_share=n_noise / Ks[m],
                       tiny=sum(r["tiny"] for r in fr), incoherent=sum(r["incoherent"] for r in fr),
                       artefact=sum(bool(r["artefact"]) for r in fr) if args.artefact else None)
        else:
            row.update(coherence_6nn=None, noise=None, noise_share=None, tiny=None, incoherent=None, artefact=None)
        if hexc is not None and m in hexc.st:
            sm = hexc.summary(m)
            x = hexc.st[m]
            row["coherence_block"] = sm.pop("coherence_block")
            row["best_r_lower"] = _median(x["best_r"][lo][has]) if lo else None
            row["best_r_higher"] = _median(x["best_r"][hi][has]) if hi else None
            row.update(sm)
        else:
            row.update(coherence_block=None, best_r_lower=None, best_r_higher=None, hex_core=None, hex_marginal=None,
                       hex_unstable=None, hex_ghost=None, mass_core=None, worst_sample_core=None)
        for side, nb in (("lower", lo), ("higher", hi)):
            row[f"xk_{side}"] = _median(xk[m][nb]["best"].tolist()) if (nb and m in xk) else None
        row["neighbours"] = ",".join(x for x in (lo, hi) if x) or None
        r = scr.get(m, {})
        for c in ("informative", "screen_ghost", "few_genes", "never_present", "duplicate", "coverage_pooled",
                  "coverage_min_sample", "coverage_min_sample_key"):
            row[c] = r.get(c)
        row["coverage_source"] = cov_source if r else None
        if cl is not None and m in cst:
            row.update(cl.summary(cst, m))
        else:
            row.update(substantial_cells=None, tx_on_substantial=None, worst_sample_tx_on_substantial=None,
                       worst_sample=None)
        st = seed_stab.get(m)
        row["seed_stability"] = (MQ.SEED_NOT_MEASURED if st is None else
                                 f"ARI {MQ.fmt(st['ari_mean'], 3)}, matched {MQ.fmt(st['matched_frac'], 3)}")
        row["seed_ari_mean"] = st["ari_mean"] if st else None
        row["seed_matched_frac"] = st["matched_frac"] if st else None
        if m in seeds:
            row["region_rule"] = row["programs_rule"] = row["step"] = "seed (not judged)"
        else:
            for k in ("region", "programs"):
                row[f"{k}_rule"] = (krules[k]["reasons"].get(m) if krules else f"{MQ.NOT_MEASURED} (--quick)")
            prog = krules["programs"]["reasons"] if krules else {}
            if not args.cells:
                row["step"] = f"{MQ.NOT_MEASURED} (needs --cells)"
            elif m in judged:
                row["step"] = "accepted" if judged[m]["accepted"] else "rejected: " + judged[m]["why_not"]
            elif args.gate_k_rule and m == next((x for x in reps if prog.get(x) == "ok"), None):
                row["step"] = f"start of the walk (smallest K that passes the {MQ.PROGRAMS_RULE})"
            elif not args.gate_k_rule and m == reps[0]:
                row["step"] = "start of the walk (smallest K)"
            else:
                row["step"] = "not judged"
        rows.append(row)
    df = pd.DataFrame(rows)
    return df.apply(lambda col: col.map(MQ.fmt))


def _steps_table(reps, hexc, cell_steps, step_rows, s):
    judged = {r["step"]: r for r in step_rows}
    rows = []
    for i, lo in enumerate(reps):
        for hi in reps[i + 1:]:
            key = f"{lo}>{hi}"
            row = {"step": key, "lo": lo, "hi": hi}
            if hexc is not None:
                row.update(hexc.step(lo, hi, s))
            else:
                row["hexagons"] = f"{MQ.NOT_MEASURED} (--quick)"
            c = cell_steps.get(key)
            if c is not None:
                row.update({"cells_substantial_lo": c["substantial_lo"], **{k.lower(): v for k, v in
                                                                            c["fates"].items()},
                            **{f"children_{k}": v for k, v in c["split_children"].items()},
                            "cells_new_substantial_hi": c["new_substantial_hi"],
                            "lo_tx_to_nonsubstantial_hi": c["lo_substantial_tx_to_nonsubstantial_hi"]})
            else:
                row["cells"] = f"{MQ.NOT_MEASURED} (needs --cells)"
            j = judged.get(key)
            row["judged"] = j is not None
            if j is not None:
                row.update(real_gain=j["real_gain"],
                           worst_sample_off_substantial_hi=j["worst_sample_off_substantial_hi"],
                           accepted=j["accepted"], why_not=j["why_not"])
            elif cell_steps:
                row.update(real_gain="", worst_sample_off_substantial_hi="", accepted="",
                           why_not="not judged (the walk did not take this step)")
            rows.append(row)
    df = pd.DataFrame(rows)
    return df.apply(lambda col: col.map(MQ.fmt))


def _factors_table(ds, mids, reps, Ks, B, twins, xk, hexc, fstats, inf_of, cst, art_idx, s):
    rows = []
    for m in sorted(mids, key=lambda x: (Ks[x], x)):
        try:
            names = ds.factor_names(m)
        except Exception:   # noqa: BLE001 - names are a convenience here
            names = {}
        mass = B[m].sum(0) / max(B[m].sum(), 1e-300)
        eg = MQ.eff_genes(B[m])
        tw = {}
        for a, b, _c in twins[m][2]:
            tw.setdefault(a, []).append(b)
            tw.setdefault(b, []).append(a)
        fr = fstats[m][0] if fstats is not None else None
        for k in range(Ks[m]):
            row = {"model": m, "factor": k, "name": names.get(k, str(k)), "mass": float(mass[k]),
                   "eff_genes": float(eg[k]), "twin_with": ",".join(map(str, tw.get(k, [])))}
            if fr is not None:
                f = fr[k]
                row.update(argmax_share=f["share"], coherence_6nn=f["coherence"], tiny=f["tiny"],
                           incoherent=f["incoherent"],
                           artefact_share=f["artefact_share"] if len(art_idx[m]) else None,
                           artefact=f["artefact"] if len(art_idx[m]) else None, noise=f["noise"])
            if hexc is not None and m in hexc.st:
                x = hexc.st[m]
                row.update(max_share=float(x["max_share"][k]), coherence_block=float(x["coherence"][k]),
                           hex_class=hexc.factor_class(m, k))
                for nb in reps:
                    if nb in x["best_r"]:
                        row[f"best_r_{nb}"] = float(x["best_r"][nb][k])
                        row[f"prof_cos_{nb}"] = float(x["prof_cos"][nb][k])
                        row[f"recon_r_{nb}"] = float(x["recon_r"][nb][k])
                        row[f"children_{nb}"] = ",".join(map(str, x["children"][nb][k]))
            if m in xk:
                for nb, t in xk[m].items():
                    if str(k) in t.index:
                        row[f"xk_{nb}"] = float(t.loc[str(k), "best"])
                        mt = t.loc[str(k), "match"]
                        row[f"xk_{nb}_match"] = None if mt is None or pd.isna(mt) else int(mt)
            if m in inf_of:
                row["informative"] = bool(inf_of[m][k])
            if cst is not None and m in cst:
                row.update(dom_cells_max=int(cst[m]["dom"][:, k].max()), dom_cells_total=int(cst[m]["dom"][:, k].sum()),
                           substantial_cells=bool(cst[m]["substantial"][k]))
            rows.append(row)
    df = pd.DataFrame(rows).astype(object)
    for m in mids:   # a Model against itself: not applicable (blank), not 'not measured'
        own = [c for c in df.columns if c.endswith(f"_{m}") or c.endswith(f"_{m}_match")]
        df.loc[df["model"] == m, own] = ""
    for c in [c for c in df.columns if c.endswith("_match")]:
        df[c] = [int(v) if isinstance(v, (int, float, np.integer, np.floating)) and np.isfinite(v) else v
                 for v in df[c]]
    return df.apply(lambda col: col.map(MQ.fmt))


def _echo(res, models_tsv):
    a = res["accepted"]
    show = [c for c in ("model", "K", "coherence_block", "coherence_6nn", "noise", "twins", "xk_lower",
                        "best_r_lower", "informative", "region_rule", "programs_rule", "step")
            if c in models_tsv.columns]
    echo(models_tsv[show].to_string(index=False))
    echo(f"accepted K ({a['rule']}): {a['model'] or 'None'}" + (f" (K={a['K']})" if a["model"] else ""))
    for name, m in (a.get("k_rule_picks") or {}).items():
        if name != a["rule"]:
            echo(f"  {name} picks: {m or 'None'}")
    if a["rule_text"]:
        echo(f"  rule: {a['rule_text']}")
    for r in a["reasons"]:
        echo(f"  {r}")
    for n in res["not_measured"]:
        echo(f"not measured: {n}")
    echo("suggestion only: choose K yourself and record the rule and its values with the choice")
    for o in res["outputs"] + ([res["provenance"]] if res["provenance"] else []):
        echo(o)
