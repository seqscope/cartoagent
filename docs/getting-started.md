# Getting started

This page takes you from nothing to your own recorded analysis: install cartoagent, check it, make your
Workspace, try the public Runbook, then ask your own question in your coding agent. Follow the steps in order; each
ends with a check. Plan about 30 minutes; the first build of the tools takes a few minutes more.

## What you need

- **macOS or Linux.**
- **git.** The repository is public ([github.com/seqscope/cartoagent](https://github.com/seqscope/cartoagent)): no
  account or access is needed to install it.
- **A coding agent** that can run shell commands and edit files: Claude Code, Codex, Antigravity, Copilot (in
  VS Code or its CLI), Cursor or Gemini CLI, installed and signed in as its vendor describes.
  [Using your coding agent](coding-agents.md) says what each one needs and what has been run so far. (Claude Code: if
  it asks whether to use an `ANTHROPIC_API_KEY` from your environment, say no: that bills the API instead of
  your subscription.)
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

1. fetches the C++ tools (`extern/punkst`, `extern/pmpoint`, `extern/spatula`) and builds the ones not yet built,
   and fetches `lite/` (cartoagent-lite, the package cartoagent builds on) when that folder is empty;
2. downloads go-pmtiles into `extern/pmtiles/bin/`;
3. creates `.venv` with uv and installs cartoagent into it. Without uv on PATH it first installs uv into
   `extern/.uv/` (plain pip can take a very long time to work out the package versions);
4. links the skills into `.claude/skills/`, `.agents/skills/` and `.github/skills/`, the folders where the
   coding agents look for them, so an agent started in the checkout finds them;
5. links the `cartoagent` command into `~/.local/bin`, so every terminal finds it. Only that command is linked;
   the venv's `python3` stays out of your PATH.

**Check:** open a **new** terminal and run `which cartoagent`. It should print `~/.local/bin/cartoagent`. If it
prints nothing, `~/.local/bin` is not on your PATH (setup says so too): add
`export PATH="$HOME/.local/bin:$PATH"` to `~/.zshrc` (macOS) or `~/.bashrc` (Linux) and open a new terminal.
Ubuntu puts `~/.local/bin` on the PATH by default.

A build problem? See [Building the tools](guides/building-tools.md). `SKIP_BUILD=1 bash scripts/setup.sh` skips
the build when you point cartoagent at tools installed elsewhere (`CARTOAGENT_PUNKST=…`).

To make Help videos of CartoScope (`cartoagent video`), run `bash scripts/setup.sh --video`. It also installs
the optional extra `video` (playwright and imageio-ffmpeg) and then runs `.venv/bin/playwright install chromium`,
which downloads a browser of about 230 MB. If that download fails, setup still finishes and prints the command to
run by hand. Without `--video` nothing of this is installed. `bash scripts/setup.sh --help` lists the options.

## 2. Check

```bash
cartoagent doctor
```

```text
cartoagent 0.1.0  python 3.12.14  Darwin arm64
checkout: /path/to/cartoagent
Workspace: none (personal and group Runbooks need one: cartoagent workspace init <folder>)
cache:    /path/to/cartoagent/cache
punkst   /path/to/cartoagent/extern/punkst/bin/punkst  [v0.1.6]
pmpoint  /path/to/cartoagent/extern/pmpoint/bin/pmpoint  [v1.0.0-33-ge4960de]
spatula  /path/to/cartoagent/extern/spatula/bin/spatula  [v1.2.0-38-g7123765]
pmtiles  /path/to/cartoagent/extern/pmtiles/bin/pmtiles  [pmtiles 1.31.2, …]
CartoScope bookmark read: not configured (opt-in; …)
notebooks can run here: yes
CartoStore: reachable (HTTP 200)
```

**Check:** all four tools have a path (none says `MISSING`), notebooks can run, and CartoStore is reachable.
There is no Workspace until the next step; the Bookmark read is optional. A `note:` line, if there is one, says
what to change and how (for example, to keep the venv's Python inside the checkout).

## 3. Your Workspace

A Workspace is a folder of your own where you start your coding agent. It holds all your private work; the checkout only
provides the tools, the skills and the public Runbooks, so it can be updated or replaced without touching your work.

```bash
cartoagent workspace init ~/carto-work      # links the skills, writes the agent's instructions and its settings,
                                            # makes personal/ and groups/
```

```text
~/carto-work/
  personal/<name>/                     personal Runbooks: on this machine only
  groups/<repository>/runbooks/<name>/ group Runbooks: a clone of your group's private GitHub repository
  cache/                               downloads and Extracts
```

**If you work with a group**, clone its repository (a private GitHub repository the group shares, for example
`<your-org>/lab-runbooks`) into the Workspace's `groups/` yourself; cartoagent never clones, pulls or pushes:

```bash
cd ~/carto-work
git clone https://github.com/<org>/<repository>.git groups/<repository>
```

See [Group repositories](guides/group-repositories.md) and
[Personal, group and public Runbooks](concepts/private-public.md).

**Check:** `cartoagent doctor`, run in `~/carto-work`, prints `Workspace: ~/carto-work` with its personal folder and
group repositories.

## 4. Try the public Runbook (optional, about 15 minutes)

A Runbook is one recorded analysis: the prompt, the notebooks (or, in the earlier layout, a script) that
rebuild every result, and three local pages to read in a web browser. The public one shows what yours will
look like:

```bash
open runbooks/compare-models-kidney/index.html   # Linux: xdg-open
```

This is the front page of the Runbook: the answer, what was asked (with a link to the full prompt), the
findings, and each notebook with the line that opens it. The Report, with every figure, is linked from it. The
same pages are on this site under *Runbooks*: [compare-models-kidney](runbooks/compare-models-kidney/index.html).
[Working with an agent](guides/working-with-an-agent.md) reads this Runbook with you, starting from its prompt.

To make its results again on your computer:

```bash
.venv/bin/cartoagent notebook run --all --runbook compare-models-kidney
.venv/bin/cartoagent report export --runbook compare-models-kidney
```

`report export` prints the path of the Report it wrote (`summary/results/report.html`). When a result came out
differently on your machine, it still writes the Report, and prints what changed.

## 5. Your own investigation

### Where to start your agent

Start your coding agent in your Workspace (step 3); it finds its instructions (`AGENTS.md`) and the cartoagent
skills there:

```bash
cd ~/carto-work
claude          # or: codex, agy, copilot ...; for Copilot in VS Code, open the folder and use the chat panel
```

Commands you type in a terminal in the Workspace (or any folder below it) use it too. An agent started in the
checkout also finds the skills, but the checkout holds no private work: there, only Public Runbooks can be made.

The first time, most agents ask whether you trust the folder: say yes. **Check:** ask the agent *"which
cartoagent skills do you have?"*; the answer includes `cartoagent`, `define-regions`, `runbooks` and the other
cartoagent skills. In a terminal, `cartoagent agents check` says the same from the files' side: which instructions
and skills each agent finds in this folder. What each agent needs (network access for the commands, approval of
terminal commands, where its skills are) is on [Using your coding agent](coding-agents.md).

**A first request with known answers.** [A first analysis: IgAN kidney](first-analysis.md) gives a short request,
what the agent should ask and do, and the numbers a correct run gives. Use it once on each agent you try.

### Ask your question

Start with the Dataset and the question, and ask for a Runbook:

> Use this dataset: s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260516/catalog.yaml
>
> Start a personal Runbook called igan-glomeruli. Find the glomeruli and show which t12-f48 factors mark them.

Give the Dataset by its Catalog URL, as here: the full address leaves no doubt about which data is read. To find
one, ask "which kidney Datasets are there, with their Catalog URLs?" and copy the address into your request.

!!! tip "Your own cartloader run"
    If the cartloader run that built the Dataset is on this machine, give its Run directory instead (the folder
    holding `fic/` and `cartl/`). Commands then read its FICTURE2 output directly, which is faster and keeps every
    decode of the run; say "use the public numbers" (`--source pmtiles`) when a result must match the public copy.
    CartoScope can show such a Dataset only through its deployed public copy. See
    [Which input allows what](concepts/datasets.md#which-input-allows-what).

What happens next:

- **The agent creates the Runbook** where you said: "personal Runbook" → `personal/igan-glomeruli/`, "group Runbook in
  lab-runbooks" → `groups/lab-runbooks/runbooks/igan-glomeruli/`. If you do not say and the Workspace
  has a group repository, the agent asks; without one, the Runbook is personal and it tells you how to move it to
  a group later (`cartoagent runbook share`). It saves your prompt verbatim in `prompts/` and gives the Dataset a
  short Alias.
- **It stops at scientific choices** (which marker genes, which model, which region, what to call a factor):
  it shows the evidence and a recommendation, and waits for you. When a command cannot decide, it exits with
  code 3 and lists the choices.
- **It looks at every figure it makes** before reporting it, and writes each choice and its reason into the
  note above the step that makes it. An agent that cannot view images says so and asks you to open the file.
- **It explores from the command line and keeps what counts in notebooks.** A result that is used again is made
  by a notebook in the Runbook's `common/` folder. You can open any notebook in JupyterLab, edit a cell, and ask
  the agent to *"re-run what I changed"*; *"what is out of date?"* runs `cartoagent notebook status`
  ([Working with notebooks](guides/notebooks.md)). In JupyterLab you can also look at a region live, with pan
  and zoom, beside its static image ([The interactive map](guides/interactive-map.md); it needs
  `pip install 'cartoagent[map]' jupyterlab`).
- **Factor names stay DRAFT** until you approve them in your own words (`cartoagent names approve`).

### End a round

Ask the agent to **"write the Report"**: it writes the findings into `summary/claims.yaml`, says in the Report
notebook where each number and figure comes from, and exports `summary/results/report.html` (skill
`session-report`), a self-contained local page with the claims, the numbers from their tables and the figures.
When results change later, the next export writes the Report again and prints what changed; the agent updates
the claims that no longer fit and tells you what it changed ([Working with notebooks](guides/notebooks.md#the-report)).
To read the result, open `index.html` in the Runbook folder: it shows your prompt, the answer and the findings,
and links to the Report. Then:

```bash
cartoagent runbook check igan-glomeruli          # warnings list what is unfinished
cartoagent runbook transcript igan-glomeruli     # Claude Code: the session, into transcripts/
```

With another agent, export the conversation to a local file with the agent's own command and give it with
`--session FILE` ([Using your coding agent](coding-agents.md)); ask the agent to do so, or to say that it cannot.

**Keep a figure as a result.** When a figure is one you will show others (a Summary image, a panel for a paper),
ask the agent to **"make this figure a display item"**. It runs `cartoagent figures add` on the image, which writes
a notebook that draws the figure into the Runbook's `items/<name>/` folder and keeps the item only when a run of
that notebook gives the same image again, and
`cartoagent figures verify`, which rebuilds the figure and compares it with the kept one pixel by pixel. When you
ask for a change, the new image waits beside the kept one until you say it is the one you mean. Anyone in
your group with cartoagent installed can then rebuild it without an agent. See
[Reproducible display items](guides/reproducible-display-items.md).

A group Runbook is committed when you ask: *"commit igan-glomeruli"* runs
`cartoagent runbook commit igan-glomeruli -m "igan-glomeruli: round 1"`, a local commit. You share it with the group
yourself: `git -C groups/<repository> push` (and `git -C groups/<repository> pull --ff-only` brings in the others'
work). A personal Runbook stays on your machine (track `personal/` in git yourself if you like); *"share
igan-glomeruli with lab-runbooks"* moves it into the group.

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

If a command says the folder `lite/` is empty, run `git submodule update --init lite` in the checkout.

If you work in a Workspace, run `cartoagent workspace init` there again when `cartoagent doctor` (run in that
folder) says its skills are out of date, then start a new session of your agent. When a submodule moves to a new commit, rebuild that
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
| the agent lists no cartoagent skills | run `cartoagent agents check` in the folder: it says what each agent finds there. Run `cartoagent workspace init .` in your folder and start a new session of the agent; if the skills are still not listed, `cartoagent workspace init . --copy-skills` writes copies for an agent that does not follow links ([Using your coding agent](coding-agents.md)) |
| a command exits with code 3 | it needs a choice from you: the message lists the options |
| `doctor` in a Workspace says "out of date" | run `cartoagent workspace init` there and start a new session of your agent |
| "personal and group Runbooks live in a Workspace" | you are in the checkout or a folder that is not a Workspace: `cartoagent workspace init <folder>` (step 3), then start your agent there |
| `runbook new` exits 3 asking `--personal` or `--group` | say which: a personal Runbook, or a group Runbook in which repository |
| `ModuleNotFoundError: No module named 'cartoagent'`, or `doctor` warns that a terminal runs another `cartoagent` | an older `cartoagent` comes earlier on PATH, often in a virtual environment that VS Code activates in every terminal (`python.defaultInterpreterPath`). Remove it: `<that environment>/bin/python -m pip uninstall cartoagent`, then `hash -r`; `which cartoagent` should print `~/.local/bin/cartoagent` |
| `cartoagent` uses the wrong checkout (a test copy) | run `bash scripts/setup.sh` in the right one and `cartoagent workspace init` in your Workspace; see section 7 |
| Claude Code also lists `cartoagent-lite:*` skills (`/skills`) | the cartoagent-lite plugin is installed too; its skills have the same names as cartoagent's (e.g. `tissue-domains`, `define-regions`). Name the cartoagent skill in your prompt, or disable that plugin (`claude plugin disable cartoagent-lite`) while you work in a Workspace |
| a command fails with exit code 5 and a network error under an agent, but works in your terminal | the agent runs commands in a sandbox without network: allow network access in the agent's settings ([Using your coding agent](coding-agents.md)) |

## Running the commands yourself

The agent runs the same commands you can type. A first look at a Dataset, by hand
([A first analysis: IgAN kidney](first-analysis.md) has a longer one, with a map); the commands read only public
Catalogs, and the small ROI keeps the downloads small.

The Dataset is one public Xenium kidney section, named by its Catalog URL (the address of its `catalog.yaml`):

```text
s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260516/catalog.yaml
```

**See what else there is** in the CartoStore index (downloaded once, then refreshed every 24 h):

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
Multi-sample datasets themselves. The section used here is the second row, and
`cartoagent datasets show ID` prints the Catalog URL of any row.

**Describe the Dataset**, giving its Catalog URL:

```bash
cartoagent info s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260516/catalog.yaml
```

```text
dataset   xenium-human-kidney-igan-bull2024-20260516
catalog   s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260516/catalog.yaml
…
models    (id  family  K  layers  [display name]; family = how to read the labels)
  t12-f10        lda       K=10   layers: t12-f10
  t12-f24        lda       K=24   layers: t12-f24
  t12-f48        lda       K=48   layers: t12-f48
  xeniumranger   cell      K=24   layers: xeniumranger, xeniumranger-cell
layers    t12-f10, t12-f24, t12-f48, xeniumranger, xeniumranger-cell
```

The family says how to read a Model's Factors: `lda` Factors are transcriptional programs, and `cell` Factors are
clusters of segmented cells. `info --factors xeniumranger-cell` lists a Layer's Factors with their top genes.

**Make a small ROI** (coordinates in µm) and **ask what it contains**, inside a Runbook made in your Workspace.
`--dataset` gives the Runbook the same Catalog URL under the Alias `kidney`, which the later commands use:

```bash
cartoagent runbook new kidney-box --personal \
  --dataset kidney=s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260516/catalog.yaml
```

```bash
O=personal/kidney-box/results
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

## Read the docs

The site is at [seqscope.github.io/cartoagent](https://seqscope.github.io/cartoagent/). To read the docs of
your own checkout, for example after an update that is not published yet:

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
| `CARTOAGENT_WORKSPACE` | the Workspace (`personal/`, `groups/`, `cache/`); `workspace init` writes it into the Workspace's settings, which cartoagent reads under every agent | the Workspace the current folder is in |
| `CARTOAGENT_CACHE` | extract and download cache | `<workspace>/cache`, else `<checkout>/cache`, else `~/.cache/cartoagent` (`/tmp/cartoagent-cache` in Lambda) |
| `CARTOAGENT_OFFLINE` | `1`: no network; cached Catalog files and Extracts only ([Datasets and Catalogs](concepts/datasets.md#working-offline)) | unset |
| `CARTOAGENT_RUNBOOK` | the Runbook whose Aliases name Datasets (like `--runbook`) | the Runbook an `--out` path lies in |
| `CARTOAGENT_INDEX_URL` | the CartoStore index (`metadb/`), a URL or a local directory | `https://cartostore.s3.amazonaws.com/metadb/` |
| `CARTOAGENT_S3_REGION` | regional S3 host for the `https://` form of `s3://` URLs | unset |
| `CARTOAGENT_THREADS` | threads for the tools | 8 |
| `CARTOAGENT_AGENT` | the name recorded for names and verdicts the agent writes, for example `Codex agent` (for Claude Code: `Claude Code agent`) | `Claude Code agent` for a command run by Claude Code; else `agent`, also for a command you type in your own terminal or run from JupyterLab |
| `CARTOAGENT_CMDLOG` | append every `cartoagent` command line to this file | unset |
| `CARTOAGENT_BIN_DIR` | where `setup.sh` links the `cartoagent` command; empty skips the link | `~/.local/bin` |
| `CARTOAGENT_CARTLOADER` | a local cartloader checkout, only read: warns when cartloader's annotation prompt version moves; used by `scripts/refresh-annotate-goldens.py` and the live parity test | unset |
| `CARTOAGENT_PYTHON_IN_CHECKOUT` | `1`: `setup.sh` keeps the venv's Python inside the checkout, for machines where commands run in a sandbox that hides the home folder (`cartoagent doctor` suggests it when needed) | unset |
| `CARTOAGENT_RSCRIPT` | the Rscript with edgeR and limma, for the pseudobulk methods of `de cells` (like `--rscript`) | `Rscript` on `PATH` |
| `CARTOAGENT_SEURAT_RSCRIPT` | the Rscript whose R has Seurat, for the `seurat-wilcox` method of `de cells` (like `--seurat-rscript`) | the edgeR one |
| `CARTOAGENT_FONT`, `CARTOAGENT_FONT_BOLD` | a font file for the text of figures (regular, bold) | Arial, else Liberation Sans, else DejaVu Sans |
| `CARTOAGENT_FFMPEG` | the ffmpeg (with H.264) that `cartoagent video` uses | the one of the `video` extra, else `ffmpeg` on `PATH` |
| `OPENAI_API_KEY`, `CARTOAGENT_OPENAI_KEY_FILE` | only for a Help video with a voice-over: the key of OpenAI's speech service, or a file that holds it ([Help videos](guides/help-videos.md)) | `~/.config/cartoagent/openai_key` |
| `CARTOAGENT_APPSYNC_ENDPOINT`, `CARTOAGENT_COGNITO_IDENTITY_POOL` | only for the opt-in read of saved CartoScope Bookmarks (`roi from-bookmark`): `https://<api-id>.appsync-api.<region>.amazonaws.com/graphql` and `<region>:<uuid>` | not configured; also read from `~/.config/cartoagent/cartoscope.json` |
| `CARTOAGENT_DOCS_PRIVATE` | include the personal and group Runbooks of `CARTOAGENT_WORKSPACE` in a docs build (forced into its `site/`) | unset |
| `ANTHROPIC_API_KEY` (or `ANTHROPIC_AUTH_TOKEN`) | only for API-mode annotation (`annotate call`, `annotate run --api`, `annotate candidates --api`); read by the Anthropic SDK (`pip install -e '.[llm]'`), never by cartoagent | unset |
| `CARTOAGENT_LLM_TESTS` | `1` runs the tests marked `llm` (they call the Claude API and spend credit; also need `ANTHROPIC_API_KEY`) | unset |
| `CARTOAGENT_TEST_RUN_DIR` | a local Run directory: runs the tests marked `localdata`, which compare the fic and Catalog routes on it | unset |
