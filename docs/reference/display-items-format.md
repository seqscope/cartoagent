# Display items: the file format

A **display item** is an image the author of an analysis designates (a figure, or a panel of one) that a person
must be able to rebuild without an AI agent, with the tool installed. Images that are not designated are untouched.
This page defines the folder of one item, the fields of its `item.json` and its `rebuild.sh`.

There are two versions of the format, told apart by `format_version` in `item.json`:

- **Version 2**, for a Runbook made of notebooks: the item is a notebook that draws the image. It is described
  first, in [Items of the notebook layout](#items-of-the-notebook-layout-version-2). `cartoagent figures add`
  writes this version in every Runbook that has a `common/` folder, which every new Runbook has.
- **Version 1**, for a Runbook of the earlier layout (`run.sh` and one top-level `results/`): the item folder
  holds a copy of what the image needs, a note and a script. Everything from
  [The list and the folder](#the-list-and-the-folder) on describes it. Such items keep working unchanged.

## Items of the notebook layout (version 2)

```text
items/<NN>-<name>/
  item.json                          the record of the item; written by cartoagent
  rebuild.sh                         one line that runs the notebook
  notebooks/<NN>-<name>.ipynb        the notebook that draws the image (exactly one)
  notebooks/<NN>-<name>.run.json     what its last runs read and wrote
  scripts/                           the item's own saved scripts
  results/                           the kept files: the image, its PDF or SVG, caption, table, and the record
                                     of the step that wrote the image
  cache                              link to <runbook>/cache/items/<NN>-<name>/: working files; cache/rebuilt/ holds the newest rebuild; never tracked
```

The folder holds no copy of the data. The notebook reads the Dataset and the files its needs list names (results
of common groups, Names tables), so an item is rebuilt inside its Runbook. The notebook file, its first code cell
and the run file are described in the [Notebooks reference](notebooks.md).

The manifest's `items:` list names each item with `name`, `image` (the kept image, relative to the Runbook, for
example `items/01-glom-panel/results/glom.panel.png`) and optionally `figure`.

### `item.json` (version 2)

Written by cartoagent. Only `title` and `figure` are meant to be edited by hand; everything else changes
through the commands.

| Field | Content |
|---|---|
| `format`, `format_version` | `"cartoagent display item"`, `2` |
| `name`, `title`, `figure`, `added` | the folder name; a title or null; the manifest figure id or null; when it was added |
| `notebook` | `notebooks/<NN>-<name>.ipynb` |
| `image` | the kept image: `{file, sha256, pixel_sha256, size_px}` |
| `files` | the other kept files: `[{path, sha256}]` |
| `status` | `unchecked`, `verified`, `differs`, `failed`, or `kept-changed` (the image in `results/` is not the one `image` records: it was replaced without `figures accept`) |
| `made_from` | what the kept image was made from: `{code_sha256, reads, needs, datasets}`, the hash of the notebook's code cells and of every file and Dataset it read |
| `record` | the record of the step that wrote the kept image |
| `checks` | the last ten checks: `{date, result, pixels_differ, pixels_total, common ("on disk" or "re-run"), code, tools, python, side_by_side}` |
| `accepted` | one entry each time a rebuilt image was taken as the kept image: `{date, by, pixel_sha256, code, tools, python}` |

### The commands on a version 2 item

| Command | What it does |
|---|---|
| `figures add --item NAME` | runs the notebook of `items/NAME/` in a fresh session. When the run gives the image already in `results/` with no pixel different, the item is kept as `verified`. With no image there yet it is written as `unchecked` and the command exits 3 |
| `figures add IMAGE` | for an image made while exploring: follows the records from the image back to the data, writes the item folder with a notebook that holds one cell for each recorded command (only the paths changed), runs it, and keeps the folder only when no pixel differs. Exit 4, listing what is missing, when a step has no record or needs a file that no notebook makes |
| `figures verify [NAME ...]` | runs the notebook in a fresh session; the new files go to `cache/rebuilt/` and the image is compared with the kept one, pixel by pixel (RGBA). `results/` is never changed. A difference image (kept, rebuilt, differing pixels in magenta) goes to `review/<name>.differences.png` in the Runbook. Exit 4 when an item is not verified, 3 when a step needs a decision. When something the item needs is out of date, nothing runs and the message names the notebooks to run; `--from-source` runs them first. A check that finds what the newest stored check found (verified again, same versions of the tools) is not written: `item.json` stays as it is, and the printed line gives the date of the stored check |
| `figures accept NAME` | copies the files of `cache/rebuilt/` over `results/` and records them as the kept image. Refused unless the rebuild came from a run of the whole notebook as it is now, with the inputs as they are now |
| `figures items` | one row per item with its state, the date of the last check and, in the last column, why it is out of date (its notebook was edited, a file it needs changed, it was last run cell by cell). An item can be `verified` and out of date at once |
| `figures review [--items NAME,...] [--reference IMG ...] [--open]` | writes one local page, `review/index.html` in the Runbook folder (images copied to `review/images/`), with every item's newest rebuild, kept image, difference image, print size, caption, state and accept line. It runs nothing and changes nothing in `results/` or `item.json`; the page is a working page, never tracked or promoted |
| `figures collect --out DIR [--flat]` | copies every item's `results/` into `DIR/<item>/` and writes `DIR/items.tsv` |
| `figures rename OLD NEW`, `figures remove NAME` | rename the folder and its files; delete the folder, with its notebook and kept image |
| `figures refresh [NAME ...]` | writes `rebuild.sh` again |

`--recompute`, `--keep` and `--max-data-mb` belong to version 1 and answer with one line on a version 2 item.

`rebuild.sh` of a version 2 item is one line: it changes to its own folder and runs `cartoagent notebook run
notebooks/<NN>-<name>.ipynb`. It needs cartoagent with the notebook extra first on PATH.

## Version 1: items of the earlier layout

The rest of this page describes version 1. cartoagent and miniagent both write it, each with its own code:
`cartoagent figures add|remove|rename|verify|refresh|items` and
`ma figures add|remove|rename|verify|refresh|items|status`. Where the tools differ, the text says "cartoagent:"
and "miniagent:"; the full list is in
[What differs between the two tools](#what-differs-between-the-two-tools).

## The list and the folder

The list of display items is the key `items:` of a `figures.yaml` in the analysis folder (cartoagent: the Runbook's
figures manifest; miniagent: `use-cases/<area>/<name>/figures.yaml`). One entry per item: `name`, `image` (where it
was made) and, optionally, `figure` (cartoagent: the manifest figure id, whose current number is shown beside the
name; miniagent: the figure number itself, e.g. `"1e"`, edited freely). The commands keep the list; the rest of the
file, comments included, is kept. miniagent: an optional `records:` list names more folders whose records `add`
searches.

Each item has one tracked folder `<analysis>/items/<name>/`:

| Path | What |
|---|---|
| `<name>.png` (+ `.pdf`, `.svg` when made) | the image as made: the reference that `verify` compares with |
| `item.json` | the complete, authoritative record (below) |
| `<name>.reproduce.md` | the note for people, generated from `item.json` |
| `rebuild.sh` | the same commands as a bash script, generated from `item.json` |
| `<name>.caption.md`, `<name>.message.md` | the legend and the main-text paragraph, copied when they exist |
| `inputs/data/` | the saved data piece(s), when they are small enough (the 20 MB rule) |
| `inputs/rois/`, `inputs/names/`, `inputs/tables/`, `inputs/images/`, `inputs/choices/` | ROI outlines, names tables, colour / group / other hand-made tables, images the author supplied, kept choices |
| `inputs/datasets.yaml` | miniagent only: the dataset spec entries the commands use, copied from the use case's spec; its names tables point to `inputs/names/` |
| `scripts/` | the item's own Python scripts |
| `<name>.differences.png` | only after a `verify` that differs: original, rebuilt and difference side by side |
| `rebuilt/` | what `rebuild.sh` writes; never tracked (`.gitignore`) |

Every path inside `item.json`, the note and `rebuild.sh` is relative to the item folder, except `source` and
`record` paths (cartoagent: relative to the Runbook; miniagent: relative to the repository root, because its images
are made in `results/`, outside the use case). Name: letters, digits, `.`, `-`, `_`; by default the image name
without its extension, dots made dashes (`glom_05.panel.png` -> `glom_05-panel`).

Git sizes: `add` warns about a file of the item over 10 MB and refuses an item that would hold a file over 100 MB
(git refuses those). miniagent's `figures items` and `figures status` and cartoagent's `runbook check` repeat the
warning.

## The 20 MB rule

The data piece each map read (the molecules of its box) is saved in `inputs/data/` when all pieces of the item
together are at most 20 MB (`--max-data-mb`). Over the limit, nothing is saved and the rebuild reads the original
data; `item.json` records where the data is (`data_sources`). A piece is one of:

- `export` (cartoagent) / `indexed` (miniagent): a punkst export or indexed TSV, `<x>.tsv` + `<x>.index` (the genes
  PMTiles export of the box from the cache; miniagent also a cut of `<sample>.tiled.tsv` or of an extra layer's
  indexed TSV);
- `binary` (miniagent): a cut of a punkst pixel decode, `<x>.bin` + `<x>.index` (`punkst tile-op
  --extract-region` over the map's box plus a margin);
- `table`: a molecule table (`x y gene count cell_id <layer>_K1 <layer>_P1 ...`, every value at full precision,
  rows in the order the map read them; miniagent writes the column types on a first `##dtypes` line);
- `file` (miniagent): a file made by a **data step** (`ma extract`, `ma pseudobulk`, or a script recorded with
  `role="data"`) that a later step reads. A normal rebuild copies it into `rebuilt/` instead of running the data
  step; steps that only feed data steps run only with `--from-source` (`source_only`).

A map that was itself drawn from a saved table (`draw ... --molecules FILE`) keeps FILE (and its `.index`) in
`inputs/data/` whatever its size, since it has no other source.

## Replay, `--from-source` and `--recompute`

- **Replay (default).** `rebuild.sh` replays every saved choice: the ROI outlines, the box and the µm per pixel
  (`--scale` is written into the command when it was chosen automatically), the colours, the factor list and the
  names. Maps draw from the saved data piece (`draw ... --molecules inputs/data/<piece>`; miniagent's `draw
  factors` takes one `--molecules LAYER:inputs/data/<piece>` per layer).
- **`--from-source`** (`bash rebuild.sh --from-source`, `figures verify --from-source`) runs the same commands
  without `--molecules` (and runs the data steps), so the maps read the original data; this also checks that the
  source has not changed.
- **`--recompute`** (`figures verify --recompute`) also reruns the steps that made the choices into
  `rebuilt/recompute/` and reports whether each output comes out the same (ROI outlines by geometry, other files by
  checksum). The rebuild still uses the saved choices. Choice commands: cartoagent `roi ...`, `sections`,
  `domains`, `tissue-domains`, `colors match`, `groups draft`; miniagent `roi make`, `roi detect`, `colors match`,
  `groups draft`; in both, scripts recorded with `role="choice"`. Annotation (and, in cartoagent, Names tables) is
  kept as made and never rerun. When the designated image is itself made by a choice command (e.g. the map
  `domains` writes), that step is a build step: the rebuild runs it again.

## Steps come from records

Every command writes `<out>[.<kind>].provenance.json`. `figures add IMAGE` follows these records back from the
image: the record that lists the image as an output, then the records of every file that one read, and so on to the
data. When several records list the same file, the newest one is taken. `add` refuses, listing every problem, when:

- a file under `results/`, or an image (cartoagent: anywhere outside `external/`; miniagent: outside the use-case
  folder), has no record that lists it as an output: an image the author supplied belongs in that folder and is
  then a hand-made input;
- a step was made by `python -c` or standard input, or its script changed after it ran;
- an input's checksum differs from what its reader recorded (miniagent: also a names table read through the
  dataset spec);
- a file was made again after a step that reads it ran (its newest record is newer than the reader's): the image
  holds the older file, so the reader must be run again;
- miniagent: a script is passed a folder under `results/` (pass the files).

Hand-made files outside `results/` (ROIs drawn in CartoScope, names tables, colour and group tables) are copied into
`inputs/` as they are. Files of the dataset itself and of the tool's cache are data, never copied (the data piece
stands for them); miniagent: so are the files of its data folder `tmp/`.

### Record keys (record version 2)

Version 2 adds keys to the version 1 record (`cartoagent_version` / `miniagent_version`, `git_commit`, `argv`,
`cwd`, `time`, `inputs`, `outputs`, `params`, `external_commands`, `notes`; cartoagent also `names`,
`genes_all_kept`); nothing was removed or renamed.

| Key | Content |
|---|---|
| `record_version` | `2` |
| `code` | `{commit (full), short, uncommitted_edits (true/false), changed_files [...]}` of the tool's checkout |
| `tool_versions` | `{punkst, spatula, pmpoint, pmtiles}`: version, or null when unknown |
| `python` | `{python, matplotlib, Pillow, numpy, pandas, scipy}` versions |
| `output_checksums` | `[{path, sha256, size}]` of the outputs |
| `inputs.*.sha256`, `inputs.*.size` | added to every input entry that names a local `file` (ROI outlines, tables; sha256 null above 64 MB) |
| `inputs.dataset` | cartoagent: the Dataset record (Catalog, Run directory, Sample, Route, fingerprint of local files) |
| `datasets` | miniagent: one per dataset opened: `{alias, given (the -d value), spec, local, local_in_spec, local_target, catalog, mode, sample, model, cell_model, extra_layers, factor_names {model: {file, sha256}}}` |
| `script` | custom scripts only: `{path, sha256, role}` (`role`: `build`, `choice`; miniagent also `data`) |

`draw` also records, per image in `notes.images[]`, the route, the file it read (`input`, plus `index`) and the
frame (box in µm, µm per pixel, size, orientation).

### Custom scripts

A step no command does must be a saved script that writes the same kind of record at its end (cartoagent: `from
cartoagent import record`; miniagent: `from miniagent import record`):

```python
record.write("results/figs/fig2a",                       # writes results/figs/fig2a.provenance.json
             inputs=["results/maps/a.png", "names/kid.t12-f48.tsv"],
             outputs=["results/figs/fig2a.png"],
             params={"dpi": 300},
             script=__file__)                            # role="choice" for a script that picks ROIs etc.
```

`argv` is `["python", <script>, <its arguments>...]`. The item copies the script into `scripts/` and rewrites the
arguments that are files to their item paths, also in the forms `--opt=PATH` and `A:PATH:B` (miniagent also
`NAME=PATH`). An output prefix the script completes (`--out PREFIX` writing `PREFIX.png`) is rewritten too. The
script's own options are kept as they are (cartoagent rewrites a script's `-d`/`--dataset` only when its record
says it opened a Dataset). So a script must take its input and output paths as arguments; paths written inside a
script are not rewritten. miniagent: a script can record boxes it chooses in `notes.boxes` (`{image, layer,
bounds_um, um_per_px, size_px, roi, orient}`), and opens a file of `tmp/` with `record.data_path(arg)`. Only the
script that ran is copied, so a script must not import another script of the analysis.

## `item.json`

| Field | Content |
|---|---|
| `format`, `format_version` | `"cartoagent display item"` or `"miniagent display item"`; `1` (a whole number) |
| `name`, `title`, `figure` | the item name; what the image shows (the first sentence of the caption's text, not its heading; or null); the `figure` of the list (or null) |
| `added` | when `add` made it (ISO time) |
| `image` | `{file: "<name>.png", rebuilt: "rebuilt/<file the last step writes>"}`; `rebuilt` keeps its name when the item is renamed |
| `source` | `{image, record}` and `runbook` (cartoagent: the Runbook's name) or `use_case` (miniagent: its folder) |
| `notes_files` | `{caption: "<name>.caption.md", message: "<name>.message.md"}` when copied |
| `data_sources` | one per dataset (below) |
| `data` | `{limit_mb, total_mb, saved (true/false), pieces: [{path, kind, from, sha256, size, index}]}` |
| `boxes` | one per map: `{step, image, layer, roi, bounds_um [xmin, ymin, xmax, ymax], um_per_px, size_px, orient}`; an overview's locator box has `layer: "overview box"`; miniagent: boxes a script recorded have `from_script: true` |
| `rois` | `{name, file (inputs/rois/...), hash (geometry), sha256, made_by (step id or null)}`; miniagent also `bounds_um` |
| `steps` | in build order (below) |
| `inputs` | every copied file: `{path, kind (roi, names, table, image, choice, script, data; miniagent also spec), source, sha256, size, index}` |
| `outputs` | the image files: `{path, sha256, size, source, pixel_sha256, size_px}` (`pixel_sha256`: of the decoded RGBA pixels, so a WebP copy can be recognised) |
| `versions` | `{cartoagent or miniagent: [{commit, uncommitted_edits, changed_files}], tools, python, recorded_by_all_steps}` |
| `good_to_know` | plain sentences for the note: draft names, uncommitted code, versions not recorded, data not saved, known differences from an earlier version of the image (written by hand) |
| `quick_check` | `{date, ok, problems}`: every input present with its checksum, every image and script present |
| `status` | `unchecked`, `verified` (identical), `differs` or `failed` (the rebuild stopped or could not start) |
| `checks` | the history, one per `verify`: `{date, result, from_source, recompute, code, tools, python, identical, same_size, pixels_differ, pixels_total, fraction_differ, size_original, size_rebuilt, side_by_side, message, log_tail, inputs_changed, recompute_results, choices_same}` |
| `renamed` | `[{from, date}]`, one per rename |

In `checks`, `inputs_changed` lists the item's inputs edited since `add` (the likely reason for a difference), and
`choices_same` is null when a choice step could not be rerun (e.g. a network error), which is not a difference.

A data source (`data_sources[]`):

| Field | Content |
|---|---|
| `name`, `id`, `sample` | the name it was used by (Alias or alias), the dataset id, the Sample |
| `where` | cartoagent: `online Catalog`, `local Catalog`, `local Run directory`, `local Catalog or Run directory`, `Dataset`; miniagent: `online Catalog`, `local Catalog`, `local folder` |
| `address` | the Catalog URL, or the local path (cartoagent: relative to the item folder; miniagent: relative to the repository) |
| `dated_id` | true when the id carries a date, which pins online data (online Catalogs have no checksum) |
| `public_copy`, `route` | a public Catalog of the same data; the Route read (cartoagent) or `file` (miniagent, a file read directly) |
| `checksums` | local data: `{file: {size, sha256}}` of the files the steps' records say they read (sha256 null above 64 MB) |
| `folder_fingerprint` | miniagent, a local folder whose files no record lists (e.g. only `ma extract` read it): `{files, bytes, listing_sha256}` of every file name and size under it |
| `used_by` | the ids of the steps that read it |
| `catalog`, `spec`, `alias`, `model`, `layers` | miniagent: the online Catalog, the spec file and alias, the model and the layers drawn |

A step:

| Field | Content |
|---|---|
| `id` | `s1`, `s2`, ... in build order |
| `what` | one plain sentence (shown in the note; more lines are allowed) |
| `role` | `build` (rebuilt every time), `choice` (kept in `inputs/`, rerun by `--recompute`), `saved` (kept as made), miniagent also `data` (replayed from its saved files, run by `--from-source`) |
| `command` | `cartoagent <command>`, `ma <command>` or `script` |
| `record`, `ran`, `code`, `cwd` | its record file, when it ran, the code version it recorded, the folder it ran in |
| `as_run` | the command line as it ran (paths inside the analysis or repository made relative) |
| `after` | the ids of the steps it reads from |
| `replay` | build steps: the exact command `rebuild.sh` runs (from the saved data when there is a piece; miniagent data step: `cp` of its saved files, or null with `source_only`) |
| `from_source`, `source_only` | the same command reading the original data; miniagent: true when the step runs only with `--from-source` |
| `data_piece`, `data_note` | the saved piece(s) it reads; or why it reads the original data |
| `recompute`, `saved_outputs` | choice steps: the command that remakes the choice, and `[{saved, recomputed}]` pairs |
| `script` | `{path, sha256}` of its script in `scripts/` |
| `outputs` | its outputs, as item paths |
| `comment` | free text, kept in the note and `rebuild.sh` |

**Hand edits.** Edit `item.json` (a step's command, a comment, a simpler step, a known difference in
`good_to_know`), then run `figures refresh NAME` (cartoagent: `--runbook RUNBOOK`, or from inside the Runbook;
miniagent: `-u <use case>`): the note and `rebuild.sh` are regenerated from it. `verify` regenerates them too. An
`item.json` that cannot be read (not valid JSON, `format_version` not a whole number, `name` missing) is warned
about by `figures items` and cartoagent's `runbook check`, never skipped in silence.

## `rebuild.sh`

Plain bash, generated: `set -euo pipefail`, `cd` to its own folder, a check that the `python` on PATH has the tool
(when a step runs a script), then each build step's `replay` command, with `if [ "$FROM_SOURCE" = 1 ]; then
<from_source>; else <replay>; fi` for the steps that differ. Usage: `bash rebuild.sh [--from-source]`. It writes into
`rebuilt/`. It needs the tool's `.venv/bin` first on PATH: it holds the command (`cartoagent`, `ma`) and the
`python` the scripts need. miniagent: it also sets `MINIAGENT_DATASETS` to the item's `inputs/datasets.yaml`, so
that a script opening a dataset by name reads the item's own entry; the `local` data folders there are relative to
the miniagent repository (`tmp/...`); on another machine, link the data there or set `local` in
`config/datasets.local.yaml`.

## The note (`<name>.reproduce.md`)

Readable on its own (e.g. in a paper supplement), generated from `item.json`, in this order: **What it shows**;
**Checked** (not yet, with the command that checks it, or the date, the code commit and the result: identical, or
how many pixels differ, with the side-by-side image); **Where the data came from** (Catalog address or local path,
Sample, the saved piece, every box and ROI in µm); **To rebuild it, step by step** (what to set up first, then one
plain sentence and the exact command per step, paths relative to the item folder); **To use the original data
instead** (`--from-source`, the choices and how to remake them); **Good to know** (draft names, uncommitted code,
steps reading the original data, known differences); **Versions** (each code version with the steps it made).

## Verify

`figures verify [NAME...] [--from-source] [--recompute]` copies the item folder to a scratch folder, runs
`rebuild.sh` there with the installed tool, and compares the rebuilt image with `<name>.png` pixel by pixel (RGBA).
Identical: `verified`. Otherwise `differs`, with the number of differing pixels and `<name>.differences.png`
(original | rebuilt | difference, differing pixels magenta). A rebuild that stops, or an item that cannot be
rebuilt at all: `failed`; the other items are still checked. The result is added to `checks` and becomes `status`.
cartoagent: `../` paths the commands name (a local Run directory beside the Runbook) are linked into the scratch
folder, so they resolve there as they do from the item folder.

Nothing ever blocks: `figures items` (miniagent also `figures status`, the same list), cartoagent's `runbook
check`, `runbook promote`, `report check` and `report export` warn about items that are not verified. A
cartoagent Report marks each image that is a display item (verified, unchecked, differs, failed), and a display
item that is not verified makes `report export` write a Draft report. A page built from a `report.yaml` also
marks a Sankey's static image and flags an image drawn again after it became a display item.

## What differs between the two tools

- Where things live: cartoagent keeps the list in the Runbook's figures manifest and the items in the Runbook;
  miniagent keeps them in the use-case folder, with `source`/`record` paths relative to the repository root.
- Datasets: cartoagent names a Dataset by an Alias, a Catalog or a Run directory (`-d`), recorded in
  `inputs.dataset`; miniagent names it by an alias of a dataset spec, so an item carries `inputs/datasets.yaml`,
  every `ma` command starts `ma --datasets inputs/datasets.yaml`, and records carry `datasets`.
- Data pieces: cartoagent `export`, `table`; miniagent `binary`, `indexed`, `table`, `file` (data steps, `role:
  data`, `source_only`), because miniagent reads local FICTURE2 decode files directly and its figures often draw
  from a small extract made once.
- Commands kept as choices or as made: listed under `--recompute` above; data commands (miniagent): `extract`,
  `pseudobulk`.
- `figure`: cartoagent stores a manifest figure id; miniagent stores the figure number itself.
- `versions.cartoagent` or `versions.miniagent`; `format` is `"cartoagent display item"` or `"miniagent display
  item"`.
- miniagent's `figures status` is the same as `figures items` (display items only); cartoagent's `figures status`
  is the status of the whole figures manifest, display items included.
