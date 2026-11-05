# cartoagent

cartoagent answers scientific questions about spatial-omics Datasets deployed in the
[CartoScope](https://main.cartoscope.app/summary/) ecosystem. It reads the PMTiles and tables that
[cartloader](https://github.com/seqscope/cartloader) publishes to public S3 buckets, such as the hundreds of
Datasets in CartoStore (`s3://cartostore/`). It extracts the regions a question needs and analyses them with
fast C++ tools.

It is built in four levels:

<figure markdown="1">
![cartoagent in four levels: you and the agent; Skills and Runbooks; the cartoagent CLI; the tools in extern/. Public Catalogs on the right are read-only; every output is a local file.](assets/architecture-light.svg#only-light)
![cartoagent in four levels: you and the agent; Skills and Runbooks; the cartoagent CLI; the tools in extern/. Public Catalogs on the right are read-only; every output is a local file.](assets/architecture-dark.svg#only-dark)
<figcaption>You ask the agent, the agent follows a Skill, the Skill chains <code>cartoagent</code> commands, and the commands run the tools on public Catalogs and write local files only.</figcaption>
</figure>

| Level | What | Where |
|---|---|---|
| 1. Tools | [punkst](https://github.com/Yichen-Si/punkst) (extraction, DE, maps), [pmpoint](https://github.com/seqscope/pmpoint) (polygons), [spatula](https://github.com/seqscope/spatula), [go-pmtiles](https://github.com/protomaps/go-pmtiles) (raster basemaps) | `extern/` |
| 2. CLI | `cartoagent <command>`: one reproducible operation each, with provenance and a `--json` result | `cartoagent/` |
| 3. Skills | Claude Code instructions, one per *type of request*: which commands to chain, what to check, when to ask | `skills/` |
| 4. Interaction | people or agents ask questions in Claude Code; Runbooks record worked analyses | `runbooks/`, `private/` |

!!! note "Status: Tiers 0 to 3 done"
    The analysis commands on Catalogs, CartoScope operations, factor annotation and tissue domains are in, with
    their skills; see the [roadmap](reference/roadmap.md).

## Where to start

- **New here? Install cartoagent and run your own first investigation:** [Getting started](getting-started.md),
  step by step, from the build to a recorded analysis in your private repository.
- **Learn the vocabulary** (Dataset, Multi-sample dataset, Catalog, Model, Factor, Layer, ROI, Runbook, …): the
  [Glossary](concepts/glossary.md).
- **See how a Dataset reference becomes files, and what is cached:** [Datasets and Catalogs](concepts/datasets.md).
- **Pick the right command for a question:** [Analysis commands](guides/analysis-commands.md).
- **See how private analyses become public:** [Private and public work](concepts/private-public.md).
- **Look up commands:** the [CLI reference](cli.md), which is generated from the code.

## Principles

1. **Read-only, public data.** cartoagent reads Catalogs anonymously and never writes to S3; every output is a
   local file. It never asks for or uses AWS credentials.
2. **punkst first.** When several tools can do a job, the priority is punkst > spatula > pmpoint. Statistical
   tests come from punkst whenever it can do them.
3. **Private by default.** Every new analysis starts as a Private Runbook in a separate repository and becomes
   public only when you promote it. `private/` is its own git repository, nested in your checkout and ignored by
   the public one.
4. **Reproducible.** Every output has a `.provenance.json`; every Runbook has a `run.sh` that rebuilds its
   results from the Catalogs.
5. **Ask when it is a scientific decision.** Skills give the evidence and a recommendation, then wait for you
   (exit code 3 means "ask the user").
