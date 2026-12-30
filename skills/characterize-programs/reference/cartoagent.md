# Characterize programs: the cartoagent commands

**First check that the command runs:** `cartoagent --version`. If it does not, stop and tell the user (skill
`cartoagent` has the environment check). Do not switch to the scripts of `lite.md` by yourself: inside a Runbook they
would leave results with no Record. Use them only when the user asks for that.

`cartoagent coloc`, `coloc calls`, `hosts` and `markers` (a published table) compute with the same code as the lite
scripts (`coloc.py`, `hosts.py`, `programs.py`): for the same regions, layer and options the tables hold the same
rows and numbers, and cartoagent adds `sample` and `dataset`. `plot neighbours` puts the regions together with
lite's rule and draws the figure itself, with many more forms than lite's plain figure; `plot coloc` (the grid of
the calls) is cartoagent's alone. Differences: lite runs soft and hard labels in one command and writes one settings
file, where cartoagent has one run and one Record per mode; lite cuts the region polygon of a window in Python and
cartoagent with shapely (the same area); lite's `hosts.py` takes a box, cartoagent ROIs, both Routes and every
Sample of a Multi-sample dataset. Only cartoagent has whole-Sample maps, composition and crosstabs, the look-alike
test, surrogate markers, the vetting row, the reference projection and the Names table. In `SKILL.md`, "every label
with its top genes" is `info --factors` and `markers`, "on the panel" is `info -g`, "hosts" is `hosts`, "neighbours"
is `coloc`, `coloc calls`, `plot coloc` and `plot neighbours`, and the draft name goes into the Names table
([cartoagent/naming.md](cartoagent/naming.md)).

**What lies around a factor, and how far apart two factors are** (`SKILL.md`, section 5, the last part): cartoagent
has no command of its own for it, and none is to be written: punkst measures it (`punkst tile-op --shell-surface`),
and the one wrapper is lite's `shell_surface.py` ([lite.md](lite.md), section 5). Run it with the checkout's Python
and cartoagent's punkst, with the full `s3://` Catalog address (not an Alias), and write into the `cache/` of a common
group: `<checkout>/.venv/bin/python <checkout>/lite/cartoagent_lite/shell_surface.py --dataset <address> --model
<model> --focal <K> --radii 10,20,50 --punkst <checkout>/extern/punkst/bin/punkst --out-dir <cache>/<topic> --work
<cache>/work`. It leaves no Record: say so, and keep its settings file with the result. How it differs from `coloc`:
`coloc` counts pairs of pixels inside regions against a null fitted in windows and gives calls; the shell and
outline tables are punkst's sums over a whole Sample or a region, with no null. `coloc`'s ring (`--band
ring:A-B`) is a band of pair distances, not a shell around patches. Use both for a claim, never one in place of
the other, and never a third count of your own.

**Which genes are found near a gene** (`SKILL.md`, section 5, *Which genes are found near a gene*): cartoagent has
no command of its own for it: punkst counts the pairs (`punkst cooccurrence --radii`, punkst v0.1.6), and the one
wrapper is lite's `gene_neighbours.py` ([lite.md](lite.md), section 6). Run it as the shell script above is run:
`<checkout>/.venv/bin/python <checkout>/lite/cartoagent_lite/gene_neighbours.py --dataset <address> --genes <GENE>
--rois <regions>.geojson --radii 5 10 20 --punkst <checkout>/extern/punkst/bin/punkst --out-dir <cache>/<topic>
--work <cache>/work`, with the full `s3://` Catalog address. It leaves no Record: say so, and keep its settings file
with the result. It describes genes; `coloc` tests labels. Never count pairs with code of your own.

**Scope in full.** Work out what one or a few labels of a layer are (a pixel-level program/factor, a segmentation
cell cluster, an external label) or which label carries a named biology, with cartoagent: marker genes (`markers`,
`plot markers`), panel gaps (`info -g`) and surrogate markers (`genes enrich`), size and location (`composition`,
`roi show -k`, `draw factors --channels`), where its signal sits (`hosts`), which labels sit next to it (`coloc`,
`plot coloc`, `plot neighbours`: "do A and B sit next to each other / co-localize / neighbourhood"), which cell clusters carry it
(`crosstab`), its vetting row (`annotate evidence --vet`), a reference cell type (`annotate reference`), how
another Model splits it, and a DRAFT name chosen by the shared-core test (cell type vs program). Whole-layer naming
is annotate-factors. Use for "what is factor K", "what is cluster X", "is this name right", "which factor is the
injured / immune / X program", "where is factor K", "which cell types carry K", "is K specific to structure X",
"top genes of K", "is K a cell type or a program".

A label means something only inside one model of one Dataset: K of a K=24 Model has nothing to do with K of a K=48
Model. Catalog names are **AI-generated**: guesses that are often wrong (e.g. a structure's epithelial program named
after an endothelium). Always read the genes, and call every name DRAFT until the user approves it. Naming rules and the
DRAFT table: [cartoagent/naming.md](cartoagent/naming.md). To name every label of a layer jointly, or to vet a
layer's names, use the `annotate-factors` skill.

`<ds>`/`<sample>`/`<model>`/`<cm>` as `cartoagent info` lists them; `-s` only on a Multi-sample dataset; `<out>` =
`<runbook>/common/<NN>-<what>/cache/<topic>/<prefix>` while exploring, written out literally (no shell variables);
a notebook's `results/` once something reads the file, and `<runbook>/results/<topic>/<prefix>` in a Runbook of
the earlier layout (one with `run.sh`). The rule: skill `cartoagent`, *Where outputs go*.

## Read the label by its family (`cartoagent info` → `models`, `families`)

| Family | Layer(s) | Read labels as | Typical trap |
|---|---|---|---|
| `lda` (`t{w}-f{n}`) | `<model>` per molecule | transcriptional programs: a cell type, a state, a subcellular or niche program | one factor holding two neighbouring compartments; a name for a cell type the panel cannot confirm |
| `cell` / `square` | `<cm>-cell` (cell's cluster), `<cm>` (cluster profiles decoded per pixel) | cell types; mixed clusters are common | a cluster inheriting a neighbour's transcripts (segmentation) |
| `external` | `<model>` | cell types or programs, depending on the source | ask the user what the source is; scRNA-based profiles can rank off-panel genes |

## 0. From a named biology to labels (ask when ambiguous)

1. `cartoagent info <ds> -s <sample> -m <model> --factors --top 10`: candidates by top genes (not by name).
2. `cartoagent info <ds> -s <sample> -g <GENES>`: which canonical markers are on the panel (`in_panel`). When the
   textbook marker is not on the panel, look for surrogate markers: `cartoagent genes enrich <panel ds>
   --mask-gene <MARKER> --quantile <Q> --reference <whole-transcriptome ds> [--bbox ...] -o <out>.surr` ranks the
   panel's genes by their share inside the marker's densest bins of a whole-transcriptome reference of the same
   tissue. `--quantile` has no default (0.97 was tuned for one marker on one Dataset): ask the user or take it from
   the Runbook's Parameter file (`genes.mask_quantile`), and read the mask share it reports. Check the top genes on
   a map (`draw genes`); a mask over 25% of the tissue ranks poorly.
3. Whole-Sample `crosstab --a <cm>-cell --b <model> --no-pvalue` and read `frac_of_b` of the matching cluster.
4. **Two or more candidates, or none clearly:** show them with genes, size and `frac_of_b`; ask which to use.

## 1. Genes

```bash
cartoagent markers -d <ds> -s <sample> -m <model> -k <K,K> --top 15 -o <out>.pub          # Catalog's published DE (Model level)
cartoagent markers -d <ds> -s <sample> -m <model> --published sample -k <K> -o <out>.pubS   # this Sample's own table (Multi-sample)
cartoagent markers -d <ds> -s <sample> -m <model> -r <roi>.geojson -k <K,K> --top 10 -o <out>.mk   # punkst de-chisq in the ROI
cartoagent markers -d <ds> -s <sample> -r <roi>.geojson -l <cm>-cell -k <K,K> -o <out>.mk.cell     # cell clusters, same ROI
cartoagent plot markers <out>.mk.markers.tsv --pseudobulk <out>.mk.pseudobulk.tsv -d <ds> -o <out>.mk
```
- The published table has no counts: `plot markers` draws it as a heatmap unless you pass `--pseudobulk`.
- `plot markers` shows the top genes of ONE layer, picked by rank. A gene list you choose, or several methods
  side by side (programs, cell clusters, external labels): `cartoagent plot dotplot`, with the recipe in skill
  `marker-dotplot`. For one label in depth give `--rows
  '<title>:<K>,others'`, so that the label stands against everything else in its layer, and read
  `<out>.dotplot.tsv` for every number shown (`enrichment_source` says, for each dot, whether its colour comes
  from the punkst test or from the ratio of rates).
- Read past the top 5: a canonical marker at rank 12 matters when the label holds most of that gene
  (`frac_in_K` = `count / gene_total`). `--rank-by fc` helps rare labels whose p-values are weak.
- `--neighbors 3` also tests each label against its 3 most similar labels: what separates K from its look-alikes.
- Size: `composition -l <model>` without `-r` gives each label's whole-Sample share. Below ~0.5% it is often
  noise or a mix: name it by genes and mark it "unclear". Labels with zero mass get no marker rows: say "empty".

## 2. Where, and in which cells

```bash
cartoagent roi show -d <ds> -s <sample> -m <model> -k <K> --colors "#ffd000" -o <out>.where      # whole Sample, quick
cartoagent draw factors -d <ds> -s <sample> -m <model> -r <roi>.geojson --pad 30 --channels <K> --colors "#ffd000" --others "#404040" -o <out>.K
cartoagent crosstab -d <ds> -s <sample> -m <model> --a <cm>-cell --b <model> --no-pvalue -o <out>.xt   # whole Sample: ~1 min first time, then cached
cartoagent plot crosstab <out>.xt.crosstab.tsv -d <ds> --value frac_of_b -o <out>.xt
```
- Is it compact (a structure), a lining or edge, diffuse, scattered? Look at every PNG.
- `frac_of_b` of K: its mass per cell cluster. Several clusters = a shared program (state, niche). `frac_of_a`
  of the top cluster: that cluster splits over programs, so its name does not transfer to K.
- "Is K specific to X?": compare K's mass in all X ROIs (`composition -r <X rois>`) with its whole-Sample mass.
  Tight outlines exclude capsules and borders: repeat with a `roi make --from ... --buffer <µm>` ROI (skill
  `define-regions`).
- Another Model splits or merges it: `crosstab --a <model2> --b <model>` (same Sample), read `frac_of_b` of K;
  full correspondences in skill `compare-models`.
- Lead with effect sizes (`log2oe`, fractions): with this many molecules `log10p` is almost always huge. Quote
  `both_coverage` with every crosstab.
- How a marker set splits between programs inside an ROI: `--genes G1,G2|@file` on `composition`, `crosstab`,
  `pseudobulk` and `sankey`. Totals, fractions and coverage are then over those genes only (say so in captions).
- **Where the signal lives:** `cartoagent hosts <ds> -l <model> -k <K> [--group NAME=K,K] -o <out>.hosts` lists,
  for Factor K, the Factors leading the hexagons that hold most of K's posterior, each with its enrichment over its
  own hexagon frequency. A hotspot shows a Factor's peak; hosts show where most of it is. `--genes G,..` (with
  `-s all`) shows which Factors carry a gene in each Sample: a shared program can be carried by a different Factor
  in each Sample. Hexagons hold neighbouring cells: say co-location, never "the same cells".

## 2a. Does it sit next to another label? (`coloc`, `coloc calls`, `plot coloc`, `plot neighbours`)

For "do A and B sit next to each other", "do they co-localize", "what is in the neighbourhood of K". `hosts` works
on hexagons and has no null; `crosstab` is about the same molecule. `coloc` (co-localization) counts pairs of
labels in **different** 2 µm pixels within a radius, region by region, against a spatial null; the same pixel is
never counted. (The command was called `coexp` before; a notebook that uses the old name still runs and stays
up to date. Write `coloc` in new steps.)

```bash
cartoagent coloc -d <ds> [-s <sample>] -m <model> -r <rois>.geojson -k all --soft --radii 7,15,30 --report-min-share 0.001 -o <out>.soft
cartoagent coloc -d <ds> [-s <sample>] -m <model> -r <rois>.geojson -k all --hard --radii 7,15,30 --report-min-share 0.001 -o <out>.hard
cartoagent coloc calls <out>.soft.pairs.tsv <out>.hard.pairs.tsv --focus <K> --radius 15 --ring 15-30 -o <out>
cartoagent plot coloc <out>.calls.tsv -d <ds> [--groups 'replicated:K,K;not replicated:K,K'] [--cols ROI,ROI] -o <out>
```

- One result block per ROI of the file (`OUT.pairs.tsv`: fold = observed / expected, 95% interval, windows,
  shares). Radii are disks; the rings between them (`ring:15-30`) are added.
- **Several Samples:** one run of `coloc` per Sample, then one `coloc calls` with comma lists, `<A>.soft.pairs.tsv,<B>.soft.pairs.tsv
  <A>.hard.pairs.tsv,<B>.hard.pairs.tsv`. Regions that share a name (whole Samples are all called `all`) become
  SAMPLE/REGION. Only for one joint fit or the same external model; each region counts once, whichever Sample or
  patient it is from ([cartoagent/neighbours.md](cartoagent/neighbours.md), *Calls*).
- **The null.** Expected counts are fitted inside 250 µm windows over the full table of labels: each label keeps
  its own number of neighbours, and its own clumping is left out. **Keep `-k all`**: a shorter list merges the
  other labels into one `other` label, which is another null and changes the expected counts.
- **Soft labels share probability between labels**, so part of a disk signal can be the decoder mixing two
  labels, not two programs side by side. The ring (no pixel pair in common with the disk) and the hard-label run
  answer that: quote both with every claim, and do not call a pair the hard run contradicts.
- **Choose the regions by a rule that does not use partner B**: by the focus label alone, by anatomy or by a
  third label. Regions picked where A and B are both present make the result true by construction. Write the
  rule in the Runbook note.
- A window counts when at least 10% of it lies inside the region polygon. A region too small for 8 windows gives
  estimates only: say how many regions were testable.
- A fold is relative to the label's other neighbours: below ×1 means "less than its share", not repulsion.
- Calls: clear, testable, estimate only, not estimated; replicated = clear in at least two thirds of at least
  three testable regions, none opposite. Rules, columns and how to read the figure:
  [cartoagent/neighbours.md](cartoagent/neighbours.md). Look at the figure before you report it, and show a map of
  the two labels in one region next to it (`draw factors`). For rows that read `<K> <name>`, as in `plot dotplot`,
  give `plot coloc --label-mode members:name` (the default reads `<K>:<name>`).
- **A small figure of the fold alone**, about half a page wide: `plot coloc ... --style fold --print-width-mm 90`.
  `--transpose` turns it (regions as rows, partners as columns); `--trim` cuts the blank border and keeps the
  width given; `--title ''` leaves the title and its line out.
  It has no frames, dots or count columns. Grey = not estimated; white stripes over the colour, in a thin grey
  outline = an estimate only (`--estimate-only grey` or `fill` draws it another way; `--na-color` sets the grey;
  with `grey` the key has one entry, "no call", `--na-label` words it, and the caption names the cells of each
  kind). `--no-call grey` draws the testable cells without a clear call in a lighter grey, with a key entry of
  their own, "no clear call" (`--no-call-label` words it; `hatch` puts grey dots over their colour instead), and
  the caption counts the cells of each group. `--mark-clear outline` (or `dot`) keeps every fill and sets the
  clear calls apart with a frame inside the cell, with a key entry of its own (`--mark-label`); with
  `--no-call fill` every testable cell is then coloured and grey means not testable. `--color-ticks log2` labels the colour bar −2 to 2 and
  `--color-title "log₂ fold"` words it. `--col-labels
  '<roi>=<text>,...'` shows the regions under shorter names. The colour alone carries no interval: say so, and
  quote the calls from the tables. With many labels, `--min-estimated 1` (both styles) leaves out the partners
  that have no fold in any region.

**All labels at once**, the co-localization matrix ("which labels sit next to which", "what does the
neighbourhood of each label look like"): two commands.

```bash
cartoagent coloc -d <ds> [-s <sample>] -m <model> -r <rois>.geojson -k all --radii 7,15,30 --contacts-table -o <out>
cartoagent plot neighbours <out>.contacts.tsv -d <ds> -o <out>
```

- The figure is one plain dot plot, the same labels on rows and columns. **Dot size** = the share of the row
  label's neighbours that are the column label (a share of the row, so it differs between A-next-to-B and
  B-next-to-A). **Dot colour** = log2 fold over chance of the pair, the same both ways, clipped at ±2.
- **The diagonal** is the label next to itself: its size is its share of its own neighbours, its colour its
  own fold, which is measured against another null and says how much the label clumps (below).
- **Sphere or shell.** The default is the disk: every neighbour within 15 µm. `--band ring:15-30` draws the
  shell from 15 to 30 µm instead; add `--rows @<out>.neighbours.tsv:a` to give it the order of the first
  figure. A red dot in the disk that is pale in the shell is contact or decoder mixing; one that stays red is
  a neighbourhood.
- A big pale dot is a common neighbour that is there because it is common; a small dark red dot is a rare
  neighbour that is there more often than chance.
- **Read `<out>.neighbours.caption.md` with the figure.** The picture holds only the dots and two keys; the
  caption says the band, the nulls, how many labels are below 1% and not shown (`--min-share`), how many cells
  have too few pairs for a reliable fold (they are drawn like the others; `<out>.neighbours.tsv` names them),
  and that several regions were put together, where a large region outweighs the small ones.
- Before you claim a neighbourhood from this figure, compare the disk with the shell and the soft figure with
  the hard one (the same two commands with `--hard`), then make the calls for that label (`coloc calls`, above).

Other options, when asked for (all in [cartoagent/neighbours.md](cartoagent/neighbours.md), *The whole table at
once*): `--band 15,ring:15-30` (two panels), `--roi <name>` or `--by-roi`, `--rows` / `--cols`,
`--mark unsupported` (cells with too few pairs as empty rings with a slash), `--mark ci`, `--summary median`
with `--mark agree` (several regions, each counting once), `--share-of others`, `--diagonal framed | blank`,
`--vlim`, `--size-scale` / `--size-max`, `--print-width-mm`, `--style heatmap` with `--lower` (the fold alone,
soft above and hard below the diagonal), and `--layout full` (the figure with every key line and note on it).
For print: `--legend-pos lower-left` puts the two keys of the plain figure into the empty corner under the row
names, so the figure is only as wide as the names and the grid (`--legend-rotate 90` turns them; when they do
not fit, a warning says so and they stay at the right); `--trim` cuts the blank border, also with
`--print-width-mm`.

**Does a label sit next to itself?** ("is it clumped", "does it form a structure"): add `--self` to the `coloc`
run. `OUT.pairs.tsv` then has one more row per label with `a` = `b`, and a column `null` that names the null of
every row. A self fold is a clumping index on another scale than the folds of two labels: compare labels with
each other and the disk with the ring, never a self fold with the fold of two labels. It cannot exceed about
1 / the label's share of the window, so a label that fills a region (a dense aggregate) has a small self fold and
a rare label a large one: compare labels of alike share, and read the ring, where single scattered cells fall to
×1 or below and tubules, vessels and aggregates stay above. `coloc calls` leaves these
rows out. `--contacts-table` writes these folds into `OUT.contacts.tsv` without `--self`, and `plot neighbours`
colours its diagonal with them (`--diagonal blank` leaves the diagonal without a fold). Details: [cartoagent/neighbours.md](cartoagent/neighbours.md), *A label next to itself*.

## 2b. Is it a stable, real program? (`annotate evidence --vet`, one row)

The vetting columns are computed for every Factor of the Layer at once (the Factors are judged against each other);
for one Factor, run it once and read that Factor's row:

```bash
cartoagent annotate evidence <ds> [-s <sample>] -l <model> --vet --empty-slot-frac <F> --xk-bands <STABLE,LOW> [--focus <name>=<rois>.geojson] [--partition <partition>.geojson] -o <out>.ev
```
`--empty-slot-frac` and `--xk-bands` (or `vetting.empty_slot_frac`, `vetting.xk_stable_min`, `vetting.xk_low_max`
in the Runbook's Parameter file) have no default: ask the user for the values or take them from the Parameter file,
and say where they came from. The command may ask for the organism and tissue (exit 3): ask the user; never guess.
Read row K of `<out>.ev.vetting.tsv` (`<out>.ev.columns.md` documents every column), in this order:

1. **Company:** `neighbours` (the Factors enriched in K's hotspot hexagons, each with its fold and how many
   Factors cite it) and `cited_by`. A neighbour that many Factors cite is common company (the attractor baseline),
   not coherence. Coherent company of one biology is the main sign of a real program.
2. **Stability:** `xk_min`, the lowest best cosine of sqrt P(gene|factor) against the Dataset's other factor
   Models. It stands in for refit recovery; it is not that. With one Model it reads "not measured", which is not
   low. The bands were calibrated on one model of one Dataset: descriptive, never a reason to drop a Factor. Which
   other K pulls `xk_min` down, and whether that is a merge or a split: skill `compare-models`, "The vetted K
   against every other K".
3. **Empty slot:** `empty_slot` and `eff_genes` near the panel size mark a near-uniform Factor; such a Factor
   matches across Models too, so read xk with it.
4. **Context, labelled as context:** mass, `conc_top1`, `model_territory_top20` (the model's view, not measured
   counts), the focus enrichment and `class_shares` (fractions of the Factor's total hexagon mass; divide by
   1 - UNASSIGNED for the classified mass; classes under the partition's size floor sit in UNASSIGNED, so run
   `domains subfloor` before trusting a low share). Mass and class profile alone never separate a real program
   from noise.

NOISE needs both an unstable container and no coherent company; one failure is not enough. Verdict rubric, matched
universes and bases, and how to report misses: [cartoagent/vetting.md](cartoagent/vetting.md). An adversarial check
of the names (`annotate verify`), inherited verdicts (`annotate ingest`) and the review page are whole-Layer steps:
skill `annotate-factors`.

## 2c. Which reference cell type does it look like? (`annotate reference`)

`cartoagent annotate reference <ds> -l <model> --reference <ref>.tsv --min-r R --min-margin M --min-weight W -o <out>`
(or `--no-call`; or `reference.*` in `--params`) projects every label onto a local gene x cell type table the user
supplies (a Reference profile); read row K of `<out>.reference.tsv`. Read `best_type` with `r` and `margin`, and the
NNLS mixture: one type near weight 1 is a clean match, a spread mixture is a mixture or a program shared across
types. The reference is a cohort, not the tissue's donors, and the projection is evidence for a name, not a verdict.
The call thresholds have no default: ask the user, or name where the values came from.

In a Multi-sample dataset `annotate evidence` also writes per-Sample shares and a Scope (none / unique / subset /
shared) for each label (`<out>.ev.samples.tsv`); `--scope-unit FIELD` counts over a Sample sheet field (donor,
condition) instead of Samples.

## 2d. Cell type or program? The shared-core test

Decide the kind of name from the **genes the Factor keeps in every context where it appears** (its shared core:
the top genes common to its published DE, its ROI markers in two or three structures, and its markers in each Sample
of a Multi-sample dataset), never from how widely it spreads and never from its size.

| Shared core | Name it as |
|---|---|
| a lineage marker set that only one cell type expresses (canonical, on the panel) | a cell type |
| a function any lineage can run (a stress, signalling, metabolic, proliferation or secretion module) | a program ("GENE1+ GENE2+ program", or a functional name) |
| only ambient or background genes, or a single gene | no name: genes only, marked "unclear"; it is not a program either |

The one-line test: **could a different lineage run this?** If yes, it is a program, even when the Catalog's name
is a cell type and the Factor sits mostly in that cell type's territory. Check the "ambient" call against the
Dataset itself (genes that follow the section's background profile, `qc artefact`), never against a gene list from
another tissue or organism.

**The asymmetry of error.** A program name that turns out to be a cell type is mild imprecision; a cell-type name
on what is really a cross-lineage program hides biology (the readers stop looking for it elsewhere). Under genuine
uncertainty prefer the program name and say why. This preference does not apply to the third row: a Factor whose
core is ambient or a single gene gets no program name either.

To name every Factor of a Layer jointly, or to vet a Layer's names, use the skill `annotate-factors` (it also covers
the user's Marker reference and the region and domain gate). Naming rules and the Names table:
[cartoagent/naming.md](cartoagent/naming.md); Marker reference formats:
[cartoagent/marker-reference-format.md](cartoagent/marker-reference-format.md). Reference data (local TSV, Census build,
MSigDB fetch; the Runbook names source and version): [cartoagent/reference-data.md](cartoagent/reference-data.md).

## 3. Report and ask

Per label: top genes with their source (published / ROI / which Sample) and panel gaps; size; where (map path,
fractions inside the structures vs the whole Sample); which clusters carry it (with coverage); how other Models
split it; its vetting row (company, xk with the K that lowers it, empty slot) when measured; the shared-core call
(cell type, program or no name) with the genes it rests on; the DRAFT name with your confidence; questions for the
user. Keep every hedge and every negative call as found: a Factor read as noise or "unclear" stays so in the
summary. Cite every number from a TSV.

## Ask the user when

- Several labels qualify for a named biology, or none does.
- A name would change (approve or rename every DRAFT; record the decision (who, when, why) in the note above the step that reads the names).
- The source of an `external` model is unknown.
- Zone or structure bounds you read off a map go into a figure.

## Pitfalls

- Legends and tables show the AI-generated name; until names are approved write "AI-generated name (DRAFT)" in
  captions, or plot
  with `--label-mode K`. `--names LAYER:TSV` on `plot composition|crosstab|markers|de|similarity|panel`
  relabels a layer's labels from its Names table (approved rows; `--draft-names` adds draft rows, the figure
  provenance then carries `names_note: "draft names"`, and the caption must repeat it).
- Detected circles can sit off-centre on irregular structures: look at the `roi show` overview before reading
  "fraction inside X".
- One ROI is an anecdote: check the same label in two or three structures (shared top genes = one program).
- A program whose top genes look like ambient or lawn RNA, or a gene suspected of nuclear retention: check it with
  `cartoagent qc artefact` (needs a tissue ROI and an off-tissue ROI; 'unassessable' when the Catalog holds no
  off-tissue molecules, which is not a pass) or `cartoagent qc nuclear` (needs a nuclear stain raster and a nuclear
  anchor gene the user names). Gene lists and thresholds are never defaults: ask the user or read them from the
  Runbook's Parameter file (module `qc`).
