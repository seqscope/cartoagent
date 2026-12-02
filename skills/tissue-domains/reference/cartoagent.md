# Tissue domains: the cartoagent commands

**First check that the command runs:** `cartoagent --version`. If it does not, stop and tell the user (skill
`cartoagent` has the environment check). Do not switch to the scripts of `lite.md` by yourself: inside a Runbook they
would leave results with no Record. Use them only when the user asks for that.

`cartoagent domains partition` and `domains subfloor` compute with the same code as the lite script `partition.py`
(`cartoagent_lite/domains.py`, `partition.py`): for the same model and values the assignments table holds the same
rows and numbers. Differences: cartoagent has no default for the tuned values (they come from flags or the Parameter
file; a missing one exits 4), draws its outlines with shapely (holes dropped, colours, `catalogId`), adds the area
of a class's drawn outline as `outline_area_um2` beside `area_um2` (hexagons times the area of one, as in lite),
draws its own map (`--orient`),
adds `domains tree` and `domains compose`, and writes a Record. The full route is `cartoagent tissue-domains`
(`cartoagent/tissue/`): it shares the parts that are the same code with lite's pipeline (smoothing, components,
cosines and classes of the kit; the peel's stability and merge steps; the tree; the presence rule's scores; stage
manifests) and keeps its own Parameter files, stops (exit 3), config keys and figures. A config of one tool is not
read by the other. In `SKILL.md`, "the quick route" is `domains partition` with `domains subfloor`, and "the full
route" is `tissue-domains init | dry-run | run | status | figures`.

**Scope in full.** Map the tissue domains of one Sample with cartoagent in three layers: Tissue regions (a small-K
domain model, stable across seed fits), and Large and Small program domains (one program of a fine LDA Model
dominating an area at or above, or below, an area floor), each program checked by the home check ('program
supported' or not). Two routes: quick, with no new fit (`domains partition`, the mandatory `domains subfloor`, then
`domains tree` and `domains compose`), and full, with local or SLURM seed fits (`fit prep`, `fit lda`,
`tissue-domains init / dry-run / run / status / figures`). Covers the stop points (NO-CLEAN-CUT, a descended kit,
stale stages), report names and honest labels. Use for "tissue domains", "domain map", "partition the tissue",
"which tissues are where", "tissue regions", "thin structures / sheaths under the floor", "small program domains",
"fragment pools", "home check", "is this program supported where it sits", "peel", "tree regions", "upload the
domains to CartoScope".

`<ds>`, `<sample>` and `<model>` are as `cartoagent info` lists them (`-s` only on a Multi-sample dataset). `<pf>` is
the Runbook's Parameter file, `<runbook>/params/tissue-domains.yaml`. `<dir>` is the run's directory,
`<runbook>/common/<NN>-<what>/results/tissue/<run>`: the `results/` of a common group, not its `cache/`, because
a full run of the Runbook empties `cache/` and these fits take long; a large `results/` is left out of tracking
without asking (`<runbook>/results/tissue/<run>` in a Runbook of the earlier layout, one with `run.sh`; skill
`cartoagent`, *Where outputs go*). Write paths out literally: no shell variables.

References:

- [cartoagent/pipeline.md](cartoagent/pipeline.md): the full route's stages, config, Parameter-file modules, noise and
  control files, resume rules, SLURM, multi-section Samples and known risks;
- [cartoagent/tree-regions.md](cartoagent/tree-regions.md): Tissue regions from a tree instead of the peel;
- [cartoagent/partition.md](cartoagent/partition.md): the quick route, the sub-floor sweep and the CartoScope round trip;
- [cartoagent/naming.md](cartoagent/naming.md): the names to use in reports, the naming rules and the naming loop;
- [cartoagent/failure-catalogue.md](cartoagent/failure-catalogue.md): symptoms, causes and what to do.

## 0 · Before running

- Work in a Private Runbook (`runbooks` skill). Write the completion criteria (below) into the first note of its first
  notebook before the first run.
- **Choose the route with the user.**

  | | Quick: Domain partition | Full: tissue-domain pipeline |
  |---|---|---|
  | needs | a Catalog Model with hexagon PMTiles | a `fit prep` of the Sample, seed fits of a small-K domain model (local or SLURM), the fine Model |
  | time | minutes | hours per Sample; a SLURM cluster for large Samples |
  | gives | classes and domains as one CartoScope ROI file, the sub-floor candidates, a class tree, mixed-granularity ROI sets | Tissue sections, Tissue regions and classes, Large and Small program domains, fragment pools, home-check labels, region composition, figures |
  | where | anywhere the CLI runs | command line only, never in AWS Lambda; never on an HPC login node |

- **Choose the Models with the user.** The fine Model is the `lda` Model whose programs are being named (`info`).
  For the partition, the Model sets the granularity: a lower-K Model gives tissue-scale domains, a higher-K one
  program-scale patches (`models qc` helps choose a published K). For the full route, the K of the domain model has
  no default.
- **Parameter file.** Every gate value (floors, bands, bars, K, gene lists) comes from `<pf>`, modules `domains`
  (quick route), `sections`, `kit`, `peel`, `tree_regions`, `thin_tier`, `home_check`, `tissue_domains` and `fit`
  (full route). A missing value exits 4 and names `module.key`. Ask the user where the values come from: their own
  choice, or another Parameter file or carto-ops profile directory copied in with `cartoagent params init --from
  <file|dir> -o <pf>` (every value INHERITED: review each with the user). `cartoagent params show <pf>` prints them.
  Never make up a value to get past exit 4, and never borrow another Dataset's values silently.

## Quick route: Domain partition (no new fit)

1. **Partition.** `cartoagent domains partition <ds> [-s <sample>] -m <model> --params <pf> -o
   <dir>/partition/<prefix>`. Open `<prefix>.map.png` and look at it yourself, then show it to the user. The printed metrics (coverage, fragment share, boundary
   density, number of domains) advise; they do not pick a run. Sweep the Model, `--smooth` and the floor as the user
   directs; the user decides from the maps.
2. **Sub-floor sweep (mandatory).** `cartoagent domains subfloor <dir>/partition/<prefix> -k <K list> -o
   <dir>/partition/<prefix>`. A size floor can drop whole instances of a small tissue. Any program whose unassigned
   mass sits in a few sub-floor domains needs a follow-up (ROI overlap, `composition` of the neighbourhood, marker
   counts) before any census or conclusion built on the partition is trusted. A sub-floor domain is a candidate,
   never a finding.
3. **Label the classes with the user.** Build one table from `<prefix>.classes.tsv` (top factors per class, with the
   Runbook's names) and the map; drill into ambiguous classes only. Write the user's labels as
   `class_token<TAB>label` lines in the Runbook and rerun the partition with `--labels`. Two tokens with one label
   merge. The labels stay DRAFT until the user approves them; record the approval in the note above the step that reads the labels.
4. **Tree and compose (when asked).** `cartoagent domains tree <dir>/partition/<prefix> -o <dir>/partition/tree`
   (exit 4 when the cut does not reproduce every class: report it), then `cartoagent domains compose
   <dir>/partition/<prefix> --tree <dir>/partition/tree/tree.json --expand <groups> -o <frontier>.geojson`. The user
   opens `tree.html`; you read `tree.json`.
5. **CartoScope (only when asked).** Uploads go through the `cartoscope-roi-geojson` skill and Bookmarks through `cartoscope-bookmark` only:
   stage the ROI file with `cartoagent cartoscope stage`, confirm the upload batch once (list the titles), and get a
   separate approval for each Bookmark save, always Unlisted.

Details, titles and the upload size limit: [cartoagent/partition.md](cartoagent/partition.md).

## Full route: the tissue-domain pipeline

1. **Prep and init.** `cartoagent tissue-domains init <ds> [-s <sample>] -m <fine model> --params <pf> --k <K>
   [--seeds N] [--regions peel|tree] -o <dir>`. It runs `fit prep` into `<dir>/prep` (the Sample's molecules on the
   fine Model's hexagons, its theta and model matrix), writes `<dir>/config.json`, and prints the `fit lda` lines
   still needed. The peel needs at least 2 seed fits; the tree accepts 1. A whole-Sample prep of a remote Catalog
   needs `--allow-remote-whole`: ask first (slow and large). On a local Run directory the prep reads the run's
   FICTURE2 output instead (its hexagons, theta and model matrix, when the fine Model's width matches) and needs no
   such flag; the prep's notes record the route, and the result is then local-only in the Runbook. For a pilot on part of the Sample, crop by space, never
   by rows: `cartoagent fit prep <ds> -m <fine model> -r <roi>.geojson -o <pilot>/prep`, then a copy of the config in
   `<pilot>/` with `prep` pointing at it ([cartoagent/pipeline.md](cartoagent/pipeline.md), "A pilot on an ROI").
2. **Seed fits.** Locally: `cartoagent fit lda <dir>/prep --k <K> --seeds 1,2,3 --params <pf>`. On a cluster: one
   array task per seed (the fit-sweeps Guide gives the job lines; `cartoagent fit sbatch` renders a job file and never
   submits it). Existing results are reused.
3. **Dry run.** `cartoagent tissue-domains dry-run <dir>/config.json`. `DRY_RUN OK` is required. Read every WARNING
   to the user and record the answer. Exit 4 lists every problem at once.
4. **Run.** `cartoagent tissue-domains run <dir>/config.json`. Finished stages are skipped. On a cluster, run the two
   peel draws as two jobs (`--until peel --draw 1`, `--draw 2`), then `--only coarse`, `--only thin`, `--only home`.
   The run stops at the stop points below.
5. **Status.** `cartoagent tissue-domains status <dir>/config.json` prints every stage's state (done, pending,
   unfinished, stale, damaged) and whether the sections need review.
6. **Figures.** `cartoagent tissue-domains figures <dir>/config.json` (see `--help` for orientation and zoom
   options) writes `<dir>/figures/overview` (tissue regions, Large program domains with rescued ones outlined, Small
   program domains, a composite) and `<dir>/figures/zooms` (up to four windows where the most distinct
   program-supported programs meet). Look at both (below).
7. **Name.** Run the naming loop (below) on `<dir>/home/`.

**Tree route** (`--regions tree` at init, or on `run`): Tissue regions come from a per-section tree cut by λ instead
of the peel. Choose λ with `--lam auto` and `--min-classes N` (the number of Tissue classes the Sample should
resolve: ask the user; there is no default) or `--target-classes N`, or give a grid value with `--lam N`. Read
`<dir>/tree/tree_report.json` and `lambda_path.tsv` before anything downstream:
[cartoagent/tree-regions.md](cartoagent/tree-regions.md).

## Stop points

Show the `choices` from the JSON result and wait. Every flag that answers a stop point is used only on the user's
word.

| Stop | Exit | What to do |
|---|---|---|
| a Parameter value is missing | 4 | it names `module.key`; ask the user where the value comes from (section 0) |
| Tissue sections to review (`gate: sections-review`) | 3 | Open `<dir>/sections/review.png` and look at it yourself, then show it with `sections.tsv` (and `review_flags.tsv` when written). Choices: accept (`run --accept-sections`), pin a grouping (a file of one section id per hex row, built with the `section-identification` skill, set as `"sections"` in the config), or one section (`"sections": "none"`). Never tune detection to one slide |
| NO-CLEAN-CUT | 0, outcome `NO-CLEAN-CUT` | A completed result, not an error: the gap rule found no clean cut between Tissue classes, so there are no Tissue regions and the later stages do not run. Report it with the gap lines of `kit/kit_report.txt` (tree route: `tree/lambda_path.tsv`). Never set a cut by hand or borrow another Dataset's |
| a descended kit (`gate: descended-kit`) | 3 | Too few domains reached the gap rule's band at the area floor, so the kit cut at a lower floor. Show `kit/kit_report.txt`, `kit/class_sections.tsv` (do classes span Tissue sections, chips, batches?) and `kit/class_seed_ari.tsv`. A lower floor can unblock the cut without making the classes tissue classes. `run --proceed-descended` only on the user's ruling |
| tree: no λ reaches `--min-classes` | 3 | The choices are the clean-cut λ values. Show `tree/lambda_path.tsv`; lower `--min-classes` only with the user's reason |
| a stale, damaged or foreign unfinished stage (`gate: stale-stage`) | 3 | Say which stage and why (`status`). Never delete a stage directory yourself; `run --remove-stale` only on the user's word |

## The naming loop

The names to use in reports are in `SKILL.md` (*Names in reports*); the full table and the naming rules are in
[cartoagent/naming.md](cartoagent/naming.md).

Program names are built, not given. A fine Model arrives with guesses from top genes; this skill is the
localization and test step of the loop.

1. **Guess** from the genes (Catalog names are AI-generated drafts; `characterize-programs`).
2. **Localize**: Large or Small program domains, structure fragments, dispersed cells, or nowhere coherent; which
   Tissue regions hold it (`home/region_composition.tsv`).
3. **Test**: is the program's own pair 'program supported', and is the program background-flagged
   (`home/background_flags.tsv`)?
4. **Revise** draft rows of the Runbook's Names table: a cell type that sits as dispersed cells, a program that lines
   a known structure, a name withdrawn when its tissue is absent or the program is background. Region names, read
   from program names, are revised with them. A naming round can read the home check directly: `annotate packets
   <store> --verdicts <dir>/home/pair_verdicts.tsv`. To see the enriched pairs by presence label, with a core-gene
   panel per pair: `cartoagent plot presence <dir>/home/pair_verdicts.tsv --enrich <x> [--pair <bed>:<K>] -o
   <prefix>` (`--enrich` has no default: ask, or set `presence.enrich_min` in the Parameter file).
5. **Repeat** on the next Tissue section, Sample or Dataset: a name that holds across them is a finding.

Name Tissue regions by tissue, from their composition in the fine programs (`region_composition.tsv` read with the
Names table), never from their top genes by raw count: ubiquitous genes lead nearly every region. The user gives the
tissue name; keep the suggestion beside it. Run `cartoagent names approve` only for the rows the user approved in
their own words.

## Honest labels

- Write the home check's labels as they are: **program supported**; **genes only**, always naming the passing genes
  from `evidence_genes` ('genes only: GENE1, GENE2'); **no qualifying core evidence** (never 'absent');
  **unassessable** (no measurable core gene, or no program mass in the bed). A program on the `declared` list reads
  AMBIENT-DECLARED: it was declared ambient before any test and has no presence label. The descriptive record codes
  (GENUINE, MIDDLE, INCONCLUSIVE, NOTPROG-...) never mean 'program supported' and stay out of figures.
- Every name you quote says its standing: provisional (named from its genes) or supported (localized, and its own
  pair 'program supported'). Names stay DRAFT until the user approves them; a figure that shows draft names says
  "draft names".
- Read `home/STATUS.json` `calibration` before reporting any label. Without a controls file it is UNDERPOWERED, and
  every label is descriptive: say so. MISCALIBRATED (a control misbehaved) means the kept programs cannot be relied
  on.
- A background-flagged program gets no biological name ("background (rare-gene catch-all)") until the user rules.
  The flag removes nothing.
- Spill-over from a neighbouring home has no confirmed case: call it a "boundary-pattern candidate".
- A Tissue region is not an anatomical label, a Small program domain is a claim about its program only when its own
  pair is program supported, and an admitted fragment pool is a proposal whatever its null ratio.

## Look at the figures

Open every image and look at it yourself before reporting it: `<prefix>.map.png` of each partition, `sections/review.png`,
`figures/overview.png` and `figures/zooms.png`. Check the orientation (the CartoScope view is y up), that unassigned
tissue is not most of the Sample, that the zoom windows land on real anatomy, and that the legends' names say
"draft" where they are. Report what you saw, not what the figure was meant to show.

## Completion criteria

Full route:

- `dry-run` printed `DRY_RUN OK`, and every warning was read to the user and answered.
- The Tissue sections were reviewed by the user (or set by a file or "none").
- The kit has a cut, or NO-CLEAN-CUT is reported as the outcome with no override; a descended kit was ruled on by the
  user before the peel ran on it. Tree route: the λ, the rule that set its cut and the excluded technical factors are
  reported.
- Peel route: both draws are done, the draw of record is chosen and the draw-dependent share is reported.
- Thin and home stages are done. Small program domains kept, rescued Large program domains kept and fragment pools
  are reported as three separate numbers, the pools labelled proposals.
- The calibration status is reported; the figures were drawn and looked at.
- On a cluster: every job's MaxRSS, Elapsed and TotalCPU were read back; the first run on a new Dataset is a pilot.

Quick route:

- The partition's Model and values were chosen by the user from the maps, and recorded with their reasons.
- `domains subfloor` ran and was read, and every program flagged by it got its follow-up or is reported as open.
- Class labels are DRAFT unless the user approved them.

Both: the commands are in the Runbook script, the Parameter file and labels files are in the Runbook, and the choices
are in the notes above the steps.

## Report back

Full route: the Tissue sections (count, source); the kit's cut, floor and number of domains and classes (or
NO-CLEAN-CUT); per draw the stable share, the draw of record and the draw-dependent share (tree route: λ, classes,
cut rule); the number of Large program domains; Small program domains admitted and kept; rescued domains kept;
fragment pools reported and admitted, labelled proposals, with their kind and how many are borderline; the
background-flagged programs; the calibration; the suggested composition of each Tissue region for naming; the figure
paths; and the Parameter file with every value's class.

Quick route: the Model and values, the metrics, the classes (with draft labels) and domains, the sub-floor
candidates and their follow-ups, and the ROI files written.

## Ask the user when

- choosing the route, the fine Model, the domain model's K, or a Parameter value;
- the Tissue sections, a descended kit, the tree's λ or a stale stage stop the run;
- naming a Tissue class, region or program, or approving any name;
- before a whole-Sample remote prep, a long cluster run, or anything uploaded to CartoScope.
