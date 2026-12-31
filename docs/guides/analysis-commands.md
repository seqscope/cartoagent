# Analysis commands

The analysis commands work on a Dataset's Catalog. They fall into a few families, and most questions chain one
command from each. Every option is listed in the [CLI reference](../cli.md), which is generated from the code;
`cartoagent <command> [<sub>] --help` prints the same text. The words used here (Model, Factor, Layer, ROI,
Extract, …) are defined in the [Glossary](../concepts/glossary.md). How a Dataset reference resolves is described
in [Datasets and Catalogs](../concepts/datasets.md).

To find the command for a figure or table by the words of a request ("dot plot of marker genes by label",
"crosstab", "flows", "stacked bars", "map"), run `cartoagent agents figures`: it lists the commands in order,
with one example each, and the `--help` of each of them ends with an example; put your own names in place of DS
and OUT.

## The families

| Family | Commands | Answers |
|---|---|---|
| Find and describe | [`datasets`](../cli.md#cartoagent-datasets), [`info`](../cli.md#cartoagent-info), [`samples profile`](../cli.md#cartoagent-samples-profile) | which Datasets exist; what Models, Layers, Factors, genes and rasters one has; per-Sample marker levels, enriched genes, Sample similarity and a sex check, as evidence for a Sample sheet |
| Regions | [`roi make`](../cli.md#cartoagent-roi-make), [`roi detect`](../cli.md#cartoagent-roi-detect), [`roi show`](../cli.md#cartoagent-roi-show), [`roi from-cells`](../cli.md#cartoagent-roi-from-cells), [`roi from-hex`](../cli.md#cartoagent-roi-from-hex), [`roi pack`](../cli.md#cartoagent-roi-pack), [`roi concordance`](../cli.md#cartoagent-roi-concordance), [`roi review build`](../cli.md#cartoagent-roi-review-build), [`roi review merge`](../cli.md#cartoagent-roi-review-merge), [`roi export`](../cli.md#cartoagent-roi-export), [`roi from-bookmark`](../cli.md#cartoagent-roi-from-bookmark) | where to look: ROIs from coordinates, copies or rings, detected structures and fixed-size fields, an overview to review them; ROIs from cells or hexagon labels (`roi from-cells --boundaries` also reads the platform's own cell or nucleus outline tables, Xenium `.parquet` or `.csv.gz`, with clusters from `--cell-model`; `--margin` and `--one-file` write one file of outlines for `profile edge --structure-file`), packed for one CartoScope Bookmark, named by overlap with other labels; cells reviewed by eye; a package for a collaborator; the ROIs and colours of a saved CartoScope Bookmark (opt-in) |
| Tissue sections | [`sections detect`](../cli.md#cartoagent-sections-detect), [`sections pin`](../cli.md#cartoagent-sections-pin), [`sections catalog`](../cli.md#cartoagent-sections-catalog) | which Tissue sections a Sample holds: detection ids (S01 ...) with one ROI per section, the user's reviewed grouping pinned as a pairwise test, and persistent reference ids from a reviewed mapping |
| Tissue domains | [`domains partition`](../cli.md#cartoagent-domains-partition), [`domains tree`](../cli.md#cartoagent-domains-tree), [`domains compose`](../cli.md#cartoagent-domains-compose), [`domains subfloor`](../cli.md#cartoagent-domains-subfloor), [`tissue-domains init`](../cli.md#cartoagent-tissue-domains-init), [`tissue-domains dry-run`](../cli.md#cartoagent-tissue-domains-dry-run), [`tissue-domains run`](../cli.md#cartoagent-tissue-domains-run), [`tissue-domains status`](../cli.md#cartoagent-tissue-domains-status), [`tissue-domains figures`](../cli.md#cartoagent-tissue-domains-figures) | the tissue domains of a Sample from a Catalog model's hexagons, with no new fit (a Domain partition): classes and their connected domains as one ROI file, a tree of the classes, domains merged or split for a figure, and the areas under the size floor as candidates to check. With new seed fits of a small-K domain model (`fit prep`, `fit lda`): the resumable tissue-domain pipeline (`tissue-domains`, command line only), from Tissue sections through Tissue regions (peel or tree), large and small program domains to the home check, and its overview and zoom figures |
| Extracts | [`extract`](../cli.md#cartoagent-extract), [`raster`](../cli.md#cartoagent-raster) | the molecules, hexagons, cells and image crops of ROIs, as tables and PNGs |
| Quality checks | [`qc nuclear`](../cli.md#cartoagent-qc-nuclear), [`qc artefact`](../cli.md#cartoagent-qc-artefact) | whether a gene's molecules pile up on nuclei (a nuclear stain crop, Otsu nuclei, one registration shift set by a nuclear anchor gene); whether a gene is ambient or chip-lawn RNA (lawn ratio between a tissue ROI and an off-tissue ROI, per-bin share correlations with a reference artefact set, a floor raised by control genes). Descriptive numbers, not tests; with no off-tissue molecules (a Catalog cut to the tissue) every gene is 'unassessable', which is not a pass |
| Composition | [`composition`](../cli.md#cartoagent-composition), [`crosstab`](../cli.md#cartoagent-crosstab), [`sankey`](../cli.md#cartoagent-sankey), [`groups`](../cli.md#cartoagent-groups), [`pseudobulk`](../cli.md#cartoagent-pseudobulk), [`marker-ceiling`](../cli.md#cartoagent-marker-ceiling) | which Factors make up an ROI (`--top-factors` for a one-line summary, `--seg-metrics` for what segmentation misses); how two or more Layers relate (`crosstab --samples --pool-samples` pools jointly fitted Samples); gene × Factor counts (`pseudobulk --hard --long`: the CartoScope Conditional grid); `--genes` restricts any of them to a gene set, `--mask` to the molecules of some labels, `--by` splits a region by a property of the molecule, `--samples` puts several Samples into one run ([below](#chosen-molecules-parts-of-a-region-several-samples)); which label each Layer gives to known marker genes (`composition --gene-sets`, drawn by `plot marker-shares`), and the best share any one-label-per-cell or per-bin annotation could reach (`marker-ceiling`, `plot ceiling`) |
| Profiles | [`profile axis`](../cli.md#cartoagent-profile-axis), [`profile axis-options`](../cli.md#cartoagent-profile-axis-options), [`profile axis-pick`](../cli.md#cartoagent-profile-axis-pick), [`profile distance`](../cli.md#cartoagent-profile-distance), [`profile meta`](../cli.md#cartoagent-profile-meta), [`profile band`](../cli.md#cartoagent-profile-band), [`profile edge`](../cli.md#cartoagent-profile-edge) | how label mass, label fraction (with coverage) and gene density change along an Axis drawn through the tissue (`--depth-bin` for s x d, `-g` for gene curves); Zones along the Axis as ROIs for punkst tests; drawn by `plot profile`. Candidate Axes through a Factor mask to choose from (`axis-options`, then `axis-pick`); gene trends with the distance to a Structure, with a shuffled null, combined across donors by `profile meta`; depth and arc position along a curved band (`profile band`); the shares of labels by the signed distance from an edge (nuclei, a tumour border, a drawn region), with named zones and their log2 ratios (`profile edge`; it also writes the structures as outlines to correct by hand and give back) |
| Genes and hosts | [`hosts`](../cli.md#cartoagent-hosts), [`genes count`](../cli.md#cartoagent-genes-count), [`genes score`](../cli.md#cartoagent-genes-score), [`genes enrich`](../cli.md#cartoagent-genes-enrich), [`genesets ora`](../cli.md#cartoagent-genesets-ora), [`genesets fetch`](../cli.md#cartoagent-genesets-fetch) | which Factors carry a Factor's signal, with enrichment over each host's base rate, and its mean posterior in named compartments (`hosts -k K --group NAME=K,K`); which Factors carry a gene in each Sample (`hosts --genes`); how many molecules each gene has across Datasets or a Collection (`genes count`) and how localized it is (`genes score`); which genes mark a structure in an ROI or, through a whole-transcriptome reference, a targeted panel's surrogate markers (`genes enrich`); gene-set over-representation of a ranked gene table with the user's own gene-set files or MSigDB collections downloaded by `genesets fetch msigdb` (`genesets ora`). Hosts are co-location within hexagons, not the same cell |
| Co-localization | [`coloc`](../cli.md#cartoagent-coloc), [`coloc calls`](../cli.md#cartoagent-coloc-calls), [`plot coloc`](../cli.md#cartoagent-plot-coloc), [`plot neighbours`](../cli.md#cartoagent-plot-neighbours) | whether two labels sit next to each other more often than chance, region by region (co-localization here: two labels in different pixels within a distance; the same pixel is never counted, so this is not the one-pixel overlap the word often means in microscopy): pairs of labels in different 2 µm pixels within each radius and in the rings between radii, against a null fitted inside 250 µm windows over the full table of labels (`-k all`; a shorter list is another null), with a 95% interval from resampling the windows (`coloc`, run `--soft` and `--hard`; formerly `coexp`, a name that still works and writes `OUT.coexp.*` as before); how much a label sits next to itself, against random labelling of the window's occupied pixels (`coloc --self`: a clumping index, never compared with the fold of two labels); calls for one focus label and how many regions repeat them (`coloc calls`; tables of several Samples as comma lists, regions of one name then called SAMPLE/REGION); the grid of partners by regions (`plot coloc`); the co-localization matrix, every label against every label at once (`coloc --contacts-table` writes `OUT.contacts.tsv`, one row per ordered pair of labels with the share of a label's neighbours that the other label is; `plot neighbours` draws it as one plain dot plot for a disk, or with `--band ring:15-30` for a ring: dot size = that share, which is a share of the row and so differs both ways, dot colour = log2 fold over chance, which is the same both ways; the diagonal is a label next to itself, coloured by its own fold, which `--contacts-table` writes against another null; the caption beside the figure says what the picture leaves out, such as how many cells have too few pairs for a reliable fold, and `--mark unsupported` draws those as empty rings with a slash). Soft labels share probability, so a disk signal can partly be decoder mixing: the ring and the hard run answer that. Choose the regions by a rule that does not use the partner |
| Cells | [`sc mex`](../cli.md#cartoagent-sc-mex) | segmented cells (or square pseudo-cells) as single-cell data: a Cell matrix and cells table per Sample, with per-cell factor counts |
| Statistics | [`markers`](../cli.md#cartoagent-markers), [`de region`](../cli.md#cartoagent-de-region), [`de samples`](../cli.md#cartoagent-de-samples), [`de genes`](../cli.md#cartoagent-de-genes), [`de cells`](../cli.md#cartoagent-de-cells), [`da samples`](../cli.md#cartoagent-da-samples), [`explained`](../cli.md#cartoagent-explained) | marker genes of each Factor; what differs within each Factor between ROIs or Samples (punkst; `de samples --method pois\|nb` runs punkst's Poisson / negative-binomial conditional DE on hexagon units with the model matrix); which genes differ between two regions of one Sample without labels (`de genes`: a spatial block test, since punkst has no label-free region test yet); cell-type DE between two groups of Samples on a `sc mex` Cell matrix (`de cells`: Wilcoxon on cells, optional edgeR / limma pseudobulk with R); how much of each Factor the Samples of each group hold (`da samples`: one Sample = one observation, 1 vs 1 refused unless `--blocks` or `--descriptive`) and whether a Factor's variation follows the donor (`--replicates-by`); how much of the change of each gene between two regions or groups of Samples the label composition explains (`explained`, no test). `de genes`, `de cells`, `da samples` and `profile distance` use the Python tests of `cartoagent/stats.py`, not punkst. Which punkst test each command runs, its defaults and when to use it: `skills/compare-conditions/reference/cartoagent/punkst-de.md` |
| Models | [`compare-models`](../cli.md#cartoagent-compare-models), [`models qc`](../cli.md#cartoagent-models-qc), [`fit prep`](../cli.md#cartoagent-fit-prep), [`fit lda`](../cli.md#cartoagent-fit-lda), [`fit transform`](../cli.md#cartoagent-fit-transform), [`fit sbatch`](../cli.md#cartoagent-fit-sbatch) | which Factor of one Model corresponds to which Factor of another; which published K to use (`models qc`: coherence, noise layers, near-duplicate factor pairs, xk and best r per Model; a region rule and a programs rule; with `--cells`, whether each step to a larger K splits Factors into separate cells or only divides the same cells; an accepted K with its reasons, or None; seed stability only with `--seed-groups`); new punkst topic-model fits from Catalog Extracts, run locally or written as a SLURM sbatch file (see [Fit sweeps](fit-sweeps.md)) |
| Alignment | [`align search`](../cli.md#cartoagent-align-search), [`align apply`](../cli.md#cartoagent-align-apply) | the rigid transform between two Samples of one tissue (for example serial sections on two platforms); ROIs moved between their frames |
| Annotation | [`annotate evidence`](../cli.md#cartoagent-annotate-evidence), [`annotate apply`](../cli.md#cartoagent-annotate-apply), [`annotate candidates`](../cli.md#cartoagent-annotate-candidates), [`annotate call`](../cli.md#cartoagent-annotate-call), [`annotate run`](../cli.md#cartoagent-annotate-run), [`annotate verify`](../cli.md#cartoagent-annotate-verify), [`annotate ingest`](../cli.md#cartoagent-annotate-ingest), [`annotate reference`](../cli.md#cartoagent-annotate-reference), [`annotate markers-ref`](../cli.md#cartoagent-annotate-markers-ref), [`annotate packets`](../cli.md#cartoagent-annotate-packets), [`annotate gate`](../cli.md#cartoagent-annotate-gate), [`annotate view`](../cli.md#cartoagent-annotate-view), [`annotate status`](../cli.md#cartoagent-annotate-status), [`annotate round`](../cli.md#cartoagent-annotate-round), [`annotate stop`](../cli.md#cartoagent-annotate-stop), [`annotate combine`](../cli.md#cartoagent-annotate-combine), [`annotate subfactorize`](../cli.md#cartoagent-annotate-subfactorize), [`names`](../cli.md#cartoagent-names) | the evidence of every label of a Layer and the annotator's prompt (`annotate evidence`; `--vet` adds per-Factor vetting checks such as stability across models and empty slots; `--reference` projects the labels onto a local single-cell Reference profile; in a Multi-sample dataset each label gets per-Sample shares and a Scope); candidate label lists per tissue (`annotate candidates`, agent or API); in API mode (opt-in, the user's ANTHROPIC_API_KEY) cartloader's exact request to the Claude API (`annotate call`), or evidence, request and apply in one go (`annotate run --api`); an annotations JSON checked against that evidence, with review tables, a local HTML report and DRAFT names (`annotate apply --names-out`); an adversarial Verifier pass that gives each Factor a Verdict and flags class disagreements (`annotate verify`, drawn by `plot verdicts`), and inherited names or verdicts read into the Labels store (`annotate ingest`); the best-matching reference cell type of each label (`annotate reference`), against a local Reference profile or one built from the CELLxGENE Census (`annotate reference build`, optional extra `census`); region and domain names from evidence packets scored against the user's Marker reference (`annotate markers-ref`, `annotate packets`), checked by the anatomy gate against an Anatomy reference (`annotate gate`, which never confirms a name); one local review page of the names, with notes saved on 127.0.0.1 (`annotate view build / serve`), and with `--regions` the regions of a Domain partition or a tissue-domains run beside the factors (map, region evidence, label history, home-check lights, compare mode); one region's outline queued as a local GeoJSON for `cartoscope stage` (`annotate view handoff`, then `handoff-done` records the Bookmark the user saved; nothing is uploaded); each name's gene support and home-check light per round, the rounds and the stop rule (`annotate status`, `annotate round`, `annotate stop`); Factors read as one (`annotate combine`) or a few programs refitted locally at a child K (`annotate subfactorize`), which mark dependent labels stale; the Names table those drafts go to, where the user approves names, and a local versioned Label release (`names release`) |
| Names and parameters | [`names`](../cli.md#cartoagent-names), [`params`](../cli.md#cartoagent-params) | a Runbook's Names tables (show; approve or reject exactly the rows the user names; check; merge; export; a Label release); its Parameter files of tuned gate values |
| Pictures | [`draw`](../cli.md#cartoagent-draw), [`plot`](../cli.md#cartoagent-plot), [`colors`](../cli.md#cartoagent-colors) | pixel-aligned maps of the tissue (`draw overlay` for several layers in one picture, such as DAPI under factors, or what a Bookmark shows; `draw hex --heat` for one Factor on one scale across Samples; `--rigid` to draw a moving Sample in a fixed Sample's frame); figures from the tables (`plot dotplot` for marker dot plots across methods, `plot panel --overview` for a locator above zoomed panels, `plot da` for per-Sample Factor shares by group, `plot composition --relative` for the relative shares (`fraction_rel`) of `composition --exclude-labels` or `--within`, `plot profile` for profiles along an Axis or across an edge, `plot table` for a chart of any result table, `plot presence` for the home check's enriched pairs); shared colour tables; `raster register` checks that DAPI or H&E sits on the transcripts |
| Figures | [`figures`](../cli.md#cartoagent-figures), [`figures compose`](../cli.md#cartoagent-figures-compose) | a page of finished panels (`figures compose`: US letter by default, `--page-size` for another, `--tag` for a tag on the page); a Runbook's print figures from its figures manifest (`figures.yaml`): status, build, record, print checks (size, fonts, text size, image resolution), assembly into pages, legends and panel letters; `plot panel --print-width-mm` lays out one panel at print size |
| CartoScope | [`cartoscope url`](../cli.md#cartoagent-cartoscope-url), [`cartoscope stage`](../cli.md#cartoagent-cartoscope-stage), [`cartoscope script`](../cli.md#cartoagent-cartoscope-script), [`cartoscope serve`](../cli.md#cartoagent-cartoscope-serve) | the Launch URL of a Sample; ROI upload sets and Playwright scripts for the user's own browser: a review session, approved factor names uploaded as aliases (`script alias-upload`), and a Bookmark save (`script save-bookmark`: each one needs the user's approval, always Unlisted); see [Driving CartoScope in the browser](cartoscope-browser.md) |
| Bookmark files | [`bookmark write`](../cli.md#cartoagent-bookmark-write), [`bookmark check`](../cli.md#cartoagent-bookmark-check), [`bookmark read`](../cli.md#cartoagent-bookmark-read), [`bookmark script`](../cli.md#cartoagent-bookmark-script) | a CartoScope Bookmark kept as a file, with no browser and no account: written from a settings file, checked against the analysis (same Dataset, layers and links of the Catalog, ROIs, names and colours), read back into ROI files and settings, and opened or downloaded in CartoScope by Playwright steps; see [Driving CartoScope in the browser](cartoscope-browser.md#bookmark-files) |
| Summary | [`report`](../cli.md#cartoagent-report) | a local, self-contained HTML report of one round of findings |

Two rules hold for every family:

- **Report coverage.** A molecule that a Layer does not label is *missing*, not a Factor. `composition`,
  `crosstab` and `sankey` report coverage next to every fraction, and every write-up should too.
- **Factor names are drafts.** Names from a Catalog are AI-generated. Show them as DRAFT until the user approves
  them. Approved names go in the Runbook's Names table (`names approve`, run only on the user's word), and every
  command then shows them in place of the Catalog's.

## A typical chain

This chain looks at the `igan` Sample of a kidney Multi-sample dataset. It writes into a Runbook
(`personal/<name>/common/01-first-look/cache/…`, run in the Workspace: the working folder of a common group, made
with `cartoagent notebook new --common first-look --runbook <name>`), so its outputs, provenance and Aliases stay together. `D`, `M` and `O` are
shell variables for brevity; `M` is the full address of the Dataset's Catalog.

```bash
M=s3://cartostore/data/batch=2026_07/xenium-human-kidney-igan-healthy-multisample-20260717/multi-catalog.yaml
D="-d $M -s igan"
O=personal/kidney-igan-first-look/common/01-first-look/cache

# 1. describe: Models (with their family), Layers, Factors
cartoagent info $D
cartoagent info $D --factors t12-f24

# 2. regions: two boxes from coordinates (µm), structures detected inside a box, then an overview to review
cartoagent roi make --rect 800 3800 1100 4100 --name boxA -o $O/roi/boxA
cartoagent roi make --rect 800 5000 1100 5300 --name boxB -o $O/roi/boxB
cartoagent roi detect $D --layer t12-f24 -k 3 --bbox 500,3500,1500,4500 -o $O/roi/cand
cartoagent roi show $D --roi $O/roi/boxA.geojson --roi $O/roi/boxB.geojson --layer t12-f24 -o $O/roi/ab

# 3. what is there: composition of a decode Layer and a cell Layer, and how the two relate
cartoagent composition $D --roi $O/roi/boxA.geojson --roi $O/roi/boxB.geojson \
    --layers t12-f24,xeniumranger-cell -o $O/comp/ab
cartoagent crosstab $D --roi $O/roi/boxA.geojson --a xeniumranger-cell --b t12-f24 -o $O/comp/a
cartoagent plot composition $O/comp/ab.composition.tsv -o $O/comp/ab

# 4. maps of the same ROI, pixel aligned so they overlay
cartoagent draw factors $D --roi $O/roi/boxA.geojson --layers t12-f24,xeniumranger-cell -o $O/maps/a

# 5. statistics from punkst: markers within an ROI, DE within each Factor between ROIs and between Samples
cartoagent markers $D --roi $O/roi/boxA.geojson --layer t12-f24 -o $O/de/a
cartoagent de region $D -r $O/roi/boxA.geojson -r $O/roi/boxB.geojson --layer t12-f24 -o $O/de/a_vs_b
cartoagent de samples -d $M -r $O/roi/boxA.geojson --layer t12-f24 -o $O/de/igan_vs_nondiseased

# 6. the Report of this round: its notebook and its words once, then the page
cartoagent notebook new --report --runbook kidney-igan-first-look
cartoagent report export --runbook kidney-igan-first-look
```

Step 6 needs the tables and images it cites to be made by steps of a notebook, in a `results/` folder
([Working with notebooks](notebooks.md#the-report)). With no Runbook, write a `report.yaml` instead:
`cartoagent report init`, `report check`, `report build`. In a Runbook that has notebooks these two write
nothing: its Report is written only by `report export`.

The boxes, Factor ids and Layers above only show the shape of a chain. Read the real ones from `info`, and let
the user choose the Model, the Factors and the regions: those are scientific decisions. Complete chains, with
the reasons for each choice and their Reports, are in the Public Runbooks (see *Runbooks* on this site).

## Change how a figure looks

Every command that draws a figure (`plot`, `sankey`, `draw`, `figures compose`) accepts a **figure spec**: a small
YAML file of option values, and of new wording for text drawn on the figure. You never need a different command
to change a size, a colour title or a label.

```yaml
cartoagent-spec: 1
all:                    # every figure command that has the option
  font-size: 7
  dpi: 600
plot coloc:             # one command, as you type it
  color-title: "log2 fold"
  texts:
    - {match: "R1", text: "R1 (masseter)"}
```

```bash
cartoagent spec keys "plot coloc" --grep title      # the options a spec may set for this command
cartoagent plot coloc OUT.calls.tsv --spec look.yaml -o OUT
cartoagent plot coloc OUT.calls.tsv --set font-size=7 --text 'R1=Region 1' -o OUT
cartoagent plot coloc OUT.calls.tsv --list-texts -o OUT   # draws, and lists every text on the figure
cartoagent plot coloc OUT.calls.tsv --spec look.yaml --dump-spec -   # shows the options, draws nothing
cartoagent spec check look.yaml --for "plot coloc"
```

A key is the name of an option without the dashes, so `--help` of the command is the list of keys. If two
sources give one option, the later wins in this order: the default, the spec files in the order given, `--set`, and
an option typed on the command line. A spec cannot set the input files, `--out`, the Dataset or Sample, an option
the command cannot run without, or the global options. Rewording changes drawn text only; it must match a text on
the figure, cannot be empty, and where the layout is worked out before drawing it is not made again (a warning
says so), so look at the figure afterwards. Where an option sets the text (`--title`, `--color-title`), use the
option. A row or column name takes a new text only, not a size or colour. Maps and page letters drawn pixel by pixel
have no text to reword. In a notebook step, give `spec="look.yaml"`, `set={"font-size": 7}` or
`text={"R1": "Region 1"}`. What a spec changed is written into the figure's record (`params.spec`), and, for
`plot coloc` and `plot neighbours`, into a paragraph at the end of the caption file.

A page of finished panels (`figures compose`) is US letter unless `--page-size` names another one, or a width is given.
What every page of a Runbook shares goes in the same kind of file:

```yaml
cartoagent-spec: 1
figures compose:
  page-size: letter
  margin-mm: "6,top=3"
  panel-size: own
  letter-place: corner
  format: png,pdf
  pdf: vector
```

`--tag` writes a text of one or more lines (`\n` starts a new line) in a box at a corner of the page. `tag-style` sets
its size, font, colours, fill, border and place. A text that does not fit a width or height you gave stops the command
with the size it needs.

## A chart of any result table

`cartoagent plot table KIND TABLE` draws a table that already holds its numbers: bars, lines, forest, heatmap, volcano,
box, violin, ridge, upset, scatter, or points (a dot per replicate with the median). The options name the columns.

```bash
cartoagent plot table points OUT.edge.compare.tsv --label K --value log2_ratio --where zone_a=in \
    --layer LAYER -d DS --vline 0 --show-n -o OUT
cartoagent plot table scatter OUT.explained.genes.tsv --x log2fc --y log2fc_predicted --size molecules \
    --label gene --where layer=LAYER --diagonal -o OUT
```

`--where COL=V,V` keeps rows; `--layer` says that the labels are label numbers of that layer, which gives them its names
and colours. Nothing is tested here. One chart per run: `figures compose` joins them.

## Labels across an edge

`profile edge` measures the shares of labels by the signed distance from the outline of structures (nuclei, a tumour
border, a drawn region): negative inside, positive outside. A chain from the platform's nucleus outlines:

```bash
cartoagent roi from-cells -d DS --boundaries NUCLEI.parquet --cell-model CELL_MODEL -r ROIS.geojson \
    --margin 20 --one-file -o OUT
cartoagent profile edge -d DS --structure-file OUT.rois.geojson -l MODEL -r ROIS.geojson \
    --bins=-3:16:1 --zones in=-3:0,rim=1:4 --compare in/rim -o OUT
cartoagent plot profile OUT.edge.tsv -d DS -k MODEL:9,16 --median -o OUT
cartoagent plot table points OUT.edge.compare.tsv --label K --value log2_ratio --where zone_a=in \
    --layer MODEL -d DS --vline 0 --show-n -o OUT
```

Give the same regions (`-r`) to the first two lines. The numbers in `--bins` and `--zones` are examples. Look at the
check map `OUT.edge.map*.png` first: it shows the structures and the distances that were measured. A structure can
also be made from the cells of one cluster (`--structure-labels`); its rule has no default values, so give them or a
Parameter file. The structures are written as `OUT.edge.structure.geojson`: correct them by hand and give the file
back with `--structure-file`. Absolute shares (of all labels) are always written; `--exclude-labels` or `--within`
adds the relative ones beside them. These are sums only, with no test.

## How much the composition explains

`explained` asks how much of the change of each gene between two regions, or two groups of Samples, the label
composition explains: it predicts each gene from the label shares alone and compares the predicted log2 change with
the real one. The tables come from `pseudobulk --samples` ([below](#chosen-molecules-parts-of-a-region-several-samples)):

```bash
cartoagent pseudobulk -d DS --samples S1,S2,S3 --roi A.geojson --roi B.geojson -l LAYER -o OUT
cartoagent explained --layer 'programs=OUT.{sample}.{region}.pseudobulk.tsv' --samples S1,S2,S3 \
    --contrast A,B --min-molecules 10 -o OUT
cartoagent plot table scatter OUT.explained.genes.tsv --x log2fc --y log2fc_predicted --size molecules \
    --label gene --max-labels 6 --where layer=programs --where contrast=A_vs_B --diagonal -o OUT
```

Here the two ROIs are named A and B, which fill `{region}`. For groups of Samples, give `--sample-sheet` and
`--group-by` instead of regions. `--min-molecules` has no default
(10 is an example). Read the log2 change that is left first: *explained* is squared, so half of a change left reads
as 75 %. It describes; no test is made.

## Chosen molecules, parts of a region, several Samples

`composition`, `crosstab` and `pseudobulk` share these options:

- `--mask LAYER:K,K` keeps the molecules whose top label in a layer is one of those named, `--mask-not` leaves them out.
  Every total, share and coverage is then over the kept molecules.
- `--by COLUMN[:CUT,CUT]` splits every region by a property of the molecule (`in_cell`, `gene`, or a further column of a
  Run directory's molecule table). The table gets the columns `region`, `by` and `part`; the parts add up to the region.
- `--samples A,B` or `all` runs several Samples of a Multi-sample dataset. `composition` and `crosstab` put their rows
  into one table (column `sample`), `pseudobulk` writes `OUT.<sample>.pseudobulk.tsv`, with several ROIs
  `OUT.<sample>.<roi>.pseudobulk.tsv`. `--sample-fields` adds columns of the Sample sheet; `--pool-samples NAME` adds the
  Samples up into one.
- `composition --exclude-labels LAYER:K,K` or `--within LAYER:K,K` adds the column `fraction_rel`, the share after some
  labels are left out or among a few, and `fraction_rel_of`, which says what it is a share of. `fraction` stays the share
  of all labelled mass.
- `composition --list-min SHARE` writes `OUT.lists.tsv`, the labels above that share, which `--rows` and `--cols` of
  the figures read (`@OUT.lists.tsv:NAME`).
- `--pool` (one region of all ROIs) and `--pool-samples` count a molecule that lies in several ROIs of one Sample once.
  `--count-overlaps` counts it once in every ROI that holds it, so that the counts are the sum over the ROIs; this is
  what `crosstab --samples --pool-samples` did before 2026-12-30. When ROIs overlap, a warning and the Record (`overlap`
  in the notes) say how many molecules lie in more than one ROI (or, where punkst sums the ROIs itself, what area) and
  how they were counted.

With `--mask`, `--mask-not` or `--by`, in `composition --pool` and `--pool-samples`, in `pseudobulk --pool-samples` and
in `profile edge`, the molecules inside a hole of an ROI are left out on every route. Other reads of the molecule table
still count them ([below](#sums-inside-rois-made-before-2026-12-02)). With `--bbox` the holes of a region are not kept,
on any route.

## Habits that keep a chain cheap and honest

- **Start small.** An ROI or `--bbox` reads only the tiles it needs. On a remote Catalog the whole Sample streams
  the full genes PMTiles the first time ([Datasets and Catalogs](../concepts/datasets.md#the-extract-cache)).
- **Know the route.** On a local Run directory `--source auto` reads its FICTURE2 output, which is faster;
  add `--source pmtiles` when a number must match the public copy. The provenance says which route a result took
  ([Which input allows what](../concepts/datasets.md#which-input-allows-what)).
- **Reuse ROIs.** Extracts are cached by Dataset and ROI shape. A second command on the same ROI does not read the
  Catalog again, even from another Runbook.
- **See and clear the cache.** `cartoagent workspace cache` lists the cached extracts of each Dataset with their
  sizes; `-d DATASET` goes region by region, and `--clear DATASET` removes them (`--dry-run` shows what would go).
  `extract --extra-columns A,B` keeps further columns of the platform's molecule table.
- **Plan with `--dry-run`.** It prints the tool commands without running them, which is useful for showing the
  user a plan.
- **Parse with `--json`.** It prints one JSON object. Exit code 3 means "ask the user" and comes with `choices`
  (which Sample, which Model, …); see the [CLI contract](../reference/cli-contract.md).
- **Keep the provenance.** Every output has a `.provenance.json` with the exact command and tool calls. A Runbook's
  notebooks repeat the chain from the Catalogs: a command whose result is used again is copied into a notebook
  cell ([Working with notebooks](notebooks.md)).
- **Look before you report.** Open every PNG you produce, and check every number against its TSV.

## Sums inside ROIs made before 2026-12-02

`composition`, `pseudobulk`, `markers --roi` and `crosstab` now let punkst sum the molecules of an ROI itself when
the layers are decode layers of the Catalog's genes PMTiles (`punkst tiles2rois`, and for two layers `punkst tile-op
--prob-dot --prob-dot-paired`; punkst v0.1.6). No molecule table is extracted for them, and the Record says so
(`params.method`). punkst decides which molecules are inside an ROI: the corners and the molecules are placed on a
0.01 µm grid, a molecule on the outline is inside, and a hole is left out. This count is correct. The molecule table
(`export-pmtiles`), which every other case still reads (`--from-molecules`, `--groups`, `--hard` for `crosstab`, a
`-cell` layer, punkst older than v0.1.6), reads the outer outline of an ROI only and places the molecules on a
0.1 µm grid. So for an ROI with a hole, a count made before 2026-12-02 or from the molecule table also counts the
molecules inside the hole, which is wrong: in one real ROI 31,845 molecules against the correct 27,689. Count such
an ROI again with punkst v0.1.6 and decode layers, without the options above. For an ROI without a hole the two counts differ only by a few molecules on the
outline: 41 of 56,365 and 63 of 66,280 molecules in two 300 × 250 µm regions of the public IgAN kidney Dataset,
with shares equal to three digits and the same top factors. `crosstab` also writes punkst's log2 fold change
(`log2fc`: log2 of observed over expected) beside `log10p`; a table written before 2026-12-03 calls the same
column `log2or`. A pseudobulk of an ROI that `markers` cached before 2026-12-03 for a decode layer on the pmtiles
Route has no counting method recorded and is made again; a cache that could only come from the molecule table (the
whole Sample of `--rest`, a `-cell` layer, a Run directory) is kept.

## Results from hexagons made before 2026-11-30

Commands that read a model's hexagons from the Catalog (`roi from-hex`, `draw hex`, `domains partition`, `hosts`,
`sections detect` with the hex source, `models qc`, `extract --hex`, `fit prep`, `roi detect --shape window`,
`roi make --ring --within-layer`, `profile axis-options`, `align search --source hex`, `da samples --blocks`,
`annotate ... --vet`) now count every hexagon once, at the centre the file stores for it. Results made before
2026-11-30 can differ slightly from a new run, for two reasons:

- **A few hexagons were missing or misplaced.** A hexagon that crosses a tile edge is stored as several pieces.
  The earlier reading joined pieces with the same values, and so also joined touching hexagons that had the same
  values (one factor at posterior 1) into one row between them. On the public IgAN kidney Dataset this was 22 of
  25,726 hexagons at K = 48 and 73 of 8,287 in a 2 mm box at K = 24. Counts, shares and areas move by that much.
  `roi from-hex` refused such a region ("not one hexagon lattice") and `sections detect` fell back to a coarser
  outline; both now work on the hexagons.
- **Every centre moved by up to 0.02 µm.** The earlier centre was computed from the drawn outline. Most numbers do
  not change. Steps that depend on which side of a line a centre falls can: a few pixels at hexagon edges in
  `draw hex`, a few molecules between two hexagons in `fit prep`, the hexagons of a window in `roi detect`, and in
  `domains partition` the neighbours of hexagons at the edge of the tissue or of the ROI, which can move domain
  borders there.

The fic Route (a local Run directory) did not change. To make an old result again, run its command again: the
cache keeps the new table under a new name and never reuses the old one.

## Which skill drives which family

With an agent, the skills chain these commands and stop where a decision is yours. The core skill
`skills/cartoagent/SKILL.md` routes each type of request:

| Request | Skill |
|---|---|
| find a Dataset; pick a Sample, Model or Layer | `skills/find-datasets/SKILL.md` |
| make, detect or choose ROIs | `skills/define-regions/SKILL.md` |
| maps of Factors, genes, cells, rasters | `skills/spatial-maps/SKILL.md` (commands: `reference/cartoagent.md`) |
| what a Factor is; which Factor carries a biology | `skills/characterize-programs/SKILL.md` |
| Layers compared in the same ROIs | `skills/compare-annotations/reference/cartoagent.md` |
| ROI vs ROI, Sample vs Sample, DE | `skills/compare-conditions/SKILL.md` |
| how much of a gene change the composition explains (`explained`) | `skills/compare-conditions/SKILL.md` |
| labels or genes along an axis, by distance to a structure, across an edge | `skills/gradient-profiles/SKILL.md` |
| name every label of a Layer at once | `skills/annotate-factors/SKILL.md` |
| name tissue regions, domains and the factors behind them, round by round | `skills/spatial-annotation/SKILL.md` |
| tissue domains of a Sample | `skills/tissue-domains/SKILL.md` |
| Tissue sections on a slide | `skills/section-identification/SKILL.md` |
| a marker-gene dot plot | `skills/marker-dotplot/SKILL.md` |
| a CartoScope view kept as a Bookmark file | `skills/cartoscope-bookmark/SKILL.md` |
| Visium HD and SpaceRanger Datasets | `skills/visium-hd/SKILL.md` |
| which tissues have Datasets on several technologies | `skills/catalog-survey/SKILL.md` |
| the same regions on several technologies in one figure | `skills/cross-platform-benchmark/SKILL.md` |
| how far marker molecules spread beyond their structure | `skills/boundary-spread/SKILL.md` |
| Factors matched across Models, Datasets or platforms | `skills/compare-models/SKILL.md` |
| the local HTML Summary | `skills/session-report/SKILL.md` |
| print figures, panel letters, figure legends; display items rebuilt without an agent | `skills/display-items/SKILL.md` |
| CartoScope itself in the user's browser | `skills/cartoscope-roi-geojson/SKILL.md`, `skills/cartoscope-burst-draw/SKILL.md` |
| a Help video of CartoScope from a Step file | `skills/cartoscope-video/SKILL.md` |
| a likely CartoScope bug written up as a local note | `skills/cartoscope-bug-report/SKILL.md` |
| cells or regions checked by eye in CartoScope | `skills/define-regions/SKILL.md` (per-cell review) |
