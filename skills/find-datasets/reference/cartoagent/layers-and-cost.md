# Layers, coverage, cost and the cache

## How each family's labels are read

A Layer is one way a Model labels molecules. A molecule a Layer does not label has K -1 and P 0 in an Extract:
missing, never a Factor.

| Family (`info`) | Labels mean | Layers | Read them as |
|---|---|---|---|
| `lda` (`t{w}-f{n}`) | transcriptional programs learned on hexagons of width w, without segmentation | `<model>` | programs; they may coincide with cell types, or be subcellular, state or disease programs |
| `cell` | Leiden (or other graph) clusters of segmented cells | `<cm>-cell` (each molecule takes its cell's cluster), `<cm>` (the cluster profiles decoded per pixel) | cell types as the segmentation reports them, and the same profiles without segmentation |
| `square` | clusters of fixed-size square bins | `<sq>-cell` (by position: the square holding the molecule) | cell types mixed at bin edges |
| `external` | anything projected from elsewhere | the model id | cell types or programs, depending on the source: ask |

Cells projected onto an LDA fit are an intermediate step of building a Cell model, not a Layer and not a
baseline.

## Coverage

- `composition` and `crosstab` write coverage: labelled mass over the molecules of the ROI. Report it next to
  every share.
- Soft coverage of a decode Layer is the top-3 posterior mass, so a single-molecule decode with many factors is
  below 1 by truncation (about 0.9 at K near 200), not because molecules are unlabelled.
- A `-cell` Layer leaves out every molecule outside a segmented cell and every cell without a cluster; its
  coverage can differ several-fold between Samples. Shares of a `-cell` Layer are shares of the labelled
  molecules: say so when coverage is low.
- `composition --genes G1,G2` computes masses, fractions and coverage over those genes alone.

## Several cell-type Layers

When a Sample has two segmentations, a square-bin model and an external model, a "what is it" question is
answered by a crosstab against each, reporting where they disagree (skill `compare-annotations`). Ask which one
is the baseline only for figures.

## Multi-sample datasets

- Factor ids of the models the `multi-catalog.yaml` lists are shared by every Sample (one joint fit, projected
  per Sample), so per-Sample composition and `de samples` compare like with like.
- An external model projected onto several Datasets keeps its ids across them; separately trained
  `t{w}-f{n}` fits do not.
- A model listed only in one Sample's `catalog.yaml` was fitted on that Sample alone.

## Cost

| Run | Typical cost |
|---|---|
| a command on an ROI of a few hundred µm | seconds |
| a whole Sample, first time, remote Catalog | tens of seconds to minutes; often 1–2 GB streamed |
| a whole Sample, first time, local Catalog (Catalog route) | about ten seconds for a few million molecules |
| a whole Sample, first time, Run directory (fic route) | a few seconds; a whole-Sample composition of a single-molecule decode about 1 s (punkst marginals) |
| the same whole Sample again | seconds (cached) |
| `crosstab` with p-values on a whole Sample | several times slower than `--no-pvalue` |
| `compare-models --spatial` | extracts both decodes: restrict it to an ROI or `--bbox` |

- Prefer ROIs for questions about a region; use the whole Sample for reference numbers (Sample-wide shares,
  colour matching) and say which you used.
- `--bbox` limits detection and drawing to a box for a quick look before a whole-Sample run.
- Ask before a whole-Sample run on a remote Catalog when the command needs `--allow-remote-whole`. Local files
  (a Run directory, a local Catalog) never need it; a `local-fic` run reading its public copy's PMTiles
  (`--source pmtiles`) does.
- On a Run directory, `--source auto` already takes the faster fic route where the files exist; force
  `--source pmtiles` only to reproduce the public Catalog's numbers ([local-runs.md](local-runs.md)).

## The cache

- Extracts live under the cache folder (`CARTOAGENT_CACHE`, by default `<workspace>/cache`;
  `cartoagent doctor` prints it), in `extracts/<Sample id>-<hash of the Catalog location>/<sample>/<ROI hash or
  all>/`. A local copy and its public Catalog are different locations, so they never share extracts; within one
  folder the fic route's files (`fic.*`) sit beside the Catalog route's and are never mixed. A Sample opened by its own id or through its Multi-sample dataset shares one folder; an Alias never
  enters the key, so two Runbooks share extracts of the same Catalog.
- The ROI key is a hash of the geometry rounded to 0.01 µm: the ROI's name, colour, ring start and orientation do
  not change it. A renamed copy (`roi make --from ... --name`) reuses the extract; a buffered, re-detected or
  hand-edited ROI does not.
- One molecule export holds every decode column of the Sample, so asking for another model's Layer on the same
  ROI does not re-read the Catalog.
- `--refresh` re-extracts (after a Catalog was redeployed under the same URL). Deleting a region's folder does
  the same for that ROI.
- The genes_all completeness check (`info --check-genes-all`) is cached per Dataset next to the extracts.
