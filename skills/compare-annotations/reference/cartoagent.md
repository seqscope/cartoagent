# Compare annotation layers: the cartoagent commands

**First check that the command runs:** `cartoagent --version`. If it does not, stop and tell the user (skill
`cartoagent` has the environment check). Do not switch to the scripts of `lite.md` by yourself: inside a Runbook they
would leave results with no Record. Use them only when the user asks for that.

`cartoagent crosstab` and `composition` add up the molecule table with the same code as the lite scripts
(`crosstab.py`, `composition.py`), and the join of each cell's cluster to its molecules is the same code too: for the
same regions, layers and weights the columns `roi` to `both_coverage` of the crosstab hold the same numbers, and
cartoagent adds `sample` and `dataset`. Differences: lite's table also has rows for the molecules in no cell and in a
cell without a cluster (here that is `composition --seg-metrics`); lite can fill the clusters of cells that punkst
returned without one (cartoagent does not: watch the log line "... in cells without a label"); and cartoagent alone
has `--pool`, whole Samples, Multi-sample pooling, the dot style and the ceiling. punkst's test of each pair
(`log10p`, and since 2026-12-02 the log2 fold change `log2fc`, log2 of observed over expected; named `log2or`
until 2026-12-03) is in both: for two decode layers inside ROIs on the
pmtiles Route punkst joins the layers itself (`tile-op --prob-dot --prob-dot-paired`, punkst v0.1.6, one call per ROI,
no molecule table; `params.method` says so), as lite does; with a `-cell` layer, `--hard`, `--groups`, `--pool` or a
whole Sample cartoagent sums the molecule table and runs the same punkst test on it, which lite does not.
`plot crosstab` chooses the rows and columns it shows (`--min-share`, `--top-rows`, `--rows`) with lite's rule and
draws them itself. Label groups are lite's code too: the groups table, its rules, the remapping and the group
columns of `composition --groups` and `crosstab --groups` (lite: `groups.py` and `--groups`; `groups draft`, `draw
--groups` and the grouping of finished tables by `plot` are cartoagent's). So are marker shares (`composition
--gene-sets` gives the numbers of lite's `marker_shares.py`; `plot marker-shares` draws them its own way) and the
drawing of the Sankey (`sankey` reads the molecules itself, shares each molecule's probabilities so that they add up
to 1 and has `Unlabeled` nodes; lite's `sankey.py` draws a crosstab table). In `SKILL.md`, "the crosstab" is
`crosstab` and `plot crosstab`, "molecules in no cell" is `composition --seg-metrics`, "composition" is `composition`
and `plot composition`, "label groups" is `groups draft|show` and `--groups` (section 2), "marker shares" is
`composition --gene-sets` and `plot marker-shares` (section 1b), and "Sankey flows" is `sankey` (section 2).

**Scope in full.** Compare annotation layers of one Sample in the same regions with cartoagent: pixel-level
programs vs segmented-cell clusters vs the same cluster profiles decoded per pixel vs external labels. Covers one
colour table for all layers (`colors match`), aligned maps, composition with coverage, crosstabs (heatmap or the
manuscript dot style) and a resolution summary, marker genes by label as a dot plot (skill `marker-dotplot`;
section 1c), marker shares of Gene sets (`composition --gene-sets`, `plot marker-shares`), the
marker ceiling of one-label-per-cell annotations (`marker-ceiling`), what segmentation misses (`--seg-metrics`),
label groups (`groups draft|show`) with member ids in labels, Sankey flows (`sankey`, merged or coloured by
group), and how to keep the comparison fair. Use for "segmentation vs pixel factors", "compare cell types with
programs", "what does segmentation miss here", "which programs split cluster X", "crosstab", "marker shares", "ceiling", "Sankey", "label groups", "method comparison", "match colours
between layers".

This skill compares layers **within one Sample** (`cartoagent info` lists them), also when the user calls them
"models" or "projections": three models of one Sample compared in regions, with dot plots, crosstabs and flows,
is this skill. **Every figure and table here is made with its command** (`cartoagent agents figures` lists
them): never draw a dot plot, crosstab, Sankey, composition chart or map with your own plotting code, and when a
command cannot do what is asked, say so to the user. Programs of other Models, Samples or
Datasets: skill `compare-models`. Regions: skill `define-regions`. Fairness checks and reading details:
[cartoagent/fair-comparison.md](cartoagent/fair-comparison.md).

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
cartoagent crosstab -d <ds> -s <sample> -m <model> -a <cm>-cell -b <model> --no-pvalue -o <out>.colors/whole
cartoagent colors match <out>.colors/whole.crosstab.tsv --reverse -d <ds> -s <sample> -o <out>.colors/cell_by_model
```
Pass `--colors <cm>-cell:<out>.colors/cell_by_model.colors.tsv` to every `draw`, `plot` and `sankey` below. Check
`how` (matched / shade / new). **Never match colours on an ROI crosstab:** inside an ROI a misassigned cluster is
mostly the program it was misassigned to, so it would take that colour and hide the finding.

## 1. Maps, composition, crosstab

```bash
cartoagent draw factors -d <ds> -s <sample> -m <model> -r <roi>.geojson --pad 30 --outline --top-only -l <model>,<cm>-cell --colors <cm>-cell:<colors.tsv> -o <out>
cartoagent composition -d <ds> -s <sample> -m <model> -r <rois>.geojson -l <model>,<cm>,<cm>-cell --draft-names -o <out>
cartoagent plot composition <out>.composition.tsv -d <ds> --missing --label-mode name --segment-labels none -k <model>:<K,K> -o <out>.comp
cartoagent crosstab -d <ds> -s <sample> -m <model> -r <rois>.geojson -a <cm>-cell -b <model> --draft-names -o <out>.xt
cartoagent crosstab -d <ds> -s <sample> -m <model> -r <rois>.geojson -a <cm>-cell -b <model> --hard --pool <region> --draft-names -o <out>.xt.<region>
cartoagent plot crosstab <out>.xt.crosstab.tsv -d <ds> --value frac_of_a --min-share 0.01 --row-share --titles '<Name A>,<Name B>' --colors <cm>-cell:<colors.tsv> -o <out>.xt
```

The crosstab in a notebook cell (the one-letter keywords `a` and `b` become `-a` and `-b`):
```python
nb.step("crosstab", dataset=D, roi=ROI, a="<cm>-cell", b="<model>", hard=True, pool="<region>", draft_names=True,
        out="results/xt/<region>")
nb.step("plot crosstab", "results/xt/<region>.crosstab.tsv", dataset=D, style="dot", bars="top", coverage=True,
        titles="<Name A>,<Name B>", draft_names=True, out="results/xt/<region>")
```
- **Draft names go on the table commands too.** When the Runbook has DRAFT names, put `--draft-names` on
  `composition`, `crosstab` and `markers`, not only on the plots: without it the tables hold the names stored in
  the Catalog and do not match the figures (the command warns: "the Runbook has draft names for ..., but this
  table is written with the names stored in the Catalog").
- **Several ROIs as one region:** `crosstab --pool <region>` puts the molecules of all the ROIs into one table
  (a molecule in several ROIs counts once); never sum per-ROI tables in a script of your own.
  `composition --pool <region>` and `pseudobulk --pool` do the same, and `--samples ... --pool-samples <name>` does it
  for the ROIs of each Sample. When ROIs overlap, the command says how many molecules (or what area) lie in more than
  one and how they were counted: pass that on. `--count-overlaps` counts such a molecule once per ROI, so that the
  counts are the sum over the ROIs; use it only when that sum is wanted.
- **Only some molecules, or parts of a region:** `--mask LAYER:K,K` (keep), `--mask-not LAYER:K,K` (leave out) and
  `--by COLUMN[:CUT,CUT]` (split) work on `composition`, `crosstab` and `pseudobulk`: the programs inside the cells of
  one cluster, the molecules in and outside cells (`--by in_cell`), one block per gene (`--genes <G,G> --by gene`), or
  a measured column of a Run directory cut at given values. A mask goes by the top label, also when the table is
  weighted by probabilities; totals, shares and coverage are then over the kept molecules. The parts of `--by` add up
  to the region. Molecules inside a hole of an ROI are left out (with `--bbox` holes are not kept).
- **Shares after leaving labels out:** `composition --exclude-labels LAYER:K,K`, or `--within LAYER:K,K` for the
  shares among a few labels, adds `fraction_rel` beside `fraction`; `plot composition --relative` draws it and says
  what it is a share of. Report both, and say which one a claim rests on.
- **Several Samples in one table:** `--samples <S1>,<S2>` or `all` on `composition`, `crosstab` and `pseudobulk`
  (`pseudobulk` writes one table per Sample); `--sample-fields <field>` adds columns of the Sample sheet, and
  `--pool-samples <name>` adds the Samples up into one.
- **One bar per label of layer A:** `plot composition <out>.xt.crosstab.tsv` draws a crosstab as stacked bars.
- **Agreement numbers:** each ROI of `summary` in the crosstab's JSON result carries `nmi` and `ari` (the log
  line reads "agreement NMI ... ARI ..."); take them from there, with `--hard` (without it ARI is an
  approximation, and you say so). Do not write a script for them.
- **`plot crosstab --titles '<Name A>,<Name B>'`** gives the two layers plain names (rows, then columns) on the
  axes and in the title; long label names are wrapped by the command.
- Same `-r` and `--pad` = one pixel-aligned frame for every layer (skill `spatial-maps`). Add raw gene maps of
  each claimed compartment (`draw genes`): the evidence no method controls.
- **Quote the coverage of every layer.** `-cell` layers miss molecules outside cells; `--missing` shows them.
- Crosstab rows = A labels, columns = B labels. **Programs splitting a cluster:** a row whose `frac_of_a` spreads
  over several columns. **Clusters sharing a program:** a column fed by several rows (`--value frac_of_b`).
  **Misassignment:** a cluster whose mass in the ROI is mostly another type's program; confirm with that
  cluster's own genes in the ROI: `markers -r <roi> -l <cm>-cell -k <K>` or `pseudobulk -l <cm>-cell --hard`.
- **Resolution summary** (arithmetic on the tables, no test): `<checkout>/.venv/bin/python
  <checkout>/skills/compare-annotations/reference/cartoagent/resolution_summary.py --composition <out>.composition.tsv --crosstab
  <out>.xt.crosstab.tsv -o <out>.resolution` writes, per ROI and layer, coverage, labels >= 5% / >= 1%, the
  effective number of labels and the top 3 (`.summary.tsv`), how each A label splits over B labels
  (`.splits.tsv`) and which A labels share each B label (`.shared.tsv`); `--min-a`, `--min-split`, `--min-b` and
  `--min-share` are display cuts (5%, 5%, 5%, 10%), not tests. See the fairness reference.
- `log2oe` = enrichment over independence; a big `frac_of_a` with `log2oe` ≈ 0 is just an abundant label.
  `log10p` is punkst prob-dot, two-sided, and `log2fc` its log2 fold change (log2 of observed over expected, close
  to `log2oe`); lead with effect sizes. Only molecules labelled in both count
  (`both_coverage`).
- `--cols K,K` / `--rows K,K` fix the order so every crosstab of a figure has the same columns. A list that a
  step wrote is read from its file: `--cols @<lists>.tsv:<name>` (a line `<name><TAB>K,K`), `@FILE:COLUMN` (a
  column of a table) or `@FILE` (one K per line); the Record keeps the file.
- `plot crosstab --style dot` is the manuscript crosstab style: dot area = share of the row label (radius ~
  sqrt), colour = log2oe clipped at ±4, rows by mass with their share, columns beside their best row partner;
  `--bars top[,right]` adds stacked share bars, `--others` lumps the labels not shown into 'All other <layer>
  labels' (summed mass), `--coverage` prints 'Labelled in both'. `--name-genes 2` cuts gene lists in names to two
  genes.
- Print options of the dot style (the defaults draw the figure above):
  - sizes: `--cell-mm` is the column width, `--row-mm` the row height, `--dot-max-mm` the diameter of a 100% dot,
    `--right-bar-mm` the width of the right bars; `--print-width-mm MM` makes the whole figure MM wide and finds
    the column width itself (not with `--cell-mm`);
  - `--col-rotation 45` slants the column names; `--grid both|rows|columns|none` sets the grid lines through the
    dots;
  - `--bar-labels top:share` (with `--bars top`) prints each column label's share of the region above its bar,
    '23' from 10% and '4.5' below; the share is the crosstab's column mass, or the `fraction` of a
    `--composition <out>.composition.tsv` table;
  - wording: `--bar-titles "TOP;RIGHT"` (`\n` breaks a line), `--size-title`, `--color-title "log₂FC"` (subscripts
    drawn in the figure's font, true minus signs on the ticks), and `--titles ' ,Cells'` leaves an axis without a
    name;
  - `--legend-below` (or `--legend-pos below`) puts the legends under the right bars; `--legend-pos lower-left`
    puts them in the empty corner under the row names, so that the figure has no legend column (long row names
    and upright column names leave the most room, a slanted name takes part of the corner; `--legend-rotate 90`
    turns the legends). When they do not fit, a warning says what may make room and they stay at the right.
- Order, row shares and dot size (heatmap and dot style; the defaults draw the figures above):
  - `--order cluster` groups rows (and columns) whose profiles look alike. `--cluster-on share` (default) compares
    where each label's mass goes, which the abundant partners dominate; `--cluster-on log2oe` compares the
    enrichments (log₂ obs/exp, clipped at the colour limit), so that a rare label sits beside the partner it is
    enriched with. `--cluster-metric correlation` groups rows of the same pattern at any level.
  - `--same-order`: one order for the rows and the columns, for a layer against itself (a square table); it
    stops with a plain message when the rows and the columns shown are not the same labels.
  - The share after each row name, 'POD (33%)' (on in the dot style, off in the heatmap): `--row-share joint`
    (the label's share of the molecules labelled in both layers), `--row-share composition:<out>.composition.tsv`
    (its fraction of the region in that table), `--no-row-share` (none). Leave it out when the table is not an
    overlap of two labellings, e.g. neighbour counts laid out as a crosstab.
  - `--size-scale log1p` (dot style): dot area grows with log(1 + share / `--size-s0`, default 1%), for tables
    where a few shares are far larger than the rest (a label next to itself). The size legend is drawn in the
    same scale and its title says 'log scale'; the caption must say so too, since a log scale hides how much
    larger a big share is.

```
cartoagent plot crosstab <out>.xt.crosstab.tsv --style dot --bars top,right --bar-labels top:share --cell-mm 5.1 --row-mm 2.9 --col-rotation 45 --color-title "log₂FC" --legend-below -o <out>.xt.dot
```
- Marker genes by label, for one or several layers: skill `marker-dotplot` (section 1c).
- **Multi-sample dataset with jointly fitted layers:** `crosstab <ds> --samples all --pool-samples <name> -a
  <joint model> -b <joint model> -o <out>` gives one crosstab of all Samples (joints summed, log10p from punkst
  on the concatenated molecules); it exits 3 when a layer is fitted per Sample. `--samples` without `--pool-samples`
  then gives the rows of each Sample in one table.

## 1b. Where do the markers go? Marker shares, the ceiling, what segmentation misses

```bash
cartoagent composition -d <ds> -s <sample> -m <model> -r <rois>.geojson --layers <model>,<cm>,<cm>-cell --gene-sets <sets>.tsv -o <out>.ms
cartoagent plot marker-shares <out>.ms.marker-shares.tsv [--groups <g>.tsv] [--highlight <roi>] -o <out>.ms
cartoagent marker-ceiling <ds> -s <sample> -m <model> -r <rois>.geojson --gene-sets <sets>.tsv --layer <model> -o <out>.ceil
cartoagent plot ceiling <out>.ceil.ceiling.tsv -o <out>.ceil
cartoagent composition -d <ds> -s <sample> -m <model> -r <rois>.geojson --layers <model>,<cm>-cell --seg-metrics -o <out>.seg
```
- **Marker shares:** for each Gene set, how its marker molecules spread over each layer's labels, and the share
  in the set's matching labels. **Ask the user to fix the gene sets and the matching labels before you read any
  share**: show the sets and labels you propose and wait; never pick them alone after seeing the numbers. Give
  every model the same number of matching labels per set, or say why not. They are recorded in the gene-sets
  file's `match` column (`LAYER:K,K`, or a group name with `--groups`); the file is kept in the Runbook's
  `inputs/`. Report the share with its coverage, and the share of the labelled molecules when a layer leaves
  some unlabelled.
- **Marker ceiling:** the most marker molecules any one-label-per-cell (or per-bin) annotation can put in the
  matching class; `kind = actual` rows give the layer's own share beside it. A pixel-level layer above the cell
  ceiling shows what one label per cell cannot reach. Quote `outside_share` with it.
- **What segmentation misses:** `<out>.seg.seg_metrics.tsv`: the share of molecules in no cell, cells per mm²,
  and per top pixel Factor the share outside cells; NA for square-bin models.
- File format, weighting, units and reading: [cartoagent/marker-shares.md](cartoagent/marker-shares.md).

## 1c. Marker genes by label (dot plot)

The dot plot of marker genes by label, for one layer or several, in a region or the whole Sample, is skill
`marker-dotplot` (the commands for several layers and regions are on its commands page). Use the same `<rois>` and
the same layers as in the sections above, and one block per layer.

## 2. Label groups and Sankeys (different label sets)

```bash
cartoagent groups draft -d <ds> -s <sample> -m <model> -l <cm>-cell,<model> --rule '<cm>-cell:<Group>=^<K>:' --rule '<model>:<Group>=^<K>:' --fallback All_Other --color <Group>=#hex -o <out>.groups.tsv
cartoagent groups show -d <ds> -s <sample> -m <model> -l <cm>-cell,<model> <out>.groups.tsv
cartoagent composition ... -l <cm>-cell,<model> --groups <out>.groups.tsv -o <out>.grp
cartoagent crosstab ... --a <cm>-cell --b <model> --groups <out>.groups.tsv -o <out>.grp
cartoagent sankey -d <ds> -s <sample> -m <model> -r <roi>.geojson -l <cm>-cell,<model> --groups <out>.groups.tsv --titles 'Segmented cells,Pixel programs' -o <out>
cartoagent sankey ... --groups <out>.groups.tsv --group-mode color --group-headers --label-mode K:name -o <out>.bylabel
cartoagent sankey -d <ds> -s <sample> -r <rois>.geojson -l <layerA>,<layerB>,<layerC> --hard --pool <region> --titles '<Title A>,<Title B>,<Title C>' -o <out>   # three layers, all the ROIs in one figure
cartoagent plot crosstab <out>.grp.crosstab.tsv --style dot --label-mode members:name --bars top --coverage -o <out>.grp.dot
```
- **Map by K, not by name regex:** AI-generated names are wrong often enough that a name rule puts labels in the wrong
  group (a program with a structure's canonical genes named after another cell type; a stromal cluster whose
  abbreviation matches a different compartment). Read each label's
  genes (skill `characterize-programs`), hand-edit the drafted TSV by K, re-check with `groups show`.
- A label holding two biologies gets its own group; never force it into one to match an expectation.
- Sankeys are descriptive, posterior-weighted (count × P; with `--hard` each molecule counts once, for its top
  label), share one mass scale; a less-covered layer gets a bigger "Unlabeled" node. Two or three layers give
  two or three columns, in the order of `-l`. Several ROIs give one figure each; `--pool NAME` merges them.
- `--group-mode color` keeps one node per label, coloured by its group and ordered by group then mass; its flows
  summed by group equal the merged Sankey (the run checks this: `group_flow_check` in the provenance).
  `--group-headers` adds a bracket with the group name beside each group's nodes.
- **For print** (the look only): `--total-width-mm` (the whole figure with its labels), `--align top`,
  `--node-gap-mm`, `--label-collide down`, `--no-label-box`, `--band-alpha`, `--node-outline-color`; `plot
  dotplot --block-title-align right`, `--theme-headings level`, `--theme-valign bottom`, `--theme-wrap none`; `plot composition --legend-pos below|none`, `--legend-title`, `--no-coverage`, `--xlabel`, `--segment-order share`, `--bar-labels COLUMN[:sum]`. Skill `display-items`, reference `item-conventions.md`, says what each does.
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
