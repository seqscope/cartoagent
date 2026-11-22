---
name: compare-annotations
description: >
  Compare annotation layers of one Sample in the same regions with cartoagent: pixel-level programs,
  segmented-cell clusters and external labels, with matched colours, composition, crosstabs, marker shares, label
  groups and Sankey flows. Use for "segmentation vs pixel factors", "compare cell types with programs", "what
  does segmentation miss", "marker shares", "Sankey", "label groups", "match colours between layers".
---

# Compare annotation layers

**Scope in full.** Compare annotation layers of one Sample in the same regions with cartoagent: pixel-level
programs vs segmented-cell clusters vs the same cluster profiles decoded per pixel vs external labels. Covers one
colour table for all layers (`colors match`), aligned maps, composition with coverage, crosstabs (heatmap or the
manuscript dot style) and a resolution summary, marker shares of Gene sets (`composition --gene-sets`, `plot
marker-shares`), the marker ceiling of one-label-per-cell annotations (`marker-ceiling`), what segmentation misses
(`--seg-metrics`), label groups (`groups draft|show`) with member ids in labels, Sankey flows (`sankey`, merged or
coloured by group), and how to keep the comparison fair. Use for "segmentation vs pixel factors", "compare cell
types with programs", "what does segmentation miss here", "which programs split cluster X", "marker shares",
"ceiling", "Sankey", "label groups", "method comparison", "match colours between layers".

This skill compares layers **within one Sample** (`cartoagent info` lists them). Programs of other Models, Samples or
Datasets: skill `compare-models`. Regions: skill `define-regions`. Fairness checks and reading details:
[reference/fair-comparison.md](reference/fair-comparison.md).

`<out>` = `<runbook>/common/<NN>-<what>/cache/<topic>/<prefix>` while exploring, written out literally (no shell
variables); a notebook's `results/` once something reads the file, and `<runbook>/results/<topic>/<prefix>` in a
Runbook of the earlier layout (one with `run.sh`). The rule: skill `cartoagent`, *Where outputs go*.

## Choose the layers (ask if unclear)

- **Segmentation "cell types":** `<cm>-cell` (each molecule takes its cell's cluster).
- **Same profiles without segmentation:** `<cm>` (cluster profiles decoded per pixel; not every Catalog has it).
  `<cm>` vs `<cm>-cell` isolates segmentation: the profiles are identical, so every disagreement is segmentation.
- **Programs:** `<model>` (`lda`). **External / projected labels:** `external` models.
- Don't drop a method because it looks bad. Ask which layers belong in the comparison.

## 0. One colour table, matched on the whole Sample

```bash
cartoagent crosstab -d <ds> -s <sample> -m <model> --a <cm>-cell --b <model> --no-pvalue -o <out>.colors/whole
cartoagent colors match <out>.colors/whole.crosstab.tsv --reverse -d <ds> -s <sample> -o <out>.colors/cell_by_model
```
Pass `--colors <cm>-cell:<out>.colors/cell_by_model.colors.tsv` to every `draw`, `plot` and `sankey` below. Check
`how` (matched / shade / new). **Never match colours on an ROI crosstab:** inside an ROI a misassigned cluster is
mostly the program it was misassigned to, so it would take that colour and hide the finding.

## 1. Maps, composition, crosstab

```bash
cartoagent draw factors -d <ds> -s <sample> -m <model> -r <roi>.geojson --pad 30 --outline --top-only -l <model>,<cm>-cell --colors <cm>-cell:<colors.tsv> -o <out>
cartoagent composition -d <ds> -s <sample> -m <model> -r <rois>.geojson -l <model>,<cm>,<cm>-cell -o <out>
cartoagent plot composition <out>.composition.tsv -d <ds> --missing --label-mode name --segment-labels none -k <model>:<K,K> -o <out>.comp
cartoagent crosstab -d <ds> -s <sample> -m <model> -r <rois>.geojson --a <cm>-cell --b <model> -o <out>.xt
cartoagent plot crosstab <out>.xt.crosstab.tsv -d <ds> --value frac_of_a --min-share 0.01 --row-share --colors <cm>-cell:<colors.tsv> -o <out>.xt
```
- Same `-r` and `--pad` = one pixel-aligned frame for every layer (skill `spatial-maps`). Add raw gene maps of
  each claimed compartment (`draw genes`): the evidence no method controls.
- **Quote the coverage of every layer.** `-cell` layers miss molecules outside cells; `--missing` shows them.
- Crosstab rows = A labels, columns = B labels. **Programs splitting a cluster:** a row whose `frac_of_a` spreads
  over several columns. **Clusters sharing a program:** a column fed by several rows (`--value frac_of_b`).
  **Misassignment:** a cluster whose mass in the ROI is mostly another type's program; confirm with that
  cluster's own genes in the ROI: `markers -r <roi> -l <cm>-cell -k <K>` or `pseudobulk -l <cm>-cell --hard`.
- **Resolution summary** (arithmetic on the tables, no test): `<checkout>/.venv/bin/python
  <checkout>/skills/compare-annotations/scripts/resolution_summary.py --composition <out>.composition.tsv --crosstab
  <out>.xt.crosstab.tsv -o <out>.resolution` writes, per ROI and layer, coverage, labels >= 5% / >= 1%, the
  effective number of labels and the top 3 (`.summary.tsv`), how each A label splits over B labels
  (`.splits.tsv`) and which A labels share each B label (`.shared.tsv`); `--min-a`, `--min-split`, `--min-b` and
  `--min-share` are display cuts (5%, 5%, 5%, 10%), not tests. See the fairness reference.
- `log2oe` = enrichment over independence; a big `frac_of_a` with `log2oe` ≈ 0 is just an abundant label.
  `log10p` is punkst prob-dot, two-sided; lead with effect sizes. Only molecules labelled in both count
  (`both_coverage`).
- `--cols K,K` / `--rows K,K` fix the order so every crosstab of a figure has the same columns.
- `plot crosstab --style dot` is the manuscript crosstab style: dot area = share of the row label (radius ~
  sqrt), colour = log2oe clipped at ±4, rows by mass with their share, columns beside their best row partner;
  `--bars top[,right]` adds stacked share bars, `--others` lumps the labels not shown into 'All other <layer>
  labels' (summed mass), `--coverage` prints 'Labelled in both'. `--name-genes 2` cuts gene lists in names to two
  genes.
- `plot dotplot` is the manuscript marker dot plot across layers: one block of rows per layer, gene themes on
  top, never scaled across methods; `--groups FILE` colours each label chip with its label group (colours shared
  across methods) and lets `--rows` name a group to sum its labels into one row ('10, 37 Macrophage').
- **Multi-sample dataset with jointly fitted layers:** `crosstab <ds> --samples all --pool-samples <name> --a
  <joint model> --b <joint model> -o <out>` gives one crosstab of all Samples (joints summed, log10p from punkst
  on the concatenated molecules); it exits 3 when a layer is fitted per Sample: run crosstab per Sample instead.

## 1b. Where do the markers go? Marker shares, the ceiling, what segmentation misses

```bash
cartoagent composition -d <ds> -s <sample> -m <model> -r <rois>.geojson --layers <model>,<cm>,<cm>-cell --gene-sets <sets>.tsv -o <out>.ms
cartoagent plot marker-shares <out>.ms.marker-shares.tsv [--groups <g>.tsv] [--highlight <roi>] -o <out>.ms
cartoagent marker-ceiling <ds> -s <sample> -m <model> -r <rois>.geojson --gene-sets <sets>.tsv --layer <model> -o <out>.ceil
cartoagent plot ceiling <out>.ceil.ceiling.tsv -o <out>.ceil
cartoagent composition -d <ds> -s <sample> -m <model> -r <rois>.geojson --layers <model>,<cm>-cell --seg-metrics -o <out>.seg
```
- **Marker shares:** for each Gene set, how its marker molecules spread over each layer's labels, and the share
  in the set's matching labels. The matching labels are the user's decision, recorded in the gene-sets file's
  `match` column (`LAYER:K,K`, or a group name with `--groups`); ask, never pick silently. Report the share with its
  coverage, and the share of the labelled molecules when a layer leaves some unlabelled.
- **Marker ceiling:** the most marker molecules any one-label-per-cell (or per-bin) annotation can put in the
  matching class; `kind = actual` rows give the layer's own share beside it. A pixel-level layer above the cell
  ceiling shows what one label per cell cannot reach. Quote `outside_share` with it.
- **What segmentation misses:** `<out>.seg.seg_metrics.tsv`: the share of molecules in no cell, cells per mm²,
  and per top pixel Factor the share outside cells; NA for square-bin models.
- File format, weighting, units and reading: [reference/marker-shares.md](reference/marker-shares.md).

## 2. Label groups and Sankeys (different label sets)

```bash
cartoagent groups draft -d <ds> -s <sample> -m <model> -l <cm>-cell,<model> --rule '<cm>-cell:<Group>=^<K>:' --rule '<model>:<Group>=^<K>:' --fallback All_Other --color <Group>=#hex -o <out>.groups.tsv
cartoagent groups show -d <ds> -s <sample> -m <model> -l <cm>-cell,<model> <out>.groups.tsv
cartoagent composition ... -l <cm>-cell,<model> --groups <out>.groups.tsv -o <out>.grp
cartoagent crosstab ... --a <cm>-cell --b <model> --groups <out>.groups.tsv -o <out>.grp
cartoagent sankey -d <ds> -s <sample> -m <model> -r <roi>.geojson -l <cm>-cell,<model> --groups <out>.groups.tsv --titles 'Segmented cells,Pixel programs' -o <out>
cartoagent sankey ... --groups <out>.groups.tsv --group-mode color --group-headers --label-mode K:name -o <out>.bylabel
cartoagent plot crosstab <out>.grp.crosstab.tsv --style dot --label-mode members:name --bars top --coverage -o <out>.grp.dot
```
- **Map by K, not by name regex:** AI-generated names are wrong often enough that a name rule puts labels in the wrong
  group (a program with a structure's canonical genes named after another cell type; a stromal cluster whose
  abbreviation matches a different compartment). Read each label's
  genes (skill `characterize-programs`), hand-edit the drafted TSV by K, re-check with `groups show`.
- A label holding two biologies gets its own group; never force it into one to match an expectation.
- Sankeys are descriptive, posterior-weighted (count × P), share one mass scale; a less-covered layer gets a
  bigger "Unlabeled" node. Several ROIs give one figure each; `--pool NAME` merges them.
- `--group-mode color` keeps one node per label, coloured by its group and ordered by group then mass; its flows
  summed by group equal the merged Sankey (the run checks this: `group_flow_check` in the provenance).
  `--group-headers` adds a bracket with the group name beside each group's nodes.
- **Label modes with member ids** (`--label-mode` of `sankey`, `plot crosstab`, `plot composition`, `plot
  marker-shares`, `plot ceiling`, `plot dotplot`): `K`, `name`, `K:name`, and for label groups `members:name`
  ('10, 37 Macrophage', the K each group holds first) or `name (members)` ('Macrophage (10, 37)'). Background
  groups show the name alone; `--max-members N` shows N member K then '+n'; `--name-genes N` cuts gene lists in
  names to N genes. Use a members mode whenever a group stands in for labels, so the reader can find each K in the
  maps; use one mode across every panel of a figure.

## Ask the user when

- Which layers and methods are in the comparison; whether to show `<cm>` next to `<cm>-cell`.
- How the comparison regions are chosen, and by whose labels (see the fairness reference).
- Every grouping choice (approve the groups TSV) and the colour scheme after `colors match`.

## Pitfalls

- Missing is not "Other": a catch-all label is a class; unlabelled molecules are missing.
- Composition denominators differ by coverage; say so whenever `-cell` or external layers sit next to pixel layers.
- One ROI is an anecdote: run composition and crosstab over all comparable ROIs and give ranges.
- Legends show AI-generated names: write "AI-generated name (DRAFT)" in captions.
