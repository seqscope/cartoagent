# Marker shares, the marker ceiling and what segmentation misses

Three descriptive measures that compare annotation layers on the same molecules. None is a test; each reads counts
from the Catalog's molecules and reports shares.

## The gene-sets file

One file feeds `composition --gene-sets`, `plot marker-shares` and `marker-ceiling`, so every table and figure
reads the same decision. Keep it, and any other input file written by hand (a marker list for `--genes-tsv`, a
groups table), in the Runbook's `inputs/` folder (`<runbook>/inputs/<sets>.tsv`), not loose beside
`runbook.yaml`; a notebook that reads it lists it in `needs` (`../../inputs/<sets>.tsv`).

```text
set	gene	match	class
<Set A>	<G1>,<G2>,<G3>	<model>:<K>;<cm>:<K>	<class 1>
<Set B>	<G4>	<model>:<K>,<K>;<cm>:<K>	<class 2>
```
- `set`: a named Gene set; `gene`: one gene or a comma list per row (rows of one set are pooled).
- `match`: the set's **matching labels**, the labels that should hold its markers, as items `LAYER:K,K` or
  `LAYER:NAME`, or `NAME` / `GROUP` for every layer (with `--groups`), separated by `;`. An item for a model also
  covers its `-cell` layer. Which label matches is the **user's decision**: show the candidates (genes, crosstab,
  `characterize-programs`) and ask, before you read any share; record the answer in the file and in the note above
  the step that reads it. Never pick it silently. Give every model the same number of matching labels per set, or
  say why not.
- `class` (optional): sets that match the same labels form one marker class; this column overrides that.
- Markers must be specific at the panel's resolution: a gene expressed by two compartments puts a share ceiling on
  both. Check each marker on a map (`draw genes`) before trusting a share.

## Marker shares (`composition --gene-sets`, `plot marker-shares`)

```bash
cartoagent composition -d <ds> [-s <sample>] -m <model> -r <rois>.geojson --layers <model>,<cm>,<cm>-cell --gene-sets <sets>.tsv [--per roi|gene] -o <out>
cartoagent plot marker-shares <out>.marker-shares.tsv [--groups <g>.tsv] [--highlight <roi>] [--label-mode members:name] -o <out>
```
- For each set and layer: where the set's marker molecules go (one 100% bar per set x layer, pooled over ROIs and
  genes), the unlabelled share as a hatched "No call" segment, dots per ROI (`--per roi`, default) or per marker gene
  (`--per gene`), and the pooled share in the matching labels at the right.
- Default weighting is hard (the top label K1, weight = count); `--soft` weights each molecule by its posterior over
  K1..K3, and No call then also holds the probability beyond K3. Say which.
- Report the share in the matching labels **with the coverage**. When a layer leaves molecules unlabelled (a `-cell`
  layer outside cells), also give the share of the labelled molecules: both numbers are in the table, and the
  figure prints both when they differ.
- A low share in the matching label can mean the layer splits the class over several labels: read the bar, not only
  the right column, and consider a label group.

## The marker ceiling (`marker-ceiling`, `plot ceiling`)

```bash
cartoagent marker-ceiling <ds> [-s <sample>] -r <rois>.geojson --gene-sets <sets>.tsv --layer <model> [--bins 2,4,8] [--groups <g>.tsv] -o <out>
cartoagent plot ceiling <out>.ceiling.tsv -o <out>
```
- Each unit (a segmented cell, or a square bin of each `--bins` side) takes the marker class that holds most of its
  marker molecules; the ceiling of a class is the share of its marker molecules that then lie in units of that
  class. No one-label-per-unit annotation of the same units, at any resolution, can put more marker molecules in
  the matching class.
- `kind = oracle` rows are the ceiling; `kind = actual` is the `--layer`'s own share (its top label K1 per molecule,
  matched when K1 is a matching label). A pixel-level layer above the cell ceiling shows what one label per cell
  cannot reach; a pixel layer below it leaves room that a per-cell annotation could take.
- `outside_share`: marker molecules in no unit (outside cells, or unlabelled for the Layer). Quote it beside the
  ceiling: a ceiling over the molecules inside cells says nothing about those outside.
- Units: cells from the molecules' cell ids. A platform without cell ids (Visium HD) has cells only through a
  point-in-polygon join on a Cell model's boundaries; square bins always work (`--no-cells` for bins only).

## What segmentation misses (`composition --seg-metrics`)

```bash
cartoagent composition -d <ds> [-s <sample>] -m <model> -r <rois>.geojson --layers <model>,<cm>-cell --seg-metrics -o <out>
```
`<out>.seg_metrics.tsv` is long (`roi cell_layer metric layer K name value count area_um2 note`; `count` is the
denominator), with the metrics `unsegmented_share` (count in no cell / total), `cells` (cell ids touching the
ROI), `cells_per_mm2` and `unsegmented_share_by_factor` (per label K of each decode layer in `--layers`: the
share of the molecules whose top pixel Factor is K that lie in no cell). A Factor with a high share outside cells
is what a cell-based analysis cannot see: an extracellular, a thin or a poorly segmented compartment. Square-bin
models read NA (they tile the tissue; `note` says so); without cell ids (Visium HD) `cells` is NA and a molecule
is in a cell when the cell layer labels it.

## Reporting

- Name the gene-sets file and the user's matching decision in the caption ("matching labels chosen by the user,
  <date>").
- Give the share, its coverage, the share of labelled molecules and, for the ceiling, `outside_share`; never a
  share alone.
- Every number comes from the TSV the command wrote; the figures re-read the same tables.
