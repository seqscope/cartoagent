---
name: display-items
description: >
  Make figures, panels and tables in a Runbook from cartoagent draw / plot outputs, manage a set of figures at
  print size, and keep the images the user designates as display items that anyone can rebuild without an agent
  (`figures add | verify | accept`). Use for "make a figure / panel / display item", "legend", "scale bar",
  "print size", "assemble the figures", "reproduce this panel", "verify the figures".
---

# Display items

**Scope in full.** Make figures, panels and tables in a Runbook from cartoagent draw / plot outputs, manage a set
of figures at print size, and keep the images the user designates as display items that anyone can rebuild without
an agent. Covers the panel plan first, one model per item, consistent names, colours and frames, legends from the
data (`k_lists.py`), locators, the multi-method dot plot (`plot dotplot`, `plot crosstab --style dot`, `plot
marker-shares`), grouped maps and Sankeys, the file set (`.png/.pdf[.svg]`, `.caption.md`, `.message.md`), print
size (`plot panel --print-width-mm`), the figures manifest (`figures status | check | build | assemble | legends`)
and display items (`figures add | verify | accept | items`, never `python -c`). Use for "make a figure / panel /
display item", "lay out these maps", "legend", "scale bar", "print size", "is this figure ready for the journal",
"number / assemble the figures", "figure legends", "reproduce this panel", "make this rebuildable", "verify the
figures".

Figures, panels and tables are the end product of the analysis skills (`define-regions`, `characterize-programs`,
`compare-annotations`, `compare-conditions`, `compare-models`, `spatial-maps`). This skill makes them consistent,
sized for print and reproducible from the Runbook's notebooks; the images the user designates as display items
also get a folder of their own, with a notebook that rebuilds them without an agent (section 10). Conventions in detail (file
set, sizes, fonts, dot plot, manifest keys): [reference/item-conventions.md](reference/item-conventions.md).

## 1. Agree the panel plan first

Before running anything long, write a short plan and **ask the user to confirm it**:

| Panel | Question it answers | Dataset / Sample / ROI | Layers | Command | Plot type |
|---|---|---|---|---|---|

Settle up front: the model (one per item: Factor ids mean nothing across fits), which methods or layers are
compared, how ROIs are chosen (a rule, skill `define-regions`), the label mode (`--label-mode K` while names are
drafts, `name` once the Names table is approved), and whether the user lays out the final figure by hand or wants
`plot panel` / the figures manifest output as final.

## 2. Write the message first

Every item is a file set (see the reference for sizes). While you explore it is in the `cache/` of a common
group; a display item keeps it in `items/<NN>-<name>/results/`; a figure other notebooks read is in the
`results/` of its common group (skill `cartoagent`, *Where outputs go*; a Runbook of the earlier layout, one
with `run.sh`, keeps it in its top-level `results/`):

- `<item>.message.md` first: the main-text paragraph stating what the item shows, with its key numbers copied
  from the item's TSVs. Then design the panels to show exactly that, and drop panels that do not serve it.
- `<item>.png` (300 dpi or more) and `<item>.pdf` (vector, editable text); `<item>.svg` (`--svg`) is strongly
  encouraged for plots drawn with matplotlib or R, and skipped for raster maps, where it only wraps the image.
- `<item>.caption.md`: the legend: title, what each panel and encoding shows, methods, filters, thresholds,
  numbers, caveats, and "draft names" when draft rows of a Names table were applied (`--draft-names`).

The `.message.md` is a proposal for the author, never an edit of their manuscript. Every file stays where
its notebook made it; nothing is copied into `summary/`. Each image the Report shows should also be a display item
(section 10), so that it can be rebuilt without an agent. An image that is not one may still be shown (what
the Report then says: section 10, step i).

## 3. Consistency rules

- **Names:** only approved names of the Runbook's Names tables replace the Catalog's. Draft names appear only with
  `--draft-names`, and the caption says "draft names". One `--label-mode` per item.
- **Colours:** the same label has the same colour in every panel; the same biology has the same colour across
  layers (`colors match`, then a hand TSV with a reason per row; skill `spatial-maps`). One colour table per item,
  passed to every `draw` and `plot` as `--colors LAYER:TSV`.
- **Frames:** the same ROI file, `--pad` and `--scale` for every map of a region, and the same `--orient`. Let
  `plot panel` draw the scale bar (no `--scalebar` on images that go into a panel; on an image that already
  carries one, `plot panel` draws no second bar and says so in its log).
- **Legends from the data:** list every label with a visible share, so nothing drawn is unnamed. Get the lists
  from the composition tables, not by hand:
  `<checkout>/.venv/bin/python <checkout>/skills/display-items/scripts/k_lists.py <out>.composition.tsv --min 0.01 -o <out>.klists.tsv`
  prints `LAYER<TAB>K,K` per layer (the union over ROIs, by largest share; `--per-roi`, `--always LAYER:K,K`).
  Use the same list for `plot panel --legend LAYER:TSV:K,K`, `-k LAYER:K,K` and crosstab `--rows/--cols`.
  `plot crosstab` and `plot similarity` read it from the file itself, `--cols @<out>.klists.tsv:<layer>` (also
  `@FILE` with one K per line, or `@FILE:COLUMN` of a table), and keep the file in the Record, so a notebook
  never retypes a list that a step chose.
- **Every magnified view gets a locator:** the whole Sample at one coarse scale with a white box on the field
  (`plot panel <zooms> --overview <whole>.png`, skill `spatial-maps`). Colour only the labels the view shows;
  every other label is one muted dark colour (`draw factors --channels K,K --others <muted hex>`), clearly
  separable from the black background but far dimmer than the story labels. Never use the all-label colours for
  a locator.
- **Composition and crosstabs:** `plot composition -k LAYER:K,K --missing` (coverage shown), one fixed `--cols`
  list for every crosstab of a region, `--segment-labels none` when K ids repeat across methods.
- **Focus variants:** a panel with only the labels the claim is about (`--channels K,K --others "#404040"
  --pixel-mode majority`, or `--others-as-background`) sits next to the full-label panel drawn with
  `--pixel-mode majority`, so both give a pixel to the same label (`--top-only` averages colours instead).

## 4. The dot-plot standard

Every marker dot plot uses one encoding; do not invent another (CPM, min-max colour, row-normalised size), and
never draw one with your own plotting code:

- `plot dotplot`: the recipe, from the gene counts tables to the figure, and what every dot means are in skill
  `marker-dotplot` (its `reference/dots.md`). What it looks like: one block of rows per method with a bold
  header and a colour chip per row, gene themes bracketed on top, italic gene names below; never scaled across
  methods. For a kept figure, keep its table `<out>.dotplot.tsv` and change only the look with `--tidy`
  (`--cell-mm`, the order of the genes), so that the numbers do not move.
- `plot crosstab --style dot`: label A x label B in the same encoding (size = share of the row label, colour =
  log₂ observed/expected), with `--bars`, `--others` and `--coverage` when the comparison needs them. For a
  print figure: `--print-width-mm MM` (the saved figure exactly MM wide; the column width follows, so give no
  `--cell-mm`; with few columns in a wide figure also give `--dot-max-mm`) or `--cell-mm` (column
  width), with `--row-mm` and `--dot-max-mm`, `--col-rotation 45`,
  `--bar-labels top:share` (each column label's share of the region above its bar; `--composition` for the
  composition table's shares), the wording (`--bar-titles 'TOP;RIGHT'`, `--size-title`, `--color-title
  'log₂FC'`, blank `--titles ' , '`), `--legend-below`, `--legend-pos lower-left` (the legends in the empty
  corner under the row names: a narrower figure), `--grid`, `--right-bar-mm`. Order and scale
  (`--cluster-on log2oe`, `--same-order`, `--row-share`, `--size-scale log1p`): skill `compare-annotations`,
  section 1; a log dot scale goes into the caption.
- `plot marker-shares`: the share of each marker set's molecules in its matching labels per layer, from
  `composition --gene-sets`.

**Any other result table** that already holds its numbers: `cartoagent plot table KIND TABLE` (bars, lines, forest,
heatmap, volcano, box, violin, ridge, upset, scatter, points = a dot per replicate with the median), in place of a
plotting script. The options name the columns: `cartoagent plot table points <table>.tsv --label K --value <column>
--layer <layer> -d <ds> --show-n --print-width-mm 85 -o <out>`. `--where COL=V,V` keeps rows; `--layer` with `-d`, `--names` or `--colors LAYER:TSV` gives label numbers their names
and colours; `--sort`, `--order`, `--xlim`, `--ylim` set the order and the axes. A volcano needs `--group` or
`--p-max`: it never picks a cut-off itself. One chart per run; join them with `figures compose`. Nothing is tested.

## 5. Grouped maps and Sankeys

For a method comparison with different label sets, agree a groups file with the user (skill
`compare-annotations`), keep it in the Runbook, and make every grouped item from it: `draw factors|cells --groups`
(maps with one shared legend), `sankey --groups` (one mass scale for every column, so a method that labels fewer
molecules has a shorter column; report coverage per column) and `plot panel --label-mode name --legend-merge`.

## 6. Text, notation and geometry

- **No captions inside images.** The image carries only what a reader needs to decode it: axis and column labels,
  a plain-word legend ("Size: share of the gene's molecules in the label"), panel letters. No footnotes, method
  text, internal score names, "DRAFT" notes or extra annotation columns unless the user asked for them.
- **Math notation, always:** log₂FC, −log₁₀ p, ≥, ≤, ×, a true minus (−). In matplotlib use mathtext
  (`r"log$_2$FC"`) or the Unicode subscripts. Machine-readable TSV columns keep ASCII (`log2fc`).
- **Short in-figure text:** thresholds stated exactly ("|log₂FC| ≥ 1, p < 0.01"), counts as "(n=83)"; the rest
  goes in the caption. Titles about 25 characters at `--panel-mm 45`.
- **Rigid geometry only:** rotate (`--orient`, `--rotate-deg`) and crop a rectangle, at true aspect. Never
  straighten, unroll or warp tissue. "Make it horizontal" means rotate as flat as possible; if the shape does not
  fit, change the layout.
- **Sizes in mm:** one column is about 89 mm, a full page 180 mm wide and at most 243 mm tall. Build an item at
  its final size: `plot panel --print-width-mm 180 --text-pt label=7,letter=13 --letters top` lays the panels out
  at exactly that width with text in points at print, letters A ... Z, AA continuing across figures
  (`--first-letter`), and a grey cell for a missing view (`--absent-note "not on this panel"`). Text is at least
  5 pt at print, images at least 300 dpi (the command warns; `figures check` fails them). Arial is used when it
  is installed, else Liberation Sans or DejaVu Sans; the provenance records which.

## 7. Look at every PNG

After every plot, open the image and look at it. Check that colours match the legend, labels are legible at the final size, nothing
the text mentions is lumped into "other", the ROI outline and scale bar are right, the locator box sits on the
field, and nothing overlaps. Show the user each path with one line on what it shows; ask about aesthetics rather
than guessing.

## Change how a figure looks (a Figure spec)

To change a size, a colour title, a tick style or the wording of a label, do not redraw with your own code.

1. `cartoagent spec keys "<command>" [--grep TEXT]` lists the options of that command that a spec may set. A key
   is an option name without the dashes.
2. For a wording, first look for an option that sets that text (a title, a colour-bar title, column labels): it
   lays the figure out for the new text. Otherwise run the command with `--list-texts`: it draws the figure and
   prints every text on it (id if any, text, size, whether it can be reworded). Then `--text 'OLD=NEW'` (`*`
   matches any run of characters), or a `texts:` list in a spec for several, or for text that holds `=`. A
   rewording must match something and cannot be empty. A tick label (a row name, an axis number) takes a new text
   only, not a size or colour.
3. For several changes: `--dump-spec FILE` writes the options in force (spec files, `--set`, command line) as a
   spec file, each value with a comment on where it came from, and draws nothing. It keeps the look, not the
   input tables, `--out` or other required options. Edit it, and draw with `--spec FILE`. `--set OPTION=VALUE`
   changes one option without a file.
4. One house spec for a Runbook (`all:` for font size, dpi, trim) is passed as the first `--spec`; a figure's own
   spec comes after it and wins. An option typed on the command line wins over both.
5. In a notebook: `nb.step(..., spec="f.yaml", set={"color-title": "x"}, text={"old": "new"})` (`text=` rewords; `show_text=True` shows what the command printed).
6. `cartoagent spec check FILE... [--for "<command>"]` validates a spec before it is used.

Rewording changes drawn text only, and where the layout is worked out before drawing it is not made again (a
warning says so), so look at the figure for overlap. A reworded text can drop a caveat the old one carried. Maps and
page letters drawn pixel by pixel have no text to reword. Everything a spec changes is in the Record
(`params.spec`, `inputs.spec`) and, for the commands that write a caption file (`plot coloc`, `plot neighbours`),
in a paragraph at its end. Details: `reference/figure-spec.md`.

## 8. Numbers only from TSVs

Every number in a message, caption or report is copied from a table a command wrote (composition, crosstab,
markers, DE, summaries), with its source path. Never compute a new statistic in Python and never quote from memory.

## 9. A set of figures: the manifest

When the user keeps several figures (a paper, a report), list them in `<Runbook>/figures.yaml` (keys in the
reference) and drive them with `cartoagent figures ... --runbook <name>`:

1. Build each figure at its final printed size; give it `parts` (built: `file`, `build`, `inputs`; external:
   `file`, and `width_mm` / `raster_text_pt` for a raster). Ids, never numbers: main figures are numbered in
   manifest order, supplementary ones S + their main figure's number.
2. `figures check ID`: fix every FAIL in the figure's own build (not by shrinking it on the page).
3. `figures assemble --proof`: open the page proofs and look at them.
4. The owner reviews it. Set `approved: "<date> (owner)"` only on their word; anything that replaces a figure made
   outside cartoagent is switched only after their approval. `hold: <reason>` stops rebuilds until they release it.
5. `figures build ID` (or `figures record ID` when a notebook just built it), `figures status --write`, `figures
   legends`. Legends write figure references as `{fig:ID}` or `{fig:ID:B}`, never as numbers, so moving a figure
   renumbers everything.

`figures build --stale` reruns only the figures whose inputs changed since they were built.

**A page that combines finished panels** (maps beside plots, in rows, with letters) is made with `cartoagent
figures compose`, never with a layout script of your own:

```bash
cartoagent figures compose --row <a>.png,<b>.png+<c>.png --row <d>.png \
    --letters --format png,pdf --pdf vector -o <out>
```

- Each `--row` is one row, left to right; `<b>.png+<c>.png` is one cell with b above c. The cells of a row get
  one height and fill the page width. Images are resized only: nothing is stretched or redrawn.
- **The page is US letter** (margins 5.08 mm, 2.54 mm at the top) unless `--page-size a4|WIDTHxHEIGHT` names another
  one. It always has its full size: panels start at the top margin and are made smaller when they are too tall. For a
  strip or panel that goes on another page give `--width-mm` (180 for a journal page): with `--width-mm` or
  `--max-height-mm` and no `--page-size` the file is as large as its panels.
- `--tag '<text>'` writes any text (`\n` starts a new line) in a box at a corner of the page, shaded and at the top
  right unless `--tag-style` says otherwise (`reference/figure-spec.md`, *The tag of a page*); the panels keep clear
  of it. `--margin-mm 5,top=3` sets the margins.
- `--panel-size own` keeps every panel at its printed size, so its text keeps its size (the image needs a dpi, or
  `|width=MM`); `own-fill` then resizes each row as a whole to the page width.
- In `--row`, `2:<a>.png,<b>.png` sets the gap of that row; after an image `|letter=X` gives it its own letter,
  `|letter=` none (a panel that brings its own), and with `own` or `own-fill` `|left=MM`, `|right=MM` keep room beside
  it. Quote a row that holds `|`. `--letter-place corner` draws the letters on the corners of the images.
- With `--pdf vector` on a fixed page the command says how small the smallest text is and warns below 5 pt: draw
  that panel larger or with larger text.
- One page style for all figures of a Runbook goes in a Figure spec under `figures compose:`
  (`reference/figure-spec.md`, *A page style*).
- Draw the panels with `--trim` (every `cartoagent plot ...` and `cartoagent sankey`; `--trim-margin-mm` keeps a
  margin), so that no panel brings a blank border of its own and `--gap-mm` alone sets every gap. A set width
  (`--print-width-mm`, `--total-width-mm`) is still met, text sizes stay as given, and a blank `--title ''` takes
  no line. For images made elsewhere, `figures compose --trim` cuts every image of the page to what it shows
  before the page is laid out: a map on a plain background is then cut to its tissue too, so leave it off for a
  page with maps. `plot panel --strip-mm` items are already tight and keep their exact size.
- A black page (figures like the maps they sit beside): `--page dark` on the same commands (or `page: dark` in a
  figure spec) saves the figure on black, with its text, axes, frames and outlines turned light; maps, dots,
  colour scales, bars and colour chips keep their colours, and `--trim` cuts to what differs from black. Draw
  every panel of a page with the same `--page`, and compose them with `figures compose --background black`
  (its letters are then white).
- `--letters` puts A, B, C ... above the top left corner of each image, row by row (`--letters D` starts at D).
  A panel that already carries its letter needs none here: do not letter twice.
- `--max-height-mm` makes panels that are too tall narrower until they fit. The result lists each image with the
  pixels per inch at which it is shown, and warns when an image is enlarged: then draw that panel larger or
  finer, do not lower the page's quality silently.
- `--format png,pdf,tiff` names the files written. The PDF is by default the PNG page as one image, stored
  without loss (`--pdf-compression jpeg` for a JPEG of high quality instead: smaller only for a page of maps or
  photographs). `--pdf vector` puts the PDF together from the PDFs saved beside the images (`<a>.pdf` beside
  `<a>.png`, as every `cartoagent plot ...` writes one): text stays text and plots keep their lines. An image
  with no PDF beside it, or with one of another shape or of several pages, goes in as its own pixels; the result
  says how many images were placed as PDF, and the Record says which and why. The PDF beside an image is taken
  to show the same figure, so redraw the panel (both files) rather than replacing one of them. Look at the PDF
  as well as the PNG: a figure's PDF may differ from its PNG by a fraction of a millimetre.
- Where it lives: a step of the Report notebook (`summary/notebooks/summary.ipynb`,
  `nb.step("figures compose", row=[...], out="results/<name>")`). An item may read common groups but never
  another item, and the Report notebook is the one place that may read every item. It is rebuilt by running
  the Report notebook after the items it places.
- A script of your own that draws something no command draws is named once in `runbook.yaml` with its reason
  (`own_scripts: {<script path>: "<why no command does this>"}`), so that `runbook check` notes it instead of
  warning on every check.

**A print row of maps** (each map an item of its own, then one `figures compose` row). `plot panel` adds what a
map needs at its printed size, so no layout script is needed:

```bash
cartoagent plot panel <map>.png --panel-mm <width mm> --strip-mm 7.53 --letter A \
    --title "First line\nsecond line" \
    --legend-inside <layer>:<draw legend>.tsv:<K,K,K> --legend-shares <out>.composition.tsv:<roi> \
    --scale-bar 200 --scale-bar-pt 7 --scale-bar-where black-space \
    --inset <closer draw>.png --inset-pos lower-left --inset-frac 0.56 --inset-scale-bar 50 \
    -r <region>.geojson --roi-style solid -o <out>
cartoagent plot panel <whole section>.png --panel-mm <width mm> --strip-mm 7.53 --letter E \
    --overview-box <xmin,ymin,xmax,ymax | region.geojson> --overview-connectors sides --scale-bar 0 -o <out>
cartoagent figures compose --row <a>.panel.png,<b>.panel.png,<e>.panel.png --width-mm 183 --gap-mm 1 -o <page>
```

- `--strip-mm MM` keeps a strip exactly MM high above the image, with or without a title, and writes the figure
  at exactly its size (no margin): give every item of the row the same `--strip-mm` and `--panel-mm` and they
  line up in `figures compose` (use no `--letters` there). `figures compose` gives the cells of a row one height,
  so draw every map of the row over a box of one shape (the whole-section image too), or an item is resized and
  its strip with it. The letter (`--letter`) is 14 pt bold at the top left;
  the title (`--title`; type `\n` for a line break) is 7 pt bold, its bottom just above the image, 1.2 mm right of
  the letter (`--title-gap-mm MM` sets that space, also for the row's title with `--one-letter`).
  7.53 mm holds the letter and two title lines.
- A legend below the images (`--legend`): `--legend-gap-mm MM` sets the space between the images and the legend
  (default 1.5; 0 for none), `--legend-no-title` leaves out its heading line, and `--legend-pad-mm MM` sets the
  space between its rows.
- A row of tiles that is one panel (several windows, one letter): give the tiles as the images with `--letter C
  --title "<panel title>" --titles 'i,ii,iii,iv' --one-letter`. The strip (still exactly `--strip-mm` high) spans
  the row with one letter and one title; the tile titles (7 pt) sit in a line of their own under it, each above
  its tile, so the item is that line taller (`tile_titles.band_mm` in the result). `--panel-mm` is one tile's
  width (the row is about n tiles plus 2 mm between two); `--print-width-mm` sets the row's width instead. Scale
  bars and `--legend-inside` still go on single tiles. Beside a single-map item in one `figures compose` row, the
  two strips line up when both items have the same height: draw the single map that line (`band_mm`) taller.
- `--legend-inside LAYER:[COLORS.tsv:]K,K` draws the legend inside the map, one line per label (a 1.6 mm square
  and "K name" in 5 pt bold), at the top-most place where under 0.3 % of its box is drawn; when there is none,
  under 3 %, then 5 % (the result says which). `--legend-shares COMPOSITION.tsv[:ROI]` adds each
  label's share ("K name 77.7%", from the `fraction` column of `cartoagent composition`): say in the caption
  what the shares are shares of.
- `--scale-bar UM` with `--scale-bar-where black-space|lower-left|lower-right|upper-left|upper-right` draws a bar 0.5 mm thick with its
  label beside it ("200 µm", "2 mm"), at `--scale-bar-pt` points; `--scale-bar-label` replaces the text. One
  bar for a row of maps at one scale is enough: give the other items `--scale-bar 0`.
- **Legend inside the map, where and how** (`plot panel`): `--legend-inside-where
  upper-left|upper-right|lower-left|lower-right|top-row|bottom-row` puts it at the same corner (or in one row) on
  every image, 1.2 mm from the edges (`--legend-inside-offset-mm DX,DY`), over the map if need be; the default
  `auto` looks for empty space as above. `--legend-inside-ncol N` sets the columns, `--legend-inside-box`
  puts a box behind it (by default one is added when a fixed place has more than 0.3 % drawn under it, or `auto`
  finds no place under 5 %; `off` stops it), `--legend-inside-chip number` writes each label number inside its
  colour square, `--legend-inside-weight normal` turns off bold. `--scale-bar-where` also takes
  `upper-left|upper-right`; the bar moves to a free corner when the legend takes its own.
- **Marks over the images** (`plot panel --overlay FILE.yaml`, repeatable): a YAML file with a list `overlays:` of
  layers, drawn over every image with micrometre bounds. A layer is `lines`, `polygons`, `circles` or `markers`
  (arrowheads or dots with text), each with a `file` (GeoJSON, or a TSV with x/y columns), a look (`style`
  solid|dashed|dotted, `width_pt`, `color`, ...) and an optional `key: TEXT` that adds a line to the legend inside
  the map. The file is checked before anything is drawn (exit 4, with the valid choices); the format is in the
  docstring of `cartoagent/overlays.py`. A table `<prefix>.overlays.tsv` lists every mark drawn.
- `--inset IMAGE.png` puts a closer `cartoagent draw` of a small box over a corner (`--inset-pos`, width
  `--inset-frac` of the panel, white border) and marks that box on the map with a solid white line, placed from
  the two images' sidecars; `--inset-scale-bar UM` gives the inset its own bar.
- `--overview-box` with `--overview-connectors sides` on a whole-section image (and no `--overview`) draws the
  box and dashed lines from it to the image's left and right edges, top and bottom, so that on the page they
  meet the panels placed left and right of it.
- **A print overview that names the regions:** `cartoagent plot panel <whole section>.png --panel-mm <width mm>
  --strip-mm 7.53 -r <regions>.geojson --roi-style solid --roi-labels --roi-label-pt 6 -o <out>` writes each
  region's name (the name CartoScope shows) beside its outline, bold, white with a thin black halo, at that
  point size in print. A name goes outside its outline, on the side with the most empty space; it gets a short
  line to its outline only when no place beside the outline is free; it keeps off every outline and out of
  every region, and never lies on another name, the legend inside the map, the scale bar or the inset. When a
  name has no such place the log names it: it is then written inside its own region when it fits there (a
  region that fills the map), else where it covers the least of the outlines, or left out when it would cover
  another name. Then use a smaller `--roi-label-pt` (not under 5) or a wider `--panel-mm`. The legend inside
  the map and the scale bar are placed first and do not avoid the outlines: look at the picture. To make
  one region stand out: `--roi-highlight <name>` (yellow, or `<name>:<hex>`); one colour per region, in the
  file's order: `--roi-colors <hex>,<hex>,..`; each name takes its outline's colour unless `--roi-label-color`
  sets one. `roi show` is the review map (axes, legend); for print use this. The result lists where each name
  went (`roi.labels`).
- Open each PNG: check that the legend covers nothing that matters, and that every text is at least 5 pt
  (`cartoagent figures check`).

**Reproducing a published figure.** Before you compare your numbers with a published panel, find the script and
the tables that made the published number, and say which they are. A draft panel and the final analysis of one
paper can differ in more than one way (where the regions end, whether values are averaged over sites); name
every difference you find, and say so when the script could not be found, rather than explaining the gap by the
one difference you know.

## 10. Display items: rebuildable without an agent

A display item is an image the user designates (a figure, or a panel of one) that someone in the group, with
cartoagent installed, must be able to rebuild **without an agent**. Only designated images get this; temporary
and exploratory figures are untouched. Which images become display items is the user's call: offer it for every
image a Summary shows and for every figure of the manifest, then add the ones they name. Walk-through with a
worked example: `docs/guides/reproducible-display-items.md`; every file and field:
`docs/reference/display-items-format.md`.

A display item is a notebook that draws the image, in its own folder `items/<NN>-<name>/`, with the kept image
in `results/`. It counts as reproduced when a run of that notebook in a fresh session gives the same image,
pixel for pixel. Steps a to i are for a Runbook in the notebook layout (it has `common/`); a Runbook of the
earlier layout follows steps 1 to 7 further down.

a. **Explore as before.** Draw and plot from the shell into the `cache/` of a common group until the user says
   which image to keep. Every step is a cartoagent command, or, for work no command does, a saved
   script that calls `cartoagent.record.write` (step 1 below), never `python -c`.
b. **Designate, from the explored image:** `cartoagent figures add <image>.png --runbook <name> [--name <item>]
   [--figure ID]`. It follows the Records from the image back to the data, writes `items/<NN>-<item>/` with a
   notebook that holds one cell per recorded command (only the paths changed), runs it in a fresh session and
   keeps the item only when no pixel differs. It refuses (exit 4), listing what is missing, when a step has no
   Record or needs a file that no notebook makes: move the making of that file into a notebook of a common
   group first (skill `cartoagent`, *Where outputs go*).
c. **Or write the notebook yourself:** `cartoagent notebook new --item <name> --runbook <name>`, then the cells:
   the needs / makes list, one step per map or plot with working files in `cache/`, the final image written
   with `out="results/..."`. Then `cartoagent figures add --item <NN>-<name> --runbook <name>`. With no kept image yet
   it exits 3: show the user the new image in `cache/rebuilt/`, and take it with `figures accept` on their word.
d. **Tidy the notebook that `add` wrote.** Put a note above each step saying what it does and why, name the
   repeated values in a constants cell, and replace a long `nb.run_args([...])` by the same command as
   `nb.step(...)` where that reads better. Then verify again: the image must not change.
e. **Verify:** `cartoagent figures verify <item> --runbook <name>` runs the item notebook in a fresh session,
   writes the new image to `cache/rebuilt/` and compares it with the kept image, which it never changes.
   - `verified`: identical. Only then call the item reproduced.
   - `differs` (exit 4): open and look at `review/<item>.differences.png` in the Runbook (kept, rebuilt, differing pixels in
     magenta) and tell the user how many pixels differ, where, and the likely cause.
   - `failed` (exit 4), or a step that needs a decision (exit 3): read the message, fix or ask.
   - When something the item needs is out of date, nothing runs and the message names the notebooks to run
     first; `--from-source` runs them.
f. **Change an item by editing its notebook**, never `item.json`, `rebuild.sh` or a file in `results/`. Run the
   changed cells (`cartoagent notebook run items/<item> --cells <numbers>`), then `figures verify`, show the
   user the kept image, the new one and the difference image, and take the new one only on their word:
   `cartoagent figures accept <item> --runbook <name>`. Never accept on your own judgement.
   **Show the waiting images on one page.** Until an image is accepted, the item's `results/` does not hold it
   (a new item's `results/` is empty) and the image is in `items/<item>/cache/rebuilt/`. `cartoagent figures
   review --runbook <name>` (`--items <a>,<b>` for some; `--reference <image> ...` puts images to compare with,
   such as a published figure, at the top; `--open` opens it) writes one local page,
   `<runbook>/review/index.html`, and prints its path: for each item the new image, the kept image and
   the difference image when they differ, the print size in mm and dpi, the caption, the state in plain words
   (new, never accepted / differs from the kept image / same as the kept image) and the exact `figures accept`
   line. An item that makes more than one image has the others shown too when they are new or differ, since
   accepting copies them all. Give the user that path whenever `figures add --item` or `figures verify` says an image waits, and
   run it again after a notebook ran. It runs nothing and changes no kept image; the page links the images by
   relative path, so it is read where it was written. The images it shows are copied into `review/images/`, so the
   page still shows them on a copy without the cache. It is a working page in `review/`: not one of the
   Runbook's pages, never committed, promoted or uploaded. On a copy without its cache `figures review` and
   `figures accept` say "the cache was not copied" and change nothing.
g. **Keep track and hand over.** `figures items` lists each item with its state and whether it is out of date
   (an item can be verified and out of date at once: its notebook or an input changed after the last check).
   `figures collect --out <folder>` copies every item's kept files into one local folder with a table.
   `figures rename OLD NEW` renames the folder and its files. `figures remove <item>` deletes the whole Item
   folder, with its notebook and kept image: run it only on the user's word, after `cartoagent notebook backup
   items/<item>`. `--recompute`, `--keep` and `--max-data-mb` do not apply to these items and answer with one
   line.
h. **Where a person sees the items.** The Report shows each item it uses with its mark (verified, unchecked,
   differs or failed); `cartoagent figures items --runbook <name>` lists them all. The first note of a new item
   notebook (`notebook new --item`) names `figures verify` and `figures accept` and says that a run does not
   replace the kept image: keep those sentences when you tidy the notebook.
i. **An image the Report shows that is not a display item** is not a fault. Its cell in the Report notebook
   says "It is not a Display item, so a new image is not compared with the old one." What the Report and
   `report export` say depends on the Runbook. With no display item in the Runbook, they say nothing about it.
   With at least one, the Report says beside the image "Rebuilt by its notebook; not pixel-checked." and
   `report export` returns a warning for each such image: tell the user in those plain words, and offer to
   make it a display item.

**A Runbook of the earlier layout** (it has `run.sh` and a top-level `results/`; its Item folders hold
`<item>.reproduce.md` and `inputs/` and no notebook) keeps every command and option of steps 1 to 7 until it is
converted. Step 1 holds for both layouts.

1. **Make every step recordable while you work.** `figures add` traces an image back through the
   `*.provenance.json` records, so every step between the data and the image must have one:
   - Use cartoagent commands (each writes its record).
   - A step no command does is a saved script under the Runbook's `scripts/`, run with the Python that has
     cartoagent installed (the checkout's `.venv/bin/python`). It takes every input and output file as an
     argument (an output file, or an output prefix the script completes; a path written inside the script is not
     rewritten in the item, so its rebuild would fail or write outside the item folder) and ends, after writing
     its outputs, with `cartoagent.record.write(out_prefix, inputs=[...], outputs=[...],
     params={...}, script=__file__)`. Pass `role="choice"` when the script picks something to replay (ROIs, a
     box, a list of labels).
   - **Never `python -c`** or a heredoc for anything an item uses: there is no script to run again, and `figures
     add` refuses it. Do not write a record by hand to get past a refusal.
   - An image the owner supplies (a schematic, a micrograph) goes in the Runbook's `external/` folder; it is then
     a hand-made input, copied as it is, like Names tables and ROIs drawn in CartoScope.
2. **Designate:** `cartoagent figures add <runbook>/results/<image>.png --runbook <name> [--name <item>]
   [--figure ID]` (`--figure`: the manifest figure it belongs to, whose current number `figures items` shows).
   It copies the image (+ PDF/SVG, caption, message), the hand-made inputs, the scripts and the data piece of
   each map into `items/<item>/`, writes `item.json`, `<item>.reproduce.md` and `rebuild.sh`, runs a quick check
   and marks the item unchecked. Show the user the steps it prints (choice, saved, build) and every `note:` line.
   Exit 4 lists every file it cannot trace (no record, `python -c`, a script or input changed since it ran, a
   missing file): remake those with a command or a recorded script, then add again.
3. **The folder `items/<item>/`** is tracked with the Runbook: the image as made (the reference a check compares
   with), `item.json` (the complete record), the note for people, `rebuild.sh`, `inputs/` (the data piece when
   all of the item's pieces are at most 20 MB, `--max-data-mb`; ROI outlines; Names, colour and group tables;
   supplied images; kept choices) and `scripts/`. `rebuilt/` inside it is not tracked.
4. **Verify before sharing:** `cartoagent figures verify <item> --runbook <name>` copies the folder to a scratch
   folder, runs `rebuild.sh` there with the current code and compares the pixels.
   - `verified`: identical. Only then call the item reproduced.
   - `differs`: open and look at `<item>.differences.png` (original, rebuilt, differing pixels in magenta) and tell the user
     how many pixels differ, where, and the likely cause (code changed since the steps ran: compare the check's
     commit with the note's *Versions*; data changed: run `--from-source`). Never accept a difference silently;
     the user decides whether the caption explains it or the item is remade.
   - `failed`: read `log_tail` in the last entry of `checks` in `item.json`, fix the cause, verify again.
   Verify after every `figures add`, before a group commit, a Promotion or a round of the Report that shows the
   item, and before a figure goes to a co-author. A verify rewrites `item.json`, which the Report notebook
   reads: run `cartoagent report export` once more afterwards.
5. **Replay, `--from-source` and `--recompute`.** By default a rebuild replays every saved choice (ROI outlines,
   the box and µm per pixel, colours, the label list, names) and draws the maps from the saved data piece.
   `--from-source` reads the original data instead (and so checks that it has not changed). `--recompute` also
   reruns the steps that made the choices (ROI detection, colour matching, label groups, scripts recorded with
   `role="choice"`) and reports whether they come out the same; the rebuild still uses the saved choices. Names
   tables and annotation are kept as made and never rerun. Run `--from-source --recompute` at least once before an
   item goes into a manuscript or a Promotion.
6. **Edit only `item.json`** by hand (a comment on a step, a simpler command), then `cartoagent figures refresh
   <item> --runbook <name>` and verify again; the note and `rebuild.sh` are regenerated from it, so never edit them. When the
   image itself is remade (new data, approved names), `figures remove <item> --runbook <name>` and add it again.
   `figures rename OLD NEW --runbook <name>` and `figures remove` keep the `items:` list of `figures.yaml` in step; `remove` deletes only the item
   folder, never the image or scripts where they were made.
7. **Nothing blocks; report every warning.** `figures items`, `runbook check`, `runbook promote`, `report check`
   and `report export` warn about items that are not verified and about images the Report shows that are not
   display items. The Report marks each display item verified (with its date), unchecked, differs or failed,
   and the export of the Report warns about an item that is not verified until it is verified (skill
   `session-report`). Tell the user about each warning rather than leaving it.

**An interactive map beside an item.** An item notebook may also show the same view live (`viewer.show_map`,
skill `spatial-maps`, *The interactive map*). The static image stays the display item: it is the one that is checked, kept
and printed, and the map is never compared or stored.

## 11. Record it in the Runbook

The notebooks hold the exact commands that rebuild every result: the notebooks of the common groups make what
several items share (ROIs, tables, colour tables, the lists `k_lists.py` writes, so legends and crosstab columns
stay data-driven), and each item notebook draws its one image from them. Copy a command from the `argv` of its
`*.provenance.json` into a cell. Each item's `rebuild.sh` is one line that runs its notebook. Choose ROIs by a
rule in a step, not by a detection id. In a Runbook of the earlier layout `run.sh` holds the command sequence
and writes only `results/`. The note above each step says why its panel exists; the Report
shows the chosen items. End the round with skill `session-report`.

## Ask the user when

- The panel plan, a representative region, a colour scheme or a name is not yet confirmed.
- An item needs a method or layer the Dataset does not have.
- A draft looks wrong in a way that is not a code bug (an expected program is absent): report it with numbers.
- A print check fails and the fix changes the layout (fewer panels, a second page, smaller text by waiver).
- Which images should be display items, and what to do when a `verify` differs (explain it in the caption, or
  remake the item).
- Whether a rebuilt image that differs is the one they mean (`figures accept`), and before `figures remove`.
