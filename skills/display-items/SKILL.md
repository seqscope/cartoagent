---
name: display-items
description: >
  Make display items (figures, multi-panel figures, supplementary tables) in a Runbook from cartoagent draw / plot
  outputs, and manage a set of figures at print size. Covers agreeing the panel plan first, one model per item,
  consistent names, colours and frames, legends from the data (`k_lists.py`), locators for magnified views, the
  manuscript dot plot (`plot dotplot`, `plot crosstab --style dot`, `plot marker-shares`), grouped maps and Sankeys,
  the item file set (`<item>.png/.pdf[.svg]`, `<item>.caption.md`, `<item>.message.md`), print size
  (`plot panel --print-width-mm --text-pt --letters top`), and the figures manifest (`cartoagent figures status |
  check | build | assemble | legends`: numbering by id, stale builds, checks of text size, fonts and resolution).
  Use for "make a figure / panel / display item", "lay out these maps", "legend", "scale bar", "figure size",
  "print size", "is this figure ready for the journal", "number the figures", "assemble the figures",
  "figure legends", "reproduce this panel".
---

# Display items

A display item is the end product of the analysis skills (`define-regions`, `characterize-programs`,
`compare-annotations`, `compare-conditions`, `compare-models`, `spatial-maps`). This skill makes it consistent,
sized for print and reproducible from the Runbook's `run.sh`. Conventions in detail (file set, sizes, fonts, dot
plot, manifest keys): [reference/item-conventions.md](reference/item-conventions.md).

## 1. Agree the panel plan first

Before running anything long, write a short plan and **ask the user to confirm it**:

| Panel | Question it answers | Dataset / Sample / ROI | Layers | Command | Plot type |
|---|---|---|---|---|---|

Settle up front: the model (one per item: Factor ids mean nothing across fits), which methods or layers are
compared, how ROIs are chosen (a rule, skill `define-regions`), the label mode (`--label-mode K` while names are
drafts, `name` once the Names table is approved), and whether the user lays out the final figure by hand or wants
`plot panel` / the figures manifest output as final.

## 2. Write the message first

Every item is a file set in the Runbook's `results/` (see the reference for sizes):

- `<item>.message.md` first: the main-text paragraph stating what the item shows, with its key numbers copied
  from the item's TSVs. Then design the panels to show exactly that, and drop panels that do not serve it.
- `<item>.png` (300 dpi or more) and `<item>.pdf` (vector, editable text); `<item>.svg` for vector plots when the
  user wants it (`--svg`; skip it for raster maps, where it only wraps the image).
- `<item>.caption.md`: the legend: title, what each panel and encoding shows, methods, filters, thresholds,
  numbers, caveats, and "draft names" when draft rows of a Names table were applied (`--draft-names`).

The `.message.md` is a proposal for the author, never an edit of their manuscript. The items the README or
Summary shows are copied from `results/` to `summary/` (as WebP, `cartoagent report image`); everything else
stays in `results/`, which `run.sh` rebuilds.

## 3. Consistency rules

- **Names:** only approved names of the Runbook's Names tables replace the Catalog's. Draft names appear only with
  `--draft-names`, and the caption says "draft names". One `--label-mode` per item.
- **Colours:** the same label has the same colour in every panel; the same biology has the same colour across
  layers (`colors match`, then a hand TSV with a reason per row; skill `spatial-maps`). One colour table per item,
  passed to every `draw` and `plot` as `--colors LAYER:TSV`.
- **Frames:** the same ROI file, `--pad` and `--scale` for every map of a region, and the same `--orient`. Let
  `plot panel` draw the scale bar (no `--scalebar` on images that go into a panel).
- **Legends from the data:** list every label with a visible share, so nothing drawn is unnamed. Get the lists
  from the composition tables, not by hand:
  `.venv/bin/python skills/display-items/scripts/k_lists.py <out>.composition.tsv --min 0.01 -o <out>.klists.tsv`
  prints `LAYER<TAB>K,K` per layer (the union over ROIs, by largest share; `--per-roi`, `--always LAYER:K,K`).
  Use the same list for `plot panel --legend LAYER:TSV:K,K`, `-k LAYER:K,K` and crosstab `--rows/--cols`.
- **Every magnified view gets a locator:** the whole Sample at one coarse scale with a white box on the field
  (`plot panel <zooms> --overview <whole>.png`, skill `spatial-maps`). Colour only the labels the view shows;
  every other label is one muted dark colour (`draw factors --channels K,K --others <muted hex>`), clearly
  separable from the black background but far dimmer than the story labels. Never use the all-label colours for
  a locator.
- **Composition and crosstabs:** `plot composition -k LAYER:K,K --missing` (coverage shown), one fixed `--cols`
  list for every crosstab of a region, `--segment-labels none` when K ids repeat across methods.
- **Focus variants:** a panel with only the labels the claim is about (`--channels K,K --others "#404040"
  --top-only`) sits next to the full-label panel.

## 4. The dot-plot standard

Every marker dot plot uses one encoding; do not invent another (CPM, min-max colour, row-normalised size):

- `plot dotplot --block "TITLE=LAYER:PB.tsv[:MARKERS.tsv]" ...`: one block of rows per method with a bold header
  and a colour chip per row, gene themes bracketed on top, italic gene names below. Dot size = the share of the
  gene's molecules held by the label within its method (area ~ sqrt(share)); colour = log₂ enrichment against
  the other labels of the same method (punkst de-chisq fold change where the markers table has it). Never scaled
  across methods. Inputs: one `cartoagent pseudobulk` table per method and scope, and `cartoagent markers` on it.
- `plot crosstab --style dot`: label A x label B in the same encoding (size = share of the row label, colour =
  log₂ observed/expected), with `--bars`, `--others` and `--coverage` when the comparison needs them.
- `plot marker-shares`: the share of each marker set's molecules in its matching labels per layer, from
  `composition --gene-sets`.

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

After every plot, Read the PNG. Check that colours match the legend, labels are legible at the final size, nothing
the text mentions is lumped into "other", the ROI outline and scale bar are right, the locator box sits on the
field, and nothing overlaps. Show the user each path with one line on what it shows; ask about aesthetics rather
than guessing.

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
3. `figures assemble --proof`: look at the page proofs (Read the PNGs).
4. The owner reviews it. Set `approved: "<date> (owner)"` only on their word; anything that replaces a figure made
   outside cartoagent is switched only after their approval. `hold: <reason>` stops rebuilds until they release it.
5. `figures build ID` (or `figures record ID` when run.sh just built it), `figures status --write`, `figures
   legends`. Legends write figure references as `{fig:ID}` or `{fig:ID:B}`, never as numbers, so moving a figure
   renumbers everything.

`figures build --stale` reruns only the figures whose inputs changed since they were built.

## 10. Record it in the Runbook

`run.sh` holds the exact command sequence that rebuilds every item (copy commands from the `argv` of each
`*.provenance.json`, or from `$CARTOAGENT_CMDLOG`), writes only `results/`, and uses `k_lists.py` so legends and
crosstab columns stay data-driven. Choose ROIs by a rule in the script, not by a detection id. The README's *How
the prompt was handled* says why each panel exists; *Results* shows the chosen items from `summary/`. End the round
with skill `session-report`.

## Ask the user when

- The panel plan, a representative region, a colour scheme or a name is not yet confirmed.
- An item needs a method or layer the Dataset does not have.
- A draft looks wrong in a way that is not a code bug (an expected program is absent): report it with numbers.
- A print check fails and the fix changes the layout (fewer panels, a second page, smaller text by waiver).
