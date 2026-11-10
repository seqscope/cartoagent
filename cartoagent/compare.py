"""Correspondence between two factor models (`cartoagent compare-models`): descriptive, no p-values.

A model is a genes x factors matrix read from the Catalog (`ds.model_matrix(model)`: LDA pseudo-counts,
projected scRNA-seq cell-type profiles, or cell-cluster pseudobulk). The two models may come from the
same or different Datasets, Samples or platforms. Steps:

 1. genes: `shared` (genes in both matrices), `panel` (shared and on both spatial gene panels,
    `ds.genes()`; restricts scRNA-seq reference matrices to the measured genes), or a FILE (one gene
    per line; first column). Genes with zero total in either model are dropped.
 2. per-factor gene distribution over those genes: p_k(g) = M[g, k] / sum_g M[g, k].
 3. transform (`--transform`):
      none    p
      sqrt    sqrt(p)                          (cosine of sqrt = Bhattacharyya coefficient)
      log     log(p + eps)                     eps = 0.1 / n_genes
      clr     log(p + eps) - mean_g log(p + eps)
      enrich  log((p + eps) / (mean_k p + eps)) within each model (gene's relative use of factor k vs
              the model's average factor; removes genes that are abundant everywhere)
 4. similarity (`--metric`) between every factor of A and every factor of B over genes:
    cosine, pearson or spearman.
 5. rank_in_a = rank of K_b among all B factors for this K_a (1 = most similar); rank_in_b likewise;
    mutual_best = both ranks are 1. Matched pairs: the Hungarian assignment (scipy
    linear_sum_assignment) maximizing the summed similarity; min(K_a, K_b) pairs, the remaining
    factors of the larger model are listed as unmatched with their best partner.

Defaults (--metric cosine --transform none) were chosen in miniagent against spatial co-occurrence on
kidney data (two fits of the same tissue): the most similar B factor agreed with the spatially most
co-occurring one more often than with the other transforms.

Spatial co-occurrence (optional): when both models decode the same molecules (same Dataset and
Sample, or two Datasets built from the same tissue), both decodes are read on one molecule Route
(`joint_route`, `molecules.load_decode`: the genes PMTiles of their Catalogs, or the fic molecule table of a local
Run directory, docs/adr/0010; raw and PMTiles-quantized coordinates never meet) and joined on (x, y, gene)
(+ occurrence index for repeated keys; the match rate is logged and must be >= --min-join). The joint mass
joint(k, l) = sum count * P_a(k) * P_b(l) over the top-3 slots is the same quantity as `cartoagent crosstab`
(summaries.joint_matrix), written in the crosstab table format.
"""

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from cartoagent import summaries as S
from cartoagent.errors import AmbiguousError, UserFixableError

log = logging.getLogger("cartoagent")

TRANSFORMS = ("none", "sqrt", "log", "clr", "enrich")
METRICS = ("cosine", "pearson", "spearman")
GENE_SETS = ("shared", "panel")


# ---------------------------------------------------------------- model references

def parse_model_spec(spec, dataset=None, sample=None):
    """'DS:SAMPLE:MODEL' | 'DS:MODEL' | 'MODEL' (with `dataset`) -> (dataset, sample, model).

    Parsed right to left so a dataset given as a path or s3:// URL may contain ':' (a part that
    contains '/' is never a sample)."""
    s = str(spec).strip()
    if not s:
        raise UserFixableError("empty model spec")
    head, sep, model = s.rpartition(":")
    if not sep:
        if not dataset:
            raise UserFixableError(f"model spec '{s}' needs a dataset: DS[:SAMPLE]:MODEL, or give -d")
        return dataset, sample, s
    ds_part, sep2, smp = head.rpartition(":")
    if sep2 and "/" not in smp and smp and not ds_part.endswith(("s3", "http", "https")):
        return ds_part, smp, model
    return head, None, model


@dataclass
class ModelRef:
    """One side of a comparison: a dataset (sample) and a model with its matrix and labels."""
    ds: object
    model: str
    matrix: pd.DataFrame                    # genes x K (int columns)
    names: dict = field(default_factory=dict)
    colors: dict = field(default_factory=dict)
    fit_level: bool = False                 # a Multi-sample fit's own matrix, loaded without a Sample

    @property
    def label(self):
        """'dataset:sample:model' (sample omitted for single-sample datasets and for a fit-level matrix loaded
        without a Sample)."""
        multi = getattr(self.ds, "is_multi_sample", False) and not self.fit_level
        return ":".join([self.ds.name] + ([str(self.ds.sample)] if multi and self.ds.sample else []) + [self.model])

    @property
    def ks(self):
        return [int(k) for k in self.matrix.columns]


FIT_LEVEL_KEYS = ("shared_post", "shared_info", "shared_de")   # catalog keys of a Multi-sample fit's own tables


def load_model(dataset, sample, model, need_sample=False, runbook=None, out=None):
    """ModelRef for (dataset, sample, model); the matrix keeps integer factor columns only.
    A Multi-sample dataset without a sample uses its first Sample (logged) when the model is fit-level (its
    catalog entry has shared_* tables: one matrix and one set of names for every Sample), unless need_sample.
    A per-sample model (e.g. a Xenium Ranger clustering of each Sample) re-raises AmbiguousError: pick a
    Sample. runbook/out: as for open_dataset (Runbook Aliases)."""
    from cartoagent.dataset import canonical_model_id, open_dataset   # lazy: data layer
    fit_level = False
    try:
        ds = open_dataset(dataset, sample=sample, runbook=runbook, out=out)
    except AmbiguousError as e:
        if need_sample or not e.choices:
            raise
        ds = open_dataset(dataset, sample=e.choices[0], runbook=runbook, out=out)
        cat = ds.entry(canonical_model_id(model))["cat"] or {}
        if not any(cat.get(k) for k in FIT_LEVEL_KEYS):
            raise AmbiguousError(f"{dataset}: model {model} is fitted per Sample (no shared_* tables); pass a "
                                 f"Sample ({', '.join(e.choices)})", choices=e.choices) from e
        log.info("%s: no sample given; model %s is fit-level, using sample %s", dataset, model, e.choices[0])
        fit_level = True
    mid = canonical_model_id(model)
    mid = ds.entry(mid)["id"]
    mat = ds.model_matrix(mid)
    keep = [c for c in mat.columns if isinstance(c, (int, np.integer))]
    if not keep:
        raise UserFixableError(f"{ds.name}/{ds.sample} {mid}: model matrix has no factor columns")
    mat = mat[keep].apply(pd.to_numeric, errors="coerce").fillna(0.0)
    mat.index = mat.index.astype(str)
    mat = mat.groupby(level=0).sum()       # duplicated gene rows (rare) are summed
    names = {int(k): v for k, v in ds.factor_names(mid).items()}
    try:
        ct = ds.colors(mid)
        colors = dict(zip(ct["K"].astype(int), ct["hex"]))
    except Exception as e:  # noqa: BLE001 - colours are cosmetic
        log.debug("%s: no colors (%s)", mid, e)
        colors = {}
    return ModelRef(ds, mid, mat, names, colors, fit_level=fit_level)


# ---------------------------------------------------------------- genes, normalization, similarity

def read_gene_file(path):
    p = Path(path)
    if not p.exists():
        raise UserFixableError(f"gene list not found: {path}")
    genes = []
    for line in p.read_text().splitlines():
        tok = line.strip().split("\t")[0].split(",")[0].strip()
        if tok and not tok.startswith("#"):
            genes.append(tok)
    if genes and genes[0].lower() in ("gene", "genes", "feature"):
        genes = genes[1:]
    return genes


def _panel(ref):
    try:
        return set(ref.ds.genes()["gene"].astype(str))
    except UserFixableError:
        log.warning("%s: no spatial gene panel found; 'panel' falls back to the matrix genes", ref.label)
        return set(ref.matrix.index)


def select_genes(a, b, how="shared"):
    """Sorted gene list used for the comparison (module doc, step 1). Returns (genes, notes)."""
    ga, gb = set(a.matrix.index), set(b.matrix.index)
    shared = ga & gb
    notes = {"genes_a": len(ga), "genes_b": len(gb), "shared": len(shared)}
    if how == "shared":
        genes = shared
    elif how == "panel":
        genes = shared & _panel(a) & _panel(b)
        notes["panel"] = len(genes)
    else:
        want = read_gene_file(how)
        genes = shared & set(want)
        notes["file"] = str(how)
        notes["file_genes"] = len(want)
        miss = [g for g in want if g not in shared]
        if miss:
            log.warning("%d of %d genes in %s are not in both models (e.g. %s)", len(miss), len(want), how,
                        ", ".join(miss[:5]))
    genes = sorted(genes)
    if genes:
        ta = a.matrix.loc[genes].sum(axis=1)
        tb = b.matrix.loc[genes].sum(axis=1)
        zero = [g for g in genes if ta[g] <= 0 or tb[g] <= 0]
        if zero:
            notes["dropped_zero"] = len(zero)
            genes = [g for g in genes if g not in set(zero)]
    if len(genes) < 10:
        raise UserFixableError(f"only {len(genes)} genes to compare {a.label} and {b.label} ({notes}); "
                               "check --genes")
    notes["used"] = len(genes)
    return genes, notes


def distributions(mat, genes):
    """genes x K matrix of per-factor gene distributions p_k(g) over `genes`. Factors with no mass
    over these genes are kept as all-zero columns (similarity NaN)."""
    m = mat.loc[genes].to_numpy(dtype=float)
    tot = m.sum(axis=0)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(tot > 0, m / np.where(tot > 0, tot, 1.0), 0.0)


def transform(p, how="none"):
    """Transform a genes x K distribution matrix (module doc, step 3)."""
    if how not in TRANSFORMS:
        raise UserFixableError(f"unknown transform '{how}' ({', '.join(TRANSFORMS)})")
    eps = 0.1 / max(p.shape[0], 1)
    if how == "none":
        return p
    if how == "sqrt":
        return np.sqrt(p)
    lp = np.log(p + eps)
    if how == "log":
        return lp
    if how == "clr":
        return lp - lp.mean(axis=0, keepdims=True)
    return lp - np.log(p.mean(axis=1, keepdims=True) + eps)     # enrich


def _rank_cols(x):
    """Column-wise average ranks (for spearman)."""
    return pd.DataFrame(x).rank(axis=0).to_numpy()


def similarity(xa, xb, metric="cosine"):
    """K_a x K_b similarity between the columns of two genes x K matrices."""
    if metric not in METRICS:
        raise UserFixableError(f"unknown metric '{metric}' ({', '.join(METRICS)})")
    a, b = np.asarray(xa, dtype=float), np.asarray(xb, dtype=float)
    if metric == "spearman":
        a, b = _rank_cols(a), _rank_cols(b)
    if metric in ("pearson", "spearman"):
        a = a - a.mean(axis=0, keepdims=True)
        b = b - b.mean(axis=0, keepdims=True)
    na, nb = np.linalg.norm(a, axis=0), np.linalg.norm(b, axis=0)
    with np.errstate(invalid="ignore", divide="ignore"):
        s = (a.T @ b) / np.outer(na, nb)
    s[~np.isfinite(s)] = np.nan
    return s


def ranks(sim):
    """(rank_in_a, rank_in_b): rank of each cell within its row / its column (1 = most similar)."""
    s = pd.DataFrame(np.nan_to_num(sim, nan=-np.inf))
    ra = s.rank(axis=1, ascending=False, method="min").to_numpy().astype(int)
    rb = s.rank(axis=0, ascending=False, method="min").to_numpy().astype(int)
    return ra, rb


def hungarian(sim):
    """[(i, j)] maximizing the summed similarity (min(K_a, K_b) pairs)."""
    from scipy.optimize import linear_sum_assignment
    s = np.nan_to_num(sim, nan=-1.0)
    r, c = linear_sum_assignment(-s)
    return list(zip(r.tolist(), c.tolist()))


def heatmap_order(sim, pairs):
    """(row order, column order) putting matched pairs on the diagonal. Rows: average-linkage order of
    the similarity profiles; columns: each row's partner in row order, unmatched columns placed right
    after the column of their most similar row."""
    from cartoagent.plotting import cluster_order
    s = np.nan_to_num(sim, nan=0.0)
    rows = list(cluster_order(s))
    pos = {r: i for i, r in enumerate(rows)}
    partner = {j: i for i, j in pairs}
    keys = []
    for j in range(s.shape[1]):
        if j in partner:
            keys.append((pos[partner[j]], 0, 0.0, j))
        else:
            best = int(np.argmax(s[:, j]))
            keys.append((pos[best], 1, -s[best, j], j))
    cols = [k[-1] for k in sorted(keys)]
    return rows, cols


def top_genes(p, genes, n=5):
    """{column index: [genes]}: top genes per factor by p_k(g) * log2(p_k(g) / mean_k p(g)) (weight x
    specificity), from the untransformed distributions."""
    eps = 0.1 / max(p.shape[0], 1)
    score = p * np.log2((p + eps) / (p.mean(axis=1, keepdims=True) + eps))
    out = {}
    for j in range(p.shape[1]):
        idx = np.argsort(-score[:, j])[:n]
        out[j] = [genes[i] for i in idx if score[i, j] > 0]
    return out


# ---------------------------------------------------------------- tables

PAIR_COLS = ["K_a", "name_a", "K_b", "name_b", "similarity", "rank_in_a", "rank_in_b", "mutual_best"]
MATCH_COLS = ["status", "K_a", "name_a", "K_b", "name_b", "similarity", "mutual_best", "rank_in_a", "rank_in_b",
              "second_b", "second_sim", "margin", "top_genes_a", "top_genes_b", "shared_top_genes"]


DEFAULT_METRIC, DEFAULT_TRANSFORM = "cosine", "none"


DEFAULT_MIN_SIMILARITY = 0.5


def compare(a, b, genes="shared", metric=DEFAULT_METRIC, how=DEFAULT_TRANSFORM, n_top=8,
            min_similarity=DEFAULT_MIN_SIMILARITY):
    """Similarity of every factor pair. Returns (pairs DataFrame, matched DataFrame, info dict).
    Matched-table status: matched (Hungarian pair), weak (Hungarian pair with similarity below
    `min_similarity`: forced by the one-to-one assignment, not a correspondence), unmatched_a /
    unmatched_b (left over from the larger model; listed with their most similar partner)."""
    gl, gnotes = select_genes(a, b, genes)
    pa, pb = distributions(a.matrix, gl), distributions(b.matrix, gl)
    sim = similarity(transform(pa, how), transform(pb, how), metric)
    ra, rb = ranks(sim)
    ka, kb = a.ks, b.ks
    I, J = np.meshgrid(np.arange(len(ka)), np.arange(len(kb)), indexing="ij")
    I, J = I.ravel(), J.ravel()
    pairs = pd.DataFrame({
        "K_a": [ka[i] for i in I], "name_a": [a.names.get(ka[i], str(ka[i])) for i in I],
        "K_b": [kb[j] for j in J], "name_b": [b.names.get(kb[j], str(kb[j])) for j in J],
        "similarity": sim[I, J], "rank_in_a": ra[I, J], "rank_in_b": rb[I, J]})
    pairs["mutual_best"] = (pairs.rank_in_a == 1) & (pairs.rank_in_b == 1)
    pairs["color_a"] = [a.colors.get(ka[i], "#808080") for i in I]
    pairs["color_b"] = [b.colors.get(kb[j], "#808080") for j in J]
    pairs["model_a"], pairs["model_b"] = a.label, b.label
    pairs["dataset_a"], pairs["sample_a"], pairs["layer_a"] = a.ds.name, a.ds.sample, a.model
    pairs["dataset_b"], pairs["sample_b"], pairs["layer_b"] = b.ds.name, b.ds.sample, b.model
    pairs["metric"], pairs["transform"], pairs["n_genes"] = metric, how, len(gl)
    pairs = pairs.sort_values(["K_a", "rank_in_a", "K_b"]).reset_index(drop=True)

    tga, tgb = top_genes(pa, gl, n_top), top_genes(pb, gl, n_top)
    matched = hungarian(sim)
    rows = []
    s = np.nan_to_num(sim, nan=-np.inf)

    def second(i, j):
        order = [jj for jj in np.argsort(-s[i]) if jj != j]
        return (kb[order[0]], float(sim[i, order[0]])) if order else (None, np.nan)

    for i, j in matched:
        sb, ss = second(i, j)
        rows.append({"status": "matched", "K_a": ka[i], "K_b": kb[j], "similarity": float(sim[i, j]),
                     "rank_in_a": int(ra[i, j]), "rank_in_b": int(rb[i, j]), "second_b": sb, "second_sim": ss,
                     "margin": float(sim[i, j]) - ss if np.isfinite(ss) else np.nan, "i": i, "j": j})
    mi, mj = {i for i, _ in matched}, {j for _, j in matched}
    for i in range(len(ka)):
        if i not in mi:
            j = int(np.argmax(s[i]))
            sb, ss = second(i, j)
            rows.append({"status": "unmatched_a", "K_a": ka[i], "K_b": kb[j], "similarity": float(sim[i, j]),
                         "rank_in_a": int(ra[i, j]), "rank_in_b": int(rb[i, j]), "second_b": sb,
                         "second_sim": ss, "margin": float(sim[i, j]) - ss if np.isfinite(ss) else np.nan,
                         "i": i, "j": j})
    for j in range(len(kb)):
        if j not in mj:
            i = int(np.argmax(s[:, j]))
            rows.append({"status": "unmatched_b", "K_a": ka[i], "K_b": kb[j], "similarity": float(sim[i, j]),
                         "rank_in_a": int(ra[i, j]), "rank_in_b": int(rb[i, j]), "second_b": None,
                         "second_sim": np.nan, "margin": np.nan, "i": i, "j": j})
    m = pd.DataFrame(rows)
    m.loc[(m.status == "matched") & ~(m.similarity >= min_similarity), "status"] = "weak"
    m["name_a"] = [a.names.get(k, str(k)) for k in m.K_a]
    m["name_b"] = [b.names.get(k, str(k)) for k in m.K_b]
    m["mutual_best"] = (m.rank_in_a == 1) & (m.rank_in_b == 1)
    m["top_genes_a"] = [",".join(tga[i]) for i in m.i]
    m["top_genes_b"] = [",".join(tgb[j]) for j in m.j]
    m["shared_top_genes"] = [",".join(g for g in tga[i] if g in set(tgb[j])) for i, j in zip(m.i, m.j)]
    m["model_a"], m["model_b"] = a.label, b.label
    m = m.drop(columns=["i", "j"])
    m["_o"] = m.status.map({"matched": 0, "weak": 1, "unmatched_a": 2, "unmatched_b": 3})
    m = m.sort_values(["_o", "similarity"], ascending=[True, False]).drop(columns="_o")
    m = m[MATCH_COLS + ["model_a", "model_b"]].reset_index(drop=True)
    rows_o, cols_o = heatmap_order(sim, matched)
    info = {"genes": gnotes, "metric": metric, "transform": how, "n_a": len(ka), "n_b": len(kb),
            "n_matched": int((m.status == "matched").sum()), "n_weak": int((m.status == "weak").sum()),
            "min_similarity": min_similarity, "n_mutual_best": int(pairs.mutual_best.sum()),
            "order_a": [ka[i] for i in rows_o], "order_b": [kb[j] for j in cols_o],
            "genes_used": gl}
    return pairs, m, info


# ---------------------------------------------------------------- spatial co-occurrence

class _Side:
    """Minimal layer stand-in for summaries.joint_matrix / probdot_cross (id + hard)."""

    def __init__(self, lid, hard=False):
        self.id, self.hard = lid, hard


def _same_tissue_key(df):
    """(x, y, gene, occurrence) key columns of a decode table (raw coordinates)."""
    g = df["gene"].astype(str).to_numpy()
    k = pd.DataFrame({"x": df["x"].to_numpy(dtype=float), "y": df["y"].to_numpy(dtype=float), "gene": g})
    if "roi" in df.columns:
        k["roi"] = df["roi"].astype(str).to_numpy()
    k["occ"] = k.groupby(list(k.columns), sort=False).cumcount().to_numpy()
    return k


def joint_route(a, la, b, lb, source="auto"):
    """The one molecule Route both decodes are read on (docs/adr/0010): raw FICTURE2 coordinates (fic Route) and
    PMTiles-quantized ones do not join on (x, y, gene). source 'fic' / 'pmtiles' applies to both sides
    (molecules.choose_source exits 4 for a side that cannot take it). 'auto': each side's auto Route when they
    agree; when they differ (e.g. a Run directory against a remote Catalog), both sides on 'pmtiles' (logged),
    and exit 4 when one side cannot be read from PMTiles (a decode found only in a Run directory's fic/).
    New in cartoagent: miniagent compare.py joined_decodes read each side on its own default route."""
    from cartoagent import molecules as M   # lazy: data layer
    if source != "auto":
        M.choose_source(a.ds, [la], source)
        M.choose_source(b.ds, [lb], source)
        return source
    ra, rb = M.choose_source(a.ds, [la], "auto"), M.choose_source(b.ds, [lb], "auto")
    if ra == rb:
        return ra
    try:
        M.choose_source(a.ds, [la], "pmtiles")
        M.choose_source(b.ds, [lb], "pmtiles")
    except UserFixableError as e:
        raise UserFixableError(
            f"the decodes take different Routes ({a.label}: {ra}, {b.label}: {rb}) and cannot both be read from "
            f"PMTiles ({e}); raw FICTURE2 and PMTiles coordinates do not join on (x, y, gene): drop --spatial, or "
            "compare decodes that share a Route") from e
    log.info("decode Routes differ (%s: %s, %s: %s): both read from the Catalogs' PMTiles", a.label, ra, b.label, rb)
    return "pmtiles"


def joined_decodes(a, b, rois=None, bbox=None, source="auto"):
    """Molecule table with columns x y gene count roi a_K1..a_P3 b_K1..b_P3 for the molecules present
    in both decodes (both read on one Route, joint_route: each Catalog's genes PMTiles, or each Run directory's
    fic molecule table). Returns (df, stats); stats carries the Route ('route') and both decodes' row sets
    ('rows_a', 'rows_b': 'molecules', every molecule of the region with unlabelled ones as K = -1)."""
    from cartoagent import layers as laymod, molecules as M   # lazy: data layer
    la = laymod.resolve(a.ds, a.model)
    lb = laymod.resolve(b.ds, b.model)
    for ly, ref in ((la, a), (lb, b)):
        if ly.kind != "decode":
            raise UserFixableError(f"{ref.label}: spatial comparison needs a decode layer, not {ly.kind}")
    route = joint_route(a, la, b, lb, source)
    da = M.load_decode(a.ds, la, bbox=bbox, rois=rois, source=route)
    db = M.load_decode(b.ds, lb, bbox=bbox, rois=rois, source=route)
    ca, cb = da.attrs.get("coord_mode"), db.attrs.get("coord_mode")
    if ca != cb:   # a guard: joint_route makes this impossible unless a reader changes
        raise UserFixableError(f"{a.label} ({ca} coordinates) and {b.label} ({cb}) cannot be joined on (x, y, gene)")
    ka, kb = _same_tissue_key(da), _same_tissue_key(db)
    on = list(ka.columns)
    ka["_ia"] = np.arange(len(ka))
    kb["_ib"] = np.arange(len(kb))
    j = ka.merge(kb, on=on, how="inner")
    stats = {"n_a": len(da), "n_b": len(db), "n_joined": len(j),
             "match_a": len(j) / len(da) if len(da) else 0.0, "match_b": len(j) / len(db) if len(db) else 0.0,
             "route": route, "coord_mode": ca, "rows_a": da.attrs.get("rows"), "rows_b": db.attrs.get("rows")}
    ia, ib = j["_ia"].to_numpy(), j["_ib"].to_numpy()
    out = pd.DataFrame({"x": j["x"].to_numpy(), "y": j["y"].to_numpy(), "gene": j["gene"].to_numpy()})
    cnt = da["count"].to_numpy()[ia] if "count" in da.columns else np.ones(len(j))
    out["count"] = cnt
    out["roi"] = da["roi"].astype(str).to_numpy()[ia] if "roi" in da.columns else "all"
    for side, src, idx, ly in (("a", da, ia, la), ("b", db, ib, lb)):
        for c in ly.columns:
            out[f"{side}_{c[len(ly.id) + 1:]}"] = src[c].to_numpy()[idx]
    return out, stats


def spatial_crosstab(a, b, df, pvalue=False, workdir=None, coverage=None):
    """Crosstab rows (the `cartoagent crosstab` table contract) of model A x model B on a joined table, per
    roi. layer_a / layer_b are the model labels; both_coverage = `coverage` (the join rate)."""
    sa, sb = _Side("a"), _Side("b")
    ka, kb = a.ks, b.ks
    na, nb = max(ka) + 1, max(kb) + 1
    out = []
    for roi, g in df.groupby("roi", sort=False):
        J = S.joint_matrix(g, sa, sb, na, nb)
        rs, cs, tot = J.sum(1), J.sum(0), J.sum()
        ia, ib = np.nonzero(rs > 0)[0], np.nonzero(cs > 0)[0]
        KA, KB = np.repeat(ia, len(ib)), np.tile(ib, len(ia))
        joint = J[KA, KB]
        exp = rs[KA] * cs[KB] / tot if tot > 0 else np.zeros(len(KA))
        t = pd.DataFrame({
            "roi": roi, "layer_a": a.label, "K_a": KA, "name_a": [a.names.get(int(k), str(k)) for k in KA],
            "layer_b": b.label, "K_b": KB, "name_b": [b.names.get(int(k), str(k)) for k in KB],
            "joint": joint, "expected": exp, "log2oe": np.log2((joint + S.PSEUDO) / (exp + S.PSEUDO)),
            "frac_of_a": joint / rs[KA], "frac_of_b": joint / cs[KB], "log10p": np.nan,
            "total": tot, "both_coverage": np.nan if coverage is None else float(coverage),
            "sample": f"{a.ds.sample}|{b.ds.sample}", "dataset": f"{a.ds.name}|{b.ds.name}"})
        if pvalue:
            pdt = S.probdot_cross(g, sa, sb, workdir=workdir)
            if pdt is not None and len(pdt):
                key = pd.MultiIndex.from_arrays([t.K_a, t.K_b])
                pk = pd.MultiIndex.from_arrays([pdt.K_a.astype(int), pdt.K_b.astype(int)])
                t["log10p"] = pd.Series(pdt["log10p"].to_numpy(), index=pk).reindex(key).to_numpy()
        out.append(t)
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame(columns=S.CROSSTAB_COLS)


def add_spatial(pairs, matched, ct):
    """Pooled (over ROIs) spatial frac_of_a / frac_of_b / log2oe columns on the pair and matched tables."""
    j = ct.groupby(["K_a", "K_b"])["joint"].sum()
    J = j.unstack(fill_value=0.0)
    rs, cs, tot = J.sum(axis=1), J.sum(axis=0), J.to_numpy().sum()
    long = J.stack().rename("spatial_joint").reset_index()
    long["spatial_frac_of_a"] = long.spatial_joint / long.K_a.map(rs).replace(0, np.nan)
    long["spatial_frac_of_b"] = long.spatial_joint / long.K_b.map(cs).replace(0, np.nan)
    exp = long.K_a.map(rs) * long.K_b.map(cs) / tot if tot > 0 else 0.0
    long["spatial_log2oe"] = np.log2((long.spatial_joint + S.PSEUDO) / (exp + S.PSEUDO))
    cols = ["spatial_joint", "spatial_frac_of_a", "spatial_frac_of_b", "spatial_log2oe"]
    out = []
    for t in (pairs, matched):
        t = t.merge(long, on=["K_a", "K_b"], how="left")
        # a pair absent from the crosstab (a factor with no decoded mass) co-occurs 0: write 0, not NaN;
        # spatial_mass_a/_b (the factor's decoded mass) = 0 marks such empty factors
        t[cols] = t[cols].fillna(0.0)
        t["spatial_mass_a"] = t.K_a.map(rs).fillna(0.0)
        t["spatial_mass_b"] = t.K_b.map(cs).fillna(0.0)
        out.append(t)
    # spatial best partner of each A factor (by frac_of_a), for the matched table
    best = long[long.spatial_joint > 0].sort_values("spatial_frac_of_a", ascending=False) \
        .drop_duplicates("K_a").set_index("K_a")
    m = out[1]
    m["spatial_best_b"] = m.K_a.map(best["K_b"])
    m["spatial_best_frac_of_a"] = m.K_a.map(best["spatial_frac_of_a"]).fillna(0.0)
    m["spatial_agrees"] = m.spatial_best_b == m.K_b
    m["empty_factor"] = (m.spatial_mass_a <= 0) | (m.spatial_mass_b <= 0)
    return out[0], m


def spatial_agreement(matched):
    """How often the gene-profile match is also the spatial best partner, for status `matched` pairs
    (empty factors excluded): {n_matched, n_agree, mass_share_agree} where mass_share_agree is the
    share of all A mass carried by agreeing matched pairs. A tie-break between --transform/--metric
    settings when both models decode the same molecules."""
    m = matched[matched.status == "matched"]
    if "empty_factor" in m:
        m = m[~m["empty_factor"].astype(bool)]
    total = float(matched.drop_duplicates("K_a").loc[lambda d: d.K_a >= 0, "spatial_mass_a"].sum()) \
        if "spatial_mass_a" in matched else 0.0
    agree = m[m.spatial_agrees]
    return {"n_matched": int(len(m)), "n_agree": int(len(agree)),
            "mass_share_agree": round(float(agree.spatial_mass_a.sum()) / total, 4) if total > 0 else None}


def safe_label(s):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(s))
