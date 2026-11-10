# punkst DE tests and when to use each

cartoagent takes its gene tests from punkst (ADR 0002). This page says which punkst test each command runs, what it
assumes, its defaults as cartoagent passes them, and when to pick it. The punkst page `docs/modules/de.md` in
`extern/punkst` is the authority when it and this page differ (checked against punkst `0294f8d`, 2026-11-03). Name
the command and the punkst version in every Methods text (each `.provenance.json` records both).

## The four punkst tests

| punkst command | cartoagent command | Unit of the test | Model | Use it for |
|---|---|---|---|---|
| `de-chisq` | `markers` (1-vs-rest; `--neighbors K` adds 1-vs-K-most-similar), `markers --compare` / `--rest` (two inputs) | none: one pseudobulk count per gene and label | chi-square on the gene x label table, pseudocount 0.5 | a quick look: top genes of a label in an ROI, what separates look-alike labels, a first A-vs-B screen |
| `conditional-de-region-pixel` | `de region -r A -r B` (or `-r X` against the whole Sample) | grid units (`--grid-size`, 20 µm) per factor, soft counts | binomial GLM per gene within each factor, robust (sandwich) SE; optional `--perm` | two regions of ONE Sample, within each factor |
| `multi-conditional-de-pixel` | `de samples` (default `--method pixel`), `de samples --contrast FILE` | grid units per factor, soft counts | the same binomial GLM, groups of Samples or Sample-region rows | Samples of one Multi-sample dataset on their jointly fitted model; several ROIs per Sample through a contrast file |
| `multi-conditional-de-pois` (`-nb`) | `de samples --method pois` (`nb`) | the model's hexagons (`--hex-size`), whole Samples | mixture Poisson (or negative binomial) regression; each unit's factor proportions re-estimated from the Catalog's LDA model matrix | whole Samples when unit-level counts and the model's mixture should drive the test, not per-molecule posteriors |

`crosstab` uses a fifth punkst test, `tile-op --prob-dot` (a 1-df chi-square on the 2 x 2 table of two labels), for
the co-occurrence of labels of two Layers. It is not a DE test.

### de-chisq (`markers`)

- Input: a gene x label pseudobulk (`markers -r` builds it from the ROI's molecules; `--pseudobulk FILE` takes one).
  With two inputs, the label columns must match; genes are intersected.
- What cartoagent passes: `--min-fc 1.5`, `--max-pval 1e-3`, `--min-count 10`, `--min-count-per-feature` 100 for a
  whole Sample and 20 with an ROI or `--compare` (`--min-gene-total`). punkst's own default for the last is 100.
- Every molecule counts as an independent draw: p-values are inflated for genes that cluster in space, and any
  large region gives a huge `log10p`. Rank by effect size (`--rank-by fc`) for rare labels and lead with
  `fold_change` and `frac_in_K`.
- `markers --compare`: `fold_change > 1` means higher in the FIRST input (A). This is the opposite of every
  `de` command, where beta > 0 means higher in B. Read the `direction` column.
- punkst's `--confusion` deconvolution (pairwise mode) is experimental and not exposed by cartoagent.

### conditional-de-region-pixel (`de region`)

- Molecules come with their factor posteriors (top 3 K/P) straight from the Catalog's genes PMTiles; molecules in
  each `--grid-size` square are summed per factor, weighted by P (`--min-prob`, punkst default 0.01). On a local
  Run directory's fic route (`--source auto|fic`) punkst reads the decode's own `.bin` instead (`--anno <prefix>
  --binary`, with `--pts` on the tiled molecules for a pixel-mode decode); `--source pmtiles` keeps the Catalog
  input. Both give the same calls up to a few rows at the significance edge; a pixel-mode decode counts a few
  percent more molecules on the fic route.
- Per gene and factor: X ~ Binomial(N, pi), logit(pi) = a + y b, H0: b = 0; p from robust sandwich SEs, so
  unit-to-unit variation is part of the test. `--perm N` adds permutation p-values (`p_perm`) that calibrate beta.
- cartoagent passes `--grid-size 20`, `--min-count 10` (factor-specific count per unit) and
  `--min-count-per-feature` 30 with ROIs (punkst's default is 100). `--max-pval` is never passed to punkst: the
  BH FDR is computed on the full output first.
- Regions that overlap count in both groups. With one `-r`, the reference is the Sample's bounding polygon, which
  includes the ROI: fine for a small ROI, misleading for one that holds much of the Sample.
- Outputs `.nobs.tsv` (grid units and mass per factor and side), `.sums.tsv` and a differential-abundance
  `.da.tsv` (a chi-square per factor on its total mass; `de` tidies it into `.da.tidy.tsv`).

### multi-conditional-de-pixel (`de samples`)

- The same binomial model as `de region`, with the group indicator set by Sample (or by Sample-region rows of a
  contrast file: -1 = A, +1 = B, 0 = left out).
- Only for a Model fitted jointly on every Sample, so that factor K means the same in each. A Model fitted on one
  Sample (often the platform's own cell clustering) has no meaning in another.
- **Upstream's caution:** punkst means this test for cell-type models from an external reference (pixel-decode
  with a reference pseudobulk). When the factors were learned from the same data, as an LDA fit of the Dataset is,
  the interpretation is harder; punkst calls it an exploration tool, not a rigorous test. Say so in the Methods.
- `beta_deconv`, `fc_deconv`, `log10p_deconv`: an experimental deconvolution for factor mixing, run only when at
  least two factors reach punkst's `--max-pval-deconv` (0.05). A hit that shrinks or flips there is likely a
  neighbouring factor's gene.
- Whole Samples from a remote Catalog stream the full genes PMTiles (1-2 GB each): `--allow-remote-whole`, after
  asking the user. Prefer one ROI per Sample (`-r SAMPLE=roi.geojson`). On a Run directory the contrast rows name
  each Sample's decode `.bin` (`anno`, plus `pts` for a pixel-mode decode) instead of a PMTiles file; one run never
  mixes the two kinds of row, and a `--contrast` file you write must use one kind throughout (mixed rows exit 4).

### multi-conditional-de-pois / -nb (`de samples --method pois|nb`)

- Units are hexagons of each whole Sample at the model's pitch (`--hex-size`; built once and cached). Each unit's
  factor proportions theta are re-estimated from the Catalog's LDA model matrix (the topic-word pseudo-counts
  punkst expects; a table whose columns sum to 1 is refused).
- Per gene and factor: Y ~ Poisson(sum_k theta_k g^-1(eta0 + x b)), x = -1 for A and +1 for B, H0: b = 0. The
  default link `log1p` is much faster than `log` (`--link`). `nb` adds a per-gene dispersion
  (`.dispersion.tsv`).
- **Beta is half the B - A difference on the link scale** (x = -1 / +1), so the B/A difference is 2 x beta.
- `--se-method`: 1 Fisher (model-based, punkst's default), 2 sandwich (robust), 3 both.
- Genes held by fewer than `--min-units-per-feature` units are not tested (punkst default K x 10), so `low_n` is
  rarely true unless that is lowered. A small `dist2bd` (beta near the optimiser's bound) marks an unstable
  estimate. Rows punkst could not test (dist2bd = 0 and log10p = 0) are dropped after the FDR unless
  `--keep-untestable`.
- No ROIs and no contrast file: whole Samples only. A remote Catalog needs `--allow-remote-whole`.
- On a Run directory (`--source auto|fic`) the units are the run's own hexagons and the model matrix is the run's,
  but only when `--hex-size` equals the run's hexagon width; otherwise they are built as above. Results that rest on
  the run's files are local-only: note it in the Runbook's *Reproduce* table.

## Tests punkst lacks (Python, `cartoagent/stats.py`)

| Command | Test | Unit | Why not punkst |
|---|---|---|---|
| `de genes` | quasi-Poisson over `--block-um` squares (primary), pooled count test beside it | blocks of one Sample | punkst has no label-free region test |
| `de cells` | Seurat-equivalent Wilcoxon on cells; with an `Rscript`, per-Sample pseudobulk edgeR-QL / limma-voom and Seurat FindMarkers | cells (Wilcoxon), Samples (pseudobulk) | punkst does not test segmented cells between groups of Samples |
| `da samples` | rank-sum permutation of each Factor's share over Samples, BH over Factors | Samples (or spatial blocks with `--blocks`) | punkst's `.da.tsv` is a chi-square on pooled mass, not a test over replicates |

Each of these should be proposed to the punkst developers; until then they stay in `stats.py` only.

## Which test for which question

| Question | First choice | Quick screen | Not this |
|---|---|---|---|
| Top genes of a label in a region | `markers -r ROI` | | `de region` (that compares two regions) |
| Region A vs region B, one Sample, within each factor | `de region -r A -r B` | `markers --compare -r A -r B` | `de genes` alone (it mixes composition into every gene) |
| Region A vs region B, one Sample, no labels | `de genes -r A -r B` (read `log10p_block`) | | the pooled column (inflated) |
| One ROI vs the rest of the tissue | `de region -r X` (reference includes X), or `de genes -r X --background sampled` | `markers -r X --rest` | |
| Samples of one Multi-sample dataset, within each factor | `de samples` (pixel; one ROI per Sample when whole Samples are too large) | | `markers --compare` on two Samples' pseudobulks (no unit variance) |
| Whole Samples, unit-level counts with the model's mixture | `de samples --method pois` (or `nb` when counts are over-dispersed) | | |
| One segmented cell type between groups of Samples | `sc mex` then `de cells` (pseudobulk methods for any claim across Samples) | `de cells --methods wilcox` | `de samples` (pixel factors, not segmented cells) |
| A factor's abundance between groups of Samples | `da samples` (>= 2 Samples per group) | `da samples --descriptive` | composition tables alone; the `.da.tsv` of `de` |
| Independent Datasets or a Collection | no cross-Dataset DE: compare programs with `compare-models` | | any `de` command (the factors differ) |

## Defaults that matter when comparing runs

- `--min-gene-total` (punkst `--min-count-per-feature`) changes which (gene, factor) pairs are tested, and with
  them the FDR denominator: 30 with ROIs or a contrast file with a `region` column, 100 for whole Samples and for
  pois/nb. Two runs compared side by side must use the same value; state it.
- `--grid-size` (pixel tests) sets the unit whose variation the robust SE sees: larger units, fewer units, wider
  intervals. Keep it fixed across the runs of one figure.
- `--max-pval` filters tidy rows after the FDR; it never changes `fdr`.
