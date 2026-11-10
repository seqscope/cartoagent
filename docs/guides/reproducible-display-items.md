# Reproducible display items

A **display item** is an image you choose to keep as a result: a figure for a paper or a report, or one panel of
one. Someone in your group with cartoagent installed must be able to rebuild it **without an AI agent**, and see
whether it still comes out the same. Only the images you name become display items; every other figure an
analysis makes stays as it is.

cartoagent does this from the records that every command already writes (`<output>.provenance.json`). You name
an image; cartoagent follows the records back from it to the data, copies what the image needs into one folder
of the Runbook, and writes a note for people and a script that rebuilds it. A check rebuilds the image with the
code you have installed and compares it with the original, pixel by pixel.

The file format, with every field, is in [Display items: the file format](../reference/display-items-format.md).

## The commands in short

All of them are subcommands of `cartoagent figures` and take `--runbook <name>` (inside the Runbook folder, for
example in an item folder, it may be left out):

| Command | What it does |
|---|---|
| `figures add IMAGE [--name NAME] [--figure ID]` | makes `IMAGE` a display item: traces it, fills `items/<name>/`, marks it *unchecked* |
| `figures verify [NAME ...] [--from-source] [--recompute]` | rebuilds each item in a scratch folder and compares it with the original: *verified*, *differs* or *failed* |
| `figures items` | one row per item: its figure number, its state, the date of the last check |
| `figures refresh [NAME ...]` | rewrites the note and `rebuild.sh` after you edited `item.json` |
| `figures rename OLD NEW` | renames the item, its folder and its files |
| `figures remove NAME` | stops treating the image as a display item and deletes `items/<name>/`; the image itself stays |

## A worked example

The public Runbook [compare-models-kidney](../runbooks/compare-models-kidney.md) draws one glomerulus with four
annotation layers side by side, `results/figures/glom_05.panel.png`. It was made in four kinds of steps, each by a
cartoagent command: `roi detect` found the glomeruli, `annotate apply` wrote the Names tables, `draw factors`
drew one map per layer, and `plot panel` laid the four maps out with their legends.

The output below comes from a copy of that Runbook after `bash run.sh` had made its `results/`.

### 1. Make the image a display item

```bash
cartoagent figures add results/figures/glom_05.panel.png --runbook compare-models-kidney
```

```text
display item glom_05-panel: runbooks/compare-models-kidney/items/glom_05-panel
  9 step(s), 6 input(s), data saved (9.518 MB)
  s1 choice Find the regions (`roi detect`). Their outlines are kept in inputs/, so a rebuild uses the same outlines.
  s2 saved  Kept as made by `cartoagent annotate apply`: inputs/names/kidney-sc.t12-f48.tsv.
  s3 build  Draw the map of t12-f48 (each pixel coloured by its factor or cluster) over x 1335–1556 µm, y 1928–2150 µm at 1 µm per pixel.
  s4 saved  Kept as made by `cartoagent annotate apply`: inputs/names/kidney-sc.scres1.tsv.
  s5 build  Draw the map of scres1 (each pixel coloured by its factor or cluster) over x 1335–1556 µm, y 1928–2150 µm at 1 µm per pixel.
  s6 saved  Kept as made by `cartoagent annotate apply`: inputs/names/kidney-sc.xeniumranger.tsv.
  s7 build  Draw the map of xeniumranger (each pixel coloured by its factor or cluster) over x 1335–1556 µm, y 1928–2150 µm at 1 µm per pixel.
  s8 build  Draw the map of xeniumranger-cell (each pixel coloured by its factor or cluster) over x 1335–1556 µm, y 1928–2150 µm at 1 µm per pixel.
  s9 build  Lay out the maps as one figure with titles, legends and scale bars.
  quick check: ok
  state: unchecked (run `cartoagent figures verify glom_05-panel --runbook compare-models-kidney`)
  note: Draft names: some labels are draft names (`--draft-names`), not yet approved.
  note: Some steps were recorded before records kept tool and library versions; only their cartoagent commit is known.
```

The name comes from the image name (`glom_05.panel.png` becomes `glom_05-panel`); `--name` gives another one.
Each step has one of three roles:

- **build**: rerun every time the item is rebuilt (here the four maps and the panel);
- **choice**: made once and replayed from the item folder (here the glomerulus outline that `roi detect` found);
- **saved**: kept exactly as made and never rerun (Names tables and annotation).

The quick check confirms that every input is there with the checksum its record gives. The item is *unchecked*
until the first `verify`.

### 2. What the folder holds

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

### 3. The note

`glom_05-panel.reproduce.md` reads on its own, for example as part of a paper's supplement. It says what the image
shows, whether and when it was checked, where the data came from (the Catalog address, the Sample, every box and
outline in µm), then every command in order, each with a sentence that says what it does:

````markdown
1. Draw the map of t12-f48 (each pixel coloured by its factor or cluster) over x 1335–1556 µm, y 1928–2150 µm
   at 1 µm per pixel. From the saved data piece. *(step s3)*

   ```bash
   cartoagent draw factors -d s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml --top-only --others '#3a3a3a' --draft-names -l t12-f48 --roi inputs/rois/glom.glom_05.geojson --pad 25 --channels 31,5,27 --colors '#D55E00,#0072B2,#009E73' -o rebuilt/glom_05-t12 --scale 1 --names t12-f48:inputs/names/kidney-sc.t12-f48.tsv --molecules inputs/data/glom_05-t12.genes_all.tsv
   ```
````

Paths are relative to the item folder. `--scale 1` was added because the scale was chosen automatically when
the map was first drawn, `--names` points at the copied Names table, and `--molecules` reads the saved data piece
instead of the Catalog. The note ends with how to use the original data instead, what is good to know (here: the
names are drafts) and the versions of the code.

### 4. Check it

```bash
cartoagent figures verify glom_05-panel --runbook compare-models-kidney
cartoagent figures items --runbook compare-models-kidney
```

```text
glom_05-panel: verified (0 of 1565768 pixels differ)
| item | figure | state | last check | image |
|---|---|---|---|---|
| glom_05-panel |  | verified | 2026-11-10 | results/figures/glom_05.panel.png |
```

`verify` copied the folder to a scratch folder, ran `rebuild.sh` there with the installed cartoagent, and found
the rebuilt image identical to the original: 0 of its 1,565,768 pixels differ. The result, the date and the
code version are added to `item.json`, and the note now says when it was checked.

### 5. Check it against the original data

```bash
cartoagent figures verify glom_05-panel --from-source --recompute --runbook compare-models-kidney
```

- `--from-source` draws the maps from the Catalog instead of the saved data piece. It also shows that the data
  online have not changed.
- `--recompute` runs `roi detect` again and compares the new outlines with the saved ones. The rebuild still uses
  the saved outlines; the check only says whether the choice comes out the same.

On this item both came out the same: the image is identical and the glomerulus outline is unchanged.

## Rebuilding an item without an agent

Anyone with cartoagent installed ([Getting started](../getting-started.md), steps 1 and 2) can rebuild an item
from its folder alone; the rest of the Runbook and its `results/` are not needed. Put cartoagent's `.venv/bin`
first on PATH: it holds `cartoagent` and the `python` that the item's scripts need (a `python` without cartoagent
cannot run them; `rebuild.sh` checks this and says so):

```bash
export PATH=/path/to/cartoagent/.venv/bin:$PATH
cd runbooks/compare-models-kidney/items/glom_05-panel
bash rebuild.sh                  # from the saved data piece; writes rebuilt/
bash rebuild.sh --from-source    # from the original data instead
```

The last command of the note names the rebuilt image (`rebuilt/glom_05.panel.png`), which should match the
image in the folder. `cartoagent figures verify` does the comparison for you.

## When `add` refuses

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

## Your own scripts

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

## When a check does not say "verified"

| State | What it means | What to do |
|---|---|---|
| unchecked | added or edited, not rebuilt yet | `cartoagent figures verify NAME --runbook RUNBOOK` |
| differs | the rebuild ran but the image is not identical | open `items/<name>/<name>.differences.png` |
| failed | `rebuild.sh` stopped with an error, or the item cannot be rebuilt (its `message` says why) | read the end of the log in the last entry of `checks` in `item.json` |

`<name>.differences.png` shows the original, the rebuilt image and, on the right, every pixel that differs in
magenta; the check also gives how many pixels differ. A difference is never accepted silently. Common causes:

- **The code changed** since the item was made. Each check records the cartoagent commit; compare it with the
  commit of the steps (the note's *Versions*).
- **The data changed.** Run `verify --from-source` and compare with the replay from the saved piece.
- **A step read data that cannot be saved as a piece** (cell, hexagon and raster maps, or one command drawing
  several regions). Those read the original data on every rebuild; the note says which steps do.

Fix the cause, or explain the difference in the item's caption, then check again.

## Editing an item by hand

`item.json` is the one place to edit: a comment on a step, a simpler command, a corrected sentence. Then
regenerate the note and the script and check again:

```bash
cartoagent figures refresh glom_05-panel --runbook compare-models-kidney
cartoagent figures verify glom_05-panel --runbook compare-models-kidney
```

Do not edit the note or `rebuild.sh` directly: `refresh` and `verify` write them again from `item.json`. When the
image itself is remade (new data, approved names), remove the item and add it again.

## Where display items show up

Nothing is ever blocked; you get warnings instead:

- `cartoagent figures items` and `figures status` list every item with its state and its figure's current number
  (an item folder whose `item.json` cannot be read is warned about)
  (`--figure ID` links an item to a figure of the
  [figures manifest](../reference/display-items-format.md#the-list-and-the-folder)).
- `cartoagent runbook check` warns about each item that is not verified, and `runbook promote` lists the items
  with their state.
- `cartoagent report check` warns about each image of the Summary that is not a display item, and about each
  display item that is not verified (a WebP copy in `summary/` is recognised by its pixels). With `--strict` these
  warnings are errors.
- The Summary page shows a small mark under each image that is a display item (also the static image of a
  Sankey): *verified* with its date, *unchecked*, *differs* or *failed*. An image drawn again after it became a
  display item is marked *image changed since*, and `report check` warns: the item keeps the older image, so add
  it again.
