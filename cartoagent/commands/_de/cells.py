"""`cartoagent de cells`: cell-type-specific DE between two groups of Samples on segmented cells, from the 10x MEX
folders that `cartoagent sc mex` writes (one sub-folder per Sample).

Groups: --groups 'A:s1,s2;B:s3,s4' (or --groups-tsv sample<TAB>group [--compare A,B]). Contrast A_vs_B;
log2fc_<B>_vs_<A> > 0 means HIGHER IN B (the second group); `direction` names the higher group.

Cells of label K are taken from the Samples with at least --min-cells-per-sample cells of K (the other Samples are
dropped for that label, for every method). Gene eligibility (before testing, per label; the same for every
method): max(pct_A, pct_B) >= --min-pct AND count_A + count_B >= --min-count, where pct = the fraction of the
label's cells with count >= 1 and count = the summed raw counts. The specificity index spec_<g> (mean per cell in K
/ the largest mean over the other labels with >= --spec-min-cells cells in group g, all cells of the group) is a
FLAG (`low_spec_<g>` when below --low-spec), never a filter: a gene much higher in another cell type is a
spillover or segmentation-contamination candidate.

Methods:
  wilcox            Seurat FindMarkers(test.use = "wilcox") on cells, computed in Python by cartoagent.stats
                    (lognorm, seurat_log2fc, wilcox_sparse): log1p(count / n_counts * 1e4), avg_log2FC as Seurat
                    v5 (--fc-version 4 for v4), Wilcoxon rank-sum with tie and continuity correction, p_bonf =
                    Seurat p_val_adj (p x panel size). Cells are treated as independent observations, so the
                    p-values are inflated compared with Sample-level tests (cells of one Sample are not
                    replicates). Needs no R.
  seurat-wilcox     (optional, not in the default set) the same test run by real Seurat FindMarkers
                    (cartoagent/R/seurat_findmarkers.R; min.pct 0, logfc.threshold 0 on the eligible genes) with
                    an Rscript whose R has Seurat: --seurat-rscript, else $CARTOAGENT_SEURAT_RSCRIPT, else the
                    pseudobulk Rscript. p underflows to 0 as in Seurat (log10p = inf, flag p_underflow); ties in
                    log10p are ranked by |log2FC|. seurat_pct_<g> are Seurat's rounded pct.1 / pct.2.
  pseudobulk-edger  per-Sample sums of K's cells -> edgeR quasi-likelihood (glmQLFit / glmQLFTest, TMM; lib.size =
                    the cell type's total count in that Sample over all genes) on ~ group. Unit = Sample.
  pseudobulk-limma  the same pseudobulk -> limma-voom (voom, lmFit, eBayes).
  The pseudobulk methods run cartoagent/R/de_cells.R with an Rscript whose R has edgeR and limma: --rscript,
  else $CARTOAGENT_RSCRIPT, else `Rscript` on PATH. Seurat and edgeR / limma may live in different R installations,
  hence two Rscript options. R is optional: without it, run --methods wilcox.

Refused input: a MEX that `sc mex` built from subsampled tiles (below the archive's max zoom) is not for per-cell
DE (singlecell.require_full_resolution, exit 4).
Warned input: labels from a cell model fitted per Sample (a Xenium Ranger clustering of each Sample, say): label K
of one Sample is not label K of another, so pooling K across Samples compares different cell types. With -d the
Catalog says whether the model is per Sample; without it, a label whose names differ between the Samples' cells
tables is warned about.

Outputs: PREFIX.<method>.tsv (tidy: test contrast K name gene log2fc_<B>_vs_<A> effect_raw se log10p p_perm fdr
count_<A> count_<B> n_units_<A> n_units_<B> pct_<A> pct_<B> rank_p rank_up flags direction, then method columns;
fdr = BH within K over its eligible genes), PREFIX.eligibility.tsv (every gene x label, pass_* columns),
PREFIX.samples.tsv (sample group K n_cells lib_size included), PREFIX.pseudobulk.K<k>.tsv (+ .samples.tsv,
.genes.txt, PREFIX.K<k>.<edger|limma>.raw.tsv), PREFIX.seurat.K<k>.raw.tsv and PREFIX.de.provenance.json.
"""

import logging
import os
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import sparse

from cartoagent import molecules as M, names as nmod, params as parmod, singlecell as SC, stats as ST, tools
from cartoagent.cli import add_dataset_args, add_output_args, echo
from cartoagent.dataset import open_from_args
from cartoagent.errors import CartoagentError, UserFixableError
from cartoagent.tsv import read_tsv, write_tsv

log = logging.getLogger("cartoagent")

METHODS = ("wilcox", "pseudobulk-edger", "pseudobulk-limma", "seurat-wilcox")
DEFAULT_METHODS = ("wilcox", "pseudobulk-edger", "pseudobulk-limma")
R_DIR = Path(__file__).resolve().parent.parent.parent / "R"
R_SCRIPT = R_DIR / "de_cells.R"
SEURAT_R_SCRIPT = R_DIR / "seurat_findmarkers.R"
MODULE = "de_cells"   # Parameter file module of the gates below

# (key, flag, cast, code default, provenance). None of these was tuned on a dataset: the class says what they are.
GATES = (
    ("min_pct", "--min-pct", float, 0.1, "CONVENTION: Seurat FindMarkers' own min.pct default"),
    ("min_count", "--min-count", float, 50.0,
     "INHERITED: the earlier de cells default (an author setting, not calibrated on a dataset)"),
    ("min_cells_per_sample", "--min-cells-per-sample", int, 20,
     "INHERITED: the earlier de cells default (an author setting, not calibrated on a dataset)"),
    ("sens_pct", "--sens-pct", None, [0.05, 0.2],
     "INHERITED: the earlier de cells sensitivity thresholds (pass_pct<p> columns; reported, never a filter)"),
    ("sens_count", "--sens-count", None, [20.0, 100.0],
     "INHERITED: the earlier de cells sensitivity thresholds (pass_count<c> columns; reported, never a filter)"),
    ("spec_min_cells", "--spec-min-cells", int, 50,
     "INHERITED: the earlier de cells default for the specificity flag (a flag, never a filter)"),
    ("low_spec", "--low-spec", float, 0.2,
     "INHERITED: the earlier de cells default for the specificity flag (a flag, never a filter)"),
    ("min_samples", "--min-samples", int, 2,
     "CONVENTION: two Samples per group is the least a pseudobulk dispersion estimate needs"),
)

R_HINT = ("R is optional: use --methods wilcox (Python, no R), or give an Rscript whose R has edgeR and limma "
          "(Bioconductor) with --rscript PATH or CARTOAGENT_RSCRIPT")
SEURAT_HINT = ("give --seurat-rscript PATH or set CARTOAGENT_SEURAT_RSCRIPT to an Rscript whose R has Seurat (presto "
               "recommended), or use --methods wilcox (the Python re-implementation of the same test)")


def register(sub):
    c = sub.add_parser(
        "cells", help="cell-type DE between two groups of Samples on segmented cells (MEX from `sc mex`)",
        description="Cell-type-specific DE between two groups of Samples on segmented cells (the 10x MEX folders "
                    "of `cartoagent sc mex`): a Seurat-equivalent Wilcoxon test on cells (Python, no R) and, with "
                    "an Rscript, per-Sample pseudobulk edgeR-QL / limma-voom and real Seurat FindMarkers, after one "
                    "gene eligibility filter shared by all methods. Contrast A_vs_B: log2fc > 0 means higher in B "
                    "(the second group). The Wilcoxon methods treat cells as independent observations, so their "
                    "p-values are inflated compared with Sample-level tests (cells of one Sample are not "
                    "replicates); the pseudobulk methods use the Sample as unit. Labels from a cell model fitted "
                    "per Sample are warned about: label K of one Sample is then not label K of another. A MEX built "
                    "from subsampled tiles is refused.")
    add_dataset_args(c, model=True, roi=False, required=False)
    for a in c._actions:
        if "--dataset" in a.option_strings:
            a.help = ("Dataset the MEX was built from (optional): its label names (Names tables apply) and the "
                      "check whether the cell model is fitted per Sample. Same forms as other commands: an Alias, "
                      "a CartoStore id, a Catalog path or URL")
        elif "--sample" in a.option_strings:
            a.help = ("Sample of the Dataset whose label names are used, when the MEX folder names are not Sample "
                      "keys (default: the first Sample of --groups)")
        elif "--model" in a.option_strings:
            a.help = "not used here (the labels are those of the cell model the MEX was built with)"
        elif "--cell-model" in a.option_strings:
            a.help = ("cell model whose labels the MEX carries, for names and the per-Sample check with -d "
                      "(default: the one recorded by `sc mex`)")
    add_output_args(c)
    c.add_argument("--mex", required=True, help="folder written by `cartoagent sc mex` (one sub-folder per Sample)")
    c.add_argument("--groups", help="'A:s1,s2;B:s3,s4' (the order defines A_vs_B; log2fc > 0 = higher in B)")
    c.add_argument("--groups-tsv", metavar="TSV",
                   help="sample<TAB>group table (a header line with a 'group' column is allowed)")
    c.add_argument("--compare", help="with a --groups-tsv of more than two groups: the two groups A,B, in that order")
    c.add_argument("--factors", "--label", "-k", dest="factors", required=True,
                   help="label (cell cluster) ids K to test, comma list (see <mex>/label_counts.tsv)")
    c.add_argument("--methods", default=",".join(DEFAULT_METHODS),
                   help=f"comma list of {', '.join(METHODS)} [{','.join(DEFAULT_METHODS)}]; only wilcox runs "
                        "without R")
    c.add_argument("--fc-version", type=int, choices=(5, 4), default=5,
                   help="wilcox avg_log2FC formula of Seurat v5 (pseudocount added to the sum) or v4 [5]")
    c.add_argument("--rscript", metavar="PATH",
                   help="Rscript with edgeR + limma for the pseudobulk methods [$CARTOAGENT_RSCRIPT, else Rscript "
                        "on PATH]")
    c.add_argument("--seurat-rscript", metavar="PATH",
                   help="Rscript with Seurat for seurat-wilcox [$CARTOAGENT_SEURAT_RSCRIPT, else the --rscript one]")
    c.add_argument("--min-pct", type=float, default=None,
                   help="a gene is eligible when the fraction of the label's cells with count >= 1 reaches this in "
                        "at least one group [0.1, Seurat's min.pct default; or de_cells.min_pct in --params]")
    c.add_argument("--min-count", type=float, default=None,
                   help="... and its total count in the label's cells (both groups) is at least this [50, a starting "
                        "value, not tuned on a dataset; or de_cells.min_count in --params]")
    c.add_argument("--min-cells-per-sample", type=int, default=None,
                   help="drop a Sample for a label when it has fewer cells of that label [20, a starting "
                        "value, not tuned on a dataset; or de_cells.min_cells_per_sample in --params]")
    c.add_argument("--sens-pct", default=None,
                   help="sensitivity min-pct values, reported as pass_pct<p> columns [0.05,0.2]")
    c.add_argument("--sens-count", default=None,
                   help="sensitivity min-count values, reported as pass_count<c> columns [20,100]")
    c.add_argument("--spec-min-cells", type=int, default=None,
                   help="other labels need this many cells in the group to enter the specificity index [50]")
    c.add_argument("--low-spec", type=float, default=None,
                   help="flag low_spec_<g> when spec_<g> is below this (a flag, never a filter) [0.2]")
    c.add_argument("--norm", choices=("TMM", "none"), default="TMM", help="edgeR / limma normalisation [TMM]")
    c.add_argument("--min-samples", type=int, default=None,
                   help="the pseudobulk methods need at least this many kept Samples per group [2]")
    parmod.add_params_arg(c)
    c.set_defaults(func=run)
    return c


# ---------------------------------------------------------------- Rscript

def _which(r):
    if not r:
        return None
    if os.sep in str(r):
        return str(r) if os.path.isfile(r) and os.access(r, os.X_OK) else None
    return shutil.which(str(r))


def _has_packages(r, pkgs):
    expr = " && ".join(f"requireNamespace('{p}', quietly = TRUE)" for p in pkgs)
    res = subprocess.run([r, "-e", f"quit(status = if ({expr}) 0 else 3)"], capture_output=True, text=True)
    return res.returncode == 0


def rscript(args=None, check=False):
    """Rscript for edgeR / limma: --rscript, else $CARTOAGENT_RSCRIPT, else Rscript on PATH. Missing (or, with
    check, an R without edgeR and limma) -> UserFixableError (exit 4) with the way out."""
    want = getattr(args, "rscript", None) or os.environ.get("CARTOAGENT_RSCRIPT") or "Rscript"
    r = _which(want)
    if not r:
        raise UserFixableError(f"pseudobulk-edger / pseudobulk-limma need an Rscript; '{want}' not found. {R_HINT}")
    if check and not _has_packages(r, ("edgeR", "limma")):
        raise UserFixableError(f"pseudobulk-edger / pseudobulk-limma: edgeR and limma are not both installed for "
                               f"{r}. {R_HINT}")
    return r


def seurat_rscript(args=None, check=True):
    """Rscript for seurat-wilcox: --seurat-rscript, else $CARTOAGENT_SEURAT_RSCRIPT, else the edgeR one. With
    check, an R without Seurat is a UserFixableError (exit 4)."""
    want = (getattr(args, "seurat_rscript", None) or os.environ.get("CARTOAGENT_SEURAT_RSCRIPT")
            or getattr(args, "rscript", None) or os.environ.get("CARTOAGENT_RSCRIPT") or "Rscript")
    r = _which(want)
    if not r:
        raise UserFixableError(f"seurat-wilcox: Rscript '{want}' not found; {SEURAT_HINT}")
    if check and not _has_packages(r, ("Seurat",)):
        raise UserFixableError(f"seurat-wilcox: Seurat is not installed for {r}; {SEURAT_HINT}")
    return r


# ---------------------------------------------------------------- inputs

def _floats(v, flag):
    if isinstance(v, (list, tuple)):
        vals = v
    else:
        vals = [x for x in str(v).split(",") if x.strip()]
    try:
        return [float(x) for x in vals]
    except (TypeError, ValueError):
        raise UserFixableError(f"{flag} {v}: give a comma list of numbers") from None


def gates(args):
    """(Params, {key: value}) of the eligibility and pseudobulk gates: flag > --params > stated code default."""
    P = parmod.from_args(args)
    g = {}
    for key, flag, cast, default, prov in GATES:
        v = P.get(MODULE, key, flag=flag, default=default, provenance=prov)
        g[key] = _floats(v, flag) if cast is None else cast(v)
    if not 0 <= g["min_pct"] <= 1:
        raise UserFixableError(f"--min-pct must be in [0, 1], got {g['min_pct']}")
    if g["min_samples"] < 1 or g["min_cells_per_sample"] < 1:
        raise UserFixableError("--min-samples and --min-cells-per-sample must be >= 1")
    return P, g


def parse_methods(text):
    methods = [m.strip() for m in str(text).split(",") if m.strip()]
    bad = [m for m in methods if m not in METHODS]
    if bad or not methods:
        raise UserFixableError(f"--methods: unknown {bad or text!r}; choose from {', '.join(METHODS)}")
    return list(dict.fromkeys(methods))


def parse_labels(text):
    try:
        ks = [int(x) for x in str(text).split(",") if x.strip()]
    except ValueError:
        raise UserFixableError(f"-k {text}: give integer label ids (see <mex>/label_counts.tsv)") from None
    if not ks:
        raise UserFixableError("-k: give at least one label id")
    return list(dict.fromkeys(ks))


def _mex_dir(root, s):
    for d in (root / s, root / M.safe_name(s)):
        if SC.mex_complete(d):
            return d
    have = sorted(p.name for p in root.iterdir() if p.is_dir() and SC.mex_complete(p)) if root.is_dir() else []
    raise UserFixableError(f"no MEX for Sample '{s}' in {root} (MEX folders there: {', '.join(have) or 'none'}); "
                           "run `cartoagent sc mex` or fix the Sample names in --groups")


def load_mex(mex, samples):
    """({sample: singlecell.Sample with .Xa aligned to genes}, genes (union, first-seen order), {sample: sc mex
    params}). A matrix built from subsampled tiles is refused (exit 4)."""
    root = Path(mex)
    if not root.is_dir():
        raise UserFixableError(f"--mex {mex}: not a folder (run `cartoagent sc mex`)")
    loaded, genes, seen, metas = {}, [], set(), {}
    for s in samples:
        d = _mex_dir(root, s)
        metas[s] = SC.require_full_resolution(d)
        loaded[s] = SC.Sample(d, s)
        for g in loaded[s].genes:
            if g not in seen:
                seen.add(g)
                genes.append(g)
    for s in samples:
        loaded[s].Xa = loaded[s].align(genes)
    return loaded, genes, metas


def _mex_names(loaded):
    """({K: name} from the first Sample that has K, {K: {sample: name}}) from the MEX cells tables."""
    names, per = {}, {}
    for s, smp in loaded.items():
        c = smp.cells[smp.cells["label"].notna()].drop_duplicates("label")
        for k, n in zip(c["label"].astype(int), c["label_name"].astype(str)):
            names.setdefault(int(k), n)
            per.setdefault(int(k), {})[s] = n
    return names, per


def _open_dataset(args, samples):
    try:
        return open_from_args(args, sample=args.sample or samples[0])
    except UserFixableError:
        if args.sample:
            raise
        return open_from_args(args, sample=None)


def label_names(args, loaded, metas, samples, label_ids):
    """({K: name}, dataset info, warnings). Names: the Dataset's (Names tables > Catalog aliases) with -d, else the
    MEX cells tables'. Warns when the labels come from a per-Sample cell model (factor ids do not carry over)."""
    names, per = _mex_names(loaded)
    warnings = []
    cms = {s: m.get("cell_model") for s, m in metas.items() if m.get("cell_model")}
    if len(set(cms.values())) > 1:
        warnings.append("the Samples' labels come from different cell models (" + ", ".join(
            f"{s}: {m}" for s, m in cms.items()) + "): label ids do not carry over between them")
    for k in label_ids:
        distinct = sorted(set(per.get(k, {}).values()))
        if len(distinct) > 1:
            warnings.append(f"label {k} has different names in the Samples' cells tables ({'; '.join(distinct)}): "
                            "the labels are probably fitted per Sample, so label K is not the same cell type in "
                            "every Sample")
    info = None
    if args.dataset or getattr(args, "dataset_pos", None):
        ds = _open_dataset(args, samples)
        cm = args.cell_model or next(iter(cms.values()), None) or ds.cell_model
        info = {"dataset": ds.name, "sample": ds.sample, "catalog": ds.catalog_url, "cell_model": cm}
        if cm:
            per_sample = nmod.is_per_sample(ds, cm)
            info["per_sample_model"] = bool(per_sample)
            if per_sample:
                warnings.append(f"{ds.name}: cell model {cm} is fitted per Sample, so label K of one Sample is not "
                                "label K of another (factor ids do not carry over); pooling K across Samples "
                                "compares different cell types. Match the labels first (compare-models) or use a "
                                "model fitted jointly across the Samples")
            try:
                names.update({int(k): v for k, v in ds.factor_names(f"{cm}-cell").items()})
            except CartoagentError as e:   # e.g. a cell model without a colour table: keep the MEX names
                log.warning("%s %s-cell: no label names (%s); using the MEX cells tables' names", ds.name, cm, e)
        else:
            log.info("%s: no cell model recorded or given; label names come from the MEX cells tables", ds.name)
    else:
        log.info("no -d: label names come from the MEX cells tables, and whether the cell model is fitted per "
                 "Sample is not checked (pass -d to check)")
    for w in warnings:
        log.warning("%s", w)
    return names, info, warnings


# ---------------------------------------------------------------- per-Sample bookkeeping

def sample_stats(smp, label_ids):
    """{label: (n cells, count sum[G], cells with count >= 1 [G], library size)} of one Sample."""
    X = smp.Xa
    Xb = X.copy()
    Xb.data = (Xb.data > 0).astype(np.float64)
    out = {}
    for k in label_ids:
        idx = np.flatnonzero(smp.labels == k)
        if len(idx):
            out[k] = (len(idx), np.asarray(X[idx].sum(axis=0)).ravel(), np.asarray(Xb[idx].sum(axis=0)).ravel(),
                      float(smp.n_counts[idx].sum()))
        else:
            G = X.shape[1]
            out[k] = (0, np.zeros(G), np.zeros(G), 0.0)
    return out


def group_stats(per, samples_by_group, label_ids, include=None):
    """{(group, label): (n, sum, nnz)} pooled over the group's Samples (only `include[label]` Samples when given)."""
    st = {}
    G = len(next(iter(next(iter(per.values())).values()))[1])
    for g, ss in samples_by_group.items():
        for k in label_ids:
            keep = [s for s in ss if include is None or s in include[k]]
            n = sum(per[s][k][0] for s in keep)
            sm = np.sum([per[s][k][1] for s in keep], axis=0) if keep else np.zeros(G)
            nz = np.sum([per[s][k][2] for s in keep], axis=0) if keep else np.zeros(G)
            st[(g, k)] = (n, sm, nz)
    return st


# ---------------------------------------------------------------- tidy tables

TIDY_LEAD = ["test", "contrast", "K", "name", "gene", "{fc}", "effect_raw", "se", "log10p", "p_perm", "fdr",
             "count_{a}", "count_{b}", "n_units_{a}", "n_units_{b}", "pct_{a}", "pct_{b}", "rank_p", "rank_up",
             "flags", "direction"]


def base_tidy(test, contrast, k, name, genes, a, b, elig):
    e = elig.set_index("gene").loc[genes]
    t = pd.DataFrame({"test": test, "contrast": contrast, "K": int(k), "name": name, "gene": genes})
    for col in ("count", "pct", "spec"):
        for g in (a, b):
            t[f"{col}_{g}"] = e[f"{col}_{g}"].to_numpy()
    t["spec_flags"] = e["spec_flags"].to_numpy()
    return t


def finish_tidy(t, a, b, fc_col):
    """FDR (BH within K), rank_p / rank_up, direction and the column order of a tidy table.

    Ties in log10p (e.g. Seurat's p = 0 -> log10p inf in seurat-wilcox) are broken by |log2FC|, then by gene, so
    rank_p, rank_up and the row order do not depend on the panel order."""
    t = t.copy()
    t["fdr"] = np.nan
    for _, idx in t.groupby("K").groups.items():
        t.loc[idx, "fdr"] = ST.bh_from_log10p(t.loc[idx, "log10p"].to_numpy())
    t = t.assign(_afc=t[fc_col].abs()).sort_values(["K", "log10p", "_afc", "gene"],
                                                    ascending=[True, False, False, True],
                                                    kind="mergesort").drop(columns="_afc").reset_index(drop=True)
    t = ST.ranks(t.rename(columns={"K": "factor"}), "log10p", fc_col).rename(columns={"factor": "K"})
    t["direction"] = np.where(t[fc_col] > 0, b, np.where(t[fc_col] < 0, a, "none"))
    lead = [c.format(fc=fc_col, a=a, b=b) for c in TIDY_LEAD]
    t = t.sort_values(["K", "log10p"], ascending=[True, False], kind="mergesort").reset_index(drop=True)
    return t[lead + [c for c in t.columns if c not in lead]]


def _flags(t, extra=None):
    f = []
    for i in range(len(t)):
        x = [] if t["spec_flags"].iat[i] == "." else str(t["spec_flags"].iat[i]).split(",")
        if extra is not None and extra[i]:
            x.append(extra[i])
        f.append(",".join(x) if x else ".")
    return f


# ---------------------------------------------------------------- methods

def _cells_of(loaded, by_group, inc, k, g):
    for s in by_group[g]:
        if s in inc:
            smp = loaded[s]
            yield s, smp, np.flatnonzero(smp.labels == k)


def run_wilcox(loaded, by_group, inc, k, tg, cols, a, b, el, name, contrast, fc_col, n_panel, fc_version=5):
    """Seurat-equivalent Wilcoxon on the label's cells (cartoagent.stats); None when a group has no cells."""
    mats = {}
    for g in (a, b):
        parts = [ST.lognorm(smp.Xa[idx], smp.n_counts[idx])[:, cols] for _, smp, idx in
                 _cells_of(loaded, by_group, inc, k, g)]
        mats[g] = sparse.vstack(parts).tocsc() if parts else sparse.csc_matrix((0, len(cols)))
    n_by = {g: mats[g].shape[0] for g in (a, b)}
    if n_by[a] == 0 or n_by[b] == 0:
        log.warning("label %d: no cells in one group; wilcox skipped", k)
        return None
    t = base_tidy("wilcox", contrast, k, name, tg, a, b, el)
    w = ST.wilcox_sparse(mats[a], mats[b])
    t[fc_col] = ST.seurat_log2fc(mats[a], mats[b], version=fc_version)
    t["effect_raw"] = w["auc"]
    t["se"] = np.nan
    t["log10p"] = w["log10p"]
    t["p_perm"] = np.nan
    t[f"n_units_{a}"] = n_by[a]
    t[f"n_units_{b}"] = n_by[b]
    t["flags"] = _flags(t)
    t["z"] = w["z"]
    t["p"] = w["p"]
    t["p_bonf"] = np.minimum(1.0, w["p"] * n_panel)        # Seurat p_val_adj: x every feature (the panel)
    t["unit"] = "cell"
    return t


def run_seurat(loaded, by_group, inc, k, genes, tg, a, b, el, name, contrast, fc_col, out, rscript_path, outputs):
    """Real Seurat FindMarkers via cartoagent/R/seurat_findmarkers.R (ident.1 = B, ident.2 = A)."""
    parts, rows = [], []
    for g in (a, b):
        for s, smp, idx in _cells_of(loaded, by_group, inc, k, g):
            parts.append(smp.Xa[idx])
            bc = smp.cells["barcode"].astype(str).to_numpy()[idx]
            rows.append(pd.DataFrame({"barcode": [f"{s}_{x}" for x in bc], "group": g}))
    cells = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(columns=["barcode", "group"])
    n_by = {g: int((cells["group"] == g).sum()) for g in (a, b)}
    if n_by[a] == 0 or n_by[b] == 0:
        log.warning("label %d: no cells in one group; seurat-wilcox skipped", k)
        return None
    pre = f"{out}.seurat.K{k}"
    SC.write_mtx(f"{pre}.counts.mtx.gz", sparse.vstack(parts).T)
    Path(f"{pre}.features.txt").write_text("\n".join(genes) + "\n")
    write_tsv(cells, f"{pre}.cells.tsv")
    Path(f"{pre}.test_genes.txt").write_text("\n".join(tg) + "\n")
    raw_f = f"{pre}.raw.tsv"
    try:
        tools.run([rscript_path, SEURAT_R_SCRIPT, f"{pre}.counts.mtx.gz", f"{pre}.features.txt", f"{pre}.cells.tsv",
                   f"{pre}.test_genes.txt", raw_f, b, a])
    finally:
        for f in ("counts.mtx.gz", "features.txt", "cells.tsv", "test_genes.txt"):
            Path(f"{pre}.{f}").unlink(missing_ok=True)
    outputs.append(raw_f)
    raw = read_tsv(raw_f).set_index("gene").reindex(tg)
    p = raw["p_val"].astype(float).to_numpy()
    t = base_tidy("seurat-wilcox", contrast, k, name, tg, a, b, el)
    t[fc_col] = raw["avg_log2FC"].astype(float).to_numpy()
    t["effect_raw"] = np.nan
    t["se"] = np.nan
    with np.errstate(divide="ignore"):
        t["log10p"] = -np.log10(p)
    t["p_perm"] = np.nan
    t[f"n_units_{a}"] = n_by[a]
    t[f"n_units_{b}"] = n_by[b]
    t["flags"] = _flags(t, ["p_underflow" if x == 0 else "" for x in p])
    t[f"seurat_pct_{a}"] = raw["pct.2"].astype(float).to_numpy()
    t[f"seurat_pct_{b}"] = raw["pct.1"].astype(float).to_numpy()
    t["p"] = p
    t["p_bonf"] = raw["p_val_adj"].astype(float).to_numpy()
    t["unit"] = "cell"
    t["seurat_version"] = raw["seurat_version"].astype(str).to_numpy()
    return t


def run_pseudobulk(per, by_group, inc, k, genes, tg, a, b, el, name, contrast, fc_col, pb_methods, out,
                   rscript_path, norm, min_samples, outputs):
    """Per-Sample pseudobulk of label k -> edgeR-QL and/or limma-voom (cartoagent/R/de_cells.R). {method: tidy}."""
    keep = [s for g in (a, b) for s in by_group[g] if s in inc]
    ns = {g: sum(1 for s in by_group[g] if s in inc) for g in (a, b)}
    if min(ns.values()) < min_samples:
        log.warning("label %d: pseudobulk needs >= %d Samples per group, have %s; skipped", k, min_samples, ns)
        return {}
    grp = {s: g for g in (a, b) for s in by_group[g]}
    cnt = pd.DataFrame({s: per[s][k][1] for s in keep}, index=genes)
    cnt.index.name = "gene"
    cf = f"{out}.pseudobulk.K{k}.tsv"
    write_tsv(cnt.reset_index(), cf)
    sf = f"{out}.pseudobulk.K{k}.samples.tsv"
    write_tsv(pd.DataFrame({"sample": keep, "group": [grp[s] for s in keep],
                            "lib_size": [per[s][k][3] for s in keep]}), sf)
    gf = Path(f"{out}.pseudobulk.K{k}.genes.txt")
    gf.write_text("\n".join(tg) + "\n")
    outputs += [cf, sf, str(gf)]
    rpre = f"{out}.K{k}"
    short_of = {m: m.split("-", 1)[1] for m in pb_methods}
    tools.run([rscript_path, R_SCRIPT, cf, sf, gf, rpre, ",".join(short_of.values()), norm])
    n_cells = {g: sum(per[s][k][0] for s in by_group[g] if s in inc) for g in (a, b)}
    res = {}
    for m, short in short_of.items():
        rf = f"{rpre}.{short}.raw.tsv"
        outputs.append(rf)
        raw = read_tsv(rf).set_index("gene").reindex(tg).reset_index()
        t = base_tidy(m, contrast, k, name, tg, a, b, el)
        t[fc_col] = raw["logFC"].astype(float).to_numpy()
        t["effect_raw"] = raw["logFC"].astype(float).to_numpy()
        p = raw["PValue"].astype(float).to_numpy()
        with np.errstate(divide="ignore"):
            t["log10p"] = -np.log10(p)
        if short == "edger":
            F = raw["F"].astype(float).to_numpy()
            with np.errstate(divide="ignore", invalid="ignore"):
                t["se"] = np.abs(t[fc_col].to_numpy()) / np.sqrt(F)
            t["logCPM"] = raw["logCPM"].to_numpy()
            t["F"] = F
            t["common_dispersion"] = raw["common_dispersion"].to_numpy()
        else:
            t["se"] = raw["se"].to_numpy()
            t["AveExpr"] = raw["AveExpr"].to_numpy()
            t["t"] = raw["t"].to_numpy()
        t["p_perm"] = np.nan
        t[f"n_units_{a}"] = ns[a]
        t[f"n_units_{b}"] = ns[b]
        t["flags"] = _flags(t, ["few_samples" if min(ns.values()) < 3 else ""] * len(t))
        t[f"n_cells_{a}"] = n_cells[a]
        t[f"n_cells_{b}"] = n_cells[b]
        t["p"] = p
        t["unit"] = "sample"
        res[m] = t
    return res


# ---------------------------------------------------------------- command

def run(args):
    t0 = time.time()
    methods = parse_methods(args.methods)
    P, g = gates(args)
    order, groups = SC.parse_groups(args.groups, args.groups_tsv, args.compare)
    a, b = order
    contrast, fc_col = f"{a}_vs_{b}", f"log2fc_{b}_vs_{a}"
    label_ids = parse_labels(args.factors)
    samples = list(groups)
    by_group = {grp: [s for s in samples if groups[s] == grp] for grp in order}
    pb = [m for m in methods if m.startswith("pseudobulk")]
    out = tools.ensure_parent(args.out)
    if tools.is_dry_run():
        echo(f"de cells {contrast}: labels {label_ids}, Samples {by_group}, methods {methods}")
        return {"dry_run": True, "contrast": contrast, "labels": label_ids, "groups": by_group, "methods": methods,
                "gates": P.report()}
    rs = {"rscript": rscript(args, check=True) if pb else None,
          "seurat_rscript": seurat_rscript(args, check=True) if "seurat-wilcox" in methods else None}
    loaded, genes, metas = load_mex(args.mex, samples)
    names, ds_info, warnings = label_names(args, loaded, metas, samples, label_ids)
    all_labels = sorted({int(k) for smp in loaded.values() for k in smp.labels[~np.isnan(smp.labels)]})
    missing = [k for k in label_ids if k not in all_labels]
    if missing:
        raise UserFixableError(f"label(s) {missing} have no cells in the given Samples (labels: "
                               f"{', '.join(map(str, all_labels[:30]))}{' ...' if len(all_labels) > 30 else ''})")
    per = {s: sample_stats(loaded[s], all_labels) for s in samples}
    spec_stats = group_stats(per, by_group, all_labels)
    include, srows = {}, []
    for k in label_ids:
        include[k] = {s for s in samples if per[s][k][0] >= g["min_cells_per_sample"]}
        for s in samples:
            srows.append({"sample": s, "group": groups[s], "K": k, "n_cells": per[s][k][0],
                          "lib_size": per[s][k][3], "included": s in include[k]})
        dropped = [s for s in samples if s not in include[k]]
        if dropped:
            log.info("label %d: dropped %d Sample(s) with < %d cells: %s", k, len(dropped),
                     g["min_cells_per_sample"], ", ".join(dropped))
    inc_stats = group_stats(per, by_group, all_labels, {k: include.get(k, set(samples)) for k in all_labels})
    elig_all = []
    for k in label_ids:      # n_cells / pct / count: the kept Samples; specificity: every cell of the group
        el = ST.eligibility_table(inc_stats, k, genes, order, all_labels, names, g["min_pct"], g["min_count"],
                                  g["sens_pct"], g["sens_count"], g["spec_min_cells"], g["low_spec"],
                                  spec_stats=spec_stats).rename(columns={"factor": "K"})
        el["n_samples_" + a] = sum(1 for s in by_group[a] if s in include[k])
        el["n_samples_" + b] = sum(1 for s in by_group[b] if s in include[k])
        elig_all.append(el)
        log.info("label %d (%s): %d cells %s, %d cells %s; %d of %d genes eligible (min_pct %g, min_count %g)",
                 k, names.get(k, k), inc_stats[(a, k)][0], a, inc_stats[(b, k)][0], b,
                 int(el["pass_primary"].sum()), len(el), g["min_pct"], g["min_count"])
    elig = pd.concat(elig_all, ignore_index=True)
    outputs = [write_tsv(elig, f"{out}.eligibility.tsv"), write_tsv(pd.DataFrame(srows), f"{out}.samples.tsv")]
    results = {m: [] for m in methods}
    gidx = {gene: i for i, gene in enumerate(genes)}
    for k, el in zip(label_ids, elig_all):
        tg = el.loc[el["pass_primary"], "gene"].tolist()
        if not tg:
            log.warning("label %d: no eligible genes (min_pct %g, min_count %g)", k, g["min_pct"], g["min_count"])
            continue
        cols = np.array([gidx[x] for x in tg])
        name = names.get(k, str(k))
        if "wilcox" in methods:
            results["wilcox"].append(run_wilcox(loaded, by_group, include[k], k, tg, cols, a, b, el, name,
                                                contrast, fc_col, len(genes), args.fc_version))
        if "seurat-wilcox" in methods:
            results["seurat-wilcox"].append(run_seurat(loaded, by_group, include[k], k, genes, tg, a, b, el, name,
                                                       contrast, fc_col, out, rs["seurat_rscript"], outputs))
        if pb:
            for m, t in run_pseudobulk(per, by_group, include[k], k, genes, tg, a, b, el, name, contrast, fc_col,
                                       pb, out, rs["rscript"], args.norm, g["min_samples"], outputs).items():
                results[m].append(t)
    summary = {}
    for m, ts in results.items():
        ts = [t for t in ts if t is not None]
        if not ts:
            continue
        t = finish_tidy(pd.concat(ts, ignore_index=True), a, b, fc_col)
        outputs.append(write_tsv(t, f"{out}.{m}.tsv"))
        summary[m] = {int(k): {"name": names.get(int(k), str(k)), "tested": int((t["K"] == k).sum()),
                               "fdr05": int(((t["K"] == k) & (t["fdr"] < 0.05)).sum()),
                               "top_up": t[(t["K"] == k) & (t[fc_col] > 0)].head(5)["gene"].tolist(),
                               "top_down": t[(t["K"] == k) & (t[fc_col] < 0)].head(5)["gene"].tolist()}
                      for k in label_ids if (t["K"] == k).any()}
    direction = f"contrast {contrast}: {fc_col} > 0 means higher in {b}"
    inputs = {"mex": str(args.mex), "groups": by_group, "dataset": ds_info,
              "sc_mex": {s: {x: metas[s].get(x) for x in ("mode", "cell_model", "export_zoom", "max_zoom",
                                                          "subsampled")} for s in samples}}
    params = {"labels": label_ids, "methods": methods, **g, "norm": args.norm, "fc_version": args.fc_version,
              "rscript": rs["rscript"], "seurat_rscript": rs["seurat_rscript"], "direction": direction,
              "gates": P.report(), "elapsed_s": round(time.time() - t0, 2)}
    prov = tools.write_provenance(out, kind="de", inputs=inputs, outputs=outputs, params=params,
                                  notes={"summary": summary, "warnings": warnings,
                                         "independence": "wilcox and seurat-wilcox treat cells as independent "
                                                         "observations: their p-values are inflated compared "
                                                         "with Sample-level tests"})
    echo(f"de cells  {contrast}  labels {','.join(map(str, label_ids))}  ({direction})")
    for m, s in summary.items():
        for k, r in s.items():
            echo(f"  {m:<17} K {k:>3} {str(r['name'])[:28]:<28} {r['tested']:>5} genes tested, {r['fdr05']:>4} "
                 f"fdr < 0.05; up in {b}: {', '.join(r['top_up']) or '-'}")
    if any(m in summary for m in ("wilcox", "seurat-wilcox")):
        echo("  (wilcox treats cells as independent: its p-values are inflated; the pseudobulk methods use the "
             "Sample as unit)")
    for o in outputs + ([prov] if prov else []):
        echo(str(o))
    return {"contrast": contrast, "direction": direction, "labels": label_ids, "groups": by_group,
            "methods": methods, "summary": summary, "dataset": ds_info, "label_warnings": warnings,
            "gates": P.report(), "outputs": [str(o) for o in outputs], "provenance": str(prov) if prov else None}
