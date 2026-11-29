# Working with notebooks

The analysis of a Runbook lives in Jupyter notebooks. The agent still explores the way it always did: it runs
`cartoagent` commands, looks at what they make and asks you when a choice is yours. What changed is where the
results that count are kept:

- A result that something else reads is made by a **step** of a notebook.
- An image you decide to keep becomes a **display item**. `cartoagent figures add` writes the notebook that
  draws it, and a run of that notebook in a fresh session must give the same image again, pixel for pixel.
- You can open any notebook in JupyterLab, read it, edit a cell, and ask cartoagent to run only the part you
  changed.

Every file, list and field named on this page is described in the [Notebooks reference](../reference/notebooks.md).
The examples on this page are from the public Runbook [compare-models-kidney](../runbooks/compare-models-kidney/index.html); it shows the layout, and its files and results are not copied into another Runbook.
How to work with an agent on a Runbook is on its own page: [Working with an agent](working-with-an-agent.md).

## Finding your way: the front page

A Runbook holds many folders. Three pages, written by cartoagent, let you read it in a web browser. They are
files on your computer; nothing is published.

| Page | File | What it is for |
|---|---|---|
| the **Front page** | `index.html` at the top of the Runbook folder | the way in: the answer, what was asked, the findings with their numbers, each notebook in the order of a run with the line that opens it, the commands that run it again, and things to ask the agent |
| the **Prompt page** | `prompt.html` at the top of the Runbook folder | the prompt, word for word |
| the **Report** | `summary/results/report.html` | every finding with its numbers and figures, and what made each figure and table |

Open the Runbook folder on your computer and double-click `index.html`. Every page has the same bar at its top:
Front page, Prompt, Report.

- **Open the pages from the folder, not from inside JupyterLab.** Opened from JupyterLab's file list they are
  shown without their styles, and their links fail.
- **The pages never link to a notebook.** A browser shows a notebook file (`.ipynb`) as raw text.
  The Front page gives the line that opens each notebook in JupyterLab instead:
  `cartoagent notebook open common/01-regions/notebooks/01-regions.ipynb`, typed in the Runbook folder.
- **In JupyterLab, start at the Report notebook** (`summary/notebooks/summary.ipynb`). Its first cell lists the
  prompt in brief and the steps in order, each linked to its notebook. Notebooks link only to notebooks.
- **The pages do not say what is out of date.** To know, ask the agent or type `cartoagent notebook status
  --runbook kidney-glomeruli`.
- **The pages are kept current by the commands.** `runbook new` writes the first Front page and Prompt page.
  After that, each command that changes what the pages show (`notebook new` and `notebook run`, the `figures`
  commands, `report export` and `report recheck`, the commands that write names) brings them up to date when it
  ends.
- **After an edit by hand** (a notebook changed in JupyterLab, a file you edited), write them again yourself:

```bash
cartoagent runbook index kidney-glomeruli            # writes the pages; runs no notebook
cartoagent runbook index kidney-glomeruli --check    # writes nothing; lists the pages that are behind (exit code 4)
```

### Which folder a command acts on

Every command printed on the pages is typed in the Runbook folder, so none of them carries `--runbook`. A
command that you type somewhere else names the Runbook with `--runbook kidney-glomeruli`. What that name means
depends on where you type it:

- **Typed inside the folder of that Runbook**, the command acts on that folder. This holds for a folder
  that was copied or sent to you and lies anywhere on your computer, also when its folder was renamed (the
  name is the `name:` of its `runbook.yaml`), and also when another Runbook of the same name exists where
  cartoagent keeps its Runbooks.
- **Typed in the folder above it**, a folder of that name there is used.
- **Typed anywhere else**, the name means the Runbook that cartoagent finds under that name.
- **`--runbook` followed by a path** always means that folder.
- A command does not print its folder every time. `cartoagent notebook status` prints it on its second line
  ("Runbook folder: ..."). When another Runbook of the same name exists elsewhere on the computer, every
  command says so in two lines; the first begins "Using the Runbook folder you are in".
- A copy that came without its `cache` folders is complete for reading. `report export` on such a copy does
  not mark a Claim for a figure whose working files are missing; it says in a note that the figure could not
  be compared with the last check.

So the rule for a folder that was handed to you is short: open a terminal inside it, and type the commands of
its Front page as they are printed.

`runbook index` only reads files: it changes no result, no notebook and no record of a run. It also works on a
Runbook made before notebooks, which gets shorter pages. The option `--no-pages` before the command name (`cartoagent --no-pages notebook run ...`; or `CARTOAGENT_PAGES=off` in the environment) stops
the commands from writing the pages by themselves (useful in a long loop of commands); `runbook index` then
brings everything up to date in one go.

## What you need installed

`scripts/setup.sh` installs everything needed to run notebooks from the command line and to open them in
JupyterLab. In another environment:

```bash
pip install 'cartoagent[notebook]'      # notebook run, figures verify, figures add
pip install 'cartoagent[lab]'           # JupyterLab, for notebook open: reading and editing notebooks
pip install 'cartoagent[map]'           # only for the interactive map
```

`notebook status`, `notebook show`, `notebook made-by`, `notebook graph`, `notebook backup` and `runbook index`
need none of these.

## The folders of a Runbook

`cartoagent runbook new` makes a Runbook with this layout:

```text
index.html  prompt.html  runbook.yaml  prompts/  names/  transcripts/
common/      work that display items or later groups read; one folder per group, e.g. common/01-regions/
items/       one folder per display item, e.g. items/01-glom-panel/
summary/     the Report: its notebook, its words (claims.yaml) and the page
```

Each group and each item is a **unit** with the same four folders:

```text
common/01-regions/
  notebooks/01-regions.ipynb     the notebook (a group may have several)
  notebooks/01-regions.run.json  what its last runs read and wrote; written by cartoagent
  scripts/                       saved scripts the notebook runs
  results/                       what the unit makes for others
  cache                          a link to <runbook>/cache/common/01-regions/: working files and logs; never under version control
  previews/                      small copies of the pictures its steps made; never under version control
```

The link leads to `<runbook>/cache/common/01-regions/`; every unit has its working files under that one `cache/`
folder of the Runbook (`cache/items/<name>/`, `cache/summary/`). `<runbook>/review/` holds the review page of
`figures review`. Notebooks link to the pictures in `previews/`, so a copy without the cache still shows them.

Make a unit with one command; the next free two-digit number is put in front of the name:

```bash
cartoagent notebook new --common regions --runbook kidney-glomeruli     # common/01-regions/
cartoagent notebook new --item glom-panel --runbook kidney-glomeruli    # items/01-glom-panel/
```

A Runbook made before notebooks (it has `run.sh` and one `results/` folder at the top) keeps working as it is.
Nothing converts it for you.

## How the agent works now

1. **It explores from the command line.** Outputs go to the `cache/` folder of the group the work belongs to,
   for example `-o personal/kidney-glomeruli/common/01-regions/cache/glom`.
2. **A result that will be used again moves into a notebook.** The agent adds a cell with the same command to a
   notebook of that group, with the output in `results/`, lists the file in the first code cell, and runs the
   notebook. It writes the cell and then runs it; it does not write cells for commands it already typed and
   leave them unrun. Every command leaves a record beside its output (`<output>.provenance.json`), so the exact command
   line is never retyped from memory.
3. **An image you keep becomes a display item.** See [Reproducible display items](reproducible-display-items.md).
4. **Before a round ends**, the agent runs every notebook that is out of date or whose file does not hold the
   outputs of a run, as a whole and in a fresh session (`cartoagent notebook run --out-of-date --all`). Each
   notebook file then holds the outputs of its run: what every cell printed is there for you to read without
   running anything. This holds for every notebook of the Runbook: one that nothing else reads may stay out of
   date after an edit, but it is never handed over unrun; it is run or deleted. The two checks `cartoagent
   notebook status --strict` and `cartoagent runbook check` must pass, and the display items are verified.
5. **When a notebook cannot be run** where the agent works (its tool blocks it), the agent stops and tells
   you. It must not write the Report or the notebooks in another way.
   [Using your coding agent](../coding-agents.md#can-notebooks-run-under-your-agent) says what to change.

## Reading a notebook

There are two ways.

**In JupyterLab, to read and to change.**

```bash
cartoagent notebook open 01-regions --runbook compare-models-kidney
cartoagent notebook open common/01-regions/notebooks/01-regions.ipynb    # the same, typed in the Runbook folder
```

JupyterLab opens in your web browser with the Runbook's folders on the left and that notebook open. Always
start it this way: the links between notebooks work only when JupyterLab was started at the Runbook folder, and
this start uses the Python that has cartoagent installed. It runs on your computer only. The command prints the
address and how to stop it (press Ctrl+C twice in that terminal).

- Automatic saving is off for this start, so a notebook you only looked at is not written again. Save your own
  edits with Ctrl+S (Cmd+S on a Mac).
- A dot on a notebook's tab right after opening does not mean that you changed something. When you close a
  notebook in which you typed nothing and JupyterLab asks "Save changes before closing?", answer "Discard"; when
  the web browser asks whether to leave the page, answer "Leave".
- The first cell of the Report notebook lists the steps of the analysis, each a link to its notebook.
- In the Report notebook, each figure, table and number cell ends with a line "Made by:" that is a link. A click
  opens the notebook that made the file, in a new tab; the line names the heading to look under.
- The first code cell of every other notebook lists the notebooks it reads from, as links.

**In the terminal.**

```bash
cartoagent notebook show 01-regions --runbook compare-models-kidney
```

```text
[1] declaration
from cartoagent.nb import notebook

nb = notebook(
    needs=[
        "dataset:kidney-sc",
        "../../names/kidney-sc.*.tsv",
    ],
    makes=[
        "results/glom.rois.geojson",
        ...
    ],
)

[7] step
nb.step("roi detect", dataset=D, m="t12-f48", target="genes", g=GLOM_GENES, shape="circle", sigma=12,
        min_frac=0.15, min_density=0.1, min_mass=300, min_radius=30, max_radius=150, name="glom",
        out="results/glom")
```

The first code cell says what the notebook **needs** (Datasets by their Alias, files of other units) and what it
**makes** (files in its `results/`). Paths are relative to the unit's folder. `nb.step("roi detect", ...)` runs
`cartoagent roi detect ...` exactly as the command line would; each `key=value` is one option. A list repeats
the option (`layer=["a", "b"]` gives `--layer a --layer b`); a tuple gives one option with several values
(`nb.step("roi make", rect=(0, 0, 200, 200), ...)` gives `--rect 0 0 200 200`; a list of tuples gives one `--rect` for each).

In the notebook of a display item (`items/<name>/`) a step told to write `results/x` writes `cache/rebuilt/x`, so
the kept files change only through `figures accept`. Cells still name `results/`: `nb.show("results/x.png")` and
`nb.table("results/x.tsv")` show the new file that waits in `cache/rebuilt/`. While the notebook is open, a new
file that differs from the kept one is marked "new (not accepted)"; that mark is never stored in the notebook.

`kidney-sc` is the Alias that this Runbook's `runbook.yaml` gives to the Dataset at
`s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml`.

## What may go in a cell

| Cell | Holds |
|---|---|
| a note | text in Markdown. Editing a note never makes a result out of date |
| the needs / makes list | the first code cell, and nothing else in it |
| values | names for things used below: an Alias, a gene list, a colour list |
| a step | one cartoagent command (`nb.step`), or one saved script from the unit's `scripts/` (`nb.script`); also showing an image (`nb.show`) or a table (`nb.table`) |
| your own code | anything else, for example a few lines of pandas to look at a table |

Your own code in a cell is allowed, and it is fine for looking. It is listed in the status, and its results
cannot become display items: cartoagent has no record yet of what such code read and wrote. Work that a result
depends on belongs in a saved script that a cell runs.

**Judgements are not cells.** Some things are decided, not computed: the name of a factor, your approval of a
name, your verdict on a cell you reviewed, the wording and status of a finding. Each is a saved file (the Names
tables in `names/`, review sheets beside the results they refer to). Notebooks read and show these files, and
re-running a notebook never makes them again. To change one, ask the agent: it runs the command that writes the
file, and for approvals only on your word.

## Editing a notebook and re-running only that part

[Working with an agent](working-with-an-agent.md) shows how to ask the agent for such a change. What follows is
the recipe by hand.

**First find the step.** Start from the result you want to change:

- On the Report, read "made by" under the figure or the table: it names the notebook, the cell and the
  heading of the step that made it. Open that notebook with `cartoagent notebook open <path>`. For a number,
  click the number first: it opens the row of its table, and the table has its own "made by".
- In JupyterLab, click the "Made by:" link in the cell of the Report notebook that shows the result.
- In the terminal, give the file or the name the Report uses for the figure, table or number:

```bash
cartoagent notebook made-by results/field.png --runbook kidney-glomeruli
```

It prints the notebook, the cell number, the heading above the cell, the values the cell uses, what reads the
file, and the line that makes it again. It runs nothing and writes nothing. When the answer says the file rests
on saved files that were decided and not computed (names, verdicts), no run changes it: ask the agent.

**Then change it.** Edit the cell in JupyterLab (or ask the agent to), save, then:

```bash
cartoagent notebook status --runbook kidney-glomeruli
```

It answers in plain sentences: whether the Runbook is in order, which notebooks are out of date and why (here:
the notebook `items/02-field` was edited since its results were made), about how long each takes to run, the
order of a run, and the line to type next.

Try the change quickly by running only the cells you touched. The cell numbers are the ones `notebook show`,
`notebook made-by` and the Report print: counted from 0 at the top of the notebook, notes included.
The number in square brackets beside a cell in JupyterLab is a different count; ignore it.

```bash
cartoagent notebook run items/02-field --cells 3 --runbook kidney-glomeruli
```

A run from the terminal changes the notebook file while JupyterLab still shows the old one, and JupyterLab does
not offer to load it. After the run, choose File, then Reload Notebook from Disk (or close the tab and open the
notebook again). If a box says "File Changed", choose Revert, never Overwrite: Overwrite would replace what the
run stored.

Trying a cell marks the notebook, and every notebook that reads its results (often the Report notebook), as out
of date, also when you changed nothing: a cell run by itself does not count as a run of the notebook. That is
expected, and the next command clears it.

That is the everyday way of working, and it is not yet the result that counts. When you are satisfied, run
what is out of date in a fresh session, from top to bottom:

```bash
cartoagent notebook run --out-of-date --all --runbook kidney-glomeruli
```

Only the notebooks that are out of date run, together with any notebook whose file holds no outputs of a run
(never run, outputs cleared in an editor, or run with `--no-save`), also one that nothing else reads. A
notebook that makes a file runs before the ones that read it. When a notebook that ran wrote a file again that another notebook reads, that reader runs in the same
call, so one call leaves nothing out of date unless a notebook failed.
Notebooks whose results still match their code and inputs are left alone. `--out-of-date` without `--all`
runs nothing and lists what would run. `notebook run --all` without `--out-of-date` redoes the whole Runbook,
except the notebooks that nothing reads.
It also empties the `cache/` folder of each unit it runs, so first move anything you want to keep from there
into a step of a notebook. `--out-of-date --all` and a run of one notebook by name empty nothing.

Each step runs as a process of its own. To set how many threads the tools of every step use, give
`--threads N` (`cartoagent notebook run --out-of-date --all --threads 2 --runbook kidney-glomeruli`); the global
`cartoagent -t N notebook run ...` does the same. Without it the steps use `CARTOAGENT_THREADS`, else 8.

For a display item the kept image is never overwritten by a run. The new image is written beside it, and you
decide:

```bash
cartoagent figures verify 02-field --runbook kidney-glomeruli    # compares the new image with the kept one
cartoagent figures accept 02-field --runbook kidney-glomeruli    # only when the new image is the one you mean
```

## What the status says

`cartoagent notebook status` runs nothing. It compares each notebook with the record of its last runs and with
the content of the files on disk (the content, never the date), and puts each notebook into one of seven
states. Its first line counts the notebooks ("Runbook kidney-glomeruli: 11 of 11
notebooks up to date"), and its second line names the folder it read ("Runbook folder: ..."). Then come the
states, as plain sentences with the line to type next; the table gives them by what they mean, not word for
word:

| State | It means | What to do |
|---|---|---|
| up to date | the results match the code and the inputs | nothing |
| notebook edited since its results were made | a code cell or a saved script changed | run the notebook |
| something it reads has changed since its results were made | a file it needs, or a Dataset, changed | `notebook run --out-of-date --all` |
| a result was changed or deleted by hand | a file in `results/` is not what the step wrote | decide: a run overwrites the hand edit; a deleted file is made again |
| reads or writes something it does not declare | the needs / makes list and the last run disagree | correct the list in the first code cell |
| fails to run | the last run stopped; the cell and the message are shown | fix the cell, or ask the agent to repair it |
| a result no notebook makes | a file in a `results/` folder that no step wrote | move its making into a step, or remove the file |

A notebook that was written and never run as a whole reads "never run". When any notebook of the Runbook does
not hold the outputs of its run, its first line says why, and the last line gives the one command that puts it
right, for example "Not ready to hand over: 2 notebooks do not hold the outputs of a run. Run: cartoagent notebook run
--out-of-date --all --runbook kidney-glomeruli". A notebook that was copied from another Runbook with its
outputs is named in the same way ("this notebook was run in another Runbook (NAME), so its outputs were not
made here"), and the same command runs it here. Otherwise the reason is one of three:

- "this notebook was never run as a whole, so its file holds no outputs (9 code cells). Run: ..."
- "cell 3 holds no stored output. This happens when cells were run one at a time, when a cell was added after the last run, when the notebook was run
  with --no-save, or when the outputs were cleared in an editor. Run the whole notebook: ..."
- "the last run of this notebook did not store its outputs (it was run with --no-save, or the file was changed
  while it ran), so the file shows older outputs. Run: ..."

`cartoagent runbook check` and `cartoagent report export` refuse such a Runbook, and the Front page marks the
notebook "not run" or "outputs missing". A notebook that holds its outputs and was edited afterwards is only
out of date. A notebook marked "exploration: nothing reads it" may stay out of date, but it must hold the
outputs of a run like every other one: run it or delete it.

For a notebook that others depend on, the status also says when its results come from cells run one at a time
and not from a run of the whole notebook in a fresh session; running the notebook once clears that. A notebook
that was not changed itself, but reads from one that is out of date, is listed as out of date too. `--strict` makes the command fail
(exit code 4) when such a notebook is not in order, or when any notebook does not hold its outputs; it must pass before a Runbook
is handed over or shared. `--files` adds one line
for each result file, and prints in full the notes that need no action (for example a list of needed files
that names a file the last run did not read), which are otherwise only counted.

`cartoagent notebook graph` shows which notebook reads what and the order of a run:

```bash
cartoagent notebook graph --runbook compare-models-kidney
cartoagent notebook graph --format mermaid --out graph.mmd --runbook compare-models-kidney
```

## When a notebook no longer runs: repair

After hand edits, a renamed file or a new version of the tools, a notebook may stop running. Ask the agent to
repair it. What it does by default:

1. **It saves a copy first.** `cartoagent notebook backup <unit> --label <word>` copies the unit's
   `notebooks/`, `scripts/` and `results/` into `backups/` in the Runbook. `notebook backup --list` shows the
   copies and `notebook backup --restore <name>` puts one back.
2. **It fixes plain breakage**: a file that was renamed or moved, a wrong path, a column name, an entry missing
   from the needs / makes list, a typing mistake.
3. **It shows you the difference of every cell it touched**, with the reason.
4. **It does not change what the analysis does** (a threshold, a filter, a method, a gene list, the regions or
   Samples compared) unless you say so. When the notebook cannot run without such a change, it stops and asks.

```bash
cartoagent notebook backup items/02-field --label before-scale --reason "try a finer scale" --runbook kidney-glomeruli
cartoagent notebook backup --list --runbook kidney-glomeruli
```

```text
backup backups/2026-11-15T230056-before-scale: items/02-field (8 file(s), 37.3 kB)
```

**The agent makes such a copy before every change it makes to a notebook**, also when you asked for one value
to be changed, not only before a repair. So "undo the last change to 02-field" always has something to put
back: the agent restores the copy it made before that change (`notebook backup items/02-field --restore
<name>`, which first keeps the present state), runs what is out of date, and brings the Report up to date. A
change you make by hand has a copy only when you made one with `notebook backup`.

## The Report

The Report is one local HTML page with the findings of the Runbook: each finding (a *claim*) with its status,
the numbers it quotes, the figures behind it, the open questions, and what changed since the previous round.
It is made on request and never uploaded.

Two files hold it, both in `summary/`:

| File | Holds | Who changes it |
|---|---|---|
| `claims.yaml` | the words: title, lead text, the claims with their status, captions, questions | the agent, when you ask. It is a saved file, like a Names table: no run re-makes it |
| `notebooks/summary.ipynb`, the Report notebook | where each number, figure, flow diagram and table comes from | the agent, or you in JupyterLab |

No number is typed into the words. The text says `{{num:glom_f1}}`, and a cell of the Report notebook reads
that number from its table, so the page cannot drift from the results:

```python
nb.number("glom_f1", "../common/04-scores/results/glomeruli.summary.tsv", row={"layer": "t12-f48"},
          col="mean_f1", format=".3f", label="glomeruli, mean F1")
nb.figure("glom_maps", item="01-glom-panel")
nb.claim("c_glom")
```

Start one, and write the page:

```bash
cartoagent notebook new --report --runbook kidney-glomeruli    # summary/notebooks/summary.ipynb and summary/claims.yaml
cartoagent report export --runbook kidney-glomeruli            # summary/results/report.html
```

`report export` runs the Report notebook in a fresh session, and only that notebook. `notebook run --all` does
not write the Report. When another notebook was never run, or does not hold the outputs of its run, the export
writes nothing and says what to run: "no page was written: 1 notebook was never run, so the Report would rest
on results no notebook made: ... Run: cartoagent notebook run --out-of-date --all --runbook kidney-glomeruli,
then cartoagent report export --runbook kidney-glomeruli".

In a Runbook that has notebooks, `report export` is the only command that writes the Report. `cartoagent report
init` and `cartoagent report build` write nothing there and say so: "nothing was written: this Runbook has
notebooks, so its Report is written from them by `cartoagent report export --runbook kidney-glomeruli`, which
runs them and checks every number against them. ...".

### Reading the Report

- **Figures** is the part with every figure, flow and table in full. A *display item* is only a kept image that
  is compared pixel by pixel; it carries a mark (*verified* with its date, *unchecked*, *differs* or *failed*).
  In a Runbook that has at least one display item, a figure that is not one carries the sentence "Rebuilt by
  its notebook; not pixel-checked." In a Runbook with no display item no figure carries it.
- **"made by"** under each figure, in its enlarged view and under each table names, as plain text, the
  notebook that made it, the cell and the heading the step is under, for example "made by
  common/05-flows-dotplots/notebooks/05-flows-dotplots.ipynb, cell 6, under 'Marker genes by label'".
- **A table whose step reads Judgement files** (saved files that were decided, not computed: names, verdicts)
  says so and names the files: running a notebook does not change those; to change one, ask the agent. The
  line that stays in view above a long table says it in a few words ("reads 12 Judgement files") that link to
  that note. `notebook made-by` says the same in the same words.
- **A table that has no title of its own** is titled by the heading above the step that made it, followed by
  the name of its file, so that two tables made under one heading do not carry the same title.
- **A number** in a claim is a link. A click goes to the row of its table and frames the cell it was read from.
- **Notebooks, in the order of a run** is the last part: each notebook with the line that runs it.
- **Write each caption so that it stands alone.** A figure can be opened by itself, enlarged or from another
  page, so a caption that begins "As above" or "As the ..." points at something that is not on the screen. The
  export prints a note for the author about each such caption; it never makes a Draft.

The export also writes `summary/sources.json`: for each figure, flow, table and number of the Report, the file
it is read from and the notebook and step that made it. It is kept under version control. The Front page and
`cartoagent notebook made-by` read it, which is why the names the Report uses are known only after an export.

### When the page says DRAFT

The export compares the results as they are now with what they were when each claim was last checked. When
something that a claim rests on changed, the page is a **Draft report**: `summary/results/report.draft.html`,
marked DRAFT at the top, at the bottom and on each claim concerned. The export prints one sentence for each
change, under the Claim it concerns, and then, as its last lines, the page it wrote and what to do next:

```text
What changed since each Claim was last read:
Claim 2 "Podocyte markers are sharpest in the pixel-level model":
  - The number "mean F1 in glomeruli" was 0.412 when Claim 2 "Podocyte markers are sharpest in the pixel-level model" was last checked and is 0.398 now.

DRAFT report written: personal/kidney-glomeruli/summary/results/report.draft.html (the last Report is kept at personal/kidney-glomeruli/summary/results/report.html)
  1 of 6 Claims marked: each has to be read again ("What changed" above says why; the Draft page says it under each marked Claim).
What to do next:
  To turn the Draft into the Report, ask the agent:
      "read the marked claims again and export the Report"
  You can record your own reading of a marked Claim as well:
      cartoagent report recheck --claim c_glom --by user --note "what I changed; the conclusion is unchanged" --runbook kidney-glomeruli
    A reading by the user is stored and shown on the page, but it does not turn the Draft into the Report: for that the agent reads the Claim too.
```

Warnings come before these lines, counted by kind with a few examples; the full list is in
`summary/cache/report.warnings.txt`.

What makes a Draft:

- a number a claim quotes reads differently at the digits shown, or its row is gone;
- a figure behind a claim was made again from different data (new colours or a new size alone do not count);
- a saved file a claim rests on, such as a Names table, changed, or is older than what it was based on
  (the second needs the Record of the command that made the file, for example `annotate apply --names-out`,
  wherever in the Runbook that command put it; when a file has none, as a file written by hand, the export
  prints a note and the page says so: "... have no Record of what they were made from (...). A change of such
  a file itself is found and makes a Draft; a change of the evidence behind it is not found. Nothing has to be
  run again for this, and a file written by hand has no Record.");
- the status of a claim was changed;
- a claim is new and has never been checked (so the first export of every Report is a Draft);
- something is not in order: a notebook is out of date or fails, a display item is not verified, a result was
  changed by hand.

Rewording a claim, a caption or the order of the claims does not make a Draft.

The agent then reads each marked claim again against the new results. A claim that still holds as written it
records as read again, with a note, without asking. When the wording or the status of a claim should change,
it shows you what it proposes and waits for your word before it changes `claims.yaml`. The record of a
re-check:

```bash
cartoagent report recheck --runbook kidney-glomeruli --claim c_glom \
    --note "mean F1 went from 0.412 to 0.398 after the regions were detected again; still the highest of the three layers; status kept"
cartoagent report export --runbook kidney-glomeruli
```

The note is shown in the Report beside the claim, with the date and who recorded it. A re-check is accepted
only for what the last export listed: after any further change the command stores nothing and asks for another
export. A re-check cannot clear a notebook that is out of date or failing, a display item that is not verified
or a number whose row is gone: those are run or fixed. You can record a re-check of your own with `--by user`.
It is stored and shown as yours, and the page stays a Draft until the agent has re-checked the claim too.

While a Draft is the newest export, the last Report stays where it was, with one line at its top saying that
newer results exist. The next export with nothing pending writes a new Report and removes the Draft. Quote and
link only the Report.

Limits worth knowing: a changed number or figure is found only after the notebooks were run again (before
that, the changed input shows as a notebook that is out of date). The record of re-checks,
`summary/claims.checked.json`, is a plain file under version control: nothing proves a note is true or who
typed it, and an edit of that file by hand is seen only in its history.

A Runbook that had a `summary/report.yaml` before it got notebooks keeps working with `cartoagent report check`
and `cartoagent report build` until it is changed over. `cartoagent report convert --runbook <name>` writes `claims.yaml` and the Report
notebook from it and leaves `report.yaml` as it is. When the notebook that is there holds cells that are not
carried over, `summary/` is first copied to `backups/`.

## Move an older Runbook, and copy a Runbook to another computer

A Runbook made before the one cache folder keeps each unit's working files in a real `cache/` folder inside the
unit. `cartoagent runbook check` says so in one line. `cartoagent runbook move-cache <name> --dry-run` shows what
would change; `cartoagent runbook move-cache <name>` copies the files it rewrites to `backups/`, moves each
unit's cache under `<runbook>/cache/`, leaves a link in the unit, moves the review page to `review/`, and
rewrites the path text in run files and the picture links in saved notebooks. Run it a second time and it does
nothing. Then run `cartoagent figures review` once to write the review page again.

### Copy a Runbook to another computer

Copy with `rsync`, never with `zip` or `scp -r`, which follow the `cache` links and copy the cache again
under every unit. Let cartoagent write the list of what to leave out:

```bash
cartoagent runbook copy-rules kidney-glomeruli --out leave-out.txt --to laptop:Runbooks/
```

It prints what is left out (`cache/`, `backups/` and the large `results/` of common groups), with sizes, and the
`rsync` line to run, which uses `--exclude-from=leave-out.txt`. The `results/` of items and of `summary/`,
`review/` and the `previews/` folders are copied, so the copy shows its figures, the Report, the review page and
the pictures in the notebooks. A notebook that needs a cache file, `figures review`, `figures accept` and
`report recheck` answer "the cache was not copied" on the copy and change nothing: run them on the computer that
ran the notebooks.

## Sharing

`cache/`, `review/`, `previews/` and `backups/` are never under version control. Everything else in a Runbook is, with one exception
that needs no action from you: when the `results/` of a common group holds a file over 10 MB, or more than
50 MB in total, that folder is left out, and `runbook check`, `runbook commit` and `runbook promote` each say
so in one line. Two keys of `runbook.yaml` change this: `untracked:` (patterns of files to keep out, for
example `items/*/results/`) and `tracked:` (a large group to keep in).

The Front page and the Prompt page are under version control, so a person who receives the Runbook can
double-click `index.html` at once. They hold no path of your computer, no date other than the date of the
prompt, and nothing about what is out of date. A page is written only when its content changes, so they change in the history only when
the Runbook does. A link is made only to a file that is kept under version control; anything else is shown as a
plain path with the notebook that makes it. `runbook commit` writes the pages before it adds files, and `runbook share` and
`runbook promote` write them again in the copy.

`runbook check` warns about a page that is behind (the files changed with no cartoagent command) and about a
link whose file is not there. `cartoagent runbook index` clears the first.

Before you commit or promote:

```bash
cartoagent notebook status --strict --runbook kidney-glomeruli
cartoagent figures verify --runbook kidney-glomeruli
cartoagent report export --strict --runbook kidney-glomeruli     # exit code 4 when the page is a Draft
cartoagent runbook index kidney-glomeruli                        # the pages, after any edit by hand
cartoagent runbook check kidney-glomeruli
```

## Not built yet

- **A record for your own code in a cell**, so that its results could be display items. Until then the Report
  marks a figure or table such code made as "made by code that is not a cartoagent command", and a hand edit
  of such a file is not found.
- **Maps coloured by label, and molecules, on the [interactive map](interactive-map.md).**
