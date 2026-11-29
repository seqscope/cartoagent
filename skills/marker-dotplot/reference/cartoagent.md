# Marker dot plot: the cartoagent commands

**First check that the command runs:** `cartoagent --version`. If it does not, stop and tell the user (skill
`cartoagent` has the environment check). Do not switch to the script of `lite.md` by yourself: inside a Runbook
it would leave results with no Record. Use it only when the user asks for that.

`cartoagent plot dotplot` draws the figure with the same code as the lite script (the same numbers, the same
drawing) and adds what cartoagent has: the Dataset may be an Alias of the Runbook or a CartoStore id, names come
from the Runbook's Names table, counts can be read for regions and for several layers, the look can be set with a
Figure spec, and every run leaves a Record.

## Which route

- **The whole Sample, from the tables the Catalog publishes:** `--published <layer>`. Quick: no map is read and no
  pseudobulk is made. The sizes come from the model's gene-by-label count table (the per-cluster cell counts for a
  cell model) and the colours from the published marker table: the same numbers as the lite script.
- **Counts of molecules in regions, or several layers in one figure:** three commands (section *Regions and
  several layers*). The counts are molecules read from the map in the regions you give.

When the request names a region, or asks for several layers side by side, it is the second route. When it is not
clear which the user wants, ask. The lite script's `--rois` option is this second route in one command: the same
counts (each molecule once, for its top label), the same markers test and the same drawing.

## Where the work goes

Work in the Runbook: `-o <runbook>/common/<NN>-<what>/cache/<prefix>` while exploring; a dot plot that is kept, or
that something else reads, is a notebook step of that group with `out="results/<prefix>"` (skill `cartoagent`,
*Where outputs go*; skill `runbooks`).

## Whole Sample, published tables

```bash
cartoagent plot dotplot -d <ds> --published <layer> -o <out>
cartoagent plot dotplot -d <ds> --published '<Title>=<layer>' --top 3 --rows '<Title>:<K>,<K>,others' --draft-names -o <out>
cartoagent plot dotplot -d <ds> --published <layer> --genes '<Theme 1>:<GENE>,<GENE>;<Theme 2>:<GENE>' -o <out>
```

- Without `--genes`, the genes are the top `--top` (default 2) marker genes of each label: for each label in turn,
  the genes with the smallest p-value in the published marker table that an earlier label had not taken. The
  heading above each group of genes is the number of the label they were picked for. A label with fewer genes
  left is named in a warning. The genes and their ranks are in the Record (`notes.picked_genes`).
- `--genes` or `--genes-tsv` gives your own genes instead. Several `--published` blocks (several models of one
  Sample, whole Sample) need the genes given.
- `--rows '<Title>:<K>,<K>,others'` keeps chosen labels in the chosen order; `others` adds one row for all the
  others. The title of a block is the layer id unless you write `'<Title>=<layer>'`.
- Names and colours come as for every plot command: the Dataset's colours, the Runbook's Names table (approved
  names; `--draft-names` adds the DRAFT ones, and the title or caption must then say "draft names"), `--names`,
  `--colors`.
- The legend titles say "counts", not "molecules": the published counts are the model's, not molecules read from
  the map. `reference/dots.md` says what each count table is.
- `--published` is not used with `--block` or `--tidy`; a model that publishes no count table, or no marker table
  when no genes were given, exits 4 with a sentence that says so.

## Regions and several layers

Three commands, in this order. The first two run once per layer; `<region>` is a word of your own for the ROIs.

```bash
cartoagent pseudobulk -d <ds> -s <sample> -r <rois>.geojson -l <layer> --hard --pool -o <out>.pb/<layer>.<region>
cartoagent markers -d <ds> -s <sample> -l <layer> --pseudobulk <out>.pb/<layer>.<region>.pseudobulk.tsv --top 0 --draft-names -o <out>.mk/<layer>.<region>
cartoagent plot dotplot -d <ds> --draft-names --label-mode K:name --name-genes 2 \
  --block '<Title A>=<layerA>:<out>.pb/<layerA>.<region>.pseudobulk.tsv:<out>.mk/<layerA>.<region>.markers.tsv' \
  --block '<Title B>=<layerB>:<out>.pb/<layerB>.<region>.pseudobulk.tsv:<out>.mk/<layerB>.<region>.markers.tsv' \
  --rows '<Title A>:<K>,<K>,others' --rows '<Title B>:<K>,<K>,<K>,others' \
  --genes '<Theme 1>:<GENE>,<GENE>;<Theme 2>:<GENE>,<GENE>' --title '<region>: marker genes by label (draft names)' -o <out>.<region>
# every label: the same plot dotplot command without the --rows options, with -o <out>.<region>.all
cartoagent plot dotplot --tidy <out>.<region>.dotplot.tsv --cell-mm 3.2 -o <out>.<region>.wide   # a redraw (the look only), to another prefix
```

The same as notebook cells (`nb.step`: an option is a keyword, a list repeats it, `True` is a bare flag):

```python
D, ROI = "<alias>", "../../common/<NN>-<regions>/results/<rois>.geojson"
LAYERS = ["<layerA>", "<layerB>"]
for L in LAYERS:   # one gene counts table per layer, for all the ROIs together; then markers on that same table
    nb.step("pseudobulk", dataset=D, roi=ROI, l=L, hard=True, pool=True, out=f"results/pb/{L}.<region>")
    nb.step("markers", dataset=D, l=L, pseudobulk=f"results/pb/{L}.<region>.pseudobulk.tsv", top=0,
            draft_names=True, out=f"results/markers/{L}.<region>")
BLOCKS = ["<Title A>=<layerA>:results/pb/<layerA>.<region>.pseudobulk.tsv:results/markers/<layerA>.<region>.markers.tsv",
          "<Title B>=<layerB>:results/pb/<layerB>.<region>.pseudobulk.tsv:results/markers/<layerB>.<region>.markers.tsv"]
GENES = "<Theme 1>:<GENE>,<GENE>;<Theme 2>:<GENE>,<GENE>"
nb.step("plot dotplot", dataset=D, draft_names=True, label_mode="K:name", name_genes=2, block=BLOCKS,
        rows=["<Title A>:<K>,<K>,others", "<Title B>:<K>,<K>,<K>,others"], genes=GENES,
        title="<region>: marker genes by label (draft names)", out="results/<region>")
nb.step("plot dotplot", dataset=D, draft_names=True, label_mode="K:name", name_genes=2, block=BLOCKS,
        genes=GENES, title="<region>: every label (draft names)", out="results/<region>.all")
```

- **The ROIs** are files from skill `define-regions` (`roi detect` writes `<out>.rois.geojson`, every region) or
  drawn in CartoScope. Name the regions and how they were chosen in the title or caption: the legend says "within
  method", and inside regions that means among the molecules inside them.
- **Rows when the user chose none:** the labels that hold at least 2% of the molecules of the pooled table
  (column sums over the table's total), largest first, then `others`; this is what the lite script does by
  default. Say the rule and the value in the caption.
- **One gene counts table per layer and region.** `--pool` sums all the ROIs into one `<out>.pseudobulk.tsv`
  (without it: one table per ROI); `--hard` counts each molecule for its top label, which the dot plot needs.
- **Markers on that same table**, also for a single ROI: `markers --pseudobulk <the block's table>`, never
  `markers -r <roi>` (that one counts differently). `--top 0` keeps every gene that passes the test, so more
  dots take their colour from the punkst test; the others, and every `others` row, take the ratio of rates
  from the gene counts table.
- **`--block '<title>=<layer>:<gene counts table>:<markers table>'`**, one per layer, drawn in the order given.
  Titles must differ, and a path may hold no `:` or `=`.
- **`--genes '<Theme>:<GENE>,<GENE>;<Theme>:<GENE>'`** gives the gene columns under bracketed headings, or
  `--genes-tsv FILE` (columns `gene` and `theme`, in file order). The genes are the user's marker list or come
  from the markers tables; say which. A gene named twice, or found in no block, exits 4.
- **`--rows '<title>:<K>,<K>,others'`**, one per block, gives the chosen labels in the chosen order; `others`
  adds one row that sums every label not shown ('All other programs' or 'All other labels'), so the shares of
  a gene add up to 1.
- **The companion with every label:** the same command without `--rows`. Make both when the user asks for
  marker genes "by label" without choosing labels; with many labels, one figure per layer reads better.
  **Link the chosen-rows dot plot in the answer**; the every-label one is a companion, named after it.
- **Names:** `--label-mode K:name` writes '<K>:<name>' so that each row can be found in the maps;
  `--draft-names` uses the Runbook's DRAFT names, and the title or caption must then say "draft names".
- **Pixel projection or segmented cells?** A cell-based model has two layers. `<cm>` is its cluster profiles
  projected onto every pixel: every molecule gets a label. `<cm>-cell` gives each molecule the cluster of the
  segmented cell it lies in: molecules outside cells have no label and are left out of the shares. "Pixel-level
  labels" or "projection" means `<cm>`; "segmented cells" or "cell types" means `<cm>-cell`. When the request
  does not say, ask. The block title says which one it is ('<Method> cells', '<Method>, per pixel'); never
  title a `-cell` block as pixel-level. Both as two blocks show what segmentation alone changes.

## Redraw

Every run writes `<out>.dotplot.tsv` beside the figure. `--tidy` on that table changes the look only (sizes,
fonts, the order or choice of genes with `--genes`); it computes nothing and reads no `--rows`, names or colours.
Write a redraw to another prefix than the first run (`-o <out>.wide`): at the same prefix it replaces the Record of
the first run, the one that names the tables behind the figure. A table with other measures cannot be passed to
`--tidy`: compute it with `--block` or `--published`.

## Look

Change the look with a Figure spec first: `--spec`, `--set` or `--text` (`cartoagent spec keys "plot dotplot"`
lists what a spec may set; `--list-texts` lists the drawn text). The options of the look: `--cell-mm`,
`--font-size`, `--vlim`, `--size-scale`, `--size-ref`, `--title`, `--block-title-align`, `--theme-headings`,
`--theme-font-pt`, `--theme-valign`, `--theme-wrap`, `--trim`. Skill `display-items`, reference
`item-conventions.md`, says what each does at print size.

## Label groups

`--groups FILE` colours the colour square beside each row by its label group and lets `--rows` name a group to sum
its labels into one row ('10, 37 Macrophage' with `--label-mode members:name`; `--max-members N` shortens the
list). The groups file is made with skill `compare-annotations` (`groups draft`).
