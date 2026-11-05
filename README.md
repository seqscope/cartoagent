# cartoagent

Agentic skills and a CLI for analysing spatial-omics Datasets deployed in the
[CartoScope](https://main.cartoscope.app/summary/) ecosystem.

cartoagent reads the PMTiles and tables that [cartloader](https://github.com/seqscope/cartloader) publishes to
public S3 buckets, such as the hundreds of Datasets in CartoStore (`s3://cartostore/`). It extracts the regions a
question needs and analyses them with [punkst](https://github.com/Yichen-Si/punkst), pmpoint, spatula and
go-pmtiles. You or an agent ask scientific questions in Claude Code; skills tell the agent which `cartoagent`
commands to chain, what to check, and when to ask you. Worked analyses are recorded as Runbooks.

| Level | What | Where |
|---|---|---|
| 1. C++ tools | punkst (extraction, DE, maps) > spatula > pmpoint (polygons); go-pmtiles (raster basemaps) | `extern/` |
| 2. CLI | `cartoagent <command>`: reproducible operations with provenance and `--json` results | `cartoagent/` |
| 3. Skills | Claude Code instructions, one per type of request | `skills/` |
| 4. Interaction | questions in Claude Code; Runbooks record worked analyses | `runbooks/`, `private/` |

> **Status: Tier 1.** The analysis commands on Catalogs (Dataset search, ROIs, Extracts, composition, crosstabs,
> markers, punkst DE, model comparison, maps, plots, local HTML Summaries) are in, on top of the Tier 0 scaffold.
> Their skills are in too (`docs/reference/roadmap.md`).

## Quick start

```bash
git clone --recurse-submodules https://github.com/seqscope/cartoagent.git && cd cartoagent
scripts/setup.sh                     # builds the tools, downloads go-pmtiles, creates .venv with uv, links skills
                                     # and links the cartoagent command into ~/.local/bin
cartoagent doctor                    # tools, paths, CartoStore reachability
cartoagent private init              # your private Runbook repository in private/ (separate git repo)
cartoagent runbook new kidney-first-look --dataset kidney=xenium-human-kidney-igan-bull2024-20260516
```

Then start `claude` in the checkout, or in any folder after `cartoagent workspace init .` there.

Or without building anything:

```bash
make docker && docker run --rm cartoagent:dev doctor
```

## Documentation

The docs are a MkDocs site, built locally:

```bash
make docs-serve        # http://127.0.0.1:8000
```

Start with `docs/getting-started.md`, the glossary (`CONTEXT.md`), and the decisions in `docs/adr/`.

## Principles

- **Read-only, public data.** Catalogs are read anonymously, nothing is written to S3, and every output is a local
  file (`docs/adr/0001-public-catalogs-only.md`).
- **punkst first.** Tool priority is punkst > spatula > pmpoint, and statistics come from punkst whenever it can
  do them (`docs/adr/0002-four-tools-punkst-first.md`).
- **Private by default.** Analyses start in a separate private repository and become public by Promotion, or
  start public only when you say so (`docs/adr/0003-private-repo-nested-not-submodule.md`).

## Origins

cartoagent merges [carto-ops](https://github.com/seqscope/carto-ops) (and its development fork carto-ops-custom)
with miniagent, the toolkit behind the FICTURE2 manuscript's display items. `PROVENANCE.tsv` records what was
ported from where.

## License

Apache-2.0 (`LICENSE`).
