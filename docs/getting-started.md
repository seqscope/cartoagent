# Getting started

## 1. Clone

```bash
git clone --recurse-submodules https://github.com/seqscope/cartoagent.git
cd cartoagent
```

`--recurse-submodules` fetches the C++ tools into `extern/`. If you have a private Runbook repository, clone it
into `private/` as a **separate** step (see [The private repository](guides/private-repository.md)):

```bash
git clone git@github.com:<you>/cartoagent-private.git private      # optional
```

## 2. Set up

```bash
scripts/setup.sh          # or: make setup
```

This fetches any missing submodule and builds punkst, pmpoint and spatula into `extern/<tool>/bin/`. It downloads
go-pmtiles into `extern/pmtiles/bin/`, creates `.venv` with [uv](https://docs.astral.sh/uv/) and installs
cartoagent editable with the `dev` and `docs` extras. It also links the skills into `.claude/skills/`, and links
the `cartoagent` command into `~/.local/bin`, so every terminal finds it without activating the venv. Only that
command is linked: the venv's `python3` stays out of your PATH. If `~/.local/bin` is not on your PATH (the setup
says so), add `export PATH="$HOME/.local/bin:$PATH"` to `~/.zshrc` or `~/.bashrc`; Ubuntu adds it by default.
`CARTOAGENT_BIN_DIR=/other/dir scripts/setup.sh` links elsewhere, and `CARTOAGENT_BIN_DIR=` skips the link.

Building needs a C++17 compiler, CMake ≥ 3.15 and a few libraries; see
[Building the tools](guides/building-tools.md). To skip building (for example when you point cartoagent at tools
installed elsewhere with `CARTOAGENT_PUNKST=…`), run `SKIP_BUILD=1 scripts/setup.sh`.

Prefer not to build anything? Use the [Docker image](guides/docker.md).

## 3. Check

```bash
cartoagent doctor
```

```text
cartoagent 0.1.0  python 3.12.14  Darwin arm64
checkout: /path/to/cartoagent
private:  /path/to/cartoagent/private  (missing: cartoagent private init)
cache:    /Users/you/.cache/cartoagent
punkst   /path/to/cartoagent/extern/punkst/bin/punkst  [v0.1.2-47-g0294f8d]
pmpoint  /path/to/cartoagent/extern/pmpoint/bin/pmpoint  [v1.0.0-33-ge4960de]
spatula  /path/to/cartoagent/extern/spatula/bin/spatula  [v1.2.0-36-g1eabdb7]
pmtiles  /path/to/cartoagent/extern/pmtiles/bin/pmtiles  [pmtiles 1.31.2, …]
CartoStore: reachable (HTTP 200)
```

## 4. Start an analysis

Analyses are recorded as Runbooks. They start private, so first create (or clone) the private repository:

```bash
cartoagent private init                       # empty private repo in private/ (nothing committed)
cartoagent runbook new kidney-first-look --dataset kidney=xenium-human-kidney-igan-bull2024-20260516
```

Then open Claude Code in the checkout and ask your question. The skills tell the agent which commands to run and
when to ask you. See [Writing a runbook](guides/writing-runbooks.md).

**Working in another folder.** Claude Code loads skills from the folder it starts in. To work outside the
checkout, make the folder a Workspace once:

```bash
cd ~/my-analysis
cartoagent workspace init .          # links the skills, writes .claude/settings.local.json and a short CLAUDE.md
claude                               # or open the folder in VS Code and run claude in its terminal
```

`--runbook <name>` ties the folder to one Runbook (Aliases then resolve without `--runbook`); `--private`,
`--threads` and `--offline` set the other variables below. Re-run `workspace init` after a `git pull` that adds or
renames a skill (`cartoagent doctor` in the folder says when), or to change a setting: settings you do not give
stay as they are, and an empty value (`--runbook ""`, `--no-offline`) removes one. Restart `claude` afterwards.
Everything lives in the folder: delete its `.claude/` and `CLAUDE.md` to undo.

## 5. A first session

These are the commands an agent runs for a first look at a Dataset. You can also type them yourself. They read
only public Catalogs, and the small ROI keeps the downloads small.

**Find a Dataset** in the CartoStore index (downloaded once, then refreshed every 24 h):

```bash
cartoagent datasets search kidney --platform xenium
```

```text
id                                                   platform   tissue  disease          organism              parent
xenium-human-kidney-igan-healthy-multisample-…-igan  Xenium-V1  kidney  IgA Nephropathy  Human (Homo sapiens)  xenium-human-kidney-igan-healthy-multisample-…
xenium-human-kidney-igan-bull2024-20260516           Xenium-V1  kidney  IgA Nephropathy  Human (Homo sapiens)  -
…
```

A row with a `parent` is a Sample of a Multi-sample dataset. `datasets collections` lists the Collections and
Multi-sample datasets themselves.

**Describe it.** Inside the Runbook, the Alias `kidney` works too:

```bash
cartoagent info xenium-human-kidney-igan-bull2024-20260516
```

```text
models    (id  family  K  layers  [display name]; family = how to read the labels)
  t12-f10        lda       K=10   layers: t12-f10
  t12-f24        lda       K=24   layers: t12-f24
  t12-f48        lda       K=48   layers: t12-f48
  xeniumranger   cell      K=24   layers: xeniumranger, xeniumranger-cell
layers    t12-f10, t12-f24, t12-f48, xeniumranger, xeniumranger-cell
```

The family says how to read a Model's Factors: `lda` Factors are transcriptional programs, and `cell` Factors are
clusters of segmented cells. `info --factors xeniumranger-cell` lists a Layer's Factors with their top genes.

**Make a small ROI** (coordinates in µm) and **ask what it contains**:

```bash
O=private/runbooks/kidney-first-look/results
cartoagent roi make --rect 800 3800 1100 4100 --name box1 -o $O/box1
cartoagent composition -d kidney --roi $O/box1.geojson --layers t12-f24,xeniumranger-cell -o $O/box1
```

```text
composition  xenium-human-kidney-igan-bull2024-20260516  (decode layers posterior-weighted over K1..K3)
  box1   t12-f24             coverage 0.991  top: 10:VascularSmoothMuscleCell 23.1%, 3:VenularEndothelium 15.1%, …
  box1   xeniumranger-cell   coverage 0.989  top: 15:MES-a 49.5%, 10:ENDO 13.8%, 4:TAL-b 7.3%
```

The table is in `box1.composition.tsv` and the exact commands are in `box1.composition.provenance.json`.
Coverage is the share of molecules that the Layer labels. The names come from the Catalog and are AI-generated:
treat them as DRAFT until you have checked the genes. The molecules of `box1` are now cached, so the next command
on this ROI (`crosstab`, `draw factors`, `markers`, …) is fast. The
[Analysis commands](guides/analysis-commands.md) guide shows where to go next, and
[Datasets and Catalogs](concepts/datasets.md) explains what is downloaded and cached. The Public Runbooks, listed
under *Runbooks* on this site, show complete analyses.

## 6. Read the docs locally

```bash
make docs-serve            # http://127.0.0.1:8000
make docs-private          # also renders your Private Runbooks, into private/site/ only
```

## Environment variables

All optional.

| Variable | What | Default |
|---|---|---|
| `CARTOAGENT_PUNKST`, `CARTOAGENT_PMPOINT`, `CARTOAGENT_SPATULA`, `CARTOAGENT_PMTILES` | tool binaries | `extern/<tool>/bin/<tool>`, then `PATH` |
| `CARTOAGENT_HOME` | the checkout (skills, runbooks) | the directory above the package |
| `CARTOAGENT_PRIVATE` | the private repository | `<checkout>/private` |
| `CARTOAGENT_CACHE` | extract and download cache | `<private>/cache`, else `~/.cache/cartoagent` (`/tmp/cartoagent-cache` in Lambda) |
| `CARTOAGENT_OFFLINE` | `1`: no network; cached Catalog files and Extracts only ([Datasets and Catalogs](concepts/datasets.md#working-offline)) | unset |
| `CARTOAGENT_RUNBOOK` | the Runbook whose Aliases name Datasets (like `--runbook`) | the Runbook an `--out` path lies in |
| `CARTOAGENT_INDEX_URL` | the CartoStore index (`metadb/`), a URL or a local directory | `https://cartostore.s3.amazonaws.com/metadb/` |
| `CARTOAGENT_S3_REGION` | regional S3 host for the `https://` form of `s3://` URLs | unset |
| `CARTOAGENT_THREADS` | threads for the tools | 8 |
| `CARTOAGENT_CMDLOG` | append every `cartoagent` command line to this file | unset |
| `CARTOAGENT_PRIVATE_REMOTE` | `setup.sh` clones this into `private/` | unset |
| `CARTOAGENT_CARTLOADER` | a local cartloader checkout, only read: warns when cartloader's annotation prompt version moves; used by `scripts/refresh-annotate-goldens.py` and the live parity test | unset |
| `CARTOAGENT_DOCS_PRIVATE` | include Private Runbooks in a docs build (forced into `private/site/`) | unset |
| `ANTHROPIC_API_KEY` (or `ANTHROPIC_AUTH_TOKEN`) | only for API-mode annotation (`annotate call`, `annotate run --api`, `annotate candidates --api`); read by the Anthropic SDK (`pip install -e '.[llm]'`), never by cartoagent | unset |
| `CARTOAGENT_LLM_TESTS` | `1` runs the tests marked `llm` (they call the Claude API and spend credit; also need `ANTHROPIC_API_KEY`) | unset |
