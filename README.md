# cartoagent

Agentic skills and a CLI for analysing spatial-omics Datasets deployed in the
[CartoScope](https://main.cartoscope.app/summary/) ecosystem.

cartoagent reads the PMTiles and tables that [cartloader](https://github.com/seqscope/cartloader) publishes to
public S3 buckets, such as the hundreds of Datasets in CartoStore (`s3://cartostore/`). It extracts the regions a
question needs and analyses them with [punkst](https://github.com/Yichen-Si/punkst), pmpoint, spatula and
go-pmtiles. When the cartloader run that built a Dataset is on your machine, cartoagent can also read that Run
directory, including its FICTURE2 output, which is faster. You or an agent ask scientific questions in Claude Code;
skills tell the agent which `cartoagent` commands to chain, what to check, and when to ask you. Worked analyses are
recorded as Runbooks.

| Level | What | Where |
|---|---|---|
| 1. C++ tools | punkst (extraction, DE, maps) > spatula > pmpoint (polygons); go-pmtiles (raster basemaps) | `extern/` |
| 2. CLI | `cartoagent <command>`: reproducible operations with provenance and `--json` results | `cartoagent/` |
| 3. Skills | Claude Code instructions, one per type of request | `skills/` |
| 4. Interaction | questions in Claude Code; Runbooks record worked analyses | `runbooks/` (public); your Workspace (personal, group) |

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

**3. Make your Workspace**, the folder where your work lives, and clone your group's repository into it if you
have one (a private GitHub repository the group shares; cartoagent itself never clones, pulls or pushes):

```bash
cartoagent workspace init ~/carto-work
cd ~/carto-work && git clone https://github.com/<org>/<repository>.git groups/<repository>     # optional
```

**4. Ask your question in Claude Code.** Start `claude` in the Workspace and ask, for example: *"Start a personal
Runbook called igan-glomeruli for \<Catalog URL or CartoStore id\>. Find the glomeruli and show which factors mark
them."* A personal Runbook goes to `personal/igan-glomeruli/`; say *"a group Runbook in \<repository\>"* for
`groups/<repository>/runbooks/igan-glomeruli/` (Claude asks when you do not say and a group is attached). Claude
asks you at each scientific choice, commits a group Runbook only when you ask (you push it), and writes a local
`summary/report.html` when you ask for the Summary. Public Runbooks live in this repository's `runbooks/`, by
Promotion.

To switch to another checkout or remove one, see *Move to another checkout, or uninstall* in Getting started
(`cartoagent uninstall`).

Prefer not to build anything? `make docker && docker run --rm cartoagent:dev doctor`.

## Documentation

The full guide for new users is the docs site. Read it locally:

```bash
make docs-serve            # runs mkdocs serve; open http://127.0.0.1:8000 in a browser (Ctrl+C to stop)
```

Start with **Getting started** (install, your Workspace, your first investigation, troubleshooting),
then the **Runbooks** (worked analyses, such as `runbooks/compare-models-kidney/`) and the **Glossary**. The same
pages are Markdown files in `docs/` if you prefer to read them on GitHub.

## Principles

- **Read-only data, public or your own.** Remote Catalogs are read anonymously, never with AWS credentials,
  nothing is written to S3, and every output is a local file (`docs/adr/0001-public-catalogs-only.md`).
- **The input decides what is possible.** With a public Catalog, cartoagent reads the published PMTiles and can
  open the data in CartoScope. With a local Run directory it can also read the FICTURE2 output directly, which is
  faster (`--source auto` does so, `--source pmtiles` reproduces the public numbers); CartoScope then shows the data
  only through its public copy, the same Dataset deployed online and checked to match
  (`docs/adr/0010-local-ficture2-route.md`).
- **punkst first.** Tool priority is punkst > spatula > pmpoint, and statistics come from punkst whenever it can
  do them (`docs/adr/0002-four-tools-punkst-first.md`).
- **Private by default.** Analyses start as personal or group Runbooks in your Workspace and become public by
  Promotion, or start public only when you say so (`docs/adr/0009-workspace-keeps-its-own-work.md`).

## Origins

cartoagent merges [carto-ops](https://github.com/seqscope/carto-ops) (and its development fork carto-ops-custom)
with miniagent, the toolkit behind the FICTURE2 manuscript's display items. `PROVENANCE.tsv` records what was
ported from where.

## License

Apache-2.0 (`LICENSE`).
