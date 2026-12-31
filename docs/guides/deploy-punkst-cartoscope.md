# A local Catalog from punkst results

How to turn finished punkst FICTURE2 output into a Catalog directory with `punkst deploy-cartoscope`, look at it in
CartoScope through a local HTTP server, and open it with cartoagent.

**Source**: the punkst documentation, <https://yichen-si.github.io/punkst/workflows/deploy_carto/>, and notes from
Yichen Si (2026-06).
**Status**: a summary of the upstream page. The upstream page is authoritative and may change; check flag names and
defaults against it and against `punkst deploy-cartoscope --help` of the build you run.

## What it is for

`punkst deploy-cartoscope` packages the output of a completed punkst workflow (tiled transcripts plus fitted factor
models) into a directory that holds a `catalog.yaml` and the PMTiles and tables it references. The punkst docs call
it a deployment directory; for cartoagent it is a local Catalog. It runs no fitting or decoding: it starts from
existing workflow outputs.

It is the quick, punkst-only path. It does not replace cartloader:

| | `punkst deploy-cartoscope` | cartloader ([Docker image](cartloader-docker.md)) |
|---|---|---|
| Packages | punkst outputs only | the full bundle |
| Histology rasters | see [Caveats](#caveats) | yes, when you supply an image |
| Speed | fast, light | heavier |
| Reproducibility | depends on your environment | pinned by the Docker tag |

Typical uses:

- you ran a few models and want to look at them in CartoScope, served from your machine or a cluster;
- you built a Catalog with cartloader earlier and want to add or replace punkst results from new runs without
  rebuilding the whole bundle.

## Before you start

- A completed punkst workflow output (tiled transcripts and fitted factor models).
- punkst with `deploy-cartoscope`. The submodule `extern/punkst` has it; build it with `scripts/build-tools.sh
  punkst` ([Building the tools](building-tools.md)).
- Node.js, for `npx http-server`, if you want to look at the result in CartoScope.

For each model prefix the standard workflow input needs these files:

```
<model-prefix>.results.tsv
<model-prefix>.model.tsv
<model-prefix>.color.rgb.tsv
<model-prefix>.pixel.bin
<model-prefix>.pixel.index
<model-prefix>.pixel.pseudobulk.tsv
<model-prefix>.pixel.de_bulk.tsv
```

Each pixel decode mode (`pixel`, `feature_pixel`, `single_molecule`) becomes its own model entry in the Catalog.

## Step 1: build the Catalog directory

From a standard workflow's `config.json`:

```bash
punkst deploy-cartoscope --pmtiles-format MVT \
  --config /path/to/punkst/output/config.json \
  --id <sample-id> --title "<Sample title>" \
  --out-dir /path/to/catalog-dir --threads 4
```

For a workflow that does not follow the standard layout, list the inputs in a JSON manifest and pass `--input-json`
instead of `--config`. Paths inside the JSON may be absolute or relative to the JSON file's directory:

```bash
punkst deploy-cartoscope --pmtiles-format MVT \
  --input-json /path/to/deploy_inputs.json \
  --id <sample-id> --title "<Sample title>" \
  --out-dir /path/to/catalog-dir --threads 4
```

### Arguments

| Flag | Required | What it does |
|---|---|---|
| `--pmtiles-format` | yes | `MLT` or `MVT`. CartoScope prefers `MVT` |
| `--config` | one of the two | a standard workflow `config.json` |
| `--input-json` | one of the two | an inputs manifest for a non-standard workflow |
| `--id` | yes | the Sample id (it becomes the Dataset id) |
| `--title` | yes | a human-readable title |
| `--out-dir` | yes | the output directory |
| `--threads` | yes | number of threads |
| `--overwrite` | no | rebuild files that exist (default: reuse them) |
| `--model-prefix` | no | package only these models |
| `--point-min-zoom`, `--point-max-zoom` | no | zoom range of the transcript PMTiles |
| `--polygon-min-zoom`, `--polygon-max-zoom` | no | zoom range of the hexagon PMTiles |
| `--basemap-min-zoom`, `--basemap-max-zoom` | no | zoom range of the SGE basemap (defaults `0` and `--point-max-zoom`) |
| `--basemap-adjust-quantile` | no | density scaling of the basemap (default `0.99`) |
| `--skip-basemap` | no | do not build the SGE basemap |

The build in `extern/punkst` lists more options than the upstream page (gene-bin packing, tile size limits,
`--desc`, `--image-json`, `--use-png`); `punkst deploy-cartoscope --help` prints them all.

### What it writes

```
catalog.yaml
ficture_assets.json
genes_all.pmtiles
genes_bin*.pmtiles
genes_bin_counts.json
genes_pmtiles_index.tsv
sge-mono-dark.pmtiles
<model-id>.pmtiles
<model-id>-pixel-raster.pmtiles
<model-id>-bulk-de.tsv
<model-id>-info.tsv
<model-id>-model.tsv
<model-id>-pseudobulk.tsv.gz
<model-id>-rgb.tsv
```

Model ids replace underscores and periods with hyphens: a training prefix `t18_f192` or `t18.f192` becomes the model
id `t18-f192`. cartoagent's `--model` accepts either spelling.

## Step 2 (optional): look at it in CartoScope

Serve the directory over HTTP with CORS, bound to your own machine:

```bash
npx http-server /path/to/catalog-dir --cors -a 127.0.0.1 -p 8080
```

Then load `http://127.0.0.1:8080/catalog.yaml` in CartoScope (`main.cartoscope.app`, or the build you work with).
On a cluster, run the server on the compute node and reach it through an SSH tunnel
(`ssh -L 8080:127.0.0.1:8080 <node>`), so the files are not exposed on the cluster network.

`cartoagent cartoscope url` makes launch links for Catalogs in a public bucket, and for a local Catalog only through
its verified public copy (the deployed copy); a local Catalog without one exits 4. For the served directory, type the
local URL into CartoScope yourself. `cartoagent cartoscope serve` is meant for staged ROI files: it does
not answer the byte-range requests that PMTiles need, so use `http-server` (or another server with range support)
for a Catalog.

## Not a step: uploading to S3

cartoagent never writes to S3: it reads public Catalogs anonymously and writes only local files. Copying the directory to a bucket (with the AWS CLI or anything else) is outside this guide. If you choose to publish
the Catalog, you do it yourself, with your own credentials, after checking the directory.

## Step 3: open it with cartoagent

```bash
cartoagent info /path/to/catalog-dir
```

`info` reads the `catalog.yaml` in the directory and lists the Sample, models, layers and files. Every other command
takes the same path as `--dataset` (or as an Alias in a Runbook), so you can analyse the Catalog without serving it.
`cartoagent info /path/to/catalog-dir --check-genes-all` also checks that `genes_all.pmtiles` keeps the molecules
and decode labels of the gene-bin PMTiles over one small box.

The directory opens as a local Catalog: commands read its PMTiles on this machine. Reading the FICTURE2 output
directly, which is faster, needs a cartloader Run directory (`fic/samples/<s>/ficture.params.json` beside a
`cartl/` Catalog); when one exists for the same data, point `-d` at it instead. `cartoagent cartoscope url` gives a
CartoScope link for local data only through its public copy (the same Dataset deployed online, checked to match),
so before the data is deployed, serving the directory yourself, as above, is how you look at it ([Which input allows what](../concepts/datasets.md#which-input-allows-what)).

## Caveats

- **Histology.** The upstream page says histology images are not packaged and points to cartloader for a DAPI or
  H&E layer. The build in `extern/punkst` has a separate `punkst image2pmtiles` command and a repeatable
  `--image-json` option of `deploy-cartoscope` that takes its metadata. cartoagent has not been tried on a Catalog
  built that way; check the upstream docs before relying on it.
- **Cell segmentation.** The upstream page says cell segmentation is not covered yet. The build in `extern/punkst`
  has a separate `punkst cells2pmtiles` command (cell centroids and boundaries from cell factor assignments); the
  same caution applies.
- **OpenCV is no longer needed**, which makes punkst easier to build on servers.
- This page is a summary. The [upstream documentation](https://yichen-si.github.io/punkst/workflows/deploy_carto/)
  is the source of truth for flag names and defaults.
