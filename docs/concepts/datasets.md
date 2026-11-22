# Datasets and Catalogs

Every analysis command takes a Dataset (`-d DATASET`, or a positional `DATASET` where the help shows one) and,
for a Multi-sample dataset, a Sample (`-s SAMPLE`). This page explains how such a reference turns into files,
what each kind of input allows, and what cartoagent keeps on your disk. The terms are defined in the
[Glossary](glossary.md).

## What you can name

A Dataset reference is tried in this order. The first match wins.

| # | Form | Example |
|---|---|---|
| 1 | an **Alias** of the active Runbook (its `runbook.yaml` `datasets:` map) | `kidney` |
| 2 | a **local Run directory** (a cartloader run's output: `fic/` and `cartl/`), or a **local Catalog**: a `catalog.yaml` / `multi-catalog.yaml`, or a directory holding one | `path/to/run-dir`, `path/to/catalog-dir` |
| 3 | a **Catalog URL**: `s3://` or `https://`, of the file or of its folder | `s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260516/catalog.yaml` |
| 4 | a **CartoStore Dataset id** | `xenium-human-kidney-igan-bull2024-20260516` (the Dataset of row 3) |
| 5 | a **CartoStore Multi-sample dataset id** | `xenium-human-kidney-igan-healthy-multisample-20260717` (its Catalog URL is `s3://cartostore/data/batch=2026_07/xenium-human-kidney-igan-healthy-multisample-20260717/multi-catalog.yaml`) |
| 6 | a **CartoScope link**: a dataset link (`?uri=`, percent-encoded or plain) or a gallery link (`?collections=NAME`, `?platform=P`) | `https://main.cartoscope.app/dataset?uri=…` |

- **The active Runbook** is `--runbook NAME`, else `$CARTOAGENT_RUNBOOK`, else the Runbook that the `--out` path
  lies in, else the Runbook whose folder the command is typed in (its top folder or any folder below it). An
  Alias belongs to its Runbook: typed anywhere else without `--runbook NAME`, the word is an unknown dataset, and
  the error names the Runbooks that define it, the folder of the first, and the command to type. When an Alias is
  read only because the command was typed inside the Runbook's folder, and the same word is also a CartoStore id
  or a folder in the current folder, the Alias is used and one warning says so and how to ask for the other
  (`./NAME` for the folder, the Catalog URL for the CartoStore Dataset). An Alias's value is resolved by forms 2–5, and a relative path is read from the Runbook folder. An
  Alias may hold a pair, `local:` (a Run directory or Catalog on this machine) and `public:` (its public Catalog):
  the local path is used when it exists, else the public one with a warning
  ([Runbook Aliases for local data](#runbook-aliases-for-local-data)).
- **A CartoScope link** opens the Dataset its `uri=` names. A gallery link resolves when its filters match
  exactly one Dataset; several matches, or a near-duplicate name ('(v0)'), exit 3 with the ids. A Bookmark link
  (`bookmark=` alone) exits 4: it names a saved view, not a Dataset; read its ROIs with `cartoagent roi
  from-bookmark` (opt-in).
- **A CartoStore Collection id** is not a Dataset: its members are independent Datasets with their own models. The
  command exits 3 and lists the members to choose from.
- **Anything else** is an error that suggests close matches from the CartoStore index. Find ids with
  `cartoagent datasets search TEXT` and check one with `cartoagent datasets show ID`.

## Which input allows what

What a command may read, and whether CartoScope can show the Dataset, depends on the input. cartoagent decides
this once, when the Dataset opens, and calls it the **Access mode**. A **route** is where a command reads
molecules from: the Catalog's PMTiles (the Catalog route), or, in a Run directory, the FICTURE2 output itself (the
fic route, [below](#the-fic-route)). The **public copy** is the same Dataset deployed online, checked to match the
local files.

| Access mode | Given as | Catalog used (file list, factor tables) | Where molecules, decodes, hexagons and cells are read from | CartoScope |
|---|---|---|---|---|
| `remote` | an `s3://` or `https://` URL, a CartoStore id, a CartoScope link, or an Alias of one | the remote Catalog | its PMTiles only | yes |
| `local-run` | a Run directory with `fic/` and a `cartl/` Catalog | the local `cartl/` Catalog | the FICTURE2 output when its files exist, else the local PMTiles | only through the public copy |
| `local-catalog` | a local `catalog.yaml` (or its folder) with no `fic/` beside it | the local Catalog | its PMTiles, on local files | only through the public copy |
| `local-fic` | a Run directory with `fic/` and no `cartl/` Catalog | its public copy, which it must have and whose model tables must match the local ones | the FICTURE2 output; the public copy's PMTiles for what `fic/` lacks | through the public copy |

`cartoagent --json info -d X` reports it: `mode`, `access` and `capabilities` (`routes`, `browser` as `self`,
`public_copy` or false, `fic_only_ops`, `local_only_layers`). On a Run directory every command also logs which Catalog
and which FICTURE2 Sample folders (`fic/samples/`) it found, and the public copy when one is looked up.

### A Run directory

A Run directory is the output root of one cartloader run on this machine:

```text
<run>/
  fic/                                     FICTURE2 output
    <model>.model.tsv, multi.hex_12.*, …   fit tables shared by the Samples
    samples/<s>/ficture.params.json        one parameter file per Sample: what the run wrote, every decode
    samples/<s>/<s>.tiled.*                the molecules (punkst tiles)
    samples/<s>/<s>.<model>_pixel.bin/.index   a decode of the molecules
    samples/<s>/<s>.<model>.results.tsv.gz     the Model's hexagons
  cartl/samples/<s>/catalog.yaml           the Catalog built from it (or cartl/catalog.yaml, cartl/multi-catalog.yaml)
```

Any of these opens the same Dataset: `-d <run>`, `-d <run>/fic`, `-d <run>/cartl`, `-d <run>/cartl/samples/<s>`
and `-d <run>/cartl/samples/<s>/catalog.yaml`. Other folders in the Run directory (copies, custom outputs) are
ignored; a Catalog inside one of them, named directly, opens as a plain local Catalog. `--sample` takes the
Catalog's Sample or, in a single-sample Run directory, the `fic/samples/` folder name (`rep1`).

- **A nested `fic/fic/`** (some cartloader layouts): give `-d <run>/fic`. `-d <run>` exits 4 and says so.
- **A `cartl/` without a catalog file** (only rasters, say) counts as no Catalog. cartoagent never fetches a missing
  asset from a remote Catalog one file at a time: the local Catalog is the record when it exists.
- **No Catalog at all** (`local-fic`): the Run directory opens only when it is paired with its public Catalog,
  through the Runbook Alias `public:`, the `source.catalog` of its `metainfo.yaml`, or its id in the CartoStore
  index. Otherwise the command exits 4 and names these three ways. No Catalog is made up from `fic/`.

### The fic route

On a Run directory, `--source` picks where the molecules and their Layers are read from. Every command that reads
molecules, decodes, hexagons or cells takes it, except `align search` and `sections detect`, whose own `--source` names the input kind (molecules or hexagons; hex:, cells:, raster:, npz:), read on the `auto` route and record the route taken:

- **`auto`** (the default): the fic route when the Run directory has the files the command needs (`<s>.tiled`
  and a `<s>.<model>_pixel.bin` for every decode Layer asked for), else the Catalog route.
- **`pmtiles`**: the Catalog route, which reproduces the numbers of the public copy.
- **`fic`**: the fic route only; it exits 4 and says why when it is not available (a remote or local-catalog input,
  AWS Lambda, a missing file, a 3D index).

The fic route runs punkst `tile-op` on the Run directory's own files. The two routes give the same molecules and
the same mass per gene and Factor; the fic route is faster (about 3x for a whole Sample of 3.3 million molecules,
and much more for hexagons, which it reads from the results table). It differs from the public copy in a few
places, by design:

- **Coordinates are raw** on the fic route and quantized in the PMTiles (at most 0.03 µm apart). A molecule on an ROI
  or band edge can fall on the other side, and point maps differ by a pixel here and there. Caches are kept per
  route, and `compare-models --spatial` reads both decodes on one route.
- **ROI edges:** the fic route rounds an ROI outline to a 0.1 µm grid (punkst `tile-op`), so a few molecules up to
  about 0.085 µm outside an ROI can be included. This is accepted: it changes a handful of molecules on the edge
  of a region, not what lies inside it.
- **Decodes are read from the molecule table** on both routes: every command (`markers`, `roi detect`,
  `compare-models --spatial` and the rest) sees every molecule of the region, with molecules a decode left
  unlabelled counted as unlabelled, so a decode gives the same molecule counts on both routes.
- **Pixel-mode decodes** (one label per 0.5 µm pixel, such as some cell-model decodes) label every molecule on the
  fic route; the published PMTiles lose the molecules lying exactly on a pixel edge (a few percent). Composition,
  markers and DE of such a Layer move slightly.
- **`-cell` Layers** take each cell's cluster from the Run directory's cluster table, which also labels the few
  cells whose label the cells PMTiles leave empty.
- **Every decode in the Run directory is a Layer.** The decode the Catalog names for a Model (its `decode_id`;
  cartloader keeps the last one of a Model with several) keeps the Model's name on both routes; the other decodes
  become local-only Layers `<model>-<decode>` (`<model>-d<i>` for a `<model>_pixel` decode at position i). The
  Catalog route and CartoScope refuse local-only Layers.
- **Some outputs exist only on the fic route** (`capabilities.fic_only_ops`): `de samples --method pois|nb` and
  `fit prep` reuse the Run directory's hexagons and model matrix when the hexagon width you ask for equals theirs;
  `sc mex --whole` converts the per-cell table FICTURE2 made. That table keeps only the genes and cells that passed
  the run's count filter (genes with fewer than a set number of counts in cells are left out first, then cells
  with fewer than a set number of counts), so it can hold fewer cells than the Catalog route; the cells it keeps
  have the same counts. `sc mex` reads the filter values from the run's own Makefiles and states them, with the
  cells and genes kept against every cell with molecules and every gene, in its output and provenance ("filter
  unknown" when the Makefiles lack them). Like a count filter in Seurat or scanpy, this is a choice of parameters;
  `--source pmtiles` builds the table from every cell.
- **What stays on the Catalog in every mode:** cell and boundary PMTiles (`draw cells`, square-bin Models), rasters,
  gene-bin counts, factor names (`alias`, `alias_ai`) and `metainfo.yaml`.

Each output's provenance records the concrete route (never `auto`) and, under `inputs.dataset`, the Access mode,
the Catalog, the FICTURE2 files read with their checksums or sizes, and the public copy (`public_copy_checked: false`
means the command did not look it up, which analysis commands skip to stay offline; `cartoagent info` does). AWS
Lambda never takes the fic route.

### The public copy

A local Dataset has no CartoScope link of its own: nothing serves local files to the browser. It opens in CartoScope
only through its **public copy**, the deployed Catalog of the same Dataset, which cartoagent looks for in this
order: the Runbook Alias `public:`, the `source.catalog` of the local `metainfo.yaml`, then the Dataset's id in the
CartoStore index (looked up once; offline it needs a cached index). A public copy is accepted only when

- its `id` is the same,
- it has Models in common with the local data (Models only the local data holds are listed as local-only),
- the local bounding box reaches at most 1 µm outside the public copy's, and the public copy's reaches at most 1% of its
  size (+ 1 µm) beyond the local one (public copy sizes are rounded up; a cropped local run is not the same Dataset),
- in a Run directory, the same Model and bounding-box checks also hold for the FICTURE2 output itself (its Models
  and `<s>.tiled.coord_range.tsv`), since that is what the analysis reads, and
- the public copy's `catalog.yaml` has the sha256 the local `metainfo.yaml` records, when it records one, however the
  public copy was found.

When the browser is asked for (`cartoscope url`, `cartoscope stage`, `cartoscope script review-session`,
`cartoscope script alias-upload`), one more check runs, since it needs the public copy's files: for every Model the local data and the public copy share, the local
model table (`fic/<model>.model.tsv` in a Run directory, else the local Catalog's) and the public copy's must have the
same genes, the same number of Factors and the same values, allowing only for rounding in the files (0.001 plus one
part in a million of the value; the tables are written with three decimals). A difference exits 4 and names the
Model and how it differs (genes on one side only, the number of Factors, or how many values differ and the
largest difference). The result is recorded under `public_copy.checks.model_values`. Analysis commands make this
check only for a Run directory with no `cartl/` Catalog (`local-fic`), the first time they read a model, DE or info
table: those tables then come from the public copy while the factor labels come from `fic/`, so their factor
numbers must agree. Otherwise analysis reads only local files and does not need it.

`cartoscope url`, `cartoscope stage` and `cartoscope script review-session` then use the public copy's Launch URL, with
a warning that the page shows the public copy while the analysis reads local files. A Layer the public copy lacks is
refused (exit 4). Without a verified public copy, `cartoscope url` and `review-session` exit 4, give the reason and list
the commands that work without a browser; `cartoscope stage` still writes the ROI set, without a Launch URL, to upload
by hand later.

### Runbook Aliases for local data

```yaml
datasets:
  kidney:
    local: ../../data/kidney-run          # relative to the Runbook folder, or ~/...
    public: <CartoStore id or Catalog URL>   # the public copy; ref: is a synonym
```

The local path is used when it exists on this machine, else the public reference, with a warning, so the Runbook's notebooks run
anywhere. `public:` also names the public copy. Promotion needs `public:` for every Alias with `local:`, and lists the
outputs made on the fic route so that the note above each step can mark them local-only
([Writing a runbook](../guides/writing-runbooks.md#runbookyaml-datasets-and-context)).

## Expansion assays

In an expansion assay (Seq-Scope-X) the Catalog's coordinates are tissue µm times the Expansion factor. cartoagent
takes the factor from the Runbook (`expansion:` of the Alias), else from the table shipped with the package
(`cartoagent/data/expansion.tsv`, by Dataset id, then by platform), else 1. ROIs and `--bbox` stay in Catalog
units; scale bars and µm per pixel are given in tissue µm and labelled "expansion-corrected (3x)". `info` prints
the factor and where it came from.

## Multi-sample datasets and Samples

A Multi-sample dataset needs a Sample. Name it with `--sample`, either by its key in `multi-catalog.yaml`
(`igan`) or by its own CartoStore Dataset id. Without `--sample` a command exits 3 and lists the Samples (`info`
lists them and stops there).

A Sample's own CartoStore id also works as a Dataset on its own. `datasets search` shows its parent Multi-sample
dataset, and its Models are the same either way. Only the Models listed in `multi-catalog.yaml` were fitted
jointly: for those, Factor K means the same thing in every Sample, so `composition` can run once per Sample and the
tables can be stacked, and `de samples` compares Samples directly. A Model listed only in a Sample's own
`catalog.yaml` (for example the platform's cell clustering, which `info` may show with a different `K=` in each
Sample) was fitted on that Sample alone. Do not stack or compare its Factors by K across Samples; match them with
`compare-models` instead.

```bash
cartoagent datasets collections                     # Collections and Multi-sample datasets
# lists the Samples
cartoagent info s3://cartostore/data/batch=2026_07/xenium-human-kidney-igan-healthy-multisample-20260717/multi-catalog.yaml
# one Sample
cartoagent info s3://cartostore/data/batch=2026_07/xenium-human-kidney-igan-healthy-multisample-20260717/multi-catalog.yaml -s igan
```

## Buckets are never listed

Public buckets need not allow listing, and cartoagent never lists one. It reads them anonymously and never writes to S3.
Every file is reached through a path that the Catalog references. For a folder URL, cartoagent tries
`catalog.yaml` and then `multi-catalog.yaml` with plain GET requests. If neither exists, give the URL of the
catalog file itself.

## What is read where

- **PMTiles are read in place.** Molecules, cells, boundaries, hexagons and rasters stay in the bucket. punkst
  reads `s3://` URLs directly and fetches only the tiles an ROI needs. pmpoint and go-pmtiles get the public
  `https://` form of the same URL (set `CARTOAGENT_S3_REGION` to use a regional host).
- **Small files are downloaded and cached.** These are the Catalog YAML, model tables, colours, AI factor names
  and published DE. They are fetched anonymously over HTTPS into `<cache>/remote/<bucket>/<key>`.
- **Cached files are refreshed after 24 hours.** A Dataset can be redeployed in place, so a cached Catalog file
  older than 24 h is downloaded again. The CartoStore index (`metadb/datasets.parquet`, `collections.parquet`)
  follows the same rule; `datasets search --refresh` forces a new download. When a refresh fails, the cached copy
  is used with a warning.
- **Local files are read where they are.** A local Catalog's PMTiles and a Run directory's FICTURE2 output are
  never copied; only the Extracts made from them go into the cache.

## Working offline

`CARTOAGENT_OFFLINE=1` forbids all network access:

- Cached Catalog files, the cached index and cached Extracts still work, whatever their age.
- A file that is not cached is an error (exit 4).
- So is a tool that would have to read a remote PMTiles archive, that is, an Extract that is not cached yet.
- Local Catalogs and Run directories work as usual. Finding a public copy by id needs the cached index; without it
  the local Dataset simply has no public copy (and no CartoScope link) for that run.

Run the commands once online, then repeat them offline.

## The Extract cache

The molecules of an ROI (with every decode Layer the genes PMTiles carry, or on the fic route the decodes asked
for), its cells, boundaries and hexagons are extracted once and cached:

```text
<cache>/extracts/<Sample id>-<hash of the Catalog location>/<sample>/<ROI hash or "all">/
```

- **The key is the Dataset itself, never an Alias.** Two Runbooks that give one Dataset different Aliases share
  an Extract. Two Catalogs with the same id in different places (for example a local re-run of a CartoStore
  Dataset and its public copy) do not, and neither do two Run directories paired with one public copy.
- **Each route has its own files** in the folder (`fic.*` beside the PMTiles exports), and tables derived from them
  (a marker pseudobulk, say) are named by route, so the two routes never mix.
- **The ROI hash comes from the ROI's shape.** Later commands on the same ROI, in any Runbook, reuse the Extract
  and are fast.
- **`all` is the whole Sample**, which is what a command without `--roi` analyses. On a remote Catalog this
  streams the full genes PMTiles (often 1–2 GB) the first time. `markers --rest` and the whole-Sample forms of
  `de` refuse it unless you pass `--allow-remote-whole`. For a quick look, use an ROI or `--bbox`. On a Run
  directory the whole Sample is read from local files; a fic-route merge of a large Sample can still write a few
  hundred MB into the cache.
- **To extract again**, pass `--refresh`, or delete the folder.

## Where the cache lives

| Setting | Cache |
|---|---|
| `CARTOAGENT_CACHE` set | that directory |
| in a Workspace | `<workspace>/cache/` (not tracked by git) |
| in the checkout | `<checkout>/cache/` (ignored by git) |
| otherwise | `~/.cache/cartoagent` (`/tmp/cartoagent-cache` in AWS Lambda) |

`cartoagent doctor` prints the cache in use. `CARTOAGENT_INDEX_URL` points the CartoStore index somewhere else, for
example a local directory.

## Models and Layers in a Dataset

`cartoagent info DATASET` lists the Dataset's Models with their family (how to read their Factors), its Layers,
genes, bounding box and assets. `info --factors LAYER` prints the Factor table. Factor names in a Catalog are
AI-generated, so treat them as DRAFT until you have checked them. The [Analysis commands](../guides/analysis-commands.md)
guide shows what to do next.

Where those AI names come from: when a Dataset is deployed, cartloader's `annotate_bulk_de_with_ai` step sends
the top marker genes of each Factor (from the Model's published DE table) to a Claude model, one Factor per request,
and writes the answers to the Model's `alias_ai` table in the Catalog. A Factor with fewer than five marker genes
is flagged as having too few, not named. Nobody checks these names before deployment. A Catalog may also carry a manual `alias` table written by a
person. A name reaches outputs in this order: `--names LAYER:TSV`, then the Runbook's approved Names table rows
(draft rows only with `--draft-names`), then the Catalog's manual alias, then `alias_ai`, then the Factor number.
`cartoagent names show` lists the source of every name. [Factor names](factor-names.md) explains how to check and
replace them.
