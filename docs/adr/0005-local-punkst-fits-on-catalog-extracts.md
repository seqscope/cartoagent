# Local punkst fits on Catalog Extracts

**Amended** by [0010](0010-local-ficture2-route.md): fit prep and `de --method pois|nb` may reuse a local Run
directory's hexagon units and model matrix when the requested width equals the run's; models only in its fic/ are
not Catalog models.

cartoagent analyses published Catalogs and, until now, did not fit models. The user decided (2026-11-04) that it may
run new punkst topic-model fits locally, or write SLURM sbatch files for them, from Catalog Extracts.

- Inputs are Catalog data only. `cartoagent fit prep` rebuilds per-hexagon counts from a Catalog's genes PMTiles and
  a model's hexagon PMTiles, or runs punkst `pts2tiles` and `tiles2hex` on the molecule export. Raw FICTURE2 or
  punkst outputs of a Catalog's build are never read ([0001](0001-public-catalogs-only.md) stands).
- Outputs stay local. Prep directories, fits and rendered sbatch files are files on the user's disk. Nothing is
  uploaded, and `fit sbatch` writes a job file but never submits it.
- Command line only. `fit lda`, `fit transform` and `fit sbatch` refuse to run in the AWS Lambda image (exit 4).
  `fit prep` may run there, but a whole-Sample prep of a remote Catalog needs `--allow-remote-whole`.
- Fit settings tuned on one dataset (the epochs rule constants, count floors, feature regexes, effective-K floors)
  have no code defaults ([0006](0006-parameter-files.md)): they come from flags or a Parameter file.
  `--reproducible-init` is on by default, so a fit of record can be repeated.
- Because a same-seed refit is then identical, repeated draws must use different seeds. The tissue-domain peel fits
  the residues of draw n with seeds (n-1)·S+1 to n·S for S seeds per round (draw 1: 1-3, draw 2: 4-6 for three
  seeds); the earlier code ran both draws with seeds 1-3 and relied on run-to-run variation. Round 0 (the whole-slide seed
  fits) is shared by both draws.
- punkst does the fitting (`topic-model`, `lda-transform`); cartoagent only prepares inputs, calls punkst and records
  the command lines in provenance ([0002](0002-four-tools-punkst-first.md)).

## Consequences

- A Runbook may hold its own models (`k<K>_s<seed>.model.tsv`). They are not Catalog models: Names tables and the
  Labels store apply to Catalog models only, until a path for Runbook models is designed.
- Fits can be large. A Runbook keeps fit outputs under its untracked `results/`, like other outputs.
- The sbatch template ships with the package (`cartoagent/templates/fit/`).
