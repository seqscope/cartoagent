# Compare conditions: the cartoagent commands

**First check that the command runs:** `cartoagent --version`. If it does not, stop and tell the user (skill
`cartoagent` has the environment check). Do not switch to the scripts of `lite.md` by yourself: inside a Runbook they
would leave results with no Record. Use them only when the user asks for that.

`cartoagent composition` makes its sums as the lite script (`composition.py`) does: for the same regions, pixel
layers and weights the columns `roi` to `labeled_mass` hold the same numbers, and cartoagent adds `sample` and
`dataset`. For decode layers inside ROIs on the pmtiles Route the sums are punkst's own, one `punkst tiles2rois`
call per ROI (punkst v0.1.6; no molecule table; the Record's `params.method` is `punkst tiles2rois`). punkst
decides which molecules are inside an ROI (corners and molecules on a 0.01 µm grid, the outline included, holes
left out). This count is correct. The molecule table (`--from-molecules`, `--groups`, `--genes`, `--seg-metrics`, a
`-cell` layer, the whole Sample, and every table made before 2026-12-02) reads the outer outline of an ROI only: for
an ROI with a hole it also counts the molecules inside the hole (not with `--mask`, `--mask-not`, `--by`,
`composition --pool | --pool-samples` or `pseudobulk --pool-samples`, which leave them out), and for an ROI without one a count can differ by a few
molecules on the outline.
`pseudobulk` and `markers --roi` take their counts the same way. `plot composition` chooses its bar segments (`--top`, `--min-fraction`, `--keep`) with
lite's rule and draws them itself, with keys, coverage, Figure specs and label groups. Cell-cluster layers
(`<cell model>-cell`) are joined with the same code as in lite. Label groups (`--groups`) and marker shares of gene
sets (`--gene-sets`) are lite's code too (lite: `--groups`, `marker_shares.py`; skill `compare-annotations`); the
composition of a whole Sample and on a local Run directory are cartoagent's alone.

`de region` and `markers --compare` build punkst's arguments and their tidy tables with the same code as the lite
script `region_de.py` (the test and `--screen`): for the same regions, model and thresholds the tables hold the
same text. `plot de` takes from lite which rows are significant, which genes are named, the top of the axis and
where the names go, and draws the figure itself (facet counts, Figure specs, the dot style). cartoagent's false
discovery rate is `stats.bh_from_log10p` (lite's `stat_tests.py`). `da samples`, `samples profile` and
`plot da` compute their tables, tests and figure with the same code as the lite script `samples.py`
(`abundance`, `profile`): for the same Samples, model and Sample sheet the numbers are the same. `de samples`
builds punkst's arguments and its contrast file with the code of the lite script `sample_de.py`, which takes two
groups from a Sample sheet and one region per Sample; `de samples --contrast` on that script's
`.contrast.tsv` gives the same table. One ROI against the whole Sample, `--perm`, `--rest`, the fic Route,
whole Samples (`de samples` with no ROI, `--method pois|nb`), every pair of Samples in one run, `da samples
--blocks` and `--composition`, the Sample sheet in `runbook.yaml`, `de genes` and cell types are cartoagent's
alone. In `SKILL.md`, "a first Sample sheet" has no command here (write the sheet with the user; `samples
profile` gives evidence for it), "the profile of every Sample" is `samples profile`, "one region per Sample" is
`de samples` with `-r SAMPLE=roi.geojson` or `--contrast`,
"composition of regions" is `composition` and `plot composition`, "genes that differ within each factor" is
`de region` (two regions) / `de samples`, "the volcano figure" is `plot de`, "a quick screen" is
`markers --compare`, "with no model" is `de genes`, "abundance across Samples" is `da samples`, "how much of a gene's
change the composition explains" is `explained` (the lite script `explained.py` writes the same tables), and "one cell
type between groups of Samples" is `sc mex` with `de cells`.

**Scope in full.** Compare two regions of one Sample, or the Samples of a Multi-sample dataset, with cartoagent:
which punkst test to use when; composition with coverage; DE within each factor (`de region`, `de samples`,
`--method pois|nb`), label-free (`de genes`) or the quick chi-square (`markers --compare`); cell-type DE across
Samples (`sc mex`, `de cells`); factor abundance with one Sample as one observation (`da samples`,
`--descriptive`); the Sample sheet (`samples profile`); volcano and DE plots; distance trends (`profile
distance`); gene-set ORA. Explains direction (beta > 0 = higher in B), fdr, low_n, absent_in and what NOT to
conclude. Use for "what differs between X and Y", "disease vs control", "which genes are up in X", "DE",
"conditional DE", "volcano", "region A vs B", "structure vs rest", "differential abundance", "which programs expand
in disease", "donor effect", "replicates", "gene-set enrichment", "gradient around a structure".

All within-Factor gene tests come from punkst (its conditional DE models unit-to-unit variation and corrects for
inflation). The Python tests are the few reached through `cartoagent/stats.py` that punkst lacks: the Sample-level abundance test
of `da samples`, the cell-level Wilcoxon of `de cells`, the label-free block test of `de genes`, the distance trend
tests of `profile distance` and the hypergeometric test of `genesets ora`. Never compute
other p-values in Python. Which punkst test each command runs, its assumptions and defaults, and which test answers
which question: [cartoagent/punkst-de.md](cartoagent/punkst-de.md). Reading the tables in detail:
[cartoagent/reading-de.md](cartoagent/reading-de.md).
CartoScope's Compare > Conditional grid, rebuilt headlessly (counts per gene and factor in two ROIs, and which
cartoagent column replaces each grid column): [cartoagent/cartoscope-conditional.md](cartoagent/cartoscope-conditional.md).
`<out>` = `<runbook>/common/<NN>-<what>/cache/<topic>/<prefix>` while exploring, written out literally (no shell
variables); a notebook's `results/` once something reads the file, and `<runbook>/results/<topic>/<prefix>` in a
Runbook of the earlier layout (one with `run.sh`). The rule: skill `cartoagent`, *Where outputs go*.

## 1. Frame the comparison (ask if unclear)

| Settle | Why |
|---|---|
| Regions of **one Sample**, or **separate Samples**? | `de region` vs `de samples` |
| Separate Samples: **one Multi-sample dataset** (shared model)? | factor K means the same only on a jointly fitted model. Independent Datasets or a Collection: no cross-sample DE; compare programs with skill `compare-models` |
| The reference: the other condition, the rest of the tissue, a matched region? | contrast and direction |
| Which Sample is which condition? | groups come from the Sample sheet, never from a Sample key alone (section 1b) |
| Replicates per condition? | one Sample per condition supports a descriptive comparison, not a population claim; with >= 2 Samples per group use `da samples` for abundance (1 vs 1 is refused unless `--blocks`, within-section, or `--descriptive`) |
| Programs, cell profiles, or both? | `-l <model>` vs `-l <cm>` (pixel decode of the cell profiles); `-cell` layers are refused |
| A biology, not a K ("the injured program")? | find the K first (skill `characterize-programs`, section 0); ask if several qualify |
| Comparable anatomy? | whole-Sample composition mixes biology with sampling (a thin strip vs a wedge); offer matched ROIs |

## 1b. Samples of a Multi-sample dataset: the Sample sheet

Every group comparison across Samples (`da samples`, `de cells --groups-tsv`, `annotate evidence --scope-unit`)
reads its groups from the Sample sheet: `samples:` of the Dataset's Alias in `runbook.yaml`, or a TSV (`sample`,
fields..., `basis`) passed with `--sample-sheet`. Its values are what the user or you concluded, never Catalog facts.

```bash
cartoagent samples profile <ds> -m <model> -o <out>.profile                 # per-Sample bulk markers, enriched genes, similarity
cartoagent samples profile <ds> --source raw -o <out>.profile.raw           # every probed gene; the XIST / Y-gene sex check
```
- Read `<out>.profile.markers.tsv` (marker genes per 10k), `.enriched.tsv` (genes each Sample has over the
  others), `.similarity.tsv` (Sample x Sample) and `.sex.tsv`. Write each conclusion into `samples:` with its basis
  ("samples profile: XIST high, no Y genes"; "Sample name; user, <date>") and show the sheet to the user before
  any comparison uses it. `runbook check` warns about a row without a basis.
- The sex call's thresholds are flags of `samples profile` (`--male-y-cpm`, `--female-y-cpm`, `--y-relative`);
  `--y-relative` has no default (tuned per platform): ask, or take it from the Runbook's Parameter file (module
  `samples`). A pooled or missing raw panel gives only the relative call.
- Donor, condition or region inferred from a profile stays a hypothesis until the user confirms it; say "inferred"
  in every caption that groups by it. Details of the Alias mapping: skill `find-datasets`.

## 2. What is there: composition

```bash
cartoagent composition -d <ds> --samples <S1>,<S2> [-r <S1>=<S1 rois>.geojson -r <S2>=<S2 rois>.geojson] -l <model> [--sample-fields <field>] -o <out>
cartoagent plot composition <out>.composition.tsv -d <ds> --missing --top 20 -k <K,K> -o <out>
```
`--samples all` takes every Sample; `--sample-fields` adds columns of the Sample sheet to each row; `--pool-samples
NAME` adds the Samples up into one (a molecule in several ROIs of its Sample counts once; `--count-overlaps`: once per
ROI). `--mask`, `--by`, `--pool` and relative shares (`--exclude-labels`, `--within`):
skill `compare-annotations`, section 1.
Report fractions with coverage per condition; name labels that appear, vanish or change > ~2-fold with a share
≥ ~2%. `--top 10` lumps the rest into "other" (often half a K=48 bar): raise `--top`, keep labels with `-k`.
Prefer pixel layers across Samples: a `-cell` layer's coverage can differ between Samples and bias fractions.
`--top-factors 5 --with-genes` writes `<out>.summary.tsv`: per ROI the top labels as 'K:name=pct%' with the
classified and UNASSIGNED shares, for a one-line description of each ROI.

## 2b. How much of each Factor: abundance across Samples

```bash
cartoagent da samples <ds> -l <model> --group-by <field> --order <a>,<b> [--pair-by <donor>] -o <out>
cartoagent da samples <ds> -l <model> --group-by <field> --blocks 200 -o <out>.blocks   # 1 vs 1: within-section
cartoagent da samples <ds> -l <model> --replicates-by <donor> [--covariate K,K] -o <out>.rep
cartoagent da samples <ds> -l <model> --group-by <field> --descriptive -o <out>.shift   # fold changes only
cartoagent plot da <out>.da.tsv [--pairs] -o <out>                                      # strip plots + caption
```
- **One Sample is one observation.** The test shuffles Samples between groups (rank-sum permutation, BH over
  Factors), so molecules, hexagons or cells never count as replicates. Groups come from the Sample sheet
  (section 1b). Report n per group, `min_p_design` (the smallest p the design can give: 3 vs 3 cannot reach
  p < 0.05), `q` and `pattern`; `log2fc > 0` = higher in **B**, as everywhere.
- **1 vs 1 is refused** (exit 4): a pair of groups with one Sample each always gives p = 1. Offer the user the two
  honest alternatives and let them choose: `--blocks UM` (a test over spatial blocks of the same sections: "the
  difference is consistent across the tissue of these sections", never "it generalises") or `--descriptive`.
  Never pass a Sample twice or split one Sample to make replicates.
- A `test = within-section blocks` result means consistent across the tissue of these sections, not replicated.
- `--composition <tables>` takes the shares from `composition` tables (matched ROIs per Sample, coverage carried
  along) instead of the whole-Sample pixel pseudobulk: use it when whole Samples differ in the anatomy they hold.
- `replicate_pattern` (unit-consistent / section-specific / composition-driven / flat / mixed) says whether a
  Factor's variation follows the donor.
- `--descriptive` gives fold changes of the group medians with no test, for any design including 1 vs 1 (flagged
  = larger median share >= `--min-share` and fold >= `--min-fold`, 2% and 2-fold by default). Write "fold change,
  no test" next to every number from it. Two ROIs of one Sample are not two conditions: compare them with
  `composition` and the `.da.tidy.tsv` of `de region`. `--descriptive` covers groups of Samples only; for a
  descriptive shift between two ROIs, divide the `fraction` columns of the two `composition` tables, apply the
  same display cut by hand (larger share >= 2%, fold >= 2) and label each number "fold change, no test".

## 3. What changes within each factor: DE

| Question | Command | Direction |
|---|---|---|
| ROI A vs ROI B, one Sample | `de region -r A -r B` | `A_vs_B`: beta > 0 = higher in **B** |
| ROI X vs the whole Sample (reference includes X) | `de region -r X` (+ `--allow-remote-whole` on S3) | `sample_vs_X`: beta > 0 = higher in X |
| Sample vs Sample, shared model | `de samples --samples S1,S2` (+ `--allow-remote-whole`) | `S1_vs_S2`: beta > 0 = higher in **S2** |
| one region per Sample | `de samples --samples S1,S2 -r S1=a.geojson -r S2=b.geojson` | as above |
| several ROIs per Sample, replicates, custom contrasts | `de samples --contrast <C.tsv>` (rows `pmtiles region label <A_vs_B>`, -1 = A, +1 = B) | each column tidied like `-r` (`<out>.<column>.tidy.tsv`): beta > 0 = higher in the **+1** rows; `direction` names each group by its row labels (`l1+l2`) |
| quick chi-square, no unit variance | `markers --compare -r A -r B` / `markers -r X --rest` | `fold_change > 1` = higher in **A** (the opposite convention) |
| one cell type, two groups of Samples (segmented cells) | `sc mex` then `de cells --mex <dir> --groups 'A:s1,s2;B:s3,s4' -k <K>` | `log2fc_<B>_vs_<A>` > 0 = higher in **B**; `direction` names it |
| Sample vs Sample on hexagon units with the model's mixture | `de samples --samples S1,S2 --method pois` (or `nb`; + `--allow-remote-whole` on S3) | `S1_vs_S2`: beta > 0 = higher in **S2**; beta is HALF the S2 - S1 difference on the link scale |
| which genes differ between two regions, no labels | `de genes -r A -r B` or `de genes -r X --background sampled` | `A_vs_B`: log2fc > 0 = higher in **B**; `background_vs_X`: log2fc > 0 = higher in X |

```bash
cartoagent de region -d <ds> -s <sample> -m <model> -r <A>.geojson -r <B>.geojson -o <out>.AvB
cartoagent de samples -d <ds> -m <model> --samples <S1>,<S2> -r <S1>=<a>.geojson -r <S2>=<b>.geojson -o <out>.S1vS2
cartoagent plot de <out>.AvB.<A>_vs_<B>.tidy.tsv -d <ds> -l <model> -k <K,K> --style both -o <out>.AvB
```
- `plot de -d` takes the model from the DE table's provenance; pass `-l <model>` if it exits 3 asking for one.
- `de samples` takes **one ROI per Sample**; a multi-ROI file exits 4. Pool several ROIs per Sample with
  `--contrast`, the one supported route (copy the `<out>.contrast.tsv` a normal run writes and add rows, each with a unique label). The
  gene filter then defaults to 30 when the file has a `region` column; state the value in the report.
- Whole Samples from S3 stream 1–2 GB each and need `--allow-remote-whole`: ask first, prefer ROIs.
- `--method pois|nb` compares whole Samples only (no `-r`, no `--contrast`); it needs an LDA model (`-m`) whose
  Catalog matrix holds pseudo-counts. Hexagon units are built once per Sample at the model's pitch (`--hex-size`) and
  cached; on a Run directory the run's own hexagon units and model matrix are reused, but only when `--hex-size`
  equals the width the run built (the width is never taken from the run). Rows with a small `dist2bd` are unstable. `low_n` matters only when `--min-units-per-feature` is lowered
  (punkst already drops genes held by few units). Untestable rows (dist2bd = 0 and log10p = 0) are dropped after
  the FDR unless `--keep-untestable`.
- **On a local Run directory** (`access.mode` `local-run` or `local-fic`; skill `find-datasets`): `de region`,
  `de samples`, `de genes`, `markers` and `sc mex` take `--source auto|pmtiles|fic`. `auto` reads the run's
  FICTURE2 output (the decode `.bin` goes to punkst with `--anno`), which is faster and needs no
  `--allow-remote-whole`; `--source pmtiles` reproduces the public Catalog's numbers. One route serves every Sample
  and both sides of a comparison (`auto` falls back to `pmtiles` for all when one Sample lacks the files). A
  pixel-mode decode tests a few percent more molecules on the fic route (pixel edges the PMTiles lose), so its DE
  differs slightly from the public numbers: report the route with every table (its provenance records it).
- `de genes` reports two tests: `log10p_block` (quasi-Poisson over `--block-um` squares; the one to report) and
  `log10p_pooled` (every molecule independent; inflated for genes that cluster in space). Control probes are left
  out. With `--background sampled` the background is a seeded random sample of tissue squares outside the ROI
  (`<out>.background.boxes.tsv`); state `--bg-boxes`, `--bg-box-um` and `--seed` in the report.

**Two regions of one Sample: which of the three?**

| Command | Asks | Unit | Use it as |
|---|---|---|---|
| `de region -r A -r B` | does gene g differ between A and B **within factor K**? | 20 µm grid units per factor (robust SE) | the result to report: composition is held apart by the factors |
| `de genes -r A -r B` | does gene g differ between A and B, **all molecules together**? | `--block-um` squares (quasi-Poisson) | label-free evidence, or when no factor model fits the question; a hit can be pure composition (a cell type more common in B) |
| `markers --compare -r A -r B` | which genes are enriched in A vs B within each label, by pseudobulk chi-square? | none (every molecule independent) | a fast screen to choose genes and factors; never the reported test (p-values inflated) |

Run `de region` for the claim and `de genes` next to it when the user asks "which genes", then say which hits are
within-factor (both agree) and which are composition (only `de genes`). The direction conventions differ: `de`
commands put the higher side in B (`beta`, `log2fc` > 0), `markers --compare` in A (`fold_change` > 1). Always
quote the `direction` column. Every punkst test and its defaults: [cartoagent/punkst-de.md](cartoagent/punkst-de.md).

## 3b. One segmented cell type between groups of Samples (`sc mex`, then `de cells`)

```bash
# whole Samples: several Samples in one run (--allow-remote-whole when the molecules are on S3)
cartoagent sc mex <ds> --samples <s1>,<s2>,<s3>,<s4> --whole [--allow-remote-whole] -o <out>.mex
# or ROIs: -r takes the ROIs of ONE Sample, so run once per Sample into the same folder
cartoagent sc mex <ds> --samples <s1> -r <roi of s1>.geojson -o <out>.mex     # repeat for <s2>, <s3>, <s4>
cartoagent de cells -d <ds> --mex <out>.mex --groups 'A:<s1>,<s2>;B:<s3>,<s4>' -k <K> -o <out>.cells
```
- On a Run directory, `sc mex --whole` on real cells takes the per-cell table FICTURE2 made by default (spatula
  `sptsv2mex`; `--source auto`). That table keeps only the genes and cells that passed the run's count filter, so
  it has fewer cells than the molecule route, with identical counts for each kept cell. The command prints the
  filter it found in the run's Makefiles (or "filter unknown") and the cells and genes kept against every cell
  with molecules (`per_cell_table_filter` in the result). Tell the user which filter the numbers rest on, and
  pass `--source pmtiles` when every cell is needed; the `route` column of `summary.tsv` shows which route ran.
- `sc mex` first: it sums each Sample's molecules per segmented cell (or per square pseudo-cell on a platform
  without cell ids) into a 10x MEX folder per Sample (`<out>.mex/<sample>/`) and checks the sum against the
  molecule counts. `-r` with more than one Sample exits 4: ROIs belong to one Sample. Read `label_counts.tsv` to
  pick the labels and see the cells per Sample. The root `<out>.mex/label_counts.tsv` and `summary.tsv` are
  rewritten by each run and hold only that run's Samples, so after one run per Sample read each
  `<out>.mex/<sample>/label_counts.tsv` (or use `--whole` once). A MEX built below the archive's maximum zoom
  (`--zoom`) holds a subsample and is refused by `de cells` (exit 4): build it at full resolution.
- Groups: `--groups 'A:..;B:..'` or `--groups-tsv` (the Sample sheet's field, with `--compare A,B` when it has
  more than two groups). `log2fc > 0` = higher in **B**.
- `--methods wilcox` treats every cell as an independent observation, so its p-values are inflated (cells of one
  Sample are not replicates). Claims across groups of Samples rest on the pseudobulk methods (unit = Sample; they
  need an `Rscript` with edgeR / limma and >= 2 Samples per group; `few_samples` flags < 3). Without R, report
  wilcox as cell-level evidence only, and say so.
- Labels must mean the same cell type in every Sample. A cell model fitted per Sample warns that label K differs
  between Samples: match labels first (skill `compare-models`) or use a jointly fitted model.
- `spec_<g>` / `low_spec_<g>` flag genes much higher in another cell type (spillover or segmentation
  contamination); they flag, never filter. The eligibility filter (`--min-pct`, `--min-count`,
  `--min-cells-per-sample`) is shared by every method; its sensitivity columns (`pass_pct*`, `pass_count*`) show
  how much a hit depends on it.

## 3c. How much of a gene's change the composition explains (`explained`)

One command and one method, for two regions or for two groups of Samples. It predicts each gene from the label shares
alone, with one gene profile per label, and gives the log2 change left.
```bash
# regions in several Samples: one table per Sample and region, then the comparison
cartoagent pseudobulk -d <ds> --samples <S1>,<S2>,<S3> -r <S1>=<rois 1>.geojson -r <S2>=<rois 2>.geojson -r <S3>=<rois 3>.geojson -l <model> --hard -o <out>
cartoagent explained --layer '<layer>=<out>.{sample}.{region}.pseudobulk.tsv' --samples <S1>,<S2>,<S3> --contrast <A>,<B> --min-molecules <N> -o <out>
# groups of Samples (whole Samples): the groups come from the Sample sheet
cartoagent pseudobulk -d <ds> --samples all -l <model> --hard -o <out>
cartoagent explained --layer '<layer>=<out>.{sample}.pseudobulk.tsv' -d <ds> --group-by <field> --contrast <a>,<b> --min-molecules <N> -o <out>
# observed against predicted, one dot per gene; one dot per Sample
cartoagent plot table scatter <out>.explained.genes.tsv --x log2fc --y log2fc_predicted --size molecules --label gene --max-labels 6 --where layer=<layer> --where contrast=<A>_vs_<B> --diagonal -o <out>
cartoagent plot table points <out>.explained.tsv --label layer --value explained --where contrast=<A>_vs_<B> --where sample=<S1>,<S2>,<S3> --show-n -o <out>
```
- `{sample}` and `{region}` are filled in by the command: quote the path. The regions must have the same names in
  every Sample. Give several `--layer` (cell types, programs) to compare how much each explains. `-d` reads the
  groups from the Alias in `runbook.yaml`; `--sample-sheet FILE` reads them from a table. Every Sample of the two
  groups needs its count table: for some of the Samples only, give a sheet that lists those.
- **Quote the log2 change left first**, then `explained` = 1 - left² / change², which is squared like R²: half of a
  change left reads 75 %.
- **The label profiles come from the other Samples** in the two groups compared. With one Sample, tables that are already
  pooled, or `--profiles own`, they come from all tables of these two groups: then read `explained` beside
  `explained_random`. A further `--contrast` does not change the profiles of another.
- When amounts and rates change together the change left is too small; with few Samples per group it is a little too
  large. **No test is made**: which genes differ within a factor is `de region` / `de samples`.
- `--totals` (the table of `cartoagent genes count`) counts the molecules without a label as one more label;
  `--genes` also writes which labels carry the predicted change. `--min-molecules` has no default: ask.
- In the figure per Sample name the Samples in `--where sample=`: the table also has a row `all`.

## 4. Read the results (details in the reference)

- **Direction:** use the `direction` column; it names the higher side.
- **Claims:** `fdr < 0.05` and `low_n == False` (≥ `--min-units` grid units on both sides). Check `.nobs.tsv` first.
- **`absent_in`** names a side where the gene has < 1 count in the factor: beta is a pseudocount bound shared by
  every such gene, not an estimate. Report as "present only in X", not as a fold change.
- **Abundance** (`.da.tidy.tsv`): `fc` = B share / A share. Report next to the composition. Sample-level
  abundance: `<out>.da.tsv` from `da samples` (`log2fc > 0` = higher in B).
- **Spillover:** `beta_deconv` (when present) shrinking or flipping sign = likely a neighbouring factor's genes.
- **Direction balance:** if > ~80% of hits go one way, suspect a sample-level offset (depth, normalisation,
  composition) before biology.

## 5. Gene sets in a DE or markers table

```bash
cartoagent genesets ora <table>.tsv --score-col beta --top 50 --sets <file>.gmt -o <out>.ora
```
Hypergeometric test with BH per direction; the background is the table's genes (the panel, for a targeted panel).
Gene sets come from files the user supplies (MSigDB downloads carry a licence note). GSEA is not included.

## 6. Gene trends with the distance to a structure

`cartoagent profile distance` finds structures (islets, glomeruli, follicles) from marker genes or Factors, measures
each unit's distance to the nearest one and tests each gene for a log-linear trend (beta < 0 = lower farther away);
`profile meta` combines Samples or donors. Its mask thresholds have no default (the first run exits 4 naming each).
Commands, what to read first and the calibrated estimates: [cartoagent/gradients.md](cartoagent/gradients.md).
Positions along a continuous structure: skill `gradient-profiles` (zones from `profile axis --write-zones` are
ordinary ROIs for `de region`).

## What NOT to conclude

- One Sample per condition: no population-level or disease-level claim; say "in this Sample".
- A region contrast within one Sample is not a condition effect.
- Composition tables are descriptive. An abundance claim across Samples needs `da samples` with replicates (a
  `--blocks` result is within-section; a `--descriptive` result has no test).
- A within-factor hit can be a neighbour's marker that differs between Samples; a gene up in nearly every factor
  is a section-wide shift, not a cell-type effect.
- Never tune thresholds until a result appears; report the numbers and `nobs`.

## Ask the user when

The reference is unclear; the Samples come from different Models or Datasets; there is one Sample per condition
and the user wants a population claim; a whole-Sample S3 run is needed; a result contradicts expectation.
