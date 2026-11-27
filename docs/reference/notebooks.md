# Notebooks: reference

The files, lists and fields behind the notebooks of a Runbook. For how to work with them, see
[Working with notebooks](../guides/notebooks.md).

## Layout

```text
<runbook>/
  index.html  prompt.html  runbook.yaml  figures.yaml  prompts/  names/  transcripts/
  common/<NN>-<what>/
      notebooks/<name>.ipynb         one or more
      notebooks/<name>.run.json      the run file, one per notebook
      scripts/  results/  cache (link)
  items/<NN>-<name>/
      item.json  rebuild.sh
      notebooks/<NN>-<name>.ipynb    exactly one
      notebooks/<NN>-<name>.run.json
      scripts/  results/  cache (link)
  summary/
      notebooks/summary.ipynb        the Report notebook
      claims.yaml  claims.checked.json
      scripts/  results/  cache (link)
  cache/                             every unit's working files: cache/common/<NN>-<what>/, cache/items/<name>/, cache/summary/
  review/                            the review page and the difference images
  backups/<date and time>[-label]/
```

- A **unit** is one folder `common/<group>`, `items/<name>` or `summary`. A folder under `items/` is a unit only
  when it has `notebooks/`.
- A Runbook is in the notebook layout when it has `common/` or any `items/*/notebooks/`. `cartoagent runbook
  new` creates `common/` and `items/` (empty), so every new Runbook is. A Runbook without them is in the earlier
  layout (`run.sh`, one top-level `results/`) and every command treats it as before.
- Names are `<NN>-<what>` with a two-digit number, the next free one in `common/` and in `items/` separately. A
  number is never changed afterwards.
- Every path typed in a notebook is relative to the unit folder, which is also the working folder of every
  step: `results/x.tsv`, `cache/maps/a.png`, `scripts/tiles.py`, `../../common/01-regions/results/glom.geojson`,
  `../../names/kidney.t12-f48.tsv`.

### What is under version control

| Path | Tracked |
|---|---|
| `cache/` (the folder, and the `cache` link in each unit), `backups/`, `.ipynb_checkpoints/`, at any depth | never |
| `review/`, and `previews/` in a unit | never (they are copied with the Runbook) |
| `notebooks/` (with the run files), `scripts/`, `item.json`, `rebuild.sh` | yes |
| `items/*/results/`, `summary/` | yes |
| `common/*/results/` | yes, unless the folder holds a file over 10 MB or more than 50 MB in total: then it is left out, and `runbook check`, `commit` and `promote` each print `left out (large): common/<group>/results/ <size>` |

`runbook.yaml` may hold two lists of path patterns, relative to the Runbook: `untracked:` (files to keep out, for
example `items/*/results/` or `summary/results/report*.html`) and `tracked:` (a large common group to keep in). `*` and
`?` stay inside one part of a path; a pattern that names a folder covers everything below it. `runbook commit`
writes the left-out folders and the `untracked:` patterns into a marked block of `<runbook>/.gitignore`.

## The needs / makes list

The first code cell of a notebook, and nothing else in that cell:

```python
from cartoagent.nb import notebook

nb = notebook(
    needs=[
        "dataset:kidney-sc",
        "../../common/01-regions/results/glom.glom_05.geojson",
        "../../names/kidney-sc.t12-f48.tsv",
    ],
    makes=["results/glom.panel.png", "results/glom.panel.pdf"],
    embed_images=False,
)
```

| Argument | Meaning |
|---|---|
| `needs` | what the notebook reads from outside its unit: `dataset:<Alias>` for a Dataset of `runbook.yaml`, and file paths |
| `makes` | the files it writes to its `results/` |
| `embed_images` | `True` stores images inside the notebook file; the default stores a link to each image file |

- In this example `kidney-sc` is the Alias of
  `s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml`
  in `runbook.yaml`.
- The lists are plain text. cartoagent reads them without running the notebook.
- `*` (any run of characters) and `?` (one character) may stand for part of one path part: `results/glom.glom_0?.geojson`,
  `../../common/03-region-tables/results/pb/*.pseudobulk.tsv`.
- The unit's own `scripts/` and records (`*.provenance.json`) need no entry.
- A notebook reads another when one of its `needs` entries can name a file that one of the other's `makes`
  entries can name. This is decided from the two texts alone.

Layout rules, reported by `notebook graph` and `runbook check`:

| Rule | Meaning |
|---|---|
| `item-reads-item` | an item needs a file of another item |
| `common-reads-later` | a common group needs a file of a common group with a higher number |
| `item-reads-summary` | an item needs a file of `summary/` |
| `cycle` | notebooks need each other in a circle |
| `needs-unmade` | a needed file of another unit that no notebook makes |

## The cell helper

`nb` is the object the first code cell made.

| Call | What it does |
|---|---|
| `nb.step(command, *args, out=None, show_show_text=False, **options)` | runs one cartoagent command. `key=value` becomes `--key value`; `_` becomes `-`; a one-letter key becomes `-k value`; `True` gives the flag alone; `False` and `None` are left out; a list repeats the option; `lambda_=` gives `--lambda`. `out=` is written last as `--out`. `show_text=True` also shows what the command printed when it made no file |
| `nb.script(script, *args, out=None, **options)` | runs one saved script under the unit's `scripts/`. The script must end with `cartoagent.record.write(...)`. A script of another folder is refused: "nb.script: ../01-tiles/scripts/tiles.py is not a saved script in common/02-loose/scripts/ (a notebook runs only the scripts of its own folder: copy the script into common/02-loose/scripts/, or run the step in a notebook of the folder that owns the script)" |
| `nb.run_args(argv, reads=())` | runs one ready argument list: everything after `cartoagent` |
| `nb.draw(description, out)` | runs every draw command of a view description ([The interactive map](../guides/interactive-map.md)) |
| `nb.show(*images, caption=True, width=None)` | shows images by link, each with the text of its `.caption.md` when there is one |
| `nb.table(path, rows=20, columns=None)` | shows the first rows of a `.tsv` or `.csv` table |

Each call of `step`, `script` and `run_args`, and each command of `draw`, is one **step**. It runs as its own
process, so its record is the same as from the command line. Afterwards:

- the cell shows the command, its warnings and the files it made, with no time, date or machine path, so
  running it again does not change the notebook file;
- everything the step printed is in `cache/logs/<step key>.log`;
- the step has an entry in the run file.

A step that needs a decision (exit code 3) stops the notebook and shows the choices. Any other failure stops it
with the message and the last lines the step printed.

In an item notebook, a step told to write to `results/` writes to `cache/rebuilt/` instead. The kept files in
`results/` change only through `cartoagent figures accept`.

### Kinds of cell

`cartoagent notebook show` prints the kind of each cell. It is found from the text of the cell; nothing is run.

| Kind | Rule |
|---|---|
| `text` | a Markdown or raw cell. Never part of any comparison |
| `declaration` | the first code cell with text in it |
| `constants` | only plain values given a name: text, numbers, and lists, tuples, sets and dictionaries of them |
| `step` | only: calls of the helper; plain values given a name; an import of a cartoagent module; `viewer.describe(...)`, `viewer.load(...)` and `viewer.show_map(...)`; and at most one `for` loop over a written-out list whose body holds only these |
| `free` | anything else: other imports, pandas code, a function definition, a line starting with `!` or `%` |
| `empty` | a code cell with no text |

A value set in one cell and used in a later one is followed only for names set by a plain line (a constant, an
import, `desc = viewer.describe(...)`). A name set inside a loop, or the value a helper call returns, is used
only in its own cell.

## The run file

`notebooks/<stem>.run.json`, beside the notebook, written by cartoagent after every step and at the end of a
run. It is tracked. Do not edit it.

```json
{
  "format": "cartoagent notebook run",
  "format_version": 1,
  "notebook": "items/01-glom-panel/notebooks/01-glom-panel.ipynb",
  "steps": [
    {
      "key": "e7b6e4039b59:0",
      "cell_sha256": "e7b6e403...",
      "context_sha256": "f143317b...",
      "clean": true,
      "command": "cartoagent draw factors",
      "record": "items/01-glom-panel/cache/maps/glom_05-t12.factors.provenance.json",
      "reads":  [{"path": "common/01-regions/results/glom.glom_05.geojson", "sha256": "735a562a...", "size": 6209}],
      "needs":  [{"path": "names/kidney-sc.scres1.tsv", "sha256": "6c0d833d...", "size": 7021}],
      "writes": [{"path": "items/01-glom-panel/cache/maps/glom_05-t12.t12-f48.png", "sha256": "e620d904...", "size": 23751}],
      "datasets": [{"alias": "kidney-sc", "sha256": "1332e2da..."}]
    }
  ],
  "clean": {"ok": true, "date": "2026-11-15T22:49:32", "code_sha256": "4194c323...", "seconds": 8,
            "runbook": "kidney-glomeruli",
            "cartoagent": {"version": "0.1.0", "commit": "9f6ffc0a..."}},
  "last_failure": null
}
```

| Field | Meaning |
|---|---|
| `clean.runbook` | the name of the Runbook the last run of the whole notebook was made in (`name:` of `runbook.yaml`, else the folder name). A run of chosen cells (`--cells`) does not change it. When it names another Runbook, the notebook was copied here with its outputs: `notebook status` and `runbook check` say so, and `notebook run --out-of-date --all` runs it. A record written before this field existed raises nothing. Promotion and `runbook share` keep the name |
| `steps[].key` | the first 12 characters of the cell's hash, a colon, and the number of the helper call inside the cell |
| `cell_sha256` | the hash of the step's own cell |
| `context_sha256` | the hash of what the cell may depend on above it: the first code cell, the value cells and the cells with code of your own, and the lines of earlier step cells that set a name |
| `clean` (of a step) | `true` when the entry was written inside a run of the whole notebook in a fresh session; `false` after `notebook run --cells` or a cell run by hand |
| `record` | the record of the step, or `null` |
| `reads` | the files the step's records name as read |
| `needs` | every file matching the notebook's needs list that is not already in `reads` |
| `writes` | the files the step wrote, then its records, hashed after the step |
| `datasets` | each Dataset the step opened, with a hash of its address (and of the Catalog file, for a local one) |
| `clean` (of the file) | the last run of the whole notebook in a fresh session: its date, the hash of all code cells, how long it took, the cartoagent version. `null`: never run this way. `outputs_saved: false` is added when that run did not write its outputs into the notebook file (`--no-save`, or the file was changed while it ran); the notebook is then not ready to hand over |
| `last_failure` | `null`, or the cell, the kind (`stop`: a step needs a decision; `step`; `python`), the exit code, the message and the choices of the last run that stopped |

Paths are relative to the Runbook. Hashes are sha256 of the file content. Text cells, outputs and metadata of
the notebook are never hashed.

A record written by a step also carries a `step` key (`notebook`, `key`, `cell_sha256`, `reads`), and paths
relative to the Runbook, so it holds no machine path.

## Status

`cartoagent notebook status [NOTEBOOK ...] [--strict] [--files]` reads the notebooks, the run files and the
files they name, and hashes those files again. Nothing is run. File dates are never used.

Without `--json` the answer is written for a person: plain sentences that name each notebook that is not in
order, say why, and give the line to type next. Those sentences may be reworded between versions; the keys
under `--json` are the fixed part. The table gives each state by its meaning and its key.

| State | Key | When |
|---|---|---|
| fails to run | `fails` | the run file notes a failure of the code as it is now |
| notebook edited since its results were made | `edited` | a step cell has no current entry (its cell or what it depends on changed), a saved script changed, or the notebook never ran (`never_run`) |
| something it reads has changed since its results were made | `input-changed` | a file or Dataset an entry read has other content now |
| a result was changed or deleted by hand | `result-changed` | a file in `results/` differs from the hash in `writes`, or is gone while others are there |
| reads or writes something it does not declare | `undeclared` | `read-not-declared`, `write-not-declared`, `write-outside-unit`, `declared-not-made` |
| up to date | `up-to-date` | none of the above |
| a result no notebook makes | `no-notebook` | per file: a file under a `results/` folder that no step wrote. Judgement files are not listed |

A notebook can be in several states; the first one in the order above is said first.

- **The text form** begins with `Runbook NAME: N of M notebooks up to date` (M counts the notebooks that
  something reads; `(K more that nothing reads)` follows when there are exploration
  notebooks) and `Runbook folder: PATH`. Notes of the kinds `declared_not_read` and `tool_changed` ask nothing
  of the reader: they are counted on one line and printed in full with `--files`. The JSON is the same in both
  cases and keeps every note.
- **Required notebook**: every item notebook, the notebook of `summary/`, and a common notebook that makes
  something another notebook reads. The Runbook is `clean` when no required notebook is out of date, fails or is
  `undeclared`. A common notebook nothing reads is marked `exploration` ("exploration: nothing reads it"): it
  is listed, plain `--all` does not run it, and it may stay out of date without making the Runbook not clean.
  It is still never handed over unrun (*Ready to hand over*, below): run it or delete it.
- **Out of date**: `edited`, `input-changed`, and a notebook whose result is gone. A result changed by hand is
  reported and is not put on the list of notebooks to run, because a run would overwrite the edit.
- **Results from cells run by themselves** (`run_clean` false): said for a required notebook when a step entry
  was not written inside a run of the whole notebook in a fresh session (`notebook run --cells`, or a cell run
  by hand in JupyterLab). A file made that way is not trusted by its readers until the notebook has been run,
  so the notebook and its readers are out of date until then, also when the cell was not changed.
- **A reader of an out-of-date notebook** that was not changed itself is listed as out of date too, with that
  reason.
- A new version of the tools is reported in a note (`tool_changed`) and makes nothing out of date. A file
  that the needs list names and the last run did not read is a note too (`declared_not_read`): nothing is
  wrong with the results.
- The text output says each reason and each note as a sentence, with the command to run where there is one;
  the keys named here (`not-run-clean`, `needs-not-ready`, `declared_not_read` and the others) are the ones
  of the JSON.
- **Judgement files**: a file is one when it matches a pattern of the `judgements:` list in `runbook.yaml`, or
  when the newest record that lists it was written by `annotate`, `names` or `roi review`. The status adds a
  note when a Judgement file is older than what it was based on. Nothing is run for it.
- **Never run**: a notebook that was never run as a whole (no code cell is numbered and no run of the whole
  notebook is on record) reads `never run [out of date]`, also when single cells of it were tried (JSON: it is
  listed in `hand_over.never_run`; `primary` is `edited` with the detail `never_run` when there is no run file
  at all).
- **Ready to hand over**: every notebook of the Runbook, required or not, holds the outputs of a run of the
  whole notebook. One rule decides it (`cartoagent/notebook/stored.py`), the same for `notebook status`,
  `runbook check`, `report export` and the Front page. A notebook is on the list when it was never run, when
  a code cell has no number, when a cell that shows something (a call of the cell helper, or
  `viewer.show_map`) holds no output, or when its last run did not store the outputs (`outputs_saved: false`).
  A cell that only imports, sets a value or calls `viewer.describe` rightly holds no output. A notebook that
  holds its outputs and was edited afterwards is out of date and is not on the list. For a notebook on the
  list the first reason line is one of:
    - "this notebook was never run as a whole, so its file holds no outputs (9 code cells). Run: cartoagent
      notebook run 01-comparison --runbook NAME"
    - "cell 3 holds no stored output. This happens when cells were run one at a time, when a cell was added after the last run, when the notebook was
      run with --no-save, or when the outputs were cleared in an editor. Run the whole notebook: cartoagent
      notebook run 01-comparison --runbook NAME"
    - "the last run of this notebook did not store its outputs (it was run with --no-save, or the file was
      changed while it ran), so the file shows older outputs. Run: cartoagent notebook run 01-comparison
      --runbook NAME"

    and the last line reads `Not ready to hand over: N notebooks do not hold the outputs of a run. Run: cartoagent notebook run
    --out-of-date --all --runbook NAME`. That one command always clears the list.
- **Run in another Runbook**: a notebook whose run file names another Runbook (`clean.runbook`, above) is not
  ready to hand over either. Its line reads "this notebook was run in another Runbook (OTHER), so its outputs
  were not made here. Run: cartoagent notebook run --out-of-date --all --runbook NAME", and the last line "Not
  ready to hand over: 2 notebooks were run in another Runbook (OTHER), so their outputs were not made here.
  Run: cartoagent notebook run --out-of-date --all --runbook NAME". `runbook check` gives the same sentence as
  an error for each such notebook.
- **The last line when nothing is on the list**: "Nothing to run: every notebook is up to date.", or, when
  only exploration notebooks are out of date, "Nothing has to be run: every notebook that another notebook
  or the Report reads is up to date. (A notebook marked "exploration: nothing reads it" may stay out of date:
  its file still holds the outputs of its last run.)"
- `--strict`: exit code 4 when a required notebook is out of date, fails or is `undeclared`, or when any
  notebook, required or not, does not hold the outputs of its run or was run in another Runbook ("the Runbook X
  is not ready to hand over: 2 notebooks were run in another Runbook (OTHER), so their outputs were not made
  here (nb1, nb2). Run: ...").

Under `--json` the result holds `runbook`, `clean`, `hand_over` (`ready`, `no_outputs`: the notebook paths,
`never_run`: those of them that were never run, `run_elsewhere`: each notebook run in another Runbook with that
Runbook's name, `why`: a sentence for each, `command`), `notebooks` (each with `notebook`, `unit`, `kind`,
`required`, `exploration`, `primary`, `categories`, `out_of_date`, `run_clean`, `why`, `needs`, `makes`,
`needed_by`, `free_cells`, `last_clean`, `seconds`, `tool_changed`), `results` (each with `path`, `made_by`,
`category`), `rules`, `run_order`, `out_of_date` and `notes`.

## Running

`cartoagent notebook run` needs the extra `cartoagent[notebook]`.

| Form | What runs |
|---|---|
| `notebook run NOTEBOOK ...` | the named notebooks, each in a fresh session from top to bottom; makers before readers |
| `notebook run --out-of-date` | nothing: lists the notebooks that are out of date or do not hold the outputs of a run made in this Runbook, and exits 3 ("2 notebook(s) are out of date or do not hold the outputs of a run made in this Runbook, in the order of a run: 01-regions (about 2 s, does not hold the outputs of a run made in this Runbook); ...") |
| `notebook run --out-of-date --all` | every out-of-date required notebook, and every notebook, required or not, whose file does not hold the outputs of a run or whose run file names another Runbook; in the order of a run |
| `notebook run --out-of-date NOTEBOOK ...` | those of the named ones that are out of date or do not hold the outputs of a run made in this Runbook |
| `notebook run --all` | every required notebook (not the exploration ones, so `--out-of-date --all` may still be needed after it); the `cache/` of each unit is emptied just before its first notebook runs (an item's `cache/rebuilt/` is kept) |
| `notebook run NOTEBOOK --cells I,J` | in a fresh session: the first code cell, the cells above that set values, and the chosen cells. Not a run of the whole notebook |

- Before anything runs, the files the chosen notebooks need are checked. When one must be made again first by a
  notebook that was not chosen, nothing runs (exit 4) and the message names the notebooks and the command.
  A file that is not there, that no notebook makes and that no needs list names any more (only an old run file
  does) does not stop the run. A missing file that is still on a needs list does: "nothing was run:
  gene_sets.tsv (missing: it is not there, made by no notebook). A file that is not there and that no notebook
  makes: put it back, or, when it is no longer used, take it off the needs list in the first code cell of
  01-panel and run again."
- When a run goes through, the notebook file gets its outputs and the run file is written. When it fails, both
  stay as they were and the run file notes the failure.
- **The notebook file must hold the outputs of its run.** `runbook check` gives an error (and `runbook
  commit`, `runbook promote` and `report export` refuse) for any notebook of the Runbook, also an exploration
  one, that is on the list of *Ready to hand over* above, with the same sentence as the status: "this notebook
  was never run as a whole, so its file holds no outputs (9 code cells). Run: cartoagent notebook run
  01-comparison --runbook NAME". A notebook that ran and was edited afterwards stays a warning ("not clean:
  notebook edited since its results were made ..."); a never-run notebook is never called "edited".
- What is stored is the text a cell printed, the first rows of a table and a link to each file. A widget, an
  error stream and a machine path are not stored, and `runbook check` refuses one output over 100 kB or more
  than 1 MB in a file: show a large table by its first rows and an image by its link, then run again. Clearing
  the outputs is never the fix.
- `--timeout SECONDS` limits one cell; `--keep-going` goes on with the notebooks that do not need the one that
  failed. `--no-save` does not write the outputs back into the notebook file; the run file then says so
  (`outputs_saved: false`), and the notebook is not ready to hand over until it is run again without the
  option. The run ends with "the outputs were not stored (--no-save): NOTEBOOK. To store them: cartoagent
  notebook run --out-of-date --all --runbook NAME". The result of every `--out-of-date` run lists under
  `no_outputs` the notebooks that still hold none.
- **The session.** A run talks to its Python session over a local connection (127.0.0.1). In a shell that may
  not open one (a coding agent's sandbox), the notebook is run without a connection, in a child process
  reached over pipes; the notebook file and the results come out the same, and one line says so: "note: this
  shell may not open local connections; the notebook was run without one". `CARTOAGENT_NOTEBOOK_SESSION=pipes`
  or `=kernel` chooses one way; unset, a connection is used where it works. Without a connection the IPython
  settings in the user's home are not read and `input()` fails at once. When no session can start at all, the
  command stops with exit 5 (`"error": "NoLocalConnection"` under `--json`): "nothing was run: this shell may
  not open a local connection, which a notebook session needs (...)". `cartoagent doctor` and `cartoagent
  agents check` print which case holds on the line `notebooks can run here:`.

Exit codes: 0 all ran; 3 a step needs a decision, or `--out-of-date` alone; 4 a notebook failed in its own
code, something must be run first, or a layout rule is broken; 5 a tool of a step failed, or no notebook
session could start.

## Backups

`cartoagent notebook backup UNIT ... [--label TEXT] [--reason TEXT]` copies `notebooks/`, `scripts/` and
`results/` of the named units, and `item.json` and `rebuild.sh` of an item, to
`<runbook>/backups/<date and time>[-label]/` with a `backup.json` (the files and their sha256). `--list` lists
the backups; `--restore STAMP [UNIT ...]` first copies the present state, then puts the backup back. `cache/` is
never copied or changed. Backups are local and never tracked.

The agent makes a backup (label `before-change`, with the change as `--reason`) before every edit of a
notebook, also for one value. "Undo the last change" means: restore the newest such backup of that unit, then
`notebook run --out-of-date --all`. The copy a restore makes first carries the label `before-restore`.

## Which Runbook a command acts on

Commands take the Runbook as `--runbook NAME` (or, for `runbook index`, `runbook check` and the like, as the
name itself). `runbook index` accepts both: `cartoagent runbook index NAME` and
`cartoagent runbook index --runbook NAME` do the same.

| What is given | Where it is typed | The folder used |
|---|---|---|
| `--runbook NAME` | inside a Runbook whose folder is named NAME, or whose `runbook.yaml` says `name: NAME` (a copy in a renamed folder) | that folder |
| `--runbook NAME` | in a folder that holds a Runbook folder NAME (its `runbook.yaml` has a `name:`) | that folder |
| `--runbook NAME` | anywhere else | the Runbook of that name in the places cartoagent keeps Runbooks (a private copy before the public one) |
| `--runbook FOLDER` (a path that holds `runbook.yaml`, absolute or from the current folder) | anywhere | that folder |
| nothing | inside a Runbook folder | that folder, for `notebook ...`, `figures ...`, `report ...`, `names check`, `runbook index` and `runbook check`; other commands need the name |
| `--location WHERE` with a name | anywhere | the Runbook of that name in that place; the current folder does not count |

Every command printed on the pages is written without `--runbook` and is typed in the Runbook folder (the
fifth row). So the lines are right in a folder that was copied or sent to someone: they act on that folder,
also when another Runbook of the same name exists elsewhere on the computer.

A command does not print its folder every time. `notebook status` prints it on its second line (`Runbook
folder: ...`). When the folder used is the one in front of the user and another Runbook of that name exists
in the places cartoagent keeps Runbooks, the command says so once, on stderr and in the `warnings` of
`--json`, in two lines: `Using the Runbook folder you are in: PATH` and `(another Runbook named NAME is at
PATH; it is not touched)`. Only the lookup that chooses the folder a command works on says this line; a hint that a
command prints names the Runbook in the way that reaches the folder it worked on. The rule does not read the
environment: it is the same in a terminal started from JupyterLab or from a notebook.

`report export` on a copy without its `cache` folders: a Record under `cache/` is a working file and is not
saved with the Runbook, so its absence is not a change of the data. A figure whose data cannot be compared for
that reason gets no finding; the export says so in a note (in `warnings` and on the page), and a run of the
figure's notebook writes the working files again.

## The `prompt:` and `asks:` keys of `runbook.yaml`

The Front page and the Prompt page are written from these keys, from `summary:` (the answer in two or three
sentences) and from `summary/claims.yaml`.

| Key | What it is | When it is left out |
|---|---|---|
| `prompt.file` | the prompt, verbatim, as a Markdown file in `prompts/`; a list for several | the Markdown files of `prompts/`, in the order of their names |
| `prompt.label` | a few words printed in parentheses after the heading, for a prompt that is not verbatim: `not a verbatim prompt; reconstructed post-hoc` | no label |
| `prompt.agent`, `prompt.date` | the agent the prompt was given to, and when | not shown |
| `prompt.summary` | 4-6 bullets that say what the prompt asks (the Front page, "What was asked") | no bullets |
| `datasets` | each Alias with its address. The Front page prints them in "What was asked" ("Dataset examined: **alias**, read from `s3://.../catalog.yaml`", with "; Sample: s1" when `samples:` names one), and the Report prints one row per Alias, `Dataset <alias>`, at the top of the block under the Summary, unless the `context:` of `claims.yaml` already holds the address. A bare id reads "CartoStore id `ID` (runbook.yaml gives this id and no address)"; a Dataset with only `local:` reads "a folder on the computer where the analysis was run (runbook.yaml names no public copy)", and its path is never printed. The rows are made when the page is written: a Report gains them at its next `report export`, and a Front page is behind until `cartoagent runbook index` | nothing is printed |
| `asks` | 4-6 sentences for "Things to ask the agent", each written without "In the Runbook NAME,": the Front page prints those words once | sentences made from the Runbook's own names |

`cartoagent runbook new NAME --prompt-file FILE` saves the prompt when the Runbook is created. It copies FILE
unchanged to `prompts/<today>-question.md` and writes `prompt.file`, `prompt.date` (today) and, when the
environment variable `CARTOAGENT_AGENT` is set, `prompt.agent`. `--prompt-file -` reads the prompt from standard
input. A missing or empty file is refused (exit code 4). `prompt.summary` is left for the agent to write.

A later prompt of the same analysis is a new file in `prompts/`, added by hand to `prompt.file`, which then is
a list in the order the prompts were given.

## The `steps:` key of `claims.yaml`

One entry per notebook, in the order of a run. The Front page lists them under "How the analysis was done", with
the Report notebook first, and the first cell of the Report notebook lists them as links to the notebooks.

| Part | What it is |
|---|---|
| `notebook` | the notebook's path in the Runbook folder, e.g. `common/04-scores/notebooks/04-scores.ipynb` |
| `result` | optional: one line that says what the step found; it may use `{{num:ID}}` and `{{item:ID}}` like a claim |

What a step does is the notebook's own title, its first heading. The first cell of the Report notebook lies
between two marker comments; cartoagent rewrites only that cell and leaves the rest of the notebook as it is.

## What `runbook check` asks for the pages

`cartoagent runbook check` reads the files the pages are written from and runs nothing.

| What must hold | Where to put it right |
|---|---|
| the prompt is there and not empty | `prompt.file`, or a Markdown file in `prompts/` |
| `summary:` is not empty | `runbook.yaml` |
| `prompt.summary` has at least two bullets | `runbook.yaml` |
| every claim whose status is not `open` names a figure or a number under `evidence:` | `summary/claims.yaml` |
| every claim is shown by a cell of the Report notebook, `nb.claim("ID")` | `summary/notebooks/summary.ipynb` |
| every notebook of a common group has an entry under `steps:` with a `result:` line | `summary/claims.yaml` |
| every entry under `steps:` names a notebook that is there, and its result cites only numbers, figures and claims the Report has | `summary/claims.yaml` |
| there is no `guide.html`, no HTML file beside a notebook, and no link from a notebook to an `.html` page | `runbook index` deletes the pages cartoagent wrote; move any other file, and correct the note |

Each row is a warning in a private Runbook. It is an error under `runbook check --public`, in a Public Runbook
and at Promotion, which applies the same rules. The rows about `claims.yaml` apply once that file is there.

`runbook check` also reads what a hand-over tends to leave behind:

| Finding | Kind | Message, and what to do |
|---|---|---|
| a notebook run in another Runbook | error | "this notebook was run in another Runbook (OTHER), so its outputs were not made here. Run: cartoagent notebook run --out-of-date --all --runbook NAME" |
| claims checked in another Runbook | error | "the claims were checked in another Runbook (OTHER), so nobody has read them against the results of this one: c1, c2. Delete summary/claims.checked.json, then run: cartoagent report export --runbook NAME (it writes a Draft that lists every claim to read again here)". `report recheck` writes the Runbook's name into each entry of `claims.checked.json` (`runbook`); an entry without it raises nothing |
| a `.ipynb_checkpoints` folder | warning | "left by JupyterLab; delete the folder (it holds old copies of notebooks that nothing reads)" |
| the starter note of `notebook new` left in a notebook | warning | 'cell 0: the note still holds the text that `cartoagent notebook new` puts there ("Say here what this notebook is for. ..."). Replace it with one or two sentences that say what this notebook does' |
| `transcripts/` is empty | note (fails nothing; not for a Public Runbook) | "no Transcript was saved; to keep the record of this session, in Claude Code run: cartoagent runbook transcript NAME  In another coding agent, export the conversation to a local file with that agent's own command, then run: cartoagent runbook transcript NAME --session FILE" |
| a Record that holds a path of this machine, written by a Judgement command (`annotate ...`, `names ...`, `roi review`) | warning | "... This one was written by `cartoagent annotate apply`, a command that is typed in a terminal and not run by a notebook. Type the same command again in the Workspace folder (the folder that holds personal/ and groups/); it then stores paths relative to the Runbook. No notebook has to be run again for this" |
| any other Record that holds a path of this machine | warning | "... Make the file again by running its notebook (cartoagent notebook run), with the Dataset given by its Alias" |

The warning "the Report has no number with this id" also counts the ids that the Report notebook builds in code
(`nb.number(f"n_{i}")`): they are read from `summary/cache/summary.collected.json` when that file was made
from the Report notebook's code as it is now.

Two more rules are warnings everywhere. Once `prompt.file` is set, a Markdown file in `prompts/` that it does
not list is named, because the Prompt page does not show it. And a number written in digits in `summary:` of
`runbook.yaml`, or in a `result:` line under `steps:`, must appear somewhere on the newest Report page (the
Draft report when one waits, else the Report): a reader cannot check a number the Report does not show. Cite
the number as `{{num:ID}}`, or take it out of the sentence. The check compares the digits as written, so it
can warn about a number that the Report writes in another way.

## Display items

An item of the notebook layout is described in
[Display items: the file format](display-items-format.md#items-of-the-notebook-layout-version-2).

## The Report

A Runbook whose `summary/` holds `claims.yaml` has a Report. How to work with it:
[Working with notebooks](../guides/notebooks.md#the-report).

### Files

| File | Written by | Tracked | Holds |
|---|---|---|---|
| `summary/notebooks/summary.ipynb`, `summary.run.json` | the agent or you; a run | yes | the Report notebook: where each number, figure, flow and table comes from |
| `summary/claims.yaml` | the agent, by editing it | yes | the words: `title`, `subtitle`, `round`, `date`, `lead`, `context`, `claims`, `sections`, `questions`, `figures`, `steps`. No path and no typed number. A Judgement file |
| `summary/claims.checked.json` | `report recheck` only | yes | the record of re-checks |
| `summary/cache/summary.collected.json` | the cells of the Report notebook | no | what the last run of the notebook found |
| `summary/cache/report.pending.json` | `report export`, `report check` | no | the findings of the last export |
| `summary/results/report.html` | `report export`, nothing pending | yes | the Report |
| `summary/results/report.report.provenance.json` | the same export | yes | the record of the Report |
| `summary/results/report/history/round-NNN.json`, `round-NNN.spec.yaml` | the same export | yes | the snapshot of a round (the second file is a copy of `claims.yaml`); what "changed since the previous round" is worked out from |
| `summary/results/report.draft.html` | `report export`, something pending | yes | the Draft report. Removed by the next export with nothing pending |
| `summary/results/report.draft.report.provenance.json` | the same export | yes | the record of the Draft. Removed with the Draft |

- A Draft export leaves the record of the Report as it is, so that record always describes the Report on disk.
  It puts one line at the top of the kept `report.html` saying that newer results exist. It writes no snapshot.
- To keep the pages out of version control, add `summary/results/report*.html` to `untracked:` in
  `runbook.yaml`.
- The docs site copies `summary/results/report.html`. It does not copy a Draft, `claims.yaml` or
  `claims.checked.json`.
- The status does not list the files of an export as results no notebook makes.

### The cells of the Report notebook

More calls of the helper. Each runs inside the notebook session, reads only files of the needs list, writes
no file in `results/`, and has an entry in the run file with the hashes of what it read. A cell that holds
only these calls is a `step` cell.

| Call | What it defines |
|---|---|
| `nb.number(id, table, row=None, col=None, format=None, unit=None, label=None, note=None)` | one number: one cell of one `.tsv`. `row` is `{column: value, ...}` or a row number from 0; exactly one row must match. Cited in the words as `{{num:<id>}}`. The cell fails when the table, the column or the row is missing |
| `nb.figure(id, path=None, item=None, copy=None)` | one figure: a display item (`item="<name>"`) or an image of a common group (`path`). Cited as `{{item:<id>}}`. Its title, caption and group are under `figures:` in `claims.yaml`; the caption defaults to the image's `.caption.md`. An optional `short:` there is how a sentence names the figure: `{{item:<id>}}` is then shown as those words, on the Front page and in the Report, and as the whole title without it. `copy` is still accepted and no longer needed |
| `nb.sankey(id, path, image=None, copy=None)` | one flow diagram: `path` is its JSON, drawn in the page; `image` its static image, shown in the notebook. `copy` is still accepted and no longer needed |
| `nb.data_table(id, path, columns=None, max_rows=None)` | one table the Report shows in full |
| `nb.judgement(path, claims=None)` | shows a Judgement file read-only and notes it as something the named claims rest on (`None`: every claim) |
| `nb.claim(id)` | shows one claim of `claims.yaml` with its numbers filled in. Fails when the claim cites a number or figure no cell above defined |
| `nb.lead()` | shows the lead text, context, sections and questions. Fails when the text cites something not defined, when `claims.yaml` has words for a figure no cell defined, or when `nb.judgement` named a claim that is not there. The last cell |

The checks of the page run in these calls and are shown as warnings: "draft names" missing from the caption of
a figure drawn with draft names, an item that is not verified, the print check of a figure the figures manifest
lists (`nb.figure`, `nb.sankey`), and a percentage typed into the words (`nb.claim`, `nb.lead`).

An image that is not a display item is not a warning in its cell. The cell says in one sentence: "It is not a
Display item, so a new image is not compared with the old one." What `report export` and the Report say
depends on the Runbook:

| The Runbook has | `report export` and `report check` | The Report, beside such a figure |
|---|---|---|
| at least one display item | count each such figure among the check warnings | "Rebuilt by its notebook; not pixel-checked." |
| no display item | give no warning for it | nothing |

Text cells of the Report notebook are notes for its reader and are not carried into the Report.

### `report export`

`cartoagent report export [--runbook NAME] [--out HTML] [--strict] [--no-cdn] [--max-px N] [--max-image-mb X]
[--warn-mb X]`

1. Runs the Report notebook in a fresh session, and only that notebook. A number whose table, column or row is
   missing is shown as `MISSING` and the other cells still run. Any other failure writes no page.
2. Runs the checks of the page on what the cells found and on `claims.yaml`.
3. Reads the notebook status and works out the findings: what changed since each claim was last checked.
4. Nothing pending: writes the Report, the snapshot and the record, and removes a Draft. Something pending:
   writes the Draft report and its record.
5. Prints, in this order: one line saying that the Report notebook ran (its progress lines are printed only
   under `-v` and `--json`, and the last of them when the run stops); the check warnings, counted and worded as
   the Report page does at its top (`21 check warnings of 2 kinds`), with at most three examples of each kind,
   a figure by its title; the notes (what the page shows under "1 note" or "2 notes"), each whole; the path of the full
   list, `summary/cache/report.warnings.txt`; under `What changed since each Claim was last read:` one sentence
   for each finding below the number and title of its Claim, with titles in place of ids (the ids, kinds and
   hashes are in `pending` of `--json` and in the pending file); an empty line; then, as the last lines,
   `Report written: <path>` with its round and what it shows (`6 Claims, 17 figures, 11 tables`), or `DRAFT report written: <path> (the last Report is kept at
   <path>)` with the number of Claims marked and what to do next. For a Draft that is: ask the agent to read
   the marked Claims again and export the Report, or record your own reading with `report recheck --by user`,
   which is stored and shown and does not turn the Draft into the Report. Each command is printed with the
   `--runbook` that reaches the folder the export worked on (the name, or the path that was given when the
   name alone would lead to another folder), so that it can be run as printed.

The images of the page are encoded once and kept in `summary/cache/embedded/`, named by the hash of the image
file; an export after which no image changed encodes nothing, and an entry no figure uses is removed. The
folder can be deleted at any time: the next export writes it again.

Exit code 0 for both pages; `--strict` exits 4 for a Draft, which is still written, and the error message
starts with the `DRAFT report:` line. Under `--json` the result
holds `runbook`, `html`, `draft`, `is_draft`, `pending` (`claims`: findings for each claim id and for `lead`;
`report`: findings that belong to no claim), `pending_file`, `round`, `previous_round`, `warnings`, `errors`,
`record`, `history_files`, `copies`, `n_claims`, `n_marked`, `n_items`, `n_images`, `size_mb`, `next` (the
commands for the agent), `next_steps` (the lines printed for a person) and `warnings_file`. Under `--json`
every warning is logged on its own line.

`cartoagent report check --runbook NAME`, with no spec path, does steps 1 to 3 and 5 and writes no page. It
does run the Report notebook, so it rewrites that notebook's run file and stored outputs.

`report build` stops (exit 4, nothing written) whenever its page would land in the `summary/` folder of a
Runbook that has `summary/claims.yaml`, with or without a spec path: "nothing was written: the Report of this
Runbook is written only by `cartoagent report export --runbook NAME`, which runs its notebooks and checks
every number against them. Run that command; if it stops, tell the user what it says." In a Runbook that has
notebooks and neither `summary/claims.yaml` nor `summary/report.yaml`, `report init` and `report build` stop
the same way: "nothing was written: this Runbook has notebooks, so its Report is written from them by
`cartoagent report export --runbook NAME`, which runs them and checks every number against them. A page of
`cartoagent report build` would check no notebook. Start the Report with `cartoagent notebook new --report
--runbook NAME`, then run `cartoagent report export --runbook NAME`."

`runbook check` gives an error for a `summary/results/report.html` that the export did not write: "this page
was not written by `cartoagent report export` (its Record says: cartoagent report build), so no notebook was
run or checked for it. Run: cartoagent report export --runbook NAME", or, for a page without a Record, "this
page has no Record, so nothing shows that cartoagent report export wrote it. Run: cartoagent report export
--runbook NAME".

Before it runs the Report notebook, `report export` (and `report check`) looks at every other notebook of the
Runbook, required or not. When one was never run, or does not hold the outputs of its run, no page is written,
neither a Report nor a Draft (exit 4): "no page was written: 1 notebook was never run, so the Report would
rest on results no notebook made: ... Run: cartoagent notebook run --out-of-date --all --runbook NAME, then
cartoagent report export --runbook NAME". `report check` says "nothing was checked: ..." and ends with
`cartoagent report check --runbook NAME`.

For a figure that a script drew, the export prints one line, "Warning: FILE was drawn by the script ..., not
by a cartoagent command". `runbook check` warns once per script: the same line for a script with one figure,
and for several "2 figures were drawn by the script common/04-scores/scripts/score.py, not by a cartoagent
command: glomeruli.scores.png, infiltrate.scores.png. If one of them is a dot plot, crosstab, Sankey,
composition bar chart or map, draw it with the command instead: cartoagent agents figures lists them."

### Findings

A finding is `{kind, what, was, now, message}`. What a claim cites: every `{{num:}}` and `{{item:}}` in its
statement, interpretation, caveats, `next` and evidence notes, and its `evidence` entries. The lead text,
sections and questions are checked the same way under the id `lead`.

| Kind | Found when | A re-check clears it |
|---|---|---|
| `never-checked` | no re-check by the agent is stored for the claim (a new claim, a renamed id, the first export) | yes |
| `number-changed` | the number as displayed is not the text stored at the last check. A change past the digits displayed is not a finding | yes |
| `number-source-changed` | the same text, read from another table, row or column | yes |
| `quotes-changed` | the claim cites a number or figure it did not cite at the last check, or no longer cites one | yes |
| `number-gone` | the table, column or row is missing, several rows match, or the words cite a number no cell defines | no: reword the claim or bring the number back |
| `figure-data-changed` | the data hash of a figure, flow or full table is not the one stored at the last check | yes |
| `judgement-changed` | the content of a Judgement file the claim rests on is not the content stored at the last check, or the claim started or stopped resting on the file | yes |
| `judgement-older` | the status says the Judgement file is older than what it was based on, and a changed basis file does not have the hash stored at the last check. It needs the Record of the command that made the Judgement file: for a file with no such Record the export prints one warning and puts the same line in the notes of the page | yes; a later change of the basis brings it back |
| `status-by-hand` | the status in `claims.yaml` is not the one stored at the last check | yes |
| `claim-removed` | a claim with stored re-checks is no longer in `claims.yaml` | `report recheck --removed ID --note "..."` |
| `not-clean` | a required notebook is out of date, fails or is `undeclared`; a display item is not `verified` or its newest rebuild differs; a result a claim reads was changed by hand | no: run or fix it |

- **The data hash** of a figure covers every file it was made from with its sha256, the Dataset entries, and
  the options of every step behind it except the drawing options: `colors`, `cmap`, `background_color`,
  `scale_bar_color`, `opacity`, `dpi`, `cell_mm`, `panel_mm`, `print_width_mm`, `facet_height`, `font_size`,
  `text_pt`, `legend`, `legend_ncol`, `legend_title`, `legend_merge`, `title`, `titles`, `xlabel`, `ylabel`,
  `letters`, `first_letter`, `scale_bar`, `scalebar`, `no_scalebar_label`, `svg`, `format`. Every other option
  counts as data. The pixels of an image are never compared.
- For a figure made by a saved script (`nb.script`) the hash also covers the script and its command line
  without `--out`, so any edit of the script counts as a change of the data.
- A file that code of your own in a cell made has no record. In place of a data hash it gets the hash of that
  notebook's code and of every file the notebook needs, so it counts as changed whenever either changed. A hand
  edit of such a file is not found. The page marks it "made by code that is not a cartoagent command".
- A claim rests on a Judgement file when a cell `nb.judgement(path, claims=[...])` names it, when one of its
  numbers or figures is read from the file, or when a notebook behind its numbers and figures needs the file.
- A finding about a notebook marks the claims whose numbers and figures that notebook makes, directly or
  through other notebooks. One that reaches no claim is listed for the whole Report.
- Not findings, shown as plain notes on the page: a new version of the tools, code of your own in a notebook, a
  Judgement whose basis is not found, a result kept though it cannot be made again. An exploration notebook
  that is out of date is not a finding either (one that holds no outputs of a run stops the export, as said
  above).
- A changed number or figure is found only after the notebooks ran again; before that the changed input shows
  as `not-clean`. File times are never used.

### `report recheck`

`cartoagent report recheck [--runbook NAME] --claim ID --note TEXT [--claim ID --note TEXT ...] [--notes
FILE.yaml] [--all] [--removed ID] [--by {agent,user}]`

- Runs no notebook and never changes `claims.yaml`.
- Stores, for each named claim, one more entry in `claims.checked.json`: `date`, `by`, `note`, `status`,
  `wording_sha256`, `numbers` (each with `display`, `value`, `tsv`, `row`, `col`), `figures` (each with `path`,
  `data_sha256`, `image_sha256`), `judgements` (each with `path`, `sha256`, `record`, and `basis`: each basis
  file with its sha256), `cleared` (the findings this takes away), `pending_key` and `tool`. Older entries are
  kept. `removed` lists the claims taken out on purpose.
- Clears only what the last export (or `report check`) listed. When `claims.yaml`, a number, a figure or a
  notebook changed since, nothing is stored and the command exits 4 asking for another export.
- Cannot clear `not-clean` or `number-gone`.
- `--claim lead` is the lead text with the sections and questions. `--notes` takes a YAML mapping of claim id
  to note. `--all` takes every claim with something pending, with one `--note`.
- `--by user`: the entry is stored and shown in the Report as checked by the user. Findings are still worked
  out against the newest entry by the agent, so the Draft mark stays until the agent has re-checked.
- The command cannot know who typed it, and nothing checks that a note is true.

### `report convert`

`cartoagent report convert [SPEC] [--runbook NAME] [--figure COPY=IMAGE]` reads `summary/report.yaml` and writes
`summary/claims.yaml` and the Report notebook. `report.yaml` is left as it is; its `numbers`, `items`,
`commands`, `provenance` and `base` keys have no counterpart in `claims.yaml`, because the cells and the
records hold that. Nothing is written when a part cannot be converted. When the notebook that is there holds
cells that are not carried over, `summary/` is first copied to a new folder under `backups/`. `--figure` names
the image a small copy in `summary/` was made from when the command cannot find it. With the global
`--dry-run` nothing is written and the result holds the text of both files.

### The `report.yaml` route

`report init`, `report check SPEC` and `report build SPEC` are the route for a page with no Runbook, for a
Runbook of the earlier layout, and for a Runbook that already had a `summary/report.yaml` (and no
`claims.yaml`) before it got notebooks. There the page is `summary/report.html`, and there is no Draft and no
re-check. A new `report.yaml` is never started in a Runbook that has notebooks: `report init` and `report
build` stop there, as said under `report export` above. Both may still write to an `--out` outside the Runbook's
`summary/`; such a page is not the Report.

## Not built yet

- A record for code of your own in a cell (`free`). Until then such a cell is listed by the status, an image
  it draws cannot be a display item, and the Report watches a file it made only by the coarse rule above.
- Maps coloured by label, and molecules, on the [interactive map](../guides/interactive-map.md).
