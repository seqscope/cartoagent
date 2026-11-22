# Docker and AWS Lambda

One image serves two purposes:

- **`docker run`**: any `cartoagent` command, with the tools preinstalled.
- **AWS Lambda container image**: the entrypoint detects Lambda (`AWS_LAMBDA_RUNTIME_API`) and starts the runtime
  interface client with `cartoagent.lambda_handler.handler`.

In v1, Lambda runs the CLI and the C++ tools only, so no API key is involved. An agent mode that uses an API key
comes later ([roadmap](../reference/roadmap.md)).

## Build

```bash
make docker                         # this machine's architecture, tag cartoagent:dev
make docker IMAGE=cartoagent:0.1.0
make docker-multiarch               # linux/amd64 + linux/arm64 with docker buildx
```

The build compiles punkst, pmpoint and spatula from the **pinned `extern/` submodules**, so the image matches
your checkout. `make docker` first records `git submodule status` in `docker/tool-versions.txt`, which
`cartoagent doctor` reports inside the image. The amd64 build uses the portable x86-64-v3 target; arm64 uses
punkst's portable build.

Not in the image: Workspaces, `private/`, caches, runbook `results/`, host builds of the tools (`.dockerignore`), and the AWS
CLI. All reads are anonymous, and nothing is written to S3.

R is not in the image either, so `de cells` runs only `--methods wilcox` there; its edgeR, limma and Seurat methods
exit 4 with a hint. Outside the image they use the Rscript named by `CARTOAGENT_RSCRIPT` (edgeR, limma) and
`CARTOAGENT_SEURAT_RSCRIPT` (Seurat), else `Rscript` on PATH.

## Run

```bash
docker run --rm cartoagent:dev doctor
docker run --rm cartoagent:dev --json doctor --offline
docker run --rm -v "$PWD/out:/out" cartoagent:dev <command> ... -o /out/prefix
```

The working directory is `/tmp`, and caches go to `/tmp/cartoagent-cache`. Mount a host directory to keep
outputs.

## Smoke test

```bash
make docker-test
```

This runs `doctor --strict`, then `docker/smoke-test.sh` inside the image. Each tool reads the public kidney
Dataset `xenium-human-kidney-igan-bull2024-20260516` remotely, from
`s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260516/`:

- punkst: molecules of a 100 × 100 µm box
- pmpoint: the cell boundaries in that box
- go-pmtiles: a raster header

## Lambda

Create the function from the image (container image, x86_64 or arm64 to match the build). Each invocation runs
one command:

```json
{"command": "doctor", "args": ["--offline"]}
{"argv": ["runbook", "list"]}
{"command": "...", "args": ["...", "-o", "/tmp/out/prefix"], "threads": 4}
```

The response is the command's `--json` payload (see [CLI contract](../reference/cli-contract.md)), plus `argv`
and `log`, the human-readable text the command wrote.

Limits to keep in mind:
- **15 minutes per invocation, up to 10 GB memory and 10 GB `/tmp`.** Region extracts, DE and maps fit;
  whole-sample extracts of large Datasets and model refits do not. `fit lda`, `fit transform`, `fit sbatch`,
  `tissue-domains init` and `tissue-domains run` refuse to run in Lambda (exit 4).
- **Only `/tmp` is writable.** Write outputs there and return or copy them yourself; cartoagent uploads nothing.
- **Catalogs only.** Lambda never reads FICTURE2 output directly: `--source auto` reads the Catalog's PMTiles
  there, and `--source fic` exits 4.

Test the Lambda path locally with the AWS runtime interface emulator:

```bash
make lambda-test                    # downloads the emulator into .cache/, invokes doctor
```

!!! warning "Not yet built in CI"
    The Dockerfile has not yet been built in CI. Run `make docker-test` after changing it or the tool submodules.
