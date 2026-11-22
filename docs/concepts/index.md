# Concepts

The exact meaning of each term is in the [Glossary](glossary.md), which is generated from `CONTEXT.md`. This page
shows how the terms fit together.

## Data: from CartoStore to a region

```text
CartoStore (s3://cartostore/)            the public bucket, with a searchable index in metadb/
 ├── Collection                          a curated set of independent Datasets (no shared models)
 └── Dataset                             what -d names; one Catalog's data and models, named by its Catalog URL
      ├── single sample                  catalog.yaml + the files it references (PMTiles, tables)
      └── Multi-sample dataset           multi-catalog.yaml: Models in it fitted jointly, projected onto every Sample
           └── Sample …                  its own CartoStore id and catalog.yaml: the joint Models, plus any of its own

Run directory (on your machine)          the output of the cartloader run that built a Dataset
 ├── fic/                                FICTURE2 output: molecules, every decode, hexagons, cells
 └── cartl/                              the Catalog built from it; its public copy is the one deployed in CartoStore
```

- A **Dataset** is what you name in a question, by its Catalog URL (the address of its `catalog.yaml`):
  `s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260516/catalog.yaml`.
  A Dataset in CartoStore also has an id, here `xenium-human-kidney-igan-bull2024-20260516`, which cartoagent
  looks up in the CartoStore index. It is a single sample or a Multi-sample dataset, and a Sample's own id names that
  Sample as a Dataset on its own. Inside a Runbook you may give it a short **Alias** (`kidney`).
- Its **Catalog** lists every file cartoagent reads: molecules (`genes_all.pmtiles`, `genes_bin*.pmtiles`),
  factor models and their pixel decodes, cell segmentation (`*-cells.pmtiles`, `*-boundaries.pmtiles`), raster
  basemaps, and model tables (`*-model.tsv`, `*-de.tsv`, `*-info.tsv`).
- Buckets need not allow listing. cartoagent reaches every file through a path the Catalog references. It reads
  remote Catalogs only anonymously, and never writes to S3.
- A **Run directory** you have on this machine can be named instead. Its FICTURE2 output gives a second **Route**
  for the molecules and their Layers, the fic route, which is faster and keeps every decode in it; the Catalog
  (PMTiles) route stays available and reproduces the public numbers. The input sets the **Access mode** (`remote`,
  `local-run`, `local-catalog` or `local-fic`): which Routes a command may take, and whether CartoScope can show
  the Dataset, which for local data needs a verified **public copy**. See
  [Which input allows what](datasets.md#which-input-allows-what).
- In a **Multi-sample dataset** a Factor of a jointly fitted Model (one listed in `multi-catalog.yaml`) means the
  same thing in every Sample, so conditions can be compared across Samples. A Model listed only in one Sample's
  `catalog.yaml`, such as the platform's own cell clustering, was fitted on that Sample alone: its Factor K in one
  Sample is unrelated to Factor K in another. In a **Collection**, each Dataset has its own models.

How a reference (Alias, Run directory or Catalog path, URL, CartoStore id) resolves, and what is cached, is in
[Datasets and Catalogs](datasets.md).

## Models: what labels the molecules

```text
Dataset / Sample
 └── Model                    a fitted annotation in the Catalog; its family says how to read its Factors
      ├── Factor K …          one label: a program (LDA t{w}-f{n}), a cluster of segmented cells (Cell model)
      │                       or of fixed-size square bins (square-bin model)
      └── Layer               how the Model labels each molecule
           ├── <model>        decode Layer: top Factors with probabilities, no cell boundaries
           └── <cell>-cell    a Cell or square-bin model's Layer: each molecule takes its cell's (bin's) cluster
```

- Comparing a Cell model's two Layers isolates segmentation from pixel-level decoding. Comparing either with an
  LDA Model isolates cell-type clustering from unsupervised programs.
- A molecule a Layer does not label is missing, never a Factor, so every composition reports its coverage.
- Factor K means something only within its Model. Matching Factors across Models is evidence, not identity.
- Factor names in a Catalog are AI-generated. They stay DRAFT until you approve them.
  [Factor names](factor-names.md) explains where names come from, agent and API annotation, and how a name goes
  from draft to approved. [Inference levels](inference-levels.md) says which Layer of a Model supports which claim.

## Regions: where to look

An **ROI** is a region of one Sample, in µm, saved as CartoScope GeoJSON so that CartoScope and every tool read the
same shape. The first command on an ROI pulls its **Extract** (the molecules with their Layers, and the cells,
hexagons or raster crops it needs) from the Catalog, or on the fic route from the Run directory, and caches it, so
every later command on that ROI is fast. The
[Analysis commands](../guides/analysis-commands.md) guide shows a typical chain.

## Knowledge: skills, runbooks, guides

| | Skill | Runbook | Guide |
|---|---|---|---|
| Is | instructions for one *type of request* | one worked analysis of named Datasets | a procedure a person follows |
| Names specific Datasets? | never | yes | when needed |
| Lives in | `skills/<name>/` | `personal/<name>/` or `groups/<repo>/runbooks/<name>/` in a Workspace; public: `runbooks/<name>/` | `docs/guides/` |
| Example | "compare two conditions" | "IgAN vs healthy glomeruli in the kidney Multi-sample dataset" | "build the tools" |

A skill's long reference material (stage outputs, failure lists, sizing) lives in its own `reference/`
folder, which the agent reads only when the skill tells it to. Numbers that come from one dataset's run
belong in a Runbook, not in the skill.

## Work: private first, public on request

Every analysis starts as a **Private Runbook** in your Workspace: a **Personal Runbook** (this machine only) or a
**Group Runbook** (in a Group repository, shared when you commit it and push it with git). **Promotion** copies it to the
public repository when you ask. An analysis you say is public from the start can be created there directly
(`runbook new --public`). See [Personal, group and public Runbooks](private-public.md).
