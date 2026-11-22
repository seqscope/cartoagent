# The tissue-domain pipeline (full route)

`cartoagent tissue-domains` runs the pipeline on one Sample as resumable stages, from a `fit prep` directory. The
orchestrator decides nothing itself: it runs the stage modules in order, carries the Tissue section ids between them,
records what each stage was built from, and refuses to reuse a stage that no longer matches its inputs. Exact options:
`--help` of each subcommand (`cartoagent tissue-domains run --help`).

## Two models, three layers

- The **domain model** is a small-K LDA fit of the whole Sample, run with several seeds (`fit lda`). It draws the
  Tissue regions. A region is defined by its whole mixture of genes, not by one program.
- The **fine model** is the high-K Model whose programs are being named. It draws the Large and Small program domains,
  and the home check reads its theta and model matrix. `init` takes it from the Catalog (`-m`): its theta is the
  Catalog's projection, so the theta-against-beta integrity check is reported, not enforced.

## Stages

| Stage | What it does | Writes (under `<dir>/<stage>/`) |
|---|---|---|
| `sections` | Tissue section id per hex row: `auto` (tissue apart by more than `sections.hexagon_gap_um` of glass), `none` (one section) or a file (one id per hex row, `-1` = detect that row). Detected sections stop the run for review | `sections.npz`, `sections.tsv` (count, area, molecules and extent per section), `review.png`, `review_flags.tsv` (when the flag values are declared) |
| `kit` | the domain model's seed fits: argmax, majority smoothing, connected domains at the area floor, per-domain gene profiles, the gap-rule cut on each domain's nearest-neighbour cosine (searched within its own Tissue section), classes by average linkage. Floor descent when too few domains reach the band | `kit_report.txt` (cut, floor, `floor_rung`, `nn_sections`, seed ARI), `domain_map.npz`, `classes.tsv` (with a cut), `prof_genes_x_domains.tsv.gz`, `seeds.tsv`; a descended kit adds `class_sections.tsv`, `class_seed_ari.tsv` |
| `peel` | Tissue regions: classes stable across seeds become beds; the in-tissue residue is refitted alone with one ring of peeled rows as context, segmented and classed at the kit's cut, round by round; same-tissue beds merge only within one Tissue class; a round with no certified cut opens no bed; the loop stops after `peel.empty` empty rounds, a residue under `peel.min_share`, or round `peel.maxr`. Two draws, then the draw of record | `draw1/`, `draw2/` (`peel_<name>_rows.npz`, `_beds.tsv`, `_rounds.tsv`, `_record.tsv`, residue fits), `beds_of_record.tsv` (each bed's return in the other draw, `draw_dependent`), `draw_of_record.json` |
| `tree` | in place of the peel (`regions: tree`): see [tree-regions.md](tree-regions.md) | `lambda_path.tsv`, `tree_report.json`, `tree_<lam>_rows.npz`, `_beds.tsv`, `classes_<lam>.tsv` |
| `coarse` | the fine model's argmax domains inside one stable region, at or above the kit's floor: the Large program domains | `coarse_inputs.npz`, `coarse_domains.tsv` (domain, bed, section, n_hex, label) |
| `thin` | Small program domains, fragment pools (proposals) and coarse families (rescued Large program domains) | `thin_units.tsv`, `thin_assignments.tsv.gz`, `thin_units.geojson` (CartoScope ROIs), `candidates.tsv`, `fragment_pools.tsv`, `fragment_assignments.tsv.gz`, `coarse_family.tsv.gz`, `null_*.tsv`, `summary.json` |
| `home` | beds (regions `P<b>`, units `T<f>`, families `CF<f>`, Large program domains `L<f>`), a census attributing every molecule to programs, presence rule v1 per (program, bed) pair, report-only tables | `pair_verdicts.tsv` (every scored pair: `presence_v1`, `evidence_genes`, `small_core`, the record `verdict`), `home_verdicts.tsv` (each program's own pair, `kept`), `large_domains.tsv.gz`, `region_composition.tsv`, `background_flags.tsv`, `fragment_pools_labelled.tsv`, `STATUS.json`, `gates_used.json`, `census/` |

`tissue-domains figures` reads the finished run and writes `<dir>/figures/` only; it changes no stage.

## The config

`init` writes `<dir>/config.json` with paths relative to it. The keys you may edit by hand:

| Key | Meaning |
|---|---|
| `name` | short name of the run, used in file names (required) |
| `prep` | the `fit prep` directory (`hex.txt`, `hex.json`, `hex.feature.stats.tsv`); `init` writes `prep` (required) |
| `fine` | the fine Model's id: `<prep>/<fine>.results.tsv` and `.model.tsv` (required) |
| `seeds` | the domain model's seed fits, the reference seed first (`fit lda` writes `<prep>/k<K>_s<seed>.results.tsv`); the peel needs at least 2 (required) |
| `lattice_um` | the hexagon pitch in tissue µm (required) |
| `units_per_um` | coordinate units per tissue µm: the Expansion factor of an expansion assay (default 1) |
| `params` | the Parameter files every stage reads (a later file wins per value) |
| `k`, `floor_descent` | the kit's K and floor rule (default: `kit.k_dom` and `kit.floor_descent` of the Parameter files) |
| `floor_area_um2` | the peel's domain floor as an area (default: `peel.floor_hex18` as an area) |
| `record` | the record classes of the peel's class veto: `"kit"` (default) or an npz with `cls` |
| `sections` | `"auto"`, `"none"` or a file of one integer per hex row, in `prep/hex.txt` order (`-1` = detect that row) |
| `sections_gap_um`, `sections_min_mm2` | the glass gap and size floor of section detection (default: the `sections` module) |
| `regions` | `"peel"` (default) or `"tree"`: the Tissue regions route |
| `tree` | the tree route's choice: `lam` (`"auto"` or a λ of the grid), `min_classes`, `target_classes` |
| `noise` | TSV paths, all optional: `declared` (factor, reason), `known_noise` (factor), `noise_candidates` (factor), `controls` (factor, bed, role `pos` or `neg`), `drop_genes` (gene) |
| `thin` | `n_null` (draws of each null), `seed`, `enrichment_remainder` |
| `home` | `chunk` (memory only), `rho_check`, `large_domains` |
| `descended_kit_proceed`, `kit_nn_run_wide` | the descended-kit ruling (set only on the user's word) and the run-wide nearest-neighbour search (only for an identity replay) |
| `kit` | an existing kit directory used as is (for example the peel config's kit, when comparing the two routes) |
| `fit_features` | a gene subset for the residue fits (a ruled gene blacklist enters here; never edit the prep's own feature file) |
| `threads` | punkst threads of a residue fit (in no stage key) |
| `dataset` | where the prep came from (written by `init`; `figures` reads it for program names; no stage reads it) |

Known-noise, declared and control lists come from the user or from earlier work in the Runbook, never from a skill.
Without `controls` the home check's calibration is UNDERPOWERED and every label is descriptive.

## Parameter-file modules

| Module | Holds |
|---|---|
| `sections` | the glass gap and size floor of section detection, the small-slide share, the review-flag values |
| `kit` | the domain model's K, smoothing rounds, the area floor and its descent rungs, the gap rule's band, band minimum, ratio and sides share, the seed-instability ARI |
| `peel` | the stability bar, K per residue round, the stop rule, the in-tissue cut, the rim share, the peel's floor, the residue-fit settings |
| `tree_regions` | the λ grid, the region minimum, the most regions to class, the section minimum, seed alignment bars, technical-factor detection, `min_classes` |
| `thin_tier` | C1 to C5, the unit minimum, the fragment share, the null bar and shift lengths, the physical bars |
| `home_check` | presence rule v1 (line cap and floor, quantile, credit, chance), the density floor, nomination, background flag, pool band, the specific-gene and exact-test record rules, the ρ bar, the positive controls needed |
| `tissue_domains` | the pipeline's own defaults (descended-kit ruling, nearest-neighbour mode, Large program domains on, number of null draws, enrichment remainder) |
| `fit` | the seed fits' settings when `fit lda` reads them from the file |

Every value carries a class (TUNED, NULL, DECLARED, INHERITED, DRAFT, RULING, CONVENTION, PHYSICAL) and a source. A
value tuned on another Dataset is INHERITED here: it is not calibrated on this Sample, and the report says so.
`dry-run` lists every missing value at once; the stage keys hash the values (not their notes), so editing a source or
note stales nothing.

## Resume and refusal

- A stage finishes by writing `STAGE.json`: its key, a summary, an output manifest (size, mtime, digest of every file)
  and a build id. A stage whose key is current and whose files still match is skipped.
- The key hashes the config entries the stage reads (paths relative to the config, plus each input file's content
  digest), the Parameter values of the modules it reads, and each upstream stage's key and build id. Moving the whole
  run directory keeps every key; editing an input in place changes it; an upstream stage rebuilt with other outputs
  stales every stage after it.
- A different key is STALE, a missing or rewritten output is DAMAGED, and an unfinished build from another config is
  refused: all exit 3. `run --remove-stale` deletes the first such stage and every later one, then rebuilds; use it
  only on the user's word. A stale peel draw removes that draw and the draw of record only.
- Every stage takes a lock (`<dir>/.<stage>.lock`), so two jobs that overlap wait and then skip finished work.
- `punkst` and the thread count never rebuild anything.

## Running on a cluster

The pipeline runs on the command line only, never in AWS Lambda and never on an HPC login node. The job lines (seed
fits as an array, two peel draws in parallel, then coarse, thin and home) are in the fit-sweeps Guide. An exit 3 in a
job log is a question for the user: answer it on the command line, not in the job script. Two draws double the peel's
cost. Treat the first run on a new Dataset as a pilot: read `sacct` MaxRSS, Elapsed and TotalCPU of every job and size
the rest from them.

## Tissue sections

Slide-wide: the seed fits, the kit's domains, the cut and the classes, the peel's residue fits, classes, residue share
and stop rule, and the home check's residency. Per Tissue section: the gap rule's nearest-neighbour search, the
peel's in-tissue cut, every thin-tier enrichment, the permutation strata, the shift null, satellites and the census
references. With one section every module gives its no-section result.

`sections: auto` finds glass gaps. Pinched or torn sections need the `section-identification` skill and a file; a
partial file (`-1` = detect) pins only the rows it names. The sections file is in the prep's hex-row order: build it
by joining `sections detect`'s hexagon table to `prep/hex.txt` on hexagon centres (within a quarter pitch).

## Comparing the peel and the tree on one Sample

Switching `regions` in one run directory stales every stage after the regions. To compare the routes, copy the config
to a second file with its own `out`, `"regions": "tree"` and `"kit"` set to the first run's finished `kit/`, so both
routes cut the same kit. Compare the two region maps hexagon by hexagon (both rows files are in `prep/hex.txt` order:
a contingency table and the adjusted Rand index over hexagons in a region in both, from a short saved script run
with `<checkout>/.venv/bin/python`), and use each route's own noise floor: the two peel draws for the peel, and the chosen λ against its finer
grid neighbour for the tree. A difference at or under the floor is not a difference between the routes; agreement
does not say which route is right.

## A pilot on an ROI

The first run on a new Dataset is a pilot. Crop it by space, never by row count (punkst orders hex rows by a random
key, so the first rows are scattered over the whole Sample):

1. `cartoagent fit prep <ds> [-s <sample>] -m <fine model> -r <roi>.geojson -o <pilot>/prep` (the ROI from the
   `define-regions` skill; a few mm² holding the tissues the user cares about).
2. Copy `<dir>/config.json` to `<pilot>/config.json`, set `prep` to the pilot's prep and `name` to a pilot name, and
   check that `params` and the `noise` files still resolve from the new place (paths are relative to the config).
3. Fit the seeds on the pilot's prep (`cartoagent fit lda <pilot>/prep --k <K> --seeds 1,2,3 --params <pf>`), then
   `cartoagent tissue-domains dry-run <pilot>/config.json`, which checks every path and value before anything runs.

A pilot measures time and memory and shows whether the gates behave on this platform; its regions and labels are
not the Sample's. Report it as a pilot.

## Known risks (open, kept as ported)

- **The peel's per-round gate is slide-wide.** On serial sections that are near-identical copies of each other, a residue round's gap
  rule can find no cut, block every new bed and send the rest of the tissue to the residue after the empty rounds.
- **Descended kits and batch-split classes.** Floor descent can unblock the cut on a Sample of small pieces without
  making the classes tissue classes: classes may split by chip or batch. Read `class_sections.tsv` and
  `class_seed_ari.tsv` before the ruling; telling batch from tissue needs its own design, not a lower floor.
- **Small pieces and the within-section search.** A domain alone in its section scores below the band but counts in
  the sides rule; when most such domains sit on separate small pieces the rule can cut inside one tissue (extra
  classes) or find no cut.
- **The residue counts as a return** in the draw comparison, so a bed holding most of the other draw's small residue
  can read as reproducible.
- **The home check's density floor** is absolute (scaled for lattice area, not depth). On a shallow Sample more pairs
  read 'genes only' or 'unassessable'; `STATUS.json` gives `molecules_per_hex` beside the floor.
- **Values fitted on single sections** (the epochs rule, the residue share, K) apply to the whole Sample.

## What the map does not establish

The regions are stable areas of the domain model's argmax, not anatomical labels: a person names them. A Small
program domain is a coherent program structure that passed the nulls; it becomes a claim about its program only when
its own pair is 'program supported'. An admitted fragment pool is a proposal.
