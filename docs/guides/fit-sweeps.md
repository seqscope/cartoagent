# Fit sweeps

How to run new punkst topic-model (LDA) fits from Catalog data with `cartoagent fit`, on your machine or as a SLURM
array job, and how to get verdicts back from a sweep of many fits rather than a pile of models.

Everything here stays local. `cartoagent fit` reads Catalogs anonymously, writes files on your disk, and renders
sbatch files; it never uploads anything and never submits a job. The fit commands run on the command line only, not
in the AWS Lambda image. The inputs are Catalog Extracts and `fit prep` directories; on a local Run directory,
`fit prep` may instead reuse the run's own hexagons and model matrix (below).

## The commands

| Command | What it does |
|---|---|
| `cartoagent fit prep DATASET [-s S] --model M [-r ROI ..] -o DIR` | Writes a punkst-format prep directory from Catalog data |
| `cartoagent fit lda DIR --k K --seeds 1,2,3` | Runs `punkst topic-model` once per seed on a prep directory |
| `cartoagent fit transform DIR --model M` | Runs `punkst lda-transform` of the prep's hexagons with a model matrix |
| `cartoagent fit sbatch CONFIG.json -o FILE.sbatch [--params FILE]` | Renders a SLURM array job for a sweep |

### `fit prep`: a prep directory from a Catalog

A Catalog publishes a model's hexagons (the hexagon PMTiles) and the Sample's molecules (`genes_all.pmtiles`), but
not the per-hexagon gene counts a fit needs. `fit prep` rebuilds them:

| File | Content |
|---|---|
| `hex.txt`, `hex.json`, `hex.feature.stats.tsv` | Per-hexagon gene counts in punkst's format. Each molecule goes to the nearest hexagon centre within the hexagon's circumradius; a molecule farther from every centre is left out and counted as unassigned. |
| `<model>.results.tsv` | The hexagon PMTiles' factor proportions (theta), one row per `hex.txt` row in the same order |
| `<model>.model.tsv` | The Catalog's model matrix, header `Feature 0 .. K-1` |
| `fit.prep.provenance.json` | Inputs, counts and the external commands that ran |

Points to keep in mind:

- **The lattice must be the model's.** The model id `t<w>-f<K>` gives the hexagon pitch `w` (centre-to-centre, in
  the Catalog's coordinate units). `fit prep` measures the spacing of the hexagon centres and stops (exit 4) when it
  is more than 5 % off `w`.
- **theta from the PMTiles is rounded and sparse.** Small proportions are not stored and read as 0, so a row need not
  sum to exactly 1. The result reports the row sums (`theta_row_sum`); rows are written as stored.
- **ROIs.** With `-r`, only hexagons whose centre lies in an ROI are kept. Molecules and hexagons are read over each
  ROI's box grown by one pitch, so a hexagon cut by the ROI edge keeps all its molecules.
- **A whole Sample of a remote Catalog is large.** The export streams every molecule of `genes_all.pmtiles` and can
  take hours. It needs `--allow-remote-whole`; otherwise give ROIs. Exports are cached.
- **Without hexagon PMTiles** the prep runs punkst itself: `pts2tiles` and `tiles2hex` on the molecule export at the
  model's pitch, then `lda-transform` with the Catalog's model matrix.
- **On a local Run directory** (the fic route;
  [Which input allows what](../concepts/datasets.md#which-input-allows-what)) the prep copies the Run directory's
  own `hex.txt` / `hex.json` and feature statistics, takes theta from its `<s>.<model>.results.tsv.gz` (not the
  PMTiles' rounded, sparse copy) after checking that its rows follow `hex.txt`, and the model matrix from
  `fic/<model>.model.tsv`. This happens only when the Run directory's hexagon width equals the model's pitch;
  otherwise the prep rebuilds the files as above. The result records which route it took (`source_route`).

The same machinery gives whole-Sample hexagon units at any size for `punkst multi-conditional-de-pois`
(`cartoagent.fitprep.hex_units`): it reuses a model's lattice when the size matches and runs `pts2tiles` +
`tiles2hex` otherwise, caching the result.

### `fit lda`: fits on your machine

```bash
cartoagent fit lda results/fits/glom --k 24 --seeds 1,2,3 --unit-epochs 1200000 --min-epochs 2
```

Each seed writes `k<K>_s<seed>.results.tsv` and `.model.tsv` (plus punkst's other outputs and a `.fit.log`). The fit
passes `--transform` and `--reproducible-init` (see the stochastic layers below), and writes under a `.partial`
prefix that is renamed only after punkst exits 0, so a killed fit never leaves a results file that looks complete.
An existing results file is reused unless `--refresh`.

The number of epochs follows one rule: `max(min_epochs, round(unit_epochs / n_hexagons))`, so a small prep gets as
many document updates as a large one. `--unit-epochs` and `--min-epochs` have no default: values used before (1.2 M
and 2) were set on single sections of about 700,000 hexagons and are not a default for another tissue. Give them as
flags or in a Parameter file (`fit.unit_epochs`, `fit.min_epochs`), or set `--n-epochs` directly.

## The canonical punkst invocation

Three steps take molecules to a model:

```bash
punkst pts2tiles --in-tsv molecules.tsv --icol-x 0 --icol-y 1 --icol-feature 2 --icol-int 3 \
    --skip 1 --tile-size 500 --out-prefix tiles --temp-dir tmp --threads 16
punkst tiles2hex --in-tsv tiles.tsv --in-index tiles.index --feature-dict tiles.features.tsv \
    --icol-x 0 --icol-y 1 --icol-feature 2 --icol-int 3 \
    --hex-grid-dist 18 --out hex_18.txt --randomize --seed 1 --temp-dir tmp --threads 16
punkst topic-model --in-data hex_18.txt --in-meta hex_18.json --features tiles.features.tsv \
    --n-topics 24 --n-epochs 2 --transform --reproducible-init --seed 1 \
    --out-prefix k24_s1 --threads 16
```

Mistakes that have cost real runs:

- `pts2tiles` keeps the input's column order in `tiles.tsv`. Give `tiles2hex` the same `--icol-*` values as
  `pts2tiles`, never a fixed 0,1,2,3, or `tiles2hex` aborts (`std::invalid_argument: stod`) after the tiling has run.
- `--feature-dict` is required by `tiles2hex` when the feature column holds gene names.
- It is `--hex-grid-dist` (centre-to-centre distance), not `--hex-size` (side length).
- `--out hex_18.txt` is a file name, not a prefix.
- Do not glob `tiles*.tsv`: it also matches `tiles.coord_range.tsv` and `tiles.features.tsv`.
- Check whether feature filters (`--min-count-per-feature`, `--exclude-feature-regex`) actually remove genes on your
  panel before treating them as a difference between runs. On a curated panel they often remove nothing; on a
  whole-transcriptome panel a pattern such as `Gm\d+` can remove a fifth of the genes.

### Three stochastic layers

| Layer | Knob | What varying it tells you |
|---|---|---|
| Where the hexagon grid falls | `tiles2hex --randomize --seed` | whether the programs depend on the grid's position |
| LDA initialisation | `topic-model --seed` | local-optimum variation |
| Per-document initialisation | `topic-model --reproducible-init` (off by default) | whether the remaining non-determinism can be removed |

Build hexagons once and share them across a sweep, so the sweep varies only the LDA seed; vary the hexagon seed in a
separate arm with the LDA seed fixed.

Without `--reproducible-init`, `--seed` does not identify a model. In one case study (a mouse pup section, K = 192,
about 760,000 hexagons, 12 threads), two fits with the same seed and no flag matched only as well as two different
seeds (median matched-program cosine 0.65 both ways), while a same-seed replay with the flag was identical (192 of
192 programs at cosine 1.000) with no slowdown seen. So:

- a fit others build on, cite or refit passes `--reproducible-init`, and the seed and flag go into its provenance
  (`fit lda` does both);
- a seed sweep may keep a 2 x N design, a default arm and a deterministic arm, and must name the arm a claim rests on.

## Sweeps on a SLURM cluster

`cartoagent fit sbatch` renders one array job from a JSON config. The rendered file runs the canonical invocation in
two stages: `prep` (tiles and hexagons, built once) and `fit` (one array task per seed). Its header prints the two
`sbatch` commands to submit, with your values filled in. Create the log directory first: SLURM does not create it and
the job fails at launch with no log.

### Self-adjudicating arrays

Each array task scores its own fit and appends one line to a shared results file, so reading a sweep is one `grep`:

- **Array task id = seed.** An array of `4-13` extends seeds 1-3 already run without renumbering.
- **State what varies.** The config's `description` should say what the sweep changes and what it keeps fixed.
- **Each task adjudicates itself** from its own outputs, in `post_cmd`, and reduces the verdict to one line such as
  `SEEDRESULT dataset=.. arm=.. seed=3 K=24 effK=22 gate=PASS`.
- **Write the line twice**: to the task's own log and appended to the shared `results.txt`. The shared file is the
  tally; the logs are the recovery path.
- **Every task emits exactly one line**, even when it cannot judge: `UNMEASURED` is the absence of a verdict, never a
  third outcome folded into another. Count the lines against the array size before reading any rate, or the rate is
  over a denominator that silently shrank.
- **Score by specificity (lift), not raw weight.** Raw weight is dominated by abundant genes and puts markers on the
  wrong factor.

```bash
grep -h SEEDRESULT OUT/results.txt | sort -t= -k4 -n     # the series
grep -c SEEDRESULT OUT/results.txt                       # the denominator: compare with the array size
grep -c 'gate=DEGENERATE' OUT/results.txt                # a rate
grep -h SEEDRESULT OUT/logs/*.out                        # the recovery path
```

A useful in-task gate is the effective K: a fit whose data cannot support K topics leaves flat, unused columns, and a
best-match cosine against a flat column saturates at 1.0. Count the columns whose maximum is several times their
mean; an arm below its floor is reported as under-determined, never as "program absent".

### The hex_dist units gate

`hex_dist` is the `tiles2hex --hex-grid-dist` value **in the input file's coordinate units, not micrometres**. A
wrong value gives a healthy-looking model at the wrong spatial scale. So the config has no default for `hex_dist` or
for `units_per_um` (input units per micrometre; 1 for an Extract of a Catalog that is not an expansion assay, 2 for
Stereo-seq bin1 at a 500 nm pitch), and the renderer refuses a config without them.

Before any fit, the job writes a `PREPCHECK` line with the hexagon count, molecules per hexagon and the hexagon size
in micrometres, and checks them against the config's `expect` bounds:

| `gate=` | Meaning |
|---|---|
| `PASS` | every stated bound was checked and passed |
| `NOGATE`, `NOGATE_HEXCOUNT`, `NOGATE_MOLPERHEX` | a bound pair was not stated, so that check did not run: a note, not a pass and not a failure |
| `FAIL_HEXCOUNT`, `FAIL_MOLPERHEX` | a stated bound failed: the job stops before fitting |
| `FAIL_MOLPERHEX_UNKNOWN` | bounds were stated but the molecule count could not be read: the job stops |

`ALLOW_PREP_GATE_FAIL=1` overrides a failed gate; use it only when the expectation, not the run, is wrong. With
`input: prep` the job also checks that the prep's `hex.json` spacing equals `hex_dist`.

### SIGILL on the weakest node

punkst ships prebuilt Linux tarballs for several CPU levels. Pick the build for the **weakest** node class you may
land on, not the node you looked at: an `x86_64-v4` (AVX-512) build dies at once with SIGILL (exit 132) on nodes
without AVX-512, while `x86_64-v3` (AVX2) runs everywhere. Check glibc as well (the tarball's `glibc2.28` suffix
against `ldd --version`). The rendered job runs `punkst --help` on its node first and stops on a signal or a loader
error, so a wrong build costs seconds, not the allocation. Rerun everything on one build, so no result depends on a
vectorisation difference.

### BLAS thread pinning

Each fit task exports `PYTHONHASHSEED` (the seed) and pins `OMP_NUM_THREADS`, `MKL_NUM_THREADS`,
`OPENBLAS_NUM_THREADS`, `NUMEXPR_NUM_THREADS` and `VECLIB_MAXIMUM_THREADS` to the allocated CPUs, so nothing that is
not being swept varies between tasks and no library oversubscribes the node.

### Markers and resumption

Both stages skip steps whose `.done` marker is present, so a walltime kill resumes when the same command is
resubmitted. A marker stores a fingerprint of the input (path, size, a hash of its first megabyte), the columns, the
binary and the extra arguments. Reusing an output directory with different settings stops the job instead of
training on stale hexagons. The `prep` stage refuses to run inside a multi-task array, where tasks would race on the
shared outputs: submit it with `--array=0`.

### Scratch purge

Cluster scratch space is usually purged some weeks after last access and never backed up. If a sweep is the
reference for later arms, copy what is not regenerable (models, results, `prep_manifest.tsv`, `results.txt`) to
backed-up storage before the purge window ends; the tiles are bulk and can be rebuilt.

### The efficiency rule

After each job, read back its MaxRSS, Elapsed and TotalCPU (`sacct -j JOB --format=JobID,MaxRSS,Elapsed,TotalCPU`).
A job should use at least half of the memory, CPU and wall time it asked for; otherwise lower the request for the
next submission. Treat the first run on a new dataset as a pilot for sizing the rest.

### Config reference

| Key | Meaning |
|---|---|
| `dataset_id` | a label written into every result line |
| `input` | `extract` (a cartoagent Extract: a genes_all export TSV), `raw` (another molecule points TSV) or `prep` (a `fit prep` directory) |
| `input_tsv`, `skip`, `columns` | `extract` / `raw`: the points file, header lines to skip, and 0-based column indices `{x, y, feature, int}`. For `extract`, `columns` and `skip` are read from the file's header when the file is local and they are left out |
| `prep_dir` | `prep`: the prep directory (`hex.txt`, `hex.json`, `hex.feature.stats.tsv`) |
| `out_dir`, `binary` | output root on the cluster, punkst binary |
| `hex_dist`, `units_per_um` | hexagon pitch in input units, and input units per micrometre (no defaults) |
| `k`, `array`, `threads` | topics, the SLURM array (= the seeds), CPUs per task |
| `slurm` | `job_name`, `partition`, `time`, `mem`; optional `log_dir`, `prep_partition`, `prep_time`, `prep_mem` |
| `train_args`, `pts2tiles_args`, `tiles2hex_args` | extra arguments as lists, one element per token |
| `extra_env`, `post_cmd` | variables exported to the job, and the per-task adjudication script |
| `expect` | `hex_min`, `hex_max`, `mol_per_hex_min`, `mol_per_hex_max` |
| `arm`, `tile_size`, `hex_seed`, `modules`, `description` | optional |

Unknown keys are refused at the top level and inside `expect`, `slurm` and `columns`; a key starting with `_` is a
comment. Values tuned on one dataset (count floors, a feature regex, an effective-K floor) do not belong in the
config: write `{{params:<module>.<key>}}` in `train_args`, `pts2tiles_args`, `tiles2hex_args`, `extra_env` or
`post_cmd`, and pass the Runbook's Parameter file with `--params`. A token no file declares stops the render and
names the key. A carto-ops profile directory can be passed to `--params` unchanged.

## Removal experiments: LOTO and matched nulls

A sweep can also ask whether removing a tissue from the training data degrades a program beyond what the removed
mass explains (leave one tissue out, LOTO). The design that works:

- **Arms.** `loto_T` trains on the section minus the hexagons of tissue T; `loto_random` trains on the section minus a
  random hexagon set of the same size and the same total molecule depth (the matched null); a `whole` reference trains
  on everything.
- **Hold everything else fixed**: the same gene list into every fit, the same K, and the same number of optimiser
  updates. Removing a tissue changes mass and composition together; the matched null separates them.
- **Several seeds per arm** (eight in the case study), because the readout is a median over seeds compared with the
  seed spread.
- **Readout.** For each program, the best-match similarity to the reference per seed; then the difference of the arm
  medians. A hit must rank at the top across all programs, exceed a stated multiple of the seed spread (a large
  difference with a huge spread is an unstable program, not a tissue-dependent one), and exceed what the removed
  mass predicts.
- **Write the plan down before seeing results**: arms, seeds, readout, thresholds and the degeneracy gates. Keep
  known-stable programs as controls in every batch; they must come out flat. A tissue-only arm at full K is usually
  under-determined (effective K far below K) and gives no usable number.

## The tissue-domain pipeline on SLURM

`cartoagent tissue-domains init` writes a prep and `config.json`; the stages then run as jobs. Every stage takes a lock
(`<out>/.<stage>.lock`) and records what it was built from, so jobs that overlap wait and then skip finished work.
The pipeline runs on the command line only, not in AWS Lambda.

1. The seed fits of the domain model: one array task per seed.

        #SBATCH --array=1-3
        cartoagent --threads "$SLURM_CPUS_PER_TASK" fit lda DIR/prep --k K --seeds "$SLURM_ARRAY_TASK_ID" --params PARAMS

2. The peel: two draws, which may run in parallel. The first job to arrive also builds the sections and kit stages;
   the draw that finishes second chooses the draw of record.

        cartoagent --threads "$SLURM_CPUS_PER_TASK" tissue-domains run DIR/config.json --until peel --draw "$DRAW"

   Submit with `DRAW=1` and `DRAW=2`. If the run stops with exit 3 (Tissue sections to review, a descended kit), the
   job log shows the question; answer it on the command line, not in the job script.

3. Coarse and thin, then the home check. `--only` refuses when its upstream stage is not done, so a short job never
   builds a missing peel draw by accident.

        cartoagent tissue-domains run DIR/config.json --only coarse
        cartoagent tissue-domains run DIR/config.json --only thin
        cartoagent tissue-domains run DIR/config.json --only home

   The figures only read the finished run, so they need no job:

        cartoagent tissue-domains figures DIR/config.json --orient yup

The K of the domain model has no default: give `--k` to `tissue-domains init` or set `kit.k_dom` in the Parameter file.

Sizing (one case study, a Xenium 5K mouse pup section of about 710,000 hexagons at 18 µm, carto-ops measurements):
the K = 24 seed fits peaked at about 1.9 GB in 4 minutes at 8 cores; one peel draw ran 2.2 to 2.4 hours at 4 cores
with about 2 GB plus punkst's own 1.9 GB; the home census took 2.5 GB and 12 minutes at 2 cores. Pilot one seed and one
draw on a new Dataset and read `sacct` MaxRSS, Elapsed and TotalCPU before sizing the rest.

## Case-study numbers

These numbers come from one campaign on one dataset (a Xenium Prime mouse pup section, K = 192, 18 µm hexagons) on
one cluster. They ground the advice above; they are not defaults or thresholds for other data.

- An older engine's 13-seed sweep split a known biological boundary cleanly in 2 of 13 runs, while whole-model
  similarity between runs stayed about 0.88: a boundary can vanish while the model looks fine.
- The punkst sweep split it in 12 of 12 runs. One K = 192 fit took about 8 minutes (524 M molecules, 710,365
  hexagons, 16 threads), against about 6.5 hours for the older engine.
- The first punkst sweep lost 7 of 12 runs to SIGILL from an AVX-512 build on mixed nodes.
- In the LOTO experiment (49 fits, no failures), removing one lymphoid tissue class degraded one program by -0.19
  (rank 1 of 192, 2.5-5 times the seed spread) while the genome-wide median moved -0.001; tissue-only arms
  saturated at similarity 1.0 with an effective K of 5-10 of 192 and were reported as under-determined.
