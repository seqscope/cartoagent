# Optional R for cell-level DE; reference data from local files or public downloads

Two kinds of input come from outside the Catalogs and the four tools ([0002](0002-four-tools-punkst-first.md)):
R packages for cell-level differential expression, and reference data such as gene sets and single-cell
references. The user decided (2026-11-04) how both are used.

## R is optional

`cartoagent de cells` compares one cell type between two groups of Samples on a `sc mex` Cell matrix. Its default
test, a Wilcoxon rank-sum on segmented cells that matches Seurat's FindMarkers, is written in Python in
`cartoagent/stats.py` (`lognorm`, `seurat_log2fc`, `wilcox_sparse`), so cell-level DE works with no R. The
Sample-level pseudobulk tests (edgeR quasi-likelihood, limma-voom) and Seurat's own FindMarkers are not written
again in Python. They run as R scripts shipped with the package (`cartoagent/R/de_cells.R`,
`cartoagent/R/seurat_findmarkers.R`) through an Rscript the user provides.

- R is not a Python dependency and is not in the Docker image or the Lambda.
- The Rscript comes from `--rscript` or `CARTOAGENT_RSCRIPT` (edgeR and limma) and from `--seurat-rscript` or
  `CARTOAGENT_SEURAT_RSCRIPT` (Seurat), else `Rscript` on PATH. The two may be different R installations.
- A missing Rscript, or an R without the packages, exits 4 before any work, with a hint to use `--methods wilcox`.
- R runs through `tools.run` like the other external tools, so its command line is in the provenance JSON.
- Tests of the R methods skip unless an Rscript with the packages is found. A stand-in Rscript tests the Python side
  (inputs written, raw tables read back).

## Reference data: local files and public downloads

Analyses may use reference data the Catalog does not hold: gene sets (GMT or JSON files), Marker references and
single-cell references.

- Local files the user supplies are always allowed.
- Public downloads are allowed when they need no credentials: anonymous CELLxGENE Census reads, through an
  optional Python dependency that is not in the Docker image, and MSigDB gene-set downloads, which carry a licence
  note in the outputs that use them.
- Downloads are cached locally under the cartoagent cache. Nothing is uploaded.
- No reference data ships in the package; what a Runbook used is named, with its source and version, in the
  provenance of the outputs that used it.
- Implemented: local reference files (`annotate reference`, `annotate evidence --reference`, `genesets ora
  --sets`); the CELLxGENE Census builder `annotate reference build` (optional extra `census`: `pip install
  '.[census]'`; no release default; writes the reference TSV and the sidecar JSON the projection reads); and
  `genesets fetch msigdb` (GMT files with a sha256 manifest `msigdb.sources.json`, cached under the cartoagent
  cache, the MSigDB licence note printed and carried into the provenance of `genesets ora`).

## Consequences

- The default method set of `de cells` (wilcox, pseudobulk-edger, pseudobulk-limma) needs R. On a machine without it,
  including the Docker image, run `--methods wilcox` and say in the report that cell-level p-values are inflated
  (cells of one Sample are not replicates).
- ADR [0002](0002-four-tools-punkst-first.md) still holds: the only test written here is the Wilcoxon in
  `stats.py`; edgeR, limma and Seurat are external tools, like punkst.
- A Runbook that used a public download can be repeated by anyone with network access; one that used a local
  reference file needs that file, which the Runbook should keep or name.
