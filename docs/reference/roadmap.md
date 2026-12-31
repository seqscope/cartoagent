# Roadmap

cartoagent brings together earlier analysis code that is not distributed: CartoScope browser tools and analysis
scripts by Changhee Lee, and an earlier FICTURE2 analysis toolkit by the same author as cartoagent. It is built in
tiers; each tier ends usable,
with tests and docs.

## Tier 0: scaffold (done)

- Package, `cartoagent` CLI with auto-discovered commands, exit codes, `--json`, provenance
- `extern/` submodules (punkst, pmpoint, spatula), go-pmtiles installer, `scripts/setup.sh`, `scripts/build-tools.sh`
- Dockerfile (amd64 + arm64; CLI and Lambda entrypoints), smoke test, Lambda local test
- Docs site with generated glossary, CLI reference, skill and runbook pages, published at
  [seqscope.github.io/cartoagent](https://seqscope.github.io/cartoagent/)
- `cartoagent doctor`, `runbook new/list/check/promote/transcript` (`private init/status` later became Workspaces with `repo list`, `runbook share|commit`: private work lives in the Workspace, outside the checkout)
- Skills: `cartoagent` (core rules) and `runbooks`

## Tier 1: the analysis core on Catalogs (from the earlier toolkit)

**Landed, with tests.** Every command reads Catalogs in place: an Alias, a local Catalog, a URL or a CartoStore
id ([Datasets and Catalogs](../concepts/datasets.md)). The commands are grouped by family in the
[Analysis commands](../guides/analysis-commands.md) guide.

- Commands:
  - `datasets search / show / collections` (the CartoStore index, cached for 24 h)
  - `info`, `roi make / detect / show`, `extract`, `raster show / crop`
  - `composition`, `crosstab`, `pseudobulk`, `markers`, `groups`, `sankey`
  - `de region`, `de samples` (punkst conditional DE); later `de genes` (label-free gene DE between regions,
    landed) and `de samples --method pois|nb` (landed)
  - `compare-models`
  - `draw`, `plot`, `colors`
  - `report` (local HTML Summary)
- Glossary terms the commands rely on: Model, Factor, Layer, Cell model, ROI, Extract
- Docs: [Datasets and Catalogs](../concepts/datasets.md), [Analysis commands](../guides/analysis-commands.md), a
  first session in [Getting started](../getting-started.md)
- Skills: find-datasets, define-regions, spatial-maps, characterize-programs, compare-annotations,
  compare-conditions, compare-models, session-report (the core skill routes to them)
- Runbook pages: the Front page, the Prompt page and the Report, written by cartoagent from `runbook.yaml`,
  `prompts/` and `summary/claims.yaml` (checked by `cartoagent runbook check`)
- Public Runbooks: [compare-models-kidney](../runbooks/compare-models-kidney/index.html) (three models of one kidney
  section on glomeruli and an immune infiltrate)

**Deferred to later tiers.** These parts of the earlier toolkit were not ported in Tier 1:

| Earlier toolkit | What | Now planned for |
|---|---|---|
| `annotate` (`candidates`, `evidence`, `apply`), skill `annotate-factors` | annotating every Factor of a Layer | `annotate evidence / apply / candidates / call / run` landed (agent mode by default, API mode opt-in); the skill Tier 3 |
| `sc mex`, `de cells` | segmented cells as single-cell data; Wilcoxon and pseudobulk edgeR / limma DE | both landed (`de cells`: Wilcoxon in Python, R methods optional through an Rscript you provide) |
| `de pois` | Sample vs Sample per Factor with a Poisson (or NB) model on hexagons | landed as a punkst rewire: `de samples --method pois\|nb` (punkst multi-conditional-de-pois / -nb on hexagon units from the model matrix) |
| `profile`, `plot profile`, skill `gradient-profiles` | gradient profiles along an axis | `profile axis`, `plot profile`, `profile distance / meta / band / axis-options / axis-pick` landed; the skill `gradient-profiles` landed |
| skills `display-items`, `visium-hd`, `register-dataset` | figure packaging, Visium HD specifics, deploying a Dataset | `display-items` landed (`figures`, `plot panel --print-width-mm`); `visium-hd` landed; `register-dataset` Tier 4 (the deploy guides landed) |
| `align.py` (`Rigid`, `search_rigid`) | rigid alignment of serial sections | landed (foundations): `align search / apply` |
| skill scripts `resolution_summary.py` (compare-annotations) and a composition-shift script (compare-conditions) | per-ROI resolution summaries (effective number of labels, label splits) from composition and crosstab tables; per-Factor composition fold changes between two conditions | the composition-shift script: landed as `da samples --descriptive`; `resolution_summary.py`: landed as a compare-annotations skill script (`skills/compare-annotations/reference/cartoagent/`) |
| the `fic` route (raw FICTURE2 outputs) | reading a fit's local binary outputs | first left out; landed later as the fic route of a local Run directory ([below](#the-local-ficture2-route-landed)) |

## Foundations for Tiers 2 and 3 (landed)

The shared pieces the Tier 2 and Tier 3 ports build on, with tests:

- Subcommand plugins: a group (`plot`, `roi`, `de`, `draw`, `annotate`, `notebook`, `figures`, `profile`) loads one file per extra subcommand
  from `commands/_<group>/` ([CLI contract](cli-contract.md#subcommand-plugins))
- Names tables applied by every command (runbook.yaml `names:`, `--names`, `--draft-names`); `names show /
  approve / reject / check / export / merge`; the Labels store with build keys; `runbook check` validates
  `names/`
- Parameter files: `--params`, `params show / init`; tuned gate values have no code default
  ([Threshold flags](cli-contract.md#threshold-flags))
- `cartoagent/stats.py`: the Python statistical tests punkst lacks, in one module
- Hexagon lattices (`hexgrid.py`): exact region outlines, coordinate joins, punkst fit-prep files
- cartloader's factor-annotation scheme (`annotate/scheme.py`), checked against golden files
- `sc mex`: cells (or square pseudo-cells) as single-cell data (10x MEX)
- `align search / apply`: rigid alignment of two Samples of one tissue

## Tier 2: the CartoScope tools, headless and in the browser (done)

- Headless:
  - ROI converters (landed: browser downloads and Playwright results, rings, fixed-size fields, `roi pack`,
    `roi concordance`)
  - Conditional = `pseudobulk --hard --long` (roi1Count / roi2Count, argmax rule measured 2086/2090) plus
    `de region` or `markers --compare` for fold and p-value (landed;
    skills/compare-conditions/reference/cartoagent/cartoscope-conditional.md)
  - crosstab pooling across Samples (`crosstab --samples --pool-samples`), segmentation metrics (`composition
    --seg-metrics`), class evidence (`composition --top-factors N --with-genes`) and the `--genes` molecule filter
    (landed)
  - marker shares and the marker ceiling (landed: `composition --gene-sets`, `marker-ceiling`, `plot
    marker-shares`, `plot ceiling`), the multi-method marker dot plot (landed: `plot dotplot`)
  - map figures (landed: `plot panel --overview / --same-scale`, `draw hex --heat`, `draw --rigid`, `raster
    register`)
  - hex outlines, XR boundaries (landed: `roi from-hex`, `roi from-cells`)
  - section identification (landed: `sections detect / pin / catalog`, skill `section-identification`)
  - per-cell ROI payloads, collaborator export (landed: `roi review build / merge`, `roi export`)
  - CartoScope dataset and gallery links as Dataset references, Expansion factors, Sample sheets (landed)
  - genes_all completeness and decode-label checks (landed: `info --check-genes-all`)
- Browser:
  - browser modules `cartoagent/js/cartoscope/` (fiber, ui, roi_io, flows, burst; burst draw on the exact
    Web-Mercator transform) and `cartoagent cartoscope url / stage / script / serve` (landed; not yet checked live)
  - skills `cartoscope-roi-geojson` and `cartoscope-burst-draw`, shared with cartoagent-lite since 2026-11-30 (the
    earlier `cartoscope-browser` and `review-in-cartoscope` were retired) and `cartoscope script alias-upload` (landed); live re-validation on main.cartoscope.app still
    open (`skills/cartoscope-roi-geojson/reference/cartoagent/compat.md` lists every row as `main: pending`)
  - AppSync bookmark read (landed, opt-in: `roi from-bookmark`)
  - browser Compare > Conditional is not ported: use `de region`
- Runbook: section identification

## Tier 3: the factor-analysis plane, starting from Catalog extracts (done)

- Factor annotation and vetting (the earlier `annotate`, skill annotate-factors; `annotate evidence` with its spatial
  additions, `annotate apply`, `annotate candidates`, API mode `annotate call / run --api`, and the vetting evidence
  `annotate evidence --vet` landed; the verify pass landed: `annotate verify` (agent and API modes, `--merge`,
  `--inherited`), `annotate ingest` (`--from catalog|NAMES.tsv|VERDICTS.tsv`, `--audit`), `plot verdicts` (`--vs
  annotator|inherited`); `annotate reference` (a single-cell Reference profile from a local TSV or built from the
  CELLxGENE Census with `annotate reference build`) and the multi-sample evidence (per-Sample shares, Scope) landed; the Marker reference loop landed:
  `annotate markers-ref`, `annotate packets` and `packets merge`, the anatomy gate `annotate gate`; the earlier
  review site landed as `annotate view build | serve` (one local page: queue by doubt, factor cards with the
  Verifier's issue quoted, lift-only genes, neighbours as links, maps as lossless WebP, local probes, presence by
  Sample; notes saved on 127.0.0.1 and merged with `names merge --labels VIEW_DIR/notes.json`); the naming rounds
  landed: `annotate status / round / stop / combine / subfactorize`, `names release`, `plot presence`; the skill
  `annotate-factors` landed; the spatial-annotation loop landed: annotview's region panels as `annotate view build
  --regions` (the regions of a Domain partition or a finished tissue-domains run: map, region evidence, label
  history, home-check lights, compare mode and alluvials) with the local CartoScope hand-off queue (`annotate view
  handoff / handoff-done`), and the skill `annotate-regions` (since 2026-12-02 the shared skill `spatial-annotation`); `annotate packets`, `annotate gate` and `names release`
  read a tissue-domains run's stable Tissue regions and its small and rescued program domains (`--regions RUN`),
  with the ids and key `annotate view build` records
- Model choice among published K (landed: `models qc`, from the earlier ksuggest and ksel scripts: region
  and programs K rules, the step rule on segmented cells with its 27-setting sensitivity)
- Quality checks (landed: `qc nuclear`, `qc artefact`)
- Segmented cells as single-cell data (the earlier `sc mex`, `de cells`: landed)
- Tissue domains (landed: `domains partition / tree / compose / subfloor`; library modules landed with tests:
  domain kit, peel, thin tier, home check, tree regions (`cartoagent/tissue/`); the resumable `tissue-domains`
  pipeline command (landed: `init / dry-run / run / status`, peel or tree route; command line only); its figures
  (`tissue-domains figures`) and the `tissue-domains` skill landed. Changes against the earlier code: NO-CLEAN-CUT exits 0
  with `outcome: NO-CLEAN-CUT` (it exited 3 there); `floor_descent` and `kit_nn_run_wide` are part of the kit stage's key; the a23 / a24 / presence_rule
  switches are gone, the home check is always presence rule v1)
- Local punkst fits from Catalog Extracts (landed: `fit prep / lda / transform / sbatch`)
- Sample-level statistics (landed: `da samples`, `samples profile`, `plot da`), gene statistics (landed: `hosts`,
  `genes count / score / enrich`, `genesets ora`; reference data downloads landed: `annotate reference build`
  (CELLxGENE Census, optional extra `census`) and `genesets fetch msigdb`), gradient profiles along an Axis (landed: `profile axis`,
  `plot profile`), distance-to-structure gradients and curved bands (landed: `profile distance / meta / band`)
- Python statistics module: tests punkst lacks (hypergeometric gene-set tail, Poisson count tail, label-free
  region DE (`de genes`: quasi-Poisson block test, pooled binomial beside it), distance trends and their
  meta-analysis), each a candidate to move into punkst (statistical tests come from punkst first)
- Guide: fit sweeps (SLURM) (landed)
- Runbook: tissue domains on the mouse pup

## Not ported, and why

Tiers 2 and 3 are complete apart from these items:

| Item | Source | Why |
|---|---|---|
| `--source bin\|tsv\|tiled` and `--remote` | earlier toolkit | one `--source auto\|pmtiles\|fic` replaces them, and the input decides the Access mode ([CartoScope equivalents](cartoscope-equivalents.md#options-the-earlier-toolkit-had-that-cartoagent-does-not)) |
| `extra_decodes`, `extra_layers` (another run's decode or a TSV labelling, from a spec file) | earlier toolkit | deferred: a Run directory exposes every decode of its own run, nothing else |
| `--datasets`, `report init --use-case` | earlier toolkit | replaced by Catalogs, Aliases and Runbooks |
| `de pois --nb`, `de pois --hex`, `draw raster --model` | earlier toolkit | `de samples --method nb`, `de samples --method pois --source fic` (the Run directory's hexagons, when `--hex-size` equals their width), and `draw raster --raster` |
| `annotate apply --require-verified` | the port plan | deliberately not added: `annotate verify --merge` writes the verdicts into the Labels store instead |
| browser Compare > Conditional | earlier code | use `de region` (punkst conditional DE) |
| the K_low consensus of annotview's region evidence, and its `join_min` / `layer_min` / `spec_share_min` profile keys | earlier code | the review page reads one Model (the Labels store's), and its joins are strict: every row must land |
| the tissue pipeline's a23 / a24 / presence_rule switches | earlier code | the home check always uses presence rule v1 |

Known gaps in what landed:

- The CartoScope browser modules have not been checked live on main.cartoscope.app
  (`skills/cartoscope-roi-geojson/reference/cartoagent/compat.md` lists every row as `main: pending`).

## The local FICTURE2 route (landed)

A local cartloader Run directory can be named as a Dataset, and the input decides what is possible
([Which input allows what](../concepts/datasets.md#which-input-allows-what)):

- Access modes `remote`, `local-run`, `local-catalog` and `local-fic`, reported by `info --json` (`mode`, `access`,
  `capabilities`); all five `-d` forms of a Run directory open the same Dataset
- `--source auto|pmtiles|fic` on every command that reads molecules, decodes, hexagons or cells (`auto` takes the
  fic route when the Run directory has the files; `pmtiles` reproduces the public numbers), except
  `align search` and `sections detect`, whose own `--source` names the input kind (molecules or hexagons; hex:, cells:, raster:, npz:), read on the `auto` route and record the route taken; every decode in the Run directory is a Layer
- Fast paths on the fic route: punkst `tile-op` extracts and merges, `--prob-dot` composition, `draw-pixel-factors` / `draw-pixel-features` on the Run directory's files, `de region` / `de samples`
  on `--anno` inputs, the Run directory's hexagons for `de samples --method pois|nb` and `fit prep`, `sc mex` from
  its cell × gene table; `composition --from-molecules` is back for the fic route
- Public copies: a local Dataset opens in CartoScope only through a verified public copy (id, Models, bbox,
  checksum, and the model tables value by value when the browser is asked for); local-only Layers are refused
  there
- A provenance record of the Dataset in every output (`inputs.dataset`: Access mode, Catalog, route, FICTURE2 files
  read with fingerprints, public copy)
- Runbook Aliases with `local:` and `public:`; Promotion requires `public:`
- AWS Lambda never takes the fic route

Known gaps: `align search` and `sections detect` have no route choice (their `--source` is the input kind; they
read on the `auto` route and record it); without the Bookmark read configured, `cartoscope script alias-upload` cannot check that a Bookmark shows the same Dataset and
asks you to confirm it on the page.

## Notebooks and the interactive map

Landed:

- The analysis of a Runbook as notebooks: `notebook new / run / status / show / graph / backup`, the cell helper
  `cartoagent.nb`, the run file beside each notebook, and the status with its seven categories
  ([Working with notebooks](../guides/notebooks.md), [reference](notebooks.md)).
- Display items as notebooks: `figures add IMAGE`, `figures add --item`, `figures verify`, `figures accept`,
  `figures collect` ([Reproducible display items](../guides/reproducible-display-items.md)).
- `runbook new` creates the notebook layout; a Runbook of the earlier layout (`run.sh`) keeps working.
- The public Runbook compare-models-kidney, converted to notebooks.
- The interactive map in JupyterLab for image layers, cells and outlines, with tiles from a public bucket or
  from local files, and a one-file HTML page ([The interactive map](../guides/interactive-map.md)).
- The Report: the Report notebook (`notebook new --report`) with its cells for numbers, figures, flows, tables
  and claims; the words in `summary/claims.yaml`; `report export`, which always writes the Report, prints
  what changed and warns when something behind the Report is not in order; `report convert`, from `report.yaml`
  ([Working with notebooks](../guides/notebooks.md#the-report), [reference](notebooks.md#the-report)). The
  `report.yaml` route (`report init / check / build`) stays for a page with no Runbook and for a Runbook of the
  earlier layout.

Not built yet:

- A record for code typed straight into a cell, so that its results could be display items. Until then the
  Report marks a figure or table such code made, and a hand edit of such a file is not found.
- Maps coloured by label (factors, hexagons) and molecules or genes on the interactive map.
- A command that converts a Runbook of the earlier layout.

## cartoagent-lite as the base (landed)

[cartoagent-lite](https://github.com/seqscope/cartoagent-lite) is the `lite/` submodule. Code both packages need is
kept there once and imported by cartoagent (`cartoagent/lite.py`), and the skills both have are kept there and copied
into `skills/` (`make skills`). cartoagent-lite also runs with no install, for example as a plugin in Claude on the
web; its own guide is at [seqscope.github.io/cartoagent-lite-docs](https://seqscope.github.io/cartoagent-lite-docs/).

- Shared code: region detection and the ROI writers, the counts inside regions (composition, crosstab, pseudobulk,
  with punkst's own sums per ROI), maps and overlays, the dot plot, Sample-level tables and tests, the K rules of
  `models qc`, coloc, hosts, axis and distance profiles, the annotation scheme and the naming loop, tissue domains,
  sections and Bookmark files ([Repository layout](repository.md) names each module)
- Shared skills: 20 of them, from find-datasets and define-regions to the naming loop, tissue domains,
  catalog-survey, cross-platform-benchmark and boundary-spread

Analyses added on 2026-12-30:

- `profile edge`: labels and genes by signed distance across the edge of structures (outline files, for example
  the cell or nucleus outlines `roi from-cells` writes), with zones, a check map and structure outlines that can
  be corrected by hand and given back
- `explained`: how much of the gene change between two regions or groups of Samples the label composition explains
- `plot table`: a chart of any result table (bars, lines, forest, heatmap, volcano, box, violin, ridge, upset,
  scatter, points), joined to one figure with `figures compose`
- In `composition`, `crosstab` and `pseudobulk`: `--mask` / `--mask-not` (only the molecules whose top label is one of
  the chosen labels), `--by` (parts of a region), `--samples` with `--pool` (several Samples in one table) and
  `--count-overlaps`; in `composition` also `--exclude-labels`, `--within` and `--list-min`, with
  `plot composition --relative` for the relative shares
- `figures compose`: a page of finished panels, US letter by default (`--page-size`), with a tag on the page (`--tag`)
- `coloc calls` over several Samples in one run, keeping every Sample's regions (named SAMPLE/REGION)
- `roi from-cells --boundaries`: the platform's own cell and nucleus outline tables (Xenium `.parquet` or
  `.csv.gz`), with clusters from `--cell-model`, and `--margin` / `--one-file` for one file of outlines to measure
  distances from

## Tier 4: the rest

- Earlier analyses: the cross-platform gene benchmark landed as the shared skills
  `cross-platform-benchmark`, `catalog-survey` and `boundary-spread`; multi-sample programs are still open
- Print-figures skill (landed as `display-items` with `figures`), gradient profiles (landed: skill
  `gradient-profiles`), Visium HD specifics (landed: skill `visium-hd`)
- Guides (landed): [a local Catalog with the cartloader Docker image](../guides/cartloader-docker.md),
  [a local Catalog from punkst results](../guides/deploy-punkst-cartoscope.md),
  [multi-species FICTURE2 runs](../guides/multispecies-ficture.md),
  [downloading large public data](../guides/downloading-public-data.md)
- `cartoagent ask` (Claude Agent SDK in the container) and Lambda with an API key

## Later

- Credentialed (private) buckets, which would also bring the AWS CLI into the image
- Uploading derived Catalogs to S3

Done from this list: skills in Claude on the web (through cartoagent-lite, above) and publishing the docs site
([seqscope.github.io/cartoagent](https://seqscope.github.io/cartoagent/)).
