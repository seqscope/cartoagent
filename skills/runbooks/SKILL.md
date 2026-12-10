---
name: runbooks
description: >
  Start, record, check and promote cartoagent Runbooks (one worked analysis, private by default), and work with
  the notebooks that are the analysis: run, status, repair, what made a figure, the Front page, the Transcript.
  Use for "new runbook", "start an analysis", "save the prompt", "make this public", "run the notebook", "what is
  out of date", "fix this notebook", "what made this figure", "front page".
---

# Runbooks

**Scope in full.** Start, record, check and promote cartoagent Runbooks: one worked analysis of named Datasets,
private by default, public only when the user asks. Use when beginning an analysis, committing a group Runbook,
saving prompts, writing the findings, exporting the transcript, or promoting to public. Also the notebooks that are
the analysis (`notebook new | run | status | show | graph | backup`): re-running only what an edit touched, reading
the status, repairing a notebook; finding the step that made a figure, table or number (`notebook made-by`) and
bringing the Report up to date; the pages for a web browser (`runbook index`) and opening JupyterLab (`notebook
open`). Trigger phrases: "new runbook", "start an analysis", "save the prompt", "make this public", "run the
notebook", "re-run this cell", "what is out of date", "notebook status", "fix this notebook", "I edited the
notebook", "what made this figure", "change this figure", "bring the Report up to date", "open the notebook",
"index.html", "front page".

A Runbook is one worked analysis of named Datasets, made so that someone who gives a similar prompt to an agent
gets similar results. The prompt is the most important thing it keeps. A reader reads a Runbook in a web
browser, in three pages that cartoagent writes, and works on it in JupyterLab, in its notebooks. There is no
`README.md`.
Layout and tracking rules: `docs/concepts/private-public.md`; each part in detail:
`docs/guides/writing-runbooks.md`. **A public Runbook (`<checkout>/runbooks/`) shows the layout only.** Never copy its files, and never take its regions, gene sets, scripts, names, notebooks, claims or numbers: every result is made in this Runbook from the Dataset.
When a public Runbook already answers what the user asks, say so and ask how to go on.

```text
runbook.yaml                        title, answer in brief (summary:), Datasets, the prompt in brief (prompt:)
prompts/                            the prompt, verbatim (tracked)
index.html  prompt.html             the Front page and the Prompt page, for a person's web browser (tracked;
                                    written by cartoagent, never by hand)
transcripts/  names/                record (tracked; transcripts public only with consent)
common/<NN>-<what>/                 a common group: notebooks/ (the analysis), scripts/, results/, cache (a link)
figures.yaml  items/<NN>-<name>/    the figures manifest with its list of display items; one folder per item, with
                                    the notebook that draws it and the kept image in results/
summary/                            the Report notebook (notebooks/summary.ipynb), the words of the Report
                                    (claims.yaml), the Report (results/report.html), what made each part (sources.json)
cache/                              every unit's working files, one folder per unit; a unit's `cache` link leads here
backups/                            copies made before a repair (never tracked)
```

`review/` (the review page) and each unit's `previews/` (small copies of step pictures) are copied, never tracked.
The `results/` of a large common group (a file over 10 MB, or 50 MB in total) is left out of tracking with one line
saying so; everything else is tracked. The notebooks are the analysis: no `run.sh`, no top-level `results/`. Cell forms, the helper, status categories and repair in full: [reference/notebooks.md](reference/notebooks.md).

The `summary:` key of `runbook.yaml` is the answer in two or three sentences (the Front page opens with it, and
the docs list of Runbooks shows it). It is not the `summary/` folder.

**A Runbook of the earlier layout** (it has `run.sh` and a top-level `results/`, and no `common/`) keeps working
as it is: write to `<runbook>/results/`, keep `run.sh` in step with the commands, and use the display-item
commands of that layout (skill `display-items`). Do not convert one unless the user asks.

Requests this skill also covers, in the user's words: choosing personal or group ("private or public"), keeping
display items verified, moving an explored result into a notebook, "change this number", "add a gene to the
plot", and reading the Front page, the Prompt page or the Report.

## Start

1. **Pick a name** for the question, 3–64 lowercase letters, digits and hyphens: `kidney-igan-glomeruli`, not
   `analysis1`.
2. **Create the Runbook with the prompt.** First write the user's exact words to a text file outside the
   Runbook (your scratch folder will do). Change nothing in them, not even a typo. Then create the Runbook and
   pass that file. **The tier is the user's to state:** personal (this machine only), group (a group
   repository, shared when committed, then pushed by the user) or public:
   ```bash
   cartoagent runbook new <name> --personal --title "<title>" --prompt-file <file> --dataset <alias>=<Catalog address>
   cartoagent runbook new <name> --group <repo> --prompt-file <file> ...       # "a group Runbook in <repo>"
   ```
   - **Give the Dataset by its full Catalog address** (`s3://.../catalog.yaml`, or the `https://` one):
     `--dataset` writes what you pass into `runbook.yaml` unchanged, and an id alone does not say where the data
     is. When the user named the data by an id or in words, look the address up (the `catalog` line of
     `cartoagent info <id>`), tell the user which address you took their words to mean, and pass that one.
   - `--prompt-file <file>` copies the file unchanged to `prompts/<today>-question.md` and writes the `prompt:`
     block of `runbook.yaml`: `file:`, today's `date:`, and `agent:` when `$CARTOAGENT_AGENT` is set.
     `--prompt-file -` reads the prompt from standard input. A missing or empty file is refused (exit 4).
   - The user named the tier ("personal", "group Runbook in cartoagent-seqscope"): pass that flag.
   - The user did not say: run it without a flag. With no group repository attached it makes a personal Runbook
     and prints a note; **tell the user** it is personal and how to make it a group Runbook later
     (the user clones the group repository: `git clone https://github.com/<org>/<repository>.git
     groups/<repository>`; then `runbook share <name> --group <repo>`). With a group repository attached it
     exits 3 with the choices (`--personal`, `--group <repo>`): ask the user, then run again with their choice.
   - The user names a group that is not in the Workspace: give them the `git clone https://...` command to run;
     never clone it yourself.
   - It prints the Runbook's folder: that is `<runbook>` in every command. The folder is in the notebook layout
     from the start (`common/` and `items/` are there, empty).
   - No Workspace (exit 4): ask the user to run `cartoagent workspace init <folder>` and start a new session of
     their agent there.
   - The user says the analysis is public from the start: `--public`.
3. **Finish the `prompt:` block of `runbook.yaml` before you do anything else:**
   ```yaml
   prompt:
     file: prompts/<date>-question.md       # written by --prompt-file; several files: a list
     agent: <your own name: Codex, Claude Code, ...>    # add it when the command did not
     date: '<the day the prompt was given, in quotes>'
     summary:                               # 4-6 bullets: what the prompt asks, in its own terms
       - ...
   ```
   The bullets say, in the prompt's own terms: the data, what is compared and where, each question, what
   counts as an answer, what not to trust, and the figures asked for. The Front page shows them under "What
   was asked", with the agent and the date.
   **A follow-up prompt** of the same analysis gets its own file, `prompts/<date>-<topic>.md`, with the exact
   words. Add it to `prompt: file:`, which becomes a list in the order the prompts were given, and bring the
   `summary:` bullets up to date so that they cover every prompt. `runbook check` names a prompt file that the
   list leaves out.
   A Runbook created without `--prompt-file` has the `prompt:` block as comments: save the prompt yourself as
   `prompts/<date>-<topic>.md` and write the block.
   When the prompt was not saved at the time and you write it down afterwards, say so: add
   `label: not a verbatim prompt; reconstructed post-hoc`, and leave `agent:` out when no agent was given that
   prompt. Never present a reconstructed prompt as verbatim.
4. **Local data** (a Run directory or a local Catalog the user names): edit the Alias in `runbook.yaml` with your
   file-editing tool so it holds both places (`runbook new --dataset` writes only a single reference):
   ```yaml
   datasets:
     <alias>:
       local: <path relative to the Runbook folder>
       public: <Catalog address of the public copy>   # ref: is a synonym
   ```
   Commands use `local:` where it exists on this machine and `public:` otherwise (with a warning), so the
   notebooks run anywhere. Ask the user for the public reference when you do not know it; an Alias with only `local:`
   works in a Private Runbook (`runbook check` warns) but cannot be promoted. Details: skill `find-datasets`,
   `reference/cartoagent/local-runs.md`.

An Alias belongs to its Runbook: a command that uses one carries `--runbook <runbook>` or is typed inside the
Runbook's folder. When you give the user a command to type themselves, keep `--runbook <runbook>` in it, so that
it works from any folder.

## During the analysis

- **Explore as before, into a `cache/` folder.** Run cartoagent commands from the shell and look at what they
  make. Outputs go to the `cache/` of the common group the work belongs to:
  `-o <runbook>/common/<NN>-<what>/cache/<prefix>` (make the group first: `cartoagent notebook new --common
  <what> --runbook <name>`). Nothing is written to a top-level `results/`.
- **A result becomes part of the analysis when something must read it.** Add a cell with the same command to a
  notebook of that group, with `out="results/..."`, list the file under `makes`, and run the notebook
  (`cartoagent notebook run <notebook> --runbook <name>`). The Record beside the explored file holds the exact
  command. Only then may an item or a later group read the file. **Write the cell, then run it.** A file made
  by a command typed in the shell does not count, also when it lies in `results/`: never write cells for
  commands you already ran and leave the notebook unrun.
- **An image the user keeps becomes a display item**: `cartoagent figures add <image> --runbook <name>` writes
  its notebook from the recorded steps, runs it in a fresh session and keeps the item only when the run
  reproduces the image with no pixel different (skill `display-items`, section 10).
- **What may go in a cell.** A note, the needs / makes list, plain values, or steps: one cartoagent command or
  one saved script per call of the helper. A figure or table that a cartoagent command makes is made with that
  command (`cartoagent agents figures` lists them); a script of your own is only for work no command does. Code
  typed straight into a cell is for looking only. Judgements
  (names, approvals, verdicts, the wording of a finding) are never cells: they are saved files, changed when
  the user asks you to run the command that writes them.
- **Before you edit a notebook, always make a backup** (`cartoagent notebook backup <unit> --label
  before-change --reason "<why>" --runbook <name>`), also for a change of one value: "undo the last change"
  then has something to put back (*When the user asks to change one figure or number*).
- **How to edit a notebook.** With your notebook tool when you have one. Without one, never rewrite the
  `.ipynb` file as text: read the cells with `cartoagent notebook show`, then change the one cell with a saved
  Python script that uses `nbformat` (read the file, set the `source` of that cell, write the file), run with
  `<checkout>/.venv/bin/python`. Keep the script in the unit's `cache/`; it is not part of the analysis.
- **Which folder a command acts on.** `--runbook <name>` typed inside a Runbook folder of that name acts on
  that folder (a copy the user was sent, a folder outside the Workspace); typed elsewhere, it acts on the
  Runbook of that name cartoagent finds. A command does not print its folder every time: `notebook status`
  prints it on its second line, and a command says "Using the Runbook folder you are in: ..." when another
  Runbook of that name exists elsewhere. When the user works on a copy, check it once and say which folder
  you changed. `--runbook <folder>` (a path) always means that folder.
- **The user edits a notebook, you re-run only that part.** After an edit (theirs in JupyterLab, or yours on
  request): `cartoagent notebook status --runbook <name>` says what the edit touched; `cartoagent notebook run
  <notebook> --cells <numbers>` runs the changed cells for a quick look; `cartoagent notebook run --out-of-date
  --all` then re-runs, in a fresh session, only the notebooks that are out of date, makers before readers. Ask
  before `notebook run --all` (it redoes everything) when the Runbook takes long. The exception: a notebook
  whose file does not hold the outputs of a run made in this Runbook (never run, outputs cleared, `--no-save`, or run in another Runbook and copied here) is always
  run, without asking: `notebook run --out-of-date --all` runs it, also when nothing reads what it makes.
- **A note above each step** says what the step does. When an option of the step is a short code (parts joined
  by `:`, `,`, `;` or `=`, as in `plot dotplot`, `sankey` and `plot panel`), read one of them out in that note,
  part by part, so that the user can change it without the manual. A note holds no date of a run and no
  machine path, and never links to an `.html` page (the reference, *The pages*). The date of a decision (an
  approval, a Bookmark) may be written.
- **Read the status before you report.** `cartoagent notebook status --runbook <name>` runs nothing and sorts
  every notebook and result into seven categories: up to date; notebook edited; something it reads has
  changed; a result changed or deleted by hand; reads or writes something it does not declare; fails to run; a
  result no notebook makes. A notebook that was never run reads "never run". The last line says `Not ready to
  hand over: ...` with the command to run when any notebook does not hold the outputs of its run
  (`hand_over` under `--json`). For a required notebook it also says when its results come from cells run by hand
  and not from a clean run. The printed lines are plain sentences for the user; decide from `cartoagent --json
  notebook status`, whose keys do not change with the wording. What to do for each: the reference, section 5.
- **Repair after hand edits.** When a notebook no longer runs: back up first (`cartoagent notebook backup <unit>
  --label <word> --runbook <name>`), fix plain breakage (a renamed file, a path, a column name, the needs /
  makes list), show the user the difference of every cell you touched, and change what the analysis does (a
  threshold, a filter, a method, the regions compared) only on the user's word. The reference, section 7.
- **The interactive map** is for looking, in JupyterLab only; the static image stays the result that is checked
  (skill `spatial-maps`, *The interactive map*).
- **One notebook per step of the analysis** (find the regions, score the models, draw the dot plots), with a
  title that says what the step does. The Front page lists the steps in the order of a run, so a reader follows
  the analysis notebook by notebook.
- **Write each scientific choice where it is made**, in the note above the step: which region, which model, which
  threshold, who chose it and why. Quote the user when you can.
- **Start the notebooks from Aliases that reach a Catalog** (`public:`), not from local-only files.
- **Say the route.** On a Run directory most molecule commands read the FICTURE2 output (`--source auto`); each
  `.provenance.json` records the route. In the note above the step, mark a result **local-only** when only the fic
  route makes it (a further decode Layer `<m>-<decode>`, `de samples --method pois` on the run's hexagons,
  `sc mex` from the run's cell table) and say that `--source pmtiles` gives the public numbers.
- **Nothing is copied into `summary/`.** Images and tables stay where their notebook made them; the Report
  reads them there.
- **The Report** (skill `session-report`): `cartoagent report export --runbook <name>` runs the Report notebook
  and writes `summary/results/report.html`, or a Draft report (`report.draft.html`) when results changed since
  the claims were last checked. `notebook run --all` does not export it: the Report is made on request. Never
  link or quote a Draft.
- **Display items.** An image the user keeps as a result (a Summary image, a figure for a paper) becomes a
  display item that anyone in the group can rebuild without an agent. From an image made while exploring:
  `cartoagent figures add <image> --runbook <name>`. Or write its notebook yourself: `cartoagent notebook new
  --item <name>`, the cells that draw the image into `results/`, then `cartoagent figures add --item <name>`.
  Check with `cartoagent figures verify --runbook <name>`. A rebuilt image that differs becomes the kept one
  only with `cartoagent figures accept <name>`, on the user's word. Every step behind such an image is a
  cartoagent command, or, for work no command does, a saved script in `scripts/` that calls
  `cartoagent.record.write`; never `python -c`.
  Designate only the images the user names. A Runbook needs none. With no display item, `report export` gives
  no warning for a figure that is not one. With at least one, it warns for each other figure; that warning is
  not a reason to make one.

## What a finished Runbook has

The Front page is written from these files, so a part you leave out is a part the reader does not see.
`runbook check` warns when the prompt, its summary bullets, the evidence of a claim, the result line of a
notebook of `common/` or `summary:` is missing; under `--public` and at Promotion each is an error. Do them in
this order, and do not call the Runbook done before step 8.

**Hand over only notebooks that were run.** Before you hand over, run `cartoagent notebook run --out-of-date
--all --runbook <name>`: it runs every notebook that is out of date or whose `.ipynb` file does not hold the
outputs of a run, so a reader sees what each step gave without running anything. A notebook that was written
and not run is not a step of the analysis: `runbook check`, `report export`, a commit and a Promotion refuse
it, and the Front page marks it "not run" (and the findings "Not confirmed" when something reads what it
makes). This holds for every notebook of the Runbook: one that nothing reads (the status marks it
"exploration: nothing reads it") may stay out of date after an edit, but it is never handed over unrun: run it
or delete it. `cartoagent notebook status --strict --runbook <name>` and `cartoagent runbook check <name>`
must both pass. **When a notebook session cannot start** (exit 5, "nothing
was run: this shell may not open a local connection"), stop and tell the user what the message says. Never
write the Report or the notebooks another way: no `report build`, no script that fills in cells or outputs, no
sentence saying the commands were run in the shell instead.

1. **The prompt, word for word**, in `prompts/`, named under `prompt: file:` in `runbook.yaml` (*Start*, steps
   2 and 3).
2. **The prompt in brief**: `prompt: summary:` (4-6 bullets), `agent:` and `date:`.
3. **One notebook per step of the analysis**, each made with `cartoagent notebook new --common <what> --title
   "<what the step does>"` and run as a whole. The title is what the Front page calls the step.
4. **The Report notebook and the claims.** `cartoagent notebook new --report --runbook <name>` makes
   `summary/notebooks/summary.ipynb` and a starter `summary/claims.yaml` (skill `session-report`). The claims
   answer the questions of the prompt, and nothing else: one claim for each question, with its status, its
   numbers read from tables (`{{num:ID}}`) and the figure that shows it. A question that asks for a discussion
   (advantages and disadvantages) gets a `sections:` entry. If there is no clear answer, say so and give the
   numbers. Do not add a side finding nobody asked for; mention it to the user in your reply instead. Names
   stay DRAFT until the user approves them.
5. **`steps:` in `claims.yaml`**: one entry per notebook, in the order of a run, with `notebook:` (its path in
   the Runbook folder) and a `result:` line, the key result of that notebook in one sentence, which may quote
   numbers (`{{num:ID}}`). The Front page and the first cell of the Report notebook list the steps from these
   entries; a notebook without a `result:` shows only its title.
   ```yaml
   steps:
     - notebook: common/01-regions/notebooks/01-regions.ipynb
       result: '{{num:n_glom}} glomeruli found from marker genes alone.'
   ```
6. **The answer in brief**: the `summary:` key of `runbook.yaml`, two or three sentences that a reader of the
   Front page reads first. Write it last, from the claims, with the same numbers.
7. **The run, the pages and the checks**: `cartoagent notebook run --out-of-date --all --runbook <name>`,
   `cartoagent report export --runbook <name>`, `cartoagent runbook index <name>`, `cartoagent notebook status
   --strict --runbook <name>`, `cartoagent runbook check <name>`; the last two must pass. Before the export, read `claims.yaml` once against the prompt: every
   question has its answer, and every answer its number. With a Report on record, the Front page shows the
   findings of the Report and links a Draft that waits. Before the first Report it shows the findings of the
   Draft, each with a "Draft" badge and a note not to quote them. When `claims.yaml` was edited after the
   Draft was written, it shows no findings: export again. When the export writes a Draft, read each marked
   claim again and record it (skill `session-report`, *A Draft report*), then export again, unless the user
   asked for a draft.
8. **Give the user the path of `index.html`**, and say when the Report is a Draft.

`asks:` in `runbook.yaml` (optional) holds 4-6 sentences a reader could give the agent about this Runbook, with
its own names. Write each without "In the Runbook <name>,": the Front page prints those words once. Without `asks:` the Front page writes three or four sentences of its own that use the Runbook's names (a
figure, a finding, the first notebook).

## When the user asks to change one figure or number

The user names a result ("add a gene to the dot plot", "use a wider margin in that map", "why is this number
what it is") and wants that one thing changed, with the Report brought up to date. Do it in this order.

1. **Find the step.** `cartoagent --json notebook made-by <file or Report id> --runbook <name>` takes the path
   of a file, or the id the Report uses for a figure, a flow, a table or a number (ids are known once `report
   export` has written `summary/sources.json`). For each file it gives the notebook, the cell number (`cell`),
   the heading above the cell, the values the cell uses (`values`), which notebooks read the file (`read_by`),
   where the Report uses it and the claims it stands behind (`report`), and the line that makes it again
   (`to_try`). It runs nothing. Exit 4: the id or file is not known; the message lists the ids, so pick from
   them or ask.
   - `made` is `step` or `item`: there is one cell to change. `item`: the file belongs to a display item, so
     a run writes the new image beside the kept one (step 6).
   - `made` is anything else (`free cell code`, `no step`, `no notebook`, `command`, `judgement`): there is no
     one cell to change; `message` says why in one sentence. Tell the user.
   - `cell` is null and `edited_since` is true: the cell was edited after the file was made. Read the notebook
     (`cartoagent notebook show <notebook>`) to find it.
   - `rests_on` names Judgement files (names, verdicts): no run changes those. Changing one is a Judgement:
     run the command that writes the file, on the user's word (`names approve`, `annotate apply`,
     `roi review merge`).
2. **Say first what will happen, before any edit:** which notebook and cell, which value changes and how, what
   will run and about how long (`notebook status` prints how long each notebook took), which notebooks read the
   result and will run after it, and which claim cites it. When the request can be read in two ways, ask.
3. **Always make a backup, then edit only that cell.** Before every edit of a notebook, also for one value:
   `cartoagent notebook backup <unit> --label before-change --reason "<the change in a few words>" --runbook
   <name>`. One backup per request is enough: do not make another between tries of the same change. Then edit
   the cell and show the user the lines before and after.
4. **Try it:** `cartoagent notebook run <unit> --cells <N> --runbook <name>`, open the new image, look at
   it and show it.
   This is for looking; it is not yet the result that counts. Trying a cell marks the notebook, and the
   notebooks that read what it makes, as out of date until step 5, also when nothing changed: say so when the
   user asks, it is expected. Repeat the edit and the try until the user is satisfied.
5. **Wait for the user's go, then make it count:** `cartoagent notebook run --out-of-date --all --runbook
   <name>`. Do not run it before the user has seen the new image and said to go on, also when the request
   already said "and bring the Report up to date". Only the notebooks that are out of date run, makers before
   readers. Ask first when the list is long or slow, and always before `notebook run --all`.
6. **Display items:** `cartoagent figures verify --runbook <name>`. A run never replaces a kept image. When
   one differs, show the kept image, the new one and the difference image (`cartoagent figures review --runbook
   <name>` writes one local page with all three for every item); `cartoagent figures accept <item>` only on the
   user's word.
7. **The Report:** `cartoagent report export --runbook <name>`. A figure or number behind a claim that was made
   again from different data gives a Draft report with that claim marked: this is intended.
8. **On a Draft, read each marked claim again** against the new results (skill `session-report`, *A Draft
   report*). A claim that still holds as written: record it without asking (`cartoagent report recheck --claim
   <id> --note "..."`) and say so in your reply. A claim whose wording or status should change: propose the new
   wording and wait for the user's word before you save it. Then export again.
9. **End with what changed, what did not, and where to look:** the one cell (before and after), what ran, the
   image before and after, each re-check you recorded with its note, what you left alone (names, regions, the
   other figures, any kept image not accepted), and the three places to open: `index.html` in the Runbook
   folder, the figure's card in the Report, and the notebook (the line to type: `cartoagent notebook open
   <notebook path> --runbook <name>`).

Stop and ask: before a change that makes many notebooks run, before `figures accept`, before a name changes,
before the wording or status of a claim changes, and when the request has two readings.

**"Undo the last change to `<notebook>`"** means: put back the backup made before that change, then run what is
out of date.

1. `cartoagent --json notebook backup --list --runbook <name>`: take the newest backup of that unit that was
   made before a change (label `before-change` or `before-repair`; never one labelled `before-restore`). Tell
   the user which change it undoes (its `reason` and time) and what will run. When the list has none for that
   unit (the change was made by hand, with no copy), say so and ask which value to put back; do not guess.
2. `cartoagent notebook backup <unit> --restore <stamp> --runbook <name>`. It first copies the present state
   (label `before-restore`), then puts back the unit's `notebooks/`, `scripts/` and `results/`; so the undo
   can itself be undone, and nothing the user did since is lost.
3. `cartoagent notebook run --out-of-date --all --runbook <name>`: the notebooks that read its results run
   again. Then steps 6 to 9 as above: verify the Display items, export the Report, read again each claim a
   Draft marks, and end with what was put back and where to look.

## The pages for people

`index.html` (the Front page), `prompt.html` (the Prompt page) and `summary/results/report.html` (the Report) are
written by cartoagent for a person's web browser. They link only to each other and to result files. Notebooks
link only to notebooks: the first cell of the Report notebook lists the steps, each linked to its notebook. There
is no HTML page of a notebook and no `guide.html`. The pages are local files; never publish one.

- **Never read a page to decide anything, and never edit one.** For where things stand use `cartoagent --json
  notebook status --runbook <name>`; for what made a file, `notebook made-by`; otherwise the Records and the
  files themselves. The pages hold no status and no date other than the date of the prompt, by design: to
  "what is out of date?" answer from `notebook status`. One note is the exception: while a display item waits
  to be accepted (a new image that was never accepted, or one that differs from the kept image), the Front
  page says so under "How the analysis was done" and links the review page `review/index.html`, which
  `cartoagent figures review` writes (skill `display-items`). That page is a working page, not a fourth page of
  the Runbook: it stays in `review/`, and a promoted or public Runbook never shows the note.
- **They are brought up to date by the commands** that change what they list (`notebook new | run`, `notebook
  backup --restore`, the `figures` commands, `report export | recheck | convert`, `annotate apply`, `names
  approve`, `roi review merge`, `runbook share | commit | promote`), once the Runbook has its Front page
  (`runbook new` and `report export` create it). They also keep the first cell of the Report notebook up to
  date, and touch no other cell. A failure there is one warning line and never changes the command's exit code.
- **Run `cartoagent runbook index <name>` yourself** after the user says they edited something by hand, and
  before a round ends. It runs no notebook and changes no result. `cartoagent runbook index <name> --check`
  writes nothing and exits 4 when a page is behind.
- **Tell the user to open `index.html` from the Runbook folder by double-click.** The pages do not work when
  opened from inside JupyterLab. Give the path as text; never link to a page from a notebook.
- **To open a notebook**, give the line `cartoagent notebook open <path>`, typed in the Runbook folder, with the
  path relative to it (`common/<NN>-<what>/notebooks/<NN>-<what>.ipynb`) or the notebook's short name. The
  Report notebook (`summary/notebooks/summary.ipynb`) is the place to start.
- **`cartoagent notebook open [<notebook>] --runbook <name>` is for the user**: it starts JupyterLab on their
  computer and keeps running until they stop it. Give them the line to type. Start it yourself only when they
  ask you to, run it in the background, tell them the address it prints and how to stop it, and stop it when
  they are done.
- **After you ran a notebook while the user has it open in JupyterLab,** tell them: File, then Reload Notebook
  from Disk; and at a box "File Changed", Revert, never Overwrite (Overwrite would replace what the run
  stored).

## End of a session or round

```bash
cartoagent runbook transcript <name>              # Claude Code: the user's messages from the latest session
cartoagent runbook transcript <name> --replies    # with the agent's replies
cartoagent runbook transcript <name> --session <file>   # another agent: a conversation you exported yourself
cartoagent notebook run --out-of-date --all --runbook <name>   # every notebook that is out of date or holds no outputs of a run
cartoagent notebook status --runbook <name> --strict   # must pass: every notebook up to date, with its outputs
cartoagent figures verify --runbook <name>        # rebuild every display item and compare with the kept image
cartoagent runbook index <name>                   # the pages for people, after any edit by hand
cartoagent runbook check <name>                   # must pass: structure, the prompt, notebooks run, sizes
```

Before these, go through *What a finished Runbook has*: a later prompt of the round is saved in `prompts/` and
added to `prompt: file:`, and `steps:` and `summary:` say what the results now are.

**The Transcript, by agent.** Without `--session`, `runbook transcript` finds the session file of Claude Code
only; read the session file, time span and first prompt it prints, so that a wrong session is seen. Any other
agent: export the conversation to a local file with your tool's own command and pass it with `--session <file>`. A log with one JSON object per line (who spoke, and what) is written as Markdown without tool output;
a Markdown, text, HTML or JSON file is kept as exported, not filtered, so tell the user to review it
before Promotion. When your tool has no export, say so and skip the Transcript (`runbook check` then notes "no Transcript was saved"); the prompts in `prompts/` are
still the record. Never use an export that uploads the conversation (a share link, a gist).

**`runbook check` fails** (so does a commit or a Promotion) on any notebook, also one that nothing reads, whose
file does not hold the outputs of its run: never run as a whole, cells that hold no stored output (run one at
a time, or cleared in an editor), a last run that did not store them (`--no-save`), or "this notebook was run in another Runbook (NAME)" (also "the claims were checked in another Runbook"). The message gives the
command; run it. It also fails when `summary/results/report.html` was not written by `cartoagent report export`.

**It warns** about a notebook that ran and was edited since, each display item that is not verified (`items/:
display item <item>: not checked yet ...`, or how many pixels its rebuild differs by), a Draft report that is
the newest export (run `cartoagent report export --runbook <name>` and follow skill `session-report`), a page
that is behind (run `cartoagent runbook index <name>`), a local link, on a page, in a stored output or in a
note, whose file is not there (run the notebook that makes the file, or correct the note), and figures of the
Report that "were drawn by the script ..., not by a cartoagent command" (one line per script): when one is a
dot plot, crosstab, Sankey, composition chart or map, draw it with the command. Do not hand over with a warning you have not
acted on: run what the status names, open and look at any difference image
(`review/<item>.differences.png`), and tell the user each item's state.

**The outputs must be in the notebook file, each small enough to read.** What a cell printed (text, the first
rows of a table, a link to each file) is what a reader needs to find there. A few things do not belong in the
file, and `runbook check` fails on them too: one output over 100 kB (or over 1 MB for the whole file), a
stored image when `embed_images` is off, a stored map, stored error text of a step, and a machine path in the
code. A machine path in a stored output is a warning in a private Runbook and an error under `--public`. The
fix is never to clear the outputs: show a file by link (`nb.show`) and a table by its first rows
(`nb.table`), write paths relative to the unit folder, then run the notebook again.

Then, for a group Runbook, offer to commit it; run it only when the user says so:

```bash
cartoagent runbook commit <name> -m "<name>: round N"   # checks first; a local commit of this Runbook only
```

It prints the `git push` command: give it to the user, who pushes. Never run `git push`, `pull`, `fetch` or `clone`
yourself.

A personal Runbook is never committed by cartoagent (the user tracks `personal/` if they wish). When the user asks
to share it with the group: `cartoagent runbook share <name> --group <repo>`, then `runbook commit` on request.
`cartoagent repo list` shows what is uncommitted or not pushed, and the commands the user runs to pull the other
members' work (`git -C groups/<repo> pull --ff-only`) and to push.

## Promotion (only when the user asks)

1. **Preview the public checks:**
   ```bash
   cartoagent runbook check <name> --public
   ```
   Fix every error. Fix each machine path (`/Users/…`) or reference to a personal or group folder in `runbook.yaml`,
   `prompts/`, a notebook or `summary/`. Replace any local Dataset path with its public Catalog address, or keep it as the `local:` of an
   Alias that also has `public:` (relative to the Runbook folder; an absolute `local:` is an error under the public
   rules). An Alias with only `local:` is refused.
2. **Ask about transcripts:** "Should the transcripts become public too?" Transcript warnings list machine paths
   and remind the user to look for unpublished results.
3. **Promote:**
   ```bash
   cartoagent runbook promote <name> --transcripts      # or --no-transcripts
   ```
   It exits 3 under `--json` if neither flag is given. Add `--remove-private` only if the user wants the
   private copy removed.
4. **Report what was copied.** Remind the user it is uncommitted: review with `git status` and `git diff`, then
   commit. The docs site shows the new page after `make docs`. The result lists `local_aliases` and
   `fic_route_outputs` (results whose provenance records the fic route): check that the note above each of those steps
   marks it local-only, and tell the user which they are. It also lists `items`, each display item with its state
   (`items/` and `common/` are copied without their `cache/`; a large common group's `results/` is left out,
   with one line): name every item that is not verified. Better: run `cartoagent notebook status --strict` and
   `cartoagent figures verify --runbook <name>` before promoting, so that every item arrives verified.

## Copy a Runbook to another computer

Use `rsync`, never `zip` or `scp -r` (they follow the `cache` links): `cartoagent runbook copy-rules <name>
--out leave-out.txt --to <dest>` writes the leave-out list and the `rsync` line. A copy without its cache says "the cache was not copied" to `notebook run`,
`figures review | accept` and `report recheck`: use the original computer. Old layout: `runbook move-cache <name>`.

## Don'ts

- Don't put Dataset-specific facts into `skills/`; they belong in the Runbook.
- Don't move results or data into tracked folders to make the Report complete. Run the notebook that makes them.
- Don't edit `summary/claims.checked.json` by hand, and don't link, quote or promote a Draft report.
- Don't hand over a notebook that was not run, and don't start a `report.yaml` or write a page with `report
  build` in the `summary/` of a Runbook that has notebooks: its Report is written by `report export`.
- Don't edit a file in a `results/` folder, `item.json`, `rebuild.sh` or a run file (`*.run.json`) by hand:
  change the notebook and run it.
- Don't change what an analysis does while repairing a notebook, and don't accept a changed image, without the
  user's word.
- Don't edit `index.html`, `prompt.html`, the Report or `summary/sources.json` by hand, and don't read the
  pages to decide anything. Don't write a `README.md` in a Runbook.
- Don't put in a claim what the prompt did not ask.
- Don't link to an `.ipynb` from an HTML page, or to an `.html` page from a notebook's note or output; don't
  put the date of a run or a machine path in a note.
- Don't publish or upload a page of a Runbook, and don't leave JupyterLab running after the user is done.
- Don't create a Public Runbook, promote or commit without the user's explicit request; never clone, pull or push.

## Not built yet

Say so when the user asks for one of these: a Record for code typed straight into a cell (so an image such
code draws cannot be a display item, and the Report marks a figure or table it made as "made by code that is
not a cartoagent command"); maps coloured by label and molecules on the interactive map.
