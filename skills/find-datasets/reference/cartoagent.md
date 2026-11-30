# Find and open Datasets: the cartoagent commands

**First check that the command runs:** `cartoagent --version`. If it does not, stop and tell the user (skill
`cartoagent` has the environment check). Do not switch to the script of `lite.md` by yourself: inside a Runbook it
would leave results with no Record. Use it only when the user asks for that.

`cartoagent datasets` searches the same index with the same rules as the lite script and prints the same tables;
it keeps the index for 24 hours (`--refresh` reads it again). `cartoagent info` describes a Dataset in more depth
than the lite `show`: factor names and top genes, rasters, cells, the Expansion factor, whether `genes_all` is
complete. cartoagent also opens what lite cannot: a local Catalog, a local cartloader **Run directory** (`fic/` +
`cartl/`), and a Runbook **Alias**.

Every command takes `-d` as: a Runbook Alias, a CartoStore id, an `s3://` or `https://` Catalog URL (a file, or a
folder holding one), a local Catalog file or directory, a local Run directory (`<dir>`, `<dir>/fic`, `<dir>/cartl`,
or a Sample's `catalog.yaml` in it), or a CartoScope link. Remote data is read anonymously; nothing is ever written
into a Catalog or a Run directory. An `https://` folder URL is fine; a bucket is never listed, so a URL must point
at the Catalog or its folder.

More pages, cartoagent's own:

- [cartoagent/aliases.md](cartoagent/aliases.md): give a Dataset an Alias in a Runbook; organism, tissue, the
  Expansion factor, the Sample sheet, local data with its public copy.
- [cartoagent/layers-and-cost.md](cartoagent/layers-and-cost.md): Layers, coverage, costs and the cache in detail.
- [cartoagent/local-runs.md](cartoagent/local-runs.md): Run directories (what works with which files, the routes,
  the public copy).

## 0. What the input allows

```bash
cartoagent --json info -d <ref>        # result.access.mode, result.capabilities {routes, browser, local_only_layers}
```
- `remote` (CartoStore id, URL, link): the Catalog's PMTiles; CartoScope available.
- `local-run` (a Run directory with its `cartl/` Catalog): molecule commands read the **FICTURE2 output** by
  default (`--source auto`; `--source pmtiles` reproduces the public numbers); CartoScope only through a verified
  **public copy** (`capabilities.browser` = `public_copy`, else false).
- `local-catalog` (a local Catalog, no `fic/`): the local PMTiles; CartoScope only through a public copy.
- `local-fic` (a Run directory without a `cartl/` Catalog): needs its public Catalog (Alias `public:`, the run's
  `metainfo.yaml` source, or its id in the CartoStore index). Exit 4 names these; ask the user which public Catalog
  it is. A nested `<dir>/fic/fic` exits 4 with the folder to pass instead.

Tell the user the mode and the route you will use before the first analysis.

## 1. Search

```bash
cartoagent datasets search <words> [--tissue T] [--platform P] [--organism O] [--disease D] [--limit 0]
cartoagent datasets search --collection <collection-or-multisample-id|NAME|LINK>   # its members
cartoagent datasets collections [--multisample | --no-multisample]
cartoagent datasets show <id|LINK>             # index row, resolved Catalog URL, each model's hexagon file
```
- Filters are case-insensitive substrings; every word must match. `datasets search --multisample` keeps only
  Samples of Multi-sample datasets; `datasets collections --multisample` keeps only the Multi-sample datasets
  themselves (parent ids, not Samples), `--no-multisample` only Collections.
- A row with a `parent` is a **Sample** of that Multi-sample dataset. A **Collection** groups independent
  Datasets with no shared models; opening a Collection id exits 3 with its members as `choices`.
- **Ask the user** when several Datasets fit (dates, versions, same tissue from different labs). Show id,
  platform, disease and the `name`/`about` from `datasets show`, recommend one, and wait.
- **Hexagon file.** Every command that reads a model's hexagons reads the file the Catalog lists as `hex`, else
  the one listed as `hex_coarse` (older Catalogs; hexagons that do not overlap), and then says so once in its log.
  A model with only a `hex_fine` file (hexagons that overlap) stops with one sentence. `datasets show` names each
  model's file with its key.

## 2. Links from CartoScope, and back

- **Dataset link** (`https://<host>/dataset?uri=...`, encoded or plain): pass it as `-d` or to `datasets show`.
- **Gallery link** (`.../datasets?collections=<name>` and/or `?platform=<p>`): pass it to `datasets search` (as the
  words or `--collection`); the display name is matched exactly, ignoring case and spacing. A name that matches
  several Datasets, or a near-duplicate such as '(v0)', exits 3 with the ids: ask which one.
- **Bookmark link** (`?bookmark=<id>` alone) names a saved view, not a Dataset: `-d` exits 4. Ask for the dataset
  link, or read the Bookmark's ROIs with `roi from-bookmark` (opt-in; skill `define-regions`). A link with both
  `uri=` and `bookmark=` opens the Dataset and ignores the Bookmark (logged).
- **Back to CartoScope:** `cartoagent cartoscope url -d <ds> -s <sample>` prints the launch link to give the user
  (default host `main.cartoscope.app`; `--host test.cartoscope.app` only when the user says so). CartoScope opens
  only Catalogs in a public bucket: a local Dataset gets the Launch URL of its verified public copy, with a warning
  that the page shows the public copy (Layers only the run holds cannot be added); with no public copy it exits 4 and
  lists the headless commands. Branch on `capabilities.browser` first (section 0).

## 3. Describe

```bash
cartoagent info <ref>                                   # Samples of a Multi-sample dataset (stop here and ask)
cartoagent info <ref> -s <sample>                       # models, layers, bbox, platform, molecules, assets
cartoagent info <ref> -s <sample> -m <model> --factors --top 8    # K, name, source, label status, top genes
cartoagent info <ref> -s <sample> --factors <cell-model>-cell     # segmentation clusters
cartoagent info <ref> -s <sample> -g <G1,G2,...>        # on the panel? counts; suggestions when not
cartoagent info <ref> -s <sample> --check-genes-all     # does genes_all keep every molecule and its labels?
cartoagent raster show -d <ref> -s <sample>             # DAPI / H&E / sge / model rasters, zooms, µm/px
```
How to read `info`:
- `families`: `lda` (t{w}-f{n}) = transcriptional programs learned without segmentation; `cell` = clusters of
  segmented cells (`<id>` per pixel, `<id>-cell` per molecule via its cell); `square` = clusters of fixed-size
  square bins (skill `visium-hd`); `external` = projected labels (ask what the source is). `model -` means there
  is no default: every map or table needs `-m`/`-l`.
- Factor names in the Catalog are **AI-generated**: present them as DRAFT and check the top genes against them.
  `--factors` shows where each name comes from (`runbook` Names table, `catalog_alias`, `alias_ai`, `K`).
- `assets` tells you what works: no `cells_pmtiles` = no cell polygons; `rasters` lists DAPI/H&E/model rasters.
  A Catalog without H&E has none: never imply one. On a Run directory `assets.fic` lists the FICTURE2 files (tiled
  molecules, one decode per Layer, hexagon results); further decodes of a Model appear as Layers `<m>-<decode>`
  in `capabilities.local_only_layers` (fic route only, never in CartoScope).
- Genes `NO` on the panel come with close spellings; never assume a marker is measured.
- Across Datasets: `cartoagent genes count --collection <C> -g <G1,G2> -o <out>` lists each gene's count in every
  Dataset of a Collection; `cartoagent genes score <ds> [<ds> ...] -g <G1,G2> -o <out>` adds how localized each gene
  is (1 = uniform, 20 = all in 5% of the tissue; read at a coarse zoom, so from a subsample).
- `context organism ... tissue ...`: from `runbook.yaml` ([cartoagent/aliases.md](cartoagent/aliases.md)), else
  the CartoStore index. Say which.

### Expansion assays

`platform ... expansion 3x` marks an expansion assay: Catalog coordinates are tissue µm times the **Expansion
factor**. `--bbox`, `--pad`, `--scale` and ROI coordinates stay in Catalog units (what CartoScope shows); scale bars
and reported µm/px are tissue µm, labelled "expansion-corrected (3x)". The factor comes from the Runbook
(`expansion:` of the Alias), else the table shipped with cartoagent (by Dataset id, then platform). For an
expansion platform cartoagent does not know, ask the user for the factor and record it with its source.

### Is genes_all complete?

Run `info --check-genes-all` once per Dataset before whole-Sample counts on the Catalog route (cached; `--refresh`
measures again). On a `local-run` or `local-fic` Dataset the fic route reads the FICTURE2 output, which has neither
problem below: use `--source fic` (the default `auto` already does where the files exist) and keep the check for
`--source pmtiles` runs.
- Exit 4 "genes_all.pmtiles keeps only": molecule counts read from genes_all are partial. Restrict to a few
  genes (`--genes` / `-g`), which read the gene bins.
- Exit 4 "have no decode label": punkst dropped the labels on export for the tiles of that region, so there is no
  complete source. Set `CARTOAGENT_ALLOW_INCOMPLETE_GENES_ALL=1` only if the user accepts partial labels, and say
  so in the report.

## 4. Choose the Sample, the model and the Layer

Step 4 of `SKILL.md` has the questions to ask and the table of Layers. The commands and what only cartoagent
adds:

- **Which Sample** of a Multi-sample dataset: a command that needs one exits 3 and lists them. For condition
  comparisons confirm which Sample is which condition from the Sample sheet
  ([cartoagent/aliases.md](cartoagent/aliases.md)), not from the Sample key alone.
- **Which model (K).** Several `t{w}-f{n}` models are different fits of the same data. Offer a coarse K for
  regions and overviews, a finer K for substructure, and say which K every result used. For evidence:
  ```bash
  cartoagent params init --from docs/reference/params/models_qc.example.yaml -o <runbook>/params.yaml  # review it
  cartoagent models qc <ds> -s <sample> --quick --params <runbook>/params.yaml -o <out>/kqc      # screen
  cartoagent models qc <ds> -s <sample> --params <runbook>/params.yaml -o <out>/kqc              # hexagon K rules
  cartoagent models qc <ds> -s <sample> --cells -r <roi>.geojson --params <runbook>/params.yaml -o <out>/kqc
  ```
  `models qc` reports a region-rule K (`K_low`) and a programs-rule K (`K_fine`); `--cells` judges each step to a
  larger K on segmented cells (kept, split, dissolved, scattered). Its thresholds have no defaults: they come
  from the Parameter file (exit 4 names every missing one), and the example file says where each starting value
  came from; review them with the user. The accepted K is a suggestion: **the user chooses K**. Matching factors
  across the K: skill `compare-models`.
- Compare programs against the pair `<cm>-cell` and `<cm>`, not against cells projected onto an LDA fit.
- Across Samples prefer Layers with coverage about 1: `-cell` coverage differs between Samples and biases shares.
- `de region` and `de samples` take decode Layers only (`<model>`, `<cm>`), never a `-cell` Layer.
- **Always report coverage** next to a composition or crosstab. Missing is never a label.

## 5. Cost: prefer ROIs, reuse the cache

- ROI commands take seconds. A whole Sample (no `-r`) streams every molecule of the Sample once: tens of
  seconds to minutes from a remote Catalog (often 1–2 GB), a few seconds once cached. Use whole Samples for
  reference numbers and colour matching (`crosstab --no-pvalue`); answer region questions on ROIs.
- On a Run directory the fic route reads whole Samples in seconds, and whole-Sample composition of a
  single-molecule decode comes from punkst marginals; it is also complete (no genes_all gaps). Numbers can differ
  slightly from the public Catalog's (pixel-mode decodes, cells the Catalog left unlabelled): say the route, and
  rerun with `--source pmtiles` when the user needs the public numbers.
- Commands that would stream a whole remote Sample for one result refuse without `--allow-remote-whole`
  (`de region`, `de samples`, `markers --rest`, `sc mex --whole`, `fit prep`, `tissue-domains init`). Ask the user
  before adding it. Local files (a Run directory or a local Catalog) never need it.
- Extracts are cached per Sample, per route and per ROI geometry: every later command on the same ROI file, any
  model or Layer, reuses them. Renaming an ROI keeps its cache; `--buffer`, a new detection or a moved vertex makes a new
  extract. `--refresh` re-extracts; `cartoagent doctor` shows where the cache is.
- `--dry-run` prints the tool commands without running them: show it before a long whole-Sample run.

## Pitfalls

- `--json` gives `samples`, `models`, `layers`, `access` and `capabilities` for scripting; exit 4 "unknown
  dataset" lists close ids.
- A Run directory and its public copy are the same Dataset but not always the same numbers: report the route
  (`--source`) with every result, and never join tables of two routes on coordinates.
