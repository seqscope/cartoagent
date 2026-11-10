# Getting started

This page takes you from nothing to your own recorded analysis: install cartoagent, check it, make your
Workspace, try the public Runbook, then ask your own question in Claude Code. Follow the steps in order; each
ends with a check. Plan about 30 minutes; the first build of the tools takes a few minutes more.

## What you need

- **macOS or Linux.**
- **Access to the repository** on GitHub (`seqscope/cartoagent`) and git.
- **Claude Code** with a Claude subscription (Pro or Max). Install it with
  `curl -fsSL https://claude.ai/install.sh | bash`, run `claude` once and log in. If it asks whether to use an
  `ANTHROPIC_API_KEY` from your environment, say no: that bills the API instead of your subscription.
- **Build tools** for the three C++ tools, and [uv](https://docs.astral.sh/uv/) for Python:

=== "macOS"

    ```bash
    xcode-select --install          # compiler and git, once
    brew install cmake autoconf automake libtool pkg-config tbb xz libpng libdeflate uv
    ```

=== "Ubuntu / Debian"

    ```bash
    sudo apt install build-essential cmake autoconf automake libtool pkg-config libtbb-dev \
        zlib1g-dev libbz2-dev liblzma-dev libpng-dev libcurl4-openssl-dev libssl-dev libdeflate-dev
    curl -LsSf https://astral.sh/uv/install.sh | sh
    ```

    On Ubuntu 20.04, `libtbb-dev` is too old for punkst; `setup.sh` then builds a newer TBB itself
    (see [Building the tools](guides/building-tools.md#tbb)).

Prefer not to build anything? The [Docker image](guides/docker.md) has everything inside; this page assumes a
local install.

## 1. Install

```bash
git clone --recurse-submodules https://github.com/seqscope/cartoagent.git
cd cartoagent
bash scripts/setup.sh
```

`setup.sh` does everything once, and is safe to run again:

1. fetches the C++ tools (`extern/punkst`, `extern/pmpoint`, `extern/spatula`) and builds the ones not yet built;
2. downloads go-pmtiles into `extern/pmtiles/bin/`;
3. creates `.venv` with uv and installs cartoagent into it. Without uv on PATH it first installs uv into
   `extern/.uv/` (plain pip can take a very long time to work out the package versions);
4. links the skills into `.claude/skills/`, so Claude Code started in the checkout finds them;
5. links the `cartoagent` command into `~/.local/bin`, so every terminal finds it. Only that command is linked;
   the venv's `python3` stays out of your PATH.

**Check:** open a **new** terminal and run `which cartoagent`. It should print `~/.local/bin/cartoagent`. If it
prints nothing, `~/.local/bin` is not on your PATH (setup says so too): add
`export PATH="$HOME/.local/bin:$PATH"` to `~/.zshrc` (macOS) or `~/.bashrc` (Linux) and open a new terminal.
Ubuntu puts `~/.local/bin` on the PATH by default.

A build problem? See [Building the tools](guides/building-tools.md). `SKIP_BUILD=1 bash scripts/setup.sh` skips
the build when you point cartoagent at tools installed elsewhere (`CARTOAGENT_PUNKST=…`).

## 2. Check

```bash
cartoagent doctor
```

```text
cartoagent 0.1.0  python 3.12.14  Darwin arm64
checkout: /path/to/cartoagent
cache:    /path/to/cartoagent/cache
Workspace: none (personal and group Runbooks need one: cartoagent workspace init <folder>)
punkst   /path/to/cartoagent/extern/punkst/bin/punkst  [v0.1.2-47-g0294f8d]
pmpoint  /path/to/cartoagent/extern/pmpoint/bin/pmpoint  [v1.0.0-33-ge4960de]
spatula  /path/to/cartoagent/extern/spatula/bin/spatula  [v1.2.0-36-g1eabdb7]
pmtiles  /path/to/cartoagent/extern/pmtiles/bin/pmtiles  [pmtiles 1.31.2, …]
CartoScope bookmark read: not configured (opt-in; …)
CartoStore: reachable (HTTP 200)
```

**Check:** all four tools have a path (none says `MISSING`) and CartoStore is reachable. There is no Workspace
until the next step; the Bookmark read is optional.

## 3. Your Workspace

A Workspace is a folder of your own where you start Claude Code. It holds all your private work; the checkout only
provides the tools, the skills and the public Runbooks, so it can be updated or replaced without touching your work.

```bash
cartoagent workspace init ~/carto-work      # links the skills, writes its settings, makes personal/ and groups/
```

```text
~/carto-work/
  personal/<name>/                     personal Runbooks: on this machine only
  groups/<repository>/runbooks/<name>/ group Runbooks: a clone of your group's private GitHub repository
  cache/                               downloads and Extracts
```

**If you work with a group**, clone its repository (a private GitHub repository the group shares, for example
`seqscope/cartoagent-seqscope`) into the Workspace's `groups/` yourself; cartoagent never clones, pulls or pushes:

```bash
cd ~/carto-work
git clone https://github.com/<org>/<repository>.git groups/<repository>
```

See [Group repositories](guides/group-repositories.md) and
[Personal, group and public Runbooks](concepts/private-public.md).

**Check:** `cartoagent doctor`, run in `~/carto-work`, prints `Workspace: ~/carto-work` with its personal folder and
group repositories.

## 4. Try the public Runbook (optional, about 15 minutes)

A Runbook is one recorded analysis: the prompt, how it was handled, a script that rebuilds every result, and a
Summary page. Re-running the public one shows what yours will look like:

```bash
CARTOAGENT=.venv/bin/cartoagent bash runbooks/compare-models-kidney/run.sh
open runbooks/compare-models-kidney/summary/report.html           # Linux: xdg-open
```

Its README is also on this site under *Runbooks*: [compare-models-kidney](runbooks/compare-models-kidney.md).

## 5. Your own investigation

### Where to start Claude Code

Start Claude Code in your Workspace (step 3); it loads the cartoagent skills from there:

```bash
cd ~/carto-work && claude
```

Commands you type in a terminal in the Workspace (or any folder below it) use it too. Claude Code started in the
checkout also loads the skills, but the checkout holds no private work: there, only Public Runbooks can be made.

The first time, Claude Code asks whether you trust the folder: say yes. **Check:** type `/skills` in Claude Code;
the list includes `cartoagent`, `define-regions`, `runbooks` and the other cartoagent skills.

### Ask your question

Start with the Dataset and the question, and ask for a Runbook:

> Start a personal Runbook called igan-glomeruli for this Dataset:
> s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml.
> Find the glomeruli and show which t12-f48 factors mark them.

A Dataset can be a Catalog URL like this one, a CartoStore id, or a CartoScope link; ask "which kidney Datasets
are there?" if you do not have one.

!!! tip "Your own cartloader run"
    If the cartloader run that built the Dataset is on this machine, give its Run directory instead (the folder
    holding `fic/` and `cartl/`). Commands then read its FICTURE2 output directly, which is faster and keeps every
    decode of the run; say "use the public numbers" (`--source pmtiles`) when a result must match the public copy.
    CartoScope can show such a Dataset only through its deployed public copy. See
    [Which input allows what](concepts/datasets.md#which-input-allows-what).

What happens next:

- **Claude creates the Runbook** where you said: "personal Runbook" → `personal/igan-glomeruli/`, "group Runbook in
  cartoagent-seqscope" → `groups/cartoagent-seqscope/runbooks/igan-glomeruli/`. If you do not say and the Workspace
  has a group repository, Claude asks; without one, the Runbook is personal and Claude tells you how to move it to
  a group later (`cartoagent runbook share`). It saves your prompt verbatim in `prompts/` and gives the Dataset a
  short Alias.
- **It stops at scientific choices** (which marker genes, which model, which region, what to call a factor):
  it shows the evidence and a recommendation, and waits for you. When a command cannot decide, it exits with
  code 3 and lists the choices.
- **It looks at every figure it makes** before reporting it, and writes each command into `run.sh` and each
  choice and its reason into the README.
- **Factor names stay DRAFT** until you approve them in your own words (`cartoagent names approve`).

### End a round

Ask Claude to **"write the Summary"**: it builds `summary/report.html` (skill `session-report`), a self-contained
local page with the claims, the numbers from their tables and the figures. Then:

```bash
cartoagent runbook check igan-glomeruli          # warnings list what is unfinished
cartoagent runbook transcript igan-glomeruli     # the session, into transcripts/
```

**Keep a figure as a result.** When a figure is one you will show others (a Summary image, a panel for a paper),
ask Claude to **"make this figure a display item"**. It runs `cartoagent figures add` on the image, which copies
everything the figure needs into the Runbook's `items/<name>/` folder with a note and a `rebuild.sh`, and
`cartoagent figures verify`, which rebuilds the figure and compares it with the original pixel by pixel. Anyone in
your group with cartoagent installed can then rebuild it without an agent. See
[Reproducible display items](guides/reproducible-display-items.md).

A group Runbook is committed when you ask: *"commit igan-glomeruli"* runs
`cartoagent runbook commit igan-glomeruli -m "igan-glomeruli: round 1"`, a local commit. You share it with the group
yourself: `git -C groups/<repository> push` (and `git -C groups/<repository> pull --ff-only` brings in the others'
work). A personal Runbook stays on your machine (track `personal/` in git yourself if you like); *"share
igan-glomeruli with cartoagent-seqscope"* moves it into the group.

Your next prompt continues the same Runbook ("In igan-glomeruli, now compare …"). For a group Runbook, commit
each round when you ask; earlier rounds then stay in the group repository's history.

### Make it public, when it is ready

```bash
cartoagent runbook promote igan-glomeruli --check-only   # checks only
cartoagent runbook promote igan-glomeruli                # copies into the checkout's runbooks/
```

The checks refuse private Dataset references, machine paths and files over 100 MB. Transcripts are copied only
with your consent, and promotion never commits. See
[Personal, group and public Runbooks](concepts/private-public.md).

## 6. Keep it up to date

```bash
git pull && git submodule update --init --recursive
bash scripts/setup.sh          # rebuilds a tool only if it is missing; reinstalls the package and skill links
cartoagent doctor
```

If you work in a Workspace, run `cartoagent workspace init` there again when `cartoagent doctor` (run in that
folder) says its skills are out of date, then restart `claude`. When a submodule moves to a new commit, rebuild that
tool with `scripts/build-tools.sh <tool>`; `cartoagent doctor` shows each tool's version.

## 7. Move to another checkout, or uninstall

`scripts/setup.sh` links the `cartoagent` command in `~/.local/bin` to the checkout it ran in, and each Workspace
names the checkout it was set up with. `which cartoagent` and `ls -l ~/.local/bin/cartoagent` show which checkout
is in use; `cartoagent doctor` prints it as `checkout:`.

**Move** (for example from a test copy to your main clone): run `bash scripts/setup.sh` in the new checkout (the
command link now points there), then `cartoagent workspace init` again in each Workspace (its skills and settings
now point there; its personal and group Runbooks stay). Then uninstall the old copy as below, from the old copy's own command.

**Uninstall** a checkout:

```bash
/path/to/old/cartoagent/.venv/bin/cartoagent --dry-run uninstall    # what would be removed
/path/to/old/cartoagent/.venv/bin/cartoagent uninstall
rm -rf /path/to/old/cartoagent                                      # yourself, once nothing in it is needed
```

`cartoagent uninstall` removes the command link in `~/.local/bin` (only if it points into that checkout) and undoes
`workspace init` in every Workspace that uses it (`--workspace DIR` for one it does not know about). It deletes no
work: personal Runbooks, group clones and caches stay in the Workspaces (it warns about a `private/` folder left in
the checkout by an earlier version). One Workspace alone:
`cartoagent workspace remove DIR`. Your CartoScope Bookmark settings (`~/.config/cartoagent/`) are shared by every
checkout and are left alone.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `cartoagent: command not found` | `~/.local/bin` is not on your PATH: see step 1, then open a new terminal |
| `doctor` says a tool is `MISSING` | `scripts/build-tools.sh <tool>`; dependencies in [Building the tools](guides/building-tools.md) |
| `/skills` shows no cartoagent skills | start Claude Code in the checkout, or run `cartoagent workspace init .` in your folder and restart `claude` |
| a command exits with code 3 | it needs a choice from you: the message lists the options |
| `doctor` in a Workspace says "out of date" | run `cartoagent workspace init` there and restart `claude` |
| "personal and group Runbooks live in a Workspace" | you are in the checkout or a folder that is not a Workspace: `cartoagent workspace init <folder>` (step 3), then start `claude` there |
| `runbook new` exits 3 asking `--personal` or `--group` | say which: a personal Runbook, or a group Runbook in which repository |
| `ModuleNotFoundError: No module named 'cartoagent'`, or `doctor` warns that a terminal runs another `cartoagent` | an older `cartoagent` comes earlier on PATH, often in a virtual environment that VS Code activates in every terminal (`python.defaultInterpreterPath`). Remove it: `<that environment>/bin/python -m pip uninstall cartoagent`, then `hash -r`; `which cartoagent` should print `~/.local/bin/cartoagent` |
| `cartoagent` uses the wrong checkout (a test copy) | run `bash scripts/setup.sh` in the right one and `cartoagent workspace init` in your Workspace; see section 7 |
| `/skills` also lists `carto-ops:*` skills | the carto-ops plugin is installed too; its skills overlap cartoagent's (e.g. `tissue-domains`). Name the cartoagent skill in your prompt, or `claude plugin disable carto-ops` while you work with cartoagent |

## Running the commands yourself

Claude runs the same commands you can type. A first look at a Dataset, by hand; the commands read only public
Catalogs, and the small ROI keeps the downloads small.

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

**Describe it:**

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

**Make a small ROI** (coordinates in µm) and **ask what it contains**, inside a Runbook made in your Workspace with
`cartoagent runbook new kidney-first-look --personal --dataset kidney=xenium-human-kidney-igan-bull2024-20260516`
(so the Alias `kidney` works):

```bash
O=personal/kidney-first-look/results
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
[Datasets and Catalogs](concepts/datasets.md) explains what is downloaded and cached.

## Read the docs locally

```bash
make docs-serve            # http://127.0.0.1:8000
make docs-private WORKSPACE=~/carto-work   # also renders its personal and group Runbooks, into its site/ only
```

## Environment variables

All optional.

| Variable | What | Default |
|---|---|---|
| `CARTOAGENT_PUNKST`, `CARTOAGENT_PMPOINT`, `CARTOAGENT_SPATULA`, `CARTOAGENT_PMTILES` | tool binaries | `extern/<tool>/bin/<tool>`, then `PATH` |
| `CARTOAGENT_HOME` | the checkout (skills, runbooks) | the directory above the package |
| `CARTOAGENT_WORKSPACE` | the Workspace (`personal/`, `groups/`, `cache/`); set by its Claude Code settings | the Workspace the current folder is in |
| `CARTOAGENT_CACHE` | extract and download cache | `<workspace>/cache`, else `<checkout>/cache`, else `~/.cache/cartoagent` (`/tmp/cartoagent-cache` in Lambda) |
| `CARTOAGENT_OFFLINE` | `1`: no network; cached Catalog files and Extracts only ([Datasets and Catalogs](concepts/datasets.md#working-offline)) | unset |
| `CARTOAGENT_RUNBOOK` | the Runbook whose Aliases name Datasets (like `--runbook`) | the Runbook an `--out` path lies in |
| `CARTOAGENT_INDEX_URL` | the CartoStore index (`metadb/`), a URL or a local directory | `https://cartostore.s3.amazonaws.com/metadb/` |
| `CARTOAGENT_S3_REGION` | regional S3 host for the `https://` form of `s3://` URLs | unset |
| `CARTOAGENT_THREADS` | threads for the tools | 8 |
| `CARTOAGENT_CMDLOG` | append every `cartoagent` command line to this file | unset |
| `CARTOAGENT_BIN_DIR` | where `setup.sh` links the `cartoagent` command; empty skips the link | `~/.local/bin` |
| `CARTOAGENT_CARTLOADER` | a local cartloader checkout, only read: warns when cartloader's annotation prompt version moves; used by `scripts/refresh-annotate-goldens.py` and the live parity test | unset |
| `CARTOAGENT_DOCS_PRIVATE` | include the personal and group Runbooks of `CARTOAGENT_WORKSPACE` in a docs build (forced into its `site/`) | unset |
| `ANTHROPIC_API_KEY` (or `ANTHROPIC_AUTH_TOKEN`) | only for API-mode annotation (`annotate call`, `annotate run --api`, `annotate candidates --api`); read by the Anthropic SDK (`pip install -e '.[llm]'`), never by cartoagent | unset |
| `CARTOAGENT_LLM_TESTS` | `1` runs the tests marked `llm` (they call the Claude API and spend credit; also need `ANTHROPIC_API_KEY`) | unset |
| `CARTOAGENT_TEST_RUN_DIR` | a local Run directory: runs the tests marked `localdata`, which compare the fic and Catalog routes on it | unset |
