#!/usr/bin/env Rscript
# Pseudobulk DE of one cell type between two groups of Samples (called by `cartoagent de cells`).
#
# Usage: Rscript de_cells.R COUNTS.tsv SAMPLES.tsv GENES.txt OUT_PREFIX METHODS NORM
#   COUNTS.tsv   gene <sample columns>: summed counts of the cell type's cells per Sample (ALL genes)
#   SAMPLES.tsv  sample group lib_size: group levels in the order A then B; lib_size = total counts of the
#                cell type in that Sample over all genes (the offset; keep.lib.sizes = TRUE after subsetting)
#   GENES.txt    genes to test (one per line; the eligibility filter of `cartoagent de cells`)
#   METHODS      comma list of edger,limma
#   NORM         TMM | none  (TMM factors computed on all genes before subsetting to GENES)
# Writes OUT_PREFIX.edger.raw.tsv (gene logFC logCPM F PValue common_dispersion df_prior) and
# OUT_PREFIX.limma.raw.tsv (gene logFC AveExpr t PValue se). logFC = log2(B / A): positive = higher in the
# second group (B).
# edgeR: quasi-likelihood glmQLFit + glmQLFTest on ~ group. limma: voom + lmFit + eBayes.
# Needs an R with edgeR and limma (Bioconductor). Exit status 3 when one of them is not installed.

for (p in c("edgeR", "limma")) {
  if (!requireNamespace(p, quietly = TRUE)) {
    message(p, " is not installed for this R (", R.home(), ")")
    quit(status = 3)
  }
}
suppressPackageStartupMessages({
  library(edgeR)
  library(limma)
})

a <- commandArgs(trailingOnly = TRUE)
if (length(a) < 6) stop("usage: de_cells.R COUNTS SAMPLES GENES OUT METHODS NORM")
counts <- read.delim(a[1], check.names = FALSE, stringsAsFactors = FALSE)
smp <- read.delim(a[2], stringsAsFactors = FALSE, colClasses = c(sample = "character", group = "character"))
genes <- readLines(a[3])
out <- a[4]
methods <- strsplit(a[5], ",")[[1]]
norm <- a[6]

rownames(counts) <- counts$gene
y <- as.matrix(counts[, smp$sample, drop = FALSE])
lv <- unique(smp$group)
group <- factor(smp$group, levels = lv)
if (nlevels(group) != 2) stop("need two groups")
design <- model.matrix(~ group)
d <- DGEList(counts = y, lib.size = smp$lib_size, group = group)
if (norm == "TMM") d <- calcNormFactors(d, method = "TMM")
genes <- intersect(genes, rownames(d))
d <- d[genes, , keep.lib.sizes = TRUE]

w <- function(df, path) write.table(df, path, sep = "\t", quote = FALSE, row.names = FALSE)

if ("edger" %in% methods) {
  d2 <- estimateDisp(d, design)
  fit <- glmQLFit(d2, design)
  q <- glmQLFTest(fit, coef = 2)
  tt <- topTags(q, n = Inf, sort.by = "none")$table
  w(data.frame(gene = rownames(tt), logFC = tt$logFC, logCPM = tt$logCPM, F = tt$F, PValue = tt$PValue,
               common_dispersion = d2$common.dispersion, df_prior = fit$df.prior[1]),
    paste0(out, ".edger.raw.tsv"))
}
if ("limma" %in% methods) {
  v <- voom(d, design)
  fit <- eBayes(lmFit(v, design))
  tt <- topTable(fit, coef = 2, number = Inf, sort.by = "none")
  w(data.frame(gene = rownames(tt), logFC = tt$logFC, AveExpr = tt$AveExpr, t = tt$t, PValue = tt$P.Value,
               se = sqrt(fit$s2.post[match(rownames(tt), rownames(fit))]) *
                 fit$stdev.unscaled[match(rownames(tt), rownames(fit)), 2]),
    paste0(out, ".limma.raw.tsv"))
}
