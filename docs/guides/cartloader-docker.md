# A local Catalog with the cartloader Docker image

How to build a full Catalog (molecules, factor models and, when you supply an image, histology) with the
tag-pinned cartloader Docker image, check that it is complete, and open it with cartoagent.

This is cartloader's image, which builds Catalogs. cartoagent's own image, which runs the `cartoagent` CLI, is
described in [Docker and AWS Lambda](docker.md).

**Source**: Docker Hub `hyunminkang/cartloader`; upstream code `seqscope/cartloader`; punkst by Yichen Si.
**Status**: the image and its tag list were checked on Docker Hub (2026-07). That the features below are in
`20260620a` is expected from its build date but **not yet confirmed by a run**; use the checks in
[What the tag should contain](#what-the-tag-should-contain) before relying on them. The upstream repository and its
docs are authoritative for flag names.

## When to use it

| | `punkst deploy-cartoscope` ([guide](deploy-punkst-cartoscope.md)) | cartloader Docker image (this guide) |
|---|---|---|
| Packages | punkst outputs only | the full bundle |
| Histology (`dapi.pmtiles` and others) | not by default | yes, if you supply an image |
| Speed | fast, light | heavier |
| Reproducibility | depends on your environment | pinned by the Docker tag |

Use `deploy-cartoscope` to look at punkst results quickly. Use this image when you need histology or a build that
someone else can reproduce: the tag pins every tool version.

## The image

```bash
docker pull hyunminkang/cartloader:20260620a     # also tagged latest; built 2026-06-20
```

Tags on Docker Hub (2026-07): `20260320a`, `20260326b`, `20260620a` (= `latest`). Pin the dated tag, never
`latest`, and record it with the Catalog. A `20260327a` tag appears in some notes as "the fix image"; it was never
published.

The entrypoint is `cartloader`, not a shell. To run another tool inside the image (spatula, python, make), override
the entrypoint:

```bash
docker run --rm --entrypoint bash -v /path/to/outputs:/out hyunminkang/cartloader:20260620a -c '...'
```

Files the container writes into a bind mount are owned by `root`, so removing them on the host needs `sudo` (or run
the container with `--user "$(id -u):$(id -g)"`).

## What the tag should contain

`20260620a` was built after the upstream fixes below, so it should carry them. The tag alone does not prove it;
check before you rely on each:

| Change | What it gives you | How to check |
|---|---|---|
| `--use-ficture2-direct-pmtiles` (upstream PR #37, merged 2026-03-30) | writes `genes_all.pmtiles`, `genes_bin*.pmtiles` and `genes_bin_counts.json` directly with pmpoint (MLT), skipping the slow per-model tippecanoe step | `docker run --rm --entrypoint cartloader hyunminkang/cartloader:20260620a run_cartload2 --help \| grep -- --use-ficture2-direct-pmtiles` |
| chunked reading in `split_molecule_counts` (upstream PR #33) | large Samples no longer load the whole molecule file into memory, which removes the out-of-memory failure of the gene-bin step | watch memory on a whole-Sample gene-bin step, or compare the packaged script with upstream `seqscope/cartloader` |
| single-cell projection (`init_model_from_pseudobulk`) | seeds factors from external single-cell pseudobulk profiles; present in `20260326b` | `docker run --rm --entrypoint cartloader hyunminkang/cartloader:20260620a --help`, and ask the cartloader developers whether its behaviour changed |

## The pipeline

```
SGE transcripts ──► sge_convert ──► tiled TSV
                                     │
                    FICTURE2 LDA ────┤  (train, or seed with init_model_from_pseudobulk)
                                     │
                 per-model decode ───┤  (pixel / feature_pixel / single_molecule)
                                     │
                         run_cartload2 ──► catalog.yaml + PMTiles
                                     │      (+ histology layers when an image is given)
                                     ▼
                         local Catalog directory ──► cartoagent info
```

Training and decoding can run with punkst directly or inside the image; `run_cartload2` is the packaging step that
writes the Catalog.

## Step 1: run `run_cartload2`

A template; fill in the paths. Run it on a cluster, or locally on a cropped region. Flag names may have changed in
`20260620a`: run `run_cartload2 --help` in the image first.

```bash
docker run --rm -v /path/to/outputs:/out hyunminkang/cartloader:20260620a \
  run_cartload2 \
    --out-dir /out/cartl/<sample-id> \
    --fic-dir /out/cartl/<sample-id> \
    --in-fic-params fic_params.json \
    --id <sample-id> \
    --n-jobs <N> --threads <T> \
    --out-catalog catalog.yaml \
    --out-fic-assets ficture_assets.json \
    --makefn run_cartload2.mk
```

- `--n-jobs` sets `make -j` of the generated Makefile; `--threads` goes to each tool. Keep `n-jobs × threads ×` (jobs
  you run side by side) at or below the number of cores.
- Never run the generated Makefile with `make -t`: it marks targets done without building them.
- `fic_params.json` lists the trained models, their `model.tsv`, colour map and decode outputs, and the SGE inputs.
  The upstream cartloader docs give its schema.
- The tile format is the image default (MLT through pmpoint, with tippecanoe for some layers unless
  `--use-ficture2-direct-pmtiles` is given). `deploy-cartoscope` writes MVT. CartoScope reads both.
- `--skip images` may be needed. On a cartloader install outside Docker, the image stage called a
  `geotiff2pmtiles` binary that is not a declared submodule and has no public repository; the basemap was then built
  separately with the gdal method, with the exact command copied from the generated Makefile rather than rebuilt
  from the docs. Whether the Docker image ships `geotiff2pmtiles` has not been checked. See also
  [Multi-species FICTURE2 runs](multispecies-ficture.md#7-cartloader-facts-worth-knowing-first).

## Step 2: check the Catalog is complete

A build can finish with exit 0 and still miss files. Before you use or share the Catalog:

- **Every file `catalog.yaml` references exists and is not empty.** Older builds listed `hex:`, `de:` and `info:` for
  each model while `run_cartload2` skipped the per-model factor hexagon layer (it moved to a separate
  `run_hex2pmtiles_compact` step). Check that `20260620a` builds them; if not, run that step and check again.
  Counting PMTiles files does not catch a referenced file that is missing.
- **`genes_bin_counts.json` is present.** CartoScope's Gene drawer reads it; without it the drawer is empty although
  the gene tiles draw.
- **Each model's DE and factor-info tables exist.** The heatmap recipe also writes the DE table and the factor
  report, so a heatmap that fails (for example R's recycling error on a model with many clusters) can drop them
  silently.
- **Histology** (`dapi.pmtiles` and others) is present if you supplied an image.

`cartoagent info /path/to/outputs/cartl/<sample-id> --check-genes-all` then exports one small box from
`genes_all.pmtiles` and from the `genes_bin<N>.pmtiles` and reports the share of molecules and decode labels
`genes_all` keeps. Below 95% cartoagent commands warn, below 50% the commands that read `genes_all` refuse to run.
It does not check the other files; the list above does.

## Step 3 (optional): look at it in CartoScope

```bash
npx http-server /path/to/outputs/cartl/<sample-id> --cors -a 127.0.0.1 -p 8080
```

Load `http://127.0.0.1:8080/catalog.yaml` in CartoScope (the port may differ). From a cluster, use an SSH tunnel
rather than serving on the cluster network.

## Not a step: uploading to S3

cartoagent never writes to S3: it reads public Catalogs anonymously and writes only local files. Copying the Catalog to a bucket with the AWS
CLI is outside this guide; if you publish it, you do so yourself with your own credentials, after Step 2.

## Step 4: open it with cartoagent

```bash
cartoagent info /path/to/outputs/cartl/<sample-id>
```

Every cartoagent command takes the same directory as `--dataset`, or as an Alias in a Runbook.

On this machine, if the run also kept its FICTURE2 output in cartloader's Run directory layout
(`<run>/fic/samples/<s>/ficture.params.json` beside `<run>/cartl/`), the Catalog folder belongs to that Run
directory: `-d <run>`, `-d <run>/cartl` and `-d <run>/cartl/samples/<s>` all open it as a Run directory, so
commands read its FICTURE2 output directly (faster) by default; `--source pmtiles` reads the Catalog's PMTiles. Only
a Catalog folder outside a Run directory (copied elsewhere, or a run without `fic/`) opens as a plain local Catalog,
read through its PMTiles. `cartoagent info -d <dir>` says which it is. Either way CartoScope shows it only through
its public copy (the same Dataset deployed online, checked to match), once deployed
([Which input allows what](../concepts/datasets.md#which-input-allows-what)).

## Sources of truth

- Upstream code: `seqscope/cartloader` (check PRs #33 and #37 and the current flag names).
- Image: Docker Hub `hyunminkang/cartloader`.
- punkst and `deploy-cartoscope`: <https://yichen-si.github.io/punkst/>.
