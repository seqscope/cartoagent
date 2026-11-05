# Reading `cartoagent de` outputs

## Files (next to `--out`)

| File | What |
|---|---|
| `<out>.<A>_vs_<B>.tidy.tsv` | one row per (factor K, gene): the table to read |
| `<out>.<A>_vs_<B>.da.tidy.tsv` | differential abundance of each factor |
| `<out>.nobs.tsv` | grid units (`nUnits`) and mass per factor and side: read first |
| `<out>.<A>_vs_<B>.tsv`, `.da.tsv`, `.sums.tsv` | raw punkst output (complete even with `--max-pval`) |
| `<out>.features.txt`, `[<out>.contrast.tsv]`, `<out>.de.provenance.json` | genes tested, contrast file, provenance |

## Tidy columns

| Column | Meaning |
|---|---|
| `beta` | punkst log effect within factor K; **> 0 = higher in B** (second side of `A_vs_B`) |
| `log10p`, `fdr` | punkst p; BH over all rows of the contrast (computed before `--max-pval` drops rows) |
| `direction` | the higher side (use it instead of re-deriving from signs) |
| `count_a`, `count_b` | the gene's soft count in K on each side |
| `absent_in` | side where `count < 1`: beta is a pseudocount bound shared by all such genes of K |
| `pi_a`, `pi_b` | the gene's estimated share within K on each side |
| `n_units_a/b`, `factor_count_a/b`, `low_n` | grid units / mass of K per side; `low_n` when units < `--min-units` (10) |
| `beta_deconv`, `fc_deconv`, `log10p_deconv` | punkst's confusion-matrix deconvolution, where it ran: sensitivity to spillover |
| `p_perm` | with `--perm N` (two groups only): permutation calibration of beta |

`se` is empty (punkst does not report it). Differential abundance: `fc` = B fraction / A fraction, so `fc < 1`
means higher in A; `low_n` and `direction` as above.

## Checks before writing a sentence

1. **`.nobs.tsv`:** a factor barely present on one side gives unstable betas even with a huge `log10p`.
2. **`low_n`:** exclude from claims (plots drop them unless `--keep-low-n`).
3. **`absent_in`:** "present only in X" rows; check the counts, not the beta.
4. **`beta_deconv`:** a hit that flips sign or shrinks a lot is probably a neighbouring factor's gene. On large
   panels the deconvolution itself can be unstable: look at its spread first.
5. **Gene identity:** is the gene a top marker of a *different* factor? Then a within-K hit may be spillover from
   that neighbour, which can differ between Samples (e.g. each patient's own epithelial genes inside stromal
   factors).
6. **Direction balance:** share of hits higher in A vs B. A strong imbalance that the composition or the other
   factors share points to a sample-level offset.
7. **Composition:** structure-vs-rest contrasts differ mostly by composition; DE within K removes much of it, but
   name the composition shift too.

## `de samples --method pois|nb` columns

`contrast K name gene beta se log10p fdr count_a count_b direction dist2bd n_units low_n [se_fisher]`

- `beta` is punkst's Beta, HALF the B - A difference on the link scale; > 0 = higher in B.
- `se` is punkst's SE (`--se-method`: 1 Fisher, 2 sandwich, 3 both; with 3, `se` is the sandwich SE and `se_fisher`
  the Fisher one).
- `count_a` / `count_b`: the gene's total count in the A / B hexagon units.
- `dist2bd`: distance of beta to the optimiser's bound; small = unstable.
- `n_units`: units with a non-zero count of the gene; `low_n` = n_units < `--min-units` (rarely true by default,
  because punkst already drops genes held by fewer than `--min-units-per-feature` units).

## `de genes` columns (label-free, two regions)

`gene count_a count_b cpm_a cpm_b log2fc dispersion z log10p fdr direction test log10p_block fdr_block log10p_pooled
fdr_pooled`

- `log2fc` = log2((b + 0.5) / total_b) - log2((a + 0.5) / total_a); > 0 = higher in B (with `--background sampled`,
  higher in the ROI).
- `log10p` / `fdr` come from `--test` (default `block`, the one to report). `dispersion` and `z` are the block
  model's; a dispersion well above 1 means the gene clusters in space and the pooled test is inflated.
- `<out>.<A>_vs_<B>.blocks.tsv` lists the blocks tested; `<out>.background.boxes.tsv` the background boxes.

## Contrast file (`de samples --contrast`)

```text
pmtiles	region	label	<A>_vs_<B>
<Sample 1 genes_all.pmtiles URL>	<roi1>.geojson	<S1_roi1>	-1
<Sample 1 genes_all.pmtiles URL>	<roi2>.geojson	<S1_roi2>	-1
<Sample 2 genes_all.pmtiles URL>	<roi3>.geojson	<S2_roi3>	1
```
- -1 = side A, 1 = side B, 0 = excluded from this contrast (punkst `docs/modules/de.md`); one column per contrast, named `<neg>_vs_<pos>`.
- Take the `pmtiles` URLs from the `<out>.contrast.tsv` an ordinary `de samples -r` run writes.
- The gene filter defaults to `--min-gene-total 30` when the file has a `region` column (ROIs) and 100 otherwise
  (whole Samples); pass the value of the run you extend so the tested (gene, factor) pairs match, and report it.
- Each contrast column is tidied like the `-r` route (`<out>.<column>.tidy.tsv`, `.da.tidy.tsv`: names, fdr,
  `low_n`, `absent_in`, `direction`); groups are named by their row labels (`l1+l2`). Give every row a unique
  label: punkst keys its per-group counts by label, so shared labels mix the counts (a warning says so).

## Plots

`plot de <tidy.tsv> -d <ds> -l <model> [-k K,K] --style both`: volcano facets per factor (blue = higher in A, red
= higher in B; highlighted = `fdr < --fdr` and not `low_n`) and a genes x factors dot plot. A table with several
contrasts needs `--contrast`. The dot plot exits 4 when nothing is significant (common for small ROI-vs-ROI
tests): pass `-g <GENES>` or report "no significant genes"; do not relax `--fdr` to make a figure.
