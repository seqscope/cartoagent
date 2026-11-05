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

> **Status: Tiers 0 to 3 done.** The analysis commands on Catalogs, CartoScope operations, factor annotation and
> tissue domains are in, with their skills (`docs/reference/roadmap.md`).

## Quick start

You need macOS or Linux, git, [Claude Code](https://code.claude.com/docs/en/quickstart) with a Claude subscription,
[uv](https://docs.astral.sh/uv/) and a C++ build toolchain (one `brew install` or `apt install` line, in
[Getting started](docs/getting-started.md#what-you-need)).

**1. Install** (once; building the tools takes several minutes):

```bash
git clone --recurse-submodules https://github.com/seqscope/cartoagent.git
cd cartoagent
bash scripts/setup.sh      # builds the tools, creates .venv, links the skills,
                           # and links the cartoagent command into ~/.local/bin
```

**2. Check** in a new terminal: `cartoagent doctor` lists all four tools and says CartoStore is reachable. If
`cartoagent` is not found, add `export PATH="$HOME/.local/bin:$PATH"` to `~/.zshrc` or `~/.bashrc`.

**3. Create your private repository** for your analyses (an empty private GitHub repository; or leave out
`--remote` for a local one):

```bash
cartoagent private init --remote git@github.com:<you>/cartoagent-private.git
```

**4. Ask your question in Claude Code.** Start `claude` in the checkout (or in any folder after
`cartoagent workspace init .` there) and ask, for example: *"Start a Runbook called igan-glomeruli for
\<Catalog URL or CartoStore id\>. Find the glomeruli and show which factors mark them."* Claude records the analysis
as a Private Runbook in `private/runbooks/`, asks you at each scientific choice, and writes a local
`summary/report.html` when you ask for the Summary.

Prefer not to build anything? `make docker && docker run --rm cartoagent:dev doctor`.

## Documentation

The full guide for new users is the docs site. Read it locally:

```bash
make docs-serve            # runs mkdocs serve; open http://127.0.0.1:8000 in a browser (Ctrl+C to stop)
```

Start with **Getting started** (install, your private repository, your first investigation, troubleshooting),
then the **Runbooks** (worked analyses, such as `runbooks/compare-models-kidney/`) and the **Glossary**. The same
pages are Markdown files in `docs/` if you prefer to read them on GitHub.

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
