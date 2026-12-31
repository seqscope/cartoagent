# cartoagent

cartoagent answers scientific questions about spatial-omics Datasets deployed in the
[CartoScope](https://main.cartoscope.app/summary/) ecosystem. It reads the PMTiles and tables that
[cartloader](https://github.com/seqscope/cartloader) publishes to public S3 buckets, such as the hundreds of
Datasets in CartoStore (`s3://cartostore/`), or the cartloader Run directory itself when it is on your machine.
It extracts the regions a question needs and analyses them with fast C++ tools.

It is built in four levels:

<figure markdown="1">
![cartoagent in four levels: you and the agent; Skills and Runbooks; the cartoagent CLI; the tools in extern/. Public Catalogs on the right are read-only; every output is a local file.](assets/architecture-light.svg#only-light)
![cartoagent in four levels: you and the agent; Skills and Runbooks; the cartoagent CLI; the tools in extern/. Public Catalogs on the right are read-only; every output is a local file.](assets/architecture-dark.svg#only-dark)
<figcaption>You ask the agent, the agent follows a Skill, the Skill chains <code>cartoagent</code> commands, and the commands run the tools on public Catalogs (or your local Run directory) and write local files only.</figcaption>
</figure>

| Level | What | Where |
|---|---|---|
| 1. Tools | [punkst](https://github.com/Yichen-Si/punkst) (extraction, DE, maps), [pmpoint](https://github.com/seqscope/pmpoint) (polygons), [spatula](https://github.com/seqscope/spatula), [go-pmtiles](https://github.com/protomaps/go-pmtiles) (raster basemaps) | `extern/` |
| 2. CLI | `cartoagent <command>`: one reproducible operation each, with provenance and a `--json` result | `cartoagent/` |
| 3. Skills | instructions for the agent, one per *type of request*: which commands to chain, what to check, when to ask | `skills/` |
| 4. Interaction | you ask questions in your coding agent (Claude Code, Codex, Antigravity, Copilot or another one); Runbooks record worked analyses | `runbooks/` (public); a Workspace's `personal/` and `groups/` |

cartoagent is built on [cartoagent-lite](https://github.com/seqscope/cartoagent-lite), the `lite/` folder of the
checkout (a git submodule that setup fetches): the Python code both packages share and 20 skills that both have.
cartoagent-lite also works with no install, for example in Claude on the web; its own guide is
[seqscope.github.io/cartoagent-lite-docs](https://seqscope.github.io/cartoagent-lite-docs/).

!!! note "Status: Tiers 0 to 3 done"
    The analysis commands on Catalogs, CartoScope operations, factor annotation and tissue domains are in, with
    their skills. Newer: cartoagent builds on cartoagent-lite, and has profiles of labels across the edge of a
    structure (`profile edge`), how much of a gene change the composition explains (`explained`) and a chart of any
    result table (`plot table`); see the [roadmap](reference/roadmap.md).

## Where to start

- **New here? Install cartoagent and run your own first investigation:** [Getting started](getting-started.md),
  step by step, from the build to a recorded analysis in your Workspace.
- **Set up your coding agent, and check that it works with cartoagent:** [Using your coding agent](coding-agents.md),
  then [A first analysis: IgAN kidney](first-analysis.md), a short request with the numbers a correct run gives.
- **Learn the vocabulary** (Dataset, Multi-sample dataset, Catalog, Model, Factor, Layer, ROI, Runbook, …): the
  [Glossary](concepts/glossary.md).
- **See how a Dataset reference becomes files, and what is cached:** [Datasets and Catalogs](concepts/datasets.md).
- **Pick the right command for a question:** [Analysis commands](guides/analysis-commands.md).
- **See where Runbooks live and how they become public:** [Personal, group and public Runbooks](concepts/private-public.md).
- **Look up commands:** the [CLI reference](cli.md), which is generated from the code.

## Principles

1. **Read-only data.** cartoagent reads remote Catalogs anonymously and never writes to S3; every output is a
   local file. It never asks for or uses AWS credentials. A local Run directory you give it is read too, with its
   FICTURE2 output: [Which input allows what](concepts/datasets.md#which-input-allows-what).
2. **punkst first.** When several tools can do a job, the priority is punkst > spatula > pmpoint. Statistical
   tests come from punkst whenever it can do them.
3. **Private by default.** Every new analysis starts in your Workspace, as a personal Runbook (this machine only)
   or a group Runbook (in your group's private GitHub repository), as you say, and becomes public only when you
   promote it into the checkout's `runbooks/`.
4. **Reproducible.** Every output has a `.provenance.json`; the analysis of a Runbook is kept in notebooks that
   rebuild its results from the Catalogs, and one command says what is up to date
   ([Working with notebooks](guides/notebooks.md)). Each figure you keep as a result (a display item) has its
   own notebook that rebuilds it without an agent, and a check that compares the rebuild with the kept image
   pixel by pixel ([Reproducible display items](guides/reproducible-display-items.md)).
5. **Ask when it is a scientific decision.** Skills give the evidence and a recommendation, then wait for you
   (exit code 3 means "ask the user").
