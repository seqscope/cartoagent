# Writing a runbook

A Runbook records one worked analysis so that anyone can reproduce it and, once public, learn from it. Someone
who gives a similar prompt to an agent should get similar results, so the prompt is the most important thing a
Runbook keeps. A reader reads a Runbook in a web browser, in three pages that cartoagent writes, and works on it
in JupyterLab, in its notebooks. A Runbook has no `README.md`.

The public Runbook [compare-models-kidney](../runbooks/compare-models-kidney/index.html) shows what a finished
Runbook looks like. It is an example of the layout only: a new Runbook never copies its files, and never takes its
regions, gene sets, scripts, names, notebooks, claims or numbers. Every result is made in the new Runbook from the
Dataset. When a public Runbook already answers what you ask, the agent says so and asks how to go on.
[Working with an agent](working-with-an-agent.md) explains what to ask the agent and how to read the results.

## Create

```bash
cartoagent runbook new kidney-glomeruli --personal \
    --title "Glomeruli in a kidney Dataset" \
    --dataset kidney=s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260516/catalog.yaml
```

`--dataset` gives the Dataset a short name, the Alias `kidney`, and the full address of its Catalog. Later
commands in this Runbook name the Dataset by the Alias (`-d kidney`).

Run in a Workspace, this creates `personal/kidney-glomeruli/` from the template (`--group <repo>` instead:
`groups/<repo>/runbooks/kidney-glomeruli/`):

```text
index.html       the Front page: the answer, what was asked, the findings, the steps, how to run it again
prompt.html      the Prompt page: the prompt, verbatim
runbook.yaml     name, title, summary (the answer in brief), prompt (the prompt in brief), status, created,
                 datasets (Alias -> id or URL), skills
prompts/         the prompts, verbatim (dated files, e.g. 2026-11-03-question.md)
names/           Names tables
transcripts/     cartoagent runbook transcript <name> [--replies]
common/          the notebooks that are the analysis, one folder per group of work (empty at first)
items/           one folder per display item (empty at first)
summary/         the Report (results/report.html), its notebook (notebooks/summary.ipynb) and its words
                 (claims.yaml)
```

`common/` and `items/` are filled with `cartoagent notebook new`: each group of work and each display item is a
folder with its notebook, its saved scripts, its `results/` and a `cache` link to its working files in `<runbook>/cache/`
([Working with notebooks](notebooks.md)). `figures.yaml`, the figures manifest with its list of display items,
appears with the first display item ([Reproducible display items](reproducible-display-items.md)).

`index.html`, `prompt.html` and the Report are written by cartoagent and kept current by its commands; never edit
them by hand ([Finding your way](notebooks.md#finding-your-way-the-front-page)). They are local files and are
never published.

A Runbook made before notebooks has a `run.sh` script and one `results/` folder at the top instead of `common/`.
It keeps working as it is: `run.sh` runs its commands and writes only under `results/`, which is never
tracked.

Use `--public` only when you have decided the analysis is public from the start.

### `runbook.yaml` Datasets and context

`datasets:` maps an Alias to a Dataset reference. An Alias can also be a mapping that carries the Dataset's
Expansion factor and a Sample sheet; `organism:` and `tissue:` give context by `<alias>` or `<alias>/<sample>`:

```yaml
datasets:
  # Alias -> reference
  kidney: s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260516/catalog.yaml
  brain:
    ref: <Catalog address (s3://.../multi-catalog.yaml)>     # the reference
    expansion: 1                                             # Expansion factor (overrides cartoagent's table)
    samples:                                                 # Sample sheet: what you concluded, with its basis
      s1: {region: hippocampus, patient: m1, basis: "Sample name; user, 2026-11-04"}
organism: {kidney: human}
tissue: {kidney: kidney, brain/s1: hippocampus}
```

`expansion:` and `samples:` may instead be top-level maps keyed by Alias (not both places for one Alias). A
Sample sheet's keys must be Samples of the Dataset, and its values are never presented as Catalog facts. A key
repeated in one mapping of `runbook.yaml` is an error (exit 4 for every command that reads the Runbook, and an
error in `runbook check`), and so is an Alias with no reference.

An Alias belongs to its Runbook. A command that uses one carries `--runbook <name>`, or is typed inside the
Runbook's folder; typed elsewhere without `--runbook`, the word is an unknown dataset and the error names the
Runbook that defines it.

**Local data.** An Alias for a Run directory or Catalog on your machine takes two keys:

```yaml
datasets:
  kidney:
    local: ../../data/kidney-run                             # relative to the Runbook folder, or ~/...
    # its public copy (ref: is a synonym)
    public: s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260516/catalog.yaml
```

Commands use `local:` when that path exists on this machine and `public:` otherwise, with a warning, so the notebooks also
run where the local data is absent. `public:` also names the public copy that CartoScope shows. An Alias with only
`local:` is a warning in a private Runbook and an error under the public rules; under those rules `local:` must be
relative or start with `~`. Promotion needs `public:` for every Alias with `local:`
([Which input allows what](../concepts/datasets.md#which-input-allows-what)).

## The prompt

Save the prompt before anything else, word for word, in `prompts/`: one Markdown file per prompt, with the date
in its name. The command that creates the Runbook can save it for you. Put the prompt in a text file and pass
it in the command under [Create](#create):

```bash
cartoagent runbook new kidney-glomeruli --personal --prompt-file question.md \
    --title "Glomeruli in a kidney Dataset" \
    --dataset kidney=s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260516/catalog.yaml
```

`--prompt-file` copies the file unchanged to `prompts/<today>-question.md` and names it under `prompt:` in
`runbook.yaml`, with today's date (`--prompt-file -` reads the prompt from standard input). Then describe the
prompt in `runbook.yaml`:

```yaml
summary: >-                      # the answer in two or three sentences: the first lines of the Front page
  This Runbook finds the glomeruli of one kidney section from marker genes alone and compares how two models
  describe them. The pixel-level model gives the sharper podocyte signal.
prompt:
  file: prompts/2026-11-03-question.md         # several files: a list
  agent: Codex                                 # the agent the prompt was given to
  date: '2026-11-03'                           # the day it was given, in quotes
  summary:                                     # 4-6 bullets: what the prompt asks
    - Find the glomeruli of the kidney section.
    - Compare how the two models describe their cell types.
```

A follow-up prompt gets its own file in `prompts/`. Add it to `file:`, which becomes a list in the order the
prompts were given, and bring the bullets up to date.

When the prompt was not saved at the time and is written down afterwards, say so with
`label: not a verbatim prompt; reconstructed post-hoc`. The label is printed beside the prompt on both pages.
Without a `prompt:` key the pages show the files of `prompts/` in order, with no bullets, and the Front page
does not say what was asked. The bullets say, in the prompt's own terms: the data, what is compared and where,
each question, what counts as an answer, what not to trust, and the figures asked for.

## The findings and the steps

The words of the Front page and of the Report are in `summary/claims.yaml`
([The Report](notebooks.md#the-report)):

- **Claims** answer the questions of the prompt, and nothing else. Each has a status (supported, partial,
  not-supported or open), numbers read from tables (`{{num:ID}}`) and the figure that shows it. A finding
  nobody asked for belongs in another Runbook, or in a question to the user. If there is no clear answer, say
  so and give the numbers.
- **Sections** hold an answer that is a discussion, for example the advantages and disadvantages a prompt asks
  for.
- **Figures** have a title, a caption and a group under `figures:`. An optional `short:` is how a sentence names
  the figure. With `short: the glomeruli dot plot`, a claim that cites `{{item:glom_dot}}` reads "the glomeruli
  dot plot" on the Front page and in the Report. Without it the sentence quotes the whole title.
- **Steps** list the notebooks in the order of a run, one per step of the analysis. The title of a step is the
  first heading of its notebook; `result` is the key result of that notebook in one sentence, which may quote
  numbers. A step without it shows only its title on the Front page:

```yaml
steps:
  - notebook: common/01-regions/notebooks/01-regions.ipynb
    result: '{{num:n_glom}} glomeruli found from marker genes alone.'
```

Names stay DRAFT until the user approves them. Each scientific choice (which region, which model, which
threshold) and its reason is written in the note above the step that makes it.

`asks:` in `runbook.yaml` (optional) holds 4-6 sentences a reader could give the agent about this Runbook.
Write each without "In the Runbook NAME,": the Front page prints those words once. Without
`asks:` the Front page writes three or four sentences of its own that use the Runbook's names (a figure, a
finding, the first notebook).

## What a reader sees

- **The Front page** (`index.html`): the answer, what was asked with a link to the full prompt, the findings
  with their numbers, each step with the line that opens its notebook (`cartoagent notebook open <path>`),
  the commands that run it again, and things to ask the agent.
- **The Prompt page** (`prompt.html`): the prompt, verbatim.
- **The Report** (`summary/results/report.html`): every finding with its numbers and figures. Under each figure
  and table, "made by" names the notebook, the cell and the heading of the step that made it.
- **In JupyterLab**, the first cell of the Report notebook (`summary/notebooks/summary.ipynb`) lists the prompt in
  brief and the steps, each linked to its notebook. cartoagent keeps that cell up to date.

The pages link only to each other and to result files; the notebooks link only to notebooks.

When a Dataset is a local Run directory, mark each output that only its FICTURE2 output can make as *local-only*
in the note above its step (the run's further decodes, hexagon units reused by `de samples --method pois|nb` or
`fit prep`, `sc mex` from the run's cell × gene table). Elsewhere the notebooks fall back to the public Catalog,
and `--source pmtiles` gives the public numbers. `runbook promote` lists the outputs whose provenance records
the fic route.

## Record as you go

- **Prompts.** Save each prompt verbatim in `prompts/`.
- **Transcripts.** With Claude Code, `cartoagent runbook transcript <name>` exports the latest session of the
  current directory: your messages only by default, add `--replies` for the agent's replies too. Pass
  `--session FILE` for another session. With another agent, export the conversation to a local file with the
  agent's own command and pass that file with `--session FILE`: a log with one JSON object per line that says who spoke and what (Codex's session file, Antigravity's `transcript_full.jsonl`) is written as Markdown like a Claude Code session, without tool output; any other file is kept as exported, not filtered, so read it
  before Promotion. An agent with no export leaves no Transcript ([Using your coding agent](../coding-agents.md)),
  and `runbook check` then notes "no Transcript was saved".
- **Choices.** Note each scientific choice and its reason in the note above the step, when it is made.

## Keep the notebooks honest

- Start from the Catalogs (CartoStore ids or URLs), never from files only you have. Local data goes through an
  Alias with `local:` and `public:`, so the public Catalog stands in elsewhere.
- A result that another notebook, a display item or the Report uses is made by a step of a notebook and written
  to that unit's `results/`. Working files go to `cache/`.
- Say in the first code cell of each notebook what it needs and what it makes; `cartoagent notebook status`
  reports a notebook that reads or writes something else.
- Above each step, a note says what the step does. Some options are short codes, several parts joined by `:`,
  `,`, `;` or `=` (in `plot dotplot`, `sankey` and `plot panel`). Read one of them out in the note, part by part,
  so that a reader can change it without the manual. For example, above a dot plot: "In
  `genes="T cell:CD3E,TRAC;B cell:MS4A1"`, the words before each `:` are a heading, the genes after it are its
  columns, and `;` starts the next heading." A new notebook's first note gives such an example.
- A note holds no date of a run and no path of your computer. The date of a decision (an approval, a Bookmark)
  may be written. Do not link from a note to an `.html` page: such a page
  does not work when opened from inside JupyterLab.
- What a person or the agent decided (names, approvals, verdicts) is a saved file that notebooks read. A run
  never makes it again.
- Before sharing, run the notebooks that are out of date, or that hold no outputs of a run, in a fresh session
  (`cartoagent notebook run --out-of-date --all`), not cell by cell. This holds for every notebook, also one
  that nothing else reads: run it or delete it.

## Check, commit, promote

```bash
cartoagent notebook status --strict --runbook kidney-glomeruli   # fails when a needed notebook is not in order
cartoagent figures verify --runbook kidney-glomeruli # rebuild every display item and compare with the kept image
cartoagent report export --strict --runbook kidney-glomeruli     # the Report; exit code 4 when something behind it is not in order
cartoagent runbook index kidney-glomeruli            # the Front page, the Prompt page and the Report notebook's first cell, after an edit by hand
cartoagent runbook check kidney-glomeruli            # structure, the prompt, sizes; items not verified; a page that is behind
cartoagent runbook check kidney-glomeruli --public   # also the public rules
cartoagent runbook commit kidney-glomeruli -m "kidney-glomeruli: round 1"   # group Runbooks: a local commit
git -C groups/<repository> push                                                # sharing it is yours to do
cartoagent runbook promote kidney-glomeruli --no-transcripts      # when you decide it is public
```

`runbook check` also asks for what the Front page needs:

- `summary:` in `runbook.yaml` is not empty.
- `prompt: summary:` has at least two bullets.
- Every claim whose status is not open names a figure or a number under `evidence:`.
- Every notebook of `common/` has a `result:` line under `steps:`.

In a private Runbook each missing part is a warning. Under `--public` and at Promotion it is an error. A
prompt file in `prompts/` that `prompt: file:` does not list is a warning. Every rule is in the
[reference](../reference/notebooks.md#what-runbook-check-asks-for-the-pages).

## Good runbooks

- **Answer one prompt.** An unrelated question belongs in another Runbook.
- **Keep the prompt verbatim.** A reader should be able to give it to an agent and get similar results.
- **One notebook per step.** A reader follows the analysis step by step from the Front page.
- **Show the evidence.** Every finding cites a figure or table and its numbers.
- **Make a figure a display item when you want to keep it** and rebuild it without an agent (`cartoagent
  figures add`, then `figures verify`). A Runbook needs none: the example has none.
- **Share a Report whose export gave no warning.** A warning that something is not in order means the page
  shows results that a run would change.
- **Stay small.** The Summary is what a reader needs to see, not every intermediate.
