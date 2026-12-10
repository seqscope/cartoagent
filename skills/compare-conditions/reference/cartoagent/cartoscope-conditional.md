# CartoScope Compare > Conditional, headless

CartoScope's **Compare > Conditional** view answers: *inside ROI 1 (against ROI 2), which genes does factor F
account for, and how many molecules each?* The browser computes it from the PMTiles, so it has no API. cartoagent
rebuilds every column from the same Catalog without a browser.

## Column by column

| Grid column | cartoagent | Notes |
|---|---|---|
| `roi1Count` | `pseudobulk --hard --long -r <roi1>.geojson`: the `count` of rows `roi = ROI1, K = F` | molecules of the gene in ROI 1 whose top factor (K1) is F |
| `roi2Count` | the same table, rows `roi = ROI2` (pass both ROIs to one run) | same rule on ROI 2 |
| gene list | the union of the two ROIs' genes for factor F | the grid lists a gene found only in ROI 2 with `roi1Count` 0; the long table writes only rows with count > 0, so join the two ROIs on `gene` |
| `foldEnrichment`, `pValue` | `de region -r <roi1> -r <roi2>` (punkst conditional DE: `beta`, `log10p`, `fdr`), or the quick chi-square `markers --compare -r <roi1> -r <roi2>` (`fold_change`, `log10p`) | punkst tests, not the browser's formula: expect the same direction, not the same numbers |

```bash
cartoagent pseudobulk -d <ds> -s <sample> -l <model> -r <roi1>.geojson -r <roi2>.geojson --hard --long \
    --factors <F,F> -o <out>.cond
cartoagent de region -d <ds> -s <sample> -m <model> -r <roi1>.geojson -r <roi2>.geojson -o <out>.de
```

`<out>.cond.pseudobulk.long.tsv` has columns `roi K gene count p1_sum`, sorted by roi, K, count descending, gene
(the grid's order). `--factors` keeps only those factors; a factor with no molecules in an ROI stays as one row
with gene `''` and count 0, so "empty grid" and "not asked" stay distinct. Each ROI is counted on its own, so a
molecule inside two overlapping ROIs counts in both, as in the browser.

Direction conventions differ: `de region` `A_vs_B` has `beta > 0` = higher in **B** (ROI 2); `markers --compare`
has `fold_change > 1` = higher in **A** (ROI 1). See [reading-de.md](reading-de.md).

## The attribution rule (measured)

`roi1Count` is a **hard argmax count**: the molecules of the gene inside the ROI whose top factor K1 is F. This was
measured against browser grids read out of CartoScope: **2086 of 2090 browser gene rows matched exactly
(99.8%)**, over 24 ROIs and 151 (ROI, factor) groups of one Dataset, with groups from 1 to 389 molecules
and every factor the browser left empty also empty in the rebuild.

The **posterior-weighted rule** (sum of P1 over the same molecules) was **refuted**: 441 of 2090 rows equal
(21.1%), max difference 4 molecules. It agrees only where P1 is about 1. The long table keeps it as `p1_sum`
(with `--hard`) for reference; do not report it as the CartoScope count.

`pseudobulk --long` without `--hard` gives posterior-weighted masses over K1..K3 instead: a different quantity,
useful for cartoagent's own analyses, never equal to `roi1Count`.

## Boundary points

The 4 disagreeing rows were all single-molecule flips at the ROI edge: each flipped molecule lay within 0.0063
µm of the polygon boundary (under 0.05% of the ROI's size), and the flips went both ways. The browser's
point-in-polygon test and cartoagent's differ only for such points. cartoagent counts a molecule exactly on the
edge as inside (punkst's region export and cartoagent's own ROI test both use this convention). Expect, at most, a difference of one
molecule per gene from molecules on the ROI edge; a larger difference means a different ROI, Layer or Sample.

## Limits

- **Counts, not rows.** cartoagent sums the molecule `count`. On imaging platforms (Xenium, CosMx, MERSCOPE) each
  row is one molecule, so this equals the browser's count. On platforms whose rows carry count > 1 (Visium HD
  bins), whether the browser counts rows or sums counts was not measured.
- **Some browser extractions keep only the top 15 or 20 genes per factor.** Compare a browser export with the
  long table over the genes the browser listed, not over every gene.
- **`roi2Count` has no measured ground truth.** It is the same rule on the second ROI, so no new rule is needed.
- **Hard counts use K1 only.** A factor that is often second (K2) in an ROI is under-counted here by design; use
  the soft pseudobulk or `composition` to see it.
