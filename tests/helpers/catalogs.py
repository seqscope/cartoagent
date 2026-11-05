"""Synthetic local Catalogs for offline tests.

make_single and make_multi build the same toy Catalogs as tests/test_dataset.py (copied, so test_dataset.py
stays as it is). write_model_tables adds a model's tables to a Catalog folder in the layouts the Catalog
publishes, and registers them under the catalog.yaml keys Dataset reads (dataset.py _table / _lookup):

    key        file                              read by
    model      <model>-model.tsv                 Dataset.model_matrix   (punkst `Feature 0..K-1`)
    de         <model>-bulk-de.tsv               Dataset.de             (gene factor Chi2 pval FoldChange
                                                                         gene_total log10pval)
    info       <model>-info.tsv                  Dataset.info / top_genes
    rgb        <model>-rgb.tsv                   Dataset.colors         (Name Color_index R G B, 0-1)
    alias      <model>-alias.tsv                 Dataset.factor_names   (manual: Name Alias)
    alias_ai   <model>-alias-ai.tsv              Dataset.factor_names / alias_table (index alias)
    post       <model>-pixel-pseudobulk.tsv.gz   Dataset.pixel_pseudobulk (per-Sample, `Feature 0..K-1`)

In a Sample catalog of a Multi-sample dataset, Dataset reads `de` and `info` through `shared_de` /
`shared_info` and falls back to the plain keys, so the same keys work there.
"""

import colorsys
import gzip
import json
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from scipy import stats


# ---------------------------------------------------------------- small writers

def write_table(path, header, rows):
    """Write a TSV with a header line (no index, values as str)."""
    Path(path).write_text("\t".join(header) + "\n" + "".join("\t".join(map(str, r)) + "\n" for r in rows))
    return Path(path)


def touch(*paths):
    for p in paths:
        Path(p).write_bytes(b"")


# ---------------------------------------------------------------- toy Catalogs (as in tests/test_dataset.py)

def _lda_files(folder, mid="t12-f3", info_name=None):
    write_table(folder / f"{mid}-rgb.tsv", ["Name", "Color_index", "R", "G", "B"],
                [[0, 0, 1.0, 0.0, 0.0], [1, 1, 0.0, 1.0, 0.0], [2, 2, 0.0, 0.0, 1.0]])
    write_table(folder / f"{mid}-model.tsv", ["gene", "0", "1", "2"], [["NPHS1", 5, 1, 0], ["UMOD", 0, 9, 1]])
    write_table(folder / (info_name or f"{mid}-info.tsv"), ["Factor", "RGB", "Weight", "PostUMI", "TopGene_pval"],
                [[0, "255,0,0", 0.5, 10, "NPHS1,PODXL"], [1, "0,255,0", 0.3, 9, "UMOD"],
                 [2, "0,0,255", 0.2, 1, "LRP2"]])
    write_table(folder / f"{mid}-alias-ai.tsv", ["index", "alias"], [[0, "aliasPodocyte"], [1, "ThickAscendingLimb"]])


def make_single(folder, id_="toy-single"):
    """A single-sample Catalog: an LDA model t12-f3 and a cell model seg (bbox 0..100 x 0..50 µm)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    cat = {"id": id_, "assets": {
        "sge": {"all": "genes_all.pmtiles", "counts": "genes_bin_counts.json",
                "bins": ["genes_bin1.pmtiles", "genes_bin2.pmtiles"]},
        "factors": [
            {"id": "t12-f3", "model_id": "t12-f3", "decode_id": "t12-f3-pixel", "rgb": "t12-f3-rgb.tsv",
             "model": "t12-f3-model.tsv", "info": "t12-f3-info.tsv", "alias_ai": "t12-f3-alias-ai.tsv",
             "pmtiles": {"hex": "t12-f3.pmtiles", "raster": "t12-f3-raster.pmtiles"}},
            {"id": "seg", "decode_id": "seg", "cells_id": "seg", "rgb": "seg-rgb.tsv", "post": "seg-pseudobulk.tsv",
             "pmtiles": {"cells": "seg-cells.pmtiles", "boundaries": "seg-boundaries.pmtiles"}}],
        "basemap": {"sge": {"default": "dark", "dark": "sge-dark.pmtiles"}, "dapi": "dapi.pmtiles"}}}
    (folder / "catalog.yaml").write_text(yaml.safe_dump(cat, sort_keys=False))
    _lda_files(folder)
    write_table(folder / "seg-rgb.tsv", ["Name", "Color_index", "R", "G", "B"], [[0, 0, 1, 1, 0], [1, 1, 0, 1, 1]])
    write_table(folder / "seg-pseudobulk.tsv", ["gene", "0", "1"], [["NPHS1", 3, 0], ["UMOD", 1, 7]])
    (folder / "genes_bin_counts.json").write_text(json.dumps(
        [{"gene": "NPHS1", "count": 10, "bin": 1}, {"gene": "UMOD", "count": 20, "bin": 2}]))
    touch(*(folder / f for f in ("genes_all.pmtiles", "genes_bin1.pmtiles", "genes_bin2.pmtiles",
                                 "t12-f3.pmtiles", "t12-f3-raster.pmtiles", "seg-cells.pmtiles",
                                 "seg-boundaries.pmtiles", "sge-dark.pmtiles", "dapi.pmtiles")))
    (folder / "metainfo.yaml").write_text(yaml.safe_dump({
        "size": {"xmin": "0", "ymin": "0", "xmax": "100", "ymax": "50"}, "N": {"n_genes": 2, "n_count": 30.0},
        "factors": [{"display_name": "FICTURE - 3 factors"}, {"display_name": "cell: toy segmentation"}]}))
    return folder


def make_multi(folder, id_="toy-multi", samples=("a", "b")):
    """A Multi-sample Catalog: multi-catalog.yaml + one catalog.yaml per Sample in '<id>-<key>/'."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    root = {"id": id_, "analysis_type": "multi-sample", "n_samples": len(samples),
            "samples": {s: f"{id_}-{s}/catalog.yaml" for s in samples},
            "assets": {"factors": {"t12-f3": {"rgb": "t12-f3-rgb.tsv", "info": "t12-f3-info.tsv"}}}}
    (folder / "multi-catalog.yaml").write_text(yaml.safe_dump(root))
    for s in samples:
        sd = folder / f"{id_}-{s}"
        sd.mkdir(exist_ok=True)
        cat = {"id": f"{id_}-{s}", "assets": {
            "sge": {"counts": "genes_bin_counts.json"},
            "factors": [{"id": "t12-f3", "decode_id": "t12-f3-pixel", "rgb": "t12-f3-rgb.tsv",
                         "model": "t12-f3-model.tsv", "info": "t12-f3-pixel-info.tsv",
                         "shared_info": "t12-f3-info.tsv", "alias_ai": "t12-f3-alias-ai.tsv",
                         "analysis_type": "multi-sample"}]}}
        (sd / "catalog.yaml").write_text(yaml.safe_dump(cat))
        _lda_files(sd)
        write_table(sd / "t12-f3-pixel-info.tsv", ["Factor", "RGB", "Weight", "PostUMI", "TopGene_pval"],
                    [[0, "255,0,0", 0.9, 10, f"SAMPLE_{s.upper()}"]])
        (sd / "genes_bin_counts.json").write_text(json.dumps([{"gene": "NPHS1", "count": 1, "bin": 1}]))
    return folder


def sample_folders(folder, id_="toy-multi", samples=("a", "b")):
    """{sample key: Sample folder} of a make_multi Catalog."""
    return {s: Path(folder) / f"{id_}-{s}" for s in samples}


# ---------------------------------------------------------------- model tables

def model_genes(n):
    """n placeholder gene names G000, G001, ..."""
    return [f"G{i:03d}" for i in range(n)]


def factor_colors(K):
    """K evenly spaced hues as (r, g, b) in 0-1."""
    return [colorsys.hsv_to_rgb(k / max(K, 1), 0.85, 0.95) for k in range(K)]


def model_matrix(K, genes, seed=0):
    """genes x K pseudo-counts: a gamma background plus one marker block per factor (gene i marks factor i % K)."""
    rng = np.random.default_rng(seed)
    m = rng.gamma(1.0, 2.0, size=(len(genes), K))
    for i in range(len(genes)):
        m[i, i % K] += 200.0 * rng.uniform(0.5, 1.5)
    return pd.DataFrame(m, index=pd.Index(list(genes), name="Feature"), columns=list(range(K)))


def bulk_de(mat):
    """punkst de-chisq-style table from a genes x K matrix: one 1-df chi-square per (gene, factor) on the 2x2
    table [in gene & factor, gene elsewhere; factor other genes, rest]. Rows with FoldChange >= 1, by factor
    then Chi2 descending."""
    m = mat.to_numpy(dtype=float)
    total = m.sum()
    row = m.sum(axis=1, keepdims=True)
    col = m.sum(axis=0, keepdims=True)
    a = m
    b = row - a
    c = col - a
    d = total - a - b - c
    with np.errstate(divide="ignore", invalid="ignore"):
        chi2 = total * (a * d - b * c) ** 2 / ((a + b) * (c + d) * (a + c) * (b + d))
        fc = (a / col) / (b / (total - col))
    chi2 = np.nan_to_num(chi2)
    log10p = -stats.chi2.logsf(chi2, 1) / np.log(10)
    rows = []
    for g_i, gene in enumerate(mat.index):
        for k in range(m.shape[1]):
            if fc[g_i, k] >= 1:
                rows.append({"gene": gene, "factor": int(mat.columns[k]), "Chi2": chi2[g_i, k],
                             "pval": 10.0 ** -log10p[g_i, k], "FoldChange": fc[g_i, k],
                             "gene_total": row[g_i, 0], "log10pval": log10p[g_i, k]})
    de = pd.DataFrame(rows, columns=["gene", "factor", "Chi2", "pval", "FoldChange", "gene_total", "log10pval"])
    return de.sort_values(["factor", "Chi2"], ascending=[True, False]).reset_index(drop=True)


def _write_feature_matrix(mat, path, fmt="%.4f"):
    out = mat.copy()
    out.index.name = "Feature"
    out.columns = [str(c) for c in out.columns]
    text = out.to_csv(sep="\t", float_format=fmt)
    path = Path(path)
    if path.suffix == ".gz":
        with gzip.open(path, "wt") as fh:
            fh.write(text)
    else:
        path.write_text(text)
    return path


def _register(folder, model_id, keys):
    """Merge the keys into the model's entry of folder/catalog.yaml (a new entry when the model is absent)."""
    cat_path = Path(folder) / "catalog.yaml"
    if not cat_path.exists():
        return None
    cat = yaml.safe_load(cat_path.read_text()) or {}
    factors = cat.setdefault("assets", {}).setdefault("factors", [])
    entry = next((f for f in factors if (f.get("id") or f.get("model_id")) == model_id), None)
    if entry is None:
        entry = {"id": model_id, "model_id": model_id, "decode_id": f"{model_id}-pixel"}
        factors.append(entry)
    entry.update(keys)
    cat_path.write_text(yaml.safe_dump(cat, sort_keys=False))
    return cat_path


def write_model_tables(folder, model_id="t12-f5", K=5, genes=None, seed=0, register=True, manual_alias=True):
    """Write a model's tables into a Catalog folder (see the module doc) and, when folder/catalog.yaml exists and
    register is True, add their keys to the model's entry (creating it with decode_id '<model>-pixel').

    The model matrix has one marker gene block per factor (gene i marks factor i % K), so the DE table and the
    info TopGene_pval column name those genes first. alias_ai names factor k 'Program<k>'; with manual_alias,
    the manual alias table names factor 0 'Manual0' (manual aliases win over AI aliases).
    Returns {key: Path} for model, de, info, rgb, alias_ai, alias (if written) and post."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    genes = list(genes) if genes is not None else model_genes(4 * K)
    rng = np.random.default_rng(seed + 1)
    mat = model_matrix(K, genes, seed)
    de = bulk_de(mat)
    cols = factor_colors(K)
    paths = {}

    paths["model"] = _write_feature_matrix(mat, folder / f"{model_id}-model.tsv")
    de_path = folder / f"{model_id}-bulk-de.tsv"
    de.to_csv(de_path, sep="\t", index=False, float_format="%.6g")
    paths["de"] = de_path
    paths["rgb"] = write_table(folder / f"{model_id}-rgb.tsv", ["Name", "Color_index", "R", "G", "B"],
                               [[k, k, f"{r:.5f}", f"{g:.5f}", f"{b:.5f}"] for k, (r, g, b) in enumerate(cols)])
    weight = mat.sum(axis=0) / mat.to_numpy().sum()
    top = {k: list(g.loc[g["FoldChange"] > 1, "gene"][:5]) for k, g in de.groupby("factor")}
    paths["info"] = write_table(
        folder / f"{model_id}-info.tsv", ["Factor", "RGB", "Weight", "PostUMI", "TopGene_pval"],
        [[k, ",".join(str(int(round(255 * v))) for v in cols[k]), f"{weight[k]:.5f}", int(mat[k].sum()),
          ", ".join(top.get(k, []))] for k in range(K)])
    paths["alias_ai"] = write_table(folder / f"{model_id}-alias-ai.tsv", ["index", "alias"],
                                    [[k, f"Program{k}"] for k in range(K)])
    if manual_alias:
        paths["alias"] = write_table(folder / f"{model_id}-alias.tsv", ["Name", "Alias"], [[0, "Manual0"]])
    post = pd.DataFrame(rng.poisson(mat.to_numpy() * 0.5).astype(float), index=mat.index, columns=mat.columns)
    paths["post"] = _write_feature_matrix(post, folder / f"{model_id}-pixel-pseudobulk.tsv.gz", fmt="%.0f")

    if register:
        _register(folder, model_id, {k: p.name for k, p in paths.items()})
    return paths
