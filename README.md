# cartoagent

Agentic skills and a CLI for analysing spatial-omics Datasets deployed in the
[CartoScope](https://main.cartoscope.app/summary/) ecosystem.

cartoagent reads the PMTiles and tables that [cartloader](https://github.com/seqscope/cartloader) publishes to
public S3 buckets, such as the hundreds of Datasets in CartoStore (`s3://cartostore/`). It extracts the regions a
question needs and analyses them with [punkst](https://github.com/Yichen-Si/punkst), pmpoint, spatula and
go-pmtiles. When the cartloader run that built a Dataset is on your machine, cartoagent can also read that Run
directory, including its FICTURE2 output, which is faster. You ask scientific questions in your coding agent (Claude Code, Codex,
Antigravity, Copilot or another one); skills tell the agent which `cartoagent` commands to chain, what to check, and when to ask you. Worked analyses are
recorded as Runbooks.

| Level | What | Where |
|---|---|---|
| 1. C++ tools | punkst (extraction, DE, maps) > spatula > pmpoint (polygons); go-pmtiles (raster basemaps) | `extern/` |
| 2. CLI | `cartoagent <command>`: reproducible operations with provenance and `--json` results | `cartoagent/` |
| 3. Skills | instructions for the agent, one per type of request | `skills/`; the rules for the agent are in `AGENTS.md` |
| (base) cartoagent-lite | the Python code and the skills shared with [cartoagent-lite](https://github.com/seqscope/cartoagent-lite), which also runs with no install | `lite/` (a git submodule) |
| 4. Interaction | questions to your coding agent; Runbooks record worked analyses | `runbooks/` (public); your Workspace (personal, group) |

> **Status: Tiers 0 to 3 done.** The analysis commands on Catalogs, CartoScope operations, factor annotation and
> tissue domains are in, with their skills. cartoagent now builds on cartoagent-lite, and has profiles across the
> edge of a structure, how much of a change the composition explains, and charts of any result table
> ([Roadmap](https://seqscope.github.io/cartoagent/reference/roadmap.html)).

## Quick start

You need macOS or Linux, git, a coding agent that runs shell commands and edits files (Claude Code, Codex,
Antigravity, Copilot, Cursor or Gemini CLI; see [Using your coding agent](docs/coding-agents.md)),
[uv](https://docs.astral.sh/uv/) and a C++ build toolchain (one `brew install` or `apt install` line, in
[Getting started](docs/getting-started.md#what-you-need)).

**1. Install** (once; building the tools takes several minutes):

```bash
git clone --recurse-submodules https://github.com/seqscope/cartoagent.git
cd cartoagent
bash scripts/setup.sh      # builds the tools, creates .venv, links the skills,
                           # and links the cartoagent command into ~/.local/bin
```

cartoagent is built on cartoagent-lite, which is the `lite/` folder of the checkout (a git submodule; the clone
command above fetches it).

**2. Check** in a new terminal: `cartoagent doctor` lists all four tools and says CartoStore is reachable. If
`cartoagent` is not found, add `export PATH="$HOME/.local/bin:$PATH"` to `~/.zshrc` or `~/.bashrc`.

**3. Make your Workspace**, the folder where your work lives, and clone your group's repository into it if you
have one (a private GitHub repository the group shares; cartoagent itself never clones, pulls or pushes):

```bash
cartoagent workspace init ~/carto-work
cd ~/carto-work && git clone https://github.com/<org>/<repository>.git groups/<repository>     # optional
```

**4. Ask your question.** Start your coding agent in the Workspace (for example `claude`, `codex` or `agy`, or
open the folder in VS Code for Copilot) and ask, giving the Dataset by its Catalog URL (the address of its
`catalog.yaml`). For example:

> Use this dataset: s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260516/catalog.yaml
>
> Start a personal Runbook called igan-glomeruli. Find the glomeruli and show which factors mark them.

A personal Runbook goes to `personal/igan-glomeruli/`; say *"a group Runbook in \<repository\>"* for
`groups/<repository>/runbooks/igan-glomeruli/` (the agent asks when you do not say and a group is attached). The
agent asks you at each scientific choice, commits a group Runbook only when you ask (you push it), and writes
local pages with the findings when you ask for them: open `index.html` in the Runbook folder, which shows your
prompt and the answer and links to the Report (`summary/results/report.html`). Public Runbooks live in this repository's `runbooks/`, by
Promotion.

**5. Check that your agent works with cartoagent:** `cartoagent agents check`, run in the Workspace, says what
each coding agent finds there, and [A first analysis: IgAN kidney](docs/first-analysis.md) is a short request with
the numbers a correct run gives. Only Claude Code has been run with cartoagent so far; the other agents are set up
from their vendors' documentation.

To switch to another checkout or remove one, see *Move to another checkout, or uninstall* in Getting started
(`cartoagent uninstall`).

Prefer not to build anything? `make docker && docker run --rm cartoagent:dev doctor`.

## Documentation

The full guide for new users is the docs site: **[seqscope.github.io/cartoagent](https://seqscope.github.io/cartoagent/)**.
To read the docs of your own checkout instead:

```bash
make docs-serve            # runs mkdocs serve; open http://127.0.0.1:8000 in a browser (Ctrl+C to stop)
```

To use the shared skills with no install (in Claude on the web, for example), see the
[cartoagent-lite guide](https://seqscope.github.io/cartoagent-lite-docs/).

Start with **Getting started** (install, your Workspace, your first investigation, troubleshooting), **Using
your coding agent** (what each agent needs) and **A first analysis: IgAN kidney**,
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
- **The analysis is kept in notebooks.** The agent explores from the command line; a result that is used again
  is made by a Jupyter notebook in the Runbook, and each figure you keep (a display item) has its own notebook
  that must reproduce it in a fresh session. `cartoagent notebook status` says what is up to date, and you can
  edit a cell and re-run only that part. In JupyterLab a region can also be looked at live, beside its static
  image (`pip install 'cartoagent[map]' jupyterlab`). See `docs/guides/notebooks.md` and
  `docs/guides/interactive-map.md`.
- **Private by default.** Analyses start as personal or group Runbooks in your Workspace and become public by
  Promotion, or start public only when you say so (`docs/adr/0009-workspace-keeps-its-own-work.md`).

## Origins

cartoagent builds on [cartoagent-lite](https://github.com/seqscope/cartoagent-lite) and on earlier analysis code
that is not distributed: analysis code by Changhee Lee, and an earlier FICTURE2 analysis toolkit by the same author
as cartoagent. `PROVENANCE.tsv` records what was ported from where.

## License

cartoagent's own code is under the MIT licence (`LICENSE`). The tools and packages it uses keep their own
licences:

| Component | Where | Licence |
|---|---|---|
| [punkst](https://github.com/Yichen-Si/punkst) | `extern/punkst` | CC BY-NC 4.0: **non-commercial use only** |
| [pmpoint](https://github.com/seqscope/pmpoint), [spatula](https://github.com/seqscope/spatula) | `extern/pmpoint`, `extern/spatula` | Apache-2.0 |
| [go-pmtiles](https://github.com/protomaps/go-pmtiles) | downloaded into `extern/pmtiles/bin/` | BSD-3-Clause |
| [cartoagent-lite](https://github.com/seqscope/cartoagent-lite) | `lite/` | MIT |
| the interactive map's JavaScript bundle | `cartoagent/viewer/static/` | see `THIRD_PARTY_LICENSES.txt` there |

`THIRD_PARTY_NOTICES.md` lists them with their notices. The Docker image contains punkst, so the non-commercial
limit applies to the image too.
