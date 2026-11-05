#!/usr/bin/env Rscript
# Real Seurat FindMarkers(test.use = "wilcox") for one cell type between two groups of cells
# (called by `cartoagent de cells --methods seurat-wilcox`; needs an Rscript with Seurat >= 4, presto optional).
#
# Usage: Rscript seurat_findmarkers.R MATRIX.mtx(.gz) FEATURES.txt CELLS.tsv TEST_GENES.txt OUT.tsv IDENT1 IDENT2
#   MATRIX.mtx    genes x cells raw counts (MatrixMarket) of the cell type's cells, ALL panel genes
#                 (so nCount_RNA = the cell's total count and p_val_adj uses the panel size)
#   FEATURES.txt  one gene per matrix row
#   CELLS.tsv     barcode group (one row per matrix column)
#   TEST_GENES.txt genes to test (the eligibility filter of `cartoagent de cells`)
#   IDENT1/IDENT2 ident.1 (= group B, avg_log2FC > 0 = higher in IDENT1) and ident.2 (= group A)
# Seurat steps: CreateSeuratObject(min.cells 0, min.features 0); NormalizeData(LogNormalize, 1e4);
# FindMarkers(ident.1, ident.2, features = TEST_GENES, test.use = "wilcox", min.pct 0, logfc.threshold 0,
#             min.cells.feature 0, min.cells.group 0, return.thresh 1).
# Writes OUT.tsv: gene p_val avg_log2FC pct.1 pct.2 p_val_adj (+ seurat_version). Genes are renamed
# internally (Seurat rewrites '_' in feature names), and mapped back on output.
# Exit status 3 when Seurat is not installed.
if (!requireNamespace("Seurat", quietly = TRUE)) {
  message("Seurat is not installed for this R (", R.home(), ")")
  quit(status = 3)
}
suppressPackageStartupMessages({
  library(Matrix)
  library(Seurat)
})
a <- commandArgs(trailingOnly = TRUE)
if (length(a) < 7) stop("usage: seurat_findmarkers.R MATRIX FEATURES CELLS TEST_GENES OUT IDENT1 IDENT2")
m <- as(readMM(a[1]), "CsparseMatrix")
feat <- readLines(a[2])
cells <- read.delim(a[3], stringsAsFactors = FALSE, colClasses = "character")
test <- readLines(a[4])
id1 <- a[6]; id2 <- a[7]
stopifnot(nrow(m) == length(feat), ncol(m) == nrow(cells))
safe <- paste0("g", seq_along(feat))
rownames(m) <- safe
colnames(m) <- make.unique(cells$barcode)
so <- CreateSeuratObject(counts = m, min.cells = 0, min.features = 0)
so$group <- cells$group
so <- NormalizeData(so, normalization.method = "LogNormalize", scale.factor = 1e4, verbose = FALSE)
Idents(so) <- "group"
fs <- safe[match(intersect(test, feat), feat)]
fm <- FindMarkers(so, ident.1 = id1, ident.2 = id2, features = fs, test.use = "wilcox", min.pct = 0,
                  logfc.threshold = 0, min.cells.feature = 0, min.cells.group = 0, return.thresh = 1,
                  verbose = FALSE)
out <- data.frame(gene = feat[match(rownames(fm), safe)], fm, check.names = FALSE)
out$seurat_version <- as.character(packageVersion("Seurat"))
write.table(out, a[5], sep = "\t", quote = FALSE, row.names = FALSE)
