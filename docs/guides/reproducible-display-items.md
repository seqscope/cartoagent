# Reproducible display items

A **display item** is an image you choose to keep as a result: a figure for a paper or a report, or one panel of
one. Someone in your group with cartoagent installed must be able to rebuild it **without an AI agent**, and see
whether it still comes out the same. Only the images you name become display items; every other figure an
analysis makes stays as it is.

A display item has its own folder in the Runbook, `items/<name>/`, and is listed in the Runbook's `figures.yaml`.
How the folder is filled depends on how the Runbook is laid out:

- **A Runbook made of notebooks** (it has `common/`, and each item folder has a `notebooks/` folder). The item
  is a notebook that draws the image. A check runs the notebook from top to bottom in a fresh session and
  compares the new image with the kept one, pixel by pixel. Most of this page is about this layout.
- **A Runbook of the earlier layout** (its results are in one `results/` folder at the top, made by `run.sh`).
  You name an image; cartoagent follows the records that every command writes (`<output>.provenance.json`) back
  from it to the data, copies what the image needs into the item folder, and writes a note for people and a
  script that rebuilds it. Such items work as they always did: see
  [Items of the earlier layout](#items-of-the-earlier-layout).

A Runbook may hold items of both kinds; each is checked in its own way.

The file format of both kinds, with every field, is in
[Display items: the file format](../reference/display-items-format.md). How notebooks work in general (cells,
running, the status, repair) is in [Working with notebooks](notebooks.md).

## The commands in short

All of them are subcommands of `cartoagent figures` and take `--runbook <name>` (inside the Runbook folder, for
example in an item folder, it may be left out):

| Command | What it does |
|---|---|
| `figures add --item NAME [--figure ID]` | makes the item folder `items/NAME/` (written with `cartoagent notebook new --item`) a display item: runs its notebook and keeps the item when the run gives the image in its `results/` again |
| `figures add IMAGE [--name NAME] [--figure ID]` | makes an image made while exploring a display item: traces it through the recorded steps, writes `items/<name>/` with its notebook, runs it and keeps the item when no pixel differs (earlier layout: fills `items/<name>/` and marks it *unchecked*) |
| `figures verify [NAME ...] [--from-source]` | rebuilds each item and compares it with the kept image: *verified*, *differs* or *failed* |
| `figures accept NAME` | takes the newest rebuilt image as the kept image, when you said it is the one you mean |
| `figures review [--items NAME,...] [--reference IMG ...] [--open]` | writes one local page, `review/index.html` in the Runbook folder, with every image that waits to be accepted: the new image, the kept image, the difference, the print size, the caption and the accept line |
| `figures items` | one row per item: its figure number, its state, the date of the last check, and whether it is out of date |
| `figures collect --out DIR` | copies the kept files of every notebook item into `DIR`, with a table of the items |
| `figures refresh [NAME ...]` | writes `rebuild.sh` again (earlier layout: also the note, after you edited `item.json`) |
| `figures rename OLD NEW` | renames the item, its folder and its files |
| `figures remove NAME` | deletes the item folder `items/NAME/` with its notebook and its kept image, so make a copy first with `cartoagent notebook backup items/NAME` (earlier layout: deletes only the item folder, and the image where it was made stays); `cartoagent --dry-run figures remove NAME` says what would be deleted |

## A worked example

Take a Runbook with the name `kidney-glomeruli` (a made-up name; put your own Runbook's name in its place). It
draws one glomerulus with four annotation layers side by side. The image is a display item with the name
`01-glom-panel`; a second item, `02-glom-zoom`, is a magnified view of the same glomerulus.

Two notebooks of the Runbook's `common/` folder come first: `01-regions` finds the glomeruli (`roi detect`) and
writes their outlines, and the Names tables in `names/` were written by `annotate apply`. The item's own notebook
then draws one map for each layer (`draw factors`) and lays the four maps out with their legends (`plot panel`).

There are two ways to get the item's notebook. When the image already exists because it was made while
exploring, `cartoagent figures add IMAGE --runbook kidney-glomeruli` writes the notebook from the recorded steps
behind the image, one cell for each command, and you can skip to step 3. The steps below write the notebook by
hand, which gives a tidier notebook.

### 1. Write the item's notebook

```bash
cartoagent notebook new --item glom-panel --runbook kidney-glomeruli
```

This makes `items/01-glom-panel/` (the next free two-digit number is put in front of the name) with a starter
notebook. The notebook's first code cell says what it reads and what it makes; every drawing step is a cartoagent
command:

```python
from cartoagent.nb import notebook

nb = notebook(
    needs=[
        "dataset:kidney-sc",
        "../../common/01-regions/results/glom.glom_01.geojson",
        "../../names/kidney-sc.t12-f48.tsv",
        "../../names/kidney-sc.scres1.tsv",
        "../../names/kidney-sc.xeniumranger.tsv",
    ],
    makes=["results/glom.panel.png", "results/glom.panel.pdf"],
)
```

`kidney-sc` is the Dataset's Alias in the Runbook's `runbook.yaml`. In this example it stands for
`s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml`.

The single maps are working files and go to the item's `cache/`; only the panel is written to `results/`.

### 2. Make it a display item

```bash
cartoagent figures add --item 01-glom-panel --runbook kidney-glomeruli
```

`add` runs the notebook in a fresh session. When the run gives the image that is already in `results/`, with no
pixel different, the item is kept and listed in `figures.yaml`. When there is no image in `results/` yet, the item
is written as *unchecked* and the command exits with code 3: look at the new image in `cache/rebuilt/`, and when
it is the one you mean, take it with `cartoagent figures accept 01-glom-panel`.

Until you accept it, the item's `results/` folder is empty, so there is nothing to open there. To see every
image that waits in one place, type `cartoagent figures review --runbook kidney-glomeruli` and open the page it
prints, `review/index.html` in the Runbook folder. For each item it shows the new image, the kept image
and the difference image when the two differ, the print size in mm and dpi, the caption, whether the image is
new, differs from the kept one or is the same, and the line that accepts it. `--reference published.png` puts
an image to compare with at the top. The Front page links this page while an item waits. It is a working page
of your computer: it shows the images as they were when it was written (run the command again after a notebook
ran), it is never committed, promoted or uploaded, and it runs nothing and accepts nothing.

`add` refuses (exit code 4) an item whose notebook reads the files of another item, or draws the image in code
that is not a recorded step.

### 3. What the folder holds

```text
items/01-glom-panel/
  notebooks/01-glom-panel.ipynb      the notebook that draws the image
  notebooks/01-glom-panel.run.json   what its last complete run read and wrote
  results/glom.panel.png             the kept image: what a check compares with
  results/glom.panel.pdf             its PDF
  results/glom.panel.plot.provenance.json   the record of the step that wrote the image
  item.json                          the record of the item: the kept image, what it was made from, the checks
  rebuild.sh                         one line that runs the notebook
  scripts/                           the item's own scripts (none here)
  cache                              link to <runbook>/cache/items/<NN>-<name>/: the single maps, the newest rebuild (never tracked)
```

Unlike an item of the earlier layout, the folder holds no copy of the data: the notebook reads the Dataset and
the files it lists under `needs`, so it is rebuilt inside its Runbook.

### 4. Check it

```bash
cartoagent figures verify 01-glom-panel --runbook kidney-glomeruli
cartoagent figures items --runbook kidney-glomeruli
```

```text
01-glom-panel: verified (0 of 1565768 pixels differ)
| item | figure | state | last check | image | out of date |
|---|---|---|---|---|---|
| 01-glom-panel |  | verified | 2026-11-15 | items/01-glom-panel/results/glom.panel.png | |
| 02-glom-zoom |  | verified | 2026-11-15 | items/02-glom-zoom/results/glom.zoom.png | |
```

`verify` ran the notebook with the installed cartoagent. The new image went to `cache/rebuilt/` and was found
identical to the kept image: 0 of its 1,565,768 pixels differ. The kept image in `results/` is never changed by
a check. The result, the date and the code version are added to `item.json`.

The last column of the table says when an item is out of date, for example because its notebook was edited or
a file it needs changed after the kept image was made.

When something the item needs has to be made again first (here: the glomerulus outline of `01-regions`), `verify`
runs nothing and names the notebooks to run. `--from-source` runs them first:

```bash
cartoagent figures verify 01-glom-panel --from-source --runbook kidney-glomeruli
```

For notebook items `verify` exits with code 4 when an item is not verified and with code 3 when a step needs a
decision from you.

### 5. When the image should change

When the image is meant to change (new data, approved names, another layout), edit the notebook, run `verify`,
look at the new image in `cache/rebuilt/` and the difference image in `review/`, and then take it:

```bash
cartoagent figures accept 01-glom-panel --runbook kidney-glomeruli
```

`accept` copies the files of the newest rebuild over `results/` and records them as the kept image. It is refused
unless the rebuild came from a complete run of the notebook as it is now and from the inputs as they are now.

### 6. Hand the images over

```bash
cartoagent figures collect --out ~/kidney-figures --runbook kidney-glomeruli
```

copies the kept files of every notebook item into one local folder, with a table `items.tsv` (name, figure,
state, out of date, files).

## Rebuilding an item without an agent

Anyone with cartoagent installed ([Getting started](../getting-started.md), steps 1 and 2) and its notebook
extra (`pip install 'cartoagent[notebook]'`) can rebuild an item of a Runbook they have. Put cartoagent's
`.venv/bin` first on PATH:

```bash
export PATH=/path/to/cartoagent/.venv/bin:$PATH
cd runbooks/kidney-glomeruli/items/01-glom-panel
bash rebuild.sh                  # runs the notebook; the new image goes to cache/rebuilt/
```

`cartoagent figures verify` does the same and compares the new image with the kept one. To make everything the
item needs again first, run every notebook of the Runbook:
`cartoagent notebook run --all --runbook kidney-glomeruli`.

## When a check does not say "verified"

| State | What it means | What to do |
|---|---|---|
| unchecked | added or edited, not rebuilt yet | `cartoagent figures verify NAME --runbook RUNBOOK` |
| differs | the rebuild ran but the image is not identical | open the difference image: `review/<name>.differences.png` in the Runbook, or `items/<name>/<name>.differences.png` in the earlier layout |
| failed | the rebuild stopped with an error, or the item cannot be rebuilt (its `message` says why) | read the message; in the earlier layout, the end of the log in the last entry of `checks` in `item.json` |

The difference image shows the original, the rebuilt image and, on the right, every pixel that differs in
magenta; the check also gives how many pixels differ. A difference is never accepted silently. Common causes:

- **The code changed** since the item was made. Each check records the cartoagent commit; compare it with the
  commit of the steps (the note's *Versions*).
- **The data changed.** Run `verify --from-source` (earlier layout: compare with the replay from the saved piece).
- **A step read data that cannot be saved as a piece** (cell, hexagon and raster maps, or one command drawing
  several regions). Those read the original data on every rebuild; the note says which steps do.

Fix the cause, or explain the difference in the item's caption, then check again. For a notebook item, a
difference you mean to keep is taken with `figures accept`.

## Where display items show up

These commands block nothing; you get warnings instead (only `figures verify` on a notebook item exits with
an error code when the item is not verified):

- `cartoagent figures items` and `figures status` list every item with its state and its figure's current number
  (an item folder whose `item.json` cannot be read is warned about)
  (`--figure ID` links an item to a figure of the
  [figures manifest](../reference/display-items-format.md#the-list-and-the-folder)).
- `cartoagent runbook check` warns about each item that is not verified, and `runbook promote` lists the items
  with their state.
- `cartoagent report export` and `cartoagent report check` warn about each display item that is not verified.
  In a Runbook that has at least one display item they also warn about each image of the Report that is not
  one; in a Runbook with none they do not. A display item that is not verified gives a warning at every
  export until `figures verify` passes ([Working with notebooks](notebooks.md#the-report)).
- The Report shows a small mark under each image that is a display item: *verified* with its date, *unchecked*,
  *differs* or *failed*.
- An image that is not a display item may still be shown in the Report, and a claim may rest on it. In a
  Runbook that has at least one display item, the Report says beside it "Rebuilt by its notebook; not
  pixel-checked." In a Runbook with none, the Report says nothing there. In JupyterLab the cell of the Report
  notebook that shows the image always says: "It is not a Display item, so a new image is not compared with the
  old one." That is a statement, not a fault: the notebook makes the image again on every run, and nothing
  compares the new image with the old one. Make it a display item when it must not change unnoticed.
- `cartoagent figures items --runbook <name>` lists every display item, whether the Report shows it or not, and
  `cartoagent figures verify --runbook <name>` gives the state of each.
- The first note of a new item notebook gives the lines for `figures verify` and `figures accept`: a run
  does not replace the kept
  image, `figures verify` compares the two, and `figures accept` makes the new image the kept one.
- `figures verify` rewrites `item.json`, which the Report notebook reads, so export the Report once more after
  a verify.
- In a Runbook whose page is still built from a `report.yaml`: `report check` warns in the same way (a WebP copy
  in `summary/` is recognised by its pixels; with `--strict` the warnings are errors), and an image drawn again
  after it became a display item is marked *image changed since*. For a notebook item run `figures verify`,
  then `figures accept`; in the earlier layout add the item again.

## Items of the earlier layout

A Runbook that has not been converted to notebooks keeps its items as they are, and every command above treats
them as before. The examples below show a glomerulus panel like the one above, as it was in compare-models-kidney
before that Runbook was converted, when the item had the name `glom_05-panel` and its image was
`results/figures/glom_05.panel.png`.

```bash
cartoagent figures add results/figures/glom_05.panel.png --runbook <runbook>
```

`add` follows the records from the image back to the data and lists the steps it found, each with one of three
roles:

- **build**: rerun every time the item is rebuilt (here the four maps and the panel);
- **choice**: made once and replayed from the item folder (here the glomerulus outline that `roi detect` found);
- **saved**: kept exactly as made and never rerun (Names tables and annotation).

The name comes from the image name (`glom_05.panel.png` becomes `glom_05-panel`); `--name` gives another one. A
quick check confirms that every input is there with the checksum its record gives. The item is *unchecked* until
the first `verify`.

```text
items/glom_05-panel/
  glom_05-panel.png            the image as made: the reference a check compares with
  glom_05-panel.pdf            its PDF, copied because it exists
  item.json                    the complete record: steps, inputs, data, boxes, versions, checks
  glom_05-panel.reproduce.md   the note for people, written from item.json
  rebuild.sh                   the same commands as a script
  inputs/data/                 the molecules the four maps read (9.5 MB)
  inputs/names/                the three Names tables
  inputs/rois/                 the glomerulus outline
```

The folder is tracked with the rest of the Runbook. A check writes into `rebuilt/` inside it, which is never
tracked.

The data piece is the part of the Dataset that the maps read, the molecules of the box around the glomerulus.
It is saved in the folder when all of an item's pieces together are at most 20 MB (`--max-data-mb` changes the
limit). A bigger item keeps only the address of the data (the Catalog address, or a local path with its
checksums), and its rebuild reads the original data.

**The note.** `<name>.reproduce.md` reads on its own, for example as part of a paper's supplement. It says what
the image shows, whether and when it was checked, where the data came from (the Catalog address, the Sample,
every box and outline in µm), then every command in order, each with a sentence that says what it does. Paths
are relative to the item folder. The note ends with how to use the original data instead, what is good to know
(for example that names are drafts) and the versions of the code.

**Checking.** `verify` copies the folder to a scratch folder, runs `rebuild.sh` there with the installed
cartoagent and compares the rebuilt image with the original. Two options apply to these items only:

- `--from-source` draws the maps from the Catalog instead of the saved data piece. It also shows that the data
  online have not changed.
- `--recompute` runs the steps that made a choice again (for example `roi detect`) and compares the new outlines
  with the saved ones. The rebuild still uses the saved outlines; the check only says whether the choice comes
  out the same.

For these items `verify` warns and never blocks (exit code 0).

**Rebuilding without an agent.** The item folder alone is enough; the rest of the Runbook and its `results/` are
not needed:

```bash
export PATH=/path/to/cartoagent/.venv/bin:$PATH
cd runbooks/<runbook>/items/<name>
bash rebuild.sh                  # from the saved data piece; writes rebuilt/
bash rebuild.sh --from-source    # from the original data instead
```

### When `add` refuses

`add` needs a record for every step between the image and the data. When one is missing it stops (exit code 4)
and lists every file it cannot trace:

```text
cannot make results/figures/handmade.png a display item: 1 step(s) or input(s) cannot be traced:
  - results/figures/handmade.png: no record of how it was made (no *.provenance.json lists it as an output)
```

It refuses when:

- a file under `results/`, or an image, has no record (made by hand, or by code that wrote no record);
- a step was run as `python -c "..."`: there is no saved script to run again;
- a script, or an input, changed after the step that used it ran;
- a file a step names no longer exists.

Remake the file with a cartoagent command or with a saved script that writes a record (next section), then run
`add` again. An image you made elsewhere (a schematic, a micrograph) goes into the Runbook's `external/` folder:
it is then copied into the item as it is. Names tables, ROI outlines drawn in CartoScope, colour tables and
label groups outside `results/` are copied as they are too.

### Your own scripts

A step that no cartoagent command does (a custom layout, a table reshaped for a plot) must be a saved Python
script that ends by writing a record with `cartoagent.record`:

```python
"""Put two maps side by side. Usage: python scripts/side_by_side.py LEFT.png RIGHT.png OUT.png"""
import sys

from PIL import Image

from cartoagent import record

left, right, out = sys.argv[1], sys.argv[2], sys.argv[3]
a, b = Image.open(left), Image.open(right)
page = Image.new("RGB", (a.width + b.width, max(a.height, b.height)), "white")
page.paste(a, (0, 0))
page.paste(b, (a.width, 0))
page.save(out)

record.write(out.removesuffix(".png"), inputs=[left, right], outputs=[out], params={}, script=__file__)
```

Run it with the Python that has cartoagent installed (the checkout's `.venv/bin/python`), for example
`.venv/bin/python scripts/side_by_side.py results/maps/a.png results/maps/b.png results/figs/ab.png`; it writes
`results/figs/ab.png` and its record `results/figs/ab.provenance.json`. Three rules:

1. **Take every input and output file as an argument** (an output may also be a prefix the script completes,
   such as `--out results/figs/ab` for `results/figs/ab.png`). The item copies the script into its `scripts/`
   folder and rewrites the arguments that name files to the copied inputs and to `rebuilt/`; a path written inside
   the script is not rewritten, so its rebuild would fail or write outside the item folder. The script's own
   options (a `-v`, a `--json` file, a `-d` resolution) are kept as they are.
2. **Call `record.write` at the end**, after the outputs are written. It records the command line, the script's
   checksum, every input and output with its checksum, and the versions of cartoagent, the tools and the Python
   libraries.
3. **A script that makes a choice** (picks the ROIs or the box to show) passes `role="choice"`: the item keeps its
   outputs and replays them, and `verify --recompute` runs the script again to see whether it picks the same.

`record.write` refuses code run with `python -c` or from standard input: save it as a file first.

### Editing an item of the earlier layout by hand

`item.json` is the one place to edit: a comment on a step, a simpler command, a corrected sentence. Then
regenerate the note and the script and check again:

```bash
cartoagent figures refresh <name> --runbook <runbook>
cartoagent figures verify <name> --runbook <runbook>
```

Do not edit the note or `rebuild.sh` directly: `refresh` and `verify` write them again from `item.json`. When the
image itself is remade (new data, approved names), remove the item and add it again.
