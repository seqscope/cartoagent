"""`cartoagent de region|samples`: conditional differential expression within each factor (punkst).

Plugins of this group live in commands/_de/: `de cells` (segmented cells, cells.py) and `de genes` (label-free
gene DE between two regions, genes.py).

The pixel tests (`de region`, and `de samples` with the default --method pixel) read per-molecule factor
posteriors on one of two Routes (--source, docs/adr/0010):
  pmtiles  the top-3 K/P that the Catalog's genes PMTiles carry for each pixel-level decode
           (`<decode_id>_K1..P3`), straight from the archive (punkst fetches only the tiles that meet the regions;
           s3:// archives are read anonymously);
  fic      a local Run directory's punkst decode `<s>.<decode>.bin/.index` (`--anno <prefix> --binary`); a pixel-mode
           decode (no per-molecule records) also needs the tiled molecules (`--pts <s>.tiled --icol-*`). punkst
           reads both through the same options (script/multi_cde_region_pixel.cpp; multi_cde_pixel.cpp reads `anno`
           and `pts` columns per contrast row, so `de samples` takes the route too).
  auto (default) is fic when the Run directory has the files of every Sample, else pmtiles: one run never mixes
  the two. Both routes get the same --features list (the Catalog's panel) and --K. The fic route avoids the
  PMTiles' label loss on pixel edges, so a pixel-mode decode can test slightly more molecules than pmtiles.
Molecules are binned into --grid-size µm units per factor
(soft, weighted by P); per gene punkst fits a binomial GLM with robust standard errors, so the test accounts
for unit-to-unit variation instead of treating every molecule as independent (the inflation de-chisq on a
pseudobulk suffers from).

  region   punkst conditional-de-region-pixel: ROI A vs ROI B in one Sample (-r A -r B), or the whole Sample
           vs one ROI (-r ROI; the reference is the Sample's bbox polygon, which includes the ROI).
  samples  punkst multi-conditional-de-pixel: Samples of a Multi-sample dataset compared within each factor of
           the shared model (--samples igan,nondiseased); optional per-Sample ROIs (-r SAMPLE=roi.geojson,
           or one -r for every Sample) become region rows of a punkst contrast file.
  samples --method pois|nb
           punkst multi-conditional-de-pois (or -nb, negative binomial) on hexagon units: each Sample's whole
           molecules cut into --hex-size hexagons (fitprep.hex_units: on the fic route a Run directory's own
           `<s>.hex_<N>.txt/.json` when N equals --hex-size, with the run's `fic/<m>.model.tsv`; else the model's
           hexagon PMTiles lattice when it has one at that pitch, else punkst pts2tiles + tiles2hex on the
           genes_all export), plus the Catalog's
           model matrix written as a punkst model TSV (`Feature 0..K-1`). punkst re-estimates each unit's theta
           from that matrix and fits, per gene and factor, a mixture Poisson regression
           lambda = sum_k theta_k g^-1(eta0 + x b) with x = -1 for A and +1 for B (--link log1p or log).
           Joint Multi-sample models (an LDA fitted on all Samples) only; a remote Catalog needs
           --allow-remote-whole (the hexagons are built from every molecule of each Sample; cached afterwards).
           The model matrix: cartloader's run_ficture2_multi copies punkst lda4hex's `<prefix>.model.tsv` (the
           topic-word pseudo-counts, punkst's LDA components) to `<model_id>.model.tsv`, which the Catalog
           publishes as the model's `-model.tsv`. punkst loads it with LatentDirichletAllocation(modelFile):
           the values are the variational pseudo-counts (exp E[log beta] by digamma) that transform each unit to
           theta, and their row-normalised profiles give eta0. So the Catalog table is the pseudo-count matrix
           punkst expects (checked on punkst 0294f8d and cartloader run_ficture2_multi.py); a table whose factor
           columns each sum to 1 (probabilities, not pseudo-counts) is refused, since theta would be wrong.

Direction convention (as in punkst): contrast `A_vs_B`, beta > 0 means HIGHER IN B. `direction` names the
higher side. region: A = the first -r (or the whole-Sample reference `sample` when one -r is given) and
B = the last -r. samples: A before B in --samples order, all pairs. pois/nb: beta is HALF the group difference
on the link scale (x = -1 for A, +1 for B), so the B/A difference is 2 x beta.

Outputs (next to --out):
  <out>.<A>_vs_<B>.tsv, .da.tsv, <out>.nobs.tsv, <out>.sums.tsv   raw punkst
  <out>.<A>_vs_<B>.tidy.tsv   contrast K name gene beta se log10p fdr count_a count_b direction
        absent_in pi_a pi_b total_count n_units_a n_units_b factor_count_a factor_count_b low_n
        [beta_deconv fc_deconv log10p_deconv] [p_perm]
        (absent_in names the group where the gene's count in the factor is < 1: beta is then a bound set by
        punkst's pseudocount, shared by every such gene of the factor)
  <out>.<A>_vs_<B>.da.tidy.tsv   differential abundance: contrast K name count_a count_b fc log10p
        n_units_a n_units_b low_n direction
  <out>.features.txt (the genes tested), [<out>.contrast.tsv], <out>.de.provenance.json (inputs.dataset: the
        Dataset record of Dataset.provenance_record with the concrete route and the Run directory files read)
samples --contrast FILE: <A>_vs_<B> becomes each contrast column's name, A its -1 rows and B its +1 rows
(named by their `label`, 'l1+l2' for several rows; count_*, n_units_* and factor_count_* summed over them).
fdr is Benjamini-Hochberg over all rows of the contrast (from punkst log10p; log10p = inf counts as the
smallest p). --max-pval is never passed to punkst (it would shrink the BH denominator): fdr is computed on the
full output, then tidy rows with p > --max-pval are dropped (the raw files stay complete). low_n flags rows
whose factor has fewer than --min-units grid units in either group (the small-n trap: one or two units
still give huge log10p).

pois/nb outputs (next to --out):
  <out>.<raw>.tsv, <out>.<raw>.eta0.tsv [, <out>.<raw>.dispersion.tsv for nb]   raw punkst; <raw> is A + 'v' + B
        (punkst 0294f8d names auto-pairwise contrasts so; its docs say A_vs_B, so both spellings are looked for)
  <out>.<A>_vs_<B>.tidy.tsv   contrast K name gene beta se log10p fdr count_a count_b direction dist2bd n_units
        low_n [se_fisher]  (beta = punkst Beta, half the B - A difference; se = punkst SE (--se-method: 1 Fisher,
        2 sandwich, 3 both: se is then the sandwich SE and se_fisher the Fisher one); count_a / count_b = punkst
        Count1 / Count2, the gene's total count in the A / B units; dist2bd = distance of beta to the optimiser's
        bound (small: unstable); n_units = units with a non-zero count of the gene; low_n = n_units < --min-units)
  <out>.model.tsv (the punkst model TSV), <out>.de.provenance.json
  fdr is BH over every row punkst wrote for the contrast; rows punkst could not test (Dist2bd = 0 and
  log10p = 0: beta at the bound or an invalid SE) are then dropped unless --keep-untestable (miniagent dropped
  them before the FDR, which shrinks its denominator), and --max-pval drops rows as for the pixel tests.
"""

import hashlib
import logging
import time
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import figure_commands as FIGS
from cartoagent import fic as ficmod, fitprep, layers as laymod, molecules as M, roi as roimod, stats as ST, tools
from cartoagent.cli import add_dataset_args, add_group, add_output_args, echo
from cartoagent.dataset import is_remote, open_from_args, require_online
from cartoagent.errors import AmbiguousError, UserFixableError
from cartoagent.plugins import register_subcommands
from cartoagent.tsv import read_header, read_tsv, write_tsv

log = logging.getLogger("cartoagent")

TIDY_COLS = ["contrast", "K", "name", "gene", "beta", "se", "log10p", "fdr", "count_a", "count_b", "direction"]
POIS_COLS = TIDY_COLS + ["dist2bd", "n_units", "low_n"]
REMOTE_WHOLE = ("a whole-Sample input streams the full genes PMTiles archive (often 1-2 GB per Sample)")
METHODS = ("pixel", "pois", "nb")
POIS_TOOL = {"pois": "multi-conditional-de-pois", "nb": "multi-conditional-de-nb"}
#: per-unit minimum count when --min-count is not given: pixel = factor-specific count of a grid unit (punkst
#: multi-conditional-de-pixel's own default); pois/nb leave punkst's default (50 molecules per hexagon).
PIXEL_MIN_COUNT = 10


def register(subparsers):
    sub = add_group(
        subparsers, "de", help="conditional DE within each factor (punkst): ROI vs ROI, Samples vs Samples",
        description="Conditional differential expression within each factor of a pixel-level decode, with punkst "
                    "on the Catalog's genes PMTiles or, for a local Run directory, its FICTURE2 decode files "
                    "(--source): `de region` (two ROIs, or the whole Sample vs one ROI, in "
                    "one Sample) and `de samples` (Samples of a Multi-sample dataset on their shared model). "
                    "Contrast A_vs_B: beta > 0 means higher in B. Two more subcommands do not use punkst: `de "
                    "genes` (label-free gene DE between two regions of one Sample, a spatial block test from "
                    "cartoagent.stats) and `de cells` (cell-type DE between groups of Samples on a `sc mex` Cell "
                    "matrix).")
    r = sub.add_parser(
        "region", help="ROI A vs ROI B (or the whole Sample vs one ROI) within each factor of one Sample",
        description="punkst conditional-de-region-pixel within one Sample. -r A -r B: contrast A_vs_B (beta > 0 = "
                    "higher in B). One -r: sample_vs_<roi>, the reference being the Sample's bbox (it includes "
                    "the ROI; fine when the ROI is a small part of the Sample). On a remote Catalog the "
                    "whole-Sample reference needs --allow-remote-whole.",
        **FIGS.help_example("de region"))
    add_dataset_args(r, positional=True)
    add_output_args(r)
    _pixel_args(r, mgt_default="30")
    r.add_argument("--ref-label", default="sample", help="label of the whole-Sample reference [sample]")
    r.set_defaults(func=run_region)

    d = sub.add_parser(
        "samples", aliases=["datasets"],
        help="Sample vs Sample within each factor of a Multi-sample dataset (shared model)",
        description="punkst conditional DE across Samples of one Multi-sample dataset, whose models were fitted "
                    "jointly so factor K means the same in every Sample. All pairwise contrasts A_vs_B for A before "
                    "B in --samples (beta > 0 = higher in B). --method pixel (default): "
                    "multi-conditional-de-pixel on the per-molecule posteriors; give one ROI per Sample "
                    "(-r SAMPLE=roi.geojson) or one -r for every Sample to compare regions; without ROIs whole "
                    "Samples are compared, which on a remote Catalog needs --allow-remote-whole. --method pois|nb: "
                    "multi-conditional-de-pois (or -nb) on whole-Sample hexagon units with the Catalog's LDA model "
                    "matrix (beta = half the B - A difference on the link scale); a remote Catalog needs "
                    "--allow-remote-whole. (`datasets` is the miniagent name of this subcommand.)",
        **FIGS.help_example("de samples"))
    add_dataset_args(d, positional=True)
    add_output_args(d)
    for a in d._actions:
        if "--roi" in a.option_strings:
            a.help = ("ROI GeoJSON, as SAMPLE=path (one per Sample; SAMPLE is its key or its own Dataset id, as "
                      "in --samples) or a bare path used for every Sample. Repeatable. Omit to compare whole "
                      "Samples.")
        if "--sample" in a.option_strings:
            a.help = "not used here: name the Samples to compare with --samples"
    d.add_argument("--samples", "--labels", dest="samples",
                   help="comma list of Samples (>= 2; their keys in multi-catalog.yaml or their own Dataset ids; "
                        "default: every Sample of the Multi-sample dataset); contrasts A_vs_B for A before B")
    _pixel_args(d, mgt_default="30 with ROIs or a --contrast file with a region column, 100 for whole Samples "
                               "and for pois/nb (the gene's total count over both groups)", pois=True)
    d.add_argument("--contrast", metavar="TSV",
                   help="a ready punkst contrast file (`pmtiles region label <contrast>...`, or `anno pts region "
                        "label <contrast>...` naming a Run directory's decode prefixes and tiled molecules; one "
                        "kind for every row; -1 = A, +1 = B); "
                        "overrides --roi (--samples only picks the Sample whose layer is used); each contrast "
                        "column is tidied like the -r route, A and B named by their rows' labels ('l1+l2' for "
                        "several rows)")
    m = d.add_argument_group("--method pois|nb (hexagon units)")
    m.add_argument("--method", choices=METHODS, default="pixel",
                   help="pixel: multi-conditional-de-pixel on per-molecule posteriors [default]; pois / nb: "
                        "multi-conditional-de-pois / -nb on whole-Sample hexagon units with the model matrix")
    m.add_argument("--hex-size", type=float, default=None,
                   help="hexagon pitch in µm (default: the model's t<w>, the pitch it was trained at)")
    m.add_argument("--link", choices=("log1p", "log"), default="log1p",
                   help="regression link [log1p, punkst's default; faster than log]")
    m.add_argument("--se-method", type=int, choices=(1, 2, 3), default=None,
                   help="standard errors: 1 Fisher, 2 sandwich (robust), 3 both [punkst default 1]")
    m.add_argument("--min-units-per-feature", type=int, default=None,
                   help="punkst: min units with a non-zero count for a gene to be tested [punkst default K x 10]")
    m.add_argument("--keep-untestable", action="store_true",
                   help="keep rows punkst could not test (Dist2bd = 0 and log10p = 0)")
    d.set_defaults(func=run_samples)
    register_subcommands(sub, "cartoagent.commands._de")


def _pixel_args(p, mgt_default, pois=False):
    p.add_argument("--layer", "--layers", "-l", dest="layer",
                   help="pixel-level decode whose factors are tested (default: the --model); not a '-cell' layer")
    p.add_argument("--grid-size", type=float, default=None,
                   help="unit size in µm [20]" + ("; not used by pois/nb (their units are the model's hexagons)"
                                                    if pois else ""))
    p.add_argument("--min-count", type=float, default=None,
                   help=f"min factor-specific count per grid unit [{PIXEL_MIN_COUNT}]"
                        + ("; pois/nb: min total count per hexagon [punkst default 50]" if pois else ""))
    p.add_argument("--min-gene-total", type=float, default=None,
                   help=f"min total count of a (gene, factor) pair to test (punkst --min-count-per-feature) "
                        f"[{mgt_default}]")
    p.add_argument("--min-prob", type=float, default=None,
                   help="min posterior for a molecule to count (softly) in a factor (punkst default 0.01)")
    p.add_argument("--max-pval", type=float, default=None,
                   help="drop tidy rows with p above this AFTER the BH FDR over all rows (not passed to punkst)")
    p.add_argument("--perm", type=int, default=0,
                   help="permutations for beta calibration (adds p_perm; two groups only) [0]")
    p.add_argument("--seed", type=int, default=1,
                   help="permutation seed" + ("; pois/nb: punkst's seed (theta initialisation, gene order)"
                                              if pois else "") + " [1]")
    p.add_argument("--min-units", type=int, default=10,
                   help="flag low_n when a factor has fewer grid units than this in either group"
                        + (" (pois/nb: when fewer hexagons hold the gene)" if pois else "") + " [10]")
    p.add_argument("--allow-remote-whole", action="store_true",
                   help="allow a whole-Sample input from a remote Catalog (streams the full genes PMTiles)")
    p.add_argument("--source", choices=M.SOURCES, default="auto",
                   help="where to read the molecules from: auto (a local Run directory's FICTURE2 output when "
                        "every Sample has the files, else the Catalog's PMTiles), pmtiles (the Catalog's PMTiles; "
                        "reproduces the public numbers), fic (only the FICTURE2 output: the decode file"
                        + (", or for pois/nb the run's <s>.hex_<N> units and model matrix" if pois else "")
                        + "; exit 4 when unavailable)")


# ---------------------------------------------------------------- tidy

#: Benjamini-Hochberg q-values from -log10 p (log space; NaN and -inf missing, +inf the smallest p). The function
#: lives in cartoagent/stats.py (the one place for Python statistics); this name is kept for callers of de.py.
bh_fdr = ST.bh_from_log10p


def filter_max_pval(t, max_pval):
    """Rows with p <= max_pval (log10p >= -log10 max_pval); call after the FDR is computed.
    Returns (table, n_dropped)."""
    if max_pval is None or max_pval >= 1:
        return t, 0
    keep = t["log10p"].astype(float) >= -np.log10(max_pval)
    return t[keep].reset_index(drop=True), int((~keep).sum())


def _names(names, ks):
    return [names.get(int(k), str(k)) for k in ks]


def _nobs(prefix):
    p = Path(f"{prefix}.nobs.tsv")
    return read_tsv(p) if p.exists() else None


def _raw(path, what):
    p = Path(path)
    if not p.exists():
        raise UserFixableError(f"punkst wrote no {p.name} ({what}): the regions may hold no molecules of the "
                               "decode, or no (gene, factor) pair reached --min-gene-total")
    return read_tsv(p)


def _rows(data):
    """The `Data` labels (punkst aux outputs) that make up one group: a label or a list of them."""
    return [str(x) for x in ([data] if isinstance(data, str) else data)]


def tidy_pixel(prefix, label_a, label_b, names, min_units=10, contrast=None, data_a=None, data_b=None):
    """Tidy a conditional pixel DE output (`<prefix>.<contrast>.tsv`, nobs, sums).
    A = group 0 (Pi0), B = group 1 (Pi1); beta = punkst Beta (> 0: higher in B). data_a / data_b: the
    `Data` labels of nobs/sums summed into each group (default: label_a / label_b; a contrast-file group
    of several rows lists all of them)."""
    contrast = contrast or f"{label_a}_vs_{label_b}"
    raw = _raw(f"{prefix}.{contrast}.tsv", "conditional DE")
    t = pd.DataFrame({"contrast": contrast, "K": raw["Slice"].astype(int)})
    t["name"] = _names(names, t["K"])
    t["gene"] = raw["Feature"].astype(str)
    t["beta"] = raw["Beta"].astype(float)
    t["se"] = np.nan
    t["log10p"] = raw["log10p"].astype(float)
    t["fdr"] = ST.bh_from_log10p(t["log10p"])
    groups =(_rows(label_a if data_a is None else data_a), _rows(label_b if data_b is None else data_b))
    sums = read_tsv(f"{prefix}.sums.tsv") if Path(f"{prefix}.sums.tsv").exists() else None
    for data, col in zip(groups, ("count_a", "count_b")):
        if sums is None:
            t[col] = np.nan
            continue
        s = sums[sums["Data"].astype(str).isin(data)]
        s = s.assign(K=s["Slice"].astype(int), gene=s["Feature"].astype(str), n=s["TotalCount"].astype(float))
        lut = s.groupby(["K", "gene"])["n"].sum().to_dict()
        t[col] = [lut.get((k, g), 0.0) for k, g in zip(t["K"], t["gene"])]
    t["direction"] = np.where(t["beta"] > 0, label_b, np.where(t["beta"] < 0, label_a, "none"))
    # a gene (almost) absent from one group: punkst's beta is then set by its pseudocount (--pseudo-rel), so
    # it is a bound, not an estimate, and many genes of a factor share it
    t["absent_in"] = np.where(t["count_a"] < 1, label_a, np.where(t["count_b"] < 1, label_b, ""))
    t["pi_a"] = raw["Pi0"].astype(float)
    t["pi_b"] = raw["Pi1"].astype(float)
    t["total_count"] = raw["TotalCount"].astype(float)
    _add_nobs(t, _nobs(prefix), *groups, min_units)
    if "Beta_deconv" in raw.columns:
        done = raw["log10p_deconv"].astype(float) >= 0
        t["beta_deconv"] = raw["Beta_deconv"].where(done)
        t["fc_deconv"] = raw["FC_deconv"].where(done)
        t["log10p_deconv"] = raw["log10p_deconv"].where(done)
    if "p_perm" in raw.columns:
        t["p_perm"] = raw["p_perm"].astype(float).where(raw["p_perm"].astype(float) >= 0)
    t = t.sort_values(["K", "log10p"], ascending=[True, False], kind="mergesort").reset_index(drop=True)
    return t[TIDY_COLS + [c for c in t.columns if c not in TIDY_COLS]]


def _add_nobs(t, nobs, data_a, data_b, min_units):
    """n_units_* / factor_count_* per row's factor, summed over each group's `Data` labels; low_n."""
    if nobs is None:
        for c in ("n_units_a", "n_units_b", "factor_count_a", "factor_count_b"):
            t[c] = np.nan
        t["low_n"] = True
        return t
    for data, sfx in ((_rows(data_a), "a"), (_rows(data_b), "b")):
        s = nobs[nobs["Data"].astype(str).isin(data)]
        s = s.assign(K=s["Slice"].astype(int), nu=s["nUnits"].astype(int), tc=s["TotalCount"].astype(float))
        g = s.groupby("K")[["nu", "tc"]].sum()
        nu, tc = g["nu"].to_dict(), g["tc"].to_dict()
        t[f"n_units_{sfx}"] = [int(nu.get(int(k), 0)) for k in t["K"]]
        t[f"factor_count_{sfx}"] = [float(tc.get(int(k), 0.0)) for k in t["K"]]
    t["low_n"] = t[["n_units_a", "n_units_b"]].min(axis=1) < min_units
    return t


def tidy_da(prefix, label_a, label_b, names, min_units=10, contrast=None, data_a=None, data_b=None):
    """Tidy differential abundance (`.da.tsv`): fc = B fraction / A fraction."""
    contrast = contrast or f"{label_a}_vs_{label_b}"
    raw = _raw(f"{prefix}.{contrast}.da.tsv", "differential abundance")
    t = pd.DataFrame({"contrast": contrast, "K": raw["Slice"].astype(int)})
    t["name"] = _names(names, t["K"])
    t["count_a"] = raw["Count0"].astype(float)
    t["count_b"] = raw["Count1"].astype(float)
    t["fc"] = raw["FC"].astype(float)
    t["log10p"] = raw["log10p"].astype(float)
    _add_nobs(t, _nobs(prefix), label_a if data_a is None else data_a, label_b if data_b is None else data_b,
              min_units)
    t["direction"] = np.where(t["fc"] > 1, label_b, label_a)
    return t.drop(columns=["factor_count_a", "factor_count_b"])


def untestable(raw):
    """Rows punkst multi-conditional-de-pois/-nb wrote without a test: Dist2bd = 0 and log10p = 0 (beta at the
    optimiser's bound, or an invalid standard error)."""
    return (raw["Dist2bd"].astype(float) <= 0) & (raw["log10p"].astype(float) <= 0)


def tidy_pois(raw_path, label_a, label_b, names, min_units=None, keep_untestable=False, contrast=None):
    """Tidy multi-conditional-de-pois / -nb output (`Feature Factor Beta SE [SE0] log10p Dist2bd n Count1 Count2`).

    A = the -1 group, B = the +1 group: beta = punkst Beta, half the B - A difference on the link scale (> 0: higher
    in B); count_a = Count1 (A), count_b = Count2 (B). fdr = BH over every row punkst wrote; untestable rows
    (untestable()) are dropped afterwards unless keep_untestable. low_n = n_units < min_units (n_units = units with a
    non-zero count of the gene in either group). With SE0 (--se-method 3) se is the sandwich SE and se_fisher SE0.
    Source: miniagent commands/de.py tidy_pois (FDR now over all rows, before dropping untestable ones)."""
    raw = _raw(raw_path, "multi-conditional-de-pois")
    contrast = contrast or f"{label_a}_vs_{label_b}"
    t = pd.DataFrame({"contrast": contrast, "K": raw["Factor"].astype(int).to_numpy()})
    t["name"] = _names(names, t["K"])
    t["gene"] = raw["Feature"].astype(str).to_numpy()
    t["beta"] = raw["Beta"].astype(float).to_numpy()
    t["se"] = raw["SE"].astype(float).to_numpy()
    t["log10p"] = raw["log10p"].astype(float).to_numpy()
    t["fdr"] = ST.bh_from_log10p(t["log10p"])
    t["count_a"] = raw["Count1"].astype(float).to_numpy()
    t["count_b"] = raw["Count2"].astype(float).to_numpy()
    t["direction"] = np.where(t["beta"] > 0, label_b, np.where(t["beta"] < 0, label_a, "none"))
    t["dist2bd"] = raw["Dist2bd"].astype(float).to_numpy()
    t["n_units"] = raw["n"].astype(int).to_numpy()
    t["low_n"] = t["n_units"] < (min_units or 0)
    if "SE0" in raw.columns:
        t["se_fisher"] = raw["SE0"].astype(float).to_numpy()
    bad = untestable(raw).to_numpy()
    n0 = len(t)
    if not keep_untestable and bad.any():
        t = t[~bad]
        log.info("%s: %d of %d (gene, factor) rows tested (dropped %d with Dist2bd = 0 and log10p = 0; fdr over all "
                 "%d)", contrast, len(t), n0, int(bad.sum()), n0)
    t = t.sort_values(["K", "log10p"], ascending=[True, False], kind="mergesort").reset_index(drop=True)
    t.attrs["rows_untestable"] = int(bad.sum())
    return t[POIS_COLS + [c for c in t.columns if c not in POIS_COLS]]


# ---------------------------------------------------------------- inputs

def decode_layer(ds, layer):
    """The pixel-level decode Layer to test within (default: the model; AmbiguousError when there are several)."""
    layer = layer or ds.model
    if layer is None:
        ds.entry(None)   # several models: AmbiguousError with the model ids as choices
    ly = laymod.resolve(ds, layer)
    if ly.kind != "decode":
        ok = [m for m in ds.layer_ids() if not m.endswith("-cell")]
        raise UserFixableError(f"conditional pixel DE needs a pixel-level decode (per-molecule posteriors), not "
                               f"'{ly.id}' ({ly.kind}); use one of {', '.join(ok)}")
    return ly


def genes_ref(ds, decode_ids=None):
    """The Sample's genes_all PMTiles (path or URL) as punkst takes it; UserFixableError without one.
    decode_ids: the decode Layers punkst reads from it. punkst reads the archive itself (no export to measure), so
    the cached one-tile check stands in (molecules.check_genes_all: exit 4 when genes_all keeps under half of the
    molecules, or when the check tile's exported labels of these decodes are under half)."""
    ref = ds.genes_pmtiles()
    if ref is None:
        raise UserFixableError(f"{ds.name}/{ds.sample}: the Catalog lists no genes_all.pmtiles (assets.sge.all)")
    M.check_genes_all(ds, decode_ids=decode_ids)
    if is_remote(ref) and not tools.is_dry_run():
        require_online(ref)
    return M.punkst_src(ref)


def write_features(dss, path):
    """One gene per line: the union of the Samples' panels (punkst would otherwise scan the whole archive)."""
    genes = sorted(set().union(*(set(d.genes()["gene"].astype(str)) for d in dss)))
    if not tools.is_dry_run():
        Path(path).write_text("\n".join(genes) + "\n")
    return Path(path), len(genes)


def pmtiles_flags(ly, features):
    from cartoagent.roi_cache import catalog_fields, pmtiles_fields

    return [*pmtiles_fields(catalog_fields(ly.config or {})), "--pmtiles-factor-prefix", ly.decode_id,
            "--K", int(ly.n_labels), "--features", features]


#: Column names of a Run directory's tiled molecules (`<s>.tiled.tsv`, header `#X Y gene count ...`) that punkst
#: --pts reads (format names, case-insensitive; the first match wins).
PTS_NAMES = {"x": ("x",), "y": ("y",), "feature": ("gene", "feature"), "val": ("count", "counts")}


def pts_columns(tiled):
    """punkst --icol-x/-y/-feature/-val of a tiled molecule TSV, read from its header; a file without a header
    (its first field a number) has FICTURE2's tiled layout x y gene count. UserFixableError when a named column is
    missing."""
    path = f"{tiled}.tsv"
    hdr = [h.lstrip("#").strip().lower() for h in read_header(path)] if Path(path).exists() else []
    try:
        float(hdr[0])
        hdr = []
    except (IndexError, ValueError):
        pass
    if not hdr:
        hdr = ["x", "y", "gene", "count"]
    out = []
    for key, names in PTS_NAMES.items():
        hit = [i for i, h in enumerate(hdr) if h in names]
        if not hit:
            raise UserFixableError(f"{path}: no {'/'.join(names)} column in the header {hdr[:8]}")
        out += [f"--icol-{key}", hit[0]]
    return out


def pixel_input(ds, ly, route, features):
    """How punkst reads one Sample's decode on a Route: {route, ref (genes PMTiles or decode prefix), pts (tiled
    prefix for a pixel-mode decode, else None), single_molecule, flags (Route options: --pmtiles-* or --binary, plus
    --K and --features)}. Records the Run directory files read (ds hooks) on the fic route.
    Ported from miniagent commands/de.py pixel_input (fic: `--anno <prefix> --binary [--pts <tiled> --icol-*]`)."""
    if route == "pmtiles":
        ref = genes_ref(ds, decode_ids=[ly.decode_id])
        return {"route": "pmtiles", "ref": ref, "pts": None, "single_molecule": None,
                "flags": pmtiles_flags(ly, features)}
    pre = ly.pixel_decode()
    if pre is None:
        raise UserFixableError(f"{ds.name}/{ds.sample}: no local .bin + .index decode for {ly.id} (source fic)")
    info = ficmod.index_info(pre)
    if info["three_d"]:
        raise UserFixableError(f"{pre}.bin is a 3D decode; conditional pixel DE reads 2D decodes only")
    K = int(ly.n_labels)
    if info["k"] and int(info["k"]) != K:
        raise UserFixableError(f"{pre}.index holds K = {info['k']}, but layer {ly.id} has {K} labels")
    pts = None
    flags = ["--binary", "--K", K, "--features", features]
    if not info["single_molecule"]:   # pixel grid: the molecules come from the tiled file (punkst requires --pts)
        pts = ds.tiled_prefix()
        if pts is None:
            raise UserFixableError(f"{ly.id}: the pixel-mode decode {pre} needs the local {ds.fic_sample}.tiled "
                                   "molecules (--pts), which the Run directory lacks; use --source pmtiles")
    return {"route": "fic", "ref": pre, "pts": pts, "single_molecule": bool(info["single_molecule"]),
            "flags": flags}


def _pts_flags(inps):
    """--icol-* for the tiled files of the inputs that carry --pts ([] when none does)."""
    pts = [i["pts"] for i in inps if i.get("pts") is not None]
    return pts_columns(pts[0]) if pts else []


def choose_route(dss, lys, source):
    """One Route for every Sample (a run never mixes inputs): M.choose_source per Sample; with 'auto', pmtiles for
    all when any Sample lacks the fic files (logged). An explicit 'fic' that a Sample cannot meet exits 4."""
    routes = [M.choose_source(d, [ly], source) for d, ly in zip(dss, lys)]
    if len(set(routes)) == 1:
        return routes[0]
    log.warning("--source auto: Samples %s have FICTURE2 output on this machine and %s do not, so every Sample is "
                "read from its Catalog's PMTiles (Samples are never mixed between the two)",
                ", ".join(d.sample for d, r in zip(dss, routes) if r == "fic"),
                ", ".join(d.sample for d, r in zip(dss, routes) if r != "fic"))
    for d, ly in zip(dss, lys):
        M.choose_source(d, [ly], "pmtiles")   # exit 4 for a local-only layer
    return "pmtiles"


def _dataset_records(dss, route):
    """inputs.dataset of a run: one Dataset.provenance_record, or {sample: record} for several Samples."""
    if len(dss) == 1:
        return dss[0].provenance_record(route=route)
    return {d.sample: d.provenance_record(route=route) for d in dss}


def _min_gene_total(args, default):
    return args.min_gene_total if args.min_gene_total is not None else default


def _pixel_min_count(args):
    return args.min_count if args.min_count is not None else PIXEL_MIN_COUNT


def _common_flags(args, min_gene_total):
    c = ["--grid-size", _grid_size(args), "--min-count", _pixel_min_count(args),
         "--min-count-per-feature", min_gene_total, "--threads", tools.threads()]
    if args.min_prob is not None:
        c += ["--min-prob", args.min_prob]
    # never --max-pval: punkst would drop rows before our BH FDR (smaller denominator); see filter_max_pval
    if args.perm:
        c += ["--perm", args.perm, "--seed", args.seed]
    return c


def _params(args, mgt, direction, route=None):
    return {"method": "pixel", "source": getattr(args, "source", "auto"), "route": route,
            "grid_size": _grid_size(args), "min_count": _pixel_min_count(args),
            "min_gene_total": mgt,
            "min_prob": args.min_prob, "perm": args.perm, "seed": args.seed if args.perm else None,
            "min_units": args.min_units, "max_pval": args.max_pval, "direction": direction}


def _sample_rect(ds, pad=1.0):
    x0, y0, x1, y1 = ds.bbox()
    return roimod.rect(x0 - pad, y0 - pad, x1 + pad, y1 + pad)


def _labels(names):
    labels = [M.safe_name(n) for n in names]
    if len(set(labels)) != len(labels):
        labels = [f"{lab}_{chr(97 + i)}" for i, lab in enumerate(labels)]
    return labels


def _write_outputs(out, contrasts, names, min_units, outputs, max_pval=None):
    """Tidy each contrast of a pixel run; returns {contrast: summary}. A contrast is (label_a, label_b), named
    `<A>_vs_<B>`, or (label_a, label_b, name, data_a, data_b) for a contrast-file column whose groups are
    the nobs/sums `Data` labels data_a / data_b. FDR over every row of the raw output, then rows with
    p > max_pval dropped."""
    summary = {}
    for spec in contrasts:
        a, b, c, data_a, data_b = spec if len(spec) == 5 else (*spec, f"{spec[0]}_vs_{spec[1]}", None, None)
        t = tidy_pixel(out, a, b, names, min_units, contrast=c, data_a=data_a, data_b=data_b)
        n_all = len(t)
        t, dropped = filter_max_pval(t, max_pval)
        if dropped:
            log.info("%s: dropped %d of %d rows with p > %g (fdr computed on all %d rows)", c, dropped,
                     n_all, max_pval, n_all)
        write_tsv(t, f"{out}.{c}.tidy.tsv")
        da = tidy_da(out, a, b, names, min_units, contrast=c, data_a=data_a, data_b=data_b)
        write_tsv(da, f"{out}.{c}.da.tidy.tsv")
        outputs += [f"{out}.{c}.tsv", f"{out}.{c}.da.tsv", f"{out}.{c}.tidy.tsv", f"{out}.{c}.da.tidy.tsv"]
        summary[c] = summarize(t, da, a, b, n_all, dropped)
        log.info("%s: %d rows, %d low_n, %d with fdr < 0.05 and enough units", c, len(t),
                 summary[c]["rows_low_n"], summary[c]["rows_fdr05_not_low_n"])
    outputs += [f"{out}.nobs.tsv", f"{out}.sums.tsv"]
    return summary


def _num(x, nd=4):
    """JSON-safe number: NaN -> None, +-inf -> 'inf' / '-inf' (a p-value that underflowed), else rounded."""
    x = float(x)
    if np.isnan(x):
        return None
    if np.isinf(x):
        return "inf" if x > 0 else "-inf"
    return round(x, nd)


def _fmt(x, spec):
    return x if isinstance(x, str) else ("NA" if x is None else format(x, spec))


def summarize(t, da, label_a, label_b, n_all, dropped, top=10):
    """Counts and the strongest rows of one contrast (rows with enough units only)."""
    ok = t[~t["low_n"].astype(bool)]
    sig = ok[ok["fdr"] < 0.05].sort_values("log10p", ascending=False, kind="mergesort")
    da_ok = da[~da["low_n"].astype(bool)].sort_values("log10p", ascending=False)
    return {"label_a": label_a, "label_b": label_b, "rows": len(t), "rows_tested": n_all,
            "rows_dropped_max_pval": dropped, "rows_low_n": int(t["low_n"].astype(bool).sum()),
            "rows_fdr05_not_low_n": int(len(sig)),
            "rows_fdr05_not_low_n_absent_in_one": int((sig["absent_in"] != "").sum()),
            "factors_not_low_n": sorted(int(k) for k in ok["K"].unique()),
            "top": [{"K": int(r.K), "name": str(r.name), "gene": str(r.gene), "beta": _num(r.beta),
                     "log10p": _num(r.log10p, 2), "fdr": _num(r.fdr, 6), "direction": str(r.direction),
                     "n_units_a": int(r.n_units_a), "n_units_b": int(r.n_units_b),
                     "absent_in": str(r.absent_in) or None}
                    for r in sig.head(top).itertuples(index=False)],
            "abundance": [{"K": int(r.K), "name": str(r.name), "fc": _num(r.fc), "log10p": _num(r.log10p, 2),
                           "direction": str(r.direction)} for r in da_ok.head(5).itertuples(index=False)]}


def _finish(out, t0, inputs, outputs, params, summary, head):
    params["elapsed_s"] = round(time.time() - t0, 2)
    prov = tools.write_provenance(out, kind="de", inputs=inputs, outputs=outputs, params=params,
                                  notes={"summary": summary})
    echo(head)
    for c, s in summary.items():
        echo(f"  {c}: {s['rows']} rows ({s['rows_low_n']} low_n), {s['rows_fdr05_not_low_n']} with fdr < 0.05 and "
             f">= {params['min_units']} units in both groups ({s['rows_fdr05_not_low_n_absent_in_one']} of them "
             f"absent from one group: beta is a pseudocount bound); beta > 0 = higher in {s['label_b']}")
        for r in s["top"]:
            echo(f"    {r['K']:>3} {r['name'][:28]:<28} {r['gene']:<10} beta {_fmt(r['beta'], '+.2f')}  "
                 f"log10p {_fmt(r['log10p'], '.1f')}  higher in {r['direction']}  "
                 f"(units {r['n_units_a']}/{r['n_units_b']})"
                 + (f"  [absent in {r['absent_in']}]" if r["absent_in"] else ""))
        if s["abundance"]:
            echo("    abundance (fc = B/A share): " + ", ".join(
                f"{r['K']}:{r['name'][:20]} {_fmt(r['fc'], '.2g')}" for r in s["abundance"]))
    for o in outputs + ([prov] if prov else []):
        echo(str(o))
    return {"outputs": [str(o) for o in outputs], "provenance": str(prov) if prov else None,
            "contrasts": summary}


def _dry(extra):
    return dict(extra, dry_run=True, commands=tools.commands_run())


# ---------------------------------------------------------------- region

def run_region(args):
    t0 = time.time()
    ds = open_from_args(args)
    ly = decode_layer(ds, args.layer)
    out = tools.ensure_parent(args.out)
    if not 1 <= len(args.roi) <= 2:
        raise UserFixableError("de region needs one --roi (vs the whole Sample) or two (A then B)")
    rs = [roimod.load_roi(r) for r in args.roi]
    route = M.choose_source(ds, [ly], getattr(args, "source", "auto"))
    feats, n_genes = write_features([ds], f"{out}.features.txt")
    inp = pixel_input(ds, ly, route, feats)
    if len(rs) == 1:
        if route == "pmtiles" and is_remote(inp["ref"]) and not args.allow_remote_whole:
            raise UserFixableError(f"de region with one --roi uses the whole Sample as reference: {REMOTE_WHOLE}; "
                                   "give a second --roi as reference, or pass --allow-remote-whole")
        rs = [roimod.Roi(M.safe_name(args.ref_label), _sample_rect(ds))] + rs
    labels = _labels([r.name for r in rs])
    geos = [roimod.tool_geojson(r) for r in rs]
    mgt = _min_gene_total(args, 30)
    src = ["--pmtiles", inp["ref"]] if route == "pmtiles" else ["--anno", inp["ref"]]
    hit = None
    if len(args.roi) == 2 and route == "pmtiles":
        from cartoagent.roi_cache import conditional_cache

        hit = conditional_cache(str(inp["ref"]), [M.Region(r.name, r) for r in rs], ly)
        if hit:
            src = ["--anno", hit, "--binary", "--factor-model", ly.decode_id]
            inp["flags"] = ["--K", int(ly.n_labels), "--features", feats]
    if inp["pts"] is not None:
        src += ["--pts", inp["pts"], *pts_columns(inp["pts"])]
    cmd = ["punkst", "conditional-de-region-pixel", *src, *inp["flags"],
           "--region-neg", geos[0], "--region-pos", geos[1],
           "--region-label-neg", labels[0], "--region-label-pos", labels[1],
           *_common_flags(args, mgt), "--out", out]
    tools.run(cmd)
    if tools.is_dry_run():
        return _dry({"dataset": ds.name, "sample": ds.sample, "layer": ly.id, "route": route})
    outputs = [str(feats)]
    summary = _write_outputs(out, [(labels[0], labels[1])], ly.names, args.min_units, outputs, args.max_pval)
    inputs = {"dataset": ds.provenance_record(route=route), "layer": ly.id, "decode_id": ly.decode_id,
              "route": route, "input": str(inp["ref"]), "pts": str(inp["pts"]) if inp["pts"] else None,
              "weighted_roi": str(hit) if hit else None,
              "n_genes": n_genes,
              "regions": {lab: (str(r.source) if r.source else "Sample bbox") for lab, r in zip(labels, rs)}}
    res = _finish(out, t0, inputs, outputs, _params(args, mgt, f"beta > 0 means higher in {labels[1]}", route),
                  summary, f"de region  {ds.name}  sample {ds.sample}  layer {ly.id}  ({labels[0]} vs {labels[1]}; "
                  f"route {route})")
    return dict(res, dataset=ds.name, sample=ds.sample, layer=ly.id, labels=labels, route=route)


# ---------------------------------------------------------------- samples

def _parse_sample_rois(rois, samples, aliases=None):
    """'-r SAMPLE=path' or '-r path' (applies to every Sample) -> {sample: Roi}. SAMPLE is a key of `samples`
    or one of its other spellings in `aliases` ({spelling: key}, e.g. the Sample's own Dataset id)."""
    out = {}
    for spec in rois:
        s, _, path = spec.partition("=") if "=" in spec and not Path(spec).exists() else ("", "", spec)
        s = (aliases or {}).get(s, s)
        targets = [s] if s else samples
        if s and s not in samples:
            raise UserFixableError(f"--roi {spec}: Sample '{s}' is not one of {', '.join(samples)}")
        for t in targets:
            if t in out:
                raise UserFixableError(f"several ROIs for Sample '{t}'; give one ROI per Sample")
            out[t] = roimod.load_roi(path)
    return out


def _sample_aliases(ds, keys, spelled=()):
    """{spelling: key} for -r SAMPLE=path: the --samples spellings and each Sample's own Dataset id
    ('<multi id>-<key>' or its catalog folder), the same names Dataset accepts as a Sample."""
    out = {}
    for k in keys:
        out[f"{ds.id}-{k}"] = k
        try:
            out[ds._folder_id(k)] = k
        except (KeyError, TypeError):
            pass
    out.update(zip(spelled, keys))
    return out


def dataset_samples(args):
    """Every Sample key of the Dataset (without picking one)."""
    try:
        ds = open_from_args(args, sample=None)
    except AmbiguousError as e:
        if not getattr(e, "needs_sample", False) or e.choices is None:
            raise
        return list(e.choices)
    return list(ds.samples)


def _samples(args):
    """Samples to compare: --samples, else every Sample of the Multi-sample dataset (logged)."""
    if args.samples:
        s = [x.strip() for x in args.samples.split(",") if x.strip()]
        if len(s) < 2 or len(set(s)) != len(s):
            raise UserFixableError("--samples needs at least two distinct Samples")
        return s
    ref = args.dataset or args.dataset_pos
    s = dataset_samples(args)
    if len(s) < 2:
        raise UserFixableError(f"{ref} has a single Sample ({', '.join(s)}); compare regions with `cartoagent de "
                               "region` instead")
    log.info("no --samples: using all %d Samples of %s in order: %s (contrasts A_vs_B, beta > 0 = higher in B)",
             len(s), ref, ",".join(s))
    return s


def _multi_samples(args):
    """(--samples spellings, their Datasets, Sample keys) of one Multi-sample dataset; UserFixableError otherwise."""
    samples = _samples(args)
    dss = [open_from_args(args, sample=s) for s in samples]
    if not dss[0].is_multi_sample or len({d.catalog_url for d in dss}) != 1:
        raise UserFixableError("de samples compares Samples of one Multi-sample dataset (models fitted jointly, so "
                               "factors mean the same in every Sample); independent Datasets have unrelated factors")
    keys = [d.sample for d in dss]
    if len(set(keys)) != len(keys):
        raise UserFixableError(f"--samples names one Sample twice ({', '.join(samples)} -> {', '.join(keys)})")
    return samples, dss, keys


def run_samples(args):
    t0 = time.time()
    if args.sample:
        raise UserFixableError("de samples compares the Samples named by --samples A,B; --sample picks one Sample "
                               "(for ROIs within one Sample use `cartoagent de region`)")
    out = tools.ensure_parent(args.out)
    if getattr(args, "method", "pixel") != "pixel":
        return run_pois(args, out, t0)
    if args.contrast:
        return _run_contrast(args, out, t0)
    samples, dss, keys = _multi_samples(args)
    lys = [decode_layer(d, args.layer) for d in dss]
    if len({ly.id for ly in lys}) != 1 or len({ly.decode_id for ly in lys}) != 1:
        raise UserFixableError("the Samples disagree on the layer: " + ", ".join(ly.id for ly in lys))
    ks = {int(ly.n_labels) for ly in lys}
    if len(ks) != 1:
        raise UserFixableError(f"the Samples disagree on K for {lys[0].id}: {sorted(ks)}")
    route = choose_route(dss, lys, getattr(args, "source", "auto"))
    if route == "pmtiles":
        from cartoagent.roi_cache import catalog_fields

        fields = [catalog_fields(ly.config or {}) for ly in lys]
        if any(item != fields[0] for item in fields[1:]):
            raise UserFixableError("The Samples specify different molecule PMTiles fields")
    feats, n_genes = write_features(dss, f"{out}.features.txt")
    inps = [pixel_input(d, ly, route, feats) for d, ly in zip(dss, lys)]
    refs = [i["ref"] for i in inps]
    if route == "fic" and any(i["pts"] is not None for i in inps):
        for d, i in zip(dss, inps):   # punkst ignores --pts for single-molecule rows; every row gets its tiled file
            if i["pts"] is None:
                i["pts"] = d.tiled_prefix()
        if any(i["pts"] is None for i in inps):
            raise UserFixableError("this decode labels 0.5 µm pixels, not single molecules, so DE also needs each "
                                   "Sample's molecule file <s>.tiled.tsv (punkst --pts); some Samples lack it. Use "
                                   "--source pmtiles")
    rois = _parse_sample_rois(args.roi, keys, _sample_aliases(dss[0], keys, samples))
    if rois:
        missing = [s for s in keys if s not in rois]
        if missing:
            raise UserFixableError(f"no --roi for Sample(s) {', '.join(missing)}; give one per Sample or one for all")
    elif route == "pmtiles" and any(is_remote(r) for r in refs) and not args.allow_remote_whole:
        raise UserFixableError(f"de samples without --roi compares whole Samples: {REMOTE_WHOLE}; give one --roi per "
                               "Sample (SAMPLE=roi.geojson) or pass --allow-remote-whole")
    labels = _labels(keys)
    mgt = _min_gene_total(args, 30 if rois else 100)
    pairs = [(i, j) for i in range(len(keys)) for j in range(i + 1, len(keys))]
    contrasts = [(labels[i], labels[j]) for i, j in pairs]
    outputs = [str(feats)]
    has_pts = any(i["pts"] is not None for i in inps)
    if rois:
        cf = Path(f"{out}.contrast.tsv")
        cols = ["pmtiles"] if route == "pmtiles" else ["anno", "pts"]
        lines = ["\t".join(cols + ["region", "label"] + [f"{a}_vs_{b}" for a, b in contrasts])]
        for idx, (s, inp) in enumerate(zip(keys, inps)):
            signs = [str(-1 if i == idx else 1 if j == idx else 0) for i, j in pairs]
            src = [str(inp["ref"])] if route == "pmtiles" else [str(inp["ref"]), str(inp["pts"] or "")]
            lines.append("\t".join(src + [str(roimod.tool_geojson(rois[s])), labels[idx]] + signs))
        if not tools.is_dry_run():
            cf.write_text("\n".join(lines) + "\n")
        cmd = ["punkst", "multi-conditional-de-pixel", "--contrast", cf]
        outputs.append(str(cf))
    elif route == "pmtiles":
        cmd = ["punkst", "multi-conditional-de-pixel", "--pmtiles", *refs, "--labels", *labels]
    else:
        cmd = ["punkst", "multi-conditional-de-pixel", "--anno", *refs]
        cmd += (["--pts", *[i["pts"] for i in inps]] if has_pts else []) + ["--labels", *labels]
    tools.run(cmd + inps[0]["flags"] + _pts_flags(inps) + _common_flags(args, mgt) + ["--out", out])
    if tools.is_dry_run():
        return _dry({"dataset": dss[0].name, "samples": keys, "layer": lys[0].id, "route": route})
    summary = _write_outputs(out, contrasts, lys[0].names, args.min_units, outputs, args.max_pval)
    inputs = {"dataset": _dataset_records(dss, route), "samples": keys,
              "sample_ids": [d.sample_id() for d in dss], "layer": lys[0].id, "decode_id": lys[0].decode_id,
              "route": route, "inputs": {k: str(r) for k, r in zip(keys, refs)},
              "pts": {k: str(i["pts"]) for k, i in zip(keys, inps) if i["pts"] is not None} or None,
              "n_genes": n_genes, "rois": {s: str(r.source) for s, r in rois.items()}}
    res = _finish(out, t0, inputs, outputs, _params(args, mgt, "contrast A_vs_B: beta > 0 means higher in B", route),
                  summary, f"de samples  {dss[0].name}  layer {lys[0].id}  ({', '.join(keys)}"
                  + ("; ROIs " + ", ".join(f"{s}={r.name}" for s, r in rois.items()) if rois else "; whole Samples")
                  + f"; route {route})")
    return dict(res, dataset=dss[0].name, samples=keys, layer=lys[0].id, labels=labels, route=route)


# ---------------------------------------------------------------- samples --method pois|nb

def _grid_size(args):
    """The pixel methods' grid unit in µm: --grid-size, else 20 (multi-conditional-de-pixel's unit in miniagent)."""
    return 20 if args.grid_size is None else args.grid_size


def _pois_refuse_pixel_options(args):
    m = args.method
    if args.grid_size is not None:
        log.warning("--grid-size is ignored with --method %s: its units are the model's hexagons (--hex-size)", m)
    if args.contrast:
        raise UserFixableError(f"--contrast is a multi-conditional-de-pixel design; --method {m} compares whole "
                               "Samples named by --samples")
    if args.roi:
        raise UserFixableError(f"--method {m} compares whole Samples (its hexagon units cover each Sample); drop -r, "
                               "or compare regions with --method pixel")
    if args.layer:
        raise UserFixableError(f"--method {m} uses an LDA model's matrix, not a decode layer: name the model with "
                               "-m instead of --layer")
    if args.perm or args.min_prob is not None:
        raise UserFixableError(f"--perm and --min-prob are options of --method pixel, not of --method {m}")


def lda_entry(ds):
    """The model entry --method pois/nb uses: the Dataset's LDA model (AmbiguousError when several and no -m)."""
    if ds.model is None:
        ds.entry(None)   # several models: AmbiguousError with the model ids as choices
    e = ds.entry(ds.model)
    if e["kind"] != "lda":
        raise UserFixableError(f"de samples --method pois/nb needs an LDA model (t<w>-f<K>, a topic-word pseudo-count "
                               f"matrix), not the {e['kind']} model '{e['id']}'")
    return e


def check_pseudo_counts(mm, mid):
    """UserFixableError when every factor column of the model matrix sums to 1 (probabilities): punkst reads the
    values as LDA pseudo-counts, and a probability matrix would give wrong theta."""
    sums = mm[[c for c in mm.columns if isinstance(c, int)]].sum(axis=0).to_numpy(float)
    if len(sums) and np.all(np.abs(sums - 1.0) < 1e-3):
        raise UserFixableError(f"the model matrix of {mid} holds probabilities (each factor sums to 1), not the "
                               "topic-word pseudo-counts punkst multi-conditional-de-pois expects")
    return sums


def _whole(value, flag):
    """punkst multi-conditional-de-pois/-nb read these thresholds as integers: a whole number, as an int."""
    v = float(value)
    if not v.is_integer() or v < 0:
        raise UserFixableError(f"{flag} {value}: --method pois/nb needs a whole number >= 0")
    return int(v)


def _same_tables(paths):
    digests = {hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in paths}
    return len(digests) == 1


def pois_raw_name(out, label_a, label_b):
    """The punkst output of contrast (A, B): punkst 0294f8d writes <out>.<A>v<B>.tsv for auto-pairwise contrasts,
    its docs say <out>.<A>_vs_<B>.tsv. Returns (contrast name, path) of the one that exists (the first if none)."""
    names = [f"{label_a}v{label_b}", f"{label_a}_vs_{label_b}"]
    for c in names:
        if Path(f"{out}.{c}.tsv").exists():
            return c, Path(f"{out}.{c}.tsv")
    return names[0], Path(f"{out}.{names[0]}.tsv")


def summarize_pois(t, label_a, label_b, n_all, dropped, top=10):
    ok = t[~t["low_n"].astype(bool)]
    sig = ok[ok["fdr"] < 0.05].sort_values("log10p", ascending=False, kind="mergesort")
    return {"label_a": label_a, "label_b": label_b, "rows": len(t), "rows_tested": n_all,
            "rows_untestable": int(t.attrs.get("rows_untestable", 0)), "rows_dropped_max_pval": dropped,
            "rows_low_n": int(t["low_n"].astype(bool).sum()), "rows_fdr05_not_low_n": int(len(sig)),
            "factors_not_low_n": sorted(int(k) for k in ok["K"].unique()),
            "top": [{"K": int(r.K), "name": str(r.name), "gene": str(r.gene), "beta": _num(r.beta),
                     "log10p": _num(r.log10p, 2), "fdr": _num(r.fdr, 6), "direction": str(r.direction),
                     "n_units": int(r.n_units), "dist2bd": _num(r.dist2bd)}
                    for r in sig.head(top).itertuples(index=False)]}


def run_pois(args, out, t0):
    """de samples --method pois|nb (see the module docstring)."""
    _pois_refuse_pixel_options(args)
    tool = POIS_TOOL[args.method]
    mgt = _whole(_min_gene_total(args, 100), "--min-gene-total")
    min_count = None if args.min_count is None else _whole(args.min_count, "--min-count")
    samples, dss, keys = _multi_samples(args)
    entries = [lda_entry(d) for d in dss]
    mids = {e["id"] for e in entries}
    if len(mids) != 1:
        raise UserFixableError(f"the Samples disagree on the model: {', '.join(sorted(mids))}")
    mid = entries[0]["id"]
    ks = {int(d.n_factors(mid)) for d in dss}
    if len(ks) != 1:
        raise UserFixableError(f"the Samples disagree on K for {mid}: {sorted(ks)}")
    K = ks.pop()
    if args.hex_size is not None:
        hex_size = float(args.hex_size)
    else:
        try:
            hex_size = fitprep.model_pitch(mid)
        except fitprep.FitPrepError:
            raise UserFixableError(f"model {mid}: its id names no hexagon size; pass --hex-size") from None
    route = fitprep.units_route(dss, mid, hex_size, getattr(args, "source", "auto"))
    if route == "fic":   # the Run directory's own matrix (fic/<m>.model.tsv), with its own hexagon units
        tables = [d.fic.model_tsv(mid) for d in dss]
        mm = fitprep.fic_model_matrix(dss[0], mid)[0]
    else:
        tables = [d.table_path(mid, "model") for d in dss]
        if any(p is None for p in tables):
            raise UserFixableError(f"no model matrix for {mid} in the Catalog of Sample(s) "
                                   + ", ".join(k for k, p in zip(keys, tables) if p is None))
        mm = dss[0].model_matrix(mid)
    if not _same_tables(tables):
        log.warning("the Samples' model tables for %s differ byte for byte; using %s's (a joint fit publishes one "
                    "matrix for all Samples)", mid, keys[0])
    check_pseudo_counts(mm, mid)
    units = []
    for d in dss:
        try:
            units.append(fitprep.hex_units(d, None, hex_size, model=mid, allow_remote_whole=args.allow_remote_whole,
                                           source=route))
        except fitprep.FitPrepError as err:
            if "--allow-remote-whole" in str(err):
                raise UserFixableError(f"de samples --method {args.method} builds hexagon units from every molecule "
                                       f"of each Sample: {REMOTE_WHOLE}. Pass --allow-remote-whole (the units are "
                                       "cached afterwards)") from None
            raise
    mfile = Path(f"{out}.model.tsv")
    if tools.is_dry_run():
        model_how = None
    elif route == "fic":
        model_how = fitprep.write_fic_model(dss[0], mid, mfile, K)[0]
    else:
        model_how = fitprep.write_catalog_model(dss[0], mid, mfile, K)
    labels = _labels(keys)
    cmd = ["punkst", tool, "--in-data", *[u["txt"] for u in units], "--in-meta", *[u["json"] for u in units],
           "--labels", *labels, "--model", mfile, "--link", args.link, "--out", out, "--threads", tools.threads(),
           "--seed", args.seed, "--min-count-per-feature", mgt]
    if min_count is not None:
        cmd += ["--min-count", min_count]
    if args.min_units_per_feature is not None:
        cmd += ["--min-units-per-feature", args.min_units_per_feature]
    if args.se_method is not None:
        cmd += ["--se-method", args.se_method]
    # never --max-pval: punkst would drop rows before the BH FDR (see filter_max_pval)
    tools.run(cmd)
    if tools.is_dry_run():
        return _dry({"dataset": dss[0].name, "samples": keys, "model": mid, "method": args.method,
                     "hex_size": hex_size, "route": route, "units": {k: u["route"] for k, u in zip(keys, units)}})
    names = dss[0].factor_names(mid)
    outputs, summary = [str(mfile)], {}
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            a, b = labels[i], labels[j]
            c = f"{a}_vs_{b}"
            raw_c, raw = pois_raw_name(out, a, b)
            t = tidy_pois(raw, a, b, names, args.min_units, args.keep_untestable, contrast=c)
            n_all = len(t)
            t, dropped = filter_max_pval(t, args.max_pval)
            write_tsv(t, f"{out}.{c}.tidy.tsv")
            extra = [f"{out}.{raw_c}.eta0.tsv"] + ([f"{out}.{raw_c}.dispersion.tsv"] if args.method == "nb" else [])
            outputs += [str(raw), *[e for e in extra if Path(e).exists()], f"{out}.{c}.tidy.tsv"]
            summary[c] = summarize_pois(t, a, b, n_all, dropped)
    model_read = [str(tables[0])] if route == "fic" else None
    inputs = {"dataset": ({d.sample: d.provenance_record(route=route, files=model_read) for d in dss}
                          if len(dss) > 1 else dss[0].provenance_record(route=route, files=model_read)),
              "samples": keys, "route": route,
              "sample_ids": [d.sample_id() for d in dss], "model": mid, "model_table": str(tables[0]),
              "model_file": model_how, "units": {k: {"txt": u["txt"], "json": u["json"], "route": u["route"],
                                                      "cached": u.get("cached")} for k, u in zip(keys, units)}}
    params = {"method": args.method, "tool": tool, "source": getattr(args, "source", "auto"), "route": route,
              "hex_size": hex_size, "link": args.link,
              "se_method": args.se_method, "min_count": min_count, "min_gene_total": mgt,
              "min_units_per_feature": args.min_units_per_feature, "min_units": args.min_units, "seed": args.seed,
              "keep_untestable": bool(args.keep_untestable), "max_pval": args.max_pval,
              "direction": "contrast A_vs_B: beta > 0 means higher in B; beta is half the B - A difference on the "
                           "link scale"}
    params["elapsed_s"] = round(time.time() - t0, 2)
    prov = tools.write_provenance(out, kind="de", inputs=inputs, outputs=outputs, params=params,
                                  notes={"summary": summary})
    echo(f"de samples --method {args.method}  {dss[0].name}  model {mid}  ({', '.join(keys)}; hexagons "
         f"{hex_size:g} µm; link {args.link}; route {route})")
    for c, s in summary.items():
        echo(f"  {c}: {s['rows']} rows ({s['rows_low_n']} low_n, {s['rows_untestable']} untestable"
             f"{' kept' if args.keep_untestable else ' dropped'}), {s['rows_fdr05_not_low_n']} with fdr < 0.05 and "
             f">= {args.min_units} units; beta > 0 = higher in {s['label_b']} (beta = half the difference)")
        for r in s["top"]:
            echo(f"    {r['K']:>3} {r['name'][:28]:<28} {r['gene']:<10} beta {_fmt(r['beta'], '+.2f')}  "
                 f"log10p {_fmt(r['log10p'], '.1f')}  higher in {r['direction']}  (units {r['n_units']})")
    for o in outputs + ([prov] if prov else []):
        echo(str(o))
    return {"outputs": [str(o) for o in outputs], "provenance": str(prov) if prov else None, "contrasts": summary,
            "dataset": dss[0].name, "samples": keys, "model": mid, "method": args.method, "labels": labels,
            "route": route}


CONTRAST_META ={"anno", "anno_prefix", "pts", "pts_prefix", "pmtiles", "region", "label", "confusion"}


def read_contrast_file(path):
    """Parse a punkst contrast file as punkst does (multi_cde_pixel readContrastDesignFile): tab-separated
    when the header has `region` or an empty cell, else tabs or spaces; '#' and empty rows skipped; a row's
    label is its `label` cell or, empty, its row index. Returns {"has_region", "labels", "inputs" (per row:
    'pmtiles' when its pmtiles cell is set, else 'anno'), "contrasts": {name: (labels of the -1 rows (A), labels of
    the +1 rows (B))}}."""
    p = Path(path)
    if not p.is_file():
        raise UserFixableError(f"--contrast {path}: no such file")
    lines = p.read_text().splitlines()
    if not lines:
        raise UserFixableError(f"--contrast {path}: the file is empty")
    hdr = lines[0].split("\t")
    ws = "region" not in hdr and "" not in hdr

    def split(line):
        return [x for x in line.replace(" ", "\t").split("\t") if x] if ws else line.split("\t")

    hdr = split(lines[0])
    col = {h: i for i, h in reversed(list(enumerate(hdr)))}   # first column of each name, as punkst
    meta = {col[h] for h in CONTRAST_META if h in col}
    ccols = [i for i in range(len(hdr)) if i not in meta]
    if not ccols:
        raise UserFixableError(f"--contrast {path}: no contrast column (values -1/0/1) next to "
                               f"{', '.join(sorted(CONTRAST_META & set(hdr)))}")
    names = [hdr[i] or str(n) for n, i in enumerate(ccols)]
    has_region = "region" in col
    labels, signs, kinds = [], [], []
    for line in lines[1:]:
        if not line or line.startswith("#"):
            continue
        tok = split(line)
        if len(tok) != len(hdr):
            raise UserFixableError(f"--contrast {path}: a row has {len(tok)} columns, the header {len(hdr)}: "
                                   f"{line}")
        lab = tok[col["label"]] if "label" in col else ""
        labels.append(lab or str(len(labels)))
        kinds.append("pmtiles" if "pmtiles" in col and tok[col["pmtiles"]] else "anno")
        try:
            signs.append([int(tok[i]) for i in ccols])
        except ValueError:
            raise UserFixableError(f"--contrast {path}: contrast values must be -1, 0 or 1: {line}") from None
    if not labels:
        raise UserFixableError(f"--contrast {path}: a header but no rows")
    contrasts, excluded = {}, {}
    for j, name in enumerate(names):
        a = [lab for lab, s in zip(labels, signs) if s[j] == -1]
        b = [lab for lab, s in zip(labels, signs) if s[j] == 1]
        if not a or not b:
            raise UserFixableError(f"--contrast {path}: contrast {name} needs at least one -1 row (A) and one "
                                   "+1 row (B)")
        contrasts[name] = (a, b)
        excluded[name] = [lab for lab, s in zip(labels, signs) if s[j] == 0]
    return {"has_region": has_region, "labels": labels, "inputs": kinds, "contrasts": contrasts,
            "excluded": excluded}


def _group_label(rows):
    """Name of a contrast-file group in `direction`/`absent_in`: its row label, or 'l1+l2' for several rows."""
    return "+".join(dict.fromkeys(rows))


def _run_contrast(args, out, t0):
    """A ready punkst contrast file: the layer flags come from the first Sample; each contrast column is
    tidied like the -r route (A = the -1 rows, B = the +1 rows; nobs/sums summed over each group's rows)."""
    design = read_contrast_file(args.contrast)
    kinds = set(design["inputs"])
    if len(kinds) != 1:
        raise UserFixableError(f"--contrast {args.contrast}: rows mix pmtiles and anno inputs; one run reads one "
                               "Route (give every row a pmtiles cell, or every row anno/pts cells)")
    route = "pmtiles" if kinds == {"pmtiles"} else "fic"
    source = getattr(args, "source", "auto")
    if source != "auto" and source != route:
        raise UserFixableError(f"--source {source}, but the rows of --contrast {args.contrast} name "
                               + ("genes PMTiles" if route == "pmtiles" else "decode files (anno)")
                               + ": the contrast file sets the inputs")
    samples = [x.strip() for x in (args.samples or "").split(",") if x.strip()] or dataset_samples(args)
    ds = open_from_args(args, sample=samples[0])
    ly = decode_layer(ds, args.layer)
    feats, n_genes = write_features([ds], f"{out}.features.txt")
    mgt = _min_gene_total(args, 30 if design["has_region"] else 100)
    # anno rows: the user's files; --icol-* for a pts column follow the tiled layout of a Run directory
    flags = (pmtiles_flags(ly, feats) if route == "pmtiles"
             else ["--binary", "--K", int(ly.n_labels), "--features", feats, "--icol-x", 0, "--icol-y", 1,
                   "--icol-feature", 2, "--icol-val", 3])
    tools.run(["punkst", "multi-conditional-de-pixel", "--contrast", args.contrast, *flags,
               *_common_flags(args, mgt), "--out", out])
    names = list(design["contrasts"])
    if tools.is_dry_run():
        return _dry({"dataset": ds.name, "layer": ly.id, "contrast_names": names})
    contrasts = []
    for c, (a, b) in design["contrasts"].items():
        if set(a) & set(b):
            log.warning("contrast %s: row label(s) %s are in both groups; nobs/sums (punkst keys them by label) "
                        "cannot separate them, so count_*/n_units_* mix both groups", c,
                        ", ".join(sorted(set(a) & set(b))))
        shared0 = (set(a) | set(b)) & set(design.get("excluded", {}).get(c, []))
        if shared0:   # a 0 row with a group row's label is summed into that group's nobs/sums
            log.warning("contrast %s: row label(s) %s also label rows set to 0 in this contrast; nobs/sums (keyed "
                        "by label) include those rows, so count_*/n_units_* do not match the test. Give every "
                        "row a unique label", c, ", ".join(sorted(shared0)))
        contrasts.append((_group_label(a), _group_label(b), c, a, b))
    outputs = [str(feats)]
    summary = _write_outputs(out, contrasts, ly.names, args.min_units, outputs, args.max_pval)
    inputs = {"contrast": str(args.contrast), "dataset": ds.provenance_record(route=route), "layer": ly.id,
              "decode_id": ly.decode_id, "route": route, "n_genes": n_genes, "rows": design["labels"],
              "groups": {c: {"a": a, "b": b} for c, (a, b) in design["contrasts"].items()}}
    params = _params(args, mgt, "contrast file: -1 rows are group 0 (A), +1 rows group 1 (B); beta > 0 = higher "
                                "in B", route)
    res = _finish(out, t0, inputs, outputs, params, summary,
                  f"de samples  {ds.name}  layer {ly.id}  (contrast file {args.contrast}: {', '.join(names)}; "
                  + ("region rows" if design["has_region"] else "whole rows") + ")")
    return dict(res, dataset=ds.name, layer=ly.id, contrast_names=names)
