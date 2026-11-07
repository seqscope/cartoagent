# Datasets and Catalogs

Every analysis command takes a Dataset (`-d DATASET`, or a positional `DATASET` where the help shows one) and,
for a Multi-sample dataset, a Sample (`-s SAMPLE`). This page explains how such a reference turns into files and
what cartoagent keeps on your disk. The terms are defined in the [Glossary](glossary.md).

## What you can name

A Dataset reference is tried in this order. The first match wins.

| # | Form | Example |
|---|---|---|
| 1 | an **Alias** of the active Runbook (its `runbook.yaml` `datasets:` map) | `kidney` |
| 2 | a **local Catalog**: a `catalog.yaml` / `multi-catalog.yaml`, or a directory holding one | `path/to/catalog-dir` |
| 3 | a **Catalog URL**: `s3://` or `https://`, of the file or of its folder | `s3://cartostore/data/…/catalog.yaml` |
| 4 | a **CartoStore Dataset id** | `xenium-human-kidney-igan-bull2024-20260516` |
| 5 | a **CartoStore Multi-sample dataset id** | `xenium-human-kidney-igan-healthy-multisample-20260717` |
| 6 | a **CartoScope link**: a dataset link (`?uri=`, percent-encoded or plain) or a gallery link (`?collections=NAME`, `?platform=P`) | `https://main.cartoscope.app/dataset?uri=…` |

- **The active Runbook** is `--runbook NAME`, else `$CARTOAGENT_RUNBOOK`, else the Runbook that the `--out` path
  lies in. An Alias's value is resolved by forms 2–5, and a relative path is read from the Runbook folder.
- **A CartoScope link** opens the Dataset its `uri=` names. A gallery link resolves when its filters match
  exactly one Dataset; several matches, or a near-duplicate name ('(v0)'), exit 3 with the ids. A Bookmark link
  (`bookmark=` alone) exits 4: it names a saved view, not a Dataset; read its ROIs with `cartoagent roi
  from-bookmark` (opt-in).
- **A CartoStore Collection id** is not a Dataset: its members are independent Datasets with their own models. The
  command exits 3 and lists the members to choose from.
- **Anything else** is an error that suggests close matches from the CartoStore index. Find ids with
  `cartoagent datasets search TEXT` and check one with `cartoagent datasets show ID`.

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
cartoagent info xenium-human-kidney-igan-healthy-multisample-20260717             # lists the Samples
cartoagent info xenium-human-kidney-igan-healthy-multisample-20260717 -s igan     # one Sample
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

## Working offline

`CARTOAGENT_OFFLINE=1` forbids all network access:

- Cached Catalog files, the cached index and cached Extracts still work, whatever their age.
- A file that is not cached is an error (exit 4).
- So is a tool that would have to read a remote PMTiles archive, that is, an Extract that is not cached yet.

Run the commands once online, then repeat them offline.

## The Extract cache

The molecules of an ROI (with every decode Layer the genes PMTiles carry), its cells, boundaries and hexagons are
extracted once and cached:

```text
<cache>/extracts/<Sample id>-<hash of the Catalog location>/<sample>/<ROI hash or "all">/
```

- **The key is the Dataset itself, never an Alias.** Two Runbooks that give one Dataset different Aliases share
  an Extract. Two Catalogs with the same id in different places (for example a local re-run of a CartoStore
  Dataset) do not.
- **The ROI hash comes from the ROI's shape.** Later commands on the same ROI, in any Runbook, reuse the Extract
  and are fast.
- **`all` is the whole Sample**, which is what a command without `--roi` analyses. On a remote Catalog this
  streams the full genes PMTiles (often 1–2 GB) the first time. `markers --rest` and the whole-Sample forms of
  `de` refuse it unless you pass `--allow-remote-whole`. For a quick look, use an ROI or `--bbox`.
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
