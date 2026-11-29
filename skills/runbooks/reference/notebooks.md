# Notebooks of a Runbook: reference

How a Runbook in the notebook layout is put together, what a cell may hold, the helper a cell calls, the
states `cartoagent notebook status` reports and what to do for each, the repair procedure, and the pages a
person opens in a web browser. The same
material for people is in `docs/guides/notebooks.md` and `docs/reference/notebooks.md`.

## 1. The folders

```text
<runbook>/
  runbook.yaml  figures.yaml  prompts/  names/  transcripts/
  index.html  prompt.html    the Front page and the Prompt page (written by cartoagent; tracked)
  common/<NN>-<what>/        a common group: work that display items or later groups read
      notebooks/<name>.ipynb       one or more notebooks
      notebooks/<name>.run.json    what the last runs read and wrote (written by cartoagent; tracked)
      scripts/                     saved scripts the notebooks run
      results/                     what the group makes for others
      cache                        a link to <runbook>/cache/common/<NN>-<what>/ (working files and logs; never tracked)
      previews/                    small copies of the pictures its steps made, linked from the saved notebook
  items/<NN>-<name>/         a display item
      item.json  rebuild.sh        written by cartoagent
      notebooks/<NN>-<name>.ipynb  exactly one notebook
      scripts/  results/  cache    results/ = the kept image, its PDF, caption and table; cache = link, as above
  summary/                   the Report
      notebooks/summary.ipynb      the Report notebook: where each number and figure comes from; its first
                                   cell (the prompt in brief and the steps) is written by cartoagent
      claims.yaml                  the words of the Report (a saved file)
      claims.checked.json          the record of re-checks (written by `cartoagent report recheck`)
      sources.json                 what made each figure, flow, table and number (written by `report export`; tracked)
      results/report.html          the Report; report.draft.html while it is a Draft
  cache/                     the working files of every unit: cache/common/<NN>-<what>/, cache/items/<name>/,
                             cache/summary/ (never tracked; a copy to another computer leaves it out)
  review/                    the review page, its image copies and the difference images (copied, never tracked)
  backups/<date and time>[-label]/   copies made before a repair; never tracked
```

- A **unit** is one folder `common/<group>`, `items/<name>` or `summary`. Make one with
  `cartoagent notebook new --common <what> | --item <name> | --report`; the next free two-digit number is put in
  front of the name and is never changed afterwards.
- Every path typed in a notebook is **relative to its unit folder**: its own files are `results/...`,
  `cache/...`, `scripts/...`; a file of another unit is `../../common/<NN>-<what>/results/<file>`; a Names table
  is `../../names/<alias>.<model>.tsv`.
- A common group may read an earlier common group. An item may read common groups, never another item. The
  Report notebook may read both. `cartoagent notebook graph` lists every broken rule.
- `cache/` (the folder and each unit's link), `review/`, `previews/` and `backups/` are never tracked. `results/` of a common group is left out of tracking, with one line
  saying so, when it holds a file over 10 MB or more than 50 MB in total; `untracked:` and `tracked:` in
  `runbook.yaml` (lists of patterns) change what is kept.

## 2. What a cell may hold

`cartoagent notebook show <notebook>` prints each cell with its number and its kind.

| Kind | What it holds |
|---|---|
| text | a note in Markdown. Editing a note never makes anything out of date |
| declaration | the first code cell: `nb = notebook(needs=[...], makes=[...])` and nothing else |
| constants | only plain values given a name: text, numbers, lists of them (an Alias, a gene list, a colour list) |
| step | calls of the helper (below), plain values given a name, an import of a cartoagent module, and at most one `for` loop over a written-out list whose body holds only such calls |
| free | anything else: pandas code, a function definition, another import, a `!` or `%` line. This is Free cell code |

Rules for writing cells:

1. **One piece of work in one step cell**, with a note above it that says what it does and why. When an option
   of the step is a short code (several parts joined by `:`, `,`, `;` or `=`, as in `plot dotplot`, `sankey` and
   `plot panel`), the note reads one of them out, part by part, so that a reader can change it without the
   manual. For a dot plot: "In `genes="<heading>:<gene>,<gene>;<heading>:<gene>"`, the words before each `:` are
   a heading, the genes after it are its columns, and `;` starts the next heading." The first note of a new
   notebook (`notebook new`) carries this rule and one example.
2. **A step is a cartoagent command; a saved script is only for work no command does.** A figure or table that
   a command makes is made with that command (`cartoagent agents figures` lists them, by the words of the
   request). Work that no command does goes into a saved script
   under the unit's `scripts/` (it takes its input and output files as arguments and ends with
   `cartoagent.record.write`), and a cell runs it with `nb.script`.
3. **Free cell code is allowed for looking**, not for results that count: it is listed by `notebook status`, its
   files have no Record, and `figures add` refuses an image drawn by it. A Record kind for Free cell code is not
   built yet; until it is, anything a display item or another notebook depends on is a step.
4. **Judgements are never cells.** A name, an approval, a verdict on a reviewed cell or the wording of a finding
   is decided by a person or by the agent, not computed. It is a saved file (`names/`, review sheets beside the
   results they refer to); a notebook reads and shows it, and re-running never makes it again. To change one, the
   user asks the agent, which runs the command that writes the file (`annotate apply`, `names approve` on the
   user's word, `roi review merge`). **`annotate apply --names-out` and `annotate verify --merge` are typed in
   the shell, in the Workspace folder, never in a cell** (`--runbook <name>` on `annotate apply` when the files
   are not inside the Runbook): the Record then stores paths relative to the Runbook. When `runbook check` says
   such a Record "holds a path of this machine", type the same command again; no notebook has to be run again.
   **Every notebook that passes `draft_names=True` lists the Names table in `needs`**
   (`../../names/<alias>.<model>.tsv`), so that a changed name makes it out of date.
5. **No secrets, no machine paths.** A notebook stores no absolute path, no time and no machine name, so a run
   on another machine gives the same file.
6. **Keep a name where it is used.** A name set inside a loop, or the value a helper call returns
   (`r = nb.step(...)`), is used only in its own cell.

## 3. The declaration and the helper

```python
from cartoagent.nb import notebook

nb = notebook(
    needs=["dataset:<alias>",
           "../../common/<NN>-<what>/results/<file>",
           "../../names/<alias>.<model>.tsv"],
    makes=["results/<name>.png", "results/<name>.pdf"],
)
```

`needs` lists what the notebook reads from outside its unit: Datasets as `dataset:<Alias>`, files as paths.
`makes` lists the files it writes to `results/`. `*` and `?` may stand for part of a file name. cartoagent reads
these two lists without running anything, works out the order of the notebooks from them, and checks them
against what a run really read and wrote. Records (`*.provenance.json`) and the unit's own `scripts/` need no
entry.

| Call | What it does |
|---|---|
| `nb.step("<command>", ..., out="...")` | one cartoagent command. `key=value` becomes `--key value` (`_` becomes `-`, a one-letter key becomes `-k value`, `True` gives the flag alone, a list repeats the option: `layer=["a", "b"]` gives `--layer a --layer b`; a tuple gives one option with several values: `rect=(0, 0, 10, 10)` gives `--rect 0 0 10 10`, and a list of tuples repeats it); `out=` is `--out`. `show_text=True` also shows what a command printed when it made no file (`info`); `text=` (a mapping, list or text) is passed as `--text` |
| `nb.script("scripts/<file>.py", ..., out="...")` | one saved script of the unit. A notebook runs only the scripts of its own folder: for a script of another unit, copy it into this unit's `scripts/`, or run the step in a notebook of the unit that owns it |
| `nb.run_args([...], reads=[...])` | one ready argument list, everything after `cartoagent`. This is how a command found in a Record is copied into a notebook |
| `nb.draw(description, out="...")` | every draw command of a view description (the map, section 6) |
| `nb.show("results/<image>.png")` | shows an image by link, with its caption when there is one; the notebook stores the link, not the image |
| `nb.table("results/<table>.tsv", rows=20, columns=[...])` | shows the first rows of a table |

Each call of `step`, `script`, `run_args` and each command of `draw` runs as its own process and writes the same
Record as the command line. Everything the step printed is in `cache/logs/`. A step that needs a decision (exit
code 3) stops the notebook and shows the choices: ask the user, then edit the cell.

What a cell shows, and stores in the notebook:

- **The first code cell:** `working folder: <unit>`; "Reads from:" with a link to each notebook this one reads
  from; "Also reads:" for Datasets and files no notebook makes. These come from the needs list alone. Which
  notebooks read this one is not stored (it depends on the other notebooks): `notebook graph` says it.
- **A step:** the command, its warnings in full, the images it made, the files it made by link, then notes. A
  line said several times is shown once with its count ("(said 7 times)"). When the cell asked for draft names,
  "draft names are used" is a note, not a warning. The result the helper returns, and the `steps` list of
  `notebook run --json`, keep every warning.
- **A figure, flow or table cell of the Report notebook:** "Made by:" with a link to the notebook that made
  the file, the heading the step is under and the command; then "File:" with a link. Both come from the Record
  of the very file the cell reads. For an image that is not a Display item, one plain sentence: "It is not a
  Display item, so a new image is not compared with the old one." (`report export` returns it as a warning
  only in a Runbook that has at least one Display item).
- **A number cell:** the value, the table, row and column it was read from, and what made the table; when the
  table's step read Judgement files, one more line saying that no run changes those.
- **Links in stored outputs go to notebooks and result files only**, never to an `.html` page, with no heading
  part, and only to a file that is tracked. Paths shown to people start at the Runbook folder.
- A heading renamed in another notebook shows its old words in a stored "Made by:" line until the next `report
  export`; the link itself stays right.

In an item notebook a step told to write to `results/` writes to `cache/rebuilt/` instead: the kept files change
only through `figures accept`. The cell still names `results/`: `nb.show("results/x.png")` shows the kept image
and the new one beside it, and `nb.table("results/x.tsv")` shows the new table that waits in `cache/rebuilt/`, or
the kept one when there is no newer one. A new image or table that differs from the kept one is marked "new (not
accepted)" while the notebook is open; the mark is never stored in the notebook file.

The Report notebook has more calls, which run inside the notebook session and define what the Report shows:
`nb.number`, `nb.figure`, `nb.sankey`, `nb.data_table`, `nb.judgement`, `nb.claim` and `nb.lead`. Each is a
step cell, reads only the files named on the needs list and writes no file of its own. Forms and rules: skill
`session-report`, `reference/cells-and-claims.md`.

## 4. Running

```bash
cartoagent notebook run <notebook> --runbook <name>               # a clean run: fresh session, top to bottom
cartoagent notebook run <notebook> --cells 3,5 --runbook <name>   # only these cells; quick, not a clean run
cartoagent notebook run --out-of-date --runbook <name>            # runs nothing: lists what is out of date (exit 3)
cartoagent notebook run --out-of-date --all --runbook <name>      # runs those, and every notebook without the outputs of a run
cartoagent notebook run --all --runbook <name>                    # redoes the whole Runbook
cartoagent notebook run <notebook> --threads 2 --runbook <name>   # every step's tools use 2 threads
```

- **Threads.** Each step is a process of its own. `notebook run --threads N` (or `cartoagent -t N notebook run`)
  sets `CARTOAGENT_THREADS=N` for every step of the run; without it the steps use `CARTOAGENT_THREADS`, else 8.
  The thread count is not part of a step's hash or its cell, so the notebook text stays the same.

- **A clean run** is the one that counts: another notebook or a display item trusts a result only when the step
  that wrote it last ran inside a clean run, with the code and inputs that are there now.
- **Chosen cells** (`--cells`, or a cell run by hand in JupyterLab) are the everyday way to try an edit. The
  status then says, for a required notebook, that its results come from cells run by themselves (`run_clean`
  false under `--json`) until it has been run clean. The notebook and its readers count as out of date until
  then, also when the cell was not changed: this is expected; tell the user so.
- **The notebook file holds the outputs of its clean run.** That is what makes a notebook ready to hand over.
  `notebook status --strict`, `runbook check` and `report export` refuse any notebook of the Runbook that was
  never run as a whole, that has cells with no stored output (run one at a time, or cleared in an editor), or
  whose last run did not store its outputs (`--no-save`). `notebook run --out-of-date --all` runs every such
  notebook; with `--out-of-date` alone the list marks it "does not hold the outputs of a run made in this
  Runbook". A notebook that holds its outputs and was edited afterwards is out of date, which is another thing.
- **A notebook run in another Runbook is not handed over.** A run of the whole notebook writes the Runbook's
  name into the run file. When the name is another Runbook's (the folder was copied), `notebook status` and
  `runbook check` say "this notebook was run in another Runbook (NAME), so its outputs were not made here. Run:
  cartoagent notebook run --out-of-date --all --runbook <name>", and `--strict` exits 4. Run that command; never
  edit the run file. `runbook check` says the same of claims ("the claims were checked in another Runbook
  (NAME), so nobody has read them against the results of this one"): delete `summary/claims.checked.json`, run
  `cartoagent report export`, and read each claim again here.
- **A file that is gone and that nothing needs any more** (only an old run record names it) does not stop a
  run. When a run is refused with "nothing was run: FILE (missing: it is not there, made by no notebook)", the
  message gives the two ways out: put the file back, or take it off the needs list of the notebook it names.
- **When no session can start** (exit 5, `"error": "NoLocalConnection"`, "nothing was run: this shell may not
  open a local connection"): stop and tell the user to allow local network access for commands in their tool,
  or to run the command of the message in their own terminal. Never write the Report or the notebooks another
  way. Usually you will not meet it: where the shell refuses local connections, the notebook is run without
  one and a note says so; the notebook and the results are the same.
- **A required notebook** is every item notebook, the Report notebook, and a common notebook that makes
  something another notebook reads. A common notebook nothing reads is an exploration notebook (the status
  marks it "exploration: nothing reads it"): it is listed, plain `--all` does not run it, and it may stay out
  of date after an edit without making the Runbook not clean. It is still never handed over unrun: when its
  file does not hold the outputs of a run, `--out-of-date --all` runs it, and until then the status with
  `--strict`, `runbook check` and `report export` refuse. Run it or delete it.
- `--all` without `--out-of-date` empties the `cache/` of each unit it runs. Ask before using it when the
  Runbook takes long to run (`notebook status` prints about how long each notebook took).
- Needs the notebook extra: `pip install 'cartoagent[notebook]'` (`<checkout>/scripts/setup.sh` installs it).
- **Every form of `notebook run` brings the pages up to date when it ends** (section 9). A cell the user runs
  by hand in JupyterLab does not; `notebook status` then says which cells were run by hand.
- **A run rewrites the notebook file.** A user who has it open in JupyterLab chooses File, then Reload Notebook
  from Disk; at a box "File Changed", Revert, never Overwrite. A run also writes the notebook's description
  of its Python in one fixed form, the same on every computer, so that a save in JupyterLab changes almost
  nothing in the file's history. A save alone never makes a notebook out of date (only code cells count).
- **`cartoagent notebook open [<notebook>] --runbook <name>`** starts JupyterLab for the user at the Runbook
  folder (the links between notebooks work only from there), with cartoagent's own Python and automatic saving
  off. It needs the extra `cartoagent[lab]` (`<checkout>/scripts/setup.sh` installs it; without it the command prints the
  install line and exits 4). The global `--dry-run` prints what would be started and starts nothing.

## 5. Status: the seven categories

`cartoagent notebook status --runbook <name>` runs nothing. It compares each notebook, its run file and the
content of every file the run file names. "Changed" always means the content changed, never the date.

What it prints without `--json` is written for the user, in plain sentences that say what to do next. Do not
match those sentences: decide from `cartoagent --json notebook status`, whose keys are the ones in this table.

| Category | Key under `--json` | What it means | What to do |
|---|---|---|---|
| up to date | `up-to-date` | results match the code and the inputs | nothing; when `run_clean` is false (results from cells run by themselves), run the notebook once |
| notebook edited since its results were made | `edited` | a code cell or a saved script changed. A notebook that was never run as a whole reads "never run" instead (detail `never_run`, or listed in `hand_over.never_run`) | run the changed cells (`--cells`) to try them, then the notebook. Never run: run the notebook, without asking |
| something it reads has changed since its results were made | `input-changed` | a needed file or a Dataset changed | `notebook run --out-of-date --all` re-runs it after its makers |
| a result was changed or deleted by hand | `result-changed` | a file in `results/` differs from what the step wrote | tell the user; a re-run overwrites the hand edit, so they choose. A deleted file is made again by a run |
| reads or writes something it does not declare | `undeclared` | the needs / makes list and the last run disagree (`read-not-declared`, `write-not-declared`, `declared-not-made`) | a plain repair: correct the list, or write working files to `cache/` |
| fails to run | `fails` | the last run stopped; the line names the cell and the message | exit code 3: ask the user. Otherwise repair (section 7) |
| a result no notebook makes | `no-notebook` | a file under `results/` that no step wrote (`--files` lists them) | move its making into a step, or delete it on the user's word. Judgement files are not listed |

`--strict` exits 4 when a required notebook is out of date, fails or is undeclared, or when any notebook
(required or not) does not hold the outputs of its run: it must pass before you hand over, and before a
commit, a Promotion or a Summary round. Under `--json`, `hand_over` holds `ready`, the notebooks without
outputs (`no_outputs`), those of them never run (`never_run`), those run in another Runbook (`run_elsewhere`:
notebook to that Runbook's name), a sentence for each (`why`) and the `command`
to run, always `cartoagent notebook run --out-of-date --all --runbook <name>`. `notebook graph` prints the order of a run and which notebook reads what;
`--format mermaid -o <file>` writes it as a diagram. A note under the status names each Judgement file that is
older than what it was based on: tell the user; nothing is re-made.

## 6. The interactive map in a cell

```python
from cartoagent import viewer

desc = viewer.describe("<alias>", bbox=[xmin, ymin, xmax, ymax], scale=0.5, layers=["dapi", "cells"])
nb.draw(desc, out="cache/maps/<name>")     # the static images: the record
viewer.show_map(desc)                      # the same view, live, in JupyterLab only
```

- One description gives both drawings. The static image is the one that is checked, kept and shown in a
  report. The map is for looking; nothing may be computed from it.
- `layers`: image layers by name (`"dapi"`, ...), `"cells"` or `"cells:<cell model>"`; `outlines=[...]` for
  ROI files. `roi="<file>", pad=25` frames one ROI instead of `bbox`.
- `viewer.show_map(desc)` stands alone on its line in a required notebook; its value is `None` in a clean run.
  While exploring, `m = viewer.show_map(desc)` and then `m.print_view()` prints the current view as `--bbox ...`
  in µm to copy into a cell; take those lines out before the clean run.
- The line it prints when there is no map says why (not in JupyterLab, the extra `cartoagent[map]` is missing,
  the Dataset has no tiles, the network is switched off). The static image is still made.
- `viewer.to_html(desc, "results/<name>.map.html", image="<static image>.png")` writes the map as one local HTML
  page for a Dataset in a public bucket. It is never uploaded.
- Not built yet: maps coloured by label (factors, hexagons) and molecules or genes on the map. Draw those as
  static images.

## 7. Repair

A repair is a change the agent makes to a notebook so that it runs again, usually after the user edited it by
hand or a file was renamed.

1. **Read first.** `cartoagent notebook status --runbook <name>` and `cartoagent notebook show <notebook>
   --outputs`: which cell failed, with what message.
2. **Back up before touching anything:**
   `cartoagent notebook backup <unit> --label <word> --reason "<why>" --runbook <name>`. It copies the unit's
   `notebooks/`, `scripts/` and `results/` to `backups/`. `--list` shows the copies; `--restore <stamp>` puts
   one back (after first copying the present state).
3. **Fix plain breakage without asking:** a renamed or moved file, a wrong path, a column name, an entry
   missing from the needs / makes list, a typing mistake that stops a cell.
4. **Do not change what the analysis does without the user's word:** a threshold, a filter, a method, a gene
   list, the regions or Samples compared, a model. When the fix needs one of these, stop and ask, with the
   evidence and a recommendation.
5. **Show the difference of every cell you touched**: the cell number, the lines before and after, one sentence
   on why. Nothing is changed silently.
6. **Run and check:** the changed cells (`--cells`), then the notebook clean, then `notebook status`. For an
   item, `figures verify <item>`; a changed image is taken only with `figures accept` on the user's word.
7. When the user says "just make it run", the default still holds: plain breakage is fixed, and each change to
   the analysis is listed and asked about, not made.

**A backup before every edit, not only before a repair.** Whenever you are about to change a notebook or a
saved script of a unit, also for one value the user asked for, first run
`cartoagent notebook backup <unit> --label before-change --reason "<the change in a few words>" --runbook
<name>`. One backup per request: none between two tries of the same change. An edit the user makes by hand has
no backup unless they made one: give them the `notebook backup` line.

**Undo.** "Undo the last change to `<notebook>`" means: put back the backup made before that change, then run
what is out of date.

1. `cartoagent --json notebook backup --list --runbook <name>` lists the backups, oldest first, each with its
   `stamp` (date and time, then the label), its `units` and its `reason`. Take the newest one that holds the
   unit and was made before a change (label `before-change` or `before-repair`). One labelled `before-restore`
   is the state before an earlier undo: restoring it undoes that undo, so take it only when the user asks for
   that. Tell the user which change is undone and what will run.
2. None for that unit: say that there is no copy to put back, and ask which value to restore. Do not guess one
   from memory of the conversation without showing the lines before and after.
3. `cartoagent notebook backup <unit> --restore <stamp> --runbook <name>` copies the present state first, then
   puts back `notebooks/`, `scripts/` and `results/` of that unit as they were; the cache and `previews/` are left as they are.
   Other units are not touched, so the notebooks that read its results are now out of date.
4. `cartoagent notebook run --out-of-date --all --runbook <name>`, then `figures verify`, `report export`, and
   the re-check of each claim a Draft marks, as after any change. Report what was put back (the lines before
   and after), what ran, and where to look.

## 8. From exploring to a notebook

1. Explore from the shell as before, writing to the `cache/` of the common group the work belongs to:
   `-o <runbook>/common/<NN>-<what>/cache/<prefix>`.
2. When a result is one that something else must read, add a cell with the same command to a notebook of that
   group, with `out="results/..."`, list the file under `makes`, and run the notebook clean. The Record beside
   the explored file holds the exact command (`argv`); copy it into `nb.run_args([...])` or rewrite it as
   `nb.step(...)`.
3. When an image is one the user wants to keep, make it a display item:
   `cartoagent figures add <image> --runbook <name>` writes the Item folder and its notebook from the Records
   behind the image, runs it clean, and keeps the item only when no pixel differs (skill `display-items`).

## 9. The pages

Three pages for a person's web browser, written by cartoagent and never by hand: the Front page (`index.html`),
the Prompt page (`prompt.html`) and the Report (`summary/results/report.html`). They are for people. The agent
never reads one to decide anything and never edits one. There is no `guide.html`, no HTML page beside a
notebook and no `README.md`; how to work with an agent on a Runbook is the docs page
`docs/guides/working-with-an-agent.md`.

```bash
cartoagent runbook index <name>            # writes the pages and the first cell of the Report notebook; runs no notebook
cartoagent runbook index <name> --check    # writes nothing; exit 4 when a tracked page is behind
cartoagent notebook made-by <file or Report id> --runbook <name>    # which notebook and cell made it
cartoagent notebook open <path> --runbook <name>   # a notebook in JupyterLab, by its path in the Runbook folder or its short name
```

What the pages are written from:

- **The Front page:** the `summary:`, `prompt:` and `asks:` keys of `runbook.yaml`; the claims, `sections:` and
  `steps:` of `summary/claims.yaml`, with each `{{num:ID}}` filled in from the values the Report uses. It
  lists each notebook in the order of a run, the Report notebook first, with its title (the notebook's first
  heading), its `result:` line and the line that opens it (`cartoagent notebook open <path>`).
- **The Prompt page:** the files of `prompt: file:` (or the Markdown files of `prompts/` when the key is
  absent), verbatim, with the `label:` when there is one.
- **The first cell of the Report notebook** (between two marker comments written by cartoagent): the prompt
  summary and the steps, each linked to its notebook. No other cell is touched; never edit this one by hand.

Rules that hold them together:

1. **Pages link only to pages and result files; notebooks link only to notebooks.** A browser shows an
   `.ipynb` as raw text, and a page opened from inside JupyterLab is broken. So no page links to an `.ipynb`
   (the Report names the notebook that made a figure as plain text: path, cell and heading), and no note or
   stored output links to an `.html` page.
2. **Tracked pages describe structure.** They hold no date other than the date of the prompt, no time, no
   machine path and nothing about what is out of date. For "what is out of date?" read `notebook status`.
3. **What a common or item notebook stores depends only on that notebook.** The Report notebook, which every
   export runs, stores the maker and the heading as they were at the export.

Rules for the tracked files:

- Everything on a page is read from tracked files: `runbook.yaml`, `prompts/`, `summary/claims.yaml`,
  `summary/sources.json`, the notebooks and their run files, `item.json`, the Names tables, the Records.
- **Whether a link is made depends on the tracking rules, never on what happens to be on this disk.** A file
  the Runbook tracks is linked; anything else (a `cache/` file, a large group left out, an `untracked:`
  pattern) is a plain path with the notebook that makes it. The same commit gives the same pages everywhere.
- All links are relative and stay inside the Runbook. A Dataset is shown by its Alias and its public address;
  a `local:` path is never printed. Every command on a page is written to be typed in the Runbook folder and
  carries no `--runbook`; so the lines of a page are right in a folder that was copied or sent to someone.
- The pages load nothing from the internet. A page is written only when its content differs.
- The Report links, outside its own folder, only to results, `index.html` and `prompt.html`. The page of the
  `report.yaml` route (`report build`) links to nothing outside its folder.
- `runbook commit` writes the pages before it adds files; `runbook share` and `runbook promote` write them
  again in the copy, after large groups were left out.

When a page is behind (a notebook, `claims.yaml`, `runbook.yaml`, a prompt, a Names table or an item changed
with no cartoagent command: a hand edit, a pull, a new cartoagent version), `runbook index --check` exits 4 and
`runbook check` warns, also under the public rules. `runbook check` also checks that the prompt is there and not
empty, and that no notebook page, no `guide.html` and no link from a notebook to an `.html` page is left
(every rule: `docs/reference/notebooks.md`, *What `runbook check` asks for the pages*). It
warns about a local link, on a page, in a stored output or in a note, whose file is not there.
`cartoagent runbook index <name>` clears the first and removes old notebook pages; running the notebook that
makes the file, or correcting the note, clears the last.

The option `--no-pages` before the command name (`cartoagent --no-pages notebook run ...`; or `CARTOAGENT_PAGES=off` in the environment) stops the commands from writing the pages by themselves (for a long
loop of commands, and for tests); `runbook index` then brings everything up to date. Pages are written only at
the outermost command, never from a command a notebook step runs, and never under `--dry-run`.

**Captions stand alone.** A figure can be opened by itself (enlarged, or from another page), so a caption says
what its own figure shows. One that begins "As above" or "As the ..." gets a "note for the author" among the
warnings of `report export`; it never makes a Draft. Propose a full sentence to the user; the caption is in
`summary/claims.yaml`, a Judgement.

## Not built yet

- A Record kind for Free cell code. Until it exists an image such code draws cannot be a display item, and the
  Report marks a figure or table it made as "made by code that is not a cartoagent command".
- Maps coloured by label and molecules on the interactive map.

The Report notebook and its export are built (`cartoagent report export`, skill `session-report`).

## Copy a Runbook to another computer

Copy the folder with `rsync`, never with `zip` or `scp -r`: those follow the `cache` links and copy the
cache again under every unit. First let cartoagent write the list of what to leave out:

```bash
cartoagent runbook copy-rules <name> --out leave-out.txt --to laptop:Runbooks/
```

It prints what is left out (the cache, `backups/`, the large `results/` of common groups) with sizes, and the
`rsync` line to run. The line uses `--exclude-from=leave-out.txt`; `results/` of items and of `summary/`,
`review/` and the `previews/` folders are copied. On the copy, notebooks show their pictures and the review
page shows its images, but nothing that needs the cache can run: `notebook run`, `figures review`, `figures
accept` and `report recheck` say "the cache was not copied" and do nothing. Run those on the computer that ran
the notebooks.

## An older Runbook: move its cache

`runbook check` says "in the old cache layout" when a unit still keeps its working files in its own `cache/` folder. Run `cartoagent runbook move-cache <name> --dry-run` to see what would change, then `cartoagent runbook move-cache <name>`. It copies the files it rewrites to `backups/` first, moves each cache under `<runbook>/cache/`, leaves a link in each unit, moves the review page to `review/` and rewrites the path text in run files. Run `cartoagent figures review` afterwards to write the review page again. Running it twice does nothing.

